#!/usr/bin/env python3
"""Isolated benchmark and profiling runner for large-document contract comparison.

Runs each measurement in a fresh subprocess (no cross-run memory or cache carryover)
and emits structured JSON to stdout without writing temporary result files in the workspace.
"""

from __future__ import annotations

import argparse
from collections import Counter
import cProfile
import json
import os
from pathlib import Path
import pstats
import resource
import statistics
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"


def _worker_with_counters(old_path, new_path):
    """Run the production job and snapshot its budgets, even on a handled refusal."""
    from app.core.jobs import compare_structured_pdf_files
    from app.engines import compact_alignment as ca

    budgets = []

    class MeasuredBudget(ca.AlignmentBudget):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            budgets.append(self)

    ca.AlignmentBudget = MeasuredBudget
    try:
        return compare_structured_pdf_files(old_path, new_path)
    finally:
        if budgets:
            budget = budgets[-1]
            print("WORKER_BUDGET " + json.dumps({
                "used": budget.used,
                "limits": {k: v for k, v in vars(budget).items() if k.startswith("max_")},
            }), file=sys.stderr, flush=True)


def _resolve_pair(pair: str | None, old_path: str | None, new_path: str | None) -> tuple[str, Path, Path]:
    if old_path and new_path:
        label = pair or f"{Path(old_path).stem}_vs_{Path(new_path).stem}"
        return label, Path(old_path), Path(new_path)
    if not pair:
        raise SystemExit("Must pass --pair NAME or both --old and --new")
    old_file = DATA_DIR / f"{pair}_old.pdf"
    new_file = DATA_DIR / f"{pair}_new.pdf"
    if not old_file.exists() or not new_file.exists():
        raise SystemExit(f"Missing pair files for {pair}: {old_file}, {new_file}")
    return pair, old_file, new_file


def _run_single_child(args: argparse.Namespace) -> dict:
    sys.path.insert(0, str(REPO_ROOT))
    resource.setrlimit(resource.RLIMIT_AS, (12 << 30, 12 << 30))

    from app.core import config

    if args.mode == "raised":
        factor = 1000
        for k in [k for k in dir(config) if k.startswith("MAX_") and isinstance(getattr(config, k), int)]:
            mult = 20 if k.startswith(("MAX_PDF_", "MAX_WORKER", "MAX_ACTIVE", "MAX_UPLOAD", "MAX_REQUEST")) else factor
            setattr(config, k, getattr(config, k) * mult)
        config.MAX_PDF_PAGES = 2000
        config.MAX_TEXT_CHARS = 50_000_000
        config.COMPARISON_TIMEOUT_SECONDS = 7200.0
        config.MAX_ASSIGNMENT_DIMENSION = 1024
        config.MAX_ASSIGNMENT_CUBIC = 1024 ** 3
        config.MAX_COMPACT_BYTES = 256 << 20
        config.MAX_STRUCTURE_NODES = 60_000
        config.MAX_COMBINING_MARKS_PER_CHAR = 16
        config.MAX_PARSE_TABLE_CELLS = 400_000

    from app.core import jobs
    from app.core.worker import run_in_worker
    from app.engines import compact_alignment as ca
    from app.extractors import pdf_extractor as pe
    from app.parsers import contract_parser as cp
    from app.services.document_service import DOCUMENT_ERRORS
    from app.services.structured_comparison_service import ALIGNMENT_ERRORS, compare_structured_document

    stages: dict[str, float] = {}
    budgets = []

    if args.mode in ("direct", "raised"):
        def timed(mod, name):
            fn = getattr(mod, name)

            def wrapper(*a, **kw):
                t_start = time.perf_counter()
                try:
                    return fn(*a, **kw)
                finally:
                    stages[name] = stages.get(name, 0.0) + (time.perf_counter() - t_start)

            setattr(mod, name, wrapper)

        for mod, names in (
            (pe, ["extract_pdf_lines"]),
            (cp, ["parse_contract_pages"]),
            (
                ca,
                [
                    "route_stage1",
                    "align_documents",
                    "compact_document",
                    "evaluate_table_diffs",
                    "add_local_changes",
                    "add_semantic_entities",
                    "detect_paragraph_moves",
                    "recover_relationships",
                ],
            ),
            (jobs, ["check_compact_size"]),
        ):
            for n in names:
                if hasattr(mod, n):
                    timed(mod, n)

        orig_ab = ca.AlignmentBudget

        class RecBudget(orig_ab):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                budgets.append(self)

        ca.AlignmentBudget = RecBudget

    prof = None
    if args.profile:
        prof = cProfile.Profile()
        prof.enable()

    out: dict = {
        "pair": args.pair_label,
        "mode": args.mode,
    }
    t0 = time.perf_counter()
    try:
        if args.mode == "worker":
            with open(args.old, "rb") as fo, open(args.new, "rb") as fn:
                res = run_in_worker(
                    _worker_with_counters if args.worker_counters else jobs.compare_structured_pdf_files,
                    files=[fo, fn],
                    expected_errors=DOCUMENT_ERRORS + ALIGNMENT_ERRORS,
                )
        elif args.mode == "service":
            with open(args.old, "rb") as fo, open(args.new, "rb") as fn:
                res = compare_structured_document(
                    os.path.basename(args.old), fo,
                    os.path.basename(args.new), fn,
                    return_model=False,
                )
        elif args.mode in ("direct", "raised"):
            res = jobs.compare_structured_pdf_files(
                args.old,
                args.new,
                max_pages=config.MAX_PDF_PAGES,
                max_text_chars=config.MAX_TEXT_CHARS,
            )
        else:
            raise ValueError(f"Unknown mode: {args.mode}")

        wall_s = time.perf_counter() - t0
        out["wall_s"] = round(wall_s, 4)
        out["ok"] = True
        out["status"] = res["routing_metadata"]["processing_status"]
        out["semantic_status"] = res["semantic_stage"]["status"]
        if res["semantic_stage"].get("error"):
            out["semantic_error"] = res["semantic_stage"]["error"]
        out["limitations"] = res["routing_metadata"]["limitations"]
        out["max_node_entities"] = max(
            (max(len(r.get("old_entities") or ()), len(r.get("new_entities") or ())) for r in res["alignments"]),
            default=0,
        )
        out["max_row_entity_product"] = max(
            (len(r.get("old_entities") or ()) * len(r.get("new_entities") or ()) for r in res["alignments"]),
            default=0,
        )
        out["pages_old"] = res["old_document"]["page_count"]
        out["pages_new"] = res["new_document"]["page_count"]
        out["nodes_old"] = len(res["old_document"]["nodes"])
        out["nodes_new"] = len(res["new_document"]["nodes"])
        out["parsed_grids_old"] = sum(len(n.get("table_grids") or ()) for n in res["old_document"]["nodes"])
        out["parsed_grids_new"] = sum(len(n.get("table_grids") or ()) for n in res["new_document"]["nodes"])
        out["parsed_cells_old"] = sum(
            len(g["rows"]) * g["col_count"]
            for n in res["old_document"]["nodes"]
            for g in (n.get("table_grids") or ())
        )
        out["parsed_cells_new"] = sum(
            len(g["rows"]) * g["col_count"]
            for n in res["new_document"]["nodes"]
            for g in (n.get("table_grids") or ())
        )
        out["n_rows"] = len(res["alignments"])
        out["n_changed_rows"] = sum(1 for r in res["alignments"] if r.get("change_types"))
        table_statuses = Counter(
            td["table_status"]
            for r in res["alignments"]
            for td in (r.get("table_diffs") or ())
        )
        out["tables_diffed_total"] = sum(table_statuses.values())
        out["tables_complete"] = table_statuses.get("COMPLETE", 0)
        out["tables_by_status"] = dict(table_statuses)
        out["doc_warnings_old"] = res["old_document"]["warnings"]
        out["doc_warnings_new"] = res["new_document"]["warnings"]
        out["grid_too_large_rows"] = sum(
            1 for r in res["alignments"] if "TABLE_GRID_TOO_LARGE" in (r.get("warnings") or ())
        )
    except BaseException as exc:  # noqa: BLE001
        wall_s = time.perf_counter() - t0
        out["wall_s"] = round(wall_s, 4)
        out["ok"] = False
        code = getattr(exc, "code", None)
        if hasattr(exc, "detail") and isinstance(getattr(exc, "detail"), dict):
            code = exc.detail.get("error_code", code)
        out["error_type"] = type(exc).__name__
        out["error_code"] = code
        out["status"] = f"ERROR:{code or type(exc).__name__}"
        out["error"] = str(exc)[:300]

    if prof is not None:
        prof.disable()
        st = pstats.Stats(prof)
        top_cum = sorted(st.stats.items(), key=lambda kv: -kv[1][3])[:25]
        top_tot = sorted(st.stats.items(), key=lambda kv: -kv[1][2])[:20]
        out["profile_cum"] = [
            {
                "func": f"{os.path.relpath(k[0], REPO_ROOT) if k[0].startswith(str(REPO_ROOT)) else k[0]}:{k[1]}({k[2]})",
                "ncalls": v[1],
                "tottime_s": round(v[2], 3),
                "cumtime_s": round(v[3], 3),
            }
            for k, v in top_cum
        ]
        out["profile_tot"] = [
            {
                "func": f"{os.path.relpath(k[0], REPO_ROOT) if k[0].startswith(str(REPO_ROOT)) else k[0]}:{k[1]}({k[2]})",
                "ncalls": v[1],
                "tottime_s": round(v[2], 3),
                "cumtime_s": round(v[3], 3),
            }
            for k, v in top_tot
        ]

    if stages:
        out["stages_s"] = {k: round(v, 3) for k, v in stages.items()}
    if budgets:
        b = budgets[-1]
        out["budget_used"] = dict(b.used)
        out["budget_limits"] = {
            "max_score_work": b.max_score_work,
            "max_b3_entities": b.max_b3_entities,
            "max_table_cells": b.max_table_cells,
            "max_table_entities": b.max_table_entities,
            "max_pairs": b.max_pairs,
            "max_index_postings": b.max_index_postings,
        }

    rss_self = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    rss_children = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0
    out["rss_self_mib"] = round(rss_self, 1)
    out["rss_children_mib"] = round(rss_children, 1)
    out["peak_rss_mib"] = round(rss_children if args.mode in ("worker", "service") and rss_children > 0 else rss_self, 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default=None, help="Dataset pair stem, e.g. synth_50")
    ap.add_argument("--old", default=None, help="Explicit old PDF path")
    ap.add_argument("--new", default=None, help="Explicit new PDF path")
    ap.add_argument("--mode", choices=("worker", "service", "direct", "raised"), default="worker")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--worker-counters", action="store_true")
    ap.add_argument("--inspect-structure", action="store_true")
    ap.add_argument("--single-child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--pair-label", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.single_child:
        res = _run_single_child(args)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.inspect_structure:
        sys.path.insert(0, str(REPO_ROOT))
        from app.extractors.pdf_extractor import extract_pdf_lines
        from app.parsers.contract_parser import parse_contract_pages
        from app.engines.similarity import content_key

        report = {}
        pairs = (args.pair or "synth_25,synth_50,synth_75,synth_100").split(",")
        for p in pairs:
            lbl, old_f, new_f = _resolve_pair(p.strip(), None, None)
            report[lbl] = {}
            for side, fpath in (("old", old_f), ("new", new_f)):
                with open(fpath, "rb") as fp:
                    pages = extract_pdf_lines(fp, 100, max_text_chars=500_000)
                tree = parse_contract_pages(pages, "PDF_DIGITAL")
                page_chars = Counter()
                for ln in tree["lines"]:
                    if not ln["masked"] and ln["text"].strip():
                        page_chars[ln["page_number"]] += sum(1 for c in ln["text"] if not c.isspace())
                per_page = [page_chars.get(i, 0) for i in range(1, tree["page_count"] + 1)]
                subst_nodes = [
                    n for n in tree["nodes"]
                    if sum(1 for c in n["own_text"] if not c.isspace()) >= 20
                ]
                distinct_keys = {
                    content_key(n["own_text"]).lower() for n in subst_nodes
                }
                report[lbl][side] = {
                    "page_count": tree["page_count"],
                    "pages_ge_150_chars": sum(1 for c in per_page if c >= 150),
                    "pages_ge_250_chars": sum(1 for c in per_page if c >= 250),
                    "min_page_chars": min(per_page) if per_page else 0,
                    "p10_page_chars": sorted(per_page)[max(0, len(per_page) // 10)] if per_page else 0,
                    "median_page_chars": int(statistics.median(per_page)) if per_page else 0,
                    "total_nonws_chars": sum(per_page),
                    "total_nodes": len(tree["nodes"]),
                    "subst_nodes_ge20": len(subst_nodes),
                    "distinct_subst_nodes": len(distinct_keys),
                    "max_entities_one_node_est": max(
                        (len(n["own_text"]) for n in tree["nodes"]), default=0
                    ),
                }
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    label, old_file, new_file = _resolve_pair(args.pair, args.old, args.new)
    samples = []
    for run_idx in range(args.runs):
        cmd = [
            sys.executable,
            "-B",
            str(Path(__file__).resolve()),
            "--single-child",
            "--pair-label",
            label,
            "--old",
            str(old_file),
            "--new",
            str(new_file),
            "--mode",
            args.mode,
        ]
        if args.profile:
            cmd.append("--profile")
        if args.worker_counters:
            cmd.append("--worker-counters")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            samples.append({
                "run": run_idx + 1,
                "ok": False,
                "status": f"CHILD_EXIT_{proc.returncode}",
                "stderr": proc.stderr[-500:],
            })
            continue
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        sample = json.loads(lines[-1])
        for line in proc.stderr.splitlines():
            if line.startswith("WORKER_BUDGET "):
                sample["worker_budget"] = json.loads(line.removeprefix("WORKER_BUDGET "))
            elif line.startswith("Structured PDF budget tier "):
                sample["worker_tier"] = line.removeprefix("Structured PDF budget tier ").split(" overrides=", 1)[0]
        sample["run"] = run_idx + 1
        samples.append(sample)

    walls = [s["wall_s"] for s in samples if "wall_s" in s]
    rss_vals = [s["peak_rss_mib"] for s in samples if "peak_rss_mib" in s]
    summary = {
        "pair": label,
        "mode": args.mode,
        "runs": len(samples),
        "statuses": [s.get("status") for s in samples],
        "wall_median_s": round(statistics.median(walls), 3) if walls else None,
        "wall_min_s": round(min(walls), 3) if walls else None,
        "wall_max_s": round(max(walls), 3) if walls else None,
        "rss_median_mib": round(statistics.median(rss_vals), 1) if rss_vals else None,
        "rss_min_mib": round(min(rss_vals), 1) if rss_vals else None,
        "rss_max_mib": round(max(rss_vals), 1) if rss_vals else None,
        "samples": samples,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
