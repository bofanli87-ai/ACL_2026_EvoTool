"""Prompt-injection upper-bound pilot for a manually selected external case library.

The seed cases are synthetic analogues of five known BFCL failures. Selection is
oracle/manual by target case, so results must not be reported as retrieval quality
or held-out generalization.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run import build_config
from src.benchmarks import load_instances
from src.llm.client import LLMClient
from src.policy import agent
from src.policy import modules
from src.policy.agent import run_episode
from src.policy.modules import Policy
from src.prompts import (
    INITIAL_CALLER,
    INITIAL_PLANNER,
    INITIAL_SELECTOR,
    INITIAL_SYNTHESIZER,
)


CASE_IDS = ("bfcl_55", "bfcl_109", "bfcl_149", "bfcl_29", "bfcl_56")
CONTROL_CASE_MAP = {
    "bfcl_44": "bfcl_55",
    "bfcl_63": "bfcl_109",
    "bfcl_58": "bfcl_149",
    "bfcl_145": "bfcl_29",
    "bfcl_27": "bfcl_56",
}
SUPPORTED_CASE_IDS = CASE_IDS + tuple(CONTROL_CASE_MAP)
CONDITIONS = (
    "no_case",
    "success_only",
    "failure_correction",
    "failure_correction_with_boundary",
    "failure_correction_with_state",
    "boundary_only_with_state",
    "state_conditioned_case",
)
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


def _load_cases(path: Path) -> list[dict]:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            for key in ("case_id", "mechanism", "kind", "target_cases", "target_modules"):
                if key not in row:
                    raise ValueError(f"seed line {lineno} missing {key}")
            rows.append(row)
    return rows


def _has_concrete_tool_output(row: dict) -> bool:
    def scan(value) -> bool:
        if isinstance(value, dict):
            if "output" in value and value["output"] is not None:
                return True
            return any(scan(item) for item in value.values())
        if isinstance(value, list):
            return any(scan(item) for item in value)
        return False
    return scan(row.get("trace")) or scan(row.get("bad_trace")) or scan(row.get("corrected_trace"))


def _selected(
    rows: list[dict], target: str, condition: str, module: str, safe_render: bool = False,
) -> list[dict]:
    if condition == "no_case":
        return []
    kinds = {
        "success_only": {"success"},
        "failure_correction": {"failure_correction"},
        "failure_correction_with_boundary": {"failure_correction", "negative_boundary"},
        "failure_correction_with_state": {"failure_correction"},
        "boundary_only_with_state": {"negative_boundary"},
        "state_conditioned_case": {"failure_correction", "negative_boundary"},
    }[condition]
    selected = [
        row for row in rows
        if target in row["target_cases"]
        and module in row["target_modules"]
        and row["kind"] in kinds
    ]
    if safe_render and module == "caller":
        selected = [row for row in selected if not _has_concrete_tool_output(row)]
    return selected[:3]


def _tool_sequence(trace: dict | None) -> list[str]:
    if not isinstance(trace, dict):
        return []
    if isinstance(trace.get("plan"), list):
        return [str(item) for item in trace["plan"]]
    return [
        str(call.get("tool")) for call in (trace.get("calls") or [])
        if isinstance(call, dict) and call.get("tool")
    ]


def _strip_output_literals(value):
    if isinstance(value, list):
        return [_strip_output_literals(item) for item in value]
    if not isinstance(value, dict):
        return value
    cleaned = {}
    for key, item in value.items():
        if key == "output":
            cleaned["output_reference"] = "<prior_tool_result>" if item is not None else None
        else:
            cleaned[key] = _strip_output_literals(item)
    return cleaned


def _render_case(
    row: dict, state_conditioned: bool, module: str, safe_render: bool,
) -> str:
    visible = {
        "case_id": row["case_id"],
        "mechanism": row["mechanism"],
        "task": row.get("task"),
        "lesson": row.get("lesson"),
    }
    if safe_render and module == "planner":
        if row["kind"] == "success":
            visible["successful_plan"] = _tool_sequence(row.get("trace"))
        elif row["kind"] == "failure_correction":
            visible["bad_plan"] = _tool_sequence(row.get("bad_trace"))
            visible["corrected_plan"] = _tool_sequence(row.get("corrected_trace"))
        else:
            visible["boundary_plan"] = _tool_sequence(row.get("trace"))
    elif row["kind"] == "success":
        visible["successful_trace"] = _strip_output_literals(row.get("trace")) if safe_render else row.get("trace")
    elif row["kind"] == "failure_correction":
        visible["bad_trace"] = _strip_output_literals(row.get("bad_trace")) if safe_render else row.get("bad_trace")
        visible["corrected_trace"] = _strip_output_literals(row.get("corrected_trace")) if safe_render else row.get("corrected_trace")
    else:
        visible["boundary_trace"] = row.get("trace")
    if state_conditioned:
        visible["applicable_when"] = row.get("applicable_when") or [
            f"The current failure signature matches {row['mechanism']}."
        ]
        visible["not_applicable_when"] = row.get("not_applicable_when") or []
        visible["agent_state"] = {
            "planner_interface": "plain_subgoal_list_with_full_tool_context",
            "caller_interface": "current_subgoal_plus_json_schema_plus_structured_history",
            "tool_execution": "unavailable_for_bfcl_ast",
        }
    return json.dumps(visible, ensure_ascii=False, separators=(",", ":"))


def _uses_state_metadata(condition: str) -> bool:
    return condition in {
        "failure_correction_with_state",
        "boundary_only_with_state",
        "state_conditioned_case",
    }


def _inject(
    base: str, rows: list[dict], condition: str, module: str, safe_render: bool = False,
) -> str:
    if not rows:
        return base
    rendered = "\n".join(
        f"CASE_{index}: {_render_case(row, _uses_state_metadata(condition), module, safe_render)}"
        for index, row in enumerate(rows, 1)
    )
    return base + f"""

RUNTIME_CASE_LIBRARY_CONTEXT_FOR_{module.upper()}:
The following are analogous experiences, not the current task and not benchmark
answers. Transfer only the causal lesson. Rebind every entity, number, constraint,
tool and parameter from the current task. Respect applicable/not-applicable
conditions; never copy example literals into the current output.
{rendered}
"""


def _runtime_case_context(
    rows: list[dict], condition: str, safe_render: bool = False,
) -> str:
    if not rows:
        return ""
    rendered = "\n".join(
        f"CASE_{index}: {_render_case(row, _uses_state_metadata(condition), 'caller', safe_render)}"
        for index, row in enumerate(rows, 1)
    )
    return f"""

RETRIEVED_RUNTIME_CASES:
These are analogous experiences, not the current task. Apply only their causal
lesson and rebind all literals to USER_TASK and CURRENT_SUBGOAL. Do not copy
entities, values, tools, or parameters from the examples.
{rendered}
"""


def _record(ep, case_id: str, condition: str, repeat: int, selected: dict) -> dict:
    return {
        "sample_id": case_id,
        "condition": condition,
        "repeat": repeat,
        "manual_oracle_retrieval": condition != "no_case",
        "selected_case_ids": selected,
        "policy_id": ep.policy_id,
        "plan": ep.plan,
        "predicted_calls": ep.predicted_plan,
        "success": ep.success,
        "reward": ep.reward,
        "caller_traces": [step.caller_trace for step in ep.steps],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/bfcl_aligned_evolution.yaml")
    parser.add_argument(
        "--library",
        default="experiments/case_injection/case_library_seed.jsonl",
    )
    parser.add_argument("--cases", nargs="+", default=list(CASE_IDS))
    parser.add_argument("--conditions", nargs="+", default=list(CONDITIONS))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--safe-render", action="store_true")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    if args.repeats < 1:
        raise SystemExit("--repeats must be positive")
    unknown_cases = set(args.cases) - set(SUPPORTED_CASE_IDS)
    unknown_conditions = set(args.conditions) - set(CONDITIONS)
    if unknown_cases:
        raise SystemExit(f"unsupported cases: {sorted(unknown_cases)}")
    if unknown_conditions:
        raise SystemExit(f"unsupported conditions: {sorted(unknown_conditions)}")

    config_path = ROOT / args.config
    library_path = ROOT / args.library
    out = ROOT / args.out
    if out.exists() or out.with_suffix(".summary.json").exists() or out.with_suffix(".protocol.json").exists():
        raise SystemExit(f"refusing to overwrite output family: {out}")

    cfg = build_config(str(config_path))
    client = LLMClient(cfg.llm)
    library = _load_cases(library_path)
    instances = {item["id"]: item for item in load_instances("bfcl", cfg.data_path)}
    records = []

    for repeat in range(1, args.repeats + 1):
        for case_id in args.cases:
            for condition in args.conditions:
                retrieval_target = CONTROL_CASE_MAP.get(case_id, case_id)
                planner_cases = _selected(
                    library, retrieval_target, condition, "planner", args.safe_render
                )
                caller_cases = _selected(
                    library, retrieval_target, condition, "caller", args.safe_render
                )
                policy = Policy(
                    planner=_inject(
                        INITIAL_PLANNER, planner_cases, condition, "planner", args.safe_render
                    ),
                    selector=INITIAL_SELECTOR,
                    caller=G15_CALLER,
                    synthesizer=INITIAL_SYNTHESIZER,
                    policy_id=f"case-injection-{case_id}-via-{retrieval_target}-{condition}",
                )
                # Independent model call for each repeat; bypass the normal episode cache.
                agent._EPISODE_CACHE.clear()
                print(f"RUN repeat={repeat} case={case_id} condition={condition}", flush=True)
                original_run_caller = modules.run_caller
                runtime_context = _runtime_case_context(
                    caller_cases, condition, args.safe_render
                )

                def run_caller_with_cases(
                    client_arg, spec, tool, query, substep, state,
                    use_schema=False, trace_out=None,
                ):
                    return original_run_caller(
                        client_arg,
                        spec,
                        tool,
                        query,
                        substep + runtime_context,
                        state,
                        use_schema=use_schema,
                        trace_out=trace_out,
                    )

                modules.run_caller = run_caller_with_cases
                try:
                    ep = run_episode(
                        client,
                        policy,
                        instances[case_id],
                        max_steps=args.max_steps,
                        caller_schema=True,
                        caller_repair=False,
                        planner_tool_context=True,
                        structured_history=True,
                    )
                finally:
                    modules.run_caller = original_run_caller
                records.append(_record(
                    ep,
                    case_id,
                    condition,
                    repeat,
                    {
                        "retrieval_target": retrieval_target,
                        "planner": [row["case_id"] for row in planner_cases],
                        "caller": [row["case_id"] for row in caller_cases],
                    },
                ))

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as handle:
        for row in records:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    grouped = defaultdict(list)
    for row in records:
        grouped[(row["sample_id"], row["condition"])].append(row)
    summary = {
        "post_hoc_case_specific_pilot": True,
        "manual_oracle_retrieval": True,
        "automatic_retrieval_claim": False,
        "held_out_generalization_claim": False,
        "model": cfg.llm.model_name,
        "results": {
            case_id: {
                condition: {
                    "successes": sum(row["success"] for row in grouped[(case_id, condition)]),
                    "attempts": len(grouped[(case_id, condition)]),
                }
                for condition in args.conditions
            }
            for case_id in args.cases
        },
    }
    out.with_suffix(".summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    protocol = {
        "protocol_version": "case-injection-pilot-v1",
        "cases": args.cases,
        "conditions": args.conditions,
        "repeats": args.repeats,
        "base_policy": "initial planner/selector/synthesizer plus g15 caller rule",
        "caller_schema": True,
        "planner_tool_context": True,
        "structured_history": True,
        "safe_render": args.safe_render,
        "injection_location": {
            "planner": "system specification suffix",
            "caller": "runtime CURRENT_SUBGOAL suffix",
        },
        "manual_oracle_retrieval": True,
        "inputs": {
            str(config_path.relative_to(ROOT)): _sha256(config_path),
            str(library_path.relative_to(ROOT)): _sha256(library_path),
        },
    }
    out.with_suffix(".protocol.json").write_text(
        json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
