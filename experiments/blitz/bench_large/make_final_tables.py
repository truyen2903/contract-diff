#!/usr/bin/env python3
"""Build markdown tables from results/final-*.json -> results/final-tables.md"""
import json, re
from pathlib import Path

R = Path(__file__).resolve().parent / "results"
rows = {}
for f in sorted(R.glob("final-*.json")):
    if f.name.startswith(("final-tables", "final-diag")): continue
    d = json.loads(f.read_text()); rows[d["tag"]] = d
SYN = [10, 25, 50, 75, 100, 150, 200, 300, 500]
REAL = [50, 100, 200]


def g(tree, pair, mode, self_=False):
    return rows.get(f"final-{tree}-{pair}.{mode}{'.self' if self_ else ''}")


def res(d):
    if not d: return "n/a"
    k = d.get("harness", {}).get("killed")
    if k: return "KILLED: " + k
    if d.get("ok"): return d.get("processing_status") or "ok"
    e = d.get("error") or ""
    m = re.search(r"(STAGE\w*|[A-Za-z_]+): (\w+) (\d+) > (\d+)", e)
    short = f"{d.get('error_type')} " + (f"{m.group(2)} {int(m.group(3)):,} > {int(m.group(4)):,}" if m else e[:70])
    if d.get("error_type") == "PDFPageLimitError": short = "PDFPageLimitError (page cap 100)"
    return short


def rss(d):
    if not d or "killed" in d.get("harness", {}): return "-"
    v = max(d.get("peak_rss_mb_self") or 0, d.get("peak_rss_mb_children") or 0)
    return f"{v:.0f}"


def wall(d):
    if not d: return "-"
    if "killed" in d.get("harness", {}): return f">{d['harness'].get('elapsed_s', 0):.0f}"
    return f"{d.get('wall_s', 0):.1f}"


def bu(d, k):
    b = (d or {}).get("budget_used") or {}
    return f"{b[k]:,}" if k in b else "-"


out = []
P = out.append
P("## A. Production limits (default config; prod_worker = run_in_worker 30 s / 768 MiB / 1.5 GiB AS; prod_direct = no OS caps)\n")
P("| pair | tree | prod_worker result | wall s | prod_direct result | wall s | self (prod_direct) |")
P("|---|---|---|---|---|---|---|")
for pair in [f"synth_{n}" for n in SYN] + [f"real_{n}" for n in REAL]:
    for tree in ("old", "new"):
        w, dd, s = g(tree, pair, "prod_worker"), g(tree, pair, "prod_direct"), g(tree, pair, "prod_direct", True)
        if not (w or dd): continue
        sc = ""
        if s:
            sc = res(s) + (f" ({s['selfcompare_changes']['total_changes']} changes)" if s.get("selfcompare_changes") else "")
        P(f"| {pair} | {tree} | {res(w)} | {wall(w)} | {res(dd)} | {wall(dd)} | {sc} |")
P("\n## B. Isolated raised-limit runs (budgets x1000, PDF caps x20, pages 2000, timeout 7200 s; child RLIMIT_AS 12 GiB)\n")
P("| pair | tree | result | wall s | peak RSS MB | extract s | align_documents s | tables s | pairs | score_work | index_postings | prune_work | nodes old/new | table-diffs (status) |")
P("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
for pair in [f"synth_{n}" for n in SYN] + [f"real_{n}" for n in REAL]:
    for tree in ("old", "new"):
        d = g(tree, pair, "raised")
        if not d: continue
        st = d.get("stages_s") or {}
        P(f"| {pair} | {tree} | {res(d)} | {wall(d)} | {rss(d)} | {st.get('extract_pdf_lines', '-')} | {st.get('align_documents', '-')} | {st.get('evaluate_table_diffs', '-')} | "
          f"{bu(d, 'pairs')} | {bu(d, 'score_work')} | {bu(d, 'index_postings')} | {d.get('prune_work', '-')} | {d.get('n_old_nodes', '-')}/{d.get('n_new_nodes', '-')} | {d.get('table_status', '-')} |")
P("\n## C. Accuracy vs injected truth (synthetic, raised mode). found/total\n")
P("| size | tree | prose num | prose neg | table num | clause add/del/move | annex move | row ops | simultaneous | FP clause rows | FP other rows | FP word chg | FP table rows | FP cells | clause-row precision |")
P("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
f2 = lambda x: f"{x[0]}/{x[1]}"
for n in SYN:
    for tree in ("old", "new"):
        d = g(tree, f"synth_{n}", "raised"); a = (d or {}).get("accuracy")
        if not a: continue
        pr = a["clause_row_precision"]
        P(f"| {n} | {tree} | {f2(a['prose_numeric'])} | {f2(a['prose_negation'])} | {f2(a['table_numeric'])} | {f2(a['clause_structural'])} | {f2(a['annex_moved'])} | {f2(a['row_ops'])} | {f2(a['simultaneous'])} | "
          f"{a['fp_clause_rows']} | {a['fp_other_rows']} | {a['fp_word_changes_in_edited_rows']} | {a['fp_table_rows']} | {a['fp_table_cells']} | {pr:.3f} |" if pr is not None else "")
P("\nTable-numeric recall by kind and cause of misses (raised mode):\n")
P("| size | tree | by kind found/total | miss causes |")
P("|---|---|---|---|")
for n in SYN:
    for tree in ("old", "new"):
        d = g(tree, f"synth_{n}", "raised"); a = (d or {}).get("accuracy")
        if not a: continue
        P(f"| {n} | {tree} | {', '.join(f'{k} {v[0]}/{v[1]}' for k, v in a['table_numeric_by_kind'].items())} | {a.get('table_miss_causes')} |")
P("\n## D. Self-compare (old file vs itself; raised): total reported changes must be 0\n")
P("| pair | tree | result | wall s | RSS MB | changes |")
P("|---|---|---|---|---|---|")
for pair in [f"synth_{n}" for n in SYN] + [f"real_{n}" for n in REAL]:
    for tree in ("old", "new"):
        d = g(tree, pair, "raised", True)
        if not d: continue
        sc = d.get("selfcompare_changes")
        P(f"| {pair} | {tree} | {res(d)} | {wall(d)} | {rss(d)} | {sc['total_changes'] if sc else '-'} |")
P("\n## E. Real-PDF pairs (page-level truth: deleted / duplicated / swapped pages), raised mode\n")
P("| pair | tree | result | wall s | RSS MB | deleted: strict / or-modified (probes) | duplicated: strict / or-modified (probes) | swapped: found-in-changed (probes) | changed rows | changed rows not near affected pages | relations |")
P("|---|---|---|---|---|---|---|---|---|---|---|")
for n in REAL:
    for tree in ("old", "new"):
        d = g(tree, f"real_{n}", "raised"); a = (d or {}).get("accuracy")
        if not a: continue
        x = lambda k: f"{a[k]['strict']}/{a[k]['strict_or_modified']} ({a[k]['probes']})"
        P(f"| real_{n} | {tree} | {res(d)} | {wall(d)} | {rss(d)} | {x('deleted')} | {x('duplicated')} | {a['swapped']['strict']} ({a['swapped']['probes']}) | {a['changed_rows']} | {a['changed_rows_not_near_affected_pages']} | {a['relations']} |")
(R / "final-tables.md").write_text("\n".join(out) + "\n")
print("\n".join(out))
