import sys, json, glob
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.extractors.pdf_extractor import extract_pdf_lines
norm=lambda s:" ".join(s.split())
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
            for e in a[f"{side}_entities"]:
                tot+=1
                if n["own_text"][e["char_start"]:e["char_end"]]!=e["raw_text"]: bad+=1; badx.append((name,side,"charspan",e["raw_text"])); continue
                for ev in e["source_evidence"]:
                    if not ev.get("raw_exact"): continue
                    t=ptext[ev["page"]][ev["raw_start"]:ev["raw_end"]]
                    if norm(t)!=norm(e["raw_text"]): bad+=1; badx.append((name,side,"raw",e["raw_text"],t)); break
print("entities",tot,"bad",bad); print(badx[:8])
