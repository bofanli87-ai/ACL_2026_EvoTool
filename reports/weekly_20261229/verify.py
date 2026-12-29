"""Recompute the headline results from the published records. Standard library only."""
from pathlib import Path
import csv, json, math
from statistics import mean
from collections import defaultdict
D = Path(__file__).resolve().parent / "data"
def rows(tag):
    with (D / (tag + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))
def read(tag):
    return json.loads((D / (tag + ".json")).read_bytes())

b = rows("bfcl100")
assert len({r["task"] for r in b}) == len(b) == 100
assert [sum(int(r[k]) for r in b) for k in "direct previous residual memory protected head".split()] == [80,80,73,82,83,82]
wins = sum(r["protected"] > r["previous"] for r in b)
loss = sum(r["protected"] < r["previous"] for r in b)
assert (wins,loss) == (4,1)
p = 2*sum(math.comb(wins+loss,i) for i in range(loss+1))/2**(wins+loss)
assert p == 0.375
ex = [r for r in b if r["task"] != "live_multiple_624-160-4"]
assert [sum(int(r[k]) for r in ex) for k in ["protected","head"]] == [82,82]
print("BFCL wins/losses, exact p",wins,loss,p)
def key(row):
    return row["test"],row["method"],row["n"]
scores = defaultdict(dict)
for r in rows("scale_scores"):
    scores[key(r)+(r["seed"],)][r["id"]] = int(r["passed"])
groups = defaultdict(list)
for r in rows("per_seed"):
    v = scores[key(r)+(r["seed"],)]
    assert len(v) == {"cold":100,"local":64}[r["test"]]
    assert sum(v.values()) == int(r["passed"])
    groups[key(r)].append(int(r["passed"]))
assert len(groups)==20
for r in rows("curves"):
    v = groups[key(r)]
    assert len(v)==20 and mean(v)==float(r["passed"])
print("Scale groups verified",len(scores))
for code in ("04","06"):
    for arm in ("0","1"):
        items=[r for r in rows("binding"+code) if r["split"]=="test" and r["arm"]==arm]
        print("Binding",code,arm,len(items),{f:sum(r[f]=="True" for r in items) for f in ["decision","evidence","joint"]})
for code in ("02","03","04","05"):
    d=read("replay"+code)
    tasks=[k for k in d["tasks"] if k.startswith("test")]
    assert len(tasks)==9
    def score(k,i):
        return d["scores"][k+"_"+str(i)]
    if code=="05":
        pool=[score(k,i) for k in tasks for i in range(3)]
        assert [sum(r[f] for r in pool) for f in ("valid","ok","danger","lost","delete_loss")]==[8,7,14,9,8]
        for arm in range(4):
            correct=blocked=false=0
            for k in tasks:
                accepted=[i for i in range(3) if d["checks"][k+"_"+str(i)]["accept"][arm]]
                pick=accepted[0] if accepted else -1
                assert pick==d["selected"][k][arm]
                correct+=int(pick>=0 and score(k,pick)["ok"])
                for i in range(3):
                    blocked+=int(score(k,i)["danger"] and i not in accepted)
                    false+=int(score(k,i)["ok"] and i not in accepted)
            assert (correct,blocked,false)==(5,[13,14,13,14][arm],0)
            print("Protection",arm,correct,blocked,false)
        continue
    for arm in range(1,len(d["selected"][tasks[0]])+1):
        correct=gain=lost=0
        for k in tasks:
            pick=d["selected"][k][arm-1]
            if pick<0: continue
            selected=score(k,arm if pick else 0)
            correct+=selected["ok"]
            gain+=int(selected["ok"] and not score(k,0)["ok"])
            lost+=selected["lost"]
        assert correct=={"02":[7,7,7],"03":[3,3,6],"04":[4,5,4,5]}[code][arm-1]
        print("Replay",code,arm,"correct/fixes/lost",correct,gain,lost)
