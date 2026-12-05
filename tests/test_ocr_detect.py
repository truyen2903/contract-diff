"""Tests for page OCR detection and PDF_TEXT verified=false schema contract."""

from __future__ import annotations

import zlib
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr import is_tesseract_available, process_pdf
from app.extractors.ocr.detect import is_garbled_digital_text


REQUIRES_TESSERACT = pytest.mark.skipif(
    not is_tesseract_available(),
    reason="tesseract binary not available",
)


def _assemble_pdf(objects: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        if not body.endswith(b"\n"):
            out.extend(b"\n")
        out.extend(b"endobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _load_font(size_px: int = 38):
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _make_text_strip_gray(lines: list[str], width_px: int = 1800, height_px: int = 420) -> np.ndarray:
    img = Image.new("L", (width_px, height_px), color=255)
    draw = ImageDraw.Draw(img)
    font = _load_font(40)
    y = 45
    for ln in lines:
        draw.text((60, y), ln, fill=10, font=font)
        y += 85
    return np.array(img, dtype=np.uint8)


def test_garbled_text_heuristics():
    assert not is_garbled_digital_text("Điều 1. Giá trị hợp đồng là 1.500.000.000 VNĐ (đã gồm thuế GTGT).")
    assert not is_garbled_digital_text("This Agreement enters into force on 15/08/2026.")
    assert is_garbled_digital_text("(cid:12)(cid:44)(cid:89) 1500000")
    assert is_garbled_digital_text("Điều 1: \ufffd\ufffd\ufffd\ufffd nội dung hợp đồng")
    assert is_garbled_digital_text("§iÒu 1: Céng hßa x· héi chñ nghÜa ViÖt Nam")
    assert is_garbled_digital_text("Hợp đồng\x00\x00\x00\x00giá trị")


def test_clean_digital_and_blank_pages_schema_and_zero_tesseract_calls(tmp_path, make_pdf):
    """Finding 4: PDF_TEXT words have single reading -> verified=False, conf=None, and emit NO warnings."""
    pdf_bytes = make_pdf(
        [
            "Article 1: Payment of 50,000 USD is due within 30 days without deduction.",
            "",
        ]
    )
    pdf_path = tmp_path / "digital_and_blank.pdf"
    pdf_path.write_bytes(pdf_bytes)

    res = process_pdf(str(pdf_path), tesseract_binary="/nonexistent/tesseract_should_not_run")
    doc_dict = res.to_dict()
    assert len(doc_dict["pages"]) == 2

    p1 = doc_dict["pages"][0]
    assert p1["source"] == "PDF_TEXT"
    assert "50,000 USD" in p1["text"]
    assert p1["warnings"] == []
    for ln in p1["lines"]:
        for w in ln["words"]:
            assert w["source"] == "PDF_TEXT"
            assert w["conf"] is None
            assert w["verified"] is False
            assert len(w["readings"]) == 1
    by_txt = {w["text"]: w for ln in p1["lines"] for w in ln["words"]}
    assert by_txt["50,000"]["critical"] == "money"
    assert by_txt["without"]["critical"] == "negation"
    assert by_txt["30"]["critical"] == "number"

    p2 = doc_dict["pages"][1]
    assert p2["source"] == "PDF_TEXT"
    assert p2["text"] == ""
    assert "EMPTY_RESULT" in p2["warnings"]


def test_digital_page_with_decorative_non_text_banner_stays_pdf_text(tmp_path):
    banner = np.full((120, 600), 245, dtype=np.uint8)
    compressed = zlib.compress(banner.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 600 /Height 120 "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    stream = (
        b"BT /F1 12 Tf 72 720 Td (Article 2: Clean digital contract clause with 15% cap.) Tj ET\n"
        b"q 450 0 0 90 72 100 cm /Im1 Do Q"
    )
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    pdf_bytes = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> /XObject << /Im1 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            img_obj,
            content_obj,
        ]
    )
    pdf_path = tmp_path / "digital_with_banner.pdf"
    pdf_path.write_bytes(pdf_bytes)

    res = process_pdf(str(pdf_path), tesseract_binary="/nonexistent/tesseract_should_not_run")
    assert res.pages[0].source == "PDF_TEXT"
    assert "15%" in res.pages[0].text


@REQUIRES_TESSERACT
def test_mixed_page_preserves_digital_words_and_ocrs_scanned_region(tmp_path):
    strip = _make_text_strip_gray(
        [
            "Phu luc gia: 3.200.000 VND",
            "Khong ap dung phat cham tra truoc 01/12/2026",
        ],
        width_px=1875,
        height_px=375,
    )
    compressed = zlib.compress(strip.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 1875 /Height 375 "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    stream = (
        b"BT /F1 13 Tf 72 740 Td (Article 1: Digital clause amount 99,000 USD agreed.) Tj ET\n"
        b"q 450 0 0 90 72 360 cm /Im1 Do Q"
    )
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    pdf_bytes = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> /XObject << /Im1 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            img_obj,
            content_obj,
        ]
    )
    pdf_path = tmp_path / "mixed_page.pdf"
    pdf_path.write_bytes(pdf_bytes)

    res = process_pdf(str(pdf_path))
    p_dict = res.to_dict()["pages"][0]
    assert p_dict["source"] == "OCR"
    assert "MIXED_PAGE_PARTIAL_OCR" in p_dict["warnings"]
    assert "99,000 USD" in p_dict["text"]
    assert "3.200.000" in p_dict["text"]

    by_word = {w["text"]: w for ln in p_dict["lines"] for w in ln["words"]}
    assert by_word["99,000"]["source"] == "PDF_TEXT"
    assert by_word["99,000"]["conf"] is None
    assert by_word["99,000"]["verified"] is False
    assert by_word["3.200.000"]["source"] == "OCR"
    assert by_word["3.200.000"]["conf"] is not None


@REQUIRES_TESSERACT
def test_garbled_hidden_text_layer_triggers_ocr_with_warning(tmp_path):
    strip = _make_text_strip_gray(["Dieu 5: Tong gia tri thanh toan 750.000 VND"], width_px=1875, height_px=260)
    compressed = zlib.compress(strip.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 1875 /Height 260 "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    stream = (
        b"BT 3 Tr /F1 12 Tf 72 600 Td ((cid:11)(cid:22)(cid:33)(cid:44) garbage) Tj ET\n"
        b"q 450 0 0 70 72 560 cm /Im1 Do Q"
    )
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    pdf_bytes = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> /XObject << /Im1 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            img_obj,
            content_obj,
        ]
    )
    pdf_path = tmp_path / "garbled_sandwich.pdf"
    pdf_path.write_bytes(pdf_bytes)

    res = process_pdf(str(pdf_path))
    page = res.pages[0]
    assert page.source == "OCR"
    assert "GARBLED_PDF_TEXT_REPLACED_BY_OCR" in page.warnings
    assert "750.000" in page.text
    assert "(cid:" not in page.text
