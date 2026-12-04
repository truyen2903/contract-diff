import json, re
PR = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "NONE": 0, "UNASSESSED": -1}
KEYS = {
 "01-text-semantic": ["2.900.000.000", "tạm ứng 10%", "0,01%", "18% giá hợp đồng", "0,5%", "Bên A được tự ý", "có thể bố trí", "không phải ký", "không có quyền đơn phương", "30/03/2027", "90 ngày", "12 tháng", "10 ngày kể từ khi", "VIAC", "02 bản", "thanh toán đợt cuối 0%"],
 "02-structured-moves": ["đủ nhân lực để", "đủ thiết bị thi công", "45 ngày", "bảo hiểm mọi rủi ro", "Mã tham chiếu nội bộ của nội dung này là HS-"],
 "04-mixed-annex-moved": ["ngày 05 tháng 07", "0,2%", "tạm ứng 20%"],
}
def load(path):
    return json.load(open(path))
def node_text(doc):
    return {n["node_id"]: n.get("own_text", "") for n in doc["nodes"]}
def summarize(j, pair=None):
    ot, nt = node_text(j["old_document"]), node_text(j["new_document"])
    al = j["alignments"]
    m = {"n_alignments": len(al), "schema": j.get("b3_schema_version"), "old_pages": j["old_document"]["page_count"], "new_pages": j["new_document"]["page_count"],
         "result_warnings": len(j.get("warnings", [])), "semantic_stage": (j.get("semantic_stage") or {}).get("status"),
         "routing": [(d.get("scope"), d.get("route_class"), d.get("stage1_strategy")) for d in (j.get("routing_metadata") or {}).get("decisions", [])][:6]}
    cat = {}; typ = {}; pri = {}
    for a in al:
        cat[a["category"]] = cat.get(a["category"], 0) + 1
        if a["category"] != "UNCHANGED":
            typ[a["node_type"]] = typ.get(a["node_type"], 0) + 1
            pri[a["review_priority"]] = pri.get(a["review_priority"], 0) + 1
    m["by_category"] = cat; m["changed_by_node_type"] = typ; m["changed_by_priority"] = pri
    m["n_changed"] = sum(v for k, v in cat.items() if k != "UNCHANGED")
    m["n_needs_review"] = sum(1 for a in al if a["needs_review"])
    sig = {}; numeric = 0; numeric_hi = 0
    for a in al:
        for d in a["entity_deltas"]:
            if d.get("is_value_changed") and d["signal_type"] in ("MONEY_CHANGE", "DATE_DURATION_CHANGE", "PERCENTAGE_CHANGE"):
                numeric += 1
            sig[d["signal_type"]] = sig.get(d["signal_type"], 0) + 1
    tabs = rows = rmod = radd = rdel = rmov = cells = 0; tcnum = 0; table_nodes = 0; tstat = {}
    for a in al:
        td = a.get("table_diffs") or []
        if td: table_nodes += 1
        for t in td:
            tabs += 1; tstat[t["table_status"]] = tstat.get(t["table_status"], 0) + 1
            for r in t["rows"]:
                rows += 1
                s = r["status"]
                rmod += s in ("MODIFIED", "MOVED_AND_MODIFIED"); radd += s == "ADDED"; rdel += s == "DELETED"; rmov += s in ("MOVED", "MOVED_AND_MODIFIED")
                for c in r["cell_diffs"]:
                    cells += 1
                    for d in c.get("entity_deltas", []):
                        if d.get("is_value_changed") and d["signal_type"] in ("MONEY_CHANGE", "DATE_DURATION_CHANGE", "PERCENTAGE_CHANGE", "QUANTITY_CHANGE"): tcnum += 1
    m["entity_delta_by_signal"] = sig; m["numeric_value_changes_nodes"] = numeric
    m["table_nodes_with_diffs"] = table_nodes; m["tables"] = tabs; m["table_status"] = tstat; m["table_rows_listed"] = rows
    m["table_rows_modified"] = rmod; m["table_rows_added"] = radd; m["table_rows_deleted"] = rdel; m["table_rows_moved"] = rmov
    m["table_cells_changed"] = cells; m["table_cell_numeric_changes"] = tcnum
    rp = {}; rnum = 0; rcrit = 0
    for a in al:
        for t in a.get("table_diffs") or []:
            for r in t["rows"]:
                if r["status"] != "UNCHANGED": rp[r["review_priority"]] = rp.get(r["review_priority"], 0) + 1
                if any("NUMBER" in w or "DATE" in w or "MONEY" in w or "PERCENT" in w for w in r["warnings"]): rnum += 1
    m["table_changed_rows_by_priority"] = rp; m["table_rows_with_number_date_warning"] = rnum
    m["moved_relations"] = len(j.get("relations", []) or [])
    m["change_types"] = {}
    for a in al:
        for c in a.get("change_types") or []:
            m["change_types"][c] = m["change_types"].get(c, 0) + 1
    # table-like nodes in documents
    m["table_nodes_old_doc"] = sum(1 for n in j["old_document"]["nodes"] if n["node_type"] == "TABLE")
    m["table_nodes_new_doc"] = sum(1 for n in j["new_document"]["nodes"] if n["node_type"] == "TABLE")
    keys = {}
    for k in KEYS.get(pair, []):
        best = None
        for a in al:
            t = nt.get(a["new_node_id"], "") + " || " + ot.get(a["old_node_id"], "")
            if k in nt.get(a["new_node_id"], "") or (a["new_node_id"] is None and k in ot.get(a["old_node_id"], "")):
                if best is None or PR[a["review_priority"]] > PR[best["review_priority"]]: best = a
        keys[k] = None if best is None else {"cat": best["category"], "prio": best["review_priority"], "signals": sorted(set(best["semantic_signals"]))}
    if keys: m["key_changes"] = keys
    return m
