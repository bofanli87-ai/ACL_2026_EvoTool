"""Build the fixed nested catalog experiment without generation."""
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from selection import features, messages, rank, route

HERE = Path(__file__).resolve().parent
V2 = HERE.parent/"router_v2_20261212"
RAW = HERE.parent/"evotool_review/generalization/raw"
ROOT = HERE.parents[1]/"tmp/evotool_latest_audit"
LEVELS = (0,5,10,20,50)
SEED = 20261213
CONTEXT = 16384
SOURCES = [HERE/f for f in ("selection.py","prepare.py","run.py")]
SOURCES += [V2/f for f in ("protocol.json","questions.json","labels.json","REVIEWED_SCORES.json")]
SOURCES += [ROOT/"src/eval_bfcl_ast.py",*sorted(RAW.glob("BFCL_v4_*.json"))]


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def signature(tool):
    return "".join(c for c in tool["name"].lower() if c.isalnum())


def build():
    prior = read(V2/"protocol.json")
    for name in ("labels","questions"):
        assert sha(V2/(name+".json"))==prior["hashes"][name]
    questions = [x for x in read(V2/"questions.json") if x["group"]=="natural"]
    assert len(questions)==100
    pool = {}
    for path in sorted(RAW.glob("BFCL_v4_*.json")):
        for line in path.read_text(encoding="utf8").splitlines():
            if not line.strip():
                continue
            for spec in json.loads(line)["function"]:
                tool = {k:spec[k] for k in ("name","description","parameters")}
                if signature(tool) and len(encoded(tool)) <= 1000:
                    pool.setdefault(signature(tool),tool)
    indexes = {k:set.union(*features(t)[:3]) for k,t in pool.items()}
    tasks = []
    for x in questions:
        key = x["id"]
        originals = [dict(name=t["name"],description=t["description"],parameters=t["parameter_schema"])
                     for t in x["available_tools"]]
        excluded = {signature(t) for t in originals}
        target = [set.union(*features(t)[:3]) for t in originals]
        def similarity(k):
            terms = indexes[k]
            return max(len(terms & doc)/max(1,len(terms | doc)) for doc in target)
        eligible = [k for k in pool if k not in excluded and all(
            pool[k]["description"]!=t["description"] and pool[k]["parameters"]!=t["parameters"]
            for t in originals)]
        rng = random.Random(f"{SEED}/{key}")
        rng.shuffle(eligible)
        hard = sorted(eligible,key=similarity,reverse=True)[:20]
        ordinary = [k for k in eligible if k not in hard][:30]
        added = []
        for j in range(10):
            added.extend(hard[j*2:j*2+2]+ordinary[j*3:j*3+3])
        assert len(set(added))==50
        # One random permutation shared across levels preserves relative order of existing cards.
        cards = originals + [pool[k] for k in added]
        order = list(range(len(cards)))
        rng.shuffle(order)
        tasks.append(dict(id=key,query=x["query"],cards=cards,order=order,original_count=len(originals)))
    return tasks


def catalog(task, level):
    return [task["cards"][j] for j in task["order"] if j<task["original_count"]+level]


def freeze():
    tasks = build()
    decisions = {}
    for level in LEVELS:
        sizes = []
        counts = Counter()
        for t in tasks:
            tools = catalog(t,level)
            assert len(tools)==len({signature(tool) for tool in tools})==t["original_count"]+level
            ranked = rank(t["query"],tools)
            arm, reason = route(ranked)
            counts[arm]+=1
            sizes.append(len(messages(t["query"],tools)[1]["content"].encode()))
            decisions[f"{t['id']}.{level}"] = dict(arm=arm,reason=reason,ranked=ranked)
        print(level,dict(counts),"max input bytes",max(sizes))
    prior = read(V2/"protocol.json")
    protocol = dict(model=prior["model"],digest=prior["digest"],seed=SEED,levels=LEVELS,
        context=CONTEXT,temperature=0,model_seed=42,think=False,call_tokens=1536,select_tokens=512,
        primary="Within each level paired strict AST, Router versus Direct. Compare again over all levels clustered by task.",
        secondary="Exact accepted V2 alternatives for three adjudicated cases, same rule for all arms. Report separately.",
        design="2 lexical neighbors + 3 random BFCL tools per five; nested; random order shared across levels. No execution.",
        selector="Top 12 lexical then LLM vote plus lexical top two. Preserve catalog order. Invalid vote falls back to Direct.",
        router="Precommitted to direct or selector before generation. Identical final prompts reuse Direct.",
        scoring="Exact registered names, local BFCL AST. Truncated calls fail; service failures remain missing.",
        hashes={str(p.relative_to(HERE.parents[1])):sha(p) for p in SOURCES},
        tasks_sha256=hashlib.sha256(encoded(tasks)).hexdigest(),decisions=decisions)
    for file,value in [("catalogs.json",tasks),("protocol.json",protocol)]:
        path = HERE/file
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(encoded(value))
        assert path.read_bytes()==encoded(value),file


if __name__=="__main__":
    freeze()
