#!/usr/bin/env python3
"""Large-document regression benchmark: production structured PDF job (engine called directly, one fresh child per case)
for two trees. Same inputs, sequential, MemAvailable gate 8 GiB. usage: bench_candidate.py DATA_DIR base=TREE cand=TREE [--out f]"""
import json, subprocess, sys, time, pathlib
CHILD = r'''
import sys, json, time, resource, collections
from app.core.jobs import compare_structured_pdf_files
t = time.monotonic()
try:
    r = compare_structured_pdf_files(sys.argv[1], sys.argv[2])
    stage = (r.get("semantic_stage") or {}).get("status")
    rows = r["alignments"]
    out = {"result": stage or "OK", "alignments": len(rows),
           "categories": dict(collections.Counter(x["category"] for x in rows)),
           "table_diffs": sum(len(x.get("table_diffs") or []) for x in rows),
           "cross_node_tables": sum(1 for x in rows for t_ in (x.get("table_diffs") or []) if t_.get("new_node_id")),
           "moved_text_rows": sum(1 for x in rows if x.get("moved_text"))}
except Exception as e:
    out = {"result": type(e).__name__, "detail": str(e)[:140]}
out["wall_s"] = round(time.monotonic() - t, 2)
out["peak_rss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
print(json.dumps(out))
'''
def avail():
    return next(int(l.split()[1]) for l in open("/proc/meminfo") if l.startswith("MemAvailable"))
data = pathlib.Path(sys.argv[1]); trees = dict(a.split("=", 1) for a in sys.argv[2:4])
man = json.loads((data / "MANIFEST.json").read_text()); res = {}
for pair in ["synth_10", "synth_25", "synth_50", "synth_100", "synth_500", "real_50", "real_100", "real_200"]:
    if pair not in man: continue
    for name, tree in trees.items():
        if avail() < 8 * 1024 * 1024: res[f"{pair}/{name}"] = {"result": "SKIPPED_RAM"}; continue
        try:
            p = subprocess.run([sys.executable, "-c", CHILD, str(data / man[pair]["old"]), str(data / man[pair]["new"])], cwd=tree,
                               env={"PYTHONPATH": tree, "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=600)
            res[f"{pair}/{name}"] = json.loads(p.stdout.splitlines()[-1]) if p.returncode == 0 else {"result": "CRASH", "detail": p.stderr[-200:]}
        except subprocess.TimeoutExpired:
            res[f"{pair}/{name}"] = {"result": "TIMEOUT_600s"}
        print(pair, name, json.dumps(res[f"{pair}/{name}"]), flush=True)
if "--out" in sys.argv: pathlib.Path(sys.argv[sys.argv.index("--out") + 1]).write_text(json.dumps(res, indent=1))
