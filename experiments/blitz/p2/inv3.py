import sys, json, glob
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.extractors.pdf_extractor import extract_pdf_lines
from app.engines.compact_alignment import source_locations
norm=lambda s:"".join(s.split())
tot=bad=0; badx=[]
for path in sorted(glob.glob("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/*/result.json")):
    d=path.rsplit("/",1)[0]; name=d.split("/")[-1]
    r=json.load(open(path))
    for side in ("old","new"):
        with open(f"{d}/{side}.pdf","rb") as f: pages=extract_pdf_lines(f,50)
        ptext={p["page_number"]:p["text"] for p in pages}
        nodes={n["node_id"]:n for n in r[f"{side}_document"]["nodes"]}
        for a in r["alignments"]:
            nid=a[f"{side}_node_id"]
            if not nid: continue
            n=nodes[nid]
            for w in a["word_changes"]:
                sp=w.get(f"{side}_span")
                if not sp: continue
                tot+=1
                locs=source_locations(n["source_segments"],sp)
                got="".join(ptext[l["page"]][l["raw_start"]:l["raw_end"]] for l in locs if l["raw_exact"])
                want=n["own_text"][sp["start"]:sp["end"]]
                if all(l["raw_exact"] for l in locs) and norm(got)!=norm(want): bad+=1; badx.append((name,side,want,got))
                if not locs: bad+=1; badx.append((name,side,"NOLOC",want))
print("wc spans",tot,"bad",bad); print(badx[:8])
