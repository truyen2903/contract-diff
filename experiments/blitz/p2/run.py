import sys, json, time
sys.path.insert(0, '/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_pdf_files
name = sys.argv[1]
d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
t = time.time()
r = compare_structured_pdf_files(f"{d}/old.pdf", f"{d}/new.pdf")
json.dump(r, open(f"{d}/result.json", "w"), ensure_ascii=False)
print(name, "time", round(time.time()-t,1), "rows", len(r["alignments"]), "rel", len(r["relations"]), r["routing_metadata"]["processing_status"], r["routing_metadata"]["limitations"])
