#!/usr/bin/env python3
"""Score the production structured PDF job against the BLITZ edit oracle."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
from unittest.mock import patch

# -P disables the script directory on sys.path in isolated workers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_pairs import KINDS, ROOT, SIDES, canonical, change_kind

LIMIT_BYTES = 8 * 1024**3
SPLIT_OVERRIDES = ROOT / "ground_truth" / "splits"


def load_truth(path):
    truth = json.loads(path.read_text(encoding="utf-8"))
    for split in sorted(SPLIT_OVERRIDES.glob("*.json")):
        overrides = json.loads(split.read_text(encoding="utf-8"))
        if truth["pair"] in overrides:
            truth["holdout"] = overrides[truth["pair"]]["holdout"]
    return truth


def metrics(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0.0
    return dict(tp=tp, fp=fp, fn=fn, precision=precision, recall=recall, f1=f1)


def compare_sets(gold, predicted):
    return metrics(len(gold & predicted), len(predicted - gold), len(gold - predicted))


def add_metrics(records):
    return metrics(*(sum(record[field] for record in records) for field in ("tp", "fp", "fn")))


def cell_signature(old_address, new_address, old, new):
    return old_address, new_address, canonical(old), canonical(new), change_kind(canonical(old), canonical(new))


def expected(truth):
    tables, rows, columns, changes, unchanged = set(), set(), set(), set(), set()
    for table in truth["tables"]:
        table_id = table["id"]
        tables.add(tuple(table["table_mapping"][side]["id"] for side in SIDES))
        for row in table["row_mapping"]:
            rows.add(tuple((table_id, row["row"]) if row[f"{side}_index"] is not None else None for side in SIDES))
        for col in table["column_mapping"]:
            columns.add(tuple((table_id, col["column"]) if col[f"{side}_index"] is not None else None for side in SIDES))
        for change in table["expected_changes"]:
            address = table_id, change["row"], change["column"]
            sig = cell_signature(*(address if change[side] is not None else None for side in SIDES),
                                 change["old"], change["new"])
            if change["kind"] != sig[-1]:
                raise ValueError(f"oracle category inconsistent for {address}")
            changes.add(sig)
        for cell in table["expected_non_changes"]:
            address = table_id, cell["row"], cell["column"]
            unchanged.add((address, address, cell["formatting_only"]))
    return tables, rows, columns, changes, unchanged


def in_box(box, x, y):
    return box[0] <= x < box[2] and box[1] <= y < box[3]


class SourceIndex:
    """Resolve compact own-text spans to fixture locations using parsed line coordinates."""

    def __init__(self, parsed, pages, panels, *, scorer_version=1):
        self.lines = parsed["lines"]
        self.words = {page["page_number"]: page.get("line_words") for page in pages}
        self.starts = [line["clean_start"] for line in self.lines]
        self.scorer_version = scorer_version
        self.panels = defaultdict(list)
        for panel in panels:
            self.panels[panel["page"]].append(panel)

    def locate(self, node, span):
        for segment in node["source_segments"]:
            if segment["own_start"] <= span["start"] < segment["own_end"]:
                pos = span["start"] - segment["own_start"] + segment["clean_start"]
                return self.lines[bisect_right(self.starts, pos) - 1], pos
        return None, None

    def row(self, node, span):
        line, _ = self.locate(node, span)
        if not line or not line.get("bbox"):
            return None, None
        box = line["bbox"]
        y = (box["top"] + box["bottom"]) / 2
        x = box["x0"]
        for panel in self.panels[line["page_number"]]:
            if in_box(panel["box"], x, y):
                for row in panel["rows"]:
                    if in_box(row["box"], x, y):
                        return panel, row["row"]
                return panel, None
        return None, None

    def column(self, node, span, panel):
        line, pos = self.locate(node, span)
        if not line or not panel:
            return None
        left_offset = pos - line["clean_start"]
        right_offset = left_offset + span["end"] - span["start"]
        words = self.words.get(line["page_number"])
        if not words or not words[line["line_index"]]:
            # Extraction omits word boxes for single-cell lines. A full-line
            # cell still has direct geometric evidence if its box fits one column.
            box = line.get("bbox")
            if (self.scorer_version >= 2 and box and left_offset == 0
                    and right_offset == len(line["text"])):
                hits = [column for column, (left, right) in panel["columns"].items()
                        if left <= box["x0"] < box["x1"] <= right]
                return hits[0] if len(hits) == 1 else None
            return None
        cols = set()
        cursor = 0
        for token, x0, x1 in words[line["line_index"]]:
            start = line["text"].find(token, cursor)
            if start < 0:
                return None
            cursor = start + len(token)
            if start >= right_offset:
                break
            if cursor > left_offset:
                hits = [column for column, (left, right) in panel["columns"].items()
                        if left <= (x0 + x1) / 2 < right]
                if len(hits) != 1:
                    return None
                cols.update(hits)
        return next(iter(cols)) if len(cols) == 1 else None


class Grid:
    def __init__(self, index, node, grid, coords):
        self.node = node
        self.grid = grid
        self.source_index = index
        self.coords = coords
        self.table = None
        self.rows = {}
        self.columns = {}
        if not grid:
            return
        col_votes = defaultdict(set)
        table_ids = set()
        for row in grid["rows"]:
            span = row["span"]
            panel, key = index.row(node, span)
            self.rows[span["start"]] = key
            if not panel:
                continue
            table_ids.add(panel["table"])
            for cell in row["cells"]:
                col = cell["col_index"]
                identity = index.column(node, cell["span"], panel)
                if identity is not None:
                    col_votes[col].add(identity)
        if len(table_ids) == 1:
            self.table = next(iter(table_ids))
            self.columns = {col: next(iter(votes)) for col, votes in col_votes.items() if len(votes) == 1}

    def table_id(self):
        return self.table or self.coords

    def row_id(self, row):
        return self.table_id(), self.rows.get(row["start"]) or f"@{self.coords}:{row['start']}"

    def column_id(self, col):
        return self.table_id(), self.columns.get(col) or f"@{self.coords}:{col}"

    def address(self, row, col, span):
        table, key = self.row_id(row)
        panel, _ = self.source_index.row(self.node, row)
        column = (self.columns.get(col) if span["start"] == span["end"]
                  else self.source_index.column(self.node, span, panel))
        return table, key, column or f"@{self.coords}:{col}"

    def cell_value(self, row, col, span):
        if span is None:
            return None
        cell = self.row_cells(row)[col]
        parts = [span, *cell.get("continuation_spans", ())]
        return " ".join(self.value(part) for part in parts)

    def row_cells(self, span):
        if not self.grid:
            return {}
        return next(({cell["col_index"]: cell for cell in row["cells"]}
                     for row in self.grid["rows"] if row["span"] == span), {})

    def value(self, span):
        return self.node["own_text"][span["start"]:span["end"]]


def _collect_unmatched_node(grid, side, tables, rows, columns, changes):
    def directional(value):
        return (value, None) if side == "old" else (None, value)

    tables.add(directional(grid.table_id()))
    for col in range(grid.grid["col_count"]):
        columns.add(directional(grid.column_id(col)))
    for row in grid.grid["rows"]:
        span = row["span"]
        panel, key = grid.source_index.row(grid.node, span)
        if key is None and panel and "header_bottom" in panel:
            line, _ = grid.source_index.locate(grid.node, span)
            box = line["bbox"]
            if (box["top"] + box["bottom"]) / 2 < panel["header_bottom"]:
                continue
        rows.add(directional(grid.row_id(span)))
        for cell in row["cells"]:
            col, cell_span = cell["col_index"], cell["span"]
            value = grid.cell_value(span, col, cell_span)
            if canonical(value):
                address = grid.address(span, col, cell_span)
                changes.add(cell_signature(*directional(address), *directional(value)))


def collect(truth, result, parsed, pages, *, scorer_version=1):
    sources = {side: SourceIndex(parsed[side], pages[side], truth["layout"][side],
                                 scorer_version=scorer_version) for side in SIDES}
    grids = {side: {} for side in SIDES}
    grids_by_node = {side: defaultdict(list) for side in SIDES}
    parsed_counts = {}
    for side in SIDES:
        side_grids = grids[side]
        for node in result[f"{side}_document"]["nodes"]:
            for i, grid in enumerate(node.get("table_grids", ())):
                key = node["node_id"], i
                side_grids[key] = Grid(sources[side], node, grid, f"{side}:{key[0]}:{key[1]}")
                grids_by_node[side][key[0]].append(side_grids[key])
        mapped = Counter(grid.table for grid in side_grids.values() if grid.table)
        parsed_counts[side] = {"grids": len(side_grids), "grounded_by_table": dict(mapped),
                               "unresolved_grids": len(side_grids) - sum(mapped.values())}

    tables, rows, columns, changes = set(), set(), set(), set()
    reports = []
    paired_grid_keys = {"old": set(), "new": set()}
    for alignment in result["alignments"]:
        for diff in alignment.get("table_diffs", ()):
            if diff["table_status"] == "REFUSED_IRREGULAR":
                continue
            i = diff["table_index"]
            old_nid = alignment.get("old_node_id")
            new_nid = diff.get("new_node_id") or alignment.get("new_node_id")
            new_index = diff.get("new_table_index")
            ni = i if new_index is None else new_index
            if (old_nid, i) in grids["old"] and (new_nid, ni) in grids["new"]:
                paired_grid_keys["old"].add((old_nid, i))
                paired_grid_keys["new"].add((new_nid, ni))

    for alignment in result["alignments"]:
        if scorer_version >= 2:
            for side, other, category in (("old", "new", "DELETED"), ("new", "old", "ADDED")):
                if alignment.get("category") == category and alignment.get(f"{other}_node_id") is None:
                    side_nid = alignment.get(f"{side}_node_id")
                    for g_idx, grid in enumerate(grids_by_node[side].get(side_nid, ())):
                        if (side_nid, g_idx) not in paired_grid_keys[side]:
                            _collect_unmatched_node(grid, side, tables, rows, columns, changes)
        for diff in alignment.get("table_diffs", ()):
            i = diff["table_index"]
            node_ids = {
                "old": alignment.get("old_node_id"),
                "new": diff.get("new_node_id") or alignment.get("new_node_id"),
            }
            new_index = diff.get("new_table_index")
            old = grids["old"].get((node_ids["old"], i))
            new = grids["new"].get((node_ids["new"], i if new_index is None else new_index))
            reports.append({"node_ids": node_ids,
                            "grounding": [g.table if g else None for g in (old, new)],
                            "diff": diff})
            if not old or not new:
                continue
            if diff["table_status"] != "REFUSED_IRREGULAR":
                tables.add((old.table_id(), new.table_id()))
            for col in diff["columns"]:
                oc, nc = col["old_col"], col["new_col"]
                columns.add((old.column_id(oc) if oc is not None else None,
                             new.column_id(nc) if nc is not None else None))
            for row in diff["rows"]:
                old_row, new_row = row["old_row_span"], row["new_row_span"]
                rows.add((old.row_id(old_row) if old_row else None, new.row_id(new_row) if new_row else None))
                for cell in row["cell_diffs"]:
                    old_span, new_span = cell["old_span"], cell["new_span"]
                    changes.add(cell_signature(old.address(old_row, cell["col_index_old"], old_span),
                                               new.address(new_row, cell["col_index_new"], new_span),
                                               old.cell_value(old_row, cell["col_index_old"], old_span),
                                               new.cell_value(new_row, cell["col_index_new"], new_span)))
                for grid, row_span, partner_span, side in ((old, old_row, new_row, "old"),
                                                           (new, new_row, old_row, "new")):
                    if row_span is None:
                        continue
                    unpaired_cols = {col[f"{side}_col"] for col in diff["columns"]
                                     if col[f"{'new' if side == 'old' else 'old'}_col"] is None}
                    for col_idx, cell in grid.row_cells(row_span).items():
                        if partner_span is not None and col_idx not in unpaired_cols:
                            continue
                        span = cell["span"]
                        value = grid.cell_value(row_span, col_idx, span)
                        if canonical(value):
                            address = grid.address(row_span, col_idx, span)
                            args = (address, None, value, None) if side == "old" else (None, address, None, value)
                            changes.add(cell_signature(*args))
    return tables, rows, columns, changes, parsed_counts, reports


def score(truth, predicted):
    gold_tables, gold_rows, gold_cols, gold_changes, unchanged = expected(truth)
    tables, rows, cols, changes = predicted
    micro = compare_sets(gold_changes, changes)
    categories = {kind: compare_sets({x for x in gold_changes if x[-1] == kind},
                                     {x for x in changes if x[-1] == kind}) for kind in KINDS}
    addresses = {(change[0], change[1]) for change in changes}
    return {"tables": compare_sets(gold_tables, tables), "rows": compare_sets(gold_rows, rows),
            "columns": compare_sets(gold_cols, cols), "cells": {"micro": micro, "categories": categories},
            "expected_non_changes": len(unchanged),
            "non_change_fp": sum((old, new) in addresses for old, new, _ in unchanged),
            "expected_formatting_only": sum(fmt for _, _, fmt in unchanged),
            "formatting_only_fp": sum(fmt and (old, new) in addresses for old, new, fmt in unchanged),
            "false_positive_cells": sorted(changes - gold_changes, key=repr),
            "missed_cells": sorted(gold_changes - changes, key=repr),
            "predicted_mappings": {key: sorted(value, key=repr)
                                   for key, value in (("tables", tables), ("rows", rows), ("columns", cols))}}


def run_job(truth, tree, *, scorer_version=1):
    from app.core import config, jobs
    from app.engines.alignment_budget import AlignmentBudget
    from app.extractors.pdf_extractor import extract_pdf
    from app.parsers import contract_parser

    if not Path(jobs.__file__).resolve().is_relative_to(tree):
        raise RuntimeError(f"comparison job imported outside selected tree: {jobs.__file__}")
    paths = {side: ROOT / "pairs" / truth["pair"] / f"{side}.pdf" for side in SIDES}
    parsed = {}
    layout_pages = {}
    usage = {}
    parse = contract_parser.parse_contract_pages
    charge = AlignmentBudget.charge

    @wraps(parse)
    def record_parse(pages, *args, **kwargs):
        result = parse(pages, *args, **kwargs)
        side = next(side for side in SIDES if side not in parsed)
        parsed[side] = result
        layout_pages[side] = pages
        return result

    @wraps(charge)
    def record_charge(budget, *args, **kwargs):
        usage[id(budget)] = budget.used
        return charge(budget, *args, **kwargs)

    with patch.object(contract_parser, "parse_contract_pages", record_parse), patch.object(AlignmentBudget, "charge", record_charge):
        start = time.perf_counter()
        result = jobs.compare_structured_pdf_files(*(paths[side] for side in SIDES))
        wall = time.perf_counter() - start
    tables, rows, columns, changes, grid_counts, reports = collect(
        truth, result, parsed, layout_pages, scorer_version=scorer_version,
    )
    counts = Counter()
    for budget_usage in usage.values():
        counts.update(budget_usage)
    diagnostics = {}
    for side, path in paths.items():
        try:
            with path.open("rb") as stream:
                pages = extract_pdf(stream, config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
            diagnostics[side] = [{"page": page["page_number"], "characters": len(page["text"]),
                                  "warnings": page["warnings"]} for page in pages]
        except Exception as error:
            diagnostics[side] = {"error": f"{type(error).__name__}: {error}"}
    return {"success": True, "job_wall_seconds": wall, "candidate_pairs": counts.get("pairs"),
            "budget_usage": dict(counts), "plain_extraction": diagnostics,
            "routing_metadata": result.get("routing_metadata"), "parsed_grids": grid_counts,
            "engine_table_diffs": reports, **score(truth, (tables, rows, columns, changes))}


def worker(truth_path, tree, scorer_version):
    import resource  # The bounded benchmark worker requires POSIX resource limits.

    resource.setrlimit(resource.RLIMIT_AS, (LIMIT_BYTES, LIMIT_BYTES))
    truth = load_truth(truth_path)
    try:
        report = run_job(truth, tree, scorer_version=scorer_version)
    except Exception:
        report = {"success": False, "error": traceback.format_exc(),
                  **score(truth, (set(), set(), set(), set()))}
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(report, ensure_ascii=False))


def run_pair(path, tree, timeout, scorer_version=1):
    truth = load_truth(path)
    hashes = {side: hashlib.sha256((ROOT / "pairs" / truth["pair"] / f"{side}.pdf").read_bytes()).hexdigest()
              for side in SIDES}
    start = time.perf_counter()
    env = {**os.environ, "PYTHONPATH": str(tree), "PYTHONUTF8": "1", "TMPDIR": str(ROOT)}
    try:
        child = subprocess.run([sys.executable, "-B", "-P", __file__, "--tree", str(tree), "--worker", str(path),
                                "--scorer-version", str(scorer_version)],
                               cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout, check=True)
        report = json.loads(child.stdout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        stderr = getattr(error, "stderr", None)
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        report = {"success": False, "error": str(error), "stderr": stderr, "peak_rss_kib": None,
                  **score(truth, (set(), set(), set(), set()))}
    report.update(pair=truth["pair"], holdout=truth["holdout"], renderer=truth["renderer"],
                  fixture_sha256=hashes, truth_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  wall_seconds=time.perf_counter() - start)
    checks = [report["cells"]["micro"], *(report[k] for k in ("tables", "rows", "columns"))]
    report["pass"] = report["success"] and all(x["fp"] == x["fn"] == 0 for x in checks)
    return report


def render_summary(label, pairs):
    lines = [f"## {label}", "",
             "| Pair | Split | Job | Verdict | Tables | Rows | Cols | Cell TP / FP / FN | F1 | Wall s | Peak MiB |",
             "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for pair in pairs:
        micro = pair["cells"]["micro"]
        mapping = [f"{pair[k]['tp']}/{pair[k]['tp'] + pair[k]['fn']}" for k in ("tables", "rows", "columns")]
        rss = pair["peak_rss_kib"]
        fields = [pair["pair"], "holdout" if pair["holdout"] else "dev",
                  "OK" if pair["success"] else "error", "PASS" if pair["pass"] else "FAIL", *mapping,
                  f"{micro['tp']} / {micro['fp']} / {micro['fn']}", f"{micro['f1']:.3f}",
                  f"{pair['wall_seconds']:.2f}", f"{rss / 1024:.1f}" if rss is not None else "n/a"]
        lines.append("| " + " | ".join(fields) + " |")
    return "\n".join(lines) + "\n"


def aggregate(pairs):
    return {"micro": add_metrics([p["cells"]["micro"] for p in pairs]),
            "categories": {kind: add_metrics([p["cells"]["categories"][kind] for p in pairs]) for kind in KINDS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--label")
    parser.add_argument("--dev-only", action="store_true", help="run only pairs with holdout: false")
    parser.add_argument("--min-pair", type=int, help="run only pairs at or above this numeric fixture prefix")
    parser.add_argument("--max-pair", type=int, help="run only pairs at or below this numeric fixture prefix")
    parser.add_argument("--aggregate-holdout", action="store_true", help="report holdout only in aggregate")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--scorer-version", type=int, choices=(1, 2), default=1)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    tree = args.tree.resolve()
    if not (tree / "app" / "core" / "jobs.py").is_file():
        parser.error(f"missing app/core/jobs.py in {tree}")
    if args.worker:
        worker(args.worker, tree, args.scorer_version)
        return
    if not args.label or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.label):
        parser.error("--label must contain only letters, digits, underscores, dots, or hyphens")
    paths = sorted((ROOT / "ground_truth").glob("*.json"))
    if args.min_pair is not None:
        paths = [path for path in paths if (prefix := path.stem.partition("-")[0]).isdigit()
                 and int(prefix) >= args.min_pair]
    if args.max_pair is not None:
        paths = [path for path in paths if (prefix := path.stem.partition("-")[0]).isdigit()
                 and int(prefix) <= args.max_pair]
    if args.dev_only:
        paths = [path for path in paths if not load_truth(path)["holdout"]]
    if not paths:
        parser.error("no ground truth files found; run gen_pairs.py first")
    pairs = [run_pair(path, tree, args.timeout, args.scorer_version) for path in paths]
    revision = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"], cwd=ROOT,
                              text=True, capture_output=True)
    result = {"schema_version": 1, "scorer_version": args.scorer_version, "label": args.label, "tree": str(tree),
              "git_head": revision.stdout.strip() if revision.returncode == 0 else None,
              "aggregate": {split: aggregate(subset) for split, subset in (
                  ("all", pairs), ("dev", [p for p in pairs if not p["holdout"]]),
                  ("holdout", [p for p in pairs if p["holdout"]]))}, "pairs": pairs}
    visible_pairs = [p for p in pairs if not p["holdout"]] if args.aggregate_holdout else pairs
    result["pairs"] = visible_pairs
    output = ROOT / "results"
    output.mkdir(exist_ok=True)
    (output / f"{args.label}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = render_summary(args.label, visible_pairs)
    if args.aggregate_holdout:
        summary += "\n| Split | Precision | Recall | F1 |\n| --- | ---: | ---: | ---: |\n"
        for split in ("dev", "holdout"):
            m = result["aggregate"][split]["micro"]
            summary += f"| {split} | {m['precision']:.6f} | {m['recall']:.6f} | {m['f1']:.6f} |\n"
    (output / f"{args.label}.md").write_text(summary, encoding="utf-8")
    print(summary, end="")


if __name__ == "__main__":
    main()
