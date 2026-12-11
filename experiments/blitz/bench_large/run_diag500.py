"""Cause of 500p table loss: rerun 500p with the parser-local MAX_PARSE_TABLE_CELLS (hard-coded 4000 in app/parsers/contract_parser.py) raised in the child only."""
import json, os, pickle, subprocess, sys
from pathlib import Path
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H))
import analyze_final as A
S = "/tmp/claude-1000/s/042016737737/scratchpad"; PY = "/home/truien/contract-diff/.venv/bin/python"
TREES = {"old": f"{S}/wtOld", "new": f"{S}/wtNew"}
sets = {"final500": (H / "data/final/synth_500_old.pdf", H / "data/final/synth_500_new.pdf", H / "data/final/synth_500_truth.json"),
        "earlier500": (H / "data/synth_500_old.pdf", H / "data/synth_500_new.pdf", H / "data/synth_500_truth.json")}
out = {}
for ds, (o, n, tr) in sets.items():
    for tree, repo in TREES.items():
        for cells in ("", "4000000"):
            env = {**os.environ, "REPO": repo}
            if cells: env["PARSE_CELLS"] = cells
            pk = f"{S}/dg.pkl"; js = f"{S}/dg.json"
            subprocess.run([PY, str(H / "bench_final_child.py"), "raised", str(o), str(n), js, "--keep", pk], env=env, check=True,
                           preexec_fn=lambda: __import__("resource").setrlimit(__import__("resource").RLIMIT_AS, (12 << 30, 12 << 30)))
            d = json.load(open(js)); res = pickle.load(open(pk, "rb"))
            a = A.analyze_synth(res, json.load(open(tr))["truth"])
            key = f"{ds}.{tree}.parse_cells={cells or 'default(4000)'}"
            out[key] = {"wall_s": d["wall_s"], "status": d.get("processing_status"), "table_status": d.get("table_status"),
                        "table_numeric": a["table_numeric"], "row_ops": a["row_ops"], "prose": [a["prose_numeric"], a["prose_negation"]],
                        "miss_causes": a["table_miss_causes"], "fp_clause_rows": a["fp_clause_rows"]}
            print(key, json.dumps(out[key]), flush=True)
            os.unlink(pk)
(H / "results/final-diag500-parse-cells.json").write_text(json.dumps(out, indent=1))
