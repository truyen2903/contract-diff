import sys, json
name = sys.argv[1]
d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
r = json.load(open(f"{d}/result.json"))
on = {n["node_id"]: n for n in r["old_document"]["nodes"]}; nn = {n["node_id"]: n for n in r["new_document"]["nodes"]}
for rel in r["relations"]:
    print({k: v for k, v in rel.items() if k not in ("evidence",)} )
    for i in rel.get("old_node_ids", []): print("  O", i, on[i]["number_label"], repr(on[i]["own_text"][:400]))
    for i in rel.get("new_node_ids", []): print("  N", i, nn[i]["number_label"], repr(nn[i]["own_text"][:400]))
