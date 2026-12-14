"""Run, resume or audit the BFCL tool selection study. No tool is executed."""
import argparse
import json
import msvcrt
import random
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from prepare import HERE, ROOT, V2, LEVELS, catalog, encoded, read, sha
from selection import rank, route, shortlist, messages

sys.path.insert(0,str(ROOT))
from src.eval_bfcl_ast import bfcl_ast_success

API = "http://127.0.0.1:11434/api/"
OUT = HERE/"results"


def verify():
    protocol = read(HERE/"protocol.json")
    for path,expected in protocol["hashes"].items():
        if sha(HERE.parents[1]/path)!=expected:
            raise ValueError("Frozen source changed: "+path)
    if sha(HERE/"catalogs.json")!=protocol["tasks_sha256"]:
        raise ValueError("Catalog changed")
    tasks = read(HERE/"catalogs.json")
    assert len(tasks)==len({t["id"] for t in tasks})==100
    originals = {t["id"]:t for t in read(V2/"questions.json") if t["group"]=="natural"}
    for t in tasks:
        source = originals[t["id"]]
        assert t["query"]==source["query"]
        assert t["cards"][:t["original_count"]]==[
            dict(name=x["name"],description=x["description"],parameters=x["parameter_schema"])
            for x in source["available_tools"]]
        last = set()
        for n in LEVELS:
            tools = catalog(t,n)
            names = {x["name"] for x in tools}
            assert last < names and len(names)==len(tools)==t["original_count"]+n
            last = names
            ranked = rank(t["query"],tools)
            d = protocol["decisions"][f"{t['id']}.{n}"]
            assert encoded(d["ranked"])==encoded(ranked) and (d["arm"],d["reason"])==route(ranked)
    print("Verified 100 tasks, 500 paired conditions",flush=True)
    return protocol,tasks


def parse(text):
    try:
        data = json.loads(text)
        json.dumps(data,allow_nan=False)
        return data if isinstance(data,dict) else {}
    except ValueError:
        return {}


def calls(response):
    values = response["parsed"].get("calls")
    if not isinstance(values,list) or not all(isinstance(x,dict) and isinstance(x.get("tool"),str)
            and isinstance(x.get("args"),dict) for x in values):
        return []
    return values


def publish(path,value):
    tmp = path.with_suffix(".partial")
    tmp.write_bytes(encoded(value))
    for attempt in range(10):
        try:
            tmp.rename(path)
            return
        except PermissionError:
            if attempt==9:
                raise
            time.sleep(.3)


def request(payload):
    req = Request(API+"chat",data=encoded(payload),headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=300) as res:
        return json.load(res)


def generate(folder,key,stage,payload,stamp,audit,infer):
    path = folder/f"{key}.{stage}.json"
    if path.exists():
        row = read(path)
        assert row["protocol"]==stamp and row["payload"]==payload
    else:
        if audit:
            raise FileNotFoundError(path)
        start = time.monotonic()
        reply = infer(payload)
        if not reply.get("done") or reply.get("done_reason") not in ("stop","length"):
            raise RuntimeError(str(reply)[:250])
        if reply["prompt_eval_count"]+payload["options"]["num_predict"]>=payload["options"]["num_ctx"]:
            raise RuntimeError("Insufficient context margin: "+key)
        row = dict(protocol=stamp,payload=payload,reply=reply,seconds=time.monotonic()-start)
        publish(path,row)
    reply = row["reply"]
    truncated = reply["done_reason"]=="length"
    return dict(parsed={} if truncated else parse(reply["message"]["content"]),truncated=truncated,
                tokens=reply["prompt_eval_count"]+reply["eval_count"],seconds=row["seconds"])


def evaluate(t,n,p,stamp,folder,gold,reviewed,audit=False,infer=request):
    key = f"{t['id']}.{n}"
    d = p["decisions"][key]
    tools = catalog(t,n)
    query = t["query"]
    by_name = {x["name"]:x for x in tools}
    def ask(stage,subset):
        selecting = stage=="vote"
        body = dict(model=p["model"],format="json",think=p["think"],stream=False,
                    messages=messages(query,subset,selecting),
                    options=dict(num_ctx=p["context"],temperature=p["temperature"],seed=p["model_seed"],
                                 num_predict=p["select_tokens" if selecting else "call_tokens"]))
        return generate(folder,key,stage,body,stamp,audit,infer)

    direct = ask("direct",tools)
    candidates = [by_name[name] for name,_ in d["ranked"][:12]]
    vote = ask("vote",candidates)
    chosen,valid = shortlist(tools,d["ranked"],vote["parsed"])
    filtered = direct if chosen==tools else ask("selected",chosen)
    # Only scoring below this point has access to the required tool set and accepted answers.
    required = {next(iter(x)) for x in gold}
    retained = {x["name"] for x in chosen}
    def result(answer,extra=None):
        pred = calls(answer)
        names = [x["tool"] for x in pred]
        strict = bfcl_ast_success({"gold_match":gold},pred)
        accepted = bool(reviewed and sorted(map(encoded,pred))==sorted(map(encoded,reviewed)))
        usage = [answer] if extra is None else [answer,extra]
        return dict(calls=pred,ast=strict,reviewed=strict or accepted,
                    tool_set=set(names)==required,tool_multiset=Counter(names)==Counter(next(iter(x)) for x in gold),
                    distractors=sorted(set(names)&(by_name.keys()-required)),unknown=sorted(set(names)-by_name.keys()),
                    missing=sorted(required-set(names)),requests=len(usage),tokens=sum(x["tokens"] for x in usage),
                    seconds=sum(x["seconds"] for x in usage),truncated=any(x["truncated"] for x in usage))
    arms = dict(direct=result(direct),selector=result(filtered,vote))
    arms["router"] = arms[d["arm"]]
    record = dict(protocol=stamp,id=t["id"],level=n,route=d["arm"],reason=d["reason"],
                  retrieved=[x["name"] for x in candidates],vote_valid=valid,vote=vote["parsed"],
                  retained=sorted(retained),full_recall=required<=retained,
                  retrieval_recall=required<={x["name"] for x in candidates},
                  reused_direct=chosen==tools,arms=arms)
    path = folder/f"{key}.pair.json"
    if path.exists():
        assert read(path)==record,path
    elif audit:
        raise FileNotFoundError(path)
    else:
        publish(path,record)
    return record


def ready(p):
    tags = json.load(urlopen(API+"tags",timeout=8))["models"]
    if not any(x["name"]==p["model"] and x["digest"]==p["digest"] for x in tags):
        raise RuntimeError("Ollama model digest mismatch")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["check","run","audit"])
    mode = parser.parse_args().mode
    p,tasks = verify()
    if mode=="check":
        return
    audit = mode=="audit"
    if not audit:
        ready(p)
    gold = read(V2/"labels.json")
    decisions = read(V2/"REVIEWED_SCORES.json")["decisions"]
    stamp = sha(HERE/"protocol.json")
    schedule = [(t,n) for n in LEVELS for t in tasks]
    random.Random(p["seed"]).shuffle(schedule)
    OUT.mkdir(exist_ok=True)
    with (OUT/"runner.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        completed = []
        for attempt in range(1 if audit else 2):
            retry = []
            for t,n in schedule:
                key = t["id"]
                try:
                    pair = evaluate(t,n,p,stamp,OUT,gold[key],decisions.get(key,{}).get("accepted_calls"),audit)
                except FileNotFoundError as exc:
                    if not audit:
                        raise
                    print("Missing",exc)
                    retry.append((t,n))
                    continue
                except (URLError,TimeoutError,ConnectionError) as exc:
                    if isinstance(exc,HTTPError) and exc.code<500 and exc.code!=429:
                        raise
                    error = exc.read().decode(errors="replace")[:500] if isinstance(exc,HTTPError) else str(exc)
                    with (OUT/"errors.jsonl").open("ab") as stream:
                        stream.write(encoded(dict(id=key,level=n,error=error,time=time.time()))+b"\n")
                    retry.append((t,n))
                    print("Deferred",key,n,error,flush=True)
                    continue
                completed.append(pair)
                if not audit:
                    print(len(completed),"/500",key,n,flush=True)
            schedule = retry
            if not schedule:
                break
        assert sha(HERE/"protocol.json")==stamp
        print("Completed",len(completed),"pending",len(schedule))
        print("Truncated stages", [path.name for path in OUT.glob("*.json")
              if not path.name.endswith(".pair.json") and read(path)["reply"]["done_reason"]=="length"])
        print("Invalid votes",sum(not x["vote_valid"] for x in completed))
        if schedule:
            raise SystemExit(2)
        assert len(completed)==len(list(OUT.glob("*.pair.json")))==500
        assert len(list(OUT.glob("*.json")))==2000-sum(x["reused_direct"] for x in completed)


if __name__=="__main__":
    main()
