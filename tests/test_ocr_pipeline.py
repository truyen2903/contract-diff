"""End-to-end tests for Adaptive OCR pipeline: salt-and-pepper, low-contrast noisy grain, timeout degradation, CLI JSON guarantee, and limits."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zlib

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr import (
    OCRInvalidPDFError,
    OCRLimits,
    OCRResourceLimitError,
    OCRTimeoutError,
    is_tesseract_available,
    process_pdf,
    process_pdf_to_json_file,
)
from app.extractors.ocr.engine import _build_attributed_page_warnings, deduplicate_lines_and_words
from app.extractors.ocr.geometry import bbox_iou
from app.extractors.ocr.models import OCRLine, OCRReading, OCRWord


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


def _build_scan_pdf(gray: np.ndarray, width_pt: float = 595.0, height_pt: float = 842.0) -> bytes:
    h_px, w_px = gray.shape[:2]
    compressed = zlib.compress(gray.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    cmd = f"q {width_pt:.2f} 0 0 {height_pt:.2f} 0 0 cm /Im1 Do Q".encode("ascii")
    content_obj = f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"\nendstream"
    return _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.0f} {height_pt:.0f}] "
                f"/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
            ).encode("ascii"),
            img_obj,
            content_obj,
        ]
    )


def _load_font(size_px: int = 40):
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


@REQUIRES_TESSERACT
def test_salt_and_pepper_noisy_scan_preserves_vietnamese_negations_and_numbers(tmp_path):
    w_px, h_px = 2480, 1500
    canvas = Image.new("L", (w_px, h_px), color=245)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(42)

    lines = [
        "ĐIỀU 3. THANH TOÁN VÀ PHẠT VI PHẠM",
        "1. Tổng giá trị hợp đồng là 1.850.000.000 VNĐ.",
        "2. Bên A không phải thanh toán nếu Bên B chưa bàn giao trước 25/11/2026.",
        "3. Mức phạt chậm tiến độ là 0,05% mỗi ngày nhưng không quá 8%.",
    ]
    y = 180
    for ln in lines:
        draw.text((160, y), ln, fill=18, font=font)
        y += 120

    noisy = np.array(canvas, dtype=np.uint8)
    rng = np.random.default_rng(20261205)
    u = rng.random(noisy.shape)
    noisy[u < 0.03] = 0
    noisy[(u >= 0.03) & (u < 0.06)] = 255

    pdf_path = tmp_path / "noisy_contract.pdf"
    pdf_path.write_bytes(_build_scan_pdf(noisy, 595.0, 360.0))

    res = process_pdf(str(pdf_path))
    page = res.pages[0]
    assert page.source == "OCR"
    text = page.text
    assert "1.850.000.000" in text
    assert "25/11/2026" in text
    assert "0,05%" in text
    assert "8%" in text
    lower_words = [w.text.strip(".,;:").casefold() for ln in page.lines for w in ln.words]
    assert lower_words.count("không") >= 2
    assert "chưa" in lower_words


@REQUIRES_TESSERACT
def test_low_contrast_grainy_noisy_page_completes_fast_without_psm6_hang(tmp_path):
    """Finding 1 prevention: low-contrast + heavy Gaussian grain must not explode blobs or hang psm 6."""
    w_px, h_px = 2480, 1800
    canvas = Image.new("L", (w_px, h_px), color=188)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(40)
    draw.text((180, 240), "Điều 4: Tạm ứng 350.000.000 VNĐ trong vòng 10 ngày.", fill=132, font=font)
    draw.text((180, 380), "Bên B không được tính lãi phạt vượt quá 9,5%/năm.", fill=132, font=font)

    rng = np.random.default_rng(99)
    grainy = np.clip(
        np.array(canvas, dtype=np.float32) + rng.normal(0.0, 14.0, (h_px, w_px)),
        0,
        255,
    ).astype(np.uint8)

    pdf_path = tmp_path / "low_contrast_grain.pdf"
    pdf_path.write_bytes(_build_scan_pdf(grainy, 595.0, 432.0))

    res = process_pdf(str(pdf_path))
    assert res.timing_s < 8.0
    assert "350.000.000" in res.pages[0].text
    assert "không" in res.pages[0].text.casefold()


@REQUIRES_TESSERACT
def test_primary_pass_timeout_degrades_to_cheap_settings_and_keeps_text(tmp_path, monkeypatch):
    """Finding 1 recovery: if primary 300/400-DPI pass times out, degrade to cheap 160-DPI pass, keep text, and emit warnings."""
    w_px, h_px = 2480, 1000
    canvas = Image.new("L", (w_px, h_px), color=255)
    ImageDraw.Draw(canvas).text(
        (160, 220),
        "Payment of 75,000 USD due before 30/11/2026 without penalty.",
        fill=10,
        font=_load_font(42),
    )
    pdf_path = tmp_path / "timeout_degrade.pdf"
    out_path = tmp_path / "timeout_degrade.json"
    pdf_path.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 240.0))

    from app.extractors.ocr import engine as engine_mod

    orig_run = engine_mod.run_tesseract_tsv

    def _timeout_on_full_res(gray_img, **kwargs):
        if kwargs.get("dpi", 300) >= 250:
            raise OCRTimeoutError("Simulated 12s psm6 timeout on high-DPI pass")
        return orig_run(gray_img, **kwargs)

    monkeypatch.setattr(engine_mod, "run_tesseract_tsv", _timeout_on_full_res)

    res = process_pdf_to_json_file(str(pdf_path), str(out_path))
    data = json.loads(out_path.read_text(encoding="utf-8"))
    p = data["pages"][0]
    assert "75,000" in p["text"]
    assert any("OCR_PASS_TIMEOUT_DEGRADED" in w for w in p["warnings"])
    assert any(w.startswith("OCR_UNVERIFIED line=") for w in p["warnings"])
    assert all(w["verified"] is False for ln in p["lines"] for w in ln["words"])


@REQUIRES_TESSERACT
def test_cli_json_schema_and_always_writes_valid_json_even_on_tight_timeout(tmp_path):
    w_px, h_px = 1654, 900
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(34)
    draw.text((120, 160), "Contract Amount: 95,000 USD due on 10/10/2026 (not refundable).", fill=12, font=font)

    pdf_path = tmp_path / "cli_input.pdf"
    out_path = tmp_path / "cli_out.json"
    pdf_path.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 324.0))

    custom_tmp = tmp_path / "isolated_tmp"
    custom_tmp.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(custom_tmp)
    env["TEMP"] = str(custom_tmp)
    env["TMP"] = str(custom_tmp)

    proc = subprocess.run(
        [sys.executable, "-m", "app.extractors.ocr", "--pdf", str(pdf_path), "--out", str(out_path)],
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
        shell=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert list(custom_tmp.iterdir()) == []

    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert set(data.keys()) == {"pages", "timing_s", "peak_rss_mb"}
    p = data["pages"][0]
    assert set(p.keys()) == {"page", "width", "height", "rotation", "source", "text", "lines", "warnings"}
    for ln in p["lines"]:
        assert set(ln.keys()) == {"text", "bbox", "words"}
        for w in ln["words"]:
            assert set(w.keys()) == {"text", "bbox", "conf", "source", "critical", "verified", "readings"}
            if w["verified"]:
                assert len({r["config"] for r in w["readings"]}) >= 2

    # Tight timeout via CLI MUST still exit 0 and write valid degraded JSON with bbox warning!
    out_tight = tmp_path / "cli_tight_timeout.json"
    proc_to = subprocess.run(
        [
            sys.executable, "-m", "app.extractors.ocr",
            "--pdf", str(pdf_path),
            "--out", str(out_tight),
            "--timeout", "0.001",
            "--page-timeout", "0.001",
        ],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
        shell=False,
        env=env,
    )
    assert proc_to.returncode == 0, proc_to.stderr
    data_to = json.loads(out_tight.read_text(encoding="utf-8"))
    assert len(data_to["pages"]) == 1
    assert any("TIMEOUT_DEGRADED" in w for w in data_to["pages"][0]["warnings"])
    assert any(w.startswith("OCR_UNVERIFIED bbox=") for w in data_to["pages"][0]["warnings"])


def test_resource_limits_page_cap_pixel_cap_and_invalid_pdf(tmp_path, make_pdf):
    many_pages = tmp_path / "five_pages.pdf"
    many_pages.write_bytes(make_pdf(["Page text content enough for digital."] * 5))
    with pytest.raises(OCRResourceLimitError):
        process_pdf(str(many_pages), limits=OCRLimits(max_pages=3))

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"NOT_A_VALID_PDF")
    with pytest.raises(OCRInvalidPDFError):
        process_pdf(str(bad_pdf))

    enc_pdf = tmp_path / "encrypted.pdf"
    enc_pdf.write_bytes(make_pdf(["Secret"], encryption="user_password"))
    with pytest.raises(OCRInvalidPDFError):
        process_pdf(str(enc_pdf))

    if is_tesseract_available():
        scan = np.full((1200, 900), 255, dtype=np.uint8)
        canvas = Image.fromarray(scan)
        ImageDraw.Draw(canvas).text((80, 120), "Clause 9: Total 500 USD", fill=10, font=_load_font(32))
        scan_pdf = tmp_path / "giant_banner.pdf"
        scan_pdf.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 842.0))

        clamped_res = process_pdf_to_json_file(
            str(scan_pdf),
            str(tmp_path / "clamped.json"),
            limits=OCRLimits(max_page_pixels=550_000),
        )
        assert "DPI_CLAMPED_BY_PIXEL_CAP" in clamped_res.pages[0].warnings


@REQUIRES_TESSERACT
def test_mixed_pdf_120dpi_noisy_shifted_contrast_scan_never_duplicates_lines_or_overlaps_words(tmp_path):
    """Reproduces Round-2 root bug: 2-page PDF (p1 digital, p2 120-DPI noisy shifted-contrast Vietnamese scan)
    must never emit duplicate lines or overlapping high-IoU words."""
    # Page 2: 120 DPI A4 scan (992 x 1403 px) with 8 Vietnamese lines (~365 chars), shifted contrast & noise
    w_pt, h_pt = 595.0, 842.0
    dpi_scan = 120
    w_px = int(round(w_pt * dpi_scan / 72.0))
    h_px = int(round(h_pt * dpi_scan / 72.0))

    canvas = Image.new("L", (w_px, h_px), color=218)  # shifted contrast (>205 mean luma -> triggers clahe_stretch!)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(17)  # ~10pt at 120 DPI

    vn_lines = [
        "ĐIỀU 6. ĐIỀU KHOẢN THANH TOÁN VÀ BẢO HÀNH",
        "1. Giá trị đợt 1 là 320.000.000 VNĐ thanh toán trong 15 ngày.",
        "2. Giá trị đợt 2 là 480.000.000 VNĐ trước ngày 20/12/2026.",
        "3. Bên B không được tự ý thay đổi chủng loại vật tư đã ký.",
        "4. Phạt chậm tiến độ là 0,05% mỗi ngày, tối đa không quá 8%.",
        "5. Thời hạn bảo hành kỹ thuật là 24 tháng kể từ ngày nghiệm thu.",
        "6. Bên A chưa phải thanh toán nếu hồ sơ quyết toán thiếu chữ ký.",
        "7. Mọi thông báo sửa đổi phải lập bằng văn bản có xác nhận.",
    ]
    ref_text = "\n".join(vn_lines)
    y = 90
    for ln in vn_lines:
        draw.text((65, y), ln, fill=108, font=font)  # shifted mid-gray ink (contrast_range ~ 110 < 145)
        y += 48

    rng = np.random.default_rng(20261206)
    noisy_f = np.array(canvas, dtype=np.float32) + rng.normal(0.0, 9.0, (h_px, w_px))
    # Shifted-contrast photocopy speckle (luma ~155-168, not pure black, so >=3.5% background pixels < dark_cut!)
    speck = rng.random((h_px, w_px)) < 0.055
    noisy_f[speck] = 158.0
    scan_arr = np.clip(noisy_f, 75, 238).astype(np.uint8)

    # Build 2-page PDF: Page 1 digital text, Page 2 120-DPI noisy shifted-contrast scan
    p1_stream = b"BT /F1 12 Tf 72 720 Td (Article 1: Clean digital page with 100,000 USD value.) Tj ET"
    p1_content = f"<< /Length {len(p1_stream)} >>\nstream\n".encode("ascii") + p1_stream + b"\nendstream"

    comp = zlib.compress(scan_arr.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(comp)} >>\nstream\n"
    ).encode("ascii") + comp + b"\nendstream"
    p2_cmd = f"q {w_pt:.2f} 0 0 {h_pt:.2f} 0 0 cm /Im1 Do Q".encode("ascii")
    p2_content = f"<< /Length {len(p2_cmd)} >>\nstream\n".encode("ascii") + p2_cmd + b"\nendstream"

    pdf_bytes = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            p1_content,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im1 7 0 R >> >> /Contents 8 0 R >>",
            img_obj,
            p2_content,
        ]
    )
    pdf_path = tmp_path / "mixed_120dpi_shifted.pdf"
    pdf_path.write_bytes(pdf_bytes)

    doc = process_pdf(str(pdf_path)).to_dict()
    assert doc["pages"][0]["source"] == "PDF_TEXT"
    p2 = doc["pages"][1]
    assert p2["source"] == "OCR"

    # Must NOT emit every line twice (~8 lines, ~360-430 chars, never ~730 chars / 16 lines!)
    assert len(p2["lines"]) <= 10, f"Duplicate lines emitted ({len(p2['lines'])} lines):\n{p2['text']}"
    assert len(p2["text"]) < int(len(ref_text) * 1.30), f"Fabricated duplicate text ({len(p2['text'])} vs {len(ref_text)}):\n{p2['text']}"
    assert p2["text"].count("320.000.000") == 1
    assert p2["text"].count("480.000.000") == 1
    assert "20/12/2026" in p2["text"]

    # Invariant: NO two emitted words on any page may overlap with high IoU (>= 0.30)!
    all_words = [w for ln in p2["lines"] for w in ln["words"]]
    for i in range(len(all_words)):
        for j in range(i + 1, len(all_words)):
            iou = bbox_iou(all_words[i]["bbox"], all_words[j]["bbox"])
            assert iou < 0.30, f"Overlapping duplicate words emitted (IoU={iou:.2f}): {all_words[i]} vs {all_words[j]}"


def test_deduplicate_conflicting_overlapping_words_keeps_one_unverified_with_all_readings_and_warning():
    """Overlapping conflicting candidates merge into a single unverified word preserving all readings + located warning."""
    w_pass1 = OCRWord(
        text="320.000.000",
        bbox=[120.0, 80.0, 195.0, 92.0],
        conf=93.0,
        source="OCR",
        critical="money",
        verified=True,
        readings=[
            OCRReading("320.000.000", 93.0, "cfg_a"),
            OCRReading("320.000.000", 92.0, "cfg_b"),
        ],
    )
    w_pass2_conflict = OCRWord(
        text="320.800.000",
        bbox=[121.0, 80.5, 194.5, 92.2],
        conf=89.0,
        source="OCR",
        critical="money",
        verified=True,
        readings=[OCRReading("320.800.000", 89.0, "cfg_rescue")],
    )
    lines_in = [
        OCRLine(text="320.000.000", bbox=[120.0, 80.0, 195.0, 92.0], words=[w_pass1]),
        OCRLine(text="320.800.000", bbox=[121.0, 80.5, 194.5, 92.2], words=[w_pass2_conflict]),
    ]
    deduped = deduplicate_lines_and_words(lines_in, None, 595.0, 842.0)
    assert len(deduped) == 1
    assert len(deduped[0].words) == 1
    kept = deduped[0].words[0]
    assert kept.verified is False
    assert {"320.000.000", "320.800.000"} <= {r.text for r in kept.readings}

    warns = _build_attributed_page_warnings(
        deduped, [], [], width_pt=595.0, height_pt=842.0, had_page_ink=True
    )
    assert any(
        w.startswith("OCR_UNVERIFIED line=1 word=1 overlapping_conflicting_candidates")
        for w in warns
    ), warns


@REQUIRES_TESSERACT
def test_blank_scanned_image_page_emits_empty_result_warning(tmp_path):
    white = np.full((1000, 700), 255, dtype=np.uint8)
    pdf_path = tmp_path / "blank_scan.pdf"
    pdf_path.write_bytes(_build_scan_pdf(white, 595.0, 842.0))

    res = process_pdf(str(pdf_path))
    p = res.pages[0]
    assert p.source == "OCR"
    assert p.text == ""
    assert "EMPTY_RESULT" in p.warnings


# ---------------------------------------------------------------------------------------------------------
# Regression tests for the review of e6eebb5 (findings 1-12). Each test reproduces the reviewer's probe.
# ---------------------------------------------------------------------------------------------------------

import re as _re
import subprocess as _subprocess

from app.extractors.ocr import critical as _critical_mod
from app.extractors.ocr import limits as _limits_mod
from app.extractors.ocr import pipeline as _pipeline_mod
from app.extractors.ocr import tesseract as _tess_mod
from app.extractors.ocr import verify as _verify_mod
from app.extractors.ocr.geometry import PageTransform
from app.extractors.ocr.limits import DeadlineTracker
from app.extractors.ocr.models import PreprocessPlan
from app.extractors.ocr.tables import DetectedTableGrid, strip_tables_on_page
from app.extractors.ocr.tesseract import TSVWord, tsv_words_to_ocr_lines

_BBOX_WARN_RE = _re.compile(r"OCR_UNVERIFIED bbox=\[([\d.]+),([\d.]+),([\d.]+),([\d.]+)\]")


def _gray_image_obj(gray: np.ndarray) -> bytes:
    h_px, w_px = gray.shape[:2]
    compressed = zlib.compress(gray.tobytes(), level=6)
    return (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"


def _page_pdf(stream: bytes, image_obj: bytes | None, page_extra: str = "") -> bytes:
    xobj = " /XObject << /Im1 5 0 R >>" if image_obj is not None else ""
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]{page_extra} "
            f"/Resources << /Font << /F1 4 0 R >>{xobj} >> /Contents 6 0 R >>"
        ).encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        image_obj if image_obj is not None else b"<< >>",
        content_obj,
    ]
    return _assemble_pdf(objs)


def _amount_image(text: str = "$98,765", w_px: int = 400, h_px: int = 130) -> np.ndarray:
    canvas = Image.new("L", (w_px, h_px), color=255)
    ImageDraw.Draw(canvas).text((22, 30), text, fill=0, font=_load_font(64))
    return np.array(canvas, dtype=np.uint8)


def _bbox_warnings(warnings: list[str]) -> list[list[float]]:
    out = []
    for w in warnings:
        m = _BBOX_WARN_RE.search(w)
        if m:
            out.append([float(v) for v in m.groups()])
    return out


def _overlaps(a: list[float], b: list[float]) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


# Finding 1a: a small (80 x 26 pt) pasted image with an amount on a digital page must be inspected by pixels.
@REQUIRES_TESSERACT
def test_small_embedded_amount_image_on_digital_page_is_not_dropped(tmp_path):
    stream = (
        b"BT /F1 13 Tf 72 760 Td (Article 7: Payment schedule for the services described below.) Tj ET\n"
        b"q 80 0 0 26 72 600 cm /Im1 Do Q"
    )
    pdf_path = tmp_path / "small_amount_image.pdf"
    pdf_path.write_bytes(_page_pdf(stream, _gray_image_obj(_amount_image())))

    page = process_pdf(str(pdf_path)).pages[0]
    img_box = [72.0, 842.0 - 626.0, 152.0, 842.0 - 600.0]
    ocr_words_in_img = [
        w for ln in page.lines for w in ln.words if w.source == "OCR" and _overlaps(w.bbox, img_box)
    ]
    located = [b for b in _bbox_warnings(page.warnings) if _overlaps(b, img_box)]
    assert ocr_words_in_img or located, (page.text, page.warnings)
    assert "Article" in page.text


# Finding 1b: an invisible text layer must never stand in for what the page visibly shows.
@REQUIRES_TESSERACT
def test_invisible_text_layer_over_image_is_not_trusted(tmp_path):
    stream = (
        b"BT /F1 13 Tf 72 760 Td (Article 8: The fee below is payable within thirty days.) Tj ET\n"
        b"q 200 0 0 65 72 560 cm /Im1 Do Q\n"
        b"BT 3 Tr /F1 20 Tf 80 585 Td (10,000 USD) Tj ET"
    )
    pdf_path = tmp_path / "invisible_layer.pdf"
    pdf_path.write_bytes(_page_pdf(stream, _gray_image_obj(_amount_image())))

    page = process_pdf(str(pdf_path)).pages[0]
    pdf_text_words = [w.text for ln in page.lines for w in ln.words if w.source == "PDF_TEXT"]
    assert "10,000" not in pdf_text_words
    assert "10,000" not in page.text
    assert any(w.startswith("INVISIBLE_PDF_TEXT_IGNORED") for w in page.warnings), page.warnings
    assert page.source == "OCR"
    assert "98" in page.text or _bbox_warnings(page.warnings), (page.text, page.warnings)


# Finding 2: table-rule stripping must not erase a minus sign or a digit '1' inside a ruled table.
def test_table_rule_stripping_preserves_minus_sign_and_digit_one():
    img = np.full((120, 400), 255, dtype=np.uint8)
    img[10:14, 10:390] = 0     # top rule
    img[100:104, 10:390] = 0   # bottom rule
    img[10:104, 10:14] = 0     # left rule
    img[10:104, 386:390] = 0   # right rule
    img[10:104, 200:204] = 0   # interior rule
    img[55:60, 40:100] = 0     # minus sign: 60 px long (> 22% and 45%?: 15% of width) horizontal stroke
    img[30:85, 130:136] = 0    # digit '1': 55 px tall vertical stroke (> 45% of the table height)
    glyph_mask = np.zeros_like(img, dtype=bool)
    glyph_mask[55:60, 40:100] = True
    glyph_mask[30:85, 130:136] = True

    tf = PageTransform(pdf_width=400.0, pdf_height=120.0, raw_width_px=400, raw_height_px=120)
    grid = DetectedTableGrid(table_bboxes_pdf=[[6.0, 6.0, 394.0, 108.0]], cell_bboxes_pdf=[])
    out = strip_tables_on_page(img, grid, tf)

    kept = int(np.count_nonzero(out[glyph_mask] < 128))
    assert kept == int(np.count_nonzero(glyph_mask)), kept
    # The real rules are still removed.
    assert int(np.count_nonzero(out[10:14, 20:380] < 128)) == 0


def _fake_verify_engine(monkeypatch, crop_words_fn):
    """Replace only the Tesseract subprocess and TSV mapping in verify; everything else runs for real."""
    monkeypatch.setattr(_verify_mod, "get_available_languages", lambda *a, **k: frozenset({"eng", "vie"}))
    monkeypatch.setattr(
        _verify_mod,
        "run_tesseract_tsv",
        lambda *a, **k: [TSVWord(1, 1, 1, 1, 0, 0, 1, 1, 95.0, "x")],
    )

    def _fake_lines(tsv, transform, config_tag, *, pdf_width, pdf_height, merge_horizontal_segments=True):
        words = [
            OCRWord(text=t, bbox=list(b), conf=95.0, source="OCR", readings=[OCRReading(t, 95.0, config_tag)])
            for t, b in crop_words_fn()
        ]
        return [OCRLine(text=" ".join(w.text for w in words), bbox=[0, 0, 1, 1], words=words)] if words else []

    monkeypatch.setattr(_verify_mod, "tsv_words_to_ocr_lines", _fake_lines)


def _run_verify(lines):
    raw = np.full((400, 600), 255, dtype=np.uint8)
    plan = PreprocessPlan(dpi=300, recipe="clean", contrast_mode="gentle_stretch", psm=6, lang="vie+eng")
    return _verify_mod.verify_page_words(
        lines,
        raw_gray_hi=raw,
        hi_dpi=300,
        pdf_width=600.0,
        pdf_height=400.0,
        primary_plan=plan,
        limits=OCRLimits(),
        deadline=DeadlineTracker(60.0, 60.0),
        binary="tesseract",
    )


def _cell_word(text: str, bbox: list[float], cell: tuple[float, float, float, float]) -> OCRWord:
    w = OCRWord(
        text=text, bbox=bbox, conf=95.0, source="OCR",
        readings=[OCRReading(text, 95.0, "dpi=300,prep=clean,psm=6,lang=vie+eng")],
    )
    w.in_table_cell = True
    w.table_cell_bbox = cell
    return w


# Finding 3: a verification crop that reads `500 USD` where the output only has `500` must flag the omission.
def test_verification_flags_cell_text_missing_from_output(monkeypatch):
    cell = (90.0, 40.0, 200.0, 70.0)
    w500 = _cell_word("500", [100.0, 50.0, 120.0, 62.0], cell)
    _fake_verify_engine(monkeypatch, lambda: [("500", (100.0, 50.0, 120.0, 62.0)), ("USD", (126.0, 50.0, 150.0, 62.0))])
    warns = _run_verify([OCRLine(text="500", bbox=list(w500.bbox), words=[w500])])

    assert w500.verified is False
    assert w500.text == "500"  # never rewritten
    assert "missing_from_output" in (w500.doubt_reason or "")
    boxes = _bbox_warnings(warns)
    assert any(_overlaps(b, [126.0, 50.0, 150.0, 62.0]) for b in boxes), warns


# Finding 4: one crop observation can support at most one printed position.
def test_one_crop_observation_cannot_verify_two_positions(monkeypatch):
    cell = (90.0, 40.0, 200.0, 70.0)
    a = _cell_word("7", [100.0, 50.0, 106.0, 62.0], cell)
    b = _cell_word("7", [107.0, 50.0, 113.0, 62.0], cell)
    _fake_verify_engine(monkeypatch, lambda: [("7", (103.0, 50.0, 110.0, 62.0))])
    _run_verify([OCRLine(text="7 7", bbox=[100.0, 50.0, 113.0, 62.0], words=[a, b])])

    assert not (a.verified and b.verified)
    crop_supported = [w for w in (a, b) if len(w.readings) > 1]
    assert len(crop_supported) == 1


# Finding 5a: two agreeing readings that both passed through a lossy (ink-deleting) step do not verify.
def test_audit_requires_a_reading_from_a_lossless_surface():
    w = OCRWord(
        text="$98,765", bbox=[100.0, 50.0, 150.0, 62.0], conf=96.0, source="OCR", critical="money",
        readings=[
            OCRReading("$98,765", 96.0, "dpi=400,prep=impulse_heavy+bg_divide,psm=6,lang=vie+eng"),
            OCRReading("$98,765", 95.0, "dpi=520,prep=impulse_heavy+clahe_stretch+sharpen,bin=otsu_2x,psm=7,lang=vie+eng"),
        ],
    )
    ok, reason = _verify_mod.audit_word_verification(w)
    assert ok is False and reason == "missing_lossless_surface_reading"


# Finding 5b: verification surfaces never delete ink (no inherited denoiser, no blob stabilisation).
def test_verification_surfaces_keep_small_marks_on_noisy_pages():
    rng = np.random.default_rng(7)
    img = np.full((900, 900), 255, dtype=np.uint8)
    ys = rng.integers(0, 900, 4000)
    xs = rng.integers(0, 900, 4000)
    img[ys, xs] = 0  # > 3000 isolated blobs triggers blob stabilisation
    img[450:453, 300:303] = 0  # small isolated 3x3 mark (a decimal point / sign fragment)
    plan = PreprocessPlan(dpi=400, recipe="impulse_heavy+bg_divide", denoise_mode="impulse_heavy",
                          contrast_mode="bg_divide", psm=6, lang="eng")
    hi_prep, raw_oriented, _tf, recipe = _verify_mod.build_verification_surfaces(img, 900.0, 900.0, plan, 400)
    assert "surface=lossless" in recipe
    assert np.array_equal(raw_oriented, img)
    assert int(hi_prep[451, 301]) < 128


# Finding 6: deduplication never deletes a distinct token emitted by the same recognition pass.
def test_dedup_keeps_overlapping_tokens_from_the_same_pass():
    cfg = "dpi=300,prep=clean,psm=6,lang=eng"
    ab = OCRWord(text="AB", bbox=[10.0, 10.0, 30.0, 20.0], conf=90.0, source="OCR", readings=[OCRReading("AB", 90.0, cfg)])
    b = OCRWord(text="B", bbox=[20.0, 10.0, 30.0, 20.0], conf=90.0, source="OCR", readings=[OCRReading("B", 90.0, cfg)])
    out = deduplicate_lines_and_words([OCRLine(text="AB B", bbox=[10.0, 10.0, 30.0, 20.0], words=[ab, b])], None, 100.0, 100.0)
    texts = [w.text for ln in out for w in ln.words]
    assert texts == ["AB", "B"]


# Finding 7: one slow page must not consume the deadline of the following pages.
def test_page_timeout_does_not_leak_into_next_page(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(_limits_mod.time, "monotonic", lambda: clock["t"])
    tracker = DeadlineTracker(total_timeout_s=100.0, page_timeout_s=1.0)
    tracker.start_page(1.0)
    clock["t"] += 1.5  # page 1 overruns its own 1 s budget
    with pytest.raises(OCRTimeoutError):
        tracker.check("page1")
    tracker.start_page(1.0)  # page 2 must start: document budget remains
    tracker.check("page2")
    clock["t"] += 0.5
    tracker.start_page(1.0)  # page 3 too
    assert tracker.remaining() > 0.0


# Finding 8: embedded image decoding must be bounded before PDFium is asked to render the page.
def test_embedded_image_above_decode_cap_is_never_rendered(tmp_path, monkeypatch):
    big = np.full((1500, 1500), 255, dtype=np.uint8)
    stream = b"q 300 0 0 300 72 300 cm /Im1 Do Q"
    pdf_path = tmp_path / "big_image.pdf"
    pdf_path.write_bytes(_page_pdf(stream, _gray_image_obj(big)))

    def _no_render(*a, **k):
        raise AssertionError("page with over-cap embedded image must not be rendered")

    monkeypatch.setattr(_pipeline_mod, "render_pdfium_page_gray", _no_render)
    monkeypatch.setattr(_pipeline_mod, "ocr_full_page", _no_render)
    monkeypatch.setattr(_pipeline_mod, "ocr_mixed_page", _no_render)
    page = process_pdf(str(pdf_path), limits=OCRLimits(max_image_pixels=1_000_000)).pages[0]
    assert "OCR_IMAGE_DECODE_CAP_DEGRADED" in page.warnings
    boxes = _bbox_warnings(page.warnings)
    assert any(abs(b[0] - 72.0) < 1.0 and abs(b[1] - (842.0 - 600.0)) < 1.0 for b in boxes), page.warnings


# Finding 9: split segments of a 180-degree-corrected row keep recognition reading order.
def test_180_degree_split_row_keeps_reading_order():
    tf = PageTransform(pdf_width=200.0, pdf_height=100.0, raw_width_px=800, raw_height_px=400, orient_deg=180)
    tsv = [
        TSVWord(1, 1, 1, 1, 100, 200, 60, 30, 95.0, "no"),
        TSVWord(2, 1, 1, 1, 300, 200, 150, 30, 95.0, "refund"),
    ]
    lines = tsv_words_to_ocr_lines(tsv, tf, "cfg", pdf_width=200.0, pdf_height=100.0, merge_horizontal_segments=True)
    assert [ln.text for ln in lines] == ["no refund"]
    # The final deduplicator's co-linear merge must preserve the same order.
    seg_a = OCRLine(text="no", bbox=list(lines[0].words[0].bbox), words=[lines[0].words[0]])
    seg_b = OCRLine(text="refund", bbox=list(lines[0].words[1].bbox), words=[lines[0].words[1]])
    seg_b.words[0].readings[0].config = "cfg_b"
    merged = deduplicate_lines_and_words([seg_a, seg_b], tf, 200.0, 100.0, allow_colinear_merge=True)
    assert [ln.text for ln in merged] == ["no refund"]


# Finding 10: page text of a digital page never contains content outside the CropBox.
def test_digital_text_outside_cropbox_does_not_leak_into_page_text(tmp_path):
    stream = (
        b"BT /F1 12 Tf 72 700 Td (Article 9: The visible clause stays inside the crop box area.) Tj ET\n"
        b"BT /F1 12 Tf 72 100 Td (Pay 999,999 USD.) Tj ET"
    )
    pdf_path = tmp_path / "cropbox_leak.pdf"
    pdf_path.write_bytes(_page_pdf(stream, None, page_extra=" /CropBox [0 400 595 842]"))

    page = process_pdf(str(pdf_path), tesseract_binary="/nonexistent/tesseract_should_not_run").pages[0]
    assert page.source == "PDF_TEXT"
    assert "Article 9" in page.text
    assert "999,999" not in page.text
    assert page.text == "\n".join(ln.text for ln in page.lines)
    assert any(w.startswith("PDF_TEXT_OUTSIDE_CROPBOX_EXCLUDED") for w in page.warnings), page.warnings


# Finding 11: negation before a hyphenated number stays critical; a bare decimal is not a corrupted percent.
def test_negation_before_number_and_decimal_96_suffix():
    words = [OCRWord(text=t, bbox=[i * 20.0, 0.0, i * 20.0 + 15.0, 10.0], conf=None, source="OCR")
             for i, t in enumerate(["No", "30-day", "extension", "applies"])]
    _critical_mod.classify_line_words(words)
    assert words[0].critical == "negation"

    dec = [OCRWord(text="8.1296", bbox=[0.0, 0.0, 30.0, 10.0], conf=None, source="OCR")]
    _critical_mod.classify_line_words(dec)
    assert dec[0].critical == "number"
    assert dec[0].doubt_reason is None


# Finding 12: every subprocess path honours the configured per-call budget.
def test_tesseract_call_budget_includes_language_probe(monkeypatch):
    seen: list[float] = []

    def _fake_run(cmd, **kwargs):
        seen.append(float(kwargs.get("timeout")))
        if "--list-langs" in cmd:
            return _subprocess.CompletedProcess(cmd, 0, stdout="List of available languages\neng\n", stderr="")
        header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        return _subprocess.CompletedProcess(cmd, 0, stdout=header.encode(), stderr=b"")

    monkeypatch.setattr(_tess_mod.subprocess, "run", _fake_run)
    monkeypatch.setattr(_tess_mod, "_LANG_CACHE", {})
    _tess_mod.run_tesseract_tsv(np.full((40, 40), 255, dtype=np.uint8), lang="eng", timeout_s=0.2)
    assert seen and max(seen) <= 0.2 + 1e-9, seen


@REQUIRES_TESSERACT
def test_engine_paths_never_exceed_configured_call_timeout(tmp_path, monkeypatch):
    from app.extractors.ocr import engine as _engine_mod

    canvas = Image.new("L", (1240, 500), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(40)
    draw.text((80, 80), "Total amount 1.250.000 VND", fill=0, font=font)
    xs, ys = [80, 600, 1160], [220, 320, 420]
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill=0, width=4)
    for x in xs:
        draw.line([(x, ys[0]), (x, ys[-1])], fill=0, width=4)
    draw.text((110, 245), "Fee", fill=0, font=font)
    draw.text((630, 245), "500 USD", fill=0, font=font)
    pdf_path = tmp_path / "budget.pdf"
    pdf_path.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 240.0))

    seen: list[float] = []
    real_tsv = _engine_mod.run_tesseract_tsv
    calls = {"n": 0}

    def _record(img, **kw):
        seen.append(float(kw["timeout_s"]))
        calls["n"] += 1
        if calls["n"] == 1:
            raise OCRTimeoutError("forced primary timeout")
        return real_tsv(img, **{**kw, "timeout_s": 10.0})

    def _record_osd(img, **kw):
        seen.append(float(kw["timeout_s"]))
        return 0, 0.0

    monkeypatch.setattr(_engine_mod, "run_tesseract_tsv", _record)
    monkeypatch.setattr(_engine_mod, "run_tesseract_osd_orientation", _record_osd)
    process_pdf(str(pdf_path), limits=OCRLimits(tesseract_timeout_s=0.2))
    assert seen and max(seen) <= 0.2 + 1e-9, seen


# ---------------------------------------------------------------------------------------------------------
# Failing-first regression tests for the review of 0b4b804 (findings 1-10).
# ---------------------------------------------------------------------------------------------------------


def test_r2_f1a_image_cap_under_digital_heading_does_not_crash_and_emits_located_warning(tmp_path, monkeypatch):
    big = np.full((1500, 1500), 200, dtype=np.uint8)
    stream = (
        b"BT /F1 13 Tf 72 760 Td (Article 1: Payment schedule for services rendered under this agreement.) Tj ET\n"
        b"q 300 0 0 200 72 300 cm /Im1 Do Q"
    )
    pdf_path = tmp_path / "mixed_over_cap.pdf"
    pdf_path.write_bytes(_page_pdf(stream, _gray_image_obj(big)))

    def _no_render(*a, **k):
        raise AssertionError("page with over-cap embedded image must not be rendered")

    monkeypatch.setattr(_pipeline_mod, "render_pdfium_page_gray", _no_render)
    page = process_pdf(str(pdf_path), limits=OCRLimits(max_image_pixels=1_000_000)).pages[0]
    assert "Article 1" in page.text
    assert "OCR_IMAGE_DECODE_CAP_DEGRADED" in page.warnings
    assert any(_overlaps(b, [72.0, 842.0 - 500.0, 372.0, 842.0 - 300.0]) for b in _bbox_warnings(page.warnings))


def test_r2_f1b_smask_image_pixels_counted_before_pdfium_render(tmp_path, monkeypatch):
    base_px = zlib.compress(np.full((4, 4), 120, dtype=np.uint8).tobytes(), level=6)
    smask_px = zlib.compress(np.full((40, 40), 200, dtype=np.uint8).tobytes(), level=6)
    im_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /SMask 6 0 R /Filter /FlateDecode /Length {len(base_px)} >>\nstream\n"
    ).encode("ascii") + base_px + b"\nendstream"
    sm_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 40 /Height 40 /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(smask_px)} >>\nstream\n"
    ).encode("ascii") + sm_obj_tail(smask_px) if False else (
        f"<< /Type /XObject /Subtype /Image /Width 40 /Height 40 /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(smask_px)} >>\nstream\n"
    ).encode("ascii") + smask_px + b"\nendstream"
    stream = b"q 120 0 0 80 72 400 cm /Im1 Do Q"
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    pdf_bytes = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
            content_obj,
            im_obj,
            sm_obj,
        ]
    )
    pdf_path = tmp_path / "smask_cap.pdf"
    pdf_path.write_bytes(pdf_bytes)

    def _no_render(*a, **k):
        raise AssertionError("4x4 image with 40x40 SMask must not reach PDFium render under 20-px cap")

    monkeypatch.setattr(_pipeline_mod, "render_pdfium_page_gray", _no_render)
    monkeypatch.setattr(_pipeline_mod, "ocr_full_page", _no_render)
    page = process_pdf(str(pdf_path), limits=OCRLimits(max_image_pixels=20)).pages[0]
    assert "OCR_IMAGE_DECODE_CAP_DEGRADED" in page.warnings
    assert any(_overlaps(b, [72.0, 842.0 - 480.0, 192.0, 842.0 - 400.0]) for b in _bbox_warnings(page.warnings))


def test_r2_f1c_pdfium_render_is_bounded_by_deadline(tmp_path, monkeypatch):
    import time as _time
    from app.extractors.ocr import render as _render_mod

    pdf_path = tmp_path / "render_deadline.pdf"
    pdf_path.write_bytes(_build_scan_pdf(np.full((200, 200), 255, dtype=np.uint8), 595.0, 842.0))
    doc = _render_mod.open_pdfium_document(str(pdf_path))
    try:
        with pytest.raises(OCRTimeoutError):
            _render_mod.render_pdfium_page_gray(doc, 0, target_dpi=150, timeout_s=0.0)

        # Simulate a synchronous PDFium C++ decode hanging for 10s inside the render worker subprocess:
        # must be killed at ~0.12s and raise OCRTimeoutError rather than blocking for 10s!
        hung_client = _render_mod._RenderWorkerClient()
        monkeypatch.setattr(
            hung_client,
            "_ensure_started",
            lambda: _subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                stdin=_subprocess.PIPE,
                stdout=_subprocess.PIPE,
                stderr=_subprocess.DEVNULL,
                shell=False,
            ),
        )
        t0 = _time.monotonic()
        with pytest.raises(OCRTimeoutError):
            hung_client.render(str(pdf_path), 0, 150, 5_000_000, 595.0, 842.0, timeout_s=0.12)
        elapsed = _time.monotonic() - t0
        assert elapsed < 1.5, f"Hung PDFium render worker was not killed on deadline ({elapsed:.2f}s)"
        hung_client.kill()
    finally:
        _render_mod.unregister_pdfium_document(doc)
        doc.close()


@REQUIRES_TESSERACT
def test_r2_f2_small_scanned_amount_under_short_heading_and_touching_digital_label(tmp_path):
    # Case A: Short heading ("Invoice 7" -> < 20 visible chars) + 80 x 26 pt scanned "$76,432"
    stream_short = (
        b"BT /F1 13 Tf 72 760 Td (Invoice 7) Tj ET\n"
        b"q 80 0 0 26 72 600 cm /Im1 Do Q"
    )
    p_short = tmp_path / "short_heading_small_img.pdf"
    p_short.write_bytes(_page_pdf(stream_short, _gray_image_obj(_amount_image("$76,432"))))
    pg_a = process_pdf(str(p_short)).pages[0]
    img_box_a = [72.0, 842.0 - 626.0, 152.0, 842.0 - 600.0]
    ocr_in_a = [w for ln in pg_a.lines for w in ln.words if w.source == "OCR" and _overlaps(w.bbox, img_box_a)]
    warn_in_a = [b for b in _bbox_warnings(pg_a.warnings) if _overlaps(b, img_box_a)]
    assert ocr_in_a or warn_in_a, (pg_a.text, pg_a.warnings)
    assert "76,432" in pg_a.text, pg_a.text

    # Case B: Long heading + digital "Tax" label overlapping left edge of image, "$76,432" unobstructed on right
    wide_canvas = Image.new("L", (520, 130), color=255)
    ImageDraw.Draw(wide_canvas).text((165, 30), "$76,432", fill=0, font=_load_font(62))
    stream_overlap = (
        b"BT /F1 13 Tf 72 760 Td (Article 7: Payment schedule for the services described below.) Tj ET\n"
        b"q 104 0 0 26 72 600 cm /Im1 Do Q\n"
        b"BT /F1 12 Tf 74 608 Td (Tax) Tj ET"
    )
    p_ov = tmp_path / "label_overlap_small_img.pdf"
    p_ov.write_bytes(_page_pdf(stream_overlap, _gray_image_obj(np.array(wide_canvas, dtype=np.uint8))))
    pg_b = process_pdf(str(p_ov)).pages[0]
    img_box_b = [100.0, 842.0 - 626.0, 176.0, 842.0 - 600.0]
    ocr_in_b = [w for ln in pg_b.lines for w in ln.words if w.source == "OCR" and _overlaps(w.bbox, img_box_b)]
    warn_in_b = [b for b in _bbox_warnings(pg_b.warnings) if _overlaps(b, img_box_b)]
    assert ocr_in_b or warn_in_b, (pg_b.text, pg_b.warnings)
    assert "76,432" in pg_b.text, pg_b.text


def test_r2_f3_form_xobject_invisible_text_visible_overlap_and_partial_cropbox_cut(tmp_path):
    # Case A: Translated Form XObject containing invisible `3 Tr (10,000 USD)` must not leak and must emit located warning
    fm_stream = b"BT 3 Tr /F1 14 Tf 10 15 Td (10,000 USD) Tj ET"
    fm_obj = (
        f"<< /Type /XObject /Subtype /Form /BBox [0 0 220 50] "
        f"/Resources << /Font << /F1 4 0 R >> >> /Length {len(fm_stream)} >>\nstream\n"
    ).encode("ascii") + fm_stream + b"\nendstream"
    p_stream = (
        b"BT /F1 12 Tf 72 720 Td (Visible contract clause stays clean.) Tj ET\n"
        b"q 1 0 0 1 120 500 cm /Fm1 Do Q"
    )
    p_content = f"<< /Length {len(p_stream)} >>\nstream\n".encode("ascii") + p_stream + b"\nendstream"
    pdf_a = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> /XObject << /Fm1 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            fm_obj,
            p_content,
        ]
    )
    path_a = tmp_path / "form_invisible.pdf"
    path_a.write_bytes(pdf_a)
    pg_a = process_pdf(str(path_a), tesseract_binary="/nonexistent/tesseract_should_not_run").pages[0]
    assert "10,000" not in pg_a.text
    assert "Visible contract clause" in pg_a.text
    assert _bbox_warnings(pg_a.warnings), pg_a.warnings

    # Case B: Invisible object directly over a visible 5-word heading must NEVER delete the visible words
    ov_stream = (
        b"BT /F1 14 Tf 72 700 Td (Five visible words stay intact) Tj ET\n"
        b"BT 3 Tr /F1 18 Tf 70 698 Td (HIDDEN OVERLAY COVERING ALL FIVE) Tj ET"
    )
    path_b = tmp_path / "invisible_over_visible.pdf"
    path_b.write_bytes(_page_pdf(ov_stream, None))
    pg_b = process_pdf(str(path_b), tesseract_binary="/nonexistent/tesseract_should_not_run").pages[0]
    for expected_word in ("Five", "visible", "words", "stay", "intact"):
        assert expected_word in pg_b.text, pg_b.text
    assert "HIDDEN" not in pg_b.text

    # Case C: CropBox cutting partway through `USD987654321` must exclude off-box glyphs and emit a located warning
    cut_stream = (
        b"BT /F1 12 Tf 120 760 Td (Article 3: Governing law and jurisdiction.) Tj ET\n"
        b"BT /F1 14 Tf 60 700 Td (USD987654321) Tj ET"
    )
    path_c = tmp_path / "cropbox_partial_cut.pdf"
    path_c.write_bytes(_page_pdf(cut_stream, None, page_extra=" /CropBox [84 0 595 842]"))
    pg_c = process_pdf(str(path_c), tesseract_binary="/nonexistent/tesseract_should_not_run").pages[0]
    assert "USD987654321" not in pg_c.text
    assert _bbox_warnings(pg_c.warnings), pg_c.warnings


def test_r2_f4_minus_near_crop_edge_and_faint_minus_otsu_never_certifies_unsigned():
    from app.extractors.ocr.tables import strip_crop_border_rules

    # Part A: Minus sign near crop edge (`x=2..42`, 200 dark px: 40x5) must NOT lose dark pixels during rule removal
    crop = np.full((60, 80), 255, dtype=np.uint8)
    crop[28:33, 2:42] = 0   # 40 x 5 = 200 dark pixels starting at x=2 (<= 4), > 45% of width 80!
    crop[18:44, 50:56] = 0  # adjacent digit stroke
    cleaned = strip_crop_border_rules(crop)
    kept_minus_px = int(np.count_nonzero(cleaned[28:33, 2:42] < 128))
    assert kept_minus_px == 200, f"Minus near crop edge lost {200 - kept_minus_px}/200 pixels"

    # Part B: Faint minus turned white by Otsu crop + fake surface=lossless must NEVER certify unsigned `500`
    raw = np.full((120, 240), 255, dtype=np.uint8)
    raw[56:60, 40:62] = 198  # faint minus sign (Otsu threshold between 10 and 255 is ~132 -> turns 198 into 255!)
    raw[42:72, 68:140] = 10  # dark digits region
    tf = PageTransform(pdf_width=240.0, pdf_height=120.0, raw_width_px=240, raw_height_px=120)
    plan = PreprocessPlan(dpi=300, recipe="clean", denoise_mode="impulse", contrast_mode="gentle_stretch", psm=6, lang="vie+eng")
    hi_prep, _raw_or, hi_tf, alt_recipe = _verify_mod.build_verification_surfaces(raw, 240.0, 120.0, plan, 300)
    prep_crop = _verify_mod._prepare_crop_from_prep(
        hi_prep, hi_tf, [35.0, 38.0, 148.0, 76.0],
        pad_src_px=2, border_px=0, min_height_px=40, max_crop_pixels=500_000,
        strip_rules=True, binarize_mode="otsu_2x",
    )
    assert prep_crop is not None
    # Even when Pass 1 (denoised/stripped) and Pass 2 (otsu_2x) both read "500" and Pass 3 produces no match,
    # Pass 2 used lossy Otsu + rule stripping so it CANNOT supply `surface=lossless` to certify "500"!
    w500 = OCRWord(
        text="500", bbox=[68.0, 42.0, 140.0, 72.0], conf=95.0, source="OCR", critical="number",
        readings=[
            OCRReading("500", 95.0, plan.config_tag()),
            OCRReading("500", 95.0, f"dpi=400,prep={alt_recipe},bin=otsu_2x,psm=7,lang=vie+eng"),
        ],
    )
    ok, _reason = _verify_mod.audit_word_verification(w500)
    assert ok is False


def test_r2_f5_partially_read_cell_flags_standalone_symbol_and_second_line_currency(monkeypatch):
    cell = (80.0, 40.0, 200.0, 82.0)

    # Subcase A: standalone '$' symbol next to '500'
    w_a = _cell_word("500", [102.0, 44.0, 128.0, 56.0], cell)
    _fake_verify_engine(monkeypatch, lambda: [("$", (88.0, 44.0, 97.0, 56.0)), ("500", (102.0, 44.0, 128.0, 56.0))])
    warns_a = _run_verify([OCRLine(text="500", bbox=list(w_a.bbox), words=[w_a])])
    assert w_a.verified is False
    assert _bbox_warnings(warns_a), warns_a

    # Subcase B: 'USD' on a second line inside the same cell (zero vertical overlap with row 1)
    w_b = _cell_word("500", [102.0, 44.0, 128.0, 56.0], cell)
    _fake_verify_engine(monkeypatch, lambda: [("500", (102.0, 44.0, 128.0, 56.0)), ("USD", (102.0, 64.0, 134.0, 76.0))])
    warns_b = _run_verify([OCRLine(text="500", bbox=list(w_b.bbox), words=[w_b])])
    assert w_b.verified is False
    assert _bbox_warnings(warns_b), warns_b


def test_r2_f6_overlapping_adjacent_cell_jobs_cannot_both_verify_from_same_glyph(monkeypatch):
    cell1 = (90.0, 40.0, 108.0, 70.0)
    cell2 = (106.0, 40.0, 126.0, 70.0)
    a = _cell_word("7", [100.0, 50.0, 106.0, 62.0], cell1)
    b = _cell_word("7", [108.0, 50.0, 114.0, 62.0], cell2)
    _fake_verify_engine(monkeypatch, lambda: [("7", (104.0, 50.0, 110.0, 62.0))])
    warns = _run_verify([OCRLine(text="7 7", bbox=[100.0, 50.0, 114.0, 62.0], words=[a, b])])

    assert not (a.verified and b.verified), "Both adjacent cell targets became verified from the same glyph!"
    page_warns = _build_attributed_page_warnings(
        [OCRLine(text="7 7", bbox=[100.0, 50.0, 114.0, 62.0], words=[a, b])],
        warns, [], width_pt=600.0, height_pt=400.0, had_page_ink=True,
    )
    assert page_warns, (a, b)


def test_r2_f7_dedup_collapses_identical_same_pass_tokens_with_doubt():
    cfg = "dpi=300,prep=clean,psm=6,lang=eng"
    w1 = OCRWord(text="17", bbox=[10.0, 10.0, 30.0, 20.0], conf=92.0, source="OCR", critical="number",
                 readings=[OCRReading("17", 92.0, cfg)])
    w2 = OCRWord(text="17", bbox=[10.0, 10.0, 30.0, 20.0], conf=92.0, source="OCR", critical="number",
                 readings=[OCRReading("17", 92.0, cfg)])
    out = deduplicate_lines_and_words([OCRLine(text="17 17", bbox=[10.0, 10.0, 30.0, 20.0], words=[w1, w2])], None, 100.0, 100.0)
    emitted = [w for ln in out for w in ln.words]
    assert [w.text for w in emitted] == ["17"]
    assert emitted[0].doubt_reason is not None


def test_r2_f8_mixed_page_assembler_preserves_180_degree_ocr_row_order(monkeypatch):
    from app.extractors.ocr import engine as _engine_mod

    tf_180 = PageTransform(pdf_width=200.0, pdf_height=200.0, raw_width_px=800, raw_height_px=800, orient_deg=180)
    tsv = [
        TSVWord(1, 1, 1, 1, 100, 200, 60, 30, 95.0, "no"),
        TSVWord(2, 1, 1, 1, 300, 200, 150, 30, 95.0, "refund"),
    ]
    ocr_segs = tsv_words_to_ocr_lines(tsv, tf_180, "dpi=300,prep=clean,psm=6,lang=eng,orient=180", pdf_width=200.0, pdf_height=200.0, merge_horizontal_segments=False)
    ocr_segs[1].words[0].readings[0].config = "dpi=300,prep=table_cell_rescue,psm=7,lang=eng,orient=180"

    monkeypatch.setattr(_engine_mod, "_run_adaptive_recognition", lambda *a, **k: (ocr_segs, [], [], True))
    dig_w1 = OCRWord(text="Clause", bbox=[20.0, 20.0, 60.0, 32.0], conf=None, source="PDF_TEXT",
                     readings=[OCRReading("Clause", None, "pdf_text")])
    dig_w2 = OCRWord(text="1:", bbox=[65.0, 20.0, 80.0, 32.0], conf=None, source="PDF_TEXT",
                     readings=[OCRReading("1:", None, "pdf_text")])
    dig_ln = OCRLine(text="Clause 1:", bbox=[20.0, 20.0, 80.0, 32.0], words=[dig_w1, dig_w2])

    pg = _engine_mod.ocr_mixed_page(
        None, 0,
        page_number=1, width_pt=200.0, height_pt=200.0, rotation=0,
        digital_raw_text="Clause 1:", digital_lines=[dig_ln],
        limits=OCRLimits(), deadline=DeadlineTracker(30.0, 30.0),
    )
    assert "no refund" in pg.text, pg.text
    assert "refund no" not in pg.text, pg.text


def test_r2_f9_standalone_no_period_is_negation_and_hourly_rate_decimal_not_percent():
    no_ans = [OCRWord(text="No.", bbox=[0.0, 0.0, 20.0, 10.0], conf=90.0, source="OCR")]
    _critical_mod.classify_line_words(no_ans)
    assert no_ans[0].critical == "negation"

    rate_line = [
        OCRWord(text=t, bbox=[i * 30.0, 0.0, i * 30.0 + 24.0, 10.0], conf=95.0, source="OCR")
        for i, t in enumerate(["hourly", "rate", "8.1296", "USD"])
    ]
    _critical_mod.classify_line_words(rate_line)
    assert rate_line[2].critical == "money"
    assert rate_line[2].doubt_reason is None

    rate_bare = [
        OCRWord(text=t, bbox=[i * 30.0, 0.0, i * 30.0 + 24.0, 10.0], conf=95.0, source="OCR")
        for i, t in enumerate(["hourly", "rate", "8.1296"])
    ]
    _critical_mod.classify_line_words(rate_bare)
    assert rate_bare[2].critical == "number"
    assert rate_bare[2].doubt_reason is None


def test_r2_f10_sub_50ms_call_cap_and_osd_budget_includes_png_encoding(monkeypatch):
    # Part A: 10 ms limit must stay <= 10 ms (never inflated to 50 ms)
    tracker = DeadlineTracker(total_timeout_s=10.0, page_timeout_s=10.0)
    tracker.start_page(10.0)
    lim = OCRLimits(tesseract_timeout_s=0.01)
    assert lim.call_timeout(tracker) <= 0.01 + 1e-9

    # Part B: Controlled-clock OSD probe with 200 ms budget where lang check = 30 ms and PNG encode = 140 ms
    clock = {"t": 100.0}
    monkeypatch.setattr(_tess_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(_tess_mod, "_LANG_CACHE", {})
    osd_timeouts: list[float] = []

    def _fake_encode(gray):
        clock["t"] += 0.140
        return b"PNG"

    def _fake_run(cmd, **kw):
        to = float(kw["timeout"])
        if "--list-langs" in cmd:
            clock["t"] += 0.030
            return _subprocess.CompletedProcess(cmd, 0, stdout="List of available languages\neng\nosd\n", stderr="")
        osd_timeouts.append(to)
        return _subprocess.CompletedProcess(cmd, 0, stdout=b"Rotate: 0\nOrientation confidence: 5.0\n", stderr=b"")

    monkeypatch.setattr(_tess_mod, "encode_png_bytes", _fake_encode)
    monkeypatch.setattr(_tess_mod.subprocess, "run", _fake_run)
    _tess_mod.run_tesseract_osd_orientation(np.full((40, 40), 255, dtype=np.uint8), timeout_s=0.200)
    assert osd_timeouts and osd_timeouts[0] <= 0.030 + 1e-6, osd_timeouts


# ---------------------------------------------------------------------------------------------------------
# Failing-first regression tests for the third independent review of 9f8e782 (findings 1-8 & Directives A-E).
# ---------------------------------------------------------------------------------------------------------


@REQUIRES_TESSERACT
def test_r3_f1_atomic_file_replacement_never_returns_stale_document_content(tmp_path):
    from app.extractors.ocr import render as _render_mod

    img1 = Image.new("L", (1200, 320), color=255)
    ImageDraw.Draw(img1).text((80, 90), "Amount 12345", fill=0, font=_load_font(48))
    img2 = Image.new("L", (1200, 320), color=255)
    ImageDraw.Draw(img2).text((80, 90), "Amount 98765", fill=0, font=_load_font(48))

    target_pdf = tmp_path / "atomic_swap.pdf"
    replacement_pdf = tmp_path / "atomic_swap_next.pdf"
    target_pdf.write_bytes(_build_scan_pdf(np.array(img1, dtype=np.uint8), 595.0, 160.0))
    replacement_pdf.write_bytes(_build_scan_pdf(np.array(img2, dtype=np.uint8), 595.0, 160.0))

    res1 = process_pdf(str(target_pdf))
    assert "12345" in res1.pages[0].text, res1.pages[0].text

    os.replace(str(replacement_pdf), str(target_pdf))
    res2 = process_pdf(str(target_pdf))
    assert "98765" in res2.pages[0].text, res2.pages[0].text
    assert "12345" not in res2.pages[0].text, res2.pages[0].text
    assert not hasattr(_render_mod, "_DOC_PATHS")


def test_r3_f2_digital_hiding_constructs_keep_text_and_warn_unconfirmed(tmp_path):
    # (a) Clipped by W to a 1x1 pt box away from the text
    clip_stream = (
        b"BT /F1 12 Tf 72 760 Td (Visible contract clause header.) Tj ET\n"
        b"q 0 0 1 1 re W n BT /F1 12 Tf 72 680 Td (Hidden amount 10,000 USD) Tj ET Q"
    )
    # (b) Covered by a later opaque white rectangle
    rect_stream = (
        b"BT /F1 12 Tf 72 760 Td (Visible contract clause header.) Tj ET\n"
        b"BT /F1 12 Tf 72 680 Td (Hidden amount 10,000 USD) Tj ET\n"
        b"q 1 g 68 674 240 24 re f Q"
    )
    # (c) Painted with zero alpha in /ExtGState
    alpha_stream = (
        b"BT /F1 12 Tf 72 760 Td (Visible contract clause header.) Tj ET\n"
        b"q /GS0 gs BT /F1 12 Tf 72 680 Td (Hidden amount 10,000 USD) Tj ET Q"
    )
    alpha_content = f"<< /Length {len(alpha_stream)} >>\nstream\n".encode("ascii") + alpha_stream + b"\nendstream"
    alpha_pdf = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                b"/Resources << /Font << /F1 4 0 R >> /ExtGState << /GS0 << /Type /ExtGState /ca 0 /CA 0 >> >> >> "
                b"/Contents 5 0 R >>"
            ),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            alpha_content,
        ]
    )

    cases = [
        ("clip_w.pdf", _page_pdf(clip_stream, None)),
        ("overpaint_rect.pdf", _page_pdf(rect_stream, None)),
        ("zero_alpha.pdf", alpha_pdf),
    ]
    for name, pdf_bytes in cases:
        p = tmp_path / name
        p.write_bytes(pdf_bytes)
        pg = process_pdf(str(p), tesseract_binary="/nonexistent/tesseract_should_not_run").pages[0]
        assert "10,000" in pg.text, (name, pg.text)
        assert any("PDF_TEXT_VISIBILITY_UNCONFIRMED" in w for w in pg.warnings), (name, pg.warnings)
        assert _bbox_warnings(pg.warnings), (name, pg.warnings)


def test_r3_f3_confusable_O_comma_and_cam_su_dung_and_all_diacritic_negations_flagged():
    # Finding 3a: `0` -> `O,` in English clause
    en_words = [
        OCRWord(text=t, bbox=[i * 35.0, 10.0, i * 35.0 + 28.0, 22.0], conf=96.0, source="OCR",
                readings=[OCRReading(t, 96.0, "dpi=300,prep=clean,psm=6,lang=eng")])
        for i, t in enumerate(["Section", "O,", "applies"])
    ]
    _critical_mod.classify_line_words(en_words)
    assert en_words[1].critical == "number", en_words[1]
    assert en_words[1].doubt_reason is not None

    # Finding 3b: `Cấm` -> `Câm` followed by `sử dụng` (not in any hardcoded modal list)
    vi_words = [
        OCRWord(text=t, bbox=[i * 35.0, 10.0, i * 35.0 + 28.0, 22.0], conf=95.0, source="OCR",
                readings=[OCRReading(t, 95.0, "dpi=300,prep=clean,psm=6,lang=vie+eng")])
        for i, t in enumerate(["Điều", "4:", "Câm", "sử", "dụng"])
    ]
    _critical_mod.classify_line_words(vi_words)
    assert vi_words[2].critical == "negation", vi_words[2]
    assert vi_words[2].doubt_reason is not None

    # Arbitrary diacritic variants of negation words & letters inside digit contexts
    misc_words = [
        OCRWord(text=t, bbox=[i * 35.0, 10.0, i * 35.0 + 28.0, 22.0], conf=95.0, source="OCR",
                readings=[OCRReading(t, 95.0, "dpi=300,prep=clean,psm=6,lang=vie+eng")])
        for i, t in enumerate(["Miên", "lãi", "Chăng", "hạn", "12a", "$O"])
    ]
    _critical_mod.classify_line_words(misc_words)
    assert misc_words[0].critical == "negation"
    assert misc_words[2].critical == "negation"
    assert misc_words[4].critical == "number" and misc_words[4].doubt_reason is not None
    assert misc_words[5].critical == "money" and misc_words[5].doubt_reason is not None


@REQUIRES_TESSERACT
def test_r3_f4_no_ocr_certification_ever_and_no_inward_cell_crop(tmp_path, monkeypatch):
    # Part A: Clean scan where all passes agree -> critical & table words are STILL verified=False,
    # keep all readings, carry `ocr_needs_review` located warnings, and page carries `OCR_CONTENT_UNVERIFIED`.
    canvas = Image.new("L", (1600, 420), color=255)
    ImageDraw.Draw(canvas).text((100, 120), "Total contract price: 450,000 USD without offset.", fill=10, font=_load_font(42))
    pdf_path = tmp_path / "never_certify.pdf"
    pdf_path.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 156.0))

    pg = process_pdf(str(pdf_path)).to_dict()["pages"][0]
    assert "OCR_CONTENT_UNVERIFIED" in pg["warnings"], pg["warnings"]
    crit_words = [
        (li, wi, w)
        for li, ln in enumerate(pg["lines"], start=1)
        for wi, w in enumerate(ln["words"], start=1)
        if w["critical"] is not None
    ]
    assert crit_words
    for li, wi, w in crit_words:
        assert w["verified"] is False, w
        assert len(w["readings"]) >= 2, w
        assert any(
            warn.startswith(f"OCR_UNVERIFIED line={li} word={wi} ") and "ocr_needs_review" in warn
            for warn in pg["warnings"]
        ), (li, wi, w, pg["warnings"])

    # Part B: Cell verification crops must NEVER crop inward (`pad_src_px < 0`), preserving 2-px inner-edge marks.
    raw = np.full((200, 300), 255, dtype=np.uint8)
    raw[58:62, 40:42] = 0    # 2px minus mark right at left edge of cell [40, 40, 140, 80]
    raw[48:72, 55:110] = 0   # main digits inside cell
    cell = (40.0, 40.0, 140.0, 80.0)
    w_cell = _cell_word("500", [55.0, 48.0, 110.0, 72.0], cell)
    w_cell.critical = "number"

    seen_crops: list[np.ndarray] = []

    def _capture_tsv(gray_img, **kw):
        seen_crops.append(gray_img.copy())
        return []

    monkeypatch.setattr(_verify_mod, "get_available_languages", lambda *a, **k: frozenset({"eng", "vie"}))
    monkeypatch.setattr(_verify_mod, "run_tesseract_tsv", _capture_tsv)
    plan = PreprocessPlan(dpi=300, recipe="clean", contrast_mode="none", psm=6, lang="vie+eng")
    _verify_mod.verify_page_words(
        [OCRLine(text="500", bbox=list(w_cell.bbox), words=[w_cell])],
        raw_gray_hi=raw,
        hi_dpi=300,
        pdf_width=300.0,
        pdf_height=200.0,
        primary_plan=plan,
        limits=OCRLimits(),
        deadline=DeadlineTracker(30.0, 30.0),
    )
    assert len(seen_crops) >= 2
    # Every cell crop (with 16px white border) must retain the dark edge mark near the left interior!
    for crop in seen_crops:
        left_band = crop[:, :32]
        assert int(np.count_nonzero(left_band < 200)) > 0, "Cell crop clipped off the 2px inner-edge mark!"


@REQUIRES_TESSERACT
def test_r3_f5_faint_238_gray_image_and_partial_region_or_symbol_overlap_never_hide_warnings(tmp_path, monkeypatch):
    # Part A: Embedded `$76,432` drawn at gray level 238 on 255 white must NOT be dropped by darkness threshold
    faint_canvas = Image.new("L", (420, 130), color=255)
    ImageDraw.Draw(faint_canvas).text((22, 30), "$76,432", fill=238, font=_load_font(64))
    stream_a = (
        b"BT /F1 13 Tf 72 760 Td (Article 7: Payment schedule for services below.) Tj ET\n"
        b"q 120 0 0 38 72 600 cm /Im1 Do Q"
    )
    path_a = tmp_path / "faint_238_amount.pdf"
    path_a.write_bytes(_page_pdf(stream_a, _gray_image_obj(np.array(faint_canvas, dtype=np.uint8))))
    pg_a = process_pdf(str(path_a)).pages[0]
    img_box_a = [72.0, 842.0 - 638.0, 192.0, 842.0 - 600.0]
    has_ocr_a = "76,432" in pg_a.text
    has_bbox_a = any(_overlaps(b, img_box_a) for b in _bbox_warnings(pg_a.warnings))
    assert has_ocr_a or has_bbox_a, (pg_a.text, pg_a.warnings)

    # Part B: Image where left side has readable `$10,000` and right side has unreadable wavy ink ->
    # partial word intersection must NOT suppress the bbox warning for the unread right half!
    half_canvas = Image.new("L", (800, 150), color=255)
    ImageDraw.Draw(half_canvas).text((20, 35), "$10,000", fill=0, font=_load_font(58))
    half_arr = np.array(half_canvas, dtype=np.uint8)
    import cv2 as _cv2
    pts = np.array([[520 + k * 12, 75 + int(18 * np.sin(k * 1.1))] for k in range(18)], dtype=np.int32)
    _cv2.polylines(half_arr, [pts], isClosed=False, color=40, thickness=4)
    stream_b = (
        b"BT /F1 13 Tf 72 760 Td (Article 8: Schedule of milestone fees.) Tj ET\n"
        b"q 240 0 0 45 72 600 cm /Im1 Do Q"
    )
    path_b = tmp_path / "partial_image_coverage.pdf"
    path_b.write_bytes(_page_pdf(stream_b, _gray_image_obj(half_arr)))
    pg_b = process_pdf(str(path_b)).pages[0]
    right_half_box = [192.0, 842.0 - 645.0, 312.0, 842.0 - 600.0]
    right_words = [w for ln in pg_b.lines for w in ln.words if w.source == "OCR" and _overlaps(w.bbox, right_half_box)]
    right_warns = [b for b in _bbox_warnings(pg_b.warnings) if _overlaps(b, right_half_box)]
    assert right_words or right_warns, (pg_b.text, pg_b.warnings)

    # Part C: Extra `$` in cell verification overlapping emitted `500` by 35% of `$`'s area must NOT be discarded!
    cell = (80.0, 40.0, 200.0, 80.0)
    w500 = _cell_word("500", [101.5, 44.0, 128.0, 56.0], cell)
    w500.critical = "number"
    # `$` box width=10 (95..105), intersects 500 (101.5..128) on width 3.5 -> 35% of `$` area!
    _fake_verify_engine(
        monkeypatch,
        lambda: [("$", (95.0, 44.0, 105.0, 56.0)), ("500", (101.5, 44.0, 128.0, 56.0))],
    )
    warns_c = _run_verify([OCRLine(text="500", bbox=list(w500.bbox), words=[w500])])
    assert w500.verified is False
    assert "missing_from_output" in (w500.doubt_reason or "") or "readings_disagree" in (w500.doubt_reason or ""), w500.doubt_reason
    assert _bbox_warnings(warns_c), warns_c


def test_r3_f6_image_smask_inline_pixels_sum_to_48_and_all_crops_obey_post_pad_pixel_cap(tmp_path, monkeypatch):
    from app.extractors.ocr import engine as _engine_mod
    from app.extractors.ocr import render as _render_mod

    # Part A: 4x4 XObject (16) + 4x4 SMask (16) + 4x4 inline BI..ID..EI image (16) = 48 pixels!
    px4 = zlib.compress(np.full((4, 4), 120, dtype=np.uint8).tobytes(), level=6)
    im_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /SMask 6 0 R /Filter /FlateDecode /Length {len(px4)} >>\nstream\n"
    ).encode("ascii") + px4 + b"\nendstream"
    sm_obj = (
        f"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(px4)} >>\nstream\n"
    ).encode("ascii") + px4 + b"\nendstream"
    inline_raw = bytes([200] * 16)
    stream = (
        b"q 40 0 0 40 72 500 cm /Im1 Do Q\n"
        b"q 40 0 0 40 160 500 cm BI /W 4 /H 4 /CS /G /BPC 8 ID " + inline_raw + b"\nEI Q"
    )
    content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
    pdf48 = _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
            content_obj,
            im_obj,
            sm_obj,
        ]
    )
    p48 = tmp_path / "sum_48_pixels.pdf"
    p48.write_bytes(pdf48)

    import pdfplumber as _pdfplumber
    with _pdfplumber.open(str(p48)) as pl_doc:
        assert _render_mod.count_pdfminer_page_image_pixels(pl_doc.pages[0]) == 48

    page48 = process_pdf(str(p48), limits=OCRLimits(max_image_pixels=40)).pages[0]
    assert "OCR_IMAGE_DECODE_CAP_DEGRADED" in page48.warnings, page48.warnings

    # Part B: Both verification crops and mixed-image rescue crops must satisfy h * w <= max_crop_pixels AFTER border padding!
    crop_caps_seen: list[int] = []
    orig_resize_pad = _engine_mod._resize_and_pad_capped

    def _check_verify_tsv(gray_img, **kw):
        crop_caps_seen.append(int(gray_img.shape[0] * gray_img.shape[1]))
        return []

    def _checked_resize_pad(sub, **kw):
        padded, sx, sy, pad = orig_resize_pad(sub, **kw)
        crop_caps_seen.append(int(padded.shape[0] * padded.shape[1]))
        return padded, sx, sy, pad

    monkeypatch.setattr(_verify_mod, "get_available_languages", lambda *a, **k: frozenset({"eng", "vie"}))
    monkeypatch.setattr(_verify_mod, "run_tesseract_tsv", _check_verify_tsv)
    monkeypatch.setattr(_engine_mod, "_resize_and_pad_capped", _checked_resize_pad)
    # Force primary full-page pass to return empty so mixed-image crop rescue executes on the 220x90 pt image
    monkeypatch.setattr(_engine_mod, "run_tesseract_tsv", lambda gray_img, **kw: [])

    w_big = OCRWord(
        text="123,456", bbox=[40.0, 40.0, 260.0, 120.0], conf=90.0, source="OCR", critical="number",
        readings=[OCRReading("123,456", 90.0, "dpi=300,prep=clean,psm=6,lang=eng")],
    )
    _verify_mod.verify_page_words(
        [OCRLine(text="123,456", bbox=list(w_big.bbox), words=[w_big])],
        raw_gray_hi=np.full((400, 600), 255, dtype=np.uint8),
        hi_dpi=300,
        pdf_width=600.0,
        pdf_height=400.0,
        primary_plan=PreprocessPlan(dpi=300, recipe="clean", psm=6, lang="eng"),
        limits=OCRLimits(max_crop_pixels=10_000),
        deadline=DeadlineTracker(30.0, 30.0),
    )

    mix_pdf = tmp_path / "mix_crop_cap.pdf"
    mix_stream = (
        b"BT /F1 12 Tf 72 760 Td (Clause 1: Digital text header.) Tj ET\n"
        b"q 220 0 0 90 72 500 cm /Im1 Do Q"
    )
    mix_pdf.write_bytes(_page_pdf(mix_stream, _gray_image_obj(_amount_image("$98,765", 600, 220))))
    process_pdf(str(mix_pdf), limits=OCRLimits(max_crop_pixels=10_000))

    assert len(crop_caps_seen) >= 3, f"Expected both verify and mixed-rescue crops, got {crop_caps_seen}"
    assert max(crop_caps_seen) <= 10_000, f"Crop exceeded 10,000-pixel cap after padding: max={max(crop_caps_seen)} ({crop_caps_seen})"


def test_r3_f7_render_deadline_covers_lock_and_write_worker_eof_degrades_and_no_50ms_lang_probe(tmp_path, monkeypatch):
    import threading as _threading
    import time as _time
    from app.extractors.ocr import render as _render_mod

    pdf_path = tmp_path / "f7_scan.pdf"
    pdf_path.write_bytes(_build_scan_pdf(np.full((160, 160), 200, dtype=np.uint8), 595.0, 842.0))
    pdf_bytes = pdf_path.read_bytes()

    # Part A: With worker lock held for 250 ms, a 10 ms render budget must time out in < 80 ms!
    client = _render_mod._RenderWorkerClient()
    released = _threading.Event()

    def _hold_lock():
        with client._lock:
            released.wait(timeout=0.25)

    holder = _threading.Thread(target=_hold_lock, daemon=True)
    holder.start()
    _time.sleep(0.015)
    t0 = _time.monotonic()
    with pytest.raises(OCRTimeoutError):
        client.render(pdf_bytes, 0, 150, 5_000_000, 595.0, 842.0, timeout_s=0.010)
    elapsed_lock = _time.monotonic() - t0
    released.set()
    holder.join(timeout=1.0)
    assert elapsed_lock < 0.085, f"Render with 10ms budget blocked on lock for {elapsed_lock:.3f}s"

    # Part B: Worker EOF mid-render during process_pdf must NOT raise RuntimeError; must degrade with explicit warning!
    eof_client = _render_mod._RenderWorkerClient()
    monkeypatch.setattr(
        eof_client,
        "_ensure_started",
        lambda: _subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.exit(1)"],
            stdin=_subprocess.PIPE,
            stdout=_subprocess.PIPE,
            stderr=_subprocess.DEVNULL,
            shell=False,
        ),
    )
    monkeypatch.setattr(_render_mod, "_RENDER_WORKER", eof_client)
    degraded_doc = process_pdf(str(pdf_path))
    eof_client.kill()
    pg_deg = degraded_doc.pages[0]
    assert any("RENDER" in w or "DEGRADED" in w for w in pg_deg.warnings), pg_deg.warnings
    assert _bbox_warnings(pg_deg.warnings), pg_deg.warnings

    # Part C: Expired deadline during verify_page_words must NOT substitute a 50 ms language probe!
    lang_probes: list[float] = []
    monkeypatch.setattr(_verify_mod, "get_available_languages", lambda *a, **kw: (lang_probes.append(kw.get("timeout_s", -1.0)), frozenset())[1])
    w_num = OCRWord(text="500", bbox=[10.0, 10.0, 40.0, 22.0], conf=90.0, source="OCR", critical="number",
                    readings=[OCRReading("500", 90.0, "cfg")])
    tracker = DeadlineTracker(total_timeout_s=10.0, page_timeout_s=10.0)
    tracker.start_page(10.0)
    orig_check = tracker.check

    def _expire_after_setup(ctx="ocr"):
        orig_check(ctx)
        tracker.page_deadline = _time.monotonic() - 1.0

    monkeypatch.setattr(tracker, "check", _expire_after_setup)
    v_warns = _verify_mod.verify_page_words(
        [OCRLine(text="500", bbox=[10.0, 10.0, 40.0, 22.0], words=[w_num])],
        raw_gray_hi=np.full((80, 120), 255, dtype=np.uint8),
        hi_dpi=300,
        pdf_width=120.0,
        pdf_height=80.0,
        primary_plan=PreprocessPlan(dpi=300, recipe="clean", psm=6, lang="eng"),
        limits=OCRLimits(),
        deadline=tracker,
    )
    assert lang_probes == [], f"Unexpected 50ms language probe on expired deadline: {lang_probes}"
    assert "VERIFICATION_TIMEOUT_DEGRADED" in v_warns


def test_r3_f8_mixed_page_180_degree_two_rows_keep_first_then_second_and_warn(monkeypatch):
    from app.extractors.ocr import engine as _engine_mod

    tf_180 = PageTransform(pdf_width=200.0, pdf_height=200.0, raw_width_px=800, raw_height_px=800, orient_deg=180)
    # Row 1 at recognition y=160 (maps to PDF y ~ 152..160), Row 2 at recognition y=320 (maps to PDF y ~ 112..120)
    tsv = [
        TSVWord(1, 1, 1, 1, 120, 160, 90, 30, 95.0, "first"),
        TSVWord(1, 1, 2, 1, 120, 320, 110, 30, 95.0, "second"),
    ]
    ocr_rows = tsv_words_to_ocr_lines(
        tsv,
        tf_180,
        "dpi=300,prep=clean,psm=6,lang=eng,orient=180",
        pdf_width=200.0,
        pdf_height=200.0,
        merge_horizontal_segments=True,
    )
    assert [ln.text for ln in ocr_rows] == ["first", "second"]

    monkeypatch.setattr(_engine_mod, "_run_adaptive_recognition", lambda *a, **k: (ocr_rows, [], [], True))
    dig_w = OCRWord(text="Header", bbox=[20.0, 20.0, 70.0, 32.0], conf=None, source="PDF_TEXT",
                    readings=[OCRReading("Header", None, "pdf_text")])
    dig_ln = OCRLine(text="Header", bbox=[20.0, 20.0, 70.0, 32.0], words=[dig_w])

    pg = _engine_mod.ocr_mixed_page(
        None,
        0,
        page_number=1,
        width_pt=200.0,
        height_pt=200.0,
        rotation=0,
        digital_raw_text="Header",
        digital_lines=[dig_ln],
        limits=OCRLimits(),
        deadline=DeadlineTracker(30.0, 30.0),
    )
    assert pg.text.index("first") < pg.text.index("second"), pg.text
    assert any("ROTATED_OCR_ORDER" in w for w in pg.warnings), pg.warnings


