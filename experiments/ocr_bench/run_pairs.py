"""Đo diff PDF hiện có với lớp OCR tạm thời riêng của benchmark."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf

from app.core import config, jobs
from app.extractors.pdf_extractor import text_warnings
from experiments.ocr.metrics import align, normalize
from .corpus import DATA, write_json
from .run_bench import ENGINES, RESULTS, get_metadata, run_page

EXTRACT_PDF = jobs.extract_pdf
LIMITS = (config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS)
SIDES = ("old", "new")


def ocr_pages(file, pages, engine, directory, calls):
    with pymupdf.open(file.name) as pdf:
        for entry in pages:
            if entry["text"].strip() or not entry["has_images"]:
                continue
            page_number = entry["page_number"]
            page = pdf[page_number - 1]
            images = page.get_image_info()
            if len(images) != 1:
                raise ValueError(f"Trang tổng hợp {page_number} phải có đúng một ảnh")
            dpi = round(images[0]["width"] * 72 / page.rect.width)
            image = directory / "page.png"
            pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            pixmap.save(image)
            lines, info = run_page(engine, image, dpi)
            calls.append({"side": Path(file.name).stem.rsplit("-", 1)[-1], "page": page_number,
                          "dpi": dpi, "lines": len(lines), **info})
            if not lines:
                continue
            text, boxes = [], []
            width, height = entry["width"], entry["height"]
            for line in lines:
                x0, y0, x1, y1 = line["bbox"]
                text.append(normalize(line["text"]))
                boxes.append({"x0": x0 * width / pixmap.width, "top": y0 * height / pixmap.height,
                              "x1": x1 * width / pixmap.width, "bottom": y1 * height / pixmap.height})
            entry.update(text="\n".join(text), line_boxes=boxes, line_words=None)
            entry["warnings"] = text_warnings(entry["text"])


def compare(path, case, engine):
    old_path, new_path = (path / case[side]["file"] for side in SIDES)
    calls = []

    prepared = {}
    with TemporaryDirectory() as folder:
        directory = Path(folder)
        for pdf in (old_path, new_path):
            with pdf.open("rb") as file:
                pages = EXTRACT_PDF(file, *LIMITS, include_layout=True)
                ocr_pages(file, pages, engine, directory, calls)
                prepared[file.name] = pages

    def extract(file, *_args, **_kwargs):
        return prepared[file.name]

    with patch.object(jobs, "extract_pdf", extract):
        response = jobs.compare_pdf_files_with_meta(old_path, new_path, *LIMITS)
    native_match = None
    if case["category"] == "dig":
        native = jobs.compare_pdf_files_with_meta(old_path, new_path, *LIMITS)
        native_match = response == native
        if calls or not native_match:
            raise AssertionError(f"Hồi quy PDF kỹ thuật số: {case['id']}")
    expected_calls = {(side, page["page"], page["dpi"]) for side in SIDES for page in case[side]["pages"]
                      if page["source"] == "scan"}
    if {(call["side"], call["page"], call["dpi"]) for call in calls} != expected_calls:
        raise AssertionError(f"Trang qua OCR hoặc DPI sai: {case['id']}")
    return response, calls, native_match


def word_matches(reference, observed):
    ref_words = list(re.finditer(r"\S+", reference))
    got_words = list(re.finditer(r"\S+", observed))
    alignment = align([{"text": m[0]} for m in ref_words], [{"text": m[0]} for m in got_words])
    return ref_words, got_words, alignment


def locate(span, page_alignment):
    if span is None:
        return None, ""
    ref_words, got_words, alignment = page_alignment
    indexes = [i for i, match in enumerate(ref_words) if overlap(span, match.span())]
    mapped = alignment.between(indexes[0], indexes[-1] + 1)
    if not mapped:
        return None, ""
    words = [got_words[i] for i in mapped]
    text = normalize(" ".join(word[0] for word in words))
    # Đồng nhất dấu câu bao ngoài của cả đáp án và phần trích từ một câu.
    return [words[0].start(), words[-1].end()], strip_outer(text)


def strip_outer(text):
    return normalize(text).strip(".,;:!?()[]“”")


def overlap(a, b):
    return max(a[0], b[0]) < min(a[1], b[1])


def score_changes(case, pages, changes):
    links = {}
    for side, actual_pages in zip(SIDES, pages, strict=True):
        for expected, actual in zip(case[side]["pages"], actual_pages, strict=True):
            links[side, expected["page"]] = word_matches(expected["text"], actual["text"])
    annotated = []
    for edit in case["changes"]:
        page = edit["page"]
        located = {side: locate(edit[f"{side}_span"], links[side, page]) for side in SIDES}
        matched = []
        for i, change in enumerate(changes):
            if any(located[side][0] and loc["page_number"] == page
                   and overlap(located[side][0], (loc["start"], loc["end"]))
                   for side in SIDES for loc in change[f"{side}_locations"]):
                matched.append(i)
        faithful = all(located[side][1] == strip_outer(edit[side]) for side in SIDES)
        annotated.append({**edit, "matched": bool(matched) and faithful, "candidate_diff_rows": matched,
                          "actual_old": located["old"][1], "actual_new": located["new"][1]})
    return annotated


def evaluate(engine, path):
    answers = path / "answer.json"
    cases = []
    for case in json.loads(answers.read_bytes())["cases"]:
        (old, new, changes, approximated), calls, native_match = compare(path, case, engine)
        valid = all(call["status"] == "ok" and call["lines"] > 0 for call in calls)
        cases.append({"id": case["id"], "category": case["category"], "diff_approximated": approximated,
                      "valid_ocr": valid, "ocr_calls": calls, "native_match": native_match, "changes": changes,
                      "expected": score_changes(case, (old, new), changes)})
        print(f"{engine} / {case['id']}: {len(changes)} cụm diff", flush=True)

    same = [case for case in cases if case["category"] == "same"]
    digital = [case for case in cases if case["category"] == "dig"]
    edits = [edit for case in cases for edit in case["expected"]]
    coverage = {}
    for category in ("chg", "hyb", "dig"):
        selected = [edit for case in cases if case["category"] == category for edit in case["expected"]]
        coverage[category] = {"found": sum(edit["matched"] for edit in selected), "total": len(selected)}
    return {"engine": engine, "answer_sha256": hashlib.sha256(answers.read_bytes()).hexdigest(), "cases": cases,
            "summary": {"same_pairs": len(same), "same_zero_diff": sum(
                         case["valid_ocr"] and not case["changes"] for case in same),
                         "same_diff_rows": sum(len(case["changes"]) for case in same),
                         "expected_by_category": coverage, "expected_by_label": {
                             label: {"found": sum(edit["matched"] for edit in edits if edit["label"] == label),
                                     "total": sum(edit["label"] == label for edit in edits)}
                             for label in sorted({edit["label"] for edit in edits})},
                         "dig_native_match": sum(case["native_match"] for case in digital),
                         "dig_ocr_calls": sum(len(case["ocr_calls"]) for case in digital),
                         "ocr_statuses": dict(Counter(
                             call["status"] for case in cases for call in case["ocr_calls"])),
                         "ocr_blank_pages": sum(call["status"] == "ok" and call["lines"] == 0
                                                for case in cases for call in case["ocr_calls"])}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=ENGINES, nargs="+")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()
    names = args.engine
    if not names:
        names = json.loads((args.results / "holdout/selection.json").read_text(encoding="utf-8"))["engines"]
    for name in names:
        metadata = get_metadata(name, ENGINES[name])
        if metadata["status"] != "measured":
            parser.error(metadata["reason"])
        write_json(args.results / "pairs" / f"{name}.json", evaluate(name, args.data / "pairs"))


if __name__ == "__main__":
    main()
