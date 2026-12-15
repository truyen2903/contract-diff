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


def run(pdf_path: str, dpi: int, engine_name: str, page_timeout: float, max_pages: int,
        only_pages: set[int] | None = None) -> dict:
    import pypdfium2 as pdfium

    from app.extractors.ocr_lite.engines import get_engine

    from app.extractors.ocr_lite.verify import verifier, verify_lines

    engine = get_engine(engine_name)
    second_engine = verifier()
    pdf = pdfium.PdfDocument(pdf_path)
    pages_out = []
    try:
        page_count = len(pdf)
        ocr_done = 0
        for index in range(page_count):
            page_number = index + 1
            if only_pages is not None and page_number not in only_pages:
                continue
            page = pdf[index]
            try:
                if not _page_needs_ocr(page):
                    continue
                left, bottom, right, top = page.get_cropbox()
                width, height = right - left, top - bottom
                rotation = page.get_rotation() % 360
                entry = {
                    "page_number": page_number, "engine": engine.name, "width": round(width, 3),
                    "height": round(height, 3), "rotation": rotation, "lines": [], "mean_confidence": None,
                }
                if ocr_done >= max_pages:
                    entry.update(status="failed", message=f"Vượt giới hạn {max_pages} trang OCR mỗi tài liệu")
                    pages_out.append(entry)
                    continue
                ocr_done += 1
                started = time.monotonic()
                try:
                    bitmap = page.render(scale=dpi / 72.0, grayscale=True, may_draw_forms=True)
                    image = bitmap.to_pil()
                    with tempfile.TemporaryDirectory(prefix="cdocr-") as tmp:
                        png = os.path.join(tmp, "page.png")
                        image.save(png)
                        raw_lines = engine.recognize(png, dpi, page_timeout)
                        checks = (verify_lines(image, raw_lines, second_engine, page_timeout, tmp)
                                  if second_engine is not None else [{"verified": None, "second": None}] * len(raw_lines))
                except TimeoutError:
                    entry.update(status="timeout", message=f"OCR quá {int(page_timeout)} giây")
                    pages_out.append(entry)
                    continue
                except Exception as error:  # engine or renderer failure: report the page, keep the document
                    entry.update(status="failed", message=f"OCR lỗi: {type(error).__name__}")
                    pages_out.append(entry)
                    continue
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
                    if check["verified"] is not None:
                        item["verified"] = check["verified"]
                        if not check["verified"]:
                            item["second_reading"] = check["second"]
                    entry["lines"].append(item)
                confidences = [line["confidence"] for line in entry["lines"]]
                entry["mean_confidence"] = round(sum(confidences) / len(confidences), 4) if confidences else None
                entry["status"] = "ok" if entry["lines"] else "failed"
                if not entry["lines"]:
                    entry["message"] = "Không nhận dạng được chữ nào trên trang"
                entry["seconds"] = round(time.monotonic() - started, 3)
                pages_out.append(entry)
            finally:
                page.close()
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
    args = parser.parse_args(argv)
    only = {int(p) for p in args.pages.split(",")} if args.pages else None
    result = run(args.pdf, args.dpi, args.engine, args.page_timeout, args.max_pages, only)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
