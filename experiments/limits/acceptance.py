#!/usr/bin/env python3
"""Measure the production PDF comparison on repeatable synthetic contracts (Linux)."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import random
import re
import resource
import subprocess
import sys
import tempfile
import threading
import time

from measure import REPO_ROOT

SIDES = ("old", "new")
CASES = ("normal_prose", "many_tables", "near_duplicate_clauses", "heavy_change", "hostile_near_duplicate")
SUBJECTS = (
    "access controls", "inspection records", "warehouse inventory", "installation drawings",
    "training materials", "safety reports", "service manuals", "commissioning records",
    "delivery notices", "replacement equipment", "payment statements", "maintenance reports",
)
TEAMS = ("supplier", "contractor", "inspector", "purchaser", "operator", "site supervisor")
LOCATIONS = (
    "loading dock", "regional depot", "control room", "inspection yard",
    "west terminal", "service workshop", "project office", "assembly hall",
)
BOILERPLATE = (
    "The supplier shall maintain the equipment under the supervision of the purchaser "
    "and record all inspections in the register before releasing any item for delivery."
)


@dataclass
class Fixture:
    pages: list[list[str]]
    tables: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    nodes: list[tuple[int, str, str]] = field(default_factory=list)

    def add(self, page: int, line: str, table: str | None = None) -> None:
        self.pages[page - 1].append(line)
        if table is not None:
            self.tables.setdefault(table, []).append((page, line))
        elif line.startswith("Điều "):
            self.nodes.append((page, line, "ARTICLE"))
        elif line.startswith("Khoản "):
            self.nodes.append((page, line, "CLAUSE"))


def prose(rng: random.Random, reference: str, changed: bool) -> str:
    team = rng.choice(TEAMS)
    subject = rng.choice(SUBJECTS)
    location = rng.choice(LOCATIONS)
    action = rng.choice(("verify", "review", "record", "deliver", "archive"))
    if changed:
        return (f"The purchaser shall reject {subject} at the {location} unless the {team} "
                f"provides a signed exception under reference {reference} before handover.")
    return (f"The {team} shall {action} the {subject} at the {location} under reference "
            f"{reference} and provide the register to the purchaser before handover.")


def build_fixture(case: str, pages: int, seed: int, side: str) -> Fixture:
    rng = random.Random(seed)
    register = rng.choice(("atlas", "cedar", "harbor", "maple"))
    fixture = Fixture([[] for _ in range(pages)])
    revised = side == "new"
    for page in range(1, pages + 1):
        if case == "many_tables":
            schedule = (page + 1) // 2
            if page % 2:
                fixture.add(page, f"Điều {schedule}. Materials delivery schedule {schedule}")
            table = f"schedule-{schedule}"
            # One continuous pipe grid normally spans two pages. The final
            # schedule is one page when the requested page count is odd.
            first = 1 if page % 2 else 19
            if page % 2:
                fixture.add(page, f"Code {schedule} | Item | Unit | Qty | Batch | Depot | State", table)
            for row in range(first, first + 18):
                label = f"S{schedule:03d}R{row:02d}"
                subject, depot = rng.choice(SUBJECTS), rng.choice(LOCATIONS)
                qty = rng.randint(1, 999) + (5 if revised and row % 4 == 0 else 0)
                fixture.add(page, f"{label} | {subject} | unit | {qty} | lot-{label} | {depot} | received", table)
            continue

        index = page
        number = page
        if case == "heavy_change" and revised:
            # Swap adjacent bodies across pages and renumber the displaced articles.
            if page < pages or page % 2 == 0:
                index = page + (1 if page % 2 else -1)
            number = index + 100 if index % 3 == 0 else index
        subject = SUBJECTS[(index - 1) % len(SUBJECTS)]
        heading = "Equipment obligations" if case == "hostile_near_duplicate" else subject.capitalize()
        fixture.add(page, f"Điều {number}. {heading}")

        for clause in range(1, 13 if case == "hostile_near_duplicate" else 8):
            reference = f"P{index:03d}C{clause:02d}"
            number = clause + 10 if case == "heavy_change" and revised and clause % 2 == 0 else clause
            if case == "near_duplicate_clauses":
                state = "signed" if revised and clause == 3 and page % 13 == 0 else "dated"
                fixture.add(page, f"Khoản {number}. {BOILERPLATE} Register {register}-{reference} must be {state}.")
                fixture.add(page, BOILERPLATE.replace("supplier", "operator"))
                fixture.add(page, BOILERPLATE.replace("supplier", "inspector"))
            elif case == "hostile_near_duplicate":
                state = "revised" if revised else "original"
                fixture.add(page, f"Khoản {number}. {BOILERPLATE} Reference {register}-{reference}.")
                fixture.add(page, f"{BOILERPLATE} File {state} compliance record {reference}.")
            else:
                changed = revised and (clause <= 5 if case == "heavy_change" else clause == 3 and page % 11 == 0)
                # Key each clause to its source identity so moving articles does not
                # also change the sampled prose in all of their clauses.
                clause_rng = random.Random(f"{seed}:{reference}") if case == "heavy_change" else rng
                fixture.add(page, f"Khoản {number}. {prose(clause_rng, reference, changed)}")
    return fixture


def canonical_hash(payload: dict) -> str:
    # The current structured response and error envelope have no timing fields.
    # Timing and telemetry are attached only to the outer measurement record.
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def check_silent_loss(response: dict, fixtures: dict[str, Fixture]) -> dict:
    """Match generated source lines to page-local response ownership and table traces."""
    result = {}
    table_diffs = {side: {} for side in SIDES}
    for row in response["alignments"]:
        for diff in row.get("table_diffs", ()):
            index = diff["table_index"]
            new_index = diff.get("new_table_index")
            new_id = diff.get("new_node_id") or row["new_node_id"]
            keys = {"old": (row["old_node_id"], index),
                    "new": (new_id, index if new_index is None else new_index)}
            for side, key in keys.items():
                if diff["table_status"] == "REFUSED_IRREGULAR":
                    table_diffs[side].setdefault(key, diff["table_status"])
                else:
                    table_diffs[side][key] = diff["table_status"]

    for side, fixture in fixtures.items():
        doc = response[f"{side}_document"]
        node_ref = f"{side}_node_id"
        rows = {row[node_ref]: row for row in response["alignments"] if row[node_ref] is not None}
        flagged = {
            node_id for decision in response["routing_metadata"]["decisions"]
            if decision["route_class"] == "BUDGET_LIMITED"
            for node_id in decision.get(f"{side}_node_ids", ())
        }
        source = defaultdict(list)
        node_starts = defaultdict(list)
        untraced_nodes = []
        table_statuses = Counter()
        for node in doc["nodes"]:
            node_id = node["node_id"]
            row = rows.get(node_id)
            if row is None and node_id not in flagged:
                untraced_nodes.append(node_id)
            grid_rows = {}
            for index, grid in enumerate(node.get("table_grids", ())):
                status = table_diffs[side].get((node_id, index))
                if status is None and row and row["category"] in ("ADDED", "DELETED"):
                    status = row["category"]
                for grid_row in grid["rows"]:
                    span = grid_row["span"]
                    grid_rows[span["start"], span["end"]] = status
            parser_flag = None
            if {"TABLE_GRID_TOO_LARGE", "TABLE_REQUIRES_MANUAL_REVIEW"} <= set(node["warnings"]):
                parser_flag = "PARSER_BUDGET_FLAG"
            own_text = node["own_text"]
            for segment in node["source_segments"]:
                start = segment["own_start"]
                for line in own_text[start:segment["own_end"]].split("\n"):
                    end = start + len(line)
                    status = grid_rows.get((start, end), parser_flag)
                    source[segment["page"], line].append((node_id, status))
                    if start == 0 and (row is not None or node_id in flagged):
                        node_starts[segment["page"], line, node["node_type"]].append(node_id)
                    start = end + 1

        missing_source_nodes = [
            {"page": page, "node_type": kind, "heading": line,
             "owner_ids": sorted({n for n, _ in source.get((page, line), ())})}
            for page, line, kind in fixture.nodes
            if (page, line, kind) not in node_starts
        ]

        missing_lines = []
        for page, lines in enumerate(fixture.pages, 1):
            for line, expected_count in Counter(lines).items():
                owners = source.get((page, line), ())
                observed = sum(owner in rows or owner in flagged for owner, _ in owners)
                if observed < expected_count:
                    missing_lines.append({"page": page, "text": line, "expected": expected_count,
                                          "traced": observed, "node_ids": sorted({n for n, _ in owners})})

        missing_tables = []
        for table_id, lines in fixture.tables.items():
            missing_rows = []
            for page, line in lines:
                owners = source.get((page, line), ())
                traces = {status for node, status in owners if status and (node in rows or node in flagged)}
                if traces:
                    table_statuses.update(traces)
                else:
                    missing_rows.append({"page": page, "text": line, "node_ids": sorted({n for n, _ in owners})})
            if missing_rows:
                missing_tables.append({"table": table_id, "rows_without_trace": missing_rows})

        result[side] = {
            "expected_pages": len(fixture.pages),
            "response_pages": doc["page_count"],
            "response_nodes": len(doc["nodes"]),
            "source_nodes": len(fixture.nodes),
            "source_lines": sum(map(len, fixture.pages)),
            "source_tables": len(fixture.tables),
            "source_table_rows_by_trace": dict(table_statuses),
            "parsed_grids": sum(len(n.get("table_grids", ())) for n in doc["nodes"]),
            "parsed_cells": sum(len(g["rows"]) * g["col_count"]
                                for n in doc["nodes"] for g in n.get("table_grids", ())),
            "untraced_node_ids": untraced_nodes,
            "untraced_source_nodes": missing_source_nodes,
            "untraced_source_lines": missing_lines,
            "untraced_tables": missing_tables,
        }
    passed = all(
        r["expected_pages"] == r["response_pages"]
        and not (r["untraced_node_ids"] or r["untraced_source_nodes"]
                 or r["untraced_source_lines"] or r["untraced_tables"])
        for r in result.values()
    )
    return {"status": "PASS" if passed else "FAIL", "sides": result}


def vmhwm_kib(pid: int) -> int | None:
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except FileNotFoundError:
        return None
    match = re.search(r"^VmHWM:\s+(\d+)\s+kB$", status, re.MULTILINE)
    return int(match[1]) if match else None


def measure_worker(case: str, pages: int, seed: int, pdf_dir: Path) -> dict:
    sys.path.insert(0, str(REPO_ROOT))
    from fastapi import HTTPException
    from app.core import config, worker
    from app.services.structured_comparison_service import compare_structured_document

    # Observe the PID through the existing RSS watchdog startup. The production
    # watchdog, process target, deadline and resource limits all run as usual.
    start_watchdog = worker._start_posix_rss_watchdog
    stop_sampling = threading.Event()
    sampler = None
    observed_hwm = None

    def observe(process, *args, **kwargs):
        nonlocal sampler
        watchdog = start_watchdog(process, *args, **kwargs)

        def sample(pid):
            nonlocal observed_hwm
            while not stop_sampling.is_set():
                value = vmhwm_kib(pid)
                if value is None:
                    return
                observed_hwm = max(observed_hwm or 0, value)
                stop_sampling.wait(0.05)

        sampler = threading.Thread(target=sample, args=(process.pid,))
        sampler.start()
        return watchdog

    worker._start_posix_rss_watchdog = observe
    error = None
    processing_failure = None
    response = None
    start = time.perf_counter()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    try:
        with (pdf_dir / "old.pdf").open("rb") as old, (pdf_dir / "new.pdf").open("rb") as new:
            response = compare_structured_document("old.pdf", old, "new.pdf", new, return_model=True)
    except HTTPException as exc:
        error = exc.detail
        if error["error_code"] == "PROCESSING_FAILED":
            processing_failure = exc
    except worker.WorkerTimeoutError:
        error = {"error_code": "PROCESSING_TIMEOUT", "detail": "Worker or PDF extraction deadline reached"}
    except worker.WorkerCrashedError as exc:
        error = {"error_code": "PROCESSING_FAILED", "detail": "Worker did not return a result"}
        processing_failure = exc
    finally:
        wall = time.perf_counter() - start
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        stop_sampling.set()
        if sampler is not None:
            sampler.join()
        worker._start_posix_rss_watchdog = start_watchdog

    launched = sampler is not None
    sample = {
        "wall_s": round(wall, 4),
        "worker_cpu_s": round(usage.ru_utime - before.ru_utime + usage.ru_stime - before.ru_stime, 4)
        if launched else None,
        "peak_rss_kib": usage.ru_maxrss if launched and usage.ru_maxrss else None,
        "sampled_vmhwm_kib": observed_hwm,
        "worker_started": launched,
        "worker_timeout_s": config.COMPARISON_TIMEOUT_SECONDS,
        "worker_rss_limit_bytes": config.MAX_WORKER_MEMORY_BYTES,
        "worker_as_limit_bytes": config.MAX_WORKER_AS_BYTES,
        "env_budget_overrides": sorted(name for name in vars(config)
                                       if name.startswith("MAX_") and config._has_int_env_override(name)),
    }
    if response is None:
        if processing_failure is not None:
            underlying = processing_failure.__cause__ or processing_failure
            error = {**error, "exception_type": type(underlying).__name__,
                     "exception_message": str(underlying)}
        sample.update(status="ERROR" if processing_failure is not None else "REFUSED",
                      error=error, error_code=error["error_code"],
                      warnings=[], limitations=[], semantic_stage=None, budget_decisions=[],
                      silent_loss={"status": "NOT_APPLICABLE", "reason": "No comparison payload was returned"},
                      canonical_sha256=canonical_hash(error))
        return sample

    body = response.model_dump(mode="json")
    routing = body["routing_metadata"]
    sample.update(
        status=routing["processing_status"],
        error=None,
        error_code=None,
        warnings=body["warnings"],
        limitations=routing["limitations"],
        semantic_stage=body["semantic_stage"],
        budget_decisions=[d for d in routing["decisions"] if d["route_class"] == "BUDGET_LIMITED"],
        alignment_categories=dict(Counter(row["category"] for row in body["alignments"])),
        table_diff_statuses=dict(Counter(diff["table_status"] for row in body["alignments"]
                                         for diff in row["table_diffs"])),
        table_warnings=sorted({warning for row in body["alignments"]
                               for diff in row["table_diffs"] for warning in diff["warnings"]}),
        silent_loss=check_silent_loss(body, {side: build_fixture(case, pages, seed, side) for side in SIDES}),
        canonical_sha256=canonical_hash(body),
    )
    return sample


def run_case(case: str, pages: int, seed: int, temp: Path) -> dict:
    from stress_pdfs import write_pdf

    inputs = {}
    for side in SIDES:
        pdf = temp / f"{side}.pdf"
        fixture = build_fixture(case, pages, seed, side)
        hostile = case == "hostile_near_duplicate"
        write_pdf(pdf, fixture.pages, per_glyph=hostile, extra_ops=9_800 if hostile else 0)
        inputs[side] = {
            "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
            "source_lines": sum(map(len, fixture.pages)),
            "source_nodes": len(fixture.nodes),
            "source_tables": len(fixture.tables),
        }

    runs = []
    for number in (1, 2):
        child = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--worker-sample", case,
             "--pages", str(pages), "--seed", str(seed), "--pdf-dir", str(temp)],
            env={**os.environ, "PYTHONHASHSEED": str(number)}, capture_output=True, text=True, timeout=120,
        )
        if child.returncode:
            raise RuntimeError(f"{case}/{pages}, run {number}: runner exited {child.returncode}\n{child.stderr}")
        sample = json.loads(child.stdout)
        sample.update(run=number, python_hash_seed=number, worker_log=child.stderr.splitlines())
        runs.append(sample)
    return {"case": case, "pages": pages, "inputs": inputs, "runs": runs,
            "canonical_hashes_match": runs[0]["canonical_sha256"] == runs[1]["canonical_sha256"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Path for the JSON report")
    parser.add_argument("--quick", action="store_true", help="Run the five 50-page cases only")
    parser.add_argument("--seed", type=int, default=7246, help="Synthetic fixture seed (default: %(default)s)")
    parser.add_argument("--worker-sample", choices=CASES, help=argparse.SUPPRESS)
    parser.add_argument("--pages", type=int, choices=(50, 75, 100), help=argparse.SUPPRESS)
    parser.add_argument("--pdf-dir", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Linux is required for worker RSS measurements")
    if args.worker_sample:
        print(json.dumps(measure_worker(args.worker_sample, args.pages, args.seed, args.pdf_dir), ensure_ascii=False))
        return
    if args.out is None:
        parser.error("--out is required")

    page_counts = [50] if args.quick else [50, 75, 100]
    report = {"seed": args.seed, "page_counts": page_counts, "complete": False, "cases": []}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="acceptance-") as temp:
        for pages in page_counts:
            for case in CASES:
                print(f"Measuring {case} at {pages} pages (two runs)", file=sys.stderr, flush=True)
                report["cases"].append(run_case(case, pages, args.seed, Path(temp)))
                args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report["complete"] = True
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
