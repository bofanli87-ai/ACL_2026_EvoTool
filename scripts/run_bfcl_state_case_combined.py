"""Five-case pilot: coarse shared state plus fixed V4 success/failure examples."""

from __future__ import annotations

import argparse
import copy
from dataclasses import replace
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]
V4_DIR = WORKSPACE / "outputs" / "case_library_v4"
sys.path.insert(0, str(ROOT))

from run import build_config
from src.benchmarks import load_instances
from src.eval_bfcl_ast import bfcl_ast_success
from src.policy import modules
from src.policy.structured_contract import ArgumentReference
from scripts.run_bfcl_coarse_shared_state_pilot import TARGETS, _validate_annotations
from scripts.run_bfcl_multilevel_interventions import (
    _generate_structured_plan,
    _planner_failure_kind,
    _run_contract,
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def load_v4():
    spec = importlib.util.spec_from_file_location("v4_combined_runner", V4_DIR / "run_experiment.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load V4 runner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def add_query_anchor_fallbacks(steps, query: str):
    """BFCL-only fallback from a source-grounded search ingredient; never use gold."""
    by_id = {step.step_id: step for step in steps}
    updated = []
    events = []
    for step in steps:
        refs = dict(step.argument_refs)
        for field, ref in step.argument_refs.items():
            source = by_id.get(ref.step_id)
            if (field != "recipe" or not ref.path.startswith("output.")
                    or ref.has_fallback
                    or source is None or source.tool != "recipe_search"):
                continue
            anchor = source.locked_args.get("ingredient")
            span = source.source_spans.get("ingredient")
            if (not isinstance(anchor, str) or not isinstance(span, str)
                    or anchor.casefold() != span.casefold()
                    or anchor.casefold() not in query.casefold()):
                continue
            refs[field] = ArgumentReference(step_id=ref.step_id, path=ref.path, fallback=anchor)
            events.append({"step_id": step.step_id, "field": field,
                           "source_step_id": source.step_id, "source_field": "ingredient",
                           "source_span": span, "fallback": anchor, "provenance": "query_anchor"})
        updated.append(replace(step, argument_refs=refs) if refs != step.argument_refs else step)
    return updated, events


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--planner-max-tokens", type=int, default=1536)
    parser.add_argument("--cases", nargs="+", choices=TARGETS, default=list(TARGETS))
    parser.add_argument("--query-anchor-fallback", action="store_true")
    parser.add_argument("--without-state", action="store_true")
    parser.add_argument("--without-cases", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1:
        raise SystemExit("--repeats must be positive")
    case_ids = tuple(args.cases)
    if len(set(case_ids)) != len(case_ids):
        raise SystemExit("--cases must be unique")
    if args.query_anchor_fallback and case_ids != ("bfcl_56",):
        raise SystemExit("query-anchor fallback is limited to bfcl_56 in this pilot")
    out = Path(args.out).resolve()
    if out.exists():
        raise SystemExit(f"refusing to overwrite {out}")
    out.mkdir(parents=True)

    v4 = load_v4()
    state_path = ROOT / "experiments/multilevel_intervention/coarse_shared_state.json"
    state_definition = json.loads(state_path.read_text(encoding="utf-8"))
    _validate_annotations(state_definition, case_ids)
    case_files = (V4_DIR / "failure_cases.jsonl", V4_DIR / "success_cases.jsonl")
    cases = [json.loads(line) for path in case_files for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cfg_path = ROOT / "configs/bfcl_aligned_evolution.yaml"
    cfg = build_config(str(cfg_path))
    instances = {item["id"]: item for item in load_instances("bfcl", cfg.data_path)}
    sources = [Path(__file__), ROOT / "scripts/run_bfcl_coarse_shared_state_pilot.py",
               ROOT / "scripts/run_bfcl_multilevel_interventions.py", ROOT / "src/policy/shared_state.py",
               ROOT / "src/policy/structured_contract.py", ROOT / "src/policy/modules.py",
               ROOT / "src/llm/client.py", cfg_path, state_path,
               V4_DIR / "run_experiment.py", V4_DIR / "selection_manifest.json", *case_files]
    selections = {
        case_id: ([] if args.without_cases else v4.select(cases, case_id, "D_combined"))
        for case_id in case_ids
    }
    for case_id, selected in selections.items():
        if not args.without_cases and (len(selected) != 2 or {row["outcome"] for row in selected} != {"success", "failure"}):
            raise ValueError(f"expected one success and one failure case for {case_id}")
    previews = {case_id: {
        "selected_case_ids": [row["case_id"] for row in selected],
        "planner": ("" if args.without_cases else v4.render(selected, "D_combined", "planner")),
        "caller": ("" if args.without_cases else v4.render(selected, "D_combined", "caller")),
    } for case_id, selected in selections.items()}
    condition = ("case_only" if args.without_state else
                 "state_only" if args.without_cases else "state_plus_cases")
    write_json(out / "case_prompt_previews.json", previews)
    write_json(out / "protocol.json", {
        "name": "bfcl-state-case-query-anchor-pilot-v2", "cases": list(case_ids),
        "repeats": args.repeats, "condition": condition,
        "model": cfg.llm.model_name, "temperature": cfg.llm.temperature,
        "planner_max_tokens": args.planner_max_tokens, "bfcl_tool_execution": "no_execution",
        "automatic_planstep": True, "caller_schema": True, "runtime_contract": True,
        "manual_state": not args.without_state,
        "manual_case_routing": not args.without_cases,
        "cases_in_planner_and_caller": not args.without_cases,
        "state_in_planner_and_caller": not args.without_state,
        "query_anchor_fallback": args.query_anchor_fallback,
        "fallback_rule": ("For bfcl_56 only: if a recipe argument references any "
                          "recipe_search output.* path "
                          "without fallback, copy a query-grounded recipe_search.locked_args.ingredient "
                          "as fallback; no gold labels or tool outputs are consulted."
                          if args.query_anchor_fallback else None),
        "inputs_sha256": {str(path): sha256(path) for path in sources},
    })

    class AuditClient(v4.AuditClient):
        planner_context = ""

        def generate_json_with_trace(self, messages, max_tokens=None):
            enriched = copy.deepcopy(messages)
            if self.stage == "planner":
                enriched[0]["content"] += self.planner_context
            return super().generate_json_with_trace(enriched, max_tokens=max_tokens)

    client = AuditClient(cfg.llm, out / "llm_calls.jsonl")
    original_caller = modules.run_caller
    current_caller_context = ""

    def run_caller_with_case(*call_args, **kwargs):
        client.stage = "caller"
        enriched = list(call_args)
        enriched[4] += current_caller_context
        return original_caller(*enriched, **kwargs)

    records = []
    with patch.object(modules, "run_caller", run_caller_with_case):
        for repeat in range(1, args.repeats + 1):
            for case_id in case_ids:
                selected = selections[case_id]
                state = (None if args.without_state else
                         {"request_shape": state_definition["cases"][case_id], **state_definition["common"]})
                client.planner_context = previews[case_id]["planner"]
                current_caller_context = previews[case_id]["caller"]
                client.episode_key = f"{case_id}:{condition}:r{repeat}"
                client.logs = []
                client.stage = "planner"
                print(f"RUN {client.episode_key}", flush=True)
                try:
                    steps, planner_trace = _generate_structured_plan(
                        client, instances[case_id], max_tokens=args.planner_max_tokens, task_state=state,
                    )
                    fallback_events = []
                    if args.query_anchor_fallback:
                        steps, fallback_events = add_query_anchor_fallbacks(steps, instances[case_id]["query"])
                    predicted, caller_traces, runtime = _run_contract(
                        instances[case_id], steps, "caller_contract", client=client,
                        plan_source="generated_contract", task_state=state,
                    )
                    result = {
                        "planner_valid": True, "planner_error": None, "planner_error_type": None,
                        "plan_steps": [step.prompt_context() for step in steps],
                        "predicted_calls": predicted, "success": bfcl_ast_success(instances[case_id], predicted),
                        "caller_success_before_contract": bfcl_ast_success(
                            instances[case_id], runtime["predicted_before_contract"]),
                        "contract_accepted": runtime["contract_accepted"],
                        "contract_changed_episode": any(t["contract_would_change"] for t in caller_traces),
                        "caller_traces": caller_traces, "runtime_state": runtime["state"],
                        "planner_trace": planner_trace, "fallback_events": fallback_events,
                    }
                except ValueError as exc:
                    planner_trace = getattr(exc, "trace", None)
                    if planner_trace is None:
                        raise
                    result = {
                        "planner_valid": False, "planner_error": str(exc),
                        "planner_error_type": _planner_failure_kind(str(exc), planner_trace),
                        "plan_steps": None, "predicted_calls": [], "success": False,
                        "caller_success_before_contract": None, "contract_accepted": False,
                        "contract_changed_episode": False, "caller_traces": [],
                        "runtime_state": None, "planner_trace": planner_trace,
                        "fallback_events": [],
                    }
                row = {"sample_id": case_id, "repeat": repeat,
                       "condition": condition,
                       "selected_case_ids": previews[case_id]["selected_case_ids"],
                       "injected_state": state, "llm_calls": len(client.logs),
                       "truncated_calls": sum(log.get("finish_reason") == "length" for log in client.logs),
                       **result}
                if row["truncated_calls"]:
                    raise RuntimeError(f"truncated model output: {client.episode_key}")
                records.append(row)
                with (out / "episodes.jsonl").open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                write_json(out / "summary.json", {
                    "completed": len(records), "successes": sum(r["success"] for r in records),
                    "planner_valids": sum(r["planner_valid"] for r in records),
                    "contract_changed_episodes": sum(r["contract_changed_episode"] for r in records),
                    "by_case": {cid: {"successes": sum(r["success"] for r in records if r["sample_id"] == cid),
                                      "attempts": sum(r["sample_id"] == cid for r in records)} for cid in case_ids},
                })
                print(f"DONE {client.episode_key} planner_valid={row['planner_valid']} success={row['success']}", flush=True)


if __name__ == "__main__":
    main()
