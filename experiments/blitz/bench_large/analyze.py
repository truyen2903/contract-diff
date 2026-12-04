"""Accuracy against injected ground truth. Pure functions over a pickled structured result."""
import json, re
from pathlib import Path


def norm(s):
    return " ".join((s or "").split())


def body(n):
    return n["own_text"][n.get("body_offset") or 0:]


def overlap(span, a, b):
    return bool(span) and span["start"] < b and a < span["end"]


def analyze_synth(res, truth):
    old = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    new = {n["node_id"]: n for n in res["new_document"]["nodes"]}
    by_old_label = {}
    for n in old.values():
        if n["node_type"] == "CLAUSE":
            by_old_label.setdefault(n["number_label"], []).append(n)
    rows_by_old = {r["old_node_id"]: r for r in res["alignments"] if r["old_node_id"]}
    rows_by_new = {r["new_node_id"]: r for r in res["alignments"] if r["new_node_id"]}
    explained = set()  # ids(row index) of rows legitimately touched by injected edits
    idx_of = {id(r): i for i, r in enumerate(res["alignments"])}
    out = {"per_type": {}, "items": []}

    def rec(t, ok, level, note=""):
        d = out["per_type"].setdefault(t["type"], {"n": 0, "found": 0})
        d["n"] += 1; d["found"] += 1 if ok else 0
        out["items"].append({"type": t["type"], "anchor": t["anchor"], "found": ok, "level": level, "note": note})

    # index text -> deleted / added rows for clause truths
    deleted_text = {}
    added_text = {}
    for r in res["alignments"]:
        if r["category"] == "DELETED" and r["old_node_id"]:
            deleted_text.setdefault(norm(body(old[r["old_node_id"]]))[:60], r)
        if r["category"] == "ADDED" and r["new_node_id"]:
            added_text.setdefault(norm(body(new[r["new_node_id"]]))[:60], r)
    move_rel_nodes = set()
    for rel in res["relations"]:
        if "MOVE" in rel["relation_type"] and not rel["relation_type"].startswith("TABLE_ROW"):
            for m in rel["members"]:
                move_rel_nodes.add((m["side"], m["node_id"]))
    # collect table rows/cell diffs
    tbl_rows, tbl_cells = [], []
    for r in res["alignments"]:
        for t in r.get("table_diffs") or []:
            for row in t["rows"]:
                tbl_rows.append((r, row))
                for c in row["cell_diffs"]:
                    on = old[r["old_node_id"]]["own_text"] if r["old_node_id"] else ""
                    nn = new[r["new_node_id"]]["own_text"] if r["new_node_id"] else ""
                    ot = norm(on[c["old_span"]["start"]:c["old_span"]["end"]]) if c.get("old_span") else ""
                    nt = norm(nn[c["new_span"]["start"]:c["new_span"]["end"]]) if c.get("new_span") else ""
                    tbl_cells.append((r, row, ot, nt))
    matched_cells, matched_rows = set(), set()
    word_ok_spans = {}
    for t in truth:
        ty = t["type"]
        if ty == "prose_numeric":
            cands = [n for n in by_old_label.get(t["anchor"], []) if t["old_value"] in n["own_text"]]
            if not cands:
                rec(t, False, "no_old_node"); continue
            n = cands[0]; row = rows_by_old.get(n["node_id"])
            if not row or not row["new_node_id"]:
                rec(t, False, "node_unpaired"); continue
            explained.add(idx_of[id(row)])
            p = n["own_text"].find(t["old_value"]); q = new[row["new_node_id"]]["own_text"].find(t["new_value"])
            hit = any(overlap(w.get("old_span"), p, p + len(t["old_value"])) or
                      (q >= 0 and overlap(w.get("new_span"), q, q + len(t["new_value"]))) for w in row["word_changes"])
            word_ok_spans.setdefault(idx_of[id(row)], []).append((p, p + len(t["old_value"]), q, q + len(t["new_value"])))
            ent = bool(row["entity_deltas"])
            rec(t, hit, "word_change" if hit else ("row_flagged_only" if row["change_types"] else "missed"),
                f"entity_delta={ent}")
        elif ty == "table_numeric":
            hit = None
            for r, row, ot, nt in tbl_cells:
                if ot == t["old_value"] and nt == t["new_value"]:
                    hit = (r, row); break
            if hit:
                matched_cells.add(id(hit[1])); explained.add(idx_of[id(hit[0])])
            rec(t, bool(hit), "cell_diff" if hit else "missed")
        elif ty == "row_added":
            hit = [(r, row) for r, row in tbl_rows if row["status"] == "ADDED" and norm(row["row_key"]) == t["new_value"]]
            if hit: matched_rows.add(id(hit[0][1])); explained.add(idx_of[id(hit[0][0])])
            rec(t, bool(hit), "row_status")
        elif ty == "row_deleted":
            hit = [(r, row) for r, row in tbl_rows if row["status"] == "DELETED" and norm(row["row_key"]) == t["old_value"]]
            if hit: matched_rows.add(id(hit[0][1])); explained.add(idx_of[id(hit[0][0])])
            rec(t, bool(hit), "row_status")
        elif ty == "row_reordered":
            keys = {t["old_value"], t["new_value"]}
            hit = [(r, row) for r, row in tbl_rows if row["status"] == "MOVED" and norm(row["row_key"]) in keys]
            for r, row in hit: matched_rows.add(id(row)); explained.add(idx_of[id(r)])
            rec(t, bool(hit), "row_moved" if hit else "missed")
        elif ty == "clause_deleted":
            r = deleted_text.get(norm(t["old_value"])[:60])
            if r: explained.add(idx_of[id(r)])
            rec(t, bool(r), "DELETED_row")
        elif ty == "clause_added":
            r = added_text.get(norm(t["new_value"])[:60])
            if r: explained.add(idx_of[id(r)])
            rec(t, bool(r), "ADDED_row")
        elif ty == "clause_moved":
            key = norm(t["old_value"])
            pair = None
            for r in res["alignments"]:
                if r["old_node_id"] and r["new_node_id"] and norm(body(old[r["old_node_id"]])) == key \
                        and old[r["old_node_id"]]["parent_id"] and new[r["new_node_id"]]["parent_id"] \
                        and old[r["old_node_id"]]["parent_id"] != new[r["new_node_id"]]["parent_id"]:
                    pair = r; break
            od = deleted_text.get(key[:60]); ad = added_text.get(key[:60])
            relmv = any(("old", n["node_id"]) in move_rel_nodes for n in old.values() if norm(n["own_text"]) == key) \
                if False else False
            if pair:
                explained.add(idx_of[id(pair)]); rec(t, True, "aligned_across_parents")
            elif od and ad:
                explained.update([idx_of[id(od)], idx_of[id(ad)]]); rec(t, True, "deleted+added")
            elif od or ad:
                explained.add(idx_of[id((od or ad))]); rec(t, False, "deleted_xor_added")
            else:
                rec(t, False, "missed")
    # false positives
    fp_rows = [i for i, r in enumerate(res["alignments"]) if r["node_type"] == "CLAUSE"
               and (r["change_types"] or r["category"] in ("ADDED", "DELETED")) and i not in explained]
    fp_words = 0
    for i, spans in word_ok_spans.items():
        for w in res["alignments"][i]["word_changes"]:
            if not any(overlap(w.get("old_span"), a, b) or overlap(w.get("new_span"), c, d) for a, b, c, d in spans):
                fp_words += 1
    fp_table_rows = sum(1 for r, row in tbl_rows if row["status"] != "UNCHANGED" and id(row) not in matched_rows
                        and not row["cell_diffs"])
    fp_cells = sum(1 for r, row, ot, nt in tbl_cells if id(row) not in matched_cells and not any(
        t2["type"] == "table_numeric" and ot == t2["old_value"] and nt == t2["new_value"] for t2 in truth))
    out.update(fp_clause_rows=len(fp_rows), fp_word_changes_in_edited_rows=fp_words, fp_table_rows=fp_table_rows,
               fp_table_cells=fp_cells,
               article_rows_modified=sum(1 for r in res["alignments"] if r["node_type"] == "ARTICLE" and r["change_types"]),
               total_found=sum(d["found"] for d in out["per_type"].values()), total_truth=len(truth),
               numeric_found=sum(out["per_type"].get(k, {"found": 0})["found"] for k in ("prose_numeric", "table_numeric")),
               numeric_total=sum(out["per_type"].get(k, {"n": 0})["n"] for k in ("prose_numeric", "table_numeric")))
    return out


def changes_summary(res):
    """Self-compare check: number of any reported change."""
    al = res["alignments"]
    rows = sum(1 for r in al if r["change_types"] or r["category"] != "UNCHANGED" or r["word_changes"])
    trows = sum(1 for r in al for t in (r.get("table_diffs") or []) for row in t["rows"] if row["status"] != "UNCHANGED" or row["cell_diffs"])
    return {"changed_alignment_rows": rows, "changed_table_rows": trows, "relations": len(res["relations"]),
            "total_changes": rows + trows + len(res["relations"])}


def analyze_real(res, truth, old_pdf):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(old_pdf))
    old = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    dtext = norm(" ".join(old[r["old_node_id"]]["own_text"] for r in res["alignments"] if r["category"] == "DELETED" and r["old_node_id"]))
    modtext = norm(" ".join(old[r["old_node_id"]]["own_text"] for r in res["alignments"] if r["old_node_id"] and r["change_types"]))
    found = []
    for p in truth["deleted_old_pages_0based"]:
        lines = [norm(l) for l in doc[p].get_textpage().get_text_range().splitlines()]
        probes = [l for l in lines if len(l) >= 30][:6]
        if not probes:
            found.append({"page": p, "probes": 0, "in_deleted": 0, "in_deleted_or_modified": 0}); continue
        found.append({"page": p, "probes": len(probes), "in_deleted": sum(1 for l in probes if l in dtext),
                      "in_deleted_or_modified": sum(1 for l in probes if l in dtext or l in modtext)})
    tot = sum(f["probes"] for f in found)
    return {"deleted_pages": found, "probe_recall_deleted": (sum(f["in_deleted"] for f in found) / tot) if tot else None,
            "probe_recall_deleted_or_modified": (sum(f["in_deleted_or_modified"] for f in found) / tot) if tot else None,
            "alignment_categories": __import__("collections").Counter(r["category"] for r in res["alignments"]),
            "relations": __import__("collections").Counter(r["relation_type"] for r in res["relations"]),
            "note": "page-level truth only (public PDFs cannot be edited in-place); swapped pages have no direct matcher"}
