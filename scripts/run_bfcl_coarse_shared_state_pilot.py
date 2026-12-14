"""Paired pilot for manually annotated, answer-free task state.

The manual state describes request structure only. Both conditions still generate
their PlanSteps from the user query and source tool schemas. BFCL is no_execution.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run import build_config
from src.benchmarks import load_instances
from src.eval_bfcl_ast import bfcl_ast_success
from src.llm.client import LLMClient
from scripts.run_bfcl_multilevel_interventions import (
    _generate_structured_plan,
    _run_contract,
    _planner_failure_kind,
)

TARGETS = ("bfcl_55", "bfcl_109", "bfcl_149", "bfcl_29", "bfcl_56")
CONTROLS = ("bfcl_44", "bfcl_63", "bfcl_58", "bfcl_145", "bfcl_27")
CONDITIONS = ("no_state", "coarse_state")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_annotations(raw: dict, case_ids: tuple[str, ...]) -> None:
    if not set(case_ids) <= set(raw["cases"]):
        raise ValueError("annotations must cover every selected case")
    forbidden = ("locked_args", "omitted_args", "argument_refs", "step_id", "tool", "gold", "answer")
    for case_id, note in raw["cases"].items():
        if not isinstance(note, str) or not note.strip():
            raise ValueError(f"empty annotation: {case_id}")
        if any(term in note.lower() for term in forbidden):
            raise ValueError(f"annotation contains an execution field: {case_id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/bfcl_aligned_evolution.yaml")
    parser.add_argument("--state", default="experiments/multilevel_intervention/coarse_shared_state.json")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--planner-max-tokens", type=int, default=1536)
    parser.add_argument("--cases", nargs="+", default=list(TARGETS))
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        raise SystemExit("--repeats must be positive")
    out = ROOT / args.out
    if out.exists():
        raise SystemExit(f"refusing to overwrite {out}")
    out.parent.mkdir(parents=True, exist_ok=True)

    state_path = ROOT / args.state
    state_definition = json.loads(state_path.read_text(encoding="utf-8"))
    case_ids = tuple(args.cases)
    if len(set(case_ids)) != len(case_ids) or not set(case_ids) <= set(TARGETS + CONTROLS):
        raise SystemExit("--cases must be unique supported BFCL IDs")
    _validate_annotations(state_definition, case_ids)
    cfg = build_config(str(ROOT / args.config))
    instances = {item["id"]: item for item in load_instances("bfcl", cfg.data_path)}
    if any(case_id not in instances for case_id in case_ids):
        raise ValueError("missing BFCL instance")
    client = LLMClient(cfg.llm)

    protocol = {
        "name": "coarse-shared-state-pilot-v1",
        "conditions": CONDITIONS,
        "targets": [case_id for case_id in case_ids if case_id in TARGETS],
        "controls": [case_id for case_id in case_ids if case_id in CONTROLS],
        "repeats": args.repeats,
        "model": cfg.llm.model_name,
        "planner_max_tokens": args.planner_max_tokens,
        "bfcl_tool_execution": "no_execution",
        "manual_state_fields": ["request_shape", "evidence_boundary", "binding_policy", "execution_status"],
        "manual_values_or_tool_calls": False,
        "inputs_sha256": {
            "config": _sha256(ROOT / args.config),
            "state": _sha256(state_path),
        },
    }
    records = []
    for repeat in range(1, args.repeats + 1):
        for case_id in case_ids:
            instance = instances[case_id]
            for condition in CONDITIONS:
                task_state = None
                if condition == "coarse_state":
                    task_state = {
                        "request_shape": state_definition["cases"][case_id],
                        **state_definition["common"],
                    }
                print(f"RUN repeat={repeat} case={case_id} condition={condition}", flush=True)
                try:
                    steps, planner_trace = _generate_structured_plan(
                        client,
                        instance,
                        max_tokens=args.planner_max_tokens,
                        task_state=task_state,
                    )
                    predicted, caller_traces, runtime = _run_contract(
                        instance,
                        steps,
                        "caller_contract",
                        client=client,
                        plan_source="generated_contract",
                        task_state=task_state,
                    )
                    record = {
                        "planner_valid": True,
                        "planner_error": None,
                        "planner_error_type": None,
                        "plan_steps": [step.prompt_context() for step in steps],
                        "predicted_calls": predicted,
                        "success": bfcl_ast_success(instance, predicted),
                        "caller_success_before_contract": bfcl_ast_success(
                            instance, runtime["predicted_before_contract"]
                        ),
                        "contract_accepted": runtime["contract_accepted"],
                        "contract_changed_episode": any(
                            trace["contract_would_change"] for trace in caller_traces
                        ),
                        "caller_traces": caller_traces,
                        "runtime_state": runtime["state"],
                        "planner_trace": planner_trace,
                    }
                except ValueError as exc:
                    planner_trace = getattr(exc, "trace", None)
                    if planner_trace is None:
                        raise
                    record = {
                        "planner_valid": False,
                        "planner_error": str(exc),
                        "planner_error_type": _planner_failure_kind(str(exc), planner_trace),
                        "plan_steps": None,
                        "predicted_calls": [],
                        "success": False,
                        "caller_success_before_contract": None,
                        "contract_accepted": False,
                        "contract_changed_episode": False,
                        "caller_traces": [],
                        "runtime_state": None,
                        "planner_trace": planner_trace,
                    }
                records.append({
                    "sample_id": case_id,
                    "group": "target" if case_id in TARGETS else "control",
                    "repeat": repeat,
                    "condition": condition,
                    "injected_state": task_state,
                    **record,
                })
                print(f"  planner_valid={record['planner_valid']} success={record['success']}", flush=True)

    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    summary = {}
    selected_groups = (
        (group, tuple(case_id for case_id in case_ids if case_id in members))
        for group, members in (("targets", TARGETS), ("controls", CONTROLS))
    )
    for group, ids in selected_groups:
        if not ids:
            continue
        summary[group] = {}
        for condition in CONDITIONS:
            rows = [row for row in records if row["sample_id"] in ids and row["condition"] == condition]
            summary[group][condition] = {
                "successes": sum(row["success"] for row in rows),
                "attempts": len(rows),
                "planner_valids": sum(row["planner_valid"] for row in rows),
                "contract_changed_episodes": sum(row["contract_changed_episode"] for row in rows),
            }
    for group, members in (("targets", TARGETS), ("controls", CONTROLS)):
        ids = tuple(case_id for case_id in case_ids if case_id in members)
        if not ids:
            continue
        summary[group]["paired"] = {
            "fixes": sum(
                not next(row["success"] for row in records if row["sample_id"] == case_id and row["repeat"] == repeat and row["condition"] == "no_state")
                and next(row["success"] for row in records if row["sample_id"] == case_id and row["repeat"] == repeat and row["condition"] == "coarse_state")
                for case_id in ids for repeat in range(1, args.repeats + 1)
            ),
            "regressions": sum(
                next(row["success"] for row in records if row["sample_id"] == case_id and row["repeat"] == repeat and row["condition"] == "no_state")
                and not next(row["success"] for row in records if row["sample_id"] == case_id and row["repeat"] == repeat and row["condition"] == "coarse_state")
                for case_id in ids for repeat in range(1, args.repeats + 1)
            ),
        }
    out.with_suffix(".summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    out.with_suffix(".protocol.json").write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
