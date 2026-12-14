"""Frozen Direct-first experiment. Run from the workspace with Python -B."""
import argparse
import hashlib
import json
import msvcrt
import os
import random
import runpy
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen

from experts import ARMS, PROMPTS, arithmetic, pre_route, repair, route, validate
from special import generate

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "router_bfcl_20261212"
sys.path.insert(0,str(OLD))
old = SimpleNamespace(**runpy.run_path(str(OLD / "run.py")))
from openai import APIConnectionError, APIStatusError
from src.llm.client import _parse_json

OUT = HERE / "results"
SEED = 20261213
SYSTEM = 'Return JSON {"calls":[{"tool":"exact tool name","args":{}}]}. Produce all requested calls.'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,allow_nan=False).encode("utf8")


def publish(path, obj):
    temp = path.with_suffix(".partial")
    temp.write_bytes(encode(obj))
    for attempt in range(10):
        try:
            temp.rename(path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(.3)


def build():
    prior, tasks, library, _ = old.prepare()
    assert json.loads(json.dumps(prior)) == old.read(old.MANIFEST)
    seen = [old.shingles(x["query"]) for x in tasks.values()]
    for path in [old.ROOT/"data_schema/bfcl/samples.json", old.GENERAL/"data/bfcl/samples.json"]:
        seen.extend(old.shingles(x["query"]) for x in old.read(path))
    seen.extend(old.shingles(x["module_contexts"]["planner"]["inputs"]["user_task"]) for x in library)
    files = sorted(old.RAW.glob("BFCL_v4_*.json"))
    pool = [x for f in files for x in old.lines(f)]
    random.Random(SEED).shuffle(pool)
    items = []
    for x in pool:
        q = old.extract_query(x["question"])
        grams = old.shingles(q)
        if any(len(grams & prev)/len(grams | prev) >= .65 for prev in seen):
            continue
        seen.append(grams)
        items.append(dict(id=x["id"],query=q,available_tools=old.flatten_tools(x["function"]),group="natural"))
        if len(items)==100:
            break
    assert len(items)==100 and not set(tasks).intersection(x["id"] for x in items)
    labels = {x["id"]:x["ground_truth"] for f in files for x in old.lines(old.RAW/"possible_answer"/f.name)}
    gold = {x["id"]:labels[x["id"]] for x in items}
    for task, answer in generate(old.flatten_tools):
        items.append(task)
        gold[task["id"]] = answer
    assert len(items)==len(gold)==250 and all(gold.values())
    assert len({encode(visible(x)) for x in items})==250
    sources = [HERE/name for name in ("experiment.py","experts.py","special.py")]
    sources += [old.MANIFEST,OLD/"run.py",OLD/"router.py"]
    protocol = dict(seed=SEED,model=old.MODEL,digest=old.DIGEST,temperature=0,max_tokens=1536,
        arms=list(ARMS),primary="router vs direct on 100 new local BFCL tasks; paired AST",
        controls="schema and generic review; oracle excludes generic review",
        challenge="150 authored static fixtures; report by family separately; no live execution",
        routing="pre_route then route on raw draft; select before reviews; invalid review falls back to schema draft",
        missing="outages are missing; truncated drafts are empty; invalid reviews retain a valid schema draft",
        source_sha256={str(f.relative_to(HERE.parent)):digest(f) for f in sources},
        pre_routes={x["id"]:list(pre_route(visible(x))) for x in items},
        hashes={name:hashlib.sha256(encode(value)).hexdigest() for name,value in
                [("questions",items),("labels",gold)]})
    return protocol,items,gold


def visible(task):
    return {k:task[k] for k in ("query","available_tools","history") if k in task}


def parse(text):
    calls = _parse_json(text).get("calls")
    if not isinstance(calls,list) or not all(isinstance(c,dict) and isinstance(c.get("tool"),str)
            and isinstance(c.get("args"),dict) for c in calls):
        return []
    try:
        encode(calls)
    except ValueError:
        return []
    return calls


def prompt(task, arm, draft):
    message = SYSTEM
    payload = dict(task)
    if arm != "direct":
        message += " Review the draft. " + PROMPTS[arm] + " Keep correct calls unchanged. Return the full final call list."
        payload["draft"] = draft
        payload["schema_issues"] = validate(draft,task["available_tools"])
        if arm=="data":
            payload["conversion_facts"] = arithmetic(task["query"])
    return [{"role":"system","content":message},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}]


def run_task(task, gold, directory, fingerprint, infer, audit=False):
    key = task["id"]
    view = visible(task)
    tools = view["available_tools"]
    results = {}

    def record(arm, draft, decision=None):
        path = directory/f"{key}.{arm}.json"
        if path.exists():
            row = old.read(path)
        else:
            usage = dict(tokens=0,seconds=0,requests=0,truncated=False)
            if arm == "schema":
                candidate = repair(draft,tools)
            else:
                text,usage = infer(key,arm,prompt(view,arm,draft))
                candidate = [] if usage["truncated"] else parse(text)
            issues = validate(candidate,tools)
            fallback = arm in PROMPTS and bool(issues) and not validate(draft,tools)
            calls = draft if fallback else candidate
            row = dict(id=key,arm=arm,protocol=fingerprint,calls=calls,candidate=candidate,
                       issues=issues,fallback=fallback,usage=usage,decision=decision,
                       success=old.bfcl_ast_success({"gold_match":gold},calls))
            publish(path,row)
        assert (row["id"],row["arm"],row["protocol"],row["decision"]) == (key,arm,fingerprint,decision)
        assert row["success"]==old.bfcl_ast_success({"gold_match":gold},row["calls"])
        results[arm] = row

    record("direct",[])
    draft = results["direct"]["calls"]
    decision = list(route(view,draft))
    record("schema",draft,decision)
    arms = list(PROMPTS)
    random.Random(str(SEED)+key).shuffle(arms)
    interrupted = None
    for arm in arms:
        try:
            record(arm,results["schema"]["calls"])
        except (APIConnectionError,APIStatusError) as exc:
            if isinstance(exc,APIStatusError) and exc.status_code<500 and exc.status_code!=429:
                raise
            interrupted = exc
    chosen = decision[0]
    if chosen in results:
        selected = results[chosen]
        billed = [results["direct"]] + ([selected] if chosen in PROMPTS else [])
        routed = dict(id=key,arm="router",decision=decision,protocol=fingerprint,
                      calls=selected["calls"],success=selected["success"],fallback=selected["fallback"],
                      usage={k:sum(x["usage"][k] for x in billed) for k in ("tokens","seconds","requests")})
        target = directory/f"{key}.router.json"
        if target.exists():
            assert old.read(target)==routed
        elif audit:
            raise FileNotFoundError(target)
        else:
            publish(target,routed)
    if interrupted:
        raise interrupted
    return results


def execute(items, gold, fingerprint, audit):
    OUT.mkdir(exist_ok=True)
    if not audit:
        tags = json.load(urlopen("http://127.0.0.1:11434/api/tags",timeout=5))["models"]
        assert any(x["name"]==old.MODEL and x["digest"]==old.DIGEST for x in tags)
        cfg = old.build_config(str(old.CFG)).llm
        assert cfg.base_url=="http://127.0.0.1:11434/v1" and cfg.temperature==0 and cfg.model_name==old.MODEL
        client = old.AuditClient(cfg,OUT/"requests.jsonl")

    def infer(key,arm,messages):
        if audit:
            raise FileNotFoundError(key+":"+arm)
        client.stage = arm
        client.episode_key = key+":"+arm
        client.logs = []
        text = client.generate(messages,max_tokens=1536,json_mode=True)
        log = client.logs[-1]
        return text,dict(tokens=log["usage"]["total_tokens"],seconds=log["elapsed_seconds"],
                         requests=1,truncated=log["finish_reason"]=="length")

    pending = items
    for attempt in range(1 if audit else 2):
        deferred = []
        for task in pending:
            key = task["id"]
            try:
                run_task(task,gold[key],OUT,fingerprint,infer,audit)
            except (APIConnectionError,APIStatusError,FileNotFoundError) as exc:
                if isinstance(exc,FileNotFoundError) and not audit:
                    raise
                if isinstance(exc,APIStatusError) and exc.status_code<500 and exc.status_code!=429:
                    raise
                print("Pending",key,str(exc)[:180],flush=True)
                deferred.append(task)
                continue
            if not audit:
                print("Complete",key,flush=True)
        pending = deferred
        if not pending:
            break
    expected = {f"{x['id']}.{arm}.json" for x in items for arm in (*ARMS,"router")}
    actual = {f.name for f in OUT.glob("*.json")}
    assert not actual-expected
    print("Saved",len(actual),"/",len(expected),"missing",sorted(expected-actual)[:20])
    if pending or actual!=expected:
        raise SystemExit(2)
    logs = old.lines(OUT/"requests.jsonl")
    print("Request outcomes including retries",Counter(x.get("finish_reason","error") for x in logs))
    print("Routes",Counter(old.read(f)["decision"][0] for f in OUT.glob("*.schema.json")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["prepare","check","run","audit"])
    mode = parser.parse_args().mode
    protocol,items,gold = build()
    for name,value in [("questions",items),("labels",gold),("protocol",protocol)]:
        path = HERE/(name+".json")
        if mode=="prepare" and not path.exists():
            publish(path,value)
        if path.read_bytes()!=encode(value):
            raise SystemExit("Frozen input mismatch: "+name)
    print(Counter(x["group"] for x in items))
    for natural in (True,False):
        print("BFCL" if natural else "Synthetic",Counter(pre_route(visible(x))[0] for x in items
              if (x["group"]=="natural")==natural))
    if mode in ("run","audit"):
        with (HERE/"runner.lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            execute(items,gold,digest(HERE/"protocol.json"),mode=="audit")


if __name__=="__main__":
    main()
