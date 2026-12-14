"""Run the small typed-PlanStep intervention pilot on five BFCL failures.

The handcrafted contracts are a case-specific mechanism probe.  They are not an
automatic Planner and must not be reported as held-out generalization.  Gold labels
are loaded only after calls are produced, for BFCL AST scoring.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run import build_config
from src.benchmarks import load_instances
from src.eval_bfcl_ast import bfcl_ast_success
from src.env import registry
from src.llm.client import LLMClient
from src.policy import modules
from src.policy.shared_state import SharedAgentState
from src.policy.structured_contract import (
    PlanStepContract,
    enforce_plan_step,
    validate_plan_step_schema,
)
from src.prompts import INITIAL_CALLER, INITIAL_PLANNER


CASE_IDS = ("bfcl_55", "bfcl_109", "bfcl_149", "bfcl_29", "bfcl_56")
G15_CALLER = (
    INITIAL_CALLER
    + " Ensure that each tool call is unique and distinct based on its arguments "
      "to prevent duplicate calls."
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_jsonl(path: Path) -> dict[str, dict]:
    rows = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                rows[row["sample_id"]] = row
    return rows


def _load_contracts(path: Path) -> tuple[dict, dict[str, list[PlanStepContract]]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases = {
        case_id: [PlanStepContract.from_dict(item) for item in rows]
        for case_id, rows in (raw.get("cases") or {}).items()
    }
    return raw, cases


def _structured_subgoal(step: PlanStepContract) -> str:
    return (
        step.goal
        + "\n\nAUTHORITATIVE_PLAN_STEP_CONTRACT:\n"
        + json.dumps(step.prompt_context(), ensure_ascii=False, separators=(",", ":"))
        + "\nUse locked_args exactly, omit omitted_args, and do not replace values "
          "with values from sibling steps."
    )


class StructuredPlanError(ValueError):
    def __init__(self, message: str, trace: dict):
        super().__init__(message)
        self.trace = trace


def _validate_query_enum_coverage(
    steps: list[PlanStepContract],
    catalog: list[dict],
    query: str,
) -> None:
    """Require all explicitly mentioned enum alternatives to appear in the plan."""
    query_lower = query.lower()
    for card in catalog:
        properties = (card.get("parameter_schema") or {}).get("properties") or {}
        card_steps = [step for step in steps if step.tool == card.get("name")]
        if not card_steps:
            continue
        for field, field_schema in properties.items():
            enum = field_schema.get("enum") if isinstance(field_schema, dict) else None
            if not isinstance(enum, list):
                continue
            mentioned = [
                value for value in enum
                if isinstance(value, str) and value.lower() in query_lower
            ]
            if len(mentioned) < 2:
                continue
            planned = {step.locked_args.get(field) for step in card_steps}
            missing = [value for value in mentioned if value not in planned]
            if missing:
                raise ValueError(
                    f"query enum coverage missing for {card['name']}.{field}: {missing}"
                )


def _canonicalize_generated_step(raw_step: dict) -> tuple[dict, list[dict]]:
    """Remove contradictory declarations without inventing argument values."""
    normalized = copy.deepcopy(raw_step)
    locked = normalized.get("locked_args") or {}
    refs = normalized.get("argument_refs") or {}
    omitted = list(normalized.get("omitted_args") or [])
    source_spans = normalized.get("source_spans") or {}
    edits = []

    lock_omit = sorted(set(locked) & set(omitted))
    if lock_omit:
        normalized["omitted_args"] = [name for name in omitted if name not in locked]
        edits.append({
            "action": "prefer_locked_over_omitted",
            "fields": lock_omit,
        })

    lock_ref = sorted(set(locked) & set(refs))
    if lock_ref:
        normalized["locked_args"] = {
            name: value for name, value in locked.items() if name not in refs
        }
        normalized["source_spans"] = {
            name: value for name, value in source_spans.items() if name not in refs
        }
        edits.append({
            "action": "prefer_reference_over_locked",
            "fields": lock_ref,
        })
    return normalized, edits


def _generate_structured_plan(
    client,
    instance: dict,
    max_retries: int = 0,
    max_tokens: int = 1536,
    task_state: dict | None = None,
) -> tuple[list[PlanStepContract], dict]:
    catalog = [
        {
            "name": tool.get("name"),
            "description": tool.get("description", ""),
            "parameter_schema": tool.get("parameter_schema") or {},
        }
        for tool in instance["available_tools"]
    ]
    system = INITIAL_PLANNER + """

Return JSON only with this shape:
{"plan":[{"step_id":"step_1","goal":"...","tool":"exact tool name","locked_args":{},"omitted_args":[],"source_spans":{},"argument_refs":{},"depends_on":[]}]}

Each PlanStep must represent exactly one executable tool call. Use only tool names
from AVAILABLE_TOOLS_WITH_FULL_PARAMETER_SCHEMA. Copy every explicit entity,
number, constraint, and normalized date from the user task into the matching
step. Put values already determined by the task into locked_args. Every optional
field not requested for that exact step belongs in omitted_args; never copy a
schema default unless the user requested it. source_spans values must be scalar
exact substrings of the user task, including the raw text behind normalized
values. For a downstream argument that must
come from an earlier tool result, use argument_refs in the form
{"arg":{"step_id":"step_1","path":"output.name"}}. A fallback is allowed only
when it is the exact minimal entity from the user task; never use placeholders
such as "found_item". Keep JSON compact: omit empty optional keys, entity_id, and
argument_intent. Never invent tool results, never include simulated_output, and
never use benchmark answers or gold labels.
"""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": (
            "USER_TASK:\n" + instance["query"]
            + "\n\nAVAILABLE_TOOLS_WITH_FULL_PARAMETER_SCHEMA:\n"
            + json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
        )},
    ]
    if task_state is not None:
        messages[1]["content"] += (
            "\n\nSHARED_TASK_STATE (intent metadata, not a solved plan):\n"
            + json.dumps(task_state, ensure_ascii=False, separators=(",", ":"))
        )
    base_messages = copy.deepcopy(messages)
    tool_names = {tool["name"] for tool in catalog}
    query_lower = instance["query"].lower()
    attempts = []
    last_error = "structured planner failed"
    for attempt in range(max_retries + 1):
        parsed, call_trace = client.generate_json_with_trace(
            messages,
            max_tokens=max_tokens,
        )
        attempt_trace = {
            "attempt": attempt + 1,
            "raw_output": call_trace.get("raw_output"),
            "parse_success": call_trace.get("parse_success"),
            "parsed_output": parsed,
            "canonicalization_edits": [],
        }
        try:
            raw_plan = parsed.get("plan") if isinstance(parsed, dict) else None
            if not isinstance(raw_plan, list) or not raw_plan:
                raise ValueError("structured planner returned no non-empty plan list")

            steps = []
            seen = set()
            for index, raw_step in enumerate(raw_plan):
                if not isinstance(raw_step, dict):
                    raise ValueError(f"plan item {index} is not an object")
                if "simulated_output" in raw_step:
                    raise ValueError("generated plans may not provide simulated_output")
                normalized_step, normalization_edits = _canonicalize_generated_step(raw_step)
                attempt_trace["canonicalization_edits"].extend(
                    {"step_index": index, **edit} for edit in normalization_edits
                )
                step = PlanStepContract.from_dict(normalized_step)
                if step.step_id in seen:
                    raise ValueError(f"duplicate step_id: {step.step_id}")
                if step.tool not in tool_names:
                    raise ValueError(f"unknown tool in {step.step_id}: {step.tool}")
                card = next(tool for tool in catalog if tool["name"] == step.tool)
                schema_errors = validate_plan_step_schema(
                    step,
                    card.get("parameter_schema"),
                )
                if schema_errors:
                    raise ValueError(
                        f"{step.step_id} has invalid schema bindings: "
                        + json.dumps(schema_errors, ensure_ascii=False, separators=(",", ":"))
                    )
                missing_dependencies = set(step.depends_on) - seen
                if missing_dependencies:
                    raise ValueError(
                        f"{step.step_id} depends on unavailable steps: {sorted(missing_dependencies)}"
                    )
                for field, source_span in step.source_spans.items():
                    if source_span.lower() not in query_lower:
                        raise ValueError(
                            f"{step.step_id}.{field} source_span is not in the user query: "
                            f"{source_span!r}"
                        )
                for field, ref in step.argument_refs.items():
                    if ref.step_id not in seen:
                        raise ValueError(
                            f"{step.step_id}.{field} references unavailable step {ref.step_id}"
                        )
                    if ref.has_fallback:
                        fallback = str(ref.fallback)
                        if fallback.lower() not in query_lower:
                            raise ValueError(
                                f"{step.step_id}.{field} fallback is not in the user query: "
                                f"{fallback!r}"
                            )
                seen.add(step.step_id)
                steps.append(step)
            _validate_query_enum_coverage(steps, catalog, instance["query"])
        except Exception as exc:
            last_error = str(exc)
            attempt_trace["validation_error"] = last_error
            attempts.append(attempt_trace)
            if attempt >= max_retries:
                raise StructuredPlanError(last_error, {
                    "messages": messages,
                    "attempts": attempts,
                }) from exc
            messages = base_messages + [
                {"role": "user", "content": (
                    "The previous JSON plan was rejected by deterministic validation: "
                    + last_error
                    + "\nReturn the complete corrected JSON object only. Keep source_spans "
                      "as scalar exact substrings from USER_TASK; normalized values belong in "
                      "locked_args, not source_spans. Each argument must have exactly one "
                      "authoritative source: locked_args or argument_refs, never both. If the "
                      "error reports missing enum coverage, add one executable step for every "
                      "explicitly mentioned enum value."
                )},
            ]
            continue

        attempts.append(attempt_trace)
        return steps, {
            "messages": messages,
            "raw_output": call_trace.get("raw_output"),
            "parse_success": call_trace.get("parse_success"),
            "parsed_output": parsed,
            "attempts": attempts,
        }

    raise StructuredPlanError(last_error, {"messages": messages, "attempts": attempts})


def _run_contract(
    instance: dict,
    steps: list[PlanStepContract],
    condition: str,
    client=None,
    state_mode: str = "query_anchor",
    plan_source: str = "contract_input",
    tool_executor=None,
    task_state: dict | None = None,
) -> tuple[list[dict], list[dict], dict]:
    predicted = []
    traces = []
    shared_state = SharedAgentState(
        task=instance["query"],
        constraints=([copy.deepcopy(task_state)] if task_state is not None else []),
    )
    for step in steps:
        shared_state.register_plan_step(
            step,
            written_by="planner",
            source=plan_source,
        )
    accepted = True
    predicted_before_contract = []

    for step in steps:
        card = registry.find_tool(instance["available_tools"], step.tool)
        if card is None:
            raise ValueError(f"tool not found for {instance['id']} {step.step_id}: {step.tool}")

        trace = {"step_contract": step.prompt_context()}
        if condition == "contract_deterministic":
            generated = {}
        elif condition in {
            "structured_prompt_only",
            "runtime_contract_only",
            "caller_contract",
        }:
            if client is None:
                raise ValueError(f"{condition} requires an LLM client")
            subgoal = (
                step.goal
                if condition == "runtime_contract_only"
                else _structured_subgoal(step)
            )
            if task_state is not None:
                subgoal += (
                    "\n\nSHARED_TASK_STATE:\n"
                    + json.dumps(task_state, ensure_ascii=False, separators=(",", ":"))
                )
            generated = modules.run_caller(
                client,
                G15_CALLER,
                card,
                instance["query"],
                subgoal,
                shared_state.caller_view(),
                use_schema=True,
                trace_out=trace,
            )
        else:
            raise ValueError(f"unsupported contract condition: {condition}")

        trace["arguments_before_contract"] = generated
        result = enforce_plan_step(
            step,
            generated,
            card.get("parameter_schema"),
            shared_state.contract_view(),
        )
        contract_applied = condition != "structured_prompt_only"
        would_change = generated != result.arguments
        final_arguments = result.arguments if contract_applied else generated
        step_accepted = result.accepted and (contract_applied or not would_change)
        trace["contract_applied"] = contract_applied
        trace["contract_would_change"] = would_change
        trace["contract_edits"] = result.edits if contract_applied else []
        trace["contract_preview_edits"] = result.edits
        trace["contract_errors"] = result.errors
        trace["contract_accepted"] = step_accepted
        trace["reference_sources"] = result.reference_sources if contract_applied else {}
        trace["contract_preview_reference_sources"] = result.reference_sources
        trace["contract_preview_arguments"] = result.arguments
        trace["arguments_after_contract"] = final_arguments
        accepted = accepted and step_accepted

        predicted_before_contract.append({
            "tool": step.tool,
            "args": generated,
            "status": "no_execution",
        })
        predicted.append({"tool": step.tool, "args": final_arguments, "status": "no_execution"})
        output = None
        status = "no_execution"
        execution_error = None
        if tool_executor is not None:
            try:
                output = tool_executor(step.tool, final_arguments)
                status = "success"
            except Exception as exc:  # noqa: BLE001 - preserve runtime error in state
                status = "error"
                execution_error = str(exc)
        elif state_mode == "simulated" and step.has_simulated_output:
            output = step.simulated_output
            status = "simulated_success"
        predicted[-1]["status"] = status
        shared_state.record_tool_call(
            step.step_id,
            tool=step.tool,
            arguments=final_arguments,
            source=("contract_enforced" if contract_applied else "model_output"),
        )
        shared_state.record_tool_result(
            step.step_id,
            status=status,
            output=output,
            source=(
                "runtime"
                if status in {"success", "error"}
                else "simulated_fixture"
                if status == "simulated_success"
                else "no_execution"
            ),
        )
        if result.errors:
            shared_state.record_error(
                step.step_id,
                stage="contract_validation",
                details=result.errors,
                written_by="contract_runtime",
            )
        if execution_error is not None:
            shared_state.record_error(
                step.step_id,
                stage="tool_execution",
                details={"message": execution_error},
                written_by="tool_runtime",
            )
        traces.append(trace)

    return predicted, traces, {
        "contract_accepted": accepted,
        "state": shared_state.snapshot(),
        "predicted_before_contract": predicted_before_contract,
        "caller_generated": condition != "contract_deterministic",
    }
def _baseline_record(row: dict) -> tuple[list[dict], list[dict], dict]:
    return row["predicted_calls"], row.get("caller_traces") or [], {
        "contract_accepted": None,
        "state": None,
        "predicted_before_contract": row["predicted_calls"],
        "caller_generated": True,
    }


def _planner_failure_kind(error: str | None, trace: dict | None) -> str | None:
    if not error:
        return None
    attempts = (trace or {}).get("attempts") or []
    if attempts and not any(item.get("parse_success") for item in attempts):
        return "serialization"
    lowered = error.lower()
    if "source_span" in lowered or "fallback is not in" in lowered:
        return "grounding"
    if "schema bindings" in lowered:
        return "schema_binding"
    if "enum coverage" in lowered:
        return "query_coverage"
    if "overlap" in lowered:
        return "binding_conflict"
    if "unknown tool" in lowered:
        return "tool_selection"
    if "depends on" in lowered or "references unavailable" in lowered:
        return "dependency"
    if "no non-empty plan" in lowered:
        return "empty_plan"
    return "other_validation"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/bfcl_aligned_evolution.yaml")
    parser.add_argument(
        "--episodes",
        default="results/aligned_comparison_3ep/evolution.episodes.jsonl",
    )
    parser.add_argument(
        "--contracts",
        default="experiments/multilevel_intervention/structured_steps.json",
    )
    parser.add_argument("--cases", nargs="+", default=list(CASE_IDS))
    parser.add_argument(
        "--conditions",
        nargs="+",
        default=[
            "baseline_recorded",
            "contract_deterministic",
            "structured_prompt_only",
            "runtime_contract_only",
            "caller_contract",
            "generated_plan_prompt_only",
            "generated_plan_contract",
            "generated_plan_retry_contract",
        ],
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--planner-max-tokens", type=int, default=1536)
    parser.add_argument("--planner-max-retries", type=int, default=3)
    parser.add_argument("--state-mode", choices=["query_anchor", "simulated"], default="query_anchor")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    if args.repeats < 1:
        raise SystemExit("--repeats must be positive")
    if args.planner_max_tokens < 1:
        raise SystemExit("--planner-max-tokens must be positive")
    if args.planner_max_retries < 0:
        raise SystemExit("--planner-max-retries must be non-negative")
    unknown = set(args.cases) - set(CASE_IDS)
    if unknown:
        raise SystemExit(f"unsupported cases: {sorted(unknown)}")
    allowed_conditions = {
        "baseline_recorded",
        "contract_deterministic",
        "structured_prompt_only",
        "runtime_contract_only",
        "caller_contract",
        "generated_plan_prompt_only",
        "generated_plan_contract",
        "generated_plan_retry_contract",
    }
    unknown_conditions = set(args.conditions) - allowed_conditions
    if unknown_conditions:
        raise SystemExit(f"unsupported conditions: {sorted(unknown_conditions)}")

    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"refusing to overwrite existing output: {out}")

    config_path = ROOT / args.config
    episodes_path = ROOT / args.episodes
    contracts_path = ROOT / args.contracts
    cfg = build_config(str(config_path))
    baseline = _load_jsonl(episodes_path)
    contract_meta, contracts = _load_contracts(contracts_path)
    instances = {item["id"]: item for item in load_instances("bfcl", cfg.data_path)}

    missing_contracts = set(args.cases) - set(contracts)
    if missing_contracts:
        raise SystemExit(f"contracts missing for: {sorted(missing_contracts)}")

    client = None
    if any(condition in args.conditions for condition in {
        "structured_prompt_only", "runtime_contract_only", "caller_contract",
        "generated_plan_prompt_only", "generated_plan_contract",
        "generated_plan_retry_contract",
    }):
        client = LLMClient(cfg.llm)

    records = []
    generated_plan_cache = {}
    for repeat in range(1, args.repeats + 1):
        for case_id in args.cases:
            instance = instances[case_id]
            for condition in args.conditions:
                print(f"RUN repeat={repeat} case={case_id} condition={condition}", flush=True)
                planner_trace = None
                plan_source = "recorded"
                executed_steps = None
                if condition == "baseline_recorded":
                    predicted, traces, runtime = _baseline_record(baseline[case_id])
                else:
                    run_condition = condition
                    executed_steps = contracts[case_id]
                    plan_source = "manual_contract"
                    if condition in {
                        "generated_plan_prompt_only",
                        "generated_plan_contract",
                        "generated_plan_retry_contract",
                    }:
                        plan_source = "generated_contract"
                        retry_count = (
                            args.planner_max_retries
                            if condition == "generated_plan_retry_contract"
                            else 0
                        )
                        cache_key = (repeat, case_id, retry_count)
                        if cache_key not in generated_plan_cache:
                            try:
                                cached_steps, cached_trace = _generate_structured_plan(
                                    client,
                                    instance,
                                    max_retries=retry_count,
                                    max_tokens=args.planner_max_tokens,
                                )
                                generated_plan_cache[cache_key] = {
                                    "steps": cached_steps,
                                    "trace": cached_trace,
                                    "error": None,
                                }
                            except Exception as exc:
                                generated_plan_cache[cache_key] = {
                                    "steps": None,
                                    "trace": getattr(exc, "trace", None),
                                    "error": str(exc),
                                }
                        cached_plan = generated_plan_cache[cache_key]
                        executed_steps = cached_plan["steps"]
                        planner_trace = cached_plan["trace"]
                        if cached_plan["error"]:
                            planner_error = cached_plan["error"]
                            records.append({
                                "sample_id": case_id,
                                "repeat": repeat,
                                "condition": condition,
                                "state_mode": args.state_mode,
                                "plan_source": plan_source,
                                "case_specific_manual_contract": False,
                                "gold_used_during_generation": False,
                                "predicted_calls": [],
                                "success": False,
                                "contract_accepted": False,
                                "runtime_state": None,
                                "caller_traces": [],
                                "planner_trace": planner_trace,
                                "planner_valid": False,
                                "planner_error": planner_error,
                                "planner_error_type": _planner_failure_kind(
                                    planner_error,
                                    planner_trace,
                                ),
                                "planner_attempt_count": len(
                                    (planner_trace or {}).get("attempts") or []
                                ),
                                "caller_success_before_contract": None,
                                "contract_changed_episode": False,
                            })
                            print(f"  planner_error={planner_error}", flush=True)
                            continue
                        run_condition = (
                            "structured_prompt_only"
                            if condition == "generated_plan_prompt_only"
                            else "caller_contract"
                        )
                    predicted, traces, runtime = _run_contract(
                        instance,
                        executed_steps,
                        run_condition,
                        client=client,
                        state_mode=args.state_mode,
                        plan_source=plan_source,
                    )
                success = bfcl_ast_success(instance, predicted)
                caller_success_before_contract = (
                    bfcl_ast_success(instance, runtime["predicted_before_contract"])
                    if runtime["caller_generated"]
                    else None
                )
                contract_changed_episode = any(
                    trace.get("contract_applied") and trace.get("contract_would_change")
                    for trace in traces
                )
                records.append({
                    "sample_id": case_id,
                    "repeat": repeat,
                    "condition": condition,
                    "state_mode": args.state_mode,
                    "plan_source": plan_source,
                    "case_specific_manual_contract": plan_source == "manual_contract",
                    "gold_used_during_generation": False,
                    "plan_steps": (
                        [step.prompt_context() for step in executed_steps]
                        if executed_steps is not None else None
                    ),
                    "predicted_calls": predicted,
                    "success": success,
                    "caller_success_before_contract": caller_success_before_contract,
                    "contract_changed_episode": contract_changed_episode,
                    "contract_accepted": runtime["contract_accepted"],
                    "runtime_state": runtime["state"],
                    "caller_traces": traces,
                    "planner_trace": planner_trace,
                    "planner_valid": (
                        True if plan_source == "generated_contract" else None
                    ),
                    "planner_error": None,
                    "planner_error_type": None,
                    "planner_attempt_count": len(
                        (planner_trace or {}).get("attempts") or []
                    ),
                })
                print(f"  success={success} accepted={runtime['contract_accepted']}", flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    grouped = defaultdict(list)
    for record in records:
        grouped[(record["sample_id"], record["condition"])].append(record)
    summary = {
        "post_hoc_case_specific_pilot": True,
        "automatic_generalization_claim": False,
        "model": cfg.llm.model_name if client else None,
        "state_mode": args.state_mode,
        "repeats": args.repeats,
        "results": {
            case_id: {
                condition: {
                    "successes": sum(item["success"] for item in grouped[(case_id, condition)]),
                    "attempts": len(grouped[(case_id, condition)]),
                    "contract_accepts": sum(
                        item["contract_accepted"] is True
                        for item in grouped[(case_id, condition)]
                    ),
                    "planner_valids": sum(
                        item.get("planner_valid") is True
                        for item in grouped[(case_id, condition)]
                    ),
                    "caller_successes_before_contract": sum(
                        item.get("caller_success_before_contract") is True
                        for item in grouped[(case_id, condition)]
                    ),
                    "contract_changed_episodes": sum(
                        item.get("contract_changed_episode") is True
                        for item in grouped[(case_id, condition)]
                    ),
                    "contract_rescues": sum(
                        item.get("caller_success_before_contract") is False
                        and item.get("success") is True
                        for item in grouped[(case_id, condition)]
                    ),
                    "contract_regressions": sum(
                        item.get("caller_success_before_contract") is True
                        and item.get("success") is False
                        for item in grouped[(case_id, condition)]
                    ),
                    "planner_error_types": dict(sorted({
                        error_type: sum(
                            item.get("planner_error_type") == error_type
                            for item in grouped[(case_id, condition)]
                        )
                        for error_type in {
                            item.get("planner_error_type")
                            for item in grouped[(case_id, condition)]
                            if item.get("planner_error_type")
                        }
                    }.items())),
                }
                for condition in args.conditions
            }
            for case_id in args.cases
        },
    }
    summary_path = out.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    protocol = {
        "protocol_version": contract_meta.get("protocol_version"),
        "scope": contract_meta.get("scope"),
        "conditions": args.conditions,
        "cases": args.cases,
        "state_mode": args.state_mode,
        "planner_max_tokens": args.planner_max_tokens,
        "planner_max_retries": args.planner_max_retries,
        "shared_state_schema": "shared-agent-state-v1",
        "repeats": args.repeats,
        "inputs": {
            str(config_path.relative_to(ROOT)): _sha256(config_path),
            str(episodes_path.relative_to(ROOT)): _sha256(episodes_path),
            str(contracts_path.relative_to(ROOT)): _sha256(contracts_path),
        },
    }
    protocol_path = out.with_suffix(".protocol.json")
    protocol_path.write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print(f"episodes -> {out}", flush=True)
    print(f"summary -> {summary_path}", flush=True)
    print(f"protocol -> {protocol_path}", flush=True)


if __name__ == "__main__":
    main()

