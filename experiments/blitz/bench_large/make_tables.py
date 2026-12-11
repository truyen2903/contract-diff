import json, glob, math
from pathlib import Path
R = Path(__file__).resolve().parent / "results"
rows = {}
for f in sorted(R.glob("*.json")):
    d = json.loads(f.read_text()); rows[d["tag"]] = d
def g(t): return rows.get(t)
def fmt(d):
    if not d: return "n/a"
    if "killed" in d.get("harness", {}): return "KILLED " + d["harness"]["killed"]
    st = "COMPLETE" if d.get("processing_status") == "COMPLETE" else (d.get("processing_status") or d.get("error_type"))
    return st
print("### Wall/RSS/status per pair x mode")
print("| pair | mode | result | wall s | peak RSS MB | nodes old/new | tripped / reason | stages (extract, align, other) |")
print("|---|---|---|---|---|---|---|---|")
for t, d in rows.items():
    if d.get("profiled") or d.get("selfcompare"): continue
    rss = max(d.get("peak_rss_mb_self", 0), d.get("peak_rss_mb_children", 0), d.get("harness", {}).get("peak_rss_mb_sampled", 0))
    s = d.get("stages_s", {})
    other = round(sum(v for k, v in s.items() if k not in ("extract_pdf_lines", "align_documents")), 1)
    why = d.get("error") if not d.get("ok") else ("; ".join(d.get("limitations") or []) + " " + "; ".join(d.get("budget_limited") or []))
    print(f"| {d['pair']} | {t.split('.',1)[1]} | {fmt(d)} | {d.get('wall_s',0):.1f} | {rss:.0f} | {d.get('n_old_nodes','-')}/{d.get('n_new_nodes','-')} | {why[:110]} | {s.get('extract_pdf_lines','-')}, {s.get('align_documents','-')}, {other} |")
print("\n### Accuracy (synthetic, injected edits)")
print("| pair | mode | numeric found | all found | per type | FP clause rows | FP word chg | FP table rows | FP cells |")
print("|---|---|---|---|---|---|---|---|---|")
for t, d in rows.items():
    a = d.get("accuracy")
    if not a or "per_type" not in a or d.get("selfcompare"): continue
    pt = ", ".join(f"{k.replace('_','')}:{v['found']}/{v['n']}" for k, v in a["per_type"].items())
    print(f"| {d['pair']} | {t.split('.',1)[1]} | {a['numeric_found']}/{a['numeric_total']} | {a['total_found']}/{a['total_truth']} | {pt} | {a['fp_clause_rows']} | {a['fp_word_changes_in_edited_rows']} | {a['fp_table_rows']} | {a['fp_table_cells']} |")
print("\n### Real-PDF page-level accuracy")
for t, d in rows.items():
    a = d.get("accuracy")
    if a and "probe_recall_deleted" in a: print(t, "probe recall deleted:", a["probe_recall_deleted"], "deleted|modified:", a["probe_recall_deleted_or_modified"], dict(a["alignment_categories"]), dict(a["relations"]))
print("\n### Self-compare")
for t, d in rows.items():
    if d.get("selfcompare"): print(t, fmt(d), f"{d.get('wall_s',0):.1f}s", d.get("selfcompare_changes"), d.get("error", ""))
print("\n### Exponents (raised1000 non-self runs)")
for fam in ("synth", "real"):
    pts = [(int(t.split("_")[1].split(".")[0]), d) for t, d in rows.items() if t.startswith(fam) and t.endswith(".raised1000") and d.get("ok")]
    pts.sort(key=lambda x: x[0])
    for a, b in zip(pts, pts[1:]):
        for key, f in (("wall", lambda d: d["wall_s"]), ("align", lambda d: d["stages_s"]["align_documents"]), ("extract", lambda d: d["stages_s"]["extract_pdf_lines"]),
                       ("rss", lambda d: d["peak_rss_mb_self"])):
            print(fam, key, f"{a[0]}->{b[0]}: exponent {math.log(f(b[1])/f(a[1]))/math.log(b[0]/a[0]):.2f}", f"({f(a[1]):.1f} -> {f(b[1]):.1f})")
    if len(pts) > 2:
        for key, f in (("wall", lambda d: d["wall_s"]), ("align", lambda d: d["stages_s"]["align_documents"]), ("rss", lambda d: d["peak_rss_mb_self"])):
            xs = [math.log(p[0]) for p in pts]; ys = [math.log(f(p[1])) for p in pts]
            mx, my = sum(xs)/len(xs), sum(ys)/len(ys)
            sl = sum((x-mx)*(y-my) for x, y in zip(xs, ys)) / sum((x-mx)**2 for x in xs)
            print(fam, key, "log-log fit slope over", [p[0] for p in pts], f"{sl:.2f}")
for t, d in rows.items():
    if d.get("profiled") and d.get("profile_top25_cumulative"):
        print("\n### Profile", t, f"wall {d['wall_s']:.1f}s status {fmt(d)}")
        for r in d["profile_top25_cumulative"]: print(f"- {r['func']}  ncalls={r['ncalls']} tot={r['tottime_s']} cum={r['cumtime_s']}")
        print("tottime top:")
        for r in d["profile_top15_tottime"][:10]: print(f"- {r['func']}  ncalls={r['ncalls']} tot={r['tottime_s']}")
