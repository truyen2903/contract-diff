#!/usr/bin/env python3
"""Isolated child: one comparison in a fresh process. Never run inside the API process.

modes: prod_worker  = production path (run_in_worker, default limits: 30 s, 768 MiB RSS, 1.5 GiB AS)
       prod_direct  = compare_structured_pdf_files with default args/config (no OS caps) -> which limit trips
       raised       = config constants raised ONLY in this process (before app imports)
"""
import argparse, json, os, pickle, resource, sys, time, traceback
from collections import Counter
import re

ap = argparse.ArgumentParser()
ap.add_argument("mode"); ap.add_argument("old"); ap.add_argument("new"); ap.add_argument("out")
ap.add_argument("--profile", default=None); ap.add_argument("--factor", type=int, default=20)
ap.add_argument("--keep", default=None, help="pickle the full result here")
a = ap.parse_args()
sys.path.insert(0, os.environ["REPO"])
resource.setrlimit(resource.RLIMIT_AS, (12 << 30, 12 << 30))  # safety cap (RAM gate)
t_import = time.perf_counter()
from app.core import config  # noqa: E402

RAISED = {}
if a.mode.startswith("raised"):
    F = int(a.mode[6:]) if a.mode[6:] else 1000   # final: "raised" == old raised1000 (budgets x1000, PDF stream caps x20)
    for k in [k for k in dir(config) if k.startswith("MAX_") and isinstance(getattr(config, k), int)]:
        RAISED[k] = getattr(config, k) * (20 if k.startswith(("MAX_PDF_", "MAX_WORKER", "MAX_ACTIVE", "MAX_UPLOAD", "MAX_REQUEST")) else F)
    RAISED.update(MAX_PDF_PAGES=2000, MAX_TEXT_CHARS=50_000_000, COMPARISON_TIMEOUT_SECONDS=7200.0,
                  MAX_ASSIGNMENT_DIMENSION=1024, MAX_ASSIGNMENT_CUBIC=1024 ** 3, MAX_COMPACT_BYTES=256 << 20,
                  MAX_STRUCTURE_NODES=60_000, MAX_COMBINING_MARKS_PER_CHAR=16)
    for k, v in RAISED.items():
        setattr(config, k, v)

from app.core import jobs  # noqa: E402  (after config override so dataclass defaults pick up raised values)
from app.engines import compact_alignment as ca  # noqa: E402
from app.extractors import pdf_extractor as pe  # noqa: E402
from app.parsers import contract_parser as cp  # noqa: E402

if os.environ.get("PARSE_CELLS"):
    cells = int(os.environ["PARSE_CELLS"])
    if hasattr(config, "MAX_PARSE_TABLE_CELLS"):
        config.MAX_PARSE_TABLE_CELLS = cells
    else:
        cp.MAX_PARSE_TABLE_CELLS = cells  # frozen trees before T20
STAGES = {}
def timed(mod, name):
    fn = getattr(mod, name)
    def w(*x, **k):
        t = time.perf_counter()
        try:
            return fn(*x, **k)
        finally:
            STAGES[name] = STAGES.get(name, 0) + time.perf_counter() - t
    setattr(mod, name, w)
for mod, names in ((pe, ["extract_pdf_lines"]), (cp, ["parse_contract_pages"]),
                   (ca, ["route_stage1", "align_documents", "evaluate_table_diffs", "add_local_changes", "add_semantic_entities",
                         "detect_paragraph_moves", "recover_relationships", "compact_document"]),
                   (jobs, ["check_compact_size"])):
    for n in names:
        if hasattr(mod, n):
            timed(mod, n)
BUD = []
_AB = ca.AlignmentBudget
class RecBudget(_AB):
    def __init__(self, *x, **k):
        super().__init__(*x, **k); BUD.append(self)
ca.AlignmentBudget = RecBudget

out = {"mode": a.mode, "old": a.old, "new": a.new, "raised": RAISED, "import_s": time.perf_counter() - t_import}
out["parse_cell_limit"] = getattr(config, "MAX_PARSE_TABLE_CELLS", cp.MAX_PARSE_TABLE_CELLS)

if os.environ.get("TRACE_LARGE"):
    pairing = ca.pair_entities
    out["max_entity_pair"] = {}

    def trace_pairing(old, new, changes, **kwargs):
        counts = [Counter(e["signal_type"] for e in entities if e.get("evidence_scope") != "INHERITED")
                  for entities in (old, new)]
        product = counts[0].total() * counts[1].total()
        if changes and product > out["max_entity_pair"].get("product", 0):
            out["max_entity_pair"] = {
                "product": product,
                "by_type": counts,
                "node_ids": [
                    next((span["source_node_id"] for e in entities for span in e["source_evidence"]), None)
                    for entities in (old, new)
                ],
                "limit": kwargs.get("max_candidates"),
            }
        return pairing(old, new, changes, **kwargs)

    ca.pair_entities = trace_pairing

prof = None
t0 = time.perf_counter()
try:
    if a.profile:
        import cProfile
        prof = cProfile.Profile(); prof.enable()
    if a.mode == "prod_worker":
        from app.core.worker import run_in_worker
        from app.services.structured_comparison_service import ALIGNMENT_ERRORS
        from app.services.document_service import DOCUMENT_ERRORS
        with open(a.old, "rb") as fo, open(a.new, "rb") as fn_:
            res = run_in_worker(jobs.compare_structured_pdf_files, files=[fo, fn_],
                                expected_errors=DOCUMENT_ERRORS + ALIGNMENT_ERRORS)
    elif a.mode == "prod_direct":
        res = jobs.compare_structured_pdf_files(a.old, a.new)
    else:
        res = jobs.compare_structured_pdf_files(a.old, a.new, max_pages=config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
    out["ok"] = True
    out["processing_status"] = res["routing_metadata"]["processing_status"]
    out["limitations"] = res["routing_metadata"]["limitations"]
    out["semantic_stage"] = res["semantic_stage"]
    out["budget_limited"] = [d.get("reason") for d in res["routing_metadata"]["decisions"] if d.get("route_class") == "BUDGET_LIMITED"][:20]
    out["n_old_nodes"] = len(res["old_document"]["nodes"]); out["n_new_nodes"] = len(res["new_document"]["nodes"])
    from collections import Counter as _C
    out["node_types_old"] = dict(_C(n["node_type"] for n in res["old_document"]["nodes"]))
    out["node_types_new"] = dict(_C(n["node_type"] for n in res["new_document"]["nodes"]))
    out["warnings_top"] = dict(_C(w if isinstance(w, str) else str(w)[:80] for r in res["alignments"] for w in (r.get("warnings") or [])).most_common(8))
    out["table_status"] = dict(_C(t["table_status"] for r in res["alignments"] for t in (r.get("table_diffs") or [])))
    out["n_alignments"] = len(res["alignments"]); out["n_relations"] = len(res["relations"])
    out["alignment_types"] = dict(Counter(r.get("alignment_type") or r.get("status") or "?" for r in res["alignments"]))
    out["n_changed_rows"] = sum(1 for r in res["alignments"] if r.get("change_types"))
    out["document_warnings"] = {side: res[f"{side}_document"]["warnings"] for side in ("old", "new")}
    if os.environ.get("TRACE_LARGE"):
        old_table_nodes = {n["node_id"] for n in res["old_document"]["nodes"] if "STT Hạng mục" in n["own_text"]}
        out["table_bearing_old_nodes"] = dict(Counter(
            r["category"] for r in res["alignments"] if r["old_node_id"] in old_table_nodes
        ))
        out["annex_ownership"] = {
            side: [
                {"node": n["node_id"], "owned_headings": headings, "chars": len(n["own_text"])}
                for n in res[f"{side}_document"]["nodes"]
                if (headings := re.findall(r"(?m)^PHỤ LỤC [0-9]+\.", n["own_text"]))
            ]
            for side in ("old", "new")
        }
        out["approximation_nodes"] = [
            [r["old_node_id"], r["new_node_id"]] for r in res["alignments"]
            if "DIFF_SEGMENT_APPROXIMATED" in r["warnings"]
        ]
    if a.keep:
        with open(a.keep, "wb") as f:
            pickle.dump(res, f)
except BaseException as e:  # noqa: BLE001
    out["ok"] = False
    out["error_type"] = type(e).__name__
    out["error_code"] = getattr(e, "code", None)
    out["error"] = str(e)[:500]
    out["error_side"] = getattr(e, "side", None)
    if not isinstance(e, (ValueError, TimeoutError)):
        out["traceback"] = traceback.format_exc()[-1500:]
finally:
    out["wall_s"] = time.perf_counter() - t0
    if prof:
        prof.disable()
        import pstats, io
        st = pstats.Stats(prof)
        rows = sorted(st.stats.items(), key=lambda kv: -kv[1][3])[:25]
        out["profile_top25_cumulative"] = [
            {"func": f"{os.path.relpath(k[0], os.environ["REPO"]) if k[0].startswith('/home') else k[0]}:{k[1]}({k[2]})",
             "ncalls": v[1], "tottime_s": round(v[2], 3), "cumtime_s": round(v[3], 3)} for k, v in rows]
        tot = sorted(st.stats.items(), key=lambda kv: -kv[1][2])[:15]
        out["profile_top15_tottime"] = [
            {"func": f"{k[0]}:{k[1]}({k[2]})", "ncalls": v[1], "tottime_s": round(v[2], 3)} for k, v in tot]
    out["stages_s"] = {k: round(v, 3) for k, v in STAGES.items()}
    out["budget_used"] = BUD[-1].used if BUD else None
    out["prune_work"] = getattr(BUD[-1], "prune_work", None) if BUD else None
    out["repo"] = os.environ["REPO"]
    out["peak_rss_mb_self"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    out["peak_rss_mb_children"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    json.dump(out, open(a.out, "w"), indent=1, default=str)
