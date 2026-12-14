"""Tests for unrotated CropBox coordinate geometry, /Rotate metadata, 90/270 sideways scans, and deskew."""

from __future__ import annotations

import zlib
import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr import is_tesseract_available, process_pdf
from app.extractors.ocr.engine import ocr_full_page
from app.extractors.ocr.geometry import (
    CropTransform,
    PageTransform,
    bbox_iou,
    clamp_bbox,
    rotate_image_cw,
)
from app.extractors.ocr.limits import DeadlineTracker, OCRLimits
from app.extractors.ocr.render import open_pdfium_document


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


def _build_digital_pdf(
    lines: list[tuple[float, float, str]],
    *,
    rotate: int = 0,
    cropbox: tuple[int, int, int, int] | None = None,
) -> bytes:
    ops = [b"BT /F1 14 Tf"]
    for x_pt, y_pdf_bottom_pt, txt in lines:
        ops.append(f"1 0 0 1 {x_pt:.1f} {y_pdf_bottom_pt:.1f} Tm ({txt}) Tj".encode("latin-1"))
    ops.append(b"ET")
    stream_data = b"\n".join(ops)
    content_obj = f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii") + stream_data + b"\nendstream"
    rot_entry = f" /Rotate {rotate}" if rotate else ""
    crop_entry = f" /CropBox [{cropbox[0]} {cropbox[1]} {cropbox[2]} {cropbox[3]}]" if cropbox else ""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]{crop_entry}{rot_entry} "
            f"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        content_obj,
    ]
    return _assemble_pdf(objs)


def _build_image_pdf_from_gray(
    gray: np.ndarray,
    width_pt: float = 595.0,
    height_pt: float = 842.0,
    *,
    rotate: int = 0,
) -> bytes:
    h_px, w_px = gray.shape[:2]
    compressed = zlib.compress(gray.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    cmd = f"q {width_pt:.2f} 0 0 {height_pt:.2f} 0 0 cm /Im1 Do Q".encode("ascii")
    content_obj = f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"\nendstream"
    rot_entry = f" /Rotate {rotate}" if rotate else ""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.0f} {height_pt:.0f}]{rot_entry} "
            f"/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        img_obj,
        content_obj,
    ]
    return _assemble_pdf(objs)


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


@pytest.mark.parametrize("orient_deg", [0, 90, 180, 270])
@pytest.mark.parametrize("deskew_deg", [0.0, -6.4, 5.25])
def test_page_transform_exact_forward_inverse_roundtrip(orient_deg: int, deskew_deg: float):
    base = PageTransform(
        pdf_width=595.0,
        pdf_height=842.0,
        raw_width_px=2480,
        raw_height_px=3508,
        orient_deg=orient_deg,
    )
    ow, oh = base.oriented_size_px
    tf, _ = base.with_deskew(deskew_deg, ow, oh) if deskew_deg != 0.0 else (base, None)

    for pdf_x, pdf_y in [(72.0, 96.5), (310.25, 420.75), (512.0, 760.0)]:
        px, py = tf.pdf_point_to_prep(pdf_x, pdf_y)
        rx, ry = tf.prep_point_to_pdf(px, py)
        assert abs(rx - pdf_x) < 1e-4
        assert abs(ry - pdf_y) < 1e-4


def test_crop_transform_maps_padded_upscaled_crop_back_to_pdf():
    base = PageTransform(
        pdf_width=612.0,
        pdf_height=792.0,
        raw_width_px=2550,
        raw_height_px=3300,
        orient_deg=0,
    )
    tf, _ = base.with_deskew(3.5, 2550, 3300)
    orig_pdf = tf.prep_bbox_to_pdf(420.0, 810.0, 620.0, 860.0)
    ct = CropTransform(
        parent=tf,
        crop_x0_px=400.0,
        crop_y0_px=800.0,
        scale_x=2.0,
        scale_y=2.0,
        pad_left_px=16,
        pad_top_px=16,
    )
    mapped_pdf = ct.crop_bbox_to_pdf(56.0, 36.0, 456.0, 136.0)
    for a, b in zip(orig_pdf, mapped_pdf):
        assert abs(a - b) < 1e-4

    clamped = clamp_bbox([-15.0, 800.0, 700.0, 790.0], 612.0, 792.0)
    assert clamped == [0.0, 790.0, 612.0, 792.0]


@REQUIRES_TESSERACT
@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_rotated_page_metadata_uses_unrotated_cropbox_space_for_digital_and_ocr(tmp_path, rotate: int):
    """Finding 6: width, height, and boxes must be in the unrotated CropBox space across all /Rotate values."""
    cropbox = (35, 42, 560, 792)  # Unrotated CropBox: width = 525.0, height = 750.0
    pdf_bytes = _build_digital_pdf(
        [
            (95.0, 700.0, "Contract Value 1500000 VND"),
            (95.0, 650.0, "Effective Date 15/08/2026"),
        ],
        rotate=rotate,
        cropbox=cropbox,
    )
    pdf_path = tmp_path / f"crop_rot_{rotate}.pdf"
    pdf_path.write_bytes(pdf_bytes)

    dig_doc = process_pdf(str(pdf_path))
    dig_page = dig_doc.pages[0]
    assert dig_page.source == "PDF_TEXT"
    assert dig_page.rotation == rotate
    assert abs(dig_page.width - 525.0) < 0.05
    assert abs(dig_page.height - 750.0) < 0.05

    pdfium_doc = open_pdfium_document(str(pdf_path))
    try:
        ocr_page = ocr_full_page(
            pdfium_doc,
            0,
            page_number=1,
            width_pt=dig_page.width,
            height_pt=dig_page.height,
            rotation=dig_page.rotation,
            limits=OCRLimits(),
            deadline=DeadlineTracker(30.0, 20.0),
        )
    finally:
        pdfium_doc.close()

    assert abs(ocr_page.width - 525.0) < 0.05
    assert abs(ocr_page.height - 750.0) < 0.05

    dig_words = {w.text: w.bbox for ln in dig_page.lines for w in ln.words}
    ocr_words = {w.text: w.bbox for ln in ocr_page.lines for w in ln.words}
    assert "1500000" in ocr_words
    assert "15/08/2026" in ocr_words

    # In unrotated CropBox [35, 42, 560, 792], x=95 -> u_x = 95 - 35 = 60.0, y=700 -> top ~ 792 - 714 = 78.0!
    assert abs(dig_words["Contract"][0] - 60.0) <= 2.0
    for token in ("Contract", "1500000", "15/08/2026"):
        db = dig_words[token]
        ob = ocr_words[token]
        assert bbox_iou(db, ob) >= 0.45, f"Low IoU on {token} (rot={rotate}): dig={db}, ocr={ob}"
        for c_dig, c_ocr in zip(db, ob):
            assert abs(c_dig - c_ocr) <= 3.5


@REQUIRES_TESSERACT
@pytest.mark.parametrize("scan_rot_cw", [90, 270])
def test_dense_sideways_raster_scan_detected_and_mapped_back(tmp_path, scan_rot_cw: int):
    """Finding 2: Dense multi-line 90/270-deg sideways raster scan (/Rotate 0) is detected via OSD+verification and mapped back."""
    dpi = 300
    # Create an upright landscape contract page first, then rotate raster pixels 90 or 270 CW into a portrait PDF!
    u_w_px, u_h_px = 3508, 2480
    canvas = Image.new("L", (u_w_px, u_h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(40)

    clause_lines = [
        "HỢP ĐỒNG DỊCH VỤ KỸ THUẬT SỐ 88/2026",
        "Điều 1. Giá trị hợp đồng là 4.250.000.000 VNĐ đã bao gồm thuế.",
        "Điều 2. Thanh toán đợt 1 trước ngày 20/11/2026 bằng chuyển khoản.",
        "Điều 3. Bên B không được tự ý tạm ngừng dịch vụ quá 24 giờ.",
        "Điều 4. Mức phạt vi phạm tối đa là 12% giá trị phần vi phạm.",
        "Điều 5. Hiệu lực hợp đồng kể từ ngày ký và không hủy ngang.",
        "Điều 6. Mọi tranh chấp giải quyết tại Trọng tài Quốc tế Việt Nam.",
        "Điều 7. Hợp đồng lập thành 04 bản có giá trị pháp lý như nhau.",
    ]
    target_box_upright = None
    y = 200
    for idx, ln in enumerate(clause_lines):
        draw.text((200, y), ln, fill=12, font=font)
        if idx == 1:
            prefix_b = draw.textbbox((200, y), "Điều 1. Giá trị hợp đồng là ", font=font)
            amt_b = draw.textbbox((prefix_b[2], y), "4.250.000.000", font=font)
            target_box_upright = amt_b
        y += 140

    upright_arr = np.array(canvas, dtype=np.uint8)
    sideways_arr = rotate_image_cw(upright_arr, scan_rot_cw)  # shape (3508, 2480) -> height=3508, width=2480!
    sh_px, sw_px = sideways_arr.shape[:2]
    w_pt, h_pt = 595.0, 842.0

    # Compute exact ground-truth PDF bbox of "4.250.000.000" on the sideways PDF page
    assert target_box_upright is not None
    x0_u, y0_u, x1_u, y1_u = target_box_upright
    pts_sideways = []
    for xu, yu in ((x0_u, y0_u), (x1_u, y0_u), (x1_u, y1_u), (x0_u, y1_u)):
        if scan_rot_cw == 90:
            xs, ys = float(u_h_px) - yu, float(xu)
        else:
            xs, ys = float(yu), float(u_w_px) - xu
        pts_sideways.append((xs * (w_pt / sw_px), ys * (h_pt / sh_px)))
    expected_pdf_bbox = [
        min(p[0] for p in pts_sideways),
        min(p[1] for p in pts_sideways),
        max(p[0] for p in pts_sideways),
        max(p[1] for p in pts_sideways),
    ]

    pdf_path = tmp_path / f"sideways_{scan_rot_cw}.pdf"
    pdf_path.write_bytes(_build_image_pdf_from_gray(sideways_arr, w_pt, h_pt, rotate=0))

    res = process_pdf(str(pdf_path))
    page = res.pages[0]
    assert page.source == "OCR"
    assert "4.250.000.000" in page.text
    assert "20/11/2026" in page.text
    assert "12%" in page.text
    assert "không" in page.text.casefold()

    by_txt = {w.text: w for ln in page.lines for w in ln.words}
    amt_w = by_txt["4.250.000.000"]
    for exp_c, got_c in zip(expected_pdf_bbox, amt_w.bbox):
        assert abs(exp_c - got_c) <= 4.5, f"Sideways {scan_rot_cw} bbox mismatch: exp={expected_pdf_bbox}, got={amt_w.bbox}"


@REQUIRES_TESSERACT
def test_skewed_scan_deskews_and_maps_bboxes_back_to_original_page(tmp_path):
    dpi = 300
    w_pt, h_pt = 595.0, 842.0
    w_px = int(round(w_pt * dpi / 72.0))
    h_px = int(round(h_pt * dpi / 72.0))

    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(40)

    lines_spec = [
        (300, 500, "Dieu 1: Gia tri hop dong la 2.500.000 VND"),
        (300, 620, "Ben B khong duoc chuyen nhuong hop dong nay"),
        (300, 740, "Thoi han thanh toan truoc ngay 20/10/2026"),
    ]
    for x, y, txt in lines_spec:
        draw.text((x, y), txt, fill=15, font=font)

    upright = np.array(canvas, dtype=np.uint8)
    skew_applied = 5.0
    center = (w_px / 2.0, h_px / 2.0)
    mat_skew = cv2.getRotationMatrix2D(center, skew_applied, 1.0)
    skewed_gray = cv2.warpAffine(
        upright,
        mat_skew,
        (w_px, h_px),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )

    tb = draw.textbbox((300, 500), "Dieu 1: Gia tri hop dong la ", font=font)
    nb = draw.textbbox((tb[2], 500), "2.500.000", font=font)
    corners_upright = [(nb[0], nb[1]), (nb[2], nb[1]), (nb[2], nb[3]), (nb[0], nb[3])]
    skewed_pts = [
        (
            mat_skew[0, 0] * x + mat_skew[0, 1] * y + mat_skew[0, 2],
            mat_skew[1, 0] * x + mat_skew[1, 1] * y + mat_skew[1, 2],
        )
        for x, y in corners_upright
    ]
    expected_pdf_bbox = [
        min(p[0] for p in skewed_pts) * (w_pt / w_px),
        min(p[1] for p in skewed_pts) * (h_pt / h_px),
        max(p[0] for p in skewed_pts) * (w_pt / w_px),
        max(p[1] for p in skewed_pts) * (h_pt / h_px),
    ]

    pdf_path = tmp_path / "skewed_scan.pdf"
    pdf_path.write_bytes(_build_image_pdf_from_gray(skewed_gray, w_pt, h_pt))

    res = process_pdf(str(pdf_path))
    page = res.pages[0]
    words_by_text = {w.text: w for ln in page.lines for w in ln.words}
    assert "2.500.000" in words_by_text
    rec_word = words_by_text["2.500.000"]
    assert any("deskew=" in r.config for r in rec_word.readings)
    for exp_c, got_c in zip(expected_pdf_bbox, rec_word.bbox):
        assert abs(exp_c - got_c) <= 5.5


@pytest.mark.parametrize(("start", "end"), [(0, 100000.1), (0, 500000.3), (0, 999999.3), (999899.1, 999999.3)])
def test_scan_rasters_accept_large_fractional_canvas(start, end):
    import time

    from app.extractors.ocr.render import preflight_scan_raster, render_pdfium_page_gray, render_scan_preview

    pdf = _assemble_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {end} {end}] /CropBox [{start} {start} {end} {end}] "
         "/UserUnit 0.001 >>").encode(),
    ])
    doc = preflight_scan_raster(pdf, 1, time.monotonic() + 5, 60_000_000)
    assert doc.scan_frame.width_pt == pytest.approx((end - start) * .001)
    preview = render_scan_preview(doc, 0, max_pixels=2_000_000, timeout_s=5)
    assert preview.shape[0] == preview.shape[1] and preview.shape[2] == 3
    raster = render_pdfium_page_gray(doc, 0, timeout_s=5).gray
    assert raster.shape[0] == raster.shape[1] and raster.size > 0


def test_preview_metadata_rejects_aspect_beyond_one_pixel():
    from app.core.scan_ocr_jobs import _encode_preview_png, preview_metadata

    at_limit = _encode_preview_png(bytes(12), 4, 1, (1, .5, 0), 1)
    beyond_limit = _encode_preview_png(bytes(12), 4, 1, (1, .500000125, 0), 1)
    assert preview_metadata(at_limit, 1).width_px == 4
    with pytest.raises(ValueError, match="aspect disagrees"):
        preview_metadata(beyond_limit, 1)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("unit", [1, 2.5])
def test_scan_preview_projects_crop_landmarks(tmp_path, rotation, unit):
    from dataclasses import asdict
    from io import BytesIO
    import time
    from types import SimpleNamespace

    from app.core.scan_ocr_jobs import execute_scan_worker_job, preview_metadata
    from app.extractors.ocr.render import preflight_scan_raster, render_pdfium_page_gray
    from app.schemas.scan_ocr import ScanSelection
    from app.services.scan_ocr_service import _adapt_recognition
    from app.services.scan_ocr_storage import FileIdentity

    # Crop relative to a nonzero MediaBox. A red landmark is deliberately
    # asymmetric and off-center so axis swaps and flips are distinguishable.
    ops = b"1 0 0 rg 42 91 28 19 re f 0 0 1 rg 5 5 10 10 re f"
    pdf = _assemble_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [-10 -20 220 200] "
         f"/CropBox [20 -30 171 147] /Rotate {rotation} /UserUnit {unit} /Contents 4 0 R >>").encode(),
        f"<< /Length {len(ops)} >>\nstream\n".encode() + ops + b"\nendstream",
    ]).replace(b"%PDF-1.4", b"%PDF-1.6", 1)
    path = tmp_path / "page.pdf"
    path.write_bytes(pdf)
    path.chmod(0o600)

    png = execute_scan_worker_job(
        "page_preview", {"source_path": str(path), "page": 1,
                         "source_identity": asdict(FileIdentity.read(path.stat()))},
        worker_deadline=time.monotonic() + 10, result_cap_bytes=1 << 20,
    )
    preview = preview_metadata(png, 1)
    w, h = 151 * unit, 167 * unit
    assert (preview.width_pt, preview.height_pt) == ((h, w) if rotation in (90, 270) else (w, h))
    image = np.asarray(Image.open(BytesIO(png)).convert("RGB"))
    assert image.shape[:2] == (preview.height_px, preview.width_px)
    red = (image[:, :, 0] > 200) & (image[:, :, 1] < 40)
    ys, xs = np.where(red)
    assert not np.any(image[:, :, 2].astype(int) - image[:, :, 0] > 100)
    observed = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)

    # Locate the same mark in the actual unrotated recognition raster. Invert
    # the preprocessing orientation as the recognition pipeline does.
    doc = preflight_scan_raster(pdf, 1, time.monotonic() + 5, 60_000_000)
    raster = render_pdfium_page_gray(doc, 0, expected_width_pt=w, expected_height_pt=h, timeout_s=5).gray
    oriented = rotate_image_cw(raster, 90)
    ry, rx = np.where(oriented < 100)
    transform = PageTransform(w, h, raster.shape[1], raster.shape[0], orient_deg=90)
    box = transform.prep_bbox_to_pdf(rx.min(), ry.min(), rx.max() + 1, ry.max() + 1)
    assert box == pytest.approx([p * unit for p in (22, 37, 50, 56)], abs=.5)
    outcome = SimpleNamespace(duration_s=.1, payload={
        "page": 1, "width": w, "height": h, "rotation": rotation, "source": "OCR",
        "text": "mark", "lines": [{"text": "mark", "bbox": box, "words": []}], "warnings": [],
    })
    result, _, _ = _adapt_recognition(
        outcome, 1, ScanSelection(first_page=1, last_page=1, language="eng", policy="FORCE_OCR"), "r",
    )
    sx, _, _, sy, tx, ty = preview.displayed_pt_to_px
    assert (tx, ty) == (0, 0)
    x0, y0, x1, y1 = result.lines[0].box
    assert (sx*x0, sy*y0, sx*x1, sy*y1) == pytest.approx(observed, abs=2)
    # The mobile active-line crop is a subset of this same intrinsic frame.
    crop = image[round(sy*y0):round(sy*y1), round(sx*x0):round(sx*x1)]
    assert crop.size and np.mean(crop[:, :, 1] < 40) > .90


def test_legacy_projection_keeps_mediabox_offsets_and_rounding():
    from app.extractors.ocr_bridge import _to_displayed

    assert _to_displayed([2.004, 10, 8.006, 30], 100, 200, 90, -17, 23) == [
        153, 25.0, 173, 31.01,
    ]


def test_scan_preview_refits_high_entropy_rgb_into_png_cap(tmp_path):
    from dataclasses import asdict
    import time

    from app.core.scan_ocr_jobs import PREVIEW_BYTES, execute_scan_worker_job, preview_metadata
    from app.services.scan_ocr_storage import FileIdentity

    raw = np.random.default_rng(7).integers(0, 256, (1000, 1000, 3), dtype=np.uint8).tobytes()
    ops = b"q 500 0 0 500 0 0 cm /Im0 Do Q"
    pdf = _assemble_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 500] "
        b"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>",
        (b"<< /Type /XObject /Subtype /Image /Width 1000 /Height 1000 "
         b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 3000000 >>\nstream\n") + raw + b"\nendstream",
        f"<< /Length {len(ops)} >>\nstream\n".encode() + ops + b"\nendstream",
    ])
    path = tmp_path / "noise.pdf"
    path.write_bytes(pdf)
    path.chmod(0o600)
    png = execute_scan_worker_job(
        "page_preview", {"source_path": str(path), "page": 1,
                         "source_identity": asdict(FileIdentity.read(path.stat()))},
        worker_deadline=time.monotonic() + 10, result_cap_bytes=PREVIEW_BYTES,
    )
    result = preview_metadata(png, 1)
    assert len(png) <= PREVIEW_BYTES
    assert result.width_pt == result.height_pt == 500
    assert 400 <= result.width_px == result.height_px < 1000
