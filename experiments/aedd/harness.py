"""Development benchmark: status, time, memory, budget use and evidence placement.

    python -m experiments.aedd.harness --output run.json [--repeat 3]

Runs the real structured text job in-process, so the API worker timeout does not apply.
The numbers describe behaviour on invented development cases; they are not accuracy.
Per-kind quality separates touched sides, word evidence in the same row (two-sided
gold only), and correctly typed evidence (unioned across rows for ADD/DELETE).
Coverage counts unique non-space gold
characters per kind and side. Whole-node marking is a separate secondary figure.
Result-derived fields and result_sha256 describe the final memory run; timing is
the median of separate job-only runs after one untimed warm-up. Memory is the
incremental traced peak above the pre-job baseline, including when tracing is active.
"""

import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import time
import tracemalloc
from collections import Counter
from pathlib import Path

from app.core import config, jobs
from app.engines import compact_alignment
from app.engines.alignment_budget import (AlignmentBudgetError, AlignmentResultTooLargeError,
                                          StructureTooLargeError)
from app.engines.clause_aligner import ALIGNMENT_CONFIG
from app.schemas.alignment import StructuredComparisonResponse
from experiments.aedd.cases import get_cases


ROOT = Path(__file__).resolve().parents[2]
METRIC_VERSION = "aedd-dev-v2"
KINDS = ("CONTENT", "LABEL", "MOVE", "ADD", "DELETE")
SIDES = ("old", "new")
# Categories whose whole node counts as evidence under the secondary convention.
WHOLE_NODE = ("MOVED", "RENUMBERED", "ADDED", "DELETED")


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def run_once(case, *, timings=None, peaks=None):
    """Return (status, result or refusal, counters); validate outside measurement."""
    budgets = []
    original = compact_alignment.AlignmentBudget

    class RecordingBudget(original):
        def __init__(self, **limits):
            super().__init__(**limits)
            budgets.append(self)

    compact_alignment.AlignmentBudget = RecordingBudget
    started_tracing = peaks is not None and not tracemalloc.is_tracing()
    try:
        if started_tracing:
            tracemalloc.start()
        if peaks is not None:
            baseline = tracemalloc.get_traced_memory()[0]
            tracemalloc.reset_peak()
        started = time.perf_counter() if timings is not None else None
        try:
            result = jobs.compare_structured_texts(case["old_text"], case["new_text"])
        finally:
            if timings is not None:
                timings.append(time.perf_counter() - started)
            if peaks is not None:
                peaks.append(max(0, tracemalloc.get_traced_memory()[1] - baseline))
    except (AlignmentBudgetError, AlignmentResultTooLargeError,
            StructureTooLargeError, jobs.TextTooLongError) as error:
        status = getattr(error, "code", type(error).__name__)
        result = {"code": status, "detail": str(error)}
    else:
        status = "ok"
    finally:
        if started_tracing:
            tracemalloc.stop()
        compact_alignment.AlignmentBudget = original
    if status == "ok":
        StructuredComparisonResponse.model_validate(result)
    return status, result, dict(budgets[-1].used) if budgets else {}


def mapped_offsets(node, spans):
    """Map own_text evidence to original text; retain inexact-map diagnostics."""
    marked, inexact = set(), 0
    for span in spans:
        for location in compact_alignment.source_locations(node["source_segments"], span):
            inexact += not location["raw_exact"]
            # A text request is one page, so raw page offsets are input offsets.
            marked.update(range(location["raw_start"], location["raw_end"]))
    return marked, inexact


def row_evidence(result, whole_node):
    """Keep every evidence source attached to its originating alignment row."""
    nodes = {side: {n["node_id"]: n for n in result[side + "_document"]["nodes"]} for side in SIDES}
    rows, inexact = [], 0
    for row in result["alignments"]:
        evidence = {side: {} for side in SIDES}
        for side in SIDES:
            node = nodes[side].get(row[side + "_node_id"])
            key = side + "_span"
            spans = {
                "words": [c[key] for c in row["word_changes"] if c[key]],
                "label": [(row.get("label_change") or {}).get(key)],
                "node": [{"start": 0, "end": len(node["own_text"])}] if node else [],
                "insert": [c[key] for c in row["word_changes"] if c["type"] == "insert" and c[key]],
                "delete": [c[key] for c in row["word_changes"] if c["type"] == "delete" and c[key]],
            }
            marking = "node" if whole_node and row["category"] in WHOLE_NODE else "words"
            for source, ranges in spans.items():
                offsets, count = mapped_offsets(node, ranges) if node else (set(), 0)
                evidence[side][source] = offsets
                if source in (marking, "label"):
                    inexact += count
            evidence[side]["marked"] = evidence[side][marking] | evidence[side]["label"]
        rows.append((row, evidence))
    return rows, inexact


def typed_hit(change, gold, rows):
    kind = change["kind"]
    if kind == "CONTENT":
        return any(row["old_node_id"] is not None and row["new_node_id"] is not None
                   and all(gold[side] & evidence[side]["words"] for side in gold)
                   for row, evidence in rows)
    if kind == "LABEL":
        return any(all(gold[side] & evidence[side]["label"] for side in gold)
                   for _, evidence in rows)
    if kind == "MOVE":
        return any(row["old_node_id"] is not None and row["new_node_id"] is not None
                   and len(gold) == 2 and row["category"] in ("MOVED", "MOVED_AND_MODIFIED")
                   and all(gold[side] <= evidence[side]["node"] for side in gold)
                   for row, evidence in rows)
    side, category, operation = ("new", "ADDED", "insert") if kind == "ADD" else ("old", "DELETED", "delete")
    covered = set()
    for row, evidence in rows:
        covered |= evidence[side][operation]
        if row["category"] == category:
            covered |= evidence[side]["node"]
    return side in gold and gold[side] <= covered


def quality(case, result, whole_node):
    text = {side: case[side + "_text"] for side in SIDES}
    rows, inexact = row_evidence(result, whole_node) if result else ([], 0)
    marked = {side: {i for _, evidence in rows for i in evidence[side]["marked"]
                     if not text[side][i].isspace()} for side in SIDES}
    by_kind = {kind: {
        "touched": {key: {"hit": 0, "total": 0} for key in (*SIDES, "both_sides")},
        "same_row": {"hit": 0, "total": 0}, "typed": {"hit": 0, "total": 0},
        "coverage": {},
    } for kind in KINDS}
    gold = {side: set() for side in SIDES}
    kind_gold = {kind: {side: set() for side in SIDES} for kind in KINDS}
    for change in case["gold"]:
        counts = by_kind[change["kind"]]
        ranges = {side: {i for i in range(s["start"], s["end"]) if not text[side][i].isspace()}
                  for side in SIDES
                  if (s := change[side + "_span"]) is not None}
        hits = {}
        for side, offsets in ranges.items():
            if not offsets:
                raise ValueError(f"{case['id']}: {change['kind']} {side} gold span contains only whitespace")
            gold[side] |= offsets
            kind_gold[change["kind"]][side] |= offsets
            hits[side] = any(offsets & evidence[side]["marked"] for _, evidence in rows)
            counts["touched"][side]["total"] += 1
            counts["touched"][side]["hit"] += hits[side]
        if len(hits) == 2:
            counts["touched"]["both_sides"]["total"] += 1
            counts["touched"]["both_sides"]["hit"] += all(hits.values())
            counts["same_row"]["total"] += 1
            counts["same_row"]["hit"] += any(
                all(ranges[side] & evidence[side]["marked"] for side in SIDES) for _, evidence in rows)
        counts["typed"]["total"] += 1
        counts["typed"]["hit"] += typed_hit(change, ranges, rows)
    for kind in KINDS:
        by_kind[kind]["coverage"] = {
            side: {"marked": len(kind_gold[kind][side] & marked[side]), "total": len(kind_gold[kind][side])}
            for side in SIDES}
    return {"by_kind": by_kind,
            "over_marking": {side: len(marked[side] - gold[side]) for side in SIDES},
            "inexact_locations": inexact}


def measure(case, repeat):
    timings, peaks, outcomes = [], [], []
    run_once(case)  # Untimed warm-up, including validation and lazy imports.
    for _ in range(repeat):
        status, result, used = run_once(case, timings=timings)
        outcomes.append((status, sha256(canonical(result)), used))
    # Separate run: tracing allocations distorts wall time.
    status, result, used = run_once(case, peaks=peaks)
    outcomes.append((status, sha256(canonical(result)), used))
    ok = status == "ok"
    structure_check = None
    if "expected_structure" in case:
        structure_check = {}
        for side in SIDES:
            actual = [[n["node_type"], n["number_label"]] for n in result[side + "_document"]["nodes"]] if ok else None
            expected = case["expected_structure"][side]
            structure_check[side] = {"expected": expected, "actual": actual, "matches": actual == expected}
    return {
        "id": case["id"], "category": case["category"], "status": status,
        "error": None if ok else result,
        "median_wall_seconds": statistics.median(timings),
        "peak_memory_bytes": peaks[0],
        "deterministic": all(outcome == outcomes[0] for outcome in outcomes),
        "input_sha256": {side: sha256(case[side + "_text"]) for side in SIDES},
        "result_sha256": outcomes[-1][1],
        "node_counts": {side: len(result[side + "_document"]["nodes"]) for side in SIDES} if ok else None,
        "row_count": len(result["alignments"]) if ok else 0,
        "categories": dict(Counter(row["category"] for row in result["alignments"])) if ok else {},
        "semantic_stage": result["semantic_stage"] if ok else None,
        "budget_counters": used,
        "structure_check": structure_check,
        # A refused case keeps its gold in the totals, so refusals cannot raise a score.
        "quality": quality(case, result if ok else None, whole_node=False),
        "quality_whole_node": quality(case, result if ok else None, whole_node=True),
    }


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def app_hashes():
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((ROOT / "app").rglob("*.py"))}


def run_benchmark(cases, repeat=3):
    if repeat < 1:
        raise ValueError("repeat must be positive")
    return {
        "metric_version": METRIC_VERSION,
        "aggregation_note": ("Per-kind totals must not be micro-averaged across cases, because "
                             "the over-budget case holds most CONTENT gold."),
        "git": {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
        "app_sha256": app_hashes(),
        "alignment_config": dict(ALIGNMENT_CONFIG),
        "limits": {name: getattr(config, name) for name in dir(config) if name.startswith(("MAX_", "COMPARISON_"))},
        "python_version": platform.python_version(),
        "repeat": repeat,
        "cases": [measure(case, repeat) for case in cases],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    options = parser.parse_args(argv)
    if options.output.exists():
        parser.error(f"refusing to overwrite {options.output}")
    report = run_benchmark(get_cases(), options.repeat)
    options.output.parent.mkdir(parents=True, exist_ok=True)
    with open(options.output, "x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=1, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
