import sys, json
name = sys.argv[1]; allrows = len(sys.argv) > 2
d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
r = json.load(open(f"{d}/result.json"))
on = {n["node_id"]: n for n in r["old_document"]["nodes"]}; nn = {n["node_id"]: n for n in r["new_document"]["nodes"]}
def lab(n, side):
    if not n: return "-"
    return f'{n["node_type"][:3]}:{n["number_label"]}|{n["own_text"][:38]!r}'
print("keys", list(r["alignments"][0].keys()))
for a in r["alignments"]:
    if a["category"] == "UNCHANGED" and not allrows: continue
    o = on.get(a["old_node_id"]); n = nn.get(a["new_node_id"])
    print(a["category"], a["change_types"], a["review_priority"], a["review_reasons"], "W:", a["warnings"])
    print("    O", lab(o, 0)); print("    N", lab(n, 1))
    for wc in a["word_changes"][:6]:
        os_, ns = wc.get("old_span"), wc.get("new_span")
        ot = o["own_text"][os_["start"]:os_["end"]] if o and os_ else None
        nt = n["own_text"][ns["start"]:ns["end"]] if n and ns else None
        print("      wc", wc["type"], repr(ot), "->", repr(nt))
    if a.get("entity_deltas"):
        print("      deltas", [(d["signal_type"], d["is_value_changed"]) for d in a["entity_deltas"]])
for rel in r["relations"]:
    print("REL", {k: v for k, v in rel.items() if k in ("relation_type","old_node_ids","new_node_ids","confidence","review_priority","warnings")})
print("warnings", r["warnings"])
