import sys, json
name, pat = sys.argv[1], sys.argv[2]
d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
r = json.load(open(f"{d}/result.json"))
on = {n["node_id"]: n for n in r["old_document"]["nodes"]}; nn = {n["node_id"]: n for n in r["new_document"]["nodes"]}
for a in r["alignments"]:
    o = on.get(a["old_node_id"]); n = nn.get(a["new_node_id"])
    if pat in ((o or {}).get("own_text","") + (n or {}).get("own_text","")):
        for k in ("category","alignment_stage","change_types","review_priority","review_reasons","warnings","semantic_signals","word_changes","entity_deltas","table_diffs"):
            print(k, json.dumps(a.get(k), ensure_ascii=False)[:1500])
        print("O", json.dumps(o, ensure_ascii=False)[:1800] if o else None)
        print("N", json.dumps(n, ensure_ascii=False)[:1200] if n else None)
        break
