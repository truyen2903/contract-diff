"""Run the frozen scorer offline on an immutable app revision."""

import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

from experiments.generalization.holdout_run import archive, resolve, sha256
from experiments.independent.report import distance, norm

FROZEN = "2e2ca93ac1eeea120d5fa51edbe379635259061a16ab7582cbdeb081be072c6c"
FAINT_FROZEN = "466b935f01efdb849c19012ba408daf2496d61cdc03915c19fa673305f0789de"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _ocr_cell(page, gold_box):
    target_x = (gold_box[0] + gold_box[2]) / 2
    target_y = (gold_box[1] + gold_box[3]) / 2
    readings = [
        cell for line in page.get("lines", []) if line.get("cell_boxes")
        for box, cell in zip(line["cell_boxes"], line["text"].split("\t"), strict=True)
        if box[0] <= target_x < box[2] and box[1] <= target_y < box[3]
    ]
    return readings[0] if len(readings) == 1 else None


def _dev_table_stats(page, reference):
    stats = dict(tables=0, exact_shapes=0, exact_row_shapes=0, cells=0, exact_cells=0, shapes=[])
    for table in reference["tables"]:
        left, top, right, bottom = table["bbox"]
        rows = [
            line for line in page.get("lines", []) if line.get("cell_boxes")
            and left < (line["bbox"][0] + line["bbox"][2]) / 2 < right
            and top < (line["bbox"][1] + line["bbox"][3]) / 2 < bottom
        ]
        expected = [len(row) for row in table["cells"]]
        received = [len(line["cell_boxes"]) for line in rows]
        stats["tables"] += 1
        shape = [len(received), max(received, default=0)]
        stats["shapes"].append(shape)
        stats["exact_shapes"] += shape == table["shape"]
        stats["exact_row_shapes"] += received == expected
        for row in table["cells"]:
            for cell in row:
                stats["cells"] += 1
                actual = _ocr_cell(page, cell["bbox"])
                stats["exact_cells"] += actual is not None and norm(actual) == norm(cell["text"])
    return stats


def report(data, output):
    cases = {case["id"]: case for case in _read(data / "answer.json")["cases"]}
    rows = _read(output / "report.json")["rows"]
    totals = dict(tp=0, fp=0, fn=0, fp_uncertain=0, fp_silent=0, secs=0.0, peak_child_mib=0.0,
                  page_pairs=0, same=0, same_clean=0, covered_ocr_pages=0, ocr_grid_pages=0,
                  complete_table_diffs=0, changed_cells=0, exact_grid_fields=0, grid_field_targets=0,
                  chars=0, character_errors=0, referenced_page_sides=0)
    details = {}
    development = {}
    for row in rows:
        if row["http"] != 200 or row["scorer_version"] != 2:
            raise ValueError(row)
        case = cases[row["id"]]
        body = _read(output / "bodies" / f"auto-{case['id']}.json")
        pages = 0
        ocr_pages = 0
        cell_pages = 0
        exact_cells = 0
        targets = 0
        by_side = {"old": [], "new": []}
        for side in ("old", "new"):
            recognized = {p["page_number"]: p for p in body[side + "_document"]["ocr_pages"]}
            pages = max(pages, len(case[side]["pages"]))
            for page, reference in enumerate(case[side]["pages"], 1):
                received = recognized.get(page, {})
                ocr_pages += received.get("status") in ("ok", "low_confidence")
                cell_pages += any(line.get("cell_boxes") for line in received.get("lines", []))
                if "tables" in reference:
                    by_side[side].append(_dev_table_stats(received, reference))
                text = norm(reference["text"])
                if text:
                    actual = norm(" ".join(line["text"] for line in received.get("lines", [])))
                    totals["chars"] += len(text)
                    totals["character_errors"] += distance(text, actual)
                    totals["referenced_page_sides"] += 1
                for edit in case["changes"]:
                    if edit["page"] == page and edit.get("bbox"):
                        targets += 1
                        actual = _ocr_cell(received, edit["bbox"])
                        exact_cells += actual is not None and norm(actual) == norm(edit[side])
        tables = [table for align in body["alignments"] for table in align.get("table_diffs", [])
                  if table["table_status"] == "COMPLETE"]
        cell_changes = sum(len(line["cell_diffs"]) for table in tables for line in table["rows"])
        fp = row["false_positives"]
        same = not case["changes"]
        stats = dict(tp=row["tp"], fp=fp, fn=row["missed"], fp_uncertain=row["false_positives_flagged"],
                     fp_silent=row["false_positives_silent"], secs=row["seconds"], page_pairs=pages,
                     same=int(same), same_clean=int(same and fp == 0 and ocr_pages == pages*2
                                                   and row["uncompared_rows"] == 0),
                     covered_ocr_pages=ocr_pages, ocr_grid_pages=cell_pages, complete_table_diffs=len(tables),
                     changed_cells=cell_changes, exact_grid_fields=exact_cells, grid_field_targets=targets)
        for key, val in stats.items():
            totals[key] += val
        totals["peak_child_mib"] = max(totals["peak_child_mib"], row["peak_rss_kib_children"] / 1024)
        details[row["id"]] = {**stats, "missed_labels": row["missed_labels"]}
        if any(by_side.values()):
            old = [shape for page in by_side["old"] for shape in page["shapes"]]
            new = [shape for page in by_side["new"] for shape in page["shapes"]]
            development[row["id"]] = {
                **by_side, "shape_pairs": max(len(old), len(new)),
                "matching_shape_pairs": sum(a == b and a != [0, 0] for a, b in zip(old, new)),
            }
    tp, fp, fn = (totals[key] for key in ("tp", "fp", "fn"))

    def ratio(a, b):
        return round(a/b, 6) if b else None

    ratios = dict(precision=ratio(tp, tp+fp), recall=ratio(tp, tp+fn), f1=ratio(2*tp, 2*tp+fp+fn),
                  cer=ratio(totals["character_errors"], totals["chars"]),
                  fp_per_page=ratio(fp, totals["page_pairs"]),
                  fp_unflagged_rate=ratio(fp-totals["fp_uncertain"], fp))
    return {**totals, **ratios, "cases": details, **({"dev_tables": development} if development else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("data", type=lambda arg: Path(arg).resolve())
    parser.add_argument("output", type=lambda arg: Path(arg).resolve())
    parser.add_argument("--development", action="store_true", help="Use an explicit development dataset")
    parser.add_argument("--worktree", action="store_true",
                        help="Snapshot local app files for a provisional development run")
    options = parser.parse_args()
    if options.worktree and not options.development:
        parser.error("--worktree requires --development")
    manifest = options.data / "SHA256SUMS"
    if not options.development and sha256(manifest) not in (FROZEN, FAINT_FROZEN):
        raise ValueError("Holdout manifest differs from the pre-OCR seal")
    if manifest.is_file():
        for item in manifest.read_text(encoding="utf-8").splitlines():
            expected, name = item.split("  ", 1)
            if sha256(options.data / name) != expected:
                raise ValueError(f"Checksum differs: {name}")
    revision = resolve(options.revision)
    options.output.mkdir(parents=True, exist_ok=False)
    label = revision + (" + local app files" if options.worktree else "")
    (options.output / "SHA.txt").write_text(label + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="contractdiff-cell-bench-") as snapshot:
        if options.worktree:
            shutil.copytree(Path(__file__).resolve().parents[2] / "app", Path(snapshot) / "app",
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            archive(revision, "app", snapshot)
        if options.worktree:
            app = Path(snapshot) / "app"
            hashes = "".join(f"{sha256(path)}  {path.relative_to(app.parent).as_posix()}\n"
                             for path in sorted(app.rglob("*")) if path.is_file())
            (options.output / "APP_SHA256SUMS").write_bytes(hashes.encode("utf-8"))
        archive("bf5302e", "experiments/ocr_bench/run_app_pairs.py", snapshot)
        env = {key: value for key, value in os.environ.items() if not key.startswith("CONTRACTDIFF_")}
        env["CONTRACTDIFF_OCR_CACHE"] = str(Path(snapshot) / "cache")
        cmd = [
            sys.executable, "-m", "experiments.ocr_bench.run_app_pairs", "--modes", "auto",
            "--data", str(options.data), "--out", str(options.output / "report.json"),
            "--bodies", str(options.output / "bodies"),
        ]
        with (options.output / "run.log").open("w", encoding="utf-8") as log:
            subprocess.run(cmd, cwd=snapshot, env=env, check=True, stdout=log, stderr=log)
    result = report(options.data, options.output)
    (options.output / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key: val for key, val in result.items() if key not in ("cases", "dev_tables")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
