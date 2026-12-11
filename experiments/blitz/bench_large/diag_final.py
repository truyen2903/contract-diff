"""Table-loss diagnosis on a kept result pickle: where do table-bearing nodes go wrong? usage: diag_final.py res.pkl"""
import pickle, sys, collections, json
res = pickle.load(open(sys.argv[1], "rb"))
old = {n["node_id"]: n for n in res["old_document"]["nodes"]}; new = {n["node_id"]: n for n in res["new_document"]["nodes"]}
rb = {r["old_node_id"]: r for r in res["alignments"] if r["old_node_id"]}
M = "STT Hạng mục"
tb_old = [n for n in old.values() if M in n["own_text"]]
c = collections.Counter(); simdist = collections.defaultdict(list)
for n in tb_old:
    r = rb.get(n["node_id"]); ntab = n["own_text"].count(M)
    if not r: c["no_row"] += 1; continue
    paired = bool(r["new_node_id"]); td = r.get("table_diffs") or []
    key = (r["category"], "has_table_diffs" if td else "no_table_diffs", ntab)
    c[key] += 1
    if r["new_node_id"]: simdist[bool(td)].append(r["similarity_score"])
print("old nodes containing a table:", len(tb_old), " tables inside:", sum(n["own_text"].count(M) for n in tb_old), "node len median", sorted(len(n["own_text"]) for n in tb_old)[len(tb_old)//2])
for k, v in sorted(c.items(), key=lambda x: -x[1]): print(v, k)
td_stats = collections.Counter(t["table_status"] for r in res["alignments"] for t in (r.get("table_diffs") or []))
print("table_diffs by status:", dict(td_stats), "total", sum(td_stats.values()))
print("paired table-nodes WITHOUT table_diffs, example warnings:", collections.Counter(w for n in tb_old for r in [rb.get(n["node_id"])] if r and r["new_node_id"] and not r.get("table_diffs") for w in r["warnings"]).most_common(5))
for k, v in simdist.items(): print("has_table_diffs", k, "n", len(v), "mean sim", sum(v)/len(v) if v else None)
# does the paired new node still have a table?
cnt = collections.Counter()
for n in tb_old:
    r = rb.get(n["node_id"])
    if r and r["new_node_id"] and not r.get("table_diffs"):
        cnt["new_node_has_table_text" if M in new[r["new_node_id"]]["own_text"] else "new_node_without_table_text"] += 1
        cnt["table_count_old=%d" % n["own_text"].count(M)] += 1
print(dict(cnt))
print("routing decisions:", collections.Counter(d.get("stage1_strategy") for d in res["routing_metadata"]["decisions"]).most_common(6), "limitations", res["routing_metadata"]["limitations"])
