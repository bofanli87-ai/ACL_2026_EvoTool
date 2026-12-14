"""Recount archived BFCL runs offline. Optionally rebuild the original Windows layout."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
V1 = OUT / "router_bfcl_20261212"
V2 = OUT / "router_v2_20261212"
TOOLS = OUT / "router_tools_20261213"


def read(path):
    return json.loads(path.read_bytes())


def check():
    for entry in (OUT / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        expected, name = entry.split("  ", 1)
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError(name)
    protocol = read(V1 / "protocol.json")
    rows = {}
    for path in (V1 / "results").glob("*.json"):
        item = read(path)
        if item["split"] == "test":
            rows.setdefault(item["id"], {})[item["arm"]] = item["success"]
    paired = {k: v for k, v in rows.items() if len(v) == 6}
    assert len(paired) == 98
    print("V1", len(paired), {k: sum(v[k] for v in paired.values()) for k in next(iter(paired.values()))})
    print("V1 router", sum(v[protocol["routes"][k]["route"]] for k, v in paired.items()))
    scores = read(V2 / "REVIEWED_SCORES.json")
    for group, count in [("bfcl", 100), ("synthetic", 150)]:
        for arm, expected in scores["scores"][group].items():
            if arm == "oracle":
                continue
            ids = [k for k in scores["reviewed"] if k.startswith("challenge_") == (group == "synthetic")]
            assert len(ids) == count
            assert sum(read(V2 / "results" / arm / f"{i}.{arm}.json")["success"] for i in ids) == expected[0]
            assert sum(scores["reviewed"][i][arm] for i in ids) == expected[1]
        print("V2", group, scores["scores"][group])
    for n in [0, 5, 10, 20, 50]:
        records = [read(p)["arms"] for p in (TOOLS / "results" / f"level_{n}").glob("*.pair.json")]
        assert len(records) == (99 if n >= 20 else 100)
        print(n, len(records), {k: [sum(r[k][s] for r in records) for s in ("ast", "reviewed")]
                                 for k in ("direct", "selector", "router")})


def export(workspace):
    # Never write back into the published run directories.
    workspace.mkdir(parents=True, exist_ok=False)
    repo = workspace / "tmp/evotool_latest_audit"
    for name in ("src", "scripts", "configs", "experiments", "data_schema", "bad_cases"):
        shutil.copytree(ROOT / name, repo / name, ignore=shutil.ignore_patterns("__pycache__", ".env*"))
    shutil.copy2(ROOT / "run.py", repo)
    for line in (OUT / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        _, name = line.split("  ", 1)
        target = workspace / name
        if target.parent.parent.name == "results" and target.parent.parent.parent.name in (V2.name, TOOLS.name):
            target = target.parent.parent / target.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    # Restore original byte-level line endings for protocol verification.
    for name, expected in read(V1 / "protocol.json")["sha256"].items():
        target = workspace / name
        raw = target.read_bytes()
        lf = raw.replace(b"\r\n", b"\n")
        for variant in (raw, lf, lf.replace(b"\n", b"\r\n")):
            if hashlib.sha256(variant).hexdigest() == expected:
                if variant != raw:
                    target.write_bytes(variant)
                break
        else:
            raise ValueError(name)
    # V2/V3 case tools run standalone. Keep the frozen V4 source unmodified for router validation.
    for directory in ("case_library_v2", "case_library_v3", "case_library_v4"):
        for script in (workspace / "outputs" / directory).glob("*.py"):
            raw = script.read_bytes()
            adapted = raw.replace(b"E:/langchain/MUSE/tmp/evotool_latest_audit", repo.resolve().as_posix().encode())
            if adapted != raw:
                if directory == "case_library_v4":
                    script = script.with_name("run_portable.py")
                script.write_bytes(adapted)
    print(workspace.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path, help="new directory outside this repository")
    args = parser.parse_args()
    check()
    if args.export:
        if ROOT in args.export.resolve().parents:
            parser.error("choose a directory outside the repository")
        export(args.export)
