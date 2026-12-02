"""Regression check for Caller-only repairs on the final 30 BFCL episodes.

The recorded final-3ep plan and selected tool sequence are frozen.  Only Caller is
rerun, which makes fixes and regressions attributable to the Caller specification.
This is post-hoc validation because the five failures were already inspected.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run import build_config
from src.benchmarks import load_instances
from src.bfcl_error_analysis import diagnose_bfcl
from src.eval_bfcl_ast import bfcl_ast_success
from src.llm.client import LLMClient
from src.prompts import INITIAL_CALLER
from scripts.run_bfcl_targeted_interventions import (
    CALLER_RULES,
    G15_CALLER,
    TracingClient,
    _load_rows,
    _run_frozen_caller,
)


CANDIDATES = {
    "initial_rollback": INITIAL_CALLER,
    "entity_fidelity": G15_CALLER + " " + CALLER_RULES["bfcl_149"],
    "optional_default": G15_CALLER + " " + CALLER_RULES["bfcl_29"],
    "entity_optional": (
        G15_CALLER + " " + CALLER_RULES["bfcl_149"] + " "
        + CALLER_RULES["bfcl_29"]
    ),
    "all_targeted_rules": G15_CALLER + " " + " ".join(CALLER_RULES.values()),
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/bfcl_aligned_evolution.yaml")
    parser.add_argument("--episodes", default="results/aligned_comparison_3ep/evolution.episodes.jsonl")
    parser.add_argument("--candidates", nargs="+", choices=sorted(CANDIDATES), required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"refusing to overwrite existing output: {out}")

    cfg = build_config(str(ROOT / args.config))
    inner = LLMClient(cfg.llm)
    client = TracingClient(inner)
    instances = {x["id"]: x for x in load_instances("bfcl", cfg.data_path)}
    baseline = _load_rows(ROOT / args.episodes)
    sample_ids = list(baseline)
    records = []

    for candidate in args.candidates:
        spec = CANDIDATES[candidate]
        for sample_id in sample_ids:
            row = baseline[sample_id]
            instance = instances[sample_id]
            start = len(client.calls)
            print(f"RUN {candidate} {sample_id}", flush=True)
            plan, predicted, traces = _run_frozen_caller(
                client, instance, row, spec)
            success = bfcl_ast_success(instance, predicted)
            records.append({
                "sample_id": sample_id,
                "candidate": candidate,
                "post_hoc_diagnostic": True,
                "frozen_plan": True,
                "frozen_selected_tools": True,
                "baseline_success": bool(row.get("success")),
                "success": success,
                "changed": success != bool(row.get("success")),
                "plan": plan,
                "predicted_calls": predicted,
                "gold_calls": instance.get("gold_match"),
                "caller_prompt": spec,
                "caller_traces": traces,
                "error_analysis": diagnose_bfcl(instance, predicted, traces),
                "llm_calls": client.calls[start:],
            })
            print(f"  baseline={row.get('success')} candidate={success}", flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    results = {}
    for candidate in args.candidates:
        selected = [r for r in records if r["candidate"] == candidate]
        fixes = [r["sample_id"] for r in selected
                 if not r["baseline_success"] and r["success"]]
        regressions = [r["sample_id"] for r in selected
                       if r["baseline_success"] and not r["success"]]
        results[candidate] = {
            "success_count": sum(r["success"] for r in selected),
            "total": len(selected),
            "fixes": fixes,
            "regressions": regressions,
            "net_delta": len(fixes) - len(regressions),
            "preservation_rate_on_original_25": round(
                100 * (25 - len(regressions)) / 25, 2),
        }
    summary = {
        "post_hoc_diagnostic": True,
        "model": cfg.llm.model_name,
        "temperature": cfg.llm.temperature,
        "baseline_success_count": sum(bool(r.get("success")) for r in baseline.values()),
        "frozen_plan_and_tools": True,
        "total_tokens": inner.total_tokens,
        "results": results,
    }
    summary_path = out.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print(f"saved -> {out}", flush=True)
    print(f"summary -> {summary_path}", flush=True)


if __name__ == "__main__":
    main()
