#!/usr/bin/env python3
"""H-1: evaluate the running API on the independent Manus dataset (fictional Vietnamese contract pairs).
Scores only coarse, defensible signals (no clause-id mapping guesses):
  - clean pairs (ground_truth empty): count of alignments the system flags as changed (false alarms)
  - changed pairs: at least one non-UNCHANGED alignment (detected)
  - risk_relevant pairs: at least one alignment that needs_review (surfaced for review)
HOLDOUT IS BLIND: this script refuses split=holdout unless --final is given (frozen candidate only, once).
usage: eval_dataset.py development [--base URL] [--out FILE]"""
import argparse, json, sys, urllib.request, pathlib, collections

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "ui-polish/manus/rd/artifacts_EpXFyZc6"
ap = argparse.ArgumentParser()
ap.add_argument("split", choices=["development", "holdout"])
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--out")
ap.add_argument("--final", action="store_true", help="allow the blind holdout (frozen candidate, run once)")
a = ap.parse_args()
if a.split == "holdout" and not a.final:
    sys.exit("refused: holdout is blind; use --final only for the frozen candidate")

def call(old, new):
    req = urllib.request.Request(a.base + "/api/v1/comparisons/structured/text",
        data=json.dumps({"old_text": old, "new_text": new}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

rows, errors = [], 0
for line in (DATA / f"{a.split}.jsonl").read_text(encoding="utf-8").splitlines():
    p = json.loads(line)
    try:
        res = call(p["old_text"], p["new_text"])
    except Exception as e:
        errors += 1; rows.append({"pair": p["pair_id"], "error": str(e)[:120]}); continue
    al = res["alignments"]
    text_same = p["old_text"] == p["new_text"]
    changed = [x for x in al if x["category"] != "UNCHANGED"]
    gt = p["ground_truth"]
    rows.append({"pair": p["pair_id"], "gt_changes": len(gt), "risk_relevant": any(g.get("risk_relevant") for g in gt),
                 "edge": p.get("edge_cases", []), "text_identical": text_same, "flagged": len(changed),
                 "needs_review": sum(1 for x in al if x["needs_review"]), "alignments": len(al)})
ok = [r for r in rows if "error" not in r]
table_only = [r for r in ok if r["text_identical"]]   # changes live only in the tables: not testable via the text endpoint
ok = [r for r in ok if not r["text_identical"]]
clean = [r for r in ok if r["gt_changes"] == 0]
chg = [r for r in ok if r["gt_changes"] > 0]
risk = [r for r in ok if r["risk_relevant"]]
by_edge = collections.defaultdict(lambda: [0, 0])
for r in chg:
    for e in r["edge"] or ["none"]:
        by_edge[e][0] += 1; by_edge[e][1] += r["flagged"] > 0
summary = {
    "split": a.split, "pairs": len(rows), "request_errors": errors,
    "table_only_pairs_excluded": len(table_only), "clean_pairs": len(clean), "clean_with_false_alarms": sum(r["flagged"] > 0 for r in clean),
    "changed_pairs": len(chg), "changed_detected": sum(r["flagged"] > 0 for r in chg),
    "risk_pairs": len(risk), "risk_surfaced_for_review": sum(r["needs_review"] > 0 for r in risk),
    "detected_by_edge_case": {k: f"{v[1]}/{v[0]}" for k, v in sorted(by_edge.items())},
}
print(json.dumps(summary, ensure_ascii=False, indent=2))
if a.out:
    pathlib.Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
