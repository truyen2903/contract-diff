import sys, json, re, glob
bad = 0
def toks(s): return re.findall(r"\S+", s)
tot = {"rows":0,"wc":0,"ent":0}
for path in sorted(glob.glob("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/*/result.json")):
    r = json.load(open(path)); name = path.split("/")[-2]
    on = {n["node_id"]: n for n in r["old_document"]["nodes"]}; nn = {n["node_id"]: n for n in r["new_document"]["nodes"]}
    probs = []
    for a in r["alignments"]:
        o = on.get(a["old_node_id"]); n = nn.get(a["new_node_id"])
        tot["rows"] += 1
        if a["category"] in ("MODIFIED","MOVED_AND_MODIFIED") and o and n:
            bo, bn = o["body_offset"], n["body_offset"]
            ot, nt = o["own_text"], n["own_text"]
            # keep outside-of-span text
            def outside(txt, spans, off=0):
                spans = sorted([(s["start"], s["end"]) for s in spans if s])
                out = []; p = 0
                for s, e in spans:
                    if s < p: probs.append(("OVERLAP", spans)); 
                    out.append(txt[p:s]); p = max(p, e)
                out.append(txt[p:]); return "".join(out)
            wcs = a["word_changes"]
            tot["wc"] += len(wcs)
            for w in wcs:
                for side, t, k in (("old", ot, "old_span"), ("new", nt, "new_span")):
                    sp = w.get(k)
                    if sp and not (0 <= sp["start"] <= sp["end"] <= len(t)): probs.append(("OOB", side, sp))
            oo = outside(ot[bo:], [{"start": w["old_span"]["start"]-bo, "end": w["old_span"]["end"]-bo} for w in wcs if w.get("old_span")])
            nn_ = outside(nt[bn:], [{"start": w["new_span"]["start"]-bn, "end": w["new_span"]["end"]-bn} for w in wcs if w.get("new_span")])
            if toks(oo) != toks(nn_) and not any("DIFF_SEGMENT_APPROXIMATED" in x for x in a["warnings"]):
                probs.append(("RECON_MISMATCH", a["old_node_id"], o["number_label"], toks(oo)[:12], toks(nn_)[:12]))
        for side, nd, key in (("old", o, "old_entities"), ("new", n, "new_entities")):
            for e in a.get(key, []):
                tot["ent"] += 1
                sp = e.get("span") or e.get("text_span")
                if sp and nd and not (0 <= sp["start"] < sp["end"] <= len(nd["own_text"])): probs.append(("ENT_OOB", e))
    print(name, "problems:", len(probs)); 
    for p in probs[:4]: print("   ", str(p)[:300])
print(tot)
