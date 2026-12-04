import sys, json, glob, re
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_pdf_files_with_meta
from app.engines.text_mapping import build_document_text
tk=lambda s: re.findall(r"\S+", s)
for p in sorted(glob.glob("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/*/old.pdf")):
    d=p.rsplit("/",1)[0]; name=d.split("/")[-1]
    op,np_,ch,ap=compare_pdf_files_with_meta(f"{d}/old.pdf",f"{d}/new.pdf",50,5_000_000)
    ot=build_document_text(op)["fulltext"]; nt=build_document_text(np_)["fulltext"]
    def out(t,key):
        sp=sorted((c[key]["start"],c[key]["end"]) for c in ch if c.get(key)); r=[];q=0
        for s,e in sp: r.append(t[q:s]); q=max(q,e)
        r.append(t[q:]); return "".join(r)
    ok = tk(out(ot,"old_span"))==tk(out(nt,"new_span"))
    # page location sanity
    badloc=0
    for c in ch:
        for side,key,lk in (("old","old_span","old_locations"),("new","new_span","new_locations")):
            if c.get(key) and not c[lk]: badloc+=1
    print(f"{name:22s} changes={len(ch):3d} approx={ap} recon_ok={ok} spans_without_page_loc={badloc}")
