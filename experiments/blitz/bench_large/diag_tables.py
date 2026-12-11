"""Diagnose missed table edits: run on a kept result pickle (made by bench_child.py --keep)."""
import pickle, json, sys, collections
res = pickle.load(open(sys.argv[1], "rb")); truth = json.load(open(sys.argv[2]))["truth"]
old = {n["node_id"]: n for n in res["old_document"]["nodes"]}; new = {n["node_id"]: n for n in res["new_document"]["nodes"]}
cnt = collections.Counter(); ex = []
for t in truth:
    if t["type"] not in ("table_numeric", "row_added", "row_deleted", "row_reordered"): continue
    key = t["old_value"] or t["new_value"]
    rows = [r for r in res["alignments"] if (r["old_node_id"] and key in old[r["old_node_id"]]["own_text"]) or (r["new_node_id"] and key in new[r["new_node_id"]]["own_text"])]
    if not rows: cnt[(t["type"], "text_not_in_any_node")] += 1; continue
    r = rows[0]
    td = r.get("table_diffs") or []
    desc = (r["category"], r["node_type"], bool(r["old_node_id"]), bool(r["new_node_id"]), [x["table_status"] for x in td], [x["rows"] and sorted({y["status"] for y in x["rows"]}) for x in td], [w for w in r["warnings"]][:3])
    cnt[(t["type"], str(desc[:5]))] += 1
    if len(ex) < 4 and not td: ex.append((t["type"], key, desc, r["old_node_id"], r["new_node_id"]))
for k, v in sorted(cnt.items(), key=lambda x: -x[1]): print(v, k)
for e in ex: print(e)
