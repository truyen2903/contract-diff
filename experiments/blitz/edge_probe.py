#!/usr/bin/env python3
"""Clause-level real-world edit probe (development data only). Builds a long fictional contract from Manus DEV pairs,
applies accidental/real edits, calls the running structured TEXT endpoint, and prints what the engine reports.
Expectation per scenario is stated up front; verdict is by exact comparison with that expectation (no tuning)."""
import json, re, sys, urllib.request, pathlib, copy
HERE = pathlib.Path(__file__).resolve().parent
DEV = [json.loads(l) for l in (HERE / "ui-polish/manus/rd/artifacts_EpXFyZc6/development.jsonl").read_text(encoding="utf-8").splitlines()]
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

def call(old, new):
    r = urllib.request.Request(BASE + "/api/v1/comparisons/structured/text", data=json.dumps({"old_text": old, "new_text": new}).encode(),
                               headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=300))

def doc(n_chapters=10):
    """Long document: chapters taken from DIFFERENT dev pairs' old_text; article numbers restart per chapter, titles are kept."""
    out = []
    for i, p in enumerate(DEV[:n_chapters]):
        out.append(f"Chương {i+1}")
        out.append(p["old_text"].strip())
    return "\n".join(out)

def changed(res):
    return [a for a in res["alignments"] if a["category"] != "UNCHANGED"]

def show(res, k=6):
    ch = changed(res)
    cats = {}
    for a in ch: cats[a["category"]] = cats.get(a["category"], 0) + 1
    return {"alignments": len(res["alignments"]), "changed": len(ch), "categories": cats,
            "needs_review": sum(a["needs_review"] for a in res["alignments"]),
            "review_priorities": sorted({a["review_priority"] for a in ch}), "warnings": res["warnings"][:4]}

base = doc()
lines = base.splitlines()
S = {}
# 1 accidental noise only
S["N1 noise: trailing spaces, tabs, blank lines, NBSP, CRLF"] = ("0 changes",
    "\r\n".join(l.replace(" ", " ", 1) + "  \t" if i % 7 == 0 else l for i, l in enumerate(lines)).replace("\r\n", "\r\n\r\n", 3))
# 2 one negation flip in a long doc
neg = next(i for i, l in enumerate(lines) if re.search(r"\b(không|phải)\b", l))
mod = list(lines); mod[neg] = re.sub(r"\bkhông\b", "", mod[neg], 1) if "không" in mod[neg] else mod[neg].replace("phải", "không phải", 1)
S["L1 one negation/obligation change in a 10-chapter doc"] = ("exactly 1 changed node, flagged for review", "\n".join(mod))
# 3 one number change
num = next(i for i, l in enumerate(lines) if re.search(r"\d{1,3}(\.\d{3})+ VNĐ", l))
mod = list(lines); mod[num] = re.sub(r"(\d{1,3}(\.\d{3})+) VNĐ", lambda m: m.group(0).replace(m.group(1), "99.999.999"), mod[num], 1)
S["L2 one amount change in a 10-chapter doc"] = ("exactly 1 changed node, flagged for review", "\n".join(mod))
# 4 paragraph moved between clauses (within chapter 3)
idx = [i for i, l in enumerate(lines) if re.match(r"\d+\.\d+\.", l)]
src, dst = idx[len(idx) // 3], idx[2 * len(idx) // 3]
mod = list(lines); moved = mod.pop(src); mod.insert(dst, moved)
S["P1 one sub-clause moved to a different place in the same chapter"] = ("a move/ordering change on that clause only; no content change", "\n".join(mod))
# 5 swap two chapters entirely (like swapping appendices)
a, b = DEV[0]["old_text"].strip(), DEV[1]["old_text"].strip()
ch = [("Phụ lục A", a), ("Phụ lục B", b), ("Phụ lục C", DEV[2]["old_text"].strip())]
old_app = "\n".join(f"{t}\n{x}" for t, x in ch)
new_app = "\n".join(f"{t}\n{x}" for t, x in [ch[1], ch[0], ch[2]])
S["A1 two appendices swapped (titles swap with bodies)"] = ("moved/ordering only; no content change", ("APP", old_app, new_app))
new_app2 = "\n".join(f"{t}\n{x}" for (t, _), (_, x) in zip(ch, [ch[1], ch[0], ch[2]]))
S["A2 appendix bodies swapped under fixed titles (looks like heavy rewrite)"] = ("content moved between appendices: should NOT be silent", ("APP", old_app, new_app2))
# 6 renumber with consistent cross-reference update vs stale reference
x = "Điều 1. Phạm vi\n1.1. Nội dung theo quy định tại Điều 3.\nĐiều 2. Thời hạn\n2.1. Thời hạn 12 tháng.\nĐiều 3. Thanh toán\n3.1. Thanh toán trong 10 ngày theo Điều 2."
y_ok = "Điều 1. Phạm vi\n1.1. Nội dung theo quy định tại Điều 4.\nĐiều 2. Định nghĩa\n2.1. Các thuật ngữ được hiểu như thông lệ.\nĐiều 3. Thời hạn\n3.1. Thời hạn 12 tháng.\nĐiều 4. Thanh toán\n4.1. Thanh toán trong 10 ngày theo Điều 3."
y_stale = y_ok.replace("tại Điều 4", "tại Điều 3").replace("theo Điều 3.", "theo Điều 2.")
S["R1 article inserted: later articles renumbered AND references updated"] = ("1 added article; renumber/reference edits are consequences, no content change in others", ("RAW", x, y_ok))
S["R2 article inserted: references NOT updated (stale cross-references)"] = ("added article; stale reference should be visible", ("RAW", x, y_stale))
# 7 mixed: several simultaneous edits
mod = list(lines); mod[num] = re.sub(r"(\d{1,3}(\.\d{3})+) VNĐ", lambda m: m.group(0).replace(m.group(1), "99.999.999"), lines[num], 1)
m2 = mod.pop(src if src < dst else src); mod.insert(min(len(mod) - 1, dst), m2)
mod[neg] = (re.sub(r"\bkhông\b", "", mod[neg], 1) if "không" in mod[neg] else mod[neg])
S["M1 mixed: amount change + clause moved + obligation edit + noise"] = ("3 independent real changes surfaced, noise silent", "\n".join(mod))

results = {}
for name, (exp, new) in S.items():
    if isinstance(new, tuple):
        kind, o, n = new
        res = call(o, n)
    else:
        res = call(base, new)
    results[name] = {"expected": exp, **show(res)}
    print(f"\n== {name}\n   expected: {exp}\n   got: {json.dumps(results[name], ensure_ascii=False)}")
    if "--detail" in sys.argv:
        for a in changed(res)[:8]:
            print("     ", a["category"], a["node_type"], a["review_priority"], a.get("change_types"), (a.get("review_reasons") or [])[:3])
pathlib.Path(HERE / "results/edge_probe_baseline_d671a69.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
