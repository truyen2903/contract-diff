"""Final accuracy analysis vs injected truth (extends analyze.py). Pure functions over a pickled structured result.

Anchoring: every generated clause text starts with its unique id ("N.k." or "PLn-k."), so nodes are located by that id,
not by the (possibly repeated) boilerplate text.
"""
import re, collections
from analyze import changes_summary, analyze_real as _unused  # noqa: F401  (changes_summary re-exported)

ID_RE = re.compile(r"^\W*((?:PL\d+-)?\d+\.\d+)\s*\.")


def norm(s):
    return " ".join((s or "").split())


def body(n):
    return n["own_text"][n.get("body_offset") or 0:]


def overlap(span, a, b):
    return bool(span) and span["start"] < b and a < span["end"]


def node_id_of(n):
    m = ID_RE.match(n["own_text"] or "")
    return m.group(1) if m else None


def analyze_synth(res, truth):
    old = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    new = {n["node_id"]: n for n in res["new_document"]["nodes"]}
    by_old_id, by_new_id = {}, {}
    for n in old.values():
        k = node_id_of(n)
        if k: by_old_id.setdefault(k, []).append(n)
    for n in new.values():
        k = node_id_of(n)
        if k: by_new_id.setdefault(k, []).append(n)
    rows_by_old = {r["old_node_id"]: r for r in res["alignments"] if r["old_node_id"]}
    rows_by_new = {r["new_node_id"]: r for r in res["alignments"] if r["new_node_id"]}
    idx_of = {id(r): i for i, r in enumerate(res["alignments"])}
    explained = set()
    out = {"per_type": {}, "items": []}

    def rec(t, ok, level, note=""):
        d = out["per_type"].setdefault(t["type"], {"n": 0, "found": 0})
        d["n"] += 1; d["found"] += 1 if ok else 0
        out["items"].append({"type": t["type"], "anchor": t["anchor"], "found": ok, "level": level, "note": note,
                             "sim": bool(t.get("simultaneous"))})

    def find_old(t):
        c = [n for n in by_old_id.get(t["anchor"], []) if (t["old_value"] or "") in n["own_text"]]
        if c: return c[0]
        key = t["anchor"] + ". "      # annex clauses live inside a PARAGRAPH blob: locate by substring
        c = [n for n in old.values() if key in n["own_text"] and (t["old_value"] or "") in n["own_text"][n["own_text"].find(key):]]
        return c[0] if c else None

    def loc(text, anchor, value):
        i = text.find(anchor + ". ")
        return text.find(value, max(i, 0))

    deleted_by_old = {}
    added_text = {}
    for r in res["alignments"]:
        if r["category"] == "DELETED" and r["old_node_id"]:
            deleted_by_old[r["old_node_id"]] = r
        if r["category"] == "ADDED" and r["new_node_id"]:
            added_text.setdefault(norm(body(new[r["new_node_id"]]))[:60], r)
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
                    tbl_cells.append((r, row, ot, nt, norm(on)))
    def caption_of(t):
        m = re.match(r"T(\d+)R", t["anchor"]); i = m.group(1) if m else "0"
        return f"Bảng {i}. Bảng khối lượng và đơn giá hạng mục số {i}"

    def why_missed(item, side="old"):
        """Layer attribution for a missed table edit, keyed by the row item name."""
        d = old if side == "old" else new
        ns = [n for n in d.values() if item in norm(n["own_text"])]
        if not ns: return "item_text_absent_from_nodes(extraction/parse)"
        n = ns[0]; r = (rows_by_old if side == "old" else rows_by_new).get(n["node_id"])
        if not r: return "node_has_no_alignment_row"
        if not (r["old_node_id"] and r["new_node_id"]): return "table_node_unpaired:" + r["category"]
        tds = r.get("table_diffs") or []
        if not tds: return "node_paired_no_table_diff"
        st = [t["table_status"] for t in tds]
        if any(x != "COMPLETE" for x in st): return "table_refused:" + ",".join(sorted(set(x for x in st if x != "COMPLETE")))
        for t in tds:
            for row in t["rows"]:
                if item in norm(row["row_key"]): return "table_complete_row_present_status_" + row["status"]
        return "table_complete_row_missing_in_diff"

    matched_cells, matched_rows = set(), set()
    causes = collections.Counter()
    word_ok_spans = {}
    for t in truth:
        ty = t["type"]
        if ty in ("prose_numeric", "prose_negation"):
            n = find_old(t)
            if not n:
                rec(t, False, "no_old_node"); continue
            row = rows_by_old.get(n["node_id"])
            if not row or not row["new_node_id"]:
                rec(t, False, "node_unpaired"); continue
            explained.add(idx_of[id(row)])
            p = loc(n["own_text"], t["anchor"], t["old_value"]); q = loc(new[row["new_node_id"]]["own_text"], t["anchor"], t["new_value"])
            hit = any(overlap(w.get("old_span"), p, p + len(t["old_value"])) or
                      (q >= 0 and overlap(w.get("new_span"), q, q + len(t["new_value"]))) for w in row["word_changes"])
            word_ok_spans.setdefault(idx_of[id(row)], []).append((p, p + len(t["old_value"]), q, q + len(t["new_value"])))
            rec(t, hit, "word_change" if hit else ("row_flagged_only" if row["change_types"] else "missed"),
                f"entity_delta={bool(row['entity_deltas'])}")
        elif ty == "table_numeric":
            ov, nv = norm(t["old_value"]), norm(t["new_value"]); hit = None
            for r, row, ot, nt, ontext in tbl_cells:
                if (t.get("item") or caption_of(t)) not in ontext: continue
                if (ot == ov and nt == nv) or (ot and nt and ot in ov and nt in nv):
                    hit = (r, row); break
            if hit:
                matched_cells.add(id(hit[1])); explained.add(idx_of[id(hit[0])])
            w = "" if hit else why_missed(t.get("item") or caption_of(t))
            if w: causes[w] += 1
            rec(t, bool(hit), "cell_diff" if hit else "missed", w)
        elif ty in ("row_added", "row_deleted", "row_reordered"):
            if ty == "row_added":
                hit = [(r, row) for r, row in tbl_rows if row["status"] == "ADDED" and t["new_value"] in norm(row["row_key"])]
            elif ty == "row_deleted":
                hit = [(r, row) for r, row in tbl_rows if row["status"] == "DELETED" and t["old_value"] in norm(row["row_key"])]
            else:
                hit = [(r, row) for r, row in tbl_rows if row["status"] == "MOVED" and any(k in norm(row["row_key"]) for k in (t["old_value"], t["new_value"]))]
            for r, row in hit[:1] if ty != "row_reordered" else hit:
                matched_rows.add(id(row)); explained.add(idx_of[id(r)])
            w = "" if hit else why_missed(caption_of(t), "old")
            if w: causes["row:" + w] += 1
            rec(t, bool(hit), "row_status", w)
        elif ty == "clause_deleted":
            n = find_old(t); r = deleted_by_old.get(n["node_id"]) if n else None
            lvl = "DELETED_row"
            if r: explained.add(idx_of[id(r)])
            elif n and node_id_of(n) != t["anchor"]:     # clause inside an annex blob: needs a word_change over its text range
                rr = rows_by_old.get(n["node_id"]); p = loc(n["own_text"], t["anchor"], t["old_value"])
                if rr and any(overlap(w.get("old_span"), p, p + len(t["old_value"])) for w in rr["word_changes"]):
                    r = rr; lvl = "annex_word_change"; explained.add(idx_of[id(rr)])
            rec(t, bool(r), lvl)
        elif ty == "clause_added":
            ns = by_new_id.get(t["anchor"], [])
            r = next((rows_by_new[n["node_id"]] for n in ns if n["node_id"] in rows_by_new and rows_by_new[n["node_id"]]["category"] == "ADDED"), None)
            if r: explained.add(idx_of[id(r)])
            rec(t, bool(r), "ADDED_row")
        elif ty == "clause_moved":
            n = find_old(t); key = norm(t["old_value"])
            r = rows_by_old.get(n["node_id"]) if n else None
            if r and r["new_node_id"] and old[r["old_node_id"]]["parent_id"] and new[r["new_node_id"]]["parent_id"] \
                    and old[r["old_node_id"]]["parent_id"] != new[r["new_node_id"]]["parent_id"]:
                explained.add(idx_of[id(r)]); rec(t, True, "aligned_across_parents", r["category"])
            elif r and r["category"] == "DELETED" and added_text.get(norm(body(n))[:60]):
                explained.update([idx_of[id(r)], idx_of[id(added_text[norm(body(n))[:60]])]]); rec(t, True, "deleted+added")
            else:
                rec(t, False, "missed", r["category"] if r else "no_row")
        elif ty == "annex_moved":
            hdr = f"PHỤ LỤC {t['annex']}."
            ns = [n for n in old.values() if (n["own_text"] or "").lstrip().startswith(hdr)]
            cats = collections.Counter()
            for n in ns:
                r = rows_by_old.get(n["node_id"])
                cats[r["category"] if r else "no_row"] += 1
                if r:
                    explained.add(idx_of[id(r)])
                    if r["new_node_id"]: explained.add(idx_of[id(rows_by_new[r["new_node_id"]])])
            rec(t, bool(ns) and all(k not in ("UNCHANGED", "no_row") for k in cats), "annex_blob_row_changed", repr(dict(cats)))
    # explained ancestors (container rows legitimately modified when a child changes)
    anc = set(); parent = {}
    for nodes in (old, new):
        for n in nodes.values(): parent[n["node_id"]] = n["parent_id"]
    for i in list(explained):
        r = res["alignments"][i]
        for nid, d in ((r["old_node_id"], old), (r["new_node_id"], new)):
            while nid and d.get(nid) and d[nid]["parent_id"]:
                nid = d[nid]["parent_id"]
                if nid in rows_by_old and d is old: anc.add(idx_of[id(rows_by_old[nid])])
                if nid in rows_by_new and d is new: anc.add(idx_of[id(rows_by_new[nid])])
    changed = lambda r: bool(r["change_types"]) or r["category"] in ("ADDED", "DELETED", "MOVED", "MOVED_AND_MODIFIED", "RENUMBERED", "MODIFIED")
    fp_clause = [i for i, r in enumerate(res["alignments"]) if r["node_type"] == "CLAUSE" and changed(r) and i not in explained]
    fp_other = [i for i, r in enumerate(res["alignments"]) if r["node_type"] != "CLAUSE" and changed(r) and i not in explained and i not in anc]
    fp_words = 0
    for i, spans in word_ok_spans.items():
        if res["alignments"][i]["node_type"] != "CLAUSE": continue
        for w in res["alignments"][i]["word_changes"]:
            if not any(overlap(w.get("old_span"), a, b) or overlap(w.get("new_span"), c, d) for a, b, c, d in spans):
                fp_words += 1
    fp_table_rows = sum(1 for r, row in tbl_rows if row["status"] != "UNCHANGED" and id(row) not in matched_rows and not row["cell_diffs"])
    truth_cells = [(t["old_value"], t["new_value"]) for t in truth if t["type"] == "table_numeric"]
    fp_cells = sum(1 for r, row, ot, nt, ontext in tbl_cells if id(row) not in matched_cells and not any(
        ot and nt and ot in a and nt in b for a, b in truth_cells))
    changed_clause_rows = sum(1 for r in res["alignments"] if r["node_type"] == "CLAUSE" and changed(r))
    unchanged_clause_rows = sum(1 for r in res["alignments"] if r["node_type"] == "CLAUSE" and not changed(r))
    pt = out["per_type"]
    g = lambda *ks: (sum(pt.get(k, {"found": 0})["found"] for k in ks), sum(pt.get(k, {"n": 0})["n"] for k in ks))
    out["table_miss_causes"] = dict(causes)
    out.update(fp_clause_rows=len(fp_clause), fp_other_rows=len(fp_other), fp_word_changes_in_edited_rows=fp_words,
               fp_table_rows=fp_table_rows, fp_table_cells=fp_cells,
               changed_clause_rows=changed_clause_rows, unchanged_clause_rows=unchanged_clause_rows,
               clause_row_precision=(1 - len(fp_clause) / changed_clause_rows) if changed_clause_rows else None,
               total_found=sum(d["found"] for d in pt.values()), total_truth=len(truth),
               prose_numeric=g("prose_numeric"), prose_negation=g("prose_negation"), table_numeric=g("table_numeric"),
               clause_structural=g("clause_added", "clause_deleted", "clause_moved"), annex_moved=g("annex_moved"),
               row_ops=g("row_added", "row_deleted", "row_reordered"),
               simultaneous=[sum(1 for i in out["items"] if i["sim"] and i["found"]), sum(1 for i in out["items"] if i["sim"])])
    kinds = collections.defaultdict(lambda: [0, 0])
    for t, it in zip([t for t in truth if t["type"] == "table_numeric"], [i for i in out["items"] if i["type"] == "table_numeric"]):
        kinds[t["kind"]][1] += 1; kinds[t["kind"]][0] += 1 if it["found"] else 0
    out["table_numeric_by_kind"] = dict(kinds)
    return out


def analyze_real(res, truth, old_pdf):
    """Page-level truth: deleted / duplicated / swapped pages. Probes = text lines (>=30 chars) of those pages."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(old_pdf))
    old = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    new = {n["node_id"]: n for n in res["new_document"]["nodes"]}
    A = res["alignments"]
    txt = lambda ids, d: norm(" ".join(d[i]["own_text"] for i in ids if i))
    dtext = txt([r["old_node_id"] for r in A if r["category"] == "DELETED"], old)
    atext = txt([r["new_node_id"] for r in A if r["category"] == "ADDED"], new)
    mtext = txt([r["old_node_id"] for r in A if r["old_node_id"] and r["change_types"]], old)
    mtext_new = txt([r["new_node_id"] for r in A if r["new_node_id"] and r["change_types"]], new)

    def probes(p):
        lines = [norm(l) for l in doc[p].get_textpage().get_text_range().splitlines()]
        return [l for l in lines if len(l) >= 30][:8]

    res_out = {}
    for key, pages, sides in (("deleted", truth["deleted_old_pages_0based"], (dtext, mtext)),
                              ("duplicated", truth["duplicated_old_pages_0based"], (atext, mtext_new)),
                              ("swapped", [x for p in truth["swapped_old_pages_0based"] for x in p], (mtext + " " + mtext_new, ""))):
        tot = strict = loose = 0
        for p in pages:
            for l in probes(p):
                tot += 1
                strict += l in sides[0]; loose += (l in sides[0]) or (bool(sides[1]) and l in sides[1])
        res_out[key] = {"pages": len(pages), "probes": tot, "strict": strict, "strict_or_modified": loose}
    # relations of MOVE type indicate swaps found
    rel = collections.Counter(r["relation_type"] for r in res["relations"])
    changed_rows = [r for r in A if r["change_types"] or r["category"] in ("ADDED", "DELETED")]
    aff = set()
    for key in ("deleted_old_pages_0based", "duplicated_old_pages_0based"):
        for p in truth[key]:
            for q in (p - 1, p, p + 1): aff.add(q)
    for a, b in truth["swapped_old_pages_0based"]:
        for q in (a - 1, a, b, b + 1): aff.add(q)
    affected_text = norm(" ".join(l for p in aff if 0 <= p < len(doc) for l in probes(p)))
    unexplained = 0
    for r in changed_rows:
        n = old.get(r["old_node_id"]) or new.get(r["new_node_id"])
        ls = [norm(l) for l in (n["own_text"] or "").splitlines() if len(norm(l)) >= 30][:4] if n else []
        if ls and not any(l in affected_text for l in ls):
            unexplained += 1
    res_out.update(changed_rows=len(changed_rows), changed_rows_not_near_affected_pages=unexplained,
                   relations=dict(rel), alignment_categories=dict(collections.Counter(r["category"] for r in A)),
                   note="page-level truth only; 'not near affected pages' is a precision proxy (lines >=30 chars, +/-1 page margin)")
    return res_out
