#!/usr/bin/env python3
"""Layered root-cause attribution of Table Diff loss on pairs 17-24.

Usage (read-only on app/, tests/, ground_truth/, pairs/; analyse a FROZEN worktree):

    PY=/home/truien/contract-diff/.venv/bin/python
    WT=/tmp/.../wt3b336f3          # git worktree of the commit under study
    PYTHONPATH=$WT $PY -B diagnose_layers.py --tree $WT [--pairs 17 18 ...]

Every expected-change (FN) and every predicted-change (FP) is attributed to the FIRST layer at
which it goes wrong:
  L1 PDF extraction   expected cell text (a side with a non-blank value) not recoverable from page text
  L2 grid parse       no grid cell at the oracle address carries that text (fragment, merge, mislocation)
  L3 table pairing    the grid(s) holding the cell are not paired by a non-refused table diff
  L4 row alignment    oracle row pair not in predicted row pairs
  L5 column alignment oracle column pair not in predicted column pairs
  L6 cell diff        everything upstream right, cell report still differs (value/kind/blank handling)
FPs use the same cascade on the predicted signature; an FP with no upstream fault and whose address is
an oracle unchanged cell is flagged L6 / "spurious". L7 (scorer / oracle defects) is NOT automatic: see
the notes embedded at the end (each backed by a rendered page).
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata
from unittest.mock import patch

TREE = None
RANGE_LABEL = "17-24"
SCORER_VERSION = 1  # the 17-24 report used v1; pass --scorer-version 2 to mirror run_eval.py --scorer-version 2
TREE_LABEL = "commit 3b336f3 = candidate 99c73d3 code + pairs"


def norm(s):
    return " ".join(unicodedata.normalize("NFC", s).split())


def strip_marks(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).replace("đ", "d").replace("Đ", "D")


def gt_cells(truth):
    """Per side: {(table,row,col): value} for every oracle body cell present on that side."""
    out = {"old": {}, "new": {}}
    for tb in truth["tables"]:
        for kind in ("expected_changes", "expected_non_changes"):
            for c in tb[kind]:
                for side in out:
                    if c[side] is not None:
                        out[side][(tb["id"], c["row"], c["column"])] = c[side]
    return out


def run_pair(R, truth):
    from app.core import jobs
    from app.extractors.pdf_extractor import extract_pdf, extract_pdf_lines
    from app.core import config
    from app.parsers import contract_parser

    paths = {s: R.ROOT / "pairs" / truth["pair"] / f"{s}.pdf" for s in R.SIDES}
    store = []
    orig = contract_parser.parse_contract_pages

    def rec(pages, *a, **k):
        r = orig(pages, *a, **k)
        store.append((pages, r))
        return r

    with patch.object(contract_parser, "parse_contract_pages", rec):
        result = jobs.compare_structured_pdf_files(*(paths[s] for s in R.SIDES))
    parsed = {s: store[i][1] for i, s in enumerate(R.SIDES)}
    pages = {s: store[i][0] for i, s in enumerate(R.SIDES)}
    plain = {}
    for s in R.SIDES:
        with paths[s].open("rb") as fh:
            plain[s] = extract_pdf(fh, config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
    return result, parsed, pages, plain


def build_grids(R, truth, result, parsed, pages):
    sources = {s: R.SourceIndex(parsed[s], pages[s], truth["layout"][s], scorer_version=SCORER_VERSION) for s in R.SIDES}
    grids = {s: {} for s in R.SIDES}
    for s in R.SIDES:
        for node in result[f"{s}_document"]["nodes"]:
            for i, g in enumerate(node.get("table_grids", ())):
                grids[s][(node["node_id"], i)] = R.Grid(sources[s], node, g, f"{s}:{node['node_id']}:{i}")
    return grids


def l1_stats(truth, pages_lines, plain):
    """Recall of oracle cell texts in extracted page text."""
    cells = gt_cells(truth)
    res = {}
    for side in ("old", "new"):
        doc = norm("\n".join(p["text"] for p in pages_lines[side]))
        plain_doc = norm("\n".join(p["text"] for p in plain[side]))
        tokens = set(doc.split())
        stripped_tokens = set(strip_marks(doc).split())
        n = contig = tokmiss = 0
        miss = []
        for addr, value in cells[side].items():
            v = norm(value)
            if not v:
                continue
            n += 1
            if v in doc:
                contig += 1
            vt = v.split()
            if all(t in tokens for t in vt):
                continue
            tokmiss += 1
            kind = "diacritic/number mangled" if all(strip_marks(t) in stripped_tokens for t in vt) else "tokens absent/glued"
            miss.append({"addr": list(addr), "value": v, "kind": kind})
        res[side] = {"nonblank_cells": n, "contiguous_in_text": contig, "token_present": n - tokmiss,
                     "contiguous_recall": contig / n if n else None, "token_recall": (n - tokmiss) / n if n else None,
                     "plain_equals_lines_text": plain_doc == doc, "token_misses": miss[:12], "token_miss_count": tokmiss}
    return res


def grid_index(R, grids):
    """Per side: address -> text of grid cell, row key -> grid keys, table pairs."""
    idx = {}
    for side, gs in grids.items():
        cell_at = defaultdict(list)       # (table,row,col) -> [(gridkey, text)]
        text_at = defaultdict(list)       # canonical text -> [addr]
        row_grid = defaultdict(set)       # (table,row) -> {gridkey}
        for key, g in gs.items():
            if not g.grid:
                continue
            for row in g.grid["rows"]:
                span = row["span"]
                rk = g.rows.get(span["start"])
                if rk is not None and g.table:
                    row_grid[(g.table, rk)].add(key)
                for cell in row["cells"]:
                    value = g.cell_value(span, cell["col_index"], cell["span"])
                    addr = g.address(span, cell["col_index"], cell["span"])
                    cell_at[addr].append((key, value))
                    text_at[R.canonical(value)].append(addr)
        idx[side] = {"cell_at": cell_at, "text_at": text_at, "row_grid": row_grid}
    return idx


def table_pairs(R, result, grids):
    pairs = []  # (old_key, new_key, status)
    for al in result["alignments"]:
        for diff in al.get("table_diffs", ()):
            i = diff["table_index"]
            ni = diff.get("new_table_index")
            ok = (al.get("old_node_id"), i)
            nk = (al.get("new_node_id"), i if ni is None else ni)
            pairs.append((ok, nk, diff["table_status"], diff.get("has_header")))
    return pairs


def irregular_reason(node, grid):
    """Replicates app.engines.table_diff._is_irregular_grid and says which rule fires (None if regular)."""
    from app.engines import table_diff as TD
    texts = [[TD._cell_text(node["own_text"], c) for c in r["cells"]] for r in grid["rows"]]
    multi = TD._multi_row_header(texts)
    depth = 2 if multi else 1
    rows, cc = grid["rows"], grid["col_count"]
    if len(rows) < 2 or cc < 2:
        return "too_small"
    if any(len(r["cells"]) != cc for r in rows):
        return "ragged_rows(cells!=col_count)"
    last = len(texts) - 1
    if grid.get("delimiter") == "PDF_GEOMETRY":  # mirrors app.engines.table_diff._is_irregular_grid: x-anchored cells are exempt
        return None
    for i in range(max(1, depth), len(texts)):
        if i == last and TD._SUMMARY_ROW_RE.match(next((c.strip() for c in texts[i] if c.strip()), "")):
            continue
        if sum(1 for c in texts[i] if not c.strip()) / cc > 0.40:
            return "sparse_row(>40% empty cells)"
    return None


def attribute(R, truth, result, grids, gidx, pairs, l1, predicted):
    tables, rows, cols, changes = predicted[:4]
    gold_tables, gold_rows, gold_cols, gold_changes, unchanged = R.expected(truth)
    cells = gt_cells(truth)
    paired_ok = {(a, b) for a, b, st, _ in pairs if st != "REFUSED_IRREGULAR"}
    paired_any_ok = {a for a, b in paired_ok} | {b for a, b in paired_ok}
    refused = {a for a, b, st, _ in pairs if st == "REFUSED_IRREGULAR"} | {b for a, b, st, _ in pairs if st == "REFUSED_IRREGULAR"}
    toks = {s: set(norm("\n".join(p["text"] for p in l1["pages"][s])).split()) for s in R.SIDES}
    page_of = {}
    for side in R.SIDES:
        for panel in truth["layout"][side]:
            for row in panel["rows"]:
                page_of[(side, panel["table"], row["row"])] = panel["page"]

    def text_present(side, v):
        return all(t in toks[side] for t in norm(v).split())

    def cell_grid_state(side, table, row, col, value):
        """Return 'ok' | 'misplaced' | 'absent' | 'noRow' for an oracle cell on one side."""
        gi = gidx[side]
        hits = gi["cell_at"].get((table, row, col), [])
        v = R.canonical(value)
        if v == "":
            return ("ok", next(iter(gi["row_grid"].get((table, row), ())), None)) if gi["row_grid"].get((table, row)) else ("noRow", None)
        for key, text in hits:
            if R.canonical(text) == v:
                return "ok", key
        if hits:
            return "wrongtext", hits[0][0]
        if not gi["row_grid"].get((table, row)):
            return "noRow", None
        return ("misplaced", None) if v in gi["text_at"] else ("absent", None)

    def row_tokens(side, table, row):
        return {t for (tb, rw, _), v in cells[side].items() if (tb, rw) == (table, row) for t in norm(v).split()}

    info_shared = [None]

    first_cols = {}
    for tb in truth["tables"]:
        order = [c["column"] for c in sorted(tb["column_mapping"], key=lambda c: (c["old_index"] if c["old_index"] is not None else 99))]
        first_cols[tb["id"]] = set(order[:2])

    def is_continuation_row(table, row):
        """Row whose two leftmost (old-order) columns are blank on every side that has the row (rowspan/merged continuation)."""
        seen = False
        for side in ("old", "new"):
            vals = [norm(v) for (tb, rw, c), v in cells[side].items() if (tb, rw) == (table, row) and c in first_cols[table]]
            if vals:
                seen = True
                if any(vals):
                    return False
        return seen

    def overlap(oa, na):
        info_shared[0] = None
        if not oa or not na:
            return None
        a, b = row_tokens("old", *oa[:2]), row_tokens("new", *na[:2])
        info_shared[0] = len(a & b)
        return len(a & b) / len(a | b) if a | b else None

    fn = defaultdict(list)
    for sig in sorted(gold_changes - changes, key=repr):
        oa, na, ov, nv, kind = sig
        info = {"old_addr": oa, "new_addr": na, "old": ov, "new": nv, "kind": kind}
        layer = reason = None
        grid_keys = {}
        for side, a, v in (("old", oa, ov), ("new", na, nv)):
            if a is None:
                continue
            table, row, col = a
            if v and not text_present(side, v):
                layer, reason = "L1", f"{side} text not recoverable: {v!r}"
                break
        if layer is None:
            for side, a, v in (("old", oa, ov), ("new", na, nv)):
                if a is None:
                    continue
                state, key = cell_grid_state(side, *a, v)
                grid_keys[side] = key
                if state != "ok":
                    if state == "noRow":
                        state = "table_not_detected" if not any(g.table == a[0] for g in grids[side].values()) else "row_not_in_any_grid"
                    layer, reason = "L2", f"{side} grid cell {state}: {v!r}"
                    info["kind2"] = state
                    break
        if layer is None:
            gk = [grid_keys.get(s) for s in R.SIDES]
            if all(gk):
                ok = (gk[0], gk[1]) in paired_ok
            else:
                present = next(k for k in gk if k)
                ok = present in paired_any_ok
            if not ok:
                inref = any(k in refused for k in gk if k)
                why = []
                for side, k in zip(R.SIDES, gk):
                    if k:
                        g = grids[side][k]
                        why.append(irregular_reason(g.node, g.grid) or "regular_but_unpaired")
                layer, reason = "L3", ("REFUSED_IRREGULAR: " if inref else "not paired: ") + "/".join(why)
                info["kind3"] = next((w for w in why if w != "regular_but_unpaired"), None)
                if info["kind3"] is None:
                    if not all(gk):
                        info["kind3"] = "one-sided cell: its (regular) grid is unpaired / in a refused diff"
                    else:
                        cc = [grids[s_][k].grid["col_count"] for s_, k in zip(R.SIDES, gk)]
                        info["kind3"] = ("regular grids, unpaired, col_count differs (%d vs %d)" % tuple(cc)) if cc[0] != cc[1] else "regular grids, same col_count, unpaired (content-overlap rule)"
        if layer is None:
            table = (oa or na)[0]
            rp = tuple(((a[0], a[1]) if a else None) for a in (oa, na))
            cp = tuple(((a[0], a[2]) if a else None) for a in (oa, na))
            if rp not in rows:
                other = [r for r in rows if r != rp and ((rp[0] and r[0] == rp[0]) or (rp[1] and r[1] == rp[1]))]
                info["kind4"] = ("old/new row reported but paired differently or one-sided: " + "; ".join(
                    ("paired" if (r[0] and r[1]) else "one-sided") for r in other[:3])) if other else "row not reported at all"
                layer, reason = "L4", "row pair not predicted (" + info["kind4"] + ")"
            elif cp not in cols:
                layer, reason = "L5", "column pair not predicted"
        if layer is None:
            layer, reason = "L6", "row/col ok; cell diff missing or different"
        info.update(layer=layer, reason=reason, continuation_row=is_continuation_row(*(oa or na)[:2]), row_jaccard=overlap(oa, na), row_shared_tokens=info_shared[0],
                    blank_side=("old" if ov == "" else "new" if nv == "" else None),
                    page={s: page_of.get((s, a[0], a[1])) for s, a in (("old", oa), ("new", na)) if a})
        fn[layer].append(info)

    fp = defaultdict(list)
    for sig in sorted(changes - gold_changes, key=repr):
        oa, na, ov, nv, kind = sig
        info = {"old_addr": oa, "new_addr": na, "old": ov, "new": nv, "kind": kind}
        layer = reason = None
        for side, a, v in (("old", oa, ov), ("new", na, nv)):
            if a is None:
                continue
            if any(isinstance(x, str) and x.startswith("@") for x in a):
                layer, reason = "L2", f"{side} address ungrounded (grid fragment/unmapped col or row): {a}"
                break
            truth_v = cells[side].get(tuple(a))
            if truth_v is None:
                layer, reason = "L2", f"{side} address {a} is not an oracle cell"
                break
            if R.canonical(truth_v) != R.canonical(v):
                layer, reason = "L2", f"{side} grid text {v!r} != oracle text {R.canonical(truth_v)!r}"
                break
        if layer is None:
            rp = tuple(((a[0], a[1]) if a else None) for a in (oa, na))
            cp = tuple(((a[0], a[2]) if a else None) for a in (oa, na))
            tp_ = (oa[0] if oa else None, na[0] if na else None)
            if oa and na and (oa[0], na[0]) not in gold_tables:
                layer, reason = "L3", "table pair not in oracle"
            elif rp not in gold_rows:
                info["kind4"] = "row reported one-sided (add/delete) but oracle pairs it" if None in rp else "row paired with the wrong partner"
                layer, reason = "L4", f"row pair {rp} not in oracle row mapping ({info['kind4']})"
                if None in rp:
                    # Root-cause refinement: where does the oracle partner row live in the OTHER side's parse?
                    side = "old" if rp[0] else "new"
                    other = "new" if side == "old" else "old"
                    mine = rp[0] or rp[1]
                    partner = next((g[1] for g in gold_rows if g[0 if other == "old" else 1] and g[0 if side == "old" else 1] == mine), None)
                    if partner is not None:
                        pg = gidx[other]["row_grid"].get(partner[:2] if False else partner, set())
                        mg = gidx[side]["row_grid"].get(mine, set())
                        if not pg:
                            layer, reason = "L2", f"counterpart row {partner} absent from every {other} grid (row dropped/fragmented)"
                            info["kind2"] = "counterpart_row_not_in_any_grid"
                        elif not any(((a, b) in paired_ok if side == "old" else (b, a) in paired_ok) for a in mg for b in pg):
                            layer, reason = "L3", f"counterpart row {partner} sits in a {other} grid that is not paired with this row's grid"
                            info["kind3"] = "counterpart_in_unpaired_fragment"
            elif cp not in gold_cols:
                layer, reason = "L5", f"col pair {cp} not in oracle column mapping"
            else:
                a = oa or na
                layer, reason = "L6", "reported change on oracle " + ("unchanged cell" if (oa, na, False) in unchanged or (oa, na, True) in unchanged else "cell with different expected value")
        info.update(layer=layer, reason=reason)
        fp[layer].append(info)
    return fn, fp


def l2_stats(R, truth, grids, gidx, result, pairs):
    cells = gt_cells(truth)
    out = {}
    for side in R.SIDES:
        gs = grids[side]
        gi = gidx[side]
        n = ok = misplaced = absent = blank = 0
        for addr, value in cells[side].items():
            v = R.canonical(value)
            if not v:
                blank += 1
                continue
            n += 1
            hits = gi["cell_at"].get(addr, [])
            if any(R.canonical(t) == v for _, t in hits):
                ok += 1
            elif v in gi["text_at"]:
                misplaced += 1
            else:
                absent += 1
        gt_tables = [t for t in truth["layout"][side]]
        gt_rows = {(p["table"], r["row"]) for p in gt_tables for r in p["rows"]}
        gt_cols = {(p["table"], c) for p in gt_tables for c in p["columns"]}
        grid_rows = grid_cols = 0
        keyed_rows = set()
        header_or_unmapped = 0
        covered_cols = set()
        shapes = []
        for key, g in gs.items():
            if not g.grid:
                continue
            shapes.append({"grid": list(key), "rows": len(g.grid["rows"]), "cols": g.grid["col_count"],
                           "table": g.table, "panel_spans": len(g.grid.get("panel_spans", ()))})
            grid_rows += len(g.grid["rows"])
            for row in g.grid["rows"]:
                rk = g.rows.get(row["span"]["start"])
                if rk is None:
                    header_or_unmapped += 1
                elif g.table:
                    keyed_rows.add((g.table, rk))
            covered_cols |= {(g.table, c) for c in g.columns.values() if g.table}
        pages_by_table = defaultdict(set)
        for p in gt_tables:
            pages_by_table[p["table"]].add(p["page"])
        out[side] = {
            "gt_tables": len({p["table"] for p in gt_tables}), "gt_panels": len(gt_tables),
            "gt_multi_page_tables": sorted(t for t, pg in pages_by_table.items() if len(pg) > 1),
            "grids": len(gs), "grids_with_table_grounded": sum(1 for g in gs.values() if g.table),
            "grids_ungrounded": sum(1 for g in gs.values() if g.grid and not g.table),
            "grids_per_table": dict(Counter(g.table for g in gs.values() if g.table)),
            "gt_body_rows": len(gt_rows), "gt_rows_covered_by_grid": len(gt_rows & keyed_rows),
            "grid_rows_total": grid_rows, "grid_rows_unmapped_or_header": header_or_unmapped,
            "gt_cols": len(gt_cols), "gt_cols_covered_by_grid": len(gt_cols & covered_cols),
            "gt_nonblank_cells": n, "cell_same_text_same_addr": ok, "cell_same_text_other_addr": misplaced,
            "cell_text_not_in_any_grid_cell": absent, "gt_blank_cells": blank,
            "cell_recall_addr": ok / n if n else None, "shapes": shapes,
        }
    hdr = [{"old": list(a), "new": list(b), "status": st, "has_header": h} for a, b, st, h in pairs]
    out["engine_diffs"] = hdr
    return out


def header_audit(R, pairs, grids):
    """Per engine diff: does has_header disagree with the oracle (first grid row is a body row / a header row)?"""
    out = {"eats_first_body_row": 0, "header_row_kept_as_body": 0, "ok": 0, "unknown": 0}
    for ok_, nk, st, hh in pairs:
        if st == "REFUSED_IRREGULAR":
            continue
        verdicts = []
        for side, k in (("old", ok_), ("new", nk)):
            g = grids[side].get(k)
            if not g or not g.grid:
                continue
            first = g.rows.get(g.grid["rows"][0]["span"]["start"])
            verdicts.append("body" if first is not None else "header")
        if not verdicts:
            out["unknown"] += 1
        elif hh and "body" in verdicts:
            out["eats_first_body_row"] += 1
        elif not hh and "header" in verdicts:
            out["header_row_kept_as_body"] += 1
        else:
            out["ok"] += 1
    return out


def l3_stats(R, truth, predicted, pairs, grids):
    gold_tables = R.expected(truth)[0]
    pred_tables = predicted[0]
    return {"gold_tables": [list(t) for t in sorted(gold_tables)], "gold_pairs_found_nonrefused": len(gold_tables & pred_tables),
            "gold_pairs_total": len(gold_tables), "predicted_nonrefused_pairs": [list(t) for t in sorted(pred_tables, key=repr)],
            "engine_status": dict(Counter(st for _, _, st, _ in pairs)),
            "has_header_false": sum(1 for *_, h in pairs if h is False), "n_diffs": len(pairs),
            "header_audit": header_audit(R, pairs, grids)}


def gold_composition(truth):
    """How the oracle's expected cells split: structural (added/deleted row or column) vs in-place edits."""
    comp = Counter()
    for tb in truth["tables"]:
        one_cols = {c["column"] for c in tb["column_mapping"] if c["old_index"] is None or c["new_index"] is None}
        one_rows = {r["row"] for r in tb["row_mapping"] if r["old_index"] is None or r["new_index"] is None}
        for c in tb["expected_changes"]:
            comp["total"] += 1
            if c["row"] in one_rows:
                comp["in_added_or_deleted_row"] += 1
            elif c["column"] in one_cols:
                comp["in_added_or_deleted_column"] += 1
            else:
                comp["in_place_edit"] += 1
                if c["old"] == "" or c["new"] == "":
                    comp["in_place_blank_fill_or_clear"] += 1
    return dict(comp)


def pair_report(R, path):
    truth = R.load_truth(path)
    result, parsed, pages, plain = run_pair(R, truth)
    grids = build_grids(R, truth, result, parsed, pages)
    gidx = grid_index(R, grids)
    pairs = table_pairs(R, result, grids)
    collected = R.collect(truth, result, parsed, pages, scorer_version=SCORER_VERSION)
    sc = R.score(truth, collected[:4])
    l1 = l1_stats(truth, pages, plain)
    l1["pages"] = pages
    fn, fp = attribute(R, truth, result, grids, gidx, pairs, l1, collected)
    del l1["pages"]
    micro = sc["cells"]["micro"]
    return {
        "pair": truth["pair"], "score": {k: sc[k] for k in ("tables", "rows", "columns")} | {"cells": micro},
        "L1": l1, "L2": l2_stats(R, truth, grids, gidx, result, pairs), "L3": l3_stats(R, truth, collected, pairs, grids),
        "L4_rows": sc["rows"], "L5_cols": sc["columns"],
        "FN_by_layer": {k: len(v) for k, v in fn.items()}, "FP_by_layer": {k: len(v) for k, v in fp.items()},
        "FN_examples": {k: v for k, v in fn.items()}, "FP_examples": {k: v for k, v in fp.items()},
        "gold_changes": micro["tp"] + micro["fn"], "gold_composition": gold_composition(truth),
    }


LAYERS = ["L1", "L2", "L3", "L4", "L5", "L6"]
NAMES = {"L1": "PDF extraction", "L2": "grid parse", "L3": "table pairing/status", "L4": "row alignment",
         "L5": "column alignment", "L6": "cell diff"}


def render_md(reports, notes):
    lines = [f"# Layer attribution, pairs {RANGE_LABEL} ({TREE_LABEL})", "",
             "Generated by `experiments/blitz/diagnose_layers.py`. Every FN (expected change missed) and FP (predicted change not expected)",
             "is attributed to the FIRST layer where it goes wrong (cascade L1 -> L6, definitions in the script docstring).", ""]
    for kind, key in (("FN: lost expected cells", "FN_by_layer"), ("FP: spurious predicted cells", "FP_by_layer")):
        lines += [f"## {kind} by layer x pair", "", "| Pair | gold | TP | " + " | ".join(LAYERS) + " | total |",
                  "| --- | ---: | ---: | " + " | ".join("---:" for _ in LAYERS) + " | ---: |"]
        tot = Counter()
        for r in reports:
            c = r[key]
            tot.update(c)
            lines.append(f"| {r['pair']} | {r['gold_changes']} | {r['score']['cells']['tp']} | " +
                         " | ".join(str(c.get(l, 0)) for l in LAYERS) + f" | {sum(c.values())} |")
        lines.append("| **sum** | " + f"{sum(r['gold_changes'] for r in reports)} | {sum(r['score']['cells']['tp'] for r in reports)} | " +
                     " | ".join(f"**{tot.get(l, 0)}**" for l in LAYERS) + f" | **{sum(tot.values())}** |")
        lines.append("")
        lines.append("Ranking: " + ", ".join(f"{l} {NAMES[l]} ({tot.get(l, 0)})" for l in sorted(LAYERS, key=lambda x: -tot.get(x, 0))))
        lines.append("")
    tp = sum(r["score"]["cells"]["tp"] for r in reports)
    fn = sum(r["score"]["cells"]["fn"] for r in reports)
    fp = sum(r["score"]["cells"]["fp"] for r in reports)
    lines += [f"Aggregate {RANGE_LABEL}: TP={tp} FP={fp} FN={fn} F1={2*tp/(2*tp+fp+fn):.3f}", ""]
    lines += ["## Sub-reasons (FN / FP counts per layer and mechanism, summed over pairs)", "",
              "| Side | Layer | mechanism | " + " | ".join(r["pair"][:2] for r in reports) + " | total |",
              "| --- | --- | --- | " + " | ".join("---:" for _ in reports) + " | ---: |"]
    for key, label in (("FN_examples", "FN"), ("FP_examples", "FP")):
        keys = Counter()
        per = {}
        for r in reports:
            for l, items in r[key].items():
                for e in items:
                    k = (l, e.get("kind2") or e.get("kind3") or e.get("kind4") or e["reason"].split(":")[0][:60])
                    keys[k] += 1
                    per[(k, r["pair"])] = per.get((k, r["pair"]), 0) + 1
        for k, tot in sorted(keys.items(), key=lambda kv: (kv[0][0], -kv[1])):
            lines.append(f"| {label} | {k[0]} | {k[1]} | " + " | ".join(str(per.get((k, r["pair"]), 0)) for r in reports) + f" | {tot} |")
    lines += [""]
    lines += ["## Oracle-side facts about the lost cells (not layer attributions)", "",
              "| Pair | FN total | FN with a blank side (blank placeholder filled/emptied) | FN in row pairs with old/new row-token Jaccard < 0.2 | ...of which zero shared tokens (identity only from edit lineage) | FN one-sided (add/delete) | FN in rowspan-continuation rows (first two columns blank) |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in reports:
        allfn = [e for items in r["FN_examples"].values() for e in items]
        lines.append(f"| {r['pair']} | {len(allfn)} | {sum(1 for e in allfn if e.get('blank_side'))} | "
                     f"{sum(1 for e in allfn if e.get('row_jaccard') is not None and e['row_jaccard'] < 0.2)} | "
                     f"{sum(1 for e in allfn if e.get('row_shared_tokens') == 0)} | "
                     f"{sum(1 for e in allfn if e['old'] is None or e['new'] is None)} | "
                     f"{sum(1 for e in allfn if e.get('continuation_row'))} |")
    lines += [""]
    lines += ["## Composition of the oracle's expected cells", "",
              "| Pair | total | in added/deleted rows | in added/deleted columns | in-place edits | of which blank fill/clear |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in reports:
        c = r["gold_composition"]
        lines.append(f"| {r['pair']} | {c.get('total', 0)} | {c.get('in_added_or_deleted_row', 0)} | {c.get('in_added_or_deleted_column', 0)} | {c.get('in_place_edit', 0)} | {c.get('in_place_blank_fill_or_clear', 0)} |")
    lines += [""]
    lines += ["## L1 PDF extraction: recall of oracle cell text in extracted page text", "",
              "| Pair | side | non-blank GT cells | contiguous substring | all tokens present | missing (mangled / absent-glued) |",
              "| --- | --- | ---: | ---: | ---: | --- |"]
    for r in reports:
        for s in ("old", "new"):
            d = r["L1"][s]
            kinds = Counter(m["kind"] for m in d["token_misses"])
            lines.append(f"| {r['pair']} | {s} | {d['nonblank_cells']} | {d['contiguous_in_text']} ({d['contiguous_recall']:.0%}) | "
                         f"{d['token_present']} ({d['token_recall']:.0%}) | {d['token_miss_count']} {dict(kinds) if kinds else ''} |")
    lines += ["", "## L2 grid parse vs oracle", "",
              "| Pair | side | GT tables/panels | grids (grounded/ungrounded) | GT body rows covered | grid rows unmapped (header/extra) | GT cols covered | non-blank cells same text+addr | same text other addr | text in no grid cell |",
              "| --- | --- | --- | --- | --- | ---: | --- | --- | ---: | ---: |"]
    for r in reports:
        for s in ("old", "new"):
            d = r["L2"][s]
            lines.append(f"| {r['pair']} | {s} | {d['gt_tables']}/{d['gt_panels']}{' (multi-page '+','.join(d['gt_multi_page_tables'])+')' if d['gt_multi_page_tables'] else ''} | "
                         f"{d['grids']} ({d['grids_with_table_grounded']}/{d['grids_ungrounded']}) | {d['gt_rows_covered_by_grid']}/{d['gt_body_rows']} | "
                         f"{d['grid_rows_unmapped_or_header']} | {d['gt_cols_covered_by_grid']}/{d['gt_cols']} | "
                         f"{d['cell_same_text_same_addr']}/{d['gt_nonblank_cells']} | {d['cell_same_text_other_addr']} | {d['cell_text_not_in_any_grid_cell']} |")
    lines += ["", "## L3 table pairing / status", "",
              "| Pair | oracle table pairs found (non-refused) | engine diff statuses | has_header=false | header audit vs oracle (COMPLETE diffs) | row pairs TP/FP/FN | col pairs TP/FP/FN |",
              "| --- | --- | --- | ---: | --- | --- | --- |"]
    for r in reports:
        l3 = r["L3"]
        rr, cc = r["L4_rows"], r["L5_cols"]
        lines.append(f"| {r['pair']} | {l3['gold_pairs_found_nonrefused']}/{l3['gold_pairs_total']} | {l3['engine_status']} | "
                     f"{l3['has_header_false']}/{l3['n_diffs']} | {l3['header_audit']} | {rr['tp']}/{rr['fp']}/{rr['fn']} | {cc['tp']}/{cc['fp']}/{cc['fn']} |")
    lines += ["", "## Examples (first per pair, up to 3 pairs, per layer)", ""]
    for key, label in (("FN_examples", "FN"), ("FP_examples", "FP")):
        for l in LAYERS:
            ex = []
            seen = set()
            for r in reports:
                for e in r[key].get(l, []):
                    if r["pair"] not in seen:
                        seen.add(r["pair"])
                        ex.append((r["pair"], e))
                        break
            if ex:
                lines.append(f"### {label} {l} {NAMES[l]}")
                for pair, e in ex[:4]:
                    lines.append(f"- {pair} page={e.get('page')} old={e['old']!r} new={e['new']!r} addr_old={e['old_addr']} addr_new={e['new_addr']} -- {e['reason']}")
                lines.append("")
    lines += ["", notes]
    return "\n".join(lines) + "\n"


NOTES = """## Findings, root causes and L7 audit (hand-written; numbers above are regenerated, this text is not)

Frozen tree: worktree of 3b336f3. Line numbers below refer to that tree (`app/...`); the live `app/` may have moved.
Totals reproduce the scorer: TP=26 FP=86 FN=201, F1=0.153 (matches `results/candidate-h2.json`, holdout 0.153, dev 0.939).

### Ranking (FN + FP, symptom attribution to the first failing layer)

| Rank | Layer | FN | FP | total | one-line cause |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | L3 table pairing / refusal | 98 | 44 | 142 | pagination/shape differences between old and new produce fragments with different column counts or no header, `_pair_grids` pairs only one fragment; every other fragment becomes `REFUSED_IRREGULAR` with no rows |
| 2 | L2 grid parse | 98 | 31 | 129 | blank-heavy / banner-row / rowspan tables are cut into 2-3 row fragments or not detected; multi-page panels not joined; numbering row and repeated headers kept as body |
| 3 | L4 row alignment | 5 | 11 | 16 | headerless fragments lose their first body row to header detection; tiny 1-2 row 2-column fragments with no key column are reported delete+add |
| 4 | L1, L5, L6 | 0 | 0 | 0 | no loss observed; every oracle non-blank cell string is present in the extracted tokens; every cell reaching L6 with correct upstream is a TP |

Uncertainty: L3 is largely a consequence of L2 (fragmentation changes grid shapes, which defeats pairing). Attribution is "first layer that is wrong",
so an L2-fixed run would move most L3 loss back into L2 or recover it. L4-L6 are almost untested on these pairs because upstream failures hide
them; 0 L5/L6 loss means "no evidence of loss", not "proved correct". The dev pairs (F1 0.939) suggest L4-L6 work when grids are clean.
FP attribution to L3/L2 for `(row, None)` reports uses the refinement in the script (oracle partner row lives in an unpaired fragment or in no grid).

### L1 PDF extraction (0 loss)
Token recall of oracle cell text in `extract_pdf_lines` page text is 100% on all 16 sides (table above), and `extract_pdf` text equals the line text.
Contiguous-substring recall is lower (e.g. 19 old 45%) only because wrapped cells are interleaved with neighbouring columns in line order
(`Xưởng 2.2 / sơ chế` in 17 new). That is recovered or lost in L2, not L1. No diacritic or number-format mangling was found (`2.450.000`, `125,5`, `m²` intact).

### L2 grid parse: three minimal examples
1. Pair 17, page 1 (old and new): 14-row, 6/7-column table, almost all body cells blank (bid form). Engine parsed 2 grids of 2 columns and 2-4 rows
   (old 6/14 and new 4/14 oracle rows covered, 2/6 and 2/7 columns). Oracle cell r04/amount `''` -> `'307.475.000'` ("Nhà kho"): no grid row exists on either side.
   Logic: `app/parsers/contract_parser.py:783` `min_body_cells(width)=max(2,(3*width+4)//5)` requires >=60% populated cells for a body row; sparse form rows never qualify. 18 FN, all L2.
2. Pair 24, old page 1 (render checked): full-width section banners ("Bộ vi xử lý", "Bộ nhớ trong (RAM)", "Ổ cứng") and blank spec cells ("Tốc độ CPU" with empty value)
   split one 21-row 2-column table into fragments of 3, 2, 5 and 2 rows. Oracle r04/spec `''` -> `'1,3 GHz'` has no grid row (FN). The repeated page-2 header
   "Nội dung | Thông số kỹ thuật" is kept as a body row inside old grid 4 (`panel_spans`=2), producing the FP `('laptop','@old:n0001:4:561','item') 'Nội dung'`.
   Logic: `contract_parser.py:639` `_detect_pdf_geometry_runs` (run breaks at rows that fail `min_body_cells`), panel join `contract_parser.py:996` `_join_pdf_table_panels`.
3. Pair 19, old pages 1-5 (render checked): header has a second shaded row `1 2 3 4 5 6 7` (column numbering). Engine uses `_header_depth`=1, so the numbering row is a body row:
   7 FP cells at ungrounded addresses (`'@old:n0001:0:138'`, value `'1'..'7'`), and the 5 same-shaped (7 col) panels are not joined: the gap between pages is empty
   (the "(tiếp theo)" title is masked), the page-overflow test needs the last row below 70% of page height (page 1's table ends at about 46% of the page in the render),
   and the ordinal fallback at `contract_parser.py:1046-1066` compares the previous STT (`5`) with the numbering row's `1` instead of the first data row (`6`). Result: 5 grids, 2 junk rows each.
   Probable cause, verified by instrumenting `_join_pdf_table_panels` (gap lengths all 0, header depth 1 on every grid); the ordinal-row link is by reading the code, not by patching it.
   Also pair 19 new: price/amount columns are blank on continuation pages, so those pages parse as 6 columns and page 1 as 8 (no join; also a prose line between header pages).
   Pair 22 old/new (render checked): STT/name cells are row-spanned over 2-4 step rows; the engine keeps only 9 of 66 oracle rows (23 FN in rows absent from every grid).

### L3 table pairing / status: three minimal examples
1. Pair 19: old 5 grids x 7 cols, new 5 grids x 8/6/6/6/6 cols. `_pair_grids` pairs only grid 0 (`COMPLETE`, 12 rows); grids 1-4 become `REFUSED_IRREGULAR` (empty rows).
   38 FN + 36 FP: e.g. FN old r05/description `'Theo quy định tại chương V.'` (column deleted in new), FP new r12/id `'13'` reported as an added row although old r12 exists in old grid 2.
   Logic: `app/engines/table_diff.py:1523` `_pair_grids` (body overlap < 0.35 skip, score >= 0.35 at `:1581/:1592`), unpaired -> refused at `:1745-1766`.
2. Pair 21 (render checked): old grid 4 cols x 3 rows (header row not in grid), new grid 7 cols x 4 rows, columns reordered and one added. One REFUSED diff, 0 of 22 expected cells recovered,
   e.g. quote/r01/amount `''` -> `'65.000.000'`, install/discount rows added. Same mechanism and lines as above.
3. Pair 24: 5 of 5 COMPLETE diffs have `has_header=True` although the first grid row is a body row (header audit column). Example: old grid 2 / new grid 1,
   row "RAM | 8GB (2 x 4GB)" -> "16GB (2 x 8GB)" is dropped as a header (diff rows start at "Loại RAM"); FN `('laptop','r08','spec')`.
   Logic: `table_diff.py:111-141` `_detect_header` rule (b) (non-numeric row 0 plus numeric-looking data rows) and `table_diff.py:943`. This is counted under L4 ("row not reported at all"), but it is a header-detection fault.

### L4 / L5 / L6
L4 (16): FN 5 and FP 11. Pair 20 r03 and pair 24 r20 / r43 reported as delete+add; pair 24 old grid 4 (5 rows incl. a repeated header) vs new grid 2 (2 rows) gives `key_columns=[]` and all rows `DELETED`/`ADDED`
(`table_diff.py:690` `_align_rows`, key selection `:529`). L5 = 0 (column-pair FP = 0 in every pair; the 30 column-pair FN occur only where the whole table was refused or not parsed: 17, 18, 21, 23). L6 = 0: all 26 TP cells and no FN/FP reached the cell layer with correct upstream.

### L7 scorer / oracle audit (evidence from rendered pages; sample, not exhaustive)
Rendered with pypdfium2 (scale 1.6) and viewed: 17 old/new p1, 19 old p1, 20 old/new p1, 21 old/new (text + layout), 22 old p1, 23 old/new p1, 24 old p1.
Verdict: no scorer bug demonstrated. Findings:
- (confirmed, NOT a defect) Every non-blank expected value is present in the page text (L1 recall 100%), so there are no "expected but not rendered" non-blank cells.
- (confirmed, NOT a scorer defect) Header replicas and the numbering row: the oracle excludes them as layout (`1 2 3 4 5 6 7` in 19 old p1 is visibly a shaded header row); the engine reports them as body cells
  (7 FP in 19, 2 FP in 24). The scorer is right to count them as FP.
- (design limit, evidence-based) Oracle row identity comes from edit lineage and is sometimes unobservable in the PDFs. 23 old p1 row "Hàng hoá thứ n | Mn" is paired with new row
  "2 | Bộ chuyển đổi USB-C | ... | 125.00" (oracle r02, 8 expected cells); 23 old "Hàng hoá thứ 1 | M1" with "1 | Máy tính xách tay"; 20 old r03 "Tiêu chuẩn chi tiết được xác định là không đạt. | Không đạt"
  with new "Thiếu minh chứng cho yêu cầu bắt buộc. | Hồ sơ bị loại" (zero shared tokens, the outcome column is gone and rows are reordered). A content-based engine cannot recover these;
  see the "zero shared tokens" column (7 FN in 23, 2 in 20). A reader would equally call them delete+add, so this is an oracle assumption, not a bug; it caps recall.
- (design limit) Oracle rows are physical rows. In 22 old p1 the STT and name cells are row-spanned over 2-4 step lines with borders between steps; the oracle has 4 rows for feature 5 and puts id/name at the anchor row,
  while the engine treats step lines as wrapped continuation of one row (joined with `continuation_spans`). 5 FN sit in such continuation rows (first two columns blank); the scorer's anchor rule is consistent
  with the oracle, so this is a granularity mismatch rather than a mis-scoring.
- (inflation, by design) Structural edits expand to populated cells: 19 has 38 of 59 expected cells from one deleted column (`description`, boilerplate "Theo quy định tại chương V."), 22 has 19 of 35 from the
  deleted STT column. Per the README ("structural changes count populated cells once") this is intended, but pair-level F1 is dominated by whether one fragment is paired.
- (blank placeholders) 26 of 40 expected cells in 18 and 8 of 18 in 17 are blank -> filled (bid forms). The old blank cells exist in the PDF (17 old p1 empty cells), so they are legitimate; they are lost at L2/L3 because
  blank cells give the geometry detector nothing to anchor on, not because the oracle is wrong.
- Not verified: whether the scorer's column grounding (`run_eval.py:142-180`, a grid column needs a single oracle column vote) drops columns that straddle merged cells; no FP/FN in this run carried an
  ungrounded column (only ungrounded rows), so no evidence either way.

### Single highest-leverage fix per layer
- L1: none needed (0 loss). Keep `extract_pdf_lines` word boxes; do not touch.
- L2: make row admission in `_detect_pdf_geometry_runs` (`contract_parser.py:783`) tolerant to sparse rows and full-width banner rows, using the grid's established anchors (header or neighbouring rows) instead of the 60% populated-cell rule, and treat a numbering row (`1 2 3 ...`) after a header as header depth 2 so panels join.
- L3: pair fragments by consolidated panel (join pages first) and, when a grid pair is refused or unpaired, fall back to pairing by shared row-key/ordinal column rather than whole-grid body overlap; do not emit `REFUSED_IRREGULAR` for a fragment whose counterpart fragment exists (`table_diff.py:1523`, `:1745`).
- L4: stop `_detect_header` rule (b) (`table_diff.py:111-141`) from consuming a first row of a headerless fragment (require a lexeme/shared-label cue or a header on the page, not just numeric data below a text row).
- L5: no loss observed; nothing to change until upstream is fixed (re-run this script afterwards).
- L6: no loss observed; nothing to change.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--pairs", nargs="*", default=[str(i) for i in range(17, 25)])
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "results")
    ap.add_argument("--notes", type=Path, default=None, help="markdown appended verbatim (hand-written L7 section)")
    ap.add_argument("--label", default=None, help="range label for titles/output names, e.g. 25-32 (default: first-last of --pairs)")
    ap.add_argument("--tree-label", default=None)
    ap.add_argument("--scorer-version", type=int, default=1)
    args = ap.parse_args()
    global RANGE_LABEL, TREE_LABEL, SCORER_VERSION
    SCORER_VERSION = args.scorer_version
    RANGE_LABEL = args.label or (f"{args.pairs[0]}-{args.pairs[-1]}" if args.pairs else RANGE_LABEL)
    if args.tree_label:
        TREE_LABEL = args.tree_label
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree))
    sys.path.insert(0, str(tree / "experiments" / "blitz"))
    import run_eval as R  # noqa: E402  (frozen copy: ROOT = tree/experiments/blitz)
    paths = [p for p in sorted((R.ROOT / "ground_truth").glob("*.json")) if p.name[:2] in {x.zfill(2) for x in args.pairs}]
    reports = [pair_report(R, p) for p in paths]
    notes = args.notes.read_text(encoding="utf-8") if args.notes else NOTES
    args.out.mkdir(exist_ok=True)
    (args.out / f"layer_attribution_{RANGE_LABEL}.json").write_text(json.dumps(reports, ensure_ascii=False, indent=1, default=list) + "\n", encoding="utf-8")
    (args.out / f"layer_attribution_{RANGE_LABEL}.md").write_text(render_md(reports, notes), encoding="utf-8")
    print((args.out / f"layer_attribution_{RANGE_LABEL}.md").read_text(encoding="utf-8")[:6000])


if __name__ == "__main__":
    main()
