"""Prepare a frozen BFCL split, or run the resumable paired evaluation on local Ollama."""
import argparse
import copy
import hashlib
import json
import msvcrt
import os
import random
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
WS = HERE.parents[1]
ROOT = WS / "tmp/evotool_latest_audit"
GENERAL = WS / "outputs/evotool_review/generalization"
RAW = GENERAL / "raw"
CASES = WS / "outputs/case_library_v4"
sys.path.insert(0, str(ROOT))
from router import ARMS, context, example_prompt, inspect, verify_data
from scripts.data.build_bfcl import extract_query, flatten_tools
from scripts.run_bfcl_multilevel_interventions import (
    StructuredPlanError, _generate_structured_plan, _run_contract, build_config,
)
from scripts.run_bfcl_state_case_combined import load_v4
from src.eval_bfcl_ast import bfcl_ast_success

CFG = ROOT / "configs/bfcl_aligned_evolution.yaml"
MODEL = "evotool-qwen3:8b"
DIGEST = "d4086d1a2305702c527154af5f05be9f5e8d9de00bf68a6a05694dce01324d79"
DEV_IDS = [f"bfcl_{n}" for n in (55, 109, 149, 29, 56, 44, 63, 58, 145, 27)]
MANIFEST = HERE / "protocol.json"
ARMS_ALL = (*ARMS, "direct")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf8").splitlines() if x.strip()]


def save(path, value):
    temp = path.with_suffix(".partial")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def shingles(query):
    words = re.findall(r"[a-z]+|NUMBER", re.sub(r"\d+(?:\.\d+)?", "NUMBER", query.lower()))
    return set(zip(words, words[1:], words[2:])) or {tuple(words)}


def prepare():
    original = ROOT / "data_schema/bfcl/samples.json"
    previous = GENERAL / "data/bfcl/samples.json"
    historical = read(original) + read(previous)
    dev = [next(t for t in historical if t["id"] == key) for key in DEV_IDS]
    files = sorted(RAW.glob("BFCL_v4_*.json"))
    bank = [CASES / name for name in ("success_cases.jsonl", "failure_cases.jsonl")]
    library = [r for path in bank for r in lines(path)]
    seen = [shingles(t["query"]) for t in historical]
    seen.extend(shingles(r["module_contexts"]["planner"]["inputs"]["user_task"]) for r in library)
    pool = [item for path in files for item in lines(path)]
    random.Random(20261212).shuffle(pool)
    candidates = []
    for r in pool:
        query = extract_query(r["question"])
        s = shingles(query)
        if any(len(s & old) / len(s | old) >= 0.65 for old in seen):
            continue
        seen.append(s)
        candidates.append(dict(id=r["id"], query=query, available_tools=flatten_tools(r["function"])))
        if len(candidates) == 100:
            break
    if len(candidates) != 100:
        raise RuntimeError(f"only {len(candidates)} eligible tasks")
    tasks = {t["id"]: {k: t[k] for k in ("id", "query", "available_tools")} for t in dev + candidates}
    sources = [Path(__file__), HERE / "router.py", original, previous, CFG, *files, *bank,
               *(RAW / "possible_answer" / p.name for p in files), CASES / "run_experiment.py",
               ROOT / "run.py", *sorted((ROOT / "src").rglob("*.py")),
               *(ROOT / "scripts" / name for name in ("run_bfcl_state_case_combined.py",
                    "run_bfcl_multilevel_interventions.py", "data/build_bfcl.py"))]
    protocol = dict(model=MODEL, digest=DIGEST, seed=20261212, near_duplicate_trigram_jaccard=0.65,
                    dev=DEV_IDS, test=[t["id"] for t in candidates], arms=ARMS_ALL,
                    model_temperature=0, planner_max_tokens=1536, direct_max_tokens=1536,
                    schema_baseline="base uses existing typed Planner and Caller contract",
                    best_fixed="highest dev AST total among five arms, tie by frozen arm order",
                    routes={i: inspect(t["query"], t["available_tools"]) for i,t in tasks.items()},
                    sha256={p.relative_to(WS).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources})
    # Only the scorer consumes ground truth. No label influences sampling or routing.
    gold = {t["id"]: t["gold_match"] for t in dev}
    for path in files:
        for r in lines(RAW / "possible_answer" / path.name):
            if r["id"] in tasks:
                gold[r["id"]] = r["ground_truth"]
    assert set(tasks) == set(gold) and all(gold.values())
    return protocol, tasks, library, gold


AuditClient = load_v4().AuditClient


class Client(AuditClient):
    def generate(self, messages, *args, **kwargs):
        messages = copy.deepcopy(messages)
        stage = self.stage
        if stage == "pipeline":
            stage = "planner" if "AVAILABLE_TOOLS_WITH_FULL_PARAMETER_SCHEMA" in messages[-1]["content"] else "caller"
        if stage in ("planner", "caller"):
            messages[0]["content"] += example_prompt(self.examples, stage)
        self.stage = stage
        try:
            return super().generate(messages, *args, **kwargs)
        finally:
            self.stage = "direct" if stage == "direct" else "pipeline"


def solve(client, task, features, arm, library):
    state, examples = context(arm, features, library)
    client.examples = examples
    client.stage = "direct" if arm == "direct" else "pipeline"
    events, calls, error, trace = [], [], None, {}
    if arm == "direct":
        parsed = client.generate_json([{"role":"system", "content":'Return JSON {"calls":[{"tool":"exact tool name","args":{}}]}. Produce all requested calls.'},
            {"role":"user", "content":json.dumps({k:task[k] for k in ("query","available_tools")}, ensure_ascii=False)}], max_tokens=1536)
        calls = parsed.get("calls", []) if isinstance(parsed, dict) else []
        if not isinstance(calls, list) or not all(isinstance(c,dict) and isinstance(c.get("args"),dict) for c in calls):
            calls, error = [], "invalid direct output"
    else:
        try:
            steps, plan = _generate_structured_plan(client, task, task_state=state)
            calls, callers, _ = _run_contract(task, steps, "caller_contract", client=client, task_state=state)
            trace = dict(plan=[s.prompt_context() for s in steps], callers=callers)
            if arm == "data":
                events = verify_data(task["query"], steps, calls, task["available_tools"])
        except StructuredPlanError as exc:
            error = str(exc)
            trace = exc.trace
    return dict(calls=calls, error=error, trace=trace, state=state, data_checks=events,
                case_ids=[r["case_id"] for r in examples])


def run(protocol, tasks, library, gold):
    tags = json.load(urlopen("http://127.0.0.1:11434/api/tags", timeout=5))["models"]
    assert any(r["name"] == MODEL and r["digest"] == DIGEST for r in tags), "model digest mismatch"
    cfg = build_config(str(CFG))
    assert cfg.llm.model_name == MODEL and cfg.llm.temperature == 0 and cfg.llm.base_url == "http://127.0.0.1:11434/v1"
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    lock = (out / "runner.lock").open("a+b")
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    client = Client(cfg.llm, out / "requests.jsonl")
    manifest_hash = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    for split in ("dev", "test"):
        for i in protocol[split]:
            arms = list(ARMS_ALL)
            random.Random("20261212:" + i).shuffle(arms)
            for arm in arms:
                dest = out / f"{i}.{arm}.json"
                if dest.exists():
                    assert read(dest)["protocol_sha256"] == manifest_hash
                    continue
                client.logs = []
                client.episode_key = f"{i}:{arm}"
                result = solve(client, tasks[i], protocol["routes"][i], arm, library)
                save(dest, dict(id=i, arm=arm, split=split, protocol_sha256=manifest_hash,
                     success=bfcl_ast_success({"gold_match":gold[i]}, result["calls"]),
                     request_count=len(client.logs), tokens=sum((r.get("usage") or {}).get("total_tokens",0) for r in client.logs),
                     truncated=sum(r.get("finish_reason")=="length" for r in client.logs),
                     seconds=sum(r["elapsed_seconds"] for r in client.logs), **result))
                print(split, i, arm, flush=True)
    lock.close()
    print("Completed all 660 episodes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "check", "run"])
    mode = parser.parse_args().mode
    protocol, tasks, library, gold = prepare()
    # Compare the same JSON representation, including tuples serialized as arrays.
    protocol = json.loads(json.dumps(protocol))
    if mode == "prepare" and not MANIFEST.exists():
        save(MANIFEST, protocol)
    if read(MANIFEST) != protocol:
        raise SystemExit("Frozen inputs or decisions changed. Use a new experiment directory.")
    print("Frozen test routes:", dict(Counter(protocol["routes"][i]["route"] for i in protocol["test"])), flush=True)
    if mode == "run":
        run(protocol, tasks, library, gold)
