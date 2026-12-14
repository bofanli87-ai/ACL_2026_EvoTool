"""Typed PlanStep contracts for small multi-level intervention pilots.

This module is deliberately independent of BFCL gold labels and LLM clients.  It
applies explicit Planner-to-Caller bindings, resolves references to earlier tool
results, removes fields that the current intent must omit, and validates the final
arguments against the tool's source schema.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any


_MISSING = object()


def _normalize_type(value: str | None) -> str | None:
    return {"dict": "object", "float": "number", "tuple": "array"}.get(value, value)


def _type_matches(value: Any, expected: str | list[str] | None) -> bool:
    if isinstance(expected, list):
        return any(_type_matches(value, item) for item in expected)
    expected = _normalize_type(expected)
    if expected is None:
        return True
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _read_path(value: Any, path: str) -> Any:
    current = value
    for part in (item for item in path.split(".") if item):
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


@dataclass(frozen=True)
class ArgumentReference:
    step_id: str
    path: str
    fallback: Any = _MISSING

    @property
    def has_fallback(self) -> bool:
        return self.fallback is not _MISSING

    @classmethod
    def from_dict(cls, raw: dict) -> "ArgumentReference":
        if not isinstance(raw, dict) or not raw.get("step_id") or not raw.get("path"):
            raise ValueError("argument reference requires step_id and path")
        return cls(
            step_id=str(raw["step_id"]),
            path=str(raw["path"]),
            fallback=(copy.deepcopy(raw["fallback"]) if "fallback" in raw else _MISSING),
        )


@dataclass(frozen=True)
class PlanStepContract:
    step_id: str
    goal: str
    tool: str
    entity_id: str | None = None
    argument_intent: dict[str, Any] = field(default_factory=dict)
    locked_args: dict[str, Any] = field(default_factory=dict)
    omitted_args: tuple[str, ...] = ()
    source_spans: dict[str, str] = field(default_factory=dict)
    argument_refs: dict[str, ArgumentReference] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    simulated_output: Any = _MISSING

    @property
    def has_simulated_output(self) -> bool:
        return self.simulated_output is not _MISSING

    @classmethod
    def from_dict(cls, raw: dict) -> "PlanStepContract":
        for key in ("step_id", "goal", "tool"):
            if not raw.get(key):
                raise ValueError(f"PlanStep requires non-empty {key}")
        locked = copy.deepcopy(raw.get("locked_args") or {})
        omitted = tuple(str(item) for item in (raw.get("omitted_args") or []))
        overlap = set(locked) & set(omitted)
        if overlap:
            raise ValueError(f"locked_args and omitted_args overlap: {sorted(overlap)}")
        refs = {
            str(name): ArgumentReference.from_dict(spec)
            for name, spec in (raw.get("argument_refs") or {}).items()
        }
        ref_overlap = set(refs) & set(omitted)
        if ref_overlap:
            raise ValueError(f"argument_refs and omitted_args overlap: {sorted(ref_overlap)}")
        lock_ref_overlap = set(refs) & set(locked)
        if lock_ref_overlap:
            raise ValueError(
                f"locked_args and argument_refs overlap: {sorted(lock_ref_overlap)}"
            )
        simulated_output = (
            copy.deepcopy(raw["simulated_output"])
            if "simulated_output" in raw
            else _MISSING
        )
        return cls(
            step_id=str(raw["step_id"]),
            goal=str(raw["goal"]),
            tool=str(raw["tool"]),
            entity_id=(str(raw["entity_id"]) if raw.get("entity_id") else None),
            argument_intent=copy.deepcopy(raw.get("argument_intent") or {}),
            locked_args=locked,
            omitted_args=omitted,
            source_spans={str(k): str(v) for k, v in (raw.get("source_spans") or {}).items()},
            argument_refs=refs,
            depends_on=tuple(str(item) for item in (raw.get("depends_on") or [])),
            simulated_output=simulated_output,
        )

    def prompt_context(self) -> dict:
        refs = {
            name: {"step_id": ref.step_id, "path": ref.path}
            for name, ref in self.argument_refs.items()
        }
        return {
            "step_id": self.step_id,
            "goal": self.goal,
            "tool": self.tool,
            "entity_id": self.entity_id,
            "argument_intent": copy.deepcopy(self.argument_intent),
            "locked_args": copy.deepcopy(self.locked_args),
            "omitted_args": list(self.omitted_args),
            "source_spans": copy.deepcopy(self.source_spans),
            "argument_refs": refs,
            "depends_on": list(self.depends_on),
        }


@dataclass
class ContractResult:
    arguments: dict[str, Any]
    accepted: bool
    errors: list[dict]
    edits: list[dict]
    reference_sources: dict[str, str]


def validate_plan_step_schema(
    step: PlanStepContract,
    parameter_schema: dict | None,
) -> list[dict]:
    """Validate declared bindings without pretending the tool has executed."""
    schema = parameter_schema if isinstance(parameter_schema, dict) else {}
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    errors: list[dict] = []
    declared = (
        set(step.argument_intent)
        | set(step.locked_args)
        | set(step.omitted_args)
        | set(step.source_spans)
        | set(step.argument_refs)
    )
    for name in sorted(declared - set(properties)):
        errors.append({"field": name, "issue": "unknown_contract_field"})
    for name in sorted(required & set(step.omitted_args)):
        errors.append({"field": name, "issue": "required_field_omitted"})
    for name in sorted(
        set(step.source_spans)
        - set(step.locked_args)
        - set(step.argument_intent)
        - set(step.argument_refs)
    ):
        errors.append({"field": name, "issue": "source_without_binding"})
    for name, value in step.locked_args.items():
        field_schema = properties.get(name)
        if not isinstance(field_schema, dict):
            continue
        if not _type_matches(value, field_schema.get("type")):
            errors.append({
                "field": name,
                "issue": "locked_type_mismatch",
                "expected": field_schema.get("type"),
                "actual": type(value).__name__,
            })
        enum = field_schema.get("enum")
        if isinstance(enum, list) and value not in enum:
            errors.append({
                "field": name,
                "issue": "locked_enum_mismatch",
                "allowed": enum,
            })
    return errors


def enforce_plan_step(
    step: PlanStepContract,
    generated_args: dict | None,
    parameter_schema: dict | None,
    state: dict[str, dict] | None = None,
) -> ContractResult:
    """Apply one PlanStep contract and validate its final arguments.

    Locked values and resolved references are authoritative.  Omitted fields are
    removed.  Undeclared properties are rejected when the schema explicitly sets
    ``additionalProperties`` to false; otherwise they are left for the evaluator.
    """
    arguments = copy.deepcopy(generated_args) if isinstance(generated_args, dict) else {}
    schema = parameter_schema if isinstance(parameter_schema, dict) else {}
    state = state or {}
    edits: list[dict] = []
    errors: list[dict] = []
    reference_sources: dict[str, str] = {}

    for name in step.omitted_args:
        if name in arguments:
            edits.append({"field": name, "action": "omit", "before": arguments[name]})
            del arguments[name]

    for name, ref in step.argument_refs.items():
        record = state.get(ref.step_id, {})
        resolved = _read_path(record, ref.path)
        source = "state"
        if resolved is _MISSING:
            if ref.fallback is _MISSING:
                errors.append({
                    "field": name,
                    "issue": "unresolved_reference",
                    "step_id": ref.step_id,
                    "path": ref.path,
                })
                continue
            resolved = copy.deepcopy(ref.fallback)
            source = "fallback"
        before = arguments.get(name, _MISSING)
        arguments[name] = copy.deepcopy(resolved)
        reference_sources[name] = source
        if before is _MISSING or before != resolved:
            edits.append({
                "field": name,
                "action": "resolve_reference",
                "source": source,
                "before": None if before is _MISSING else before,
                "after": copy.deepcopy(resolved),
            })

    for name, value in step.locked_args.items():
        before = arguments.get(name, _MISSING)
        arguments[name] = copy.deepcopy(value)
        if before is _MISSING or before != value:
            edits.append({
                "field": name,
                "action": "enforce_lock",
                "before": None if before is _MISSING else before,
                "after": copy.deepcopy(value),
            })

    properties = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        for name in arguments:
            if name not in properties:
                errors.append({"field": name, "issue": "undeclared_property"})

    for name in schema.get("required") or []:
        if name not in arguments:
            errors.append({"field": name, "issue": "missing_required"})

    for name, value in arguments.items():
        field_schema = properties.get(name)
        if not isinstance(field_schema, dict):
            continue
        if not _type_matches(value, field_schema.get("type")):
            errors.append({
                "field": name,
                "issue": "type_mismatch",
                "expected": field_schema.get("type"),
                "actual": type(value).__name__,
            })
        enum = field_schema.get("enum")
        if isinstance(enum, list) and value not in enum:
            errors.append({"field": name, "issue": "enum_mismatch", "allowed": enum})

    for name, value in step.locked_args.items():
        if arguments.get(name, _MISSING) != value:
            errors.append({"field": name, "issue": "lock_violation"})
    for name in step.omitted_args:
        if name in arguments:
            errors.append({"field": name, "issue": "omission_violation"})
    return ContractResult(
        arguments=arguments,
        accepted=not errors,
        errors=errors,
        edits=edits,
        reference_sources=reference_sources,
    )

