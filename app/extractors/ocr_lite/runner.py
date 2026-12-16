"""OCR runner process: find pages without a text layer, render them and OCR them.

Run as ``python -m app.extractors.ocr_lite.runner --pdf IN.pdf --out OUT.json``. The parent
(``app.extractors.ocr_lite.service``) runs it in its own process with a wall-clock limit, so a
stuck engine or a hostile page cannot hold the API process.

Output: ``{"pages": [OcrPage...], "page_count": N}``. Geometry of every line is given in PDF points
relative to the top-left corner of the CropBox, in the unrotated page frame (the frame pdfplumber
and pdf.js ``page.view`` use), so the comparison and the Bản gốc view need no extra transform.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time

from app.core.config import MAX_PDF_PAGES
from app.extractors.ocr_lite.limits import RenderLimit, isolate_runner, remaining, render_scale

TEXT_LAYER_MIN_CHARS = 20


def _page_needs_ocr(page) -> bool:
    import pypdfium2.raw as raw

    textpage = page.get_textpage()
    try:
        text = textpage.get_text_range()
    finally:
        textpage.close()
    if len("".join(text.split())) >= TEXT_LAYER_MIN_CHARS:
        return False
    for obj in page.get_objects(max_depth=4):
        if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
            return True
    return False


def _to_unrotated(box_pt, rotation, width, height):
    """Map a box from the displayed (rotated) frame to the unrotated CropBox frame, top-left origin."""
    (u0, v0, u1, v1) = box_pt
    corners = [(u0, v0), (u1, v1)]
    mapped = []
    for u, v in corners:
        if rotation == 90:
            mapped.append((v, height - u))
        elif rotation == 180:
            mapped.append((width - u, height - v))
        elif rotation == 270:
            mapped.append((width - v, u))
        else:
            mapped.append((u, v))
    xs = [p[0] for p in mapped]
    ys = [p[1] for p in mapped]
    return [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]


def wait_limit(seconds: float) -> str:
    """"quá N giây" with N rounded up; never "quá 0 giây" (sub-second limits read "quá giới hạn thời gian")."""
    import math

    if not math.isfinite(seconds) or seconds < 1:
        return "quá giới hạn thời gian"
    return f"quá {math.ceil(seconds)} giây"


def run(pdf_path: str, dpi: int, engine_name: str, page_timeout: float, max_pages: int,
        only_pages: set[int] | None = None, plan_path: str | None = None) -> dict:
    import pypdfium2 as pdfium

    from app.extractors.ocr_lite.engines import OcrEngineMissingError, get_engine

    from app.extractors.ocr_lite.verify import verifier, verify_lines

    engine = get_engine(engine_name)
    second_engine = verifier()
    pdf = pdfium.PdfDocument(pdf_path)
    pages_out = []
    try:
        page_count = len(pdf)
        if page_count > MAX_PDF_PAGES:
            raise ValueError("PDF page limit exceeded")
        # Pass 1: which pages need OCR. The plan is written before any page is recognized, so the parent
        # can still report every page that was not read when the whole run times out or crashes.
        planned = []
        indices = (range(page_count) if only_pages is None else
                   sorted(p - 1 for p in only_pages if 1 <= p <= page_count))
        for index in indices:
            page_number = index + 1
            page = pdf[index]
            try:
                if not _page_needs_ocr(page):
                    continue
                left, bottom, right, top = page.get_cropbox()
                planned.append({"page_number": page_number, "width": round(right - left, 3),
                                "height": round(top - bottom, 3), "rotation": page.get_rotation() % 360})
            finally:
                page.close()
        if plan_path:
            with open(plan_path + ".tmp", "w", encoding="utf-8") as handle:
                json.dump({"page_count": page_count, "pages": planned}, handle)
            os.replace(plan_path + ".tmp", plan_path)
        engine_missing = None
        for ocr_done, plan in enumerate(planned):
            page_number = plan["page_number"]
            width, height, rotation = plan["width"], plan["height"], plan["rotation"]
            entry = {
                "page_number": page_number, "engine": engine.name, "width": width,
                "height": height, "rotation": rotation, "lines": [], "mean_confidence": None,
            }
            if ocr_done >= max_pages:
                entry.update(status="failed",
                             message=f"Vượt giới hạn {max_pages} trang OCR, trang này chưa được nhận dạng")
                pages_out.append(entry)
                continue
            if engine_missing:
                entry.update(status="failed", message=engine_missing)
                pages_out.append(entry)
                continue
            page = pdf[page_number - 1]
            started = time.monotonic()
            deadline = started + page_timeout
            bitmap = image = None
            try:
                bitmap = page.render(scale=render_scale(page, dpi), grayscale=True, may_draw_forms=True)
                image = bitmap.to_pil()
                with tempfile.TemporaryDirectory(prefix="cdocr-") as tmp:
                    png = os.path.join(tmp, "page.png")
                    image.save(png)
                    raw_lines = engine.recognize(png, dpi, remaining(deadline))
                    checks = (verify_lines(image, raw_lines, second_engine, remaining(deadline), tmp)
                              if second_engine is not None else [{"verified": None, "second": None}] * len(raw_lines))
                    remaining(deadline)
            except RenderLimit:
                entry.update(status="failed", message="Kích thước trang vượt giới hạn ảnh OCR")
                pages_out.append(entry)
                continue
            except TimeoutError:
                entry.update(status="timeout", message=f"Hết thời gian nhận dạng chữ trang này ({wait_limit(page_timeout)})")
                pages_out.append(entry)
                continue
            except OcrEngineMissingError:
                # Same cause for every page: do not try the engine again.
                engine_missing = "Không tìm thấy Tesseract trên máy"
                entry.update(status="failed", message=engine_missing)
                pages_out.append(entry)
                continue
            except Exception as error:  # engine or renderer failure: report the page, keep the document
                entry.update(status="failed", message=f"OCR lỗi: {type(error).__name__}")
                pages_out.append(entry)
                continue
            finally:
                if image is not None:
                    image.close()
                if bitmap is not None:
                    bitmap.close()
                page.close()
            scale = 72.0 / dpi
            for number, (line, check) in enumerate(zip(raw_lines, checks), 1):
                x0, y0, x1, y1 = (v * scale for v in line["bbox"])
                item = {
                    "id": f"p{page_number}-l{number}",
                    "text": line["text"],
                    "bbox": _to_unrotated((x0, y0, x1, y1), rotation, width, height),
                    "confidence": line["confidence"],
                    "word_confidences": line.get("word_confidences", []),
                }
                if line.get("cell_boxes"):
                    item["cell_boxes"] = [
                        _to_unrotated(tuple(v * scale for v in box), rotation, width, height)
                        for box in line["cell_boxes"]
                    ]
                if line.get("_ocr_turn"):
                    item["ocr_turn"] = line["_ocr_turn"]
                if line.get("_word_boxes") and len(line["_word_boxes"]) == len(line["text"].split()):
                    item["word_boxes"] = [
                        _to_unrotated(tuple(v * scale for v in box), rotation, width, height)
                        for box in line["_word_boxes"]
                    ]
                if check["verified"] is not None:
                    item["verified"] = check["verified"]
                    if not check["verified"]:
                        item["second_reading"] = check["second"]
                if line.get("raw_text"):
                    item["raw_text"] = line["raw_text"]
                if line.get("disputed"):
                    item["disputed"] = True
                entry["lines"].append(item)
            confidences = [line["confidence"] for line in entry["lines"]]
            entry["mean_confidence"] = round(sum(confidences) / len(confidences), 4) if confidences else None
            entry["status"] = "ok" if entry["lines"] else "failed"
            if not entry["lines"]:
                entry["message"] = "Không nhận dạng được chữ nào trên trang"
            entry["seconds"] = round(time.monotonic() - started, 3)
            pages_out.append(entry)
    finally:
        pdf.close()
    return {"page_count": page_count, "pages": pages_out}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--engine", default=None)
    parser.add_argument("--page-timeout", type=float, default=60.0)
    parser.add_argument("--max-pages", type=int, default=30)
    parser.add_argument("--pages", default=None, help="comma-separated page numbers")
    parser.add_argument("--plan", default=None, help="write the pages that need OCR here before OCR starts")
    args = parser.parse_args(argv)
    only = {int(p) for p in args.pages.split(",")} if args.pages else None
    isolate_runner()
    result = run(args.pdf, args.dpi, args.engine, args.page_timeout, args.max_pages, only, args.plan)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
