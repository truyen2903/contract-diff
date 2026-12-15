"""Digital PDF visual scope: image pages are flagged for review; scanned (image-only) pages are not OCRed."""

from __future__ import annotations

import json
import zlib

from app.core import jobs
from app.extractors.pdf_scope import digital_image_pages, format_digital_image_pages_warning
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response

PAGE_W, PAGE_H = 595.0, 842.0
LINES = ["Article 1. Scope", "1. The supplier delivers the goods.", "Article 2. Price",
         "1. The price is 12,000,000 VND."]


def _build_pdf(pages: list[dict]) -> bytes:
    """pages: {"lines": [...], "image": bool} — text lines and/or one grey raster covering the top half."""
    objects: list[bytes | None] = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        ops, xobjects = [], ""
        if page.get("image"):
            w_px, h_px = 200, 140
            data = zlib.compress(bytes([170]) * (w_px * h_px), 6)
            objects.append(
                f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceGray "
                f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode() + data
                + b"\nendstream")
            xobjects = f"/XObject << /Im1 {len(objects)} 0 R >>"
            ops.append(f"q {PAGE_W:.0f} 0 0 {PAGE_H / 2:.0f} 0 {PAGE_H / 2:.0f} cm /Im1 Do Q")
        if page.get("lines"):
            ops.append("BT /F1 11 Tf 14 TL 60 300 Td")
            ops += [f"({line}) Tj" if i == 0 else f"T* ({line}) Tj" for i, line in enumerate(page["lines"])]
            ops.append("ET")
        content = " ".join(ops).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_no = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.0f} {PAGE_H:.0f}] "
                       f"/Resources << /Font << /F1 3 0 R >> {xobjects} >> /Contents {content_no} 0 R >>".encode())
        kids.append(len(objects))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def _compare(tmp_path, old_pages, new_pages) -> dict:
    old, new = tmp_path / "old.pdf", tmp_path / "new.pdf"
    old.write_bytes(_build_pdf(old_pages))
    new.write_bytes(_build_pdf(new_pages))
    result = jobs.compare_structured_pdf_files(str(old), str(new))
    StructuredComparisonResponse.model_validate(result)
    return json.loads(serialize_structured_response(result))


def test_warning_format_is_sorted_unique_and_omits_empty_sides():
    assert format_digital_image_pages_warning([3, 1, 1], []) == "DIGITAL_IMAGE_PAGES:old=1,3"
    assert format_digital_image_pages_warning([], [2]) == "DIGITAL_IMAGE_PAGES:new=2"
    assert format_digital_image_pages_warning([], []) is None


def test_only_pages_with_image_and_text_are_digital_image_pages():
    pages = [{"page_number": 1, "text": "abc", "has_images": True},
             {"page_number": 2, "text": "  \x00 ", "has_images": True},
             {"page_number": 3, "text": "abc", "has_images": False}]
    assert digital_image_pages(pages) == [1]


def test_digital_page_with_image_is_flagged_for_review(tmp_path):
    res = _compare(tmp_path, [{"lines": LINES, "image": True}], [{"lines": LINES}])
    assert "DIGITAL_IMAGE_PAGES:old=1" in res["warnings"]
    assert res["needs_review"] is True
    assert "ocr" not in res and "scan_ocr" not in res


def test_image_only_page_is_not_ocred_and_keeps_scanned_page_warning(tmp_path):
    res = _compare(tmp_path, [{"lines": LINES}, {"image": True}], [{"lines": LINES}, {"lines": LINES[:2]}])
    old_doc = res["old_document"]
    assert "EMPTY_OR_SCANNED_PAGE" in old_doc["page_warnings"][1]["warnings"]
    assert not any(key.startswith("ocr") for key in old_doc)
    assert not any("OCR" in warning for warning in res["warnings"])
