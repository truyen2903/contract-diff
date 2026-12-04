import sys, json, re
name = sys.argv[1]
d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
r = json.load(open(f"{d}/result.json")); T = json.load(open(f"{d}/truth.json"))
norm = lambda s: " ".join(s.split())
def find_nodes(side, text):
    if isinstance(text, list): return []
    nodes = r[f"{side}_document"]["nodes"]
    nt = norm(text); out = []
    for n in nodes:
        o = norm(n["own_text"])
        if o == nt or (len(nt) > 30 and o.startswith(nt[:50]) ) : out.append(n)
    return out
rows_by_old = {a["old_node_id"]: a for a in r["alignments"] if a["old_node_id"]}
rows_by_new = {a["new_node_id"]: a for a in r["alignments"] if a["new_node_id"]}
def summ(a):
    if not a: return "NO ROW"
    sig = [(x["signal_type"].replace("_CHANGE",""), x["is_value_changed"]) for x in a["entity_deltas"]]
    return f'{a["category"]} {a["change_types"]} {a["review_priority"]} reasons={a["review_reasons"]} warn={a["warnings"]} sig={sig}'
ids = set()
for e in T["edits"]:
    for k in ("node", "nodes", "parts"):
        v = e.get(k)
        if isinstance(v, str): ids.add(v)
        elif isinstance(v, list): ids.update(v)
shown = set()
for e in T["edits"]:
    print("EDIT", {k: v for k, v in e.items()})
    nodes = [e["node"]] if isinstance(e.get("node"), str) else (e.get("nodes") or e.get("parts") or (e.get("node") if isinstance(e.get("node"), list) else []))
    for i in nodes:
        for side in ("old", "new"):
            txt = T["idtext"][side].get(i)
            if txt is None: continue
            ns = find_nodes(side, txt if isinstance(txt, str) else "")
            if not ns: print(f"   {i} [{side}] NODE NOT FOUND (text={str(txt)[:50]!r})"); continue
            for n in ns[:1]:
                a = (rows_by_old if side == "old" else rows_by_new).get(n["node_id"])
                print(f"   {i} [{side}] {n['number_label']}: {summ(a)}")
                shown.add(id(a))
                for wc in (a or {}).get("word_changes", [])[:8]:
                    os_, ns_ = wc.get("old_span"), wc.get("new_span")
                    on = r["old_document"]["nodes"]; nn = r["new_document"]["nodes"]
                    ot = next(x for x in on if x["node_id"] == a["old_node_id"])["own_text"][os_["start"]:os_["end"]] if os_ and a["old_node_id"] else None
                    nt = next(x for x in nn if x["node_id"] == a["new_node_id"])["own_text"][ns_["start"]:ns_["end"]] if ns_ and a["new_node_id"] else None
                    print(f"        wc {wc['type']} {ot!r} -> {nt!r}")
print("--- other non-trivial rows")
on = {n["node_id"]: n for n in r["old_document"]["nodes"]}; nn = {n["node_id"]: n for n in r["new_document"]["nodes"]}
cnt = {}
for a in r["alignments"]:
    cnt[a["category"]] = cnt.get(a["category"], 0) + 1
    if id(a) in shown: continue
    if a["category"] in ("UNCHANGED", "RENUMBERED") and a["review_priority"] == "LOW" and not a["warnings"]: continue
    o = on.get(a["old_node_id"]); n = nn.get(a["new_node_id"])
    print("  ", summ(a)); print("      O", o and (o["number_label"], norm(o["own_text"])[:60])); print("      N", n and (n["number_label"], norm(n["own_text"])[:60]))
print("counts", cnt, "rels", [(x["relation_type"], x.get("review_priority")) for x in r["relations"]])
