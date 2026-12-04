import sys, json
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_pdf_files_with_meta
from app.engines.text_mapping import build_document_text
from app.extractors.pdf_extractor import extract_pdf
names = sys.argv[1:]
for name in names:
    d = f"/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/{name}"
    op, np_, ch, ap = compare_pdf_files_with_meta(f"{d}/old.pdf", f"{d}/new.pdf", 50, 5_000_000)
    ot = build_document_text(op)["fulltext"]; nt = build_document_text(np_)["fulltext"]
    print("==", name, "changes", len(ch), "approx", ap)
    for c in ch[:40]:
        os_, ns = c.get("old_span"), c.get("new_span")
        a = ot[os_["start"]:os_["end"]] if os_ else None; b = nt[ns["start"]:ns["end"]] if ns else None
        print("  ", c["type"], repr(a)[:70], "->", repr(b)[:70], "| pages", [l.get("page") for l in c["old_locations"]][:2], [l.get("page") for l in c["new_locations"]][:2])
    # reconstruct check
