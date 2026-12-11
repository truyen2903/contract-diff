#!/usr/bin/env python3
"""Measure parse and table diff stages in fresh, guarded children.

Reuse seven-column grids from the final 100/200-page PDFs as PIPE inputs to
scale grid count independently of PDF extraction and full node alignment.
"""

import json
import os
from pathlib import Path
import resource
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from bench_final import DATA, HERE, RES, TREES, run_child


def table_templates(output):
    from app.extractors.pdf_extractor import extract_pdf_lines
    from app.parsers.contract_parser import parse_contract_pages

    templates = []
    for size in (100, 200):
        with (DATA / f"synth_{size}_old.pdf").open("rb") as file:
            pages = extract_pdf_lines(file, max_pages=200)
        tree = parse_contract_pages(pages, "PDF_DIGITAL")
        for node in tree["nodes"]:
            for grid in node["table_grids"]:
                if grid["col_count"] != 7:
                    continue
                rows = []
                for row in grid["rows"]:
                    rows.append([
                        " ".join(node["own_text"][s["start"]:s["end"]].strip()
                                 for s in [cell["span"], *cell.get("continuation_spans", [])])
                        for cell in row["cells"]
                    ])
                if (rows[0][0].strip(".") == "STT" and len(rows) >= 3 and rows[1][3].isdecimal()
                        and all(c and "|" not in c and "\t" not in c for r in rows for c in r)):
                    templates.append(rows)
    if not templates:
        raise ValueError("No regular seven-column templates found")
    output.write_text(json.dumps(templates, ensure_ascii=False))


def measure(templates_file, target, output):
    from app.core import config
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.compact_alignment import compact_document
    from app.engines.table_diff import evaluate_table_diffs
    from app.parsers.contract_parser import parse_contract_text

    templates = json.loads(templates_file.read_text())
    docs = ([], [])
    cells = 0
    while cells < target:
        i = len(docs[0])
        original = templates[i % len(templates)]
        edited = [row.copy() for row in original]
        edited[1][3] = str(int(edited[1][3]) + 1)
        for parts, rows in zip(docs, (original, edited)):
            parts.append(f"Điều {i + 1}: Danh mục hàng hóa\n" + "\n".join(" | ".join(r) for r in rows))
        cells += len(original) * len(original[0])

    config.MAX_PARSE_TABLE_CELLS = cells
    start = perf_counter()
    trees = [parse_contract_text("\n\n".join(parts)) for parts in docs]
    parse_seconds = perf_counter() - start
    parse_peak_rss_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    nodes = [{n["node_id"]: n for n in compact_document(t, side)["nodes"]}
             for t, side in zip(trees, ("old", "new"))]
    admitted = [sum(g["col_count"] * len(g["rows"]) for n in side.values() for g in n.get("table_grids", ()))
                for side in nodes]
    assert admitted == [cells, cells], admitted
    records = [{"old_node_id": old, "new_node_id": new} for old, new in zip(*nodes)]
    budget = AlignmentBudget(max_table_cells=2 * cells, max_table_entities=2 * cells)
    start = perf_counter()
    tables, _, _, limitations = evaluate_table_diffs(records, *nodes, {}, budget)
    table_diff_seconds = perf_counter() - start
    assert not limitations, limitations
    assert budget.used["table_cells"] == 2 * cells, budget.used
    assert len(tables) == len(docs[0])
    output.write_text(json.dumps({
        "target_cells_per_document": target,
        "cells_per_document": cells,
        "tables_per_document": len(tables),
        "parse_seconds_two_documents": round(parse_seconds, 3),
        "table_diff_seconds": round(table_diff_seconds, 3),
        "parse_peak_rss_mib": round(parse_peak_rss_mib, 1),
        "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
    }))


def run():
    TREES["local"] = str(HERE.parents[2])
    samples = []
    with TemporaryDirectory(prefix="parse-cells-") as temp:
        templates = Path(temp) / "templates.json"
        output = Path(temp) / "sample.json"
        prepare = run_child(["templates", str(templates)], 120, "local", Path(__file__).name)
        if prepare.get("exit") != 0:
            raise RuntimeError(prepare)
        for target in (4_000, 12_000, 40_000, 120_000, 400_000):
            output.unlink(missing_ok=True)
            harness = run_child(["measure", str(templates), str(target), str(output)],
                                120, "local", Path(__file__).name)
            if harness.get("exit") != 0:
                raise RuntimeError(harness)
            sample = json.loads(output.read_text())
            sample["harness"] = harness
            samples.append(sample)
            print(json.dumps(sample), flush=True)
    (RES / "parse-cells-t20.json").write_text(json.dumps(samples, indent=2) + "\n")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        run()
    else:
        resource.setrlimit(resource.RLIMIT_AS, (12 << 30, 12 << 30))
        sys.path.insert(0, os.environ["REPO"])
        if sys.argv[1] == "templates":
            table_templates(Path(sys.argv[2]))
        else:
            measure(Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4]))
