"""Run frozen scorer v2 (bf5302e) on an immutable app revision over holdout-c.

Reuses the exact git-archive + isolated cache harness from experiments/cell_ocr/run.py
and adds per-label critical field metrics, CER breakdown (table vs prose), and
table-style structure metrics (bold, faint, merged, column-ruled).

Usage:
    .venv/bin/python -m experiments.holdout_c.score e79e982 \\
        ~/cdv-shared/holdout-c ~/cdv-shared/holdout-c-base
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from experiments.generalization.holdout_run import archive, resolve, sha256
from experiments.independent.report import distance, norm

FROZEN_SCORER = "bf5302e"
EDGE_PUNCT = ".,;:!?\"'()[]“”‘’…"
SEAL_PATH = Path(__file__).resolve().with_name("SHA256SUMS")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _ratio(num: int | float, den: int | float) -> float | None:
    return round(num / den, 6) if den else None


def _clean_tokens(text: str) -> list[str]:
    return [t for t in (tok.strip(EDGE_PUNCT) for tok in norm(text).split()) if t]


def _contains_tokens(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    if n == 0:
        return False
    return any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def _ocr_cell(page: dict, gold_box: list[float]) -> str | None:
    target_x = (gold_box[0] + gold_box[2]) / 2.0
    target_y = (gold_box[1] + gold_box[3]) / 2.0
    readings = [
        cell
        for line in page.get("lines", [])
        if line.get("cell_boxes")
        for box, cell in zip(line["cell_boxes"], line["text"].split("\t"), strict=True)
        if box[0] <= target_x < box[2] and box[1] <= target_y < box[3]
    ]
    return readings[0] if len(readings) == 1 else None


def verify_seal(data_dir: Path) -> str:
    manifest = data_dir / "SHA256SUMS"
    if not manifest.exists():
        raise FileNotFoundError(f"Missing manifest: {manifest}")
    if not SEAL_PATH.exists():
        raise FileNotFoundError(f"Missing committed seal: {SEAL_PATH}")
    expected_seal = sha256(SEAL_PATH)
    actual_seal = sha256(manifest)
    if actual_seal != expected_seal:
        raise ValueError(
            f"Holdout-c manifest differs from committed seal ({actual_seal} != {expected_seal})"
        )
    for line in manifest.read_text(encoding="utf-8").splitlines():
        expected_hash, name = line.split("  ", 1)
        got_hash = sha256(data_dir / name)
        if got_hash != expected_hash:
            raise ValueError(f"Checksum differs for {name}: {got_hash} != {expected_hash}")
    return actual_seal


def compute_metrics(data_dir: Path, output_dir: Path, revision: str, manifest_sha: str | None) -> dict:
    answer = _read_json(data_dir / "answer.json")
    cases = {case["id"]: case for case in answer["cases"]}
    report_data = _read_json(output_dir / "report.json")
    rows = report_data["rows"]

    totals = {
        "case_count": 0,
        "page_pairs": 0,
        "expected": 0,
        "tp": 0,
        "fp": 0,
        "fn": 0,
        "fp_uncertain": 0,
        "fp_ocr_source_only": 0,
        "fp_silent": 0,
        "fp_block": 0,
        "uncompared_rows": 0,
        "tp_ocr_variant": 0,
        "tp_ocr_low_confidence": 0,
        "tp_ocr_source": 0,
        "same": 0,
        "same_clean": 0,
        "same_fp": 0,
        "changed_cases": 0,
        "changed_expected": 0,
        "changed_tp": 0,
        "changed_fp": 0,
        "changed_fn": 0,
        "table_cases": 0,
        "table_page_sides": 0,
        "covered_ocr_pages": 0,
        "ocr_grid_pages": 0,
        "complete_table_diffs": 0,
        "changed_cells": 0,
        "exact_grid_fields": 0,
        "grid_field_targets": 0,
        "chars": 0,
        "character_errors": 0,
        "referenced_page_sides": 0,
        "table_chars": 0,
        "table_character_errors": 0,
        "prose_chars": 0,
        "prose_character_errors": 0,
        "secs": 0.0,
        "peak_child_mib": 0.0,
    }

    by_label: dict[str, dict[str, int]] = defaultdict(
        lambda: {"expected": 0, "tp": 0, "fn": 0, "ocr_exact_sides": 0, "ocr_target_sides": 0}
    )
    by_style: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "cases": 0,
            "page_pairs": 0,
            "expected": 0,
            "tp": 0,
            "fp": 0,
            "fn": 0,
            "ocr_grid_pages": 0,
            "complete_table_diffs": 0,
            "exact_grid_fields": 0,
            "grid_field_targets": 0,
            "chars": 0,
            "character_errors": 0,
        }
    )
    details = {}

    for row in rows:
        if row["http"] != 200 or row["scorer_version"] != 2:
            raise ValueError(f"Invalid row: {row}")
        case = cases[row["id"]]
        body = _read_json(output_dir / "bodies" / f"auto-{case['id']}.json")

        table_style = case.get("table_style", "none")
        has_table = bool(case.get("has_table", table_style != "none"))
        same = not case["changes"]

        pages = 0
        ocr_pages = 0
        cell_pages = 0
        exact_cells = 0
        grid_targets = 0
        case_chars = 0
        case_errs = 0
        case_ref_sides = 0

        for side in ("old", "new"):
            recognized = {p["page_number"]: p for p in body[side + "_document"]["ocr_pages"]}
            pages = max(pages, len(case[side]["pages"]))
            for page_no, ref_page in enumerate(case[side]["pages"], 1):
                received = recognized.get(page_no, {})
                ocr_ok = received.get("status") in ("ok", "low_confidence")
                ocr_pages += int(ocr_ok)
                has_grid = any(line.get("cell_boxes") for line in received.get("lines", []))
                cell_pages += int(has_grid)

                actual_text = norm(" ".join(line["text"] for line in received.get("lines", [])))
                actual_toks = _clean_tokens(actual_text)

                ref_text = norm(ref_page.get("text", ""))
                if ref_text:
                    err = distance(ref_text, actual_text)
                    case_chars += len(ref_text)
                    case_errs += err
                    case_ref_sides += 1
                    if ref_page.get("style") == "table":
                        totals["table_chars"] += len(ref_text)
                        totals["table_character_errors"] += err
                    else:
                        totals["prose_chars"] += len(ref_text)
                        totals["prose_character_errors"] += err

                for edit in case["changes"]:
                    if edit["page"] != page_no:
                        continue
                    lbl = edit["label"]
                    by_label[lbl]["ocr_target_sides"] += 1
                    needle_toks = _clean_tokens(edit[side])
                    if _contains_tokens(actual_toks, needle_toks):
                        by_label[lbl]["ocr_exact_sides"] += 1
                    if edit.get("bbox"):
                        grid_targets += 1
                        cell_val = _ocr_cell(received, edit["bbox"])
                        if cell_val is not None and norm(cell_val) == norm(edit[side]):
                            exact_cells += 1

        # Match per-label TP / FN from scorer v2 row outputs
        tp_labels = list(row.get("tp_labels", []))
        missed_labels = list(row.get("missed_labels", []))
        for lbl in tp_labels:
            by_label[lbl]["expected"] += 1
            by_label[lbl]["tp"] += 1
        for lbl in missed_labels:
            by_label[lbl]["expected"] += 1
            by_label[lbl]["fn"] += 1

        tables = [
            table
            for align in body["alignments"]
            for table in align.get("table_diffs", [])
            if table["table_status"] == "COMPLETE"
        ]
        cell_changes = sum(len(line["cell_diffs"]) for table in tables for line in table["rows"])

        fp = row["false_positives"]
        tp = row["tp"]
        fn = row["missed"]
        is_same_clean = bool(
            same and fp == 0 and ocr_pages == pages * 2 and row["uncompared_rows"] == 0
        )

        totals["case_count"] += 1
        totals["page_pairs"] += pages
        totals["expected"] += row["expected"]
        totals["tp"] += tp
        totals["fp"] += fp
        totals["fn"] += fn
        totals["fp_uncertain"] += row["false_positives_flagged"]
        totals["fp_ocr_source_only"] += row["false_positives_ocr_source_only"]
        totals["fp_silent"] += row["false_positives_silent"]
        totals["fp_block"] += row["false_positives_block"]
        totals["uncompared_rows"] += row["uncompared_rows"]
        totals["tp_ocr_variant"] += row["tp_ocr_variant"]
        totals["tp_ocr_low_confidence"] += row["tp_ocr_low_confidence"]
        totals["tp_ocr_source"] += row["tp_ocr_source"]
        totals["same"] += int(same)
        totals["same_clean"] += int(is_same_clean)
        totals["same_fp"] += fp if same else 0
        totals["changed_cases"] += int(not same)
        totals["changed_expected"] += row["expected"] if not same else 0
        totals["changed_tp"] += tp if not same else 0
        totals["changed_fp"] += fp if not same else 0
        totals["changed_fn"] += fn if not same else 0
        totals["table_cases"] += int(has_table)
        totals["table_page_sides"] += pages * 2 if has_table else 0
        totals["covered_ocr_pages"] += ocr_pages
        totals["ocr_grid_pages"] += cell_pages
        totals["complete_table_diffs"] += len(tables)
        totals["changed_cells"] += cell_changes
        totals["exact_grid_fields"] += exact_cells
        totals["grid_field_targets"] += grid_targets
        totals["chars"] += case_chars
        totals["character_errors"] += case_errs
        totals["referenced_page_sides"] += case_ref_sides
        totals["secs"] += row["seconds"]
        totals["peak_child_mib"] = max(totals["peak_child_mib"], row["peak_rss_kib_children"] / 1024.0)

        st = by_style[table_style]
        st["cases"] += 1
        st["page_pairs"] += pages
        st["expected"] += row["expected"]
        st["tp"] += tp
        st["fp"] += fp
        st["fn"] += fn
        st["ocr_grid_pages"] += cell_pages
        st["complete_table_diffs"] += len(tables)
        st["exact_grid_fields"] += exact_cells
        st["grid_field_targets"] += grid_targets
        st["chars"] += case_chars
        st["character_errors"] += case_errs

        details[case["id"]] = {
            "category": case["category"],
            "source_origin": case.get("source_origin"),
            "table_style": table_style,
            "expected": row["expected"],
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "fp_uncertain": row["false_positives_flagged"],
            "fp_ocr_source_only": row["false_positives_ocr_source_only"],
            "fp_silent": row["false_positives_silent"],
            "uncompared_rows": row["uncompared_rows"],
            "same_clean": int(is_same_clean),
            "covered_ocr_pages": ocr_pages,
            "ocr_grid_pages": cell_pages,
            "complete_table_diffs": len(tables),
            "changed_cells": cell_changes,
            "exact_grid_fields": exact_cells,
            "grid_field_targets": grid_targets,
            "cer": _ratio(case_errs, case_chars),
            "secs": row["seconds"],
            "peak_child_mib": round(row["peak_rss_kib_children"] / 1024.0, 2),
            "tp_labels": tp_labels,
            "missed_labels": missed_labels,
        }

    tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
    totals["secs"] = round(totals["secs"], 3)
    totals["peak_child_mib"] = round(totals["peak_child_mib"], 2)

    critical_by_label = {}
    crit_exp = crit_tp = crit_ocr_ok = crit_ocr_tot = 0
    for lbl in sorted(by_label):
        rec = by_label[lbl]
        crit_exp += rec["expected"]
        crit_tp += rec["tp"]
        crit_ocr_ok += rec["ocr_exact_sides"]
        crit_ocr_tot += rec["ocr_target_sides"]
        critical_by_label[lbl] = {
            **rec,
            "recall": _ratio(rec["tp"], rec["expected"]),
            "ocr_exact_rate": _ratio(rec["ocr_exact_sides"], rec["ocr_target_sides"]),
        }

    style_summary = {}
    for style_name in sorted(by_style):
        rec = by_style[style_name]
        style_summary[style_name] = {
            **rec,
            "fp_per_page": _ratio(rec["fp"], rec["page_pairs"]),
            "recall": _ratio(rec["tp"], rec["expected"]),
            "grid_field_accuracy": _ratio(rec["exact_grid_fields"], rec["grid_field_targets"]),
            "cer": _ratio(rec["character_errors"], rec["chars"]),
        }

    return {
        "schema": "holdout-c-score-v1",
        "revision": revision,
        "platform": sys.platform,
        "scorer_version": 2,
        "frozen_scorer_commit": FROZEN_SCORER,
        "manifest_sha256": manifest_sha,
        **totals,
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "cer": _ratio(totals["character_errors"], totals["chars"]),
        "cer_table": _ratio(totals["table_character_errors"], totals["table_chars"]),
        "cer_prose": _ratio(totals["prose_character_errors"], totals["prose_chars"]),
        "fp_per_page": _ratio(fp, totals["page_pairs"]),
        "same_fp_per_page": _ratio(totals["same_fp"], totals["same"]),
        "same_clean_rate": _ratio(totals["same_clean"], totals["same"]),
        "fp_unflagged_rate": _ratio(fp - totals["fp_uncertain"], fp),
        "grid_field_accuracy": _ratio(totals["exact_grid_fields"], totals["grid_field_targets"]),
        "secs_per_case_mean": _ratio(totals["secs"], totals["case_count"]),
        "critical_fields": {
            "expected": crit_exp,
            "tp": crit_tp,
            "fn": crit_exp - crit_tp,
            "recall": _ratio(crit_tp, crit_exp),
            "ocr_exact_sides": crit_ocr_ok,
            "ocr_target_sides": crit_ocr_tot,
            "ocr_exact_rate": _ratio(crit_ocr_ok, crit_ocr_tot),
            "by_label": critical_by_label,
        },
        "by_table_style": style_summary,
        "cases": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="Git commit SHA/ref of the app revision to evaluate")
    parser.add_argument("data", type=lambda p: Path(p).resolve(), help="Holdout-c dataset directory")
    parser.add_argument("output", type=lambda p: Path(p).resolve(), help="Output directory for report and metrics")
    parser.add_argument("--allow-unsealed", action="store_true", help="Skip committed seal verification")
    parser.add_argument("--rescore", action="store_true", help="Recompute metrics.json from existing output")
    args = parser.parse_args()

    manifest_sha = None
    if not args.allow_unsealed:
        manifest_sha = verify_seal(args.data)
    elif (args.data / "SHA256SUMS").exists():
        manifest_sha = sha256(args.data / "SHA256SUMS")

    revision = resolve(args.revision)
    if not args.rescore:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / "SHA.txt").write_text(revision + "\n", encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="contractdiff-holdout-c-") as snapshot:
            archive(revision, "app", snapshot)
            archive(FROZEN_SCORER, "experiments/ocr_bench/run_app_pairs.py", snapshot)
            env = {k: v for k, v in os.environ.items() if not k.startswith("CONTRACTDIFF_")}
            env["CONTRACTDIFF_OCR_CACHE"] = str(Path(snapshot) / "cache")
            cmd = [
                sys.executable,
                "-m",
                "experiments.ocr_bench.run_app_pairs",
                "--modes",
                "auto",
                "--data",
                str(args.data),
                "--out",
                str(args.output / "report.json"),
                "--bodies",
                str(args.output / "bodies"),
            ]
            with (args.output / "run.log").open("w", encoding="utf-8") as log:
                subprocess.run(cmd, cwd=snapshot, env=env, check=True, stdout=log, stderr=log)

    metrics = compute_metrics(args.data, args.output, revision, manifest_sha)
    (args.output / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    summary = {k: v for k, v in metrics.items() if k not in ("cases", "by_table_style")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
