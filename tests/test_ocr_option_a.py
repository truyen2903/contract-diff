"""Option A + C regression and integration tests (synthetic fixtures only).

Covers:
1. Shared scan eligibility: short digital clause + large raster (and full-page raster + visible/hidden text)
   is NOT OCRed; text-free image page IS OCRed; blank text-free page without image is NOT OCRed.
2. Universal PDF scope notice: always present on every PDF comparison (and absent on PLAIN_TEXT);
   image-free digital PDF response is byte-identical to candidate except ``scope_notice``, with zero OCR import.
3. Digital image page warning: single request-level ``DIGITAL_IMAGE_PAGES:...`` listing sorted old/new digital
   pages where the existing layout pass reports an image, excluding OCRed scan pages.
4. Post-return & pre-commit deadline checks + engine timeout propagation: late OCR return or expired deadline
   before commit discards the entire staged batch and marks ``INCOMPLETE``; orientation-probe and 400-DPI
   verification-render timeouts propagate to ``INCOMPLETE``.
5. Malformed image metadata on a digital PDF never causes HTTP 500 / WorkerCrashedError and preserves candidate
   clause comparison.
6. Conflicts' union: Overlay ``page_dimensions`` / ``layout_boxes``, ``moved_text``, automatic large-doc tiering,
   and OCR fields coexist additively (including wire-cap geometry drop fallback).
"""

from __future__ import annotations

import copy
import io
import json
import subprocess
import sys
import time
import zlib

import numpy as np
import pdfplumber
import pytest
from PIL import Image, ImageDraw, ImageFont
from pydantic import ValidationError

import app.extractors.ocr as ocr_pkg
from app.core import config, jobs
from app.engines.alignment_budget import AlignmentResultTooLargeError
from app.engines.compact_alignment import build_result
from app.extractors import ocr_bridge
from app.extractors.ocr import engine as engine_mod
from app.extractors.ocr import is_tesseract_available
from app.extractors.ocr.limits import DeadlineTracker, OCRLimits, OCRTimeoutError
from app.extractors.ocr.models import OCRDocumentResult, OCRLine, OCRPageResult, OCRWord
from app.extractors.ocr.preprocess import PreprocessPlan
from app.extractors.ocr.render import PDFBytesDocument, RenderedPage
from app.extractors.pdf_extractor import extract_pdf_lines
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import (
    PDF_SCOPE_NOTICE,
    StructuredComparisonResponse,
    serialize_structured_response,
)
from app.services.structured_comparison_service import run_structured

REQUIRES_TESSERACT = pytest.mark.skipif(not is_tesseract_available(), reason="tesseract binary not available")

PAGE_W, PAGE_H = 595.0, 300.0
DPI = 300


def _font(size_px: int):
    for path in (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _encode_pdf_text(text: str) -> bytes:
    out = bytearray()
    for ch in text:
        if ch == "\\":
            out.extend(b"\\\\")
        elif ch == "(":
            out.extend(b"\\(")
        elif ch == ")":
            out.extend(b"\\)")
        elif ch == "Đ":
            out.extend(b"\\200")
        elif ch == "ề":
            out.extend(b"\\201")
        else:
            out.extend(ch.encode("latin-1"))
    return bytes(out)


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


_TO_UNICODE_CMAP = (
    b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
    b"/CMapName /Custom def /CMapType 2 def "
    b"1 begincodespacerange <00> <FF> endcodespacerange "
    b"2 beginbfchar <80> <0110> <81> <1EC1> endbfchar "
    b"endcmap CMapName currentdict /CMap defineresource pop end end"
)


def _scan_gray(lines: list[str], *, w_pt: float = PAGE_W, h_pt: float = PAGE_H) -> np.ndarray:
    w_px, h_px = int(round(w_pt * DPI / 72.0)), int(round(h_pt * DPI / 72.0))
    canvas = Image.new("L", (w_px, h_px), color=250)
    draw = ImageDraw.Draw(canvas)
    font = _font(44)
    y = 140
    for text in lines:
        draw.text((140, y), text, fill=12, font=font)
        y += 220
    return np.array(canvas, dtype=np.uint8)


def _decorative_gray(w_px: int = 320, h_px: int = 220) -> np.ndarray:
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    draw.ellipse([(16, 16), (180, 200)], outline=25, width=10)
    draw.rectangle([(200, 30), (300, 190)], outline=30, fill=220)
    return np.array(canvas, dtype=np.uint8)


def _synthetic_pdf(pages: list[dict]) -> bytes:
    """Build synthetic multi-page PDFs with optional images, text lines, invisible text, rotation, and cropbox."""
    cmap_stream = b"<< /Length %d >>\nstream\n" % len(_TO_UNICODE_CMAP) + _TO_UNICODE_CMAP + b"\nendstream"
    objects: list[bytes | None] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        None,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 4 0 R >>",
        cmap_stream,
    ]
    kids: list[int] = []
    for page in pages:
        mb = page.get("mediabox", (0.0, 0.0, PAGE_W, PAGE_H))
        ops: list[bytes] = []
        xobjs: list[str] = []
        for idx, im in enumerate(page.get("images", ()), start=1):
            if "raw_obj" in im:
                objects.append(im["raw_obj"])
            else:
                gray = im["data"]
                h_px, w_px = gray.shape[:2]
                comp = zlib.compress(gray.tobytes(), 6)
                objects.append(
                    (
                        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
                        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
                        f"/Length {len(comp)} >>\nstream\n"
                    ).encode("ascii")
                    + comp
                    + b"\nendstream"
                )
            xobjs.append(f"/Im{idx} {len(objects)} 0 R")
            ix0, iy0, ix1, iy1 = im.get("rect", mb)
            ops.append(f"q {_fmt(ix1 - ix0)} 0 0 {_fmt(iy1 - iy0)} {_fmt(ix0)} {_fmt(iy0)} cm /Im{idx} Do Q".encode("ascii"))
        tr = 3 if page.get("invisible") else 0
        if page.get("lines"):
            y = float(page.get("text_y", mb[3] - 42.0))
            x = float(page.get("text_x", mb[0] + 54.0))
            for line in page["lines"]:
                ops.append(
                    f"BT {tr} Tr /F1 11 Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm (".encode("ascii")
                    + _encode_pdf_text(line)
                    + b") Tj ET"
                )
                y -= 20.0
        for x, y, size, s in page.get("text", ()):
            ops.append(
                f"BT {tr} Tr /F1 {_fmt(size)} Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm (".encode("ascii")
                + _encode_pdf_text(s)
                + b") Tj ET"
            )
        content = b"\n".join(ops)
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_no = len(objects)
        res_parts = ["/Font << /F1 3 0 R >>"]
        if xobjs:
            res_parts.append("/XObject << " + " ".join(xobjs) + " >>")
        extra = ""
        if "cropbox" in page:
            extra += " /CropBox [" + " ".join(_fmt(v) for v in page["cropbox"]) + "]"
        if page.get("rotate"):
            extra += f" /Rotate {int(page['rotate'])}"
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(_fmt(v) for v in mb)}]{extra} "
                f"/Resources << {' '.join(res_parts)} >> /Contents {content_no} 0 R >>"
            ).encode("ascii")
        )
        kids.append(len(objects))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode("ascii")
    out = b"%PDF-1.4\n"
    offsets: list[int] = []
    for num, body in enumerate(objects, start=1):
        assert body is not None
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def _write_pdf(tmp_path, name: str, pages: list[dict]) -> str:
    p = tmp_path / name
    p.write_bytes(_synthetic_pdf(pages))
    return str(p)


def _ocr_stub_page(page_no: int, lines: list[tuple[str, list[float]]], warnings: list[str] | None = None) -> OCRPageResult:
    ocr_lines: list[OCRLine] = []
    for text, bbox in lines:
        tokens = text.split()
        step = (bbox[2] - bbox[0]) / max(1, len(tokens))
        words: list[OCRWord] = []
        x = bbox[0]
        for tok in tokens:
            crit = "money" if any(c.isdigit() for c in tok) else None
            words.append(OCRWord(text=tok, bbox=[x, bbox[1], x + step - 1.0, bbox[3]], conf=91.0, source="OCR", critical=crit))
            x += step
        ocr_lines.append(OCRLine(text=text, bbox=list(bbox), words=words))
    return OCRPageResult(
        page=page_no,
        width=PAGE_W,
        height=PAGE_H,
        rotation=0,
        source="OCR",
        text="\n".join(t for t, _ in lines),
        lines=ocr_lines,
        warnings=list(warnings or ["OCR_CONTENT_UNVERIFIED"]),
    )


# ---------------------------------------------------------------------------
# 1. Eligibility: short digital clause + large raster is NOT OCRed; text-free scan IS
# ---------------------------------------------------------------------------


def test_eligibility_short_clause_or_hidden_text_never_ocred_while_text_free_scan_is(tmp_path, monkeypatch):
    """Item 2 & Codex Finding 4:
    - Short visible clause ('Article 1. Payment is due in 30 days.', 37 chars < 50) + 54.63% raster -> NOT OCRed.
    - Full-page 100% raster + visible or invisible (Tr 3) text layer -> NOT OCRed.
    - Text-free page with only NUL/whitespace + image -> IS OCRed.
    - Text-free blank page without image -> NOT OCRed.
    """
    ocr_calls: list[tuple[str, set[int]]] = []

    def _recording_ocr(path: str, *, limits=None, only_pages=None, **_kw):
        asked = set(only_pages or ())
        ocr_calls.append((path, asked))
        return OCRDocumentResult(
            pages=[
                _ocr_stub_page(p, [("1. STUB_OCR_TOKEN 199,000,000 VND.", [40.0, 50.0, 420.0, 64.0])])
                for p in sorted(asked)
            ],
            timing_s=0.01,
            peak_rss_mb=1.0,
        )

    monkeypatch.setattr(ocr_pkg, "process_pdf", _recording_ocr)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    # 54.63% coverage on 595 x 300 pt page: 386.155 x 252.5 pt = 97,504.14 / 178,500 = 0.54624
    raster_55 = {"data": _decorative_gray(), "rect": (180.0, 20.0, 566.155, 272.5)}
    short_clause = "Article 1. Payment is due in 30 days."
    old_short = _write_pdf(tmp_path, "old_short.pdf", [{"lines": [short_clause], "images": [raster_55]}])
    new_short = _write_pdf(tmp_path, "new_short.pdf", [{"lines": [short_clause], "images": [raster_55]}])

    res_short = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_short, new_short)))
    assert ocr_calls == [], f"short digital clause with 54.6% raster must not enter OCR: {ocr_calls}"
    assert "ocr" not in res_short
    for side in ("old_document", "new_document"):
        joined = " ".join(n["own_text"] for n in res_short[side]["nodes"])
        assert "Payment is due in 30 days." in joined
        assert "STUB_OCR_TOKEN" not in joined

    # Full-page 100% raster with visible OR invisible text layer -> any extracted text wins (never OCRed)
    full_img = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    for inv in (False, True):
        p_full = _write_pdf(
            tmp_path,
            f"full_{inv}.pdf",
            [{"lines": ["1. Stale or hidden layer wins."], "invisible": inv, "images": [full_img]}],
        )
        res_full = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(p_full, p_full)))
        assert ocr_calls == []
        assert "ocr" not in res_full

    # Blank text-free page WITHOUT any image -> not OCR-eligible, still carries scope_notice
    blank = _write_pdf(tmp_path, "blank.pdf", [{}])
    res_blank = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(blank, blank)))
    assert ocr_calls == []
    assert "ocr" not in res_blank
    assert res_blank["scope_notice"] == PDF_SCOPE_NOTICE
    assert "EMPTY_OR_SCANNED_PAGE" in res_blank["old_document"]["page_warnings"][0]["warnings"]

    # Text-free scan (including NUL/whitespace-only extracted text) -> IS OCRed!
    assert ocr_bridge.scanned_page_candidates([{"page_number": 1, "text": "\x00  \n\t\x00", "image_coverage": 0.4}]) == [1]
    assert ocr_bridge.scanned_page_candidates([{"page_number": 1, "text": "\x00 A \x00", "image_coverage": 1.0}]) == []

    scan_only = _write_pdf(tmp_path, "scan_only.pdf", [{"images": [full_img]}])
    res_scan = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(scan_only, scan_only)))
    assert len(ocr_calls) == 2 and all(pages == {1} for _, pages in ocr_calls)
    assert res_scan["ocr"]["processing_status"] == "COMPLETE"
    assert res_scan["ocr"]["old_pages"] == [1] and res_scan["ocr"]["new_pages"] == [1]
    assert any("STUB_OCR_TOKEN" in n["own_text"] for n in res_scan["old_document"]["nodes"])


@REQUIRES_TESSERACT
def test_ocr_coordinates_on_text_free_rotated_cropbox_scan_match_digital_twin(tmp_path):
    """Keep P2-4 coordinate alignment coverage under the new policy using a separate digital twin PDF."""
    mb = (10.0, 20.0, 605.0, 320.0)
    cb = (25.0, 30.0, 590.0, 310.0)
    cx0, cy0, cx1, cy1 = cb
    scale = DPI / 72.0
    w_px, h_px = int(round((cx1 - cx0) * scale)), int(round((cy1 - cy0) * scale))
    canvas = Image.new("L", (w_px, h_px), color=250)
    draw = ImageDraw.Draw(canvas)
    size_pt, base_x_pt, base_y_pt = 16.0, 70.0, 120.0
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", int(round(size_pt * scale)))
    except OSError:
        pytest.skip("LiberationSans-Regular.ttf required for exact metric twin")
    reference = "Total 175,000,000 VND"
    draw.text((base_x_pt * scale, base_y_pt * scale), reference, fill=10, font=font, anchor="ls")

    ref_pdf = _write_pdf(
        tmp_path,
        "twin_digital.pdf",
        [{"mediabox": mb, "cropbox": cb, "rotate": 90, "text": [(cx0 + base_x_pt, cy1 - base_y_pt, size_pt, reference)]}],
    )
    scan_pdf = _write_pdf(
        tmp_path,
        "twin_scan.pdf",
        [{"mediabox": mb, "cropbox": cb, "rotate": 90, "images": [{"data": np.array(canvas, dtype=np.uint8), "rect": cb}]}],
    )
    with pdfplumber.open(ref_pdf) as pdf:
        chars = pdf.pages[0].chars
        start = "".join(c["text"] for c in chars).index("175,000,000")
        span = chars[start : start + len("175,000,000")]
        ref_box = (
            min(c["x0"] for c in span),
            min(c["top"] for c in span),
            max(c["x1"] for c in span),
            max(c["bottom"] for c in span),
        )
    res = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(scan_pdf, ref_pdf)))
    words = [w for ln in res["old_document"]["ocr_lines"] for w in ln["words"] if "175" in w["text"]]
    assert words
    w0 = words[0]
    assert abs((w0["x0"] + w0["x1"]) / 2 - (ref_box[0] + ref_box[2]) / 2) < 3.0
    assert abs((w0["top"] + w0["bottom"]) / 2 - (ref_box[1] + ref_box[3]) / 2) < 3.0


# ---------------------------------------------------------------------------
# 2. Fixed scope notice always present on PDFs; image-free response == candidate + scope_notice; no OCR import
# ---------------------------------------------------------------------------


def test_scope_notice_always_present_on_pdfs_absent_on_text_and_no_ocr_import_on_digital(tmp_path):
    old_dig = _write_pdf(tmp_path, "old_dig.pdf", [{"lines": ["Điều 1: Scope", "1.1 Buyer pays 100 USD."]}])
    new_dig = _write_pdf(tmp_path, "new_dig.pdf", [{"lines": ["Điều 1: Scope", "1.1 Buyer pays 100 USD."]}])

    res_dig = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_dig, new_dig)))
    assert res_dig["scope_notice"] == PDF_SCOPE_NOTICE
    assert res_dig["warnings"] == []
    assert res_dig["needs_review"] is False
    assert "ocr" not in res_dig

    # Compare against candidate baseline (build_result + _add_pdf_overlay): identical except scope_notice!
    trees, dims = [], []
    for p in (old_dig, new_dig):
        with open(p, "rb") as fh:
            pages = extract_pdf_lines(fh, config.MAX_PDF_PAGES)
        dims.append(jobs._page_dimensions(pages))
        trees.append(parse_contract_pages(pages, "PDF_DIGITAL"))
    candidate = build_result(*trees)
    for doc, d, tr in zip((candidate["old_document"], candidate["new_document"]), dims, trees):
        jobs._add_pdf_overlay(doc, d, tr)
    candidate_wire = json.loads(serialize_structured_response(candidate))
    candidate_without_notice = dict(candidate_wire)
    candidate_without_notice.pop("scope_notice", None)
    actual_without_notice = dict(res_dig)
    assert actual_without_notice.pop("scope_notice") == PDF_SCOPE_NOTICE
    assert actual_without_notice == candidate_without_notice

    # Plain-text comparison must omit scope_notice completely.
    res_txt = json.loads(
        serialize_structured_response(jobs.compare_structured_texts("Điều 1: A\n1.1 Term.", "Điều 1: A\n1.1 Term."))
    )
    assert "scope_notice" not in res_txt

    # Fresh subprocess verification: comparing digital PDFs (with or without images) NEVER imports app.extractors.ocr!
    logo_pdf = _write_pdf(
        tmp_path,
        "logo_dig.pdf",
        [{"lines": ["Điều 1: Scope", "1.1 Buyer pays 100 USD."], "images": [{"data": _decorative_gray(), "rect": (350, 80, 520, 220)}]}],
    )
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; from app.core import jobs; "
                f"jobs.compare_structured_pdf_files({old_dig!r}, {new_dig!r}); "
                f"jobs.compare_structured_pdf_files({logo_pdf!r}, {logo_pdf!r}); "
                "assert 'app.extractors.ocr' not in sys.modules, list(sys.modules)"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


# ---------------------------------------------------------------------------
# 3. Digital image page warning: sorted old/new page numbers, deterministic, excludes OCRed scans
# ---------------------------------------------------------------------------


def test_digital_image_page_list_sorted_deterministic_and_excludes_ocred_scans(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ocr_pkg,
        "process_pdf",
        lambda path, *, limits=None, only_pages=None, **_kw: OCRDocumentResult(
            pages=[_ocr_stub_page(p, [("3. Scanned annex clause.", [40.0, 50.0, 380.0, 64.0])]) for p in sorted(only_pages or ())],
            timing_s=0.0,
            peak_rss_mb=0.0,
        ),
    )
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    logo = {"data": _decorative_gray(), "rect": (360.0, 120.0, 540.0, 260.0)}
    full_scan = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}

    # old: p1 digital text only, p2 digital+image, p3 text-free scan (OCRed!), p4 digital+two images
    old_pdf = _write_pdf(
        tmp_path,
        "old_mix.pdf",
        [
            {"lines": ["1. Clause one on page 1."]},
            {"lines": ["2. Clause two on page 2."], "images": [logo]},
            {"images": [full_scan]},
            {"lines": ["4. Clause four on page 4."], "images": [logo, {"data": _decorative_gray(60, 40), "rect": (60.0, 40.0, 140.0, 90.0)}]},
        ],
    )
    # new: p1 digital+image, p2 digital text only, p3 digital+image, p4 digital text only
    new_pdf = _write_pdf(
        tmp_path,
        "new_mix.pdf",
        [
            {"lines": ["1. Clause one on page 1."], "images": [logo]},
            {"lines": ["2. Clause two on page 2."]},
            {"lines": ["3. Scanned annex clause."], "images": [logo]},
            {"lines": ["4. Clause four on page 4."]},
        ],
    )

    res = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_pdf, new_pdf)))
    assert res["scope_notice"] == PDF_SCOPE_NOTICE
    assert res["ocr"]["old_pages"] == [3] and "new_pages" in res["ocr"] and res["ocr"]["new_pages"] == []
    img_warnings = [w for w in res["warnings"] if w.startswith("DIGITAL_IMAGE_PAGES")]
    assert img_warnings == ["DIGITAL_IMAGE_PAGES:old=2,4;new=1,3"]
    assert res["needs_review"] is True

    # Digital-only rows on pages 1, 2, 4 are NOT polluted with per-row image warnings.
    assert all(not any(w.startswith("DIGITAL_IMAGE_PAGES") for w in r["warnings"]) for r in res["alignments"])
    assert "image_warnings" not in res["old_document"] and "image_warnings" not in res["new_document"]

    # One-sided digital image warnings (old-only and new-only)
    text_only = _write_pdf(
        tmp_path,
        "text_only.pdf",
        [{"lines": ["Điều 1: Payment", "1.1 Clause one on page 1."]}, {"lines": ["Điều 2: Term", "2.1 Clause two on page 2."]}],
    )
    img_p2 = _write_pdf(
        tmp_path,
        "img_p2.pdf",
        [
            {"lines": ["Điều 1: Payment", "1.1 Clause one on page 1."]},
            {"lines": ["Điều 2: Term", "2.1 Clause two on page 2."], "images": [logo]},
        ],
    )

    res_old_only = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(img_p2, text_only)))
    assert res_old_only["warnings"] == ["DIGITAL_IMAGE_PAGES:old=2"]
    assert res_old_only["needs_review"] is True
    assert res_old_only["old_document"]["needs_review"] is False
    assert all(r["needs_review"] is False for r in res_old_only["alignments"])

    res_new_only = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(text_only, img_p2)))
    assert res_new_only["warnings"] == ["DIGITAL_IMAGE_PAGES:new=2"]
    assert res_new_only["needs_review"] is True

    # Schema validation rejects malformed, unsorted, out-of-range, or OCR-overlapping DIGITAL_IMAGE_PAGES
    for bad_warn in (
        "DIGITAL_IMAGE_PAGES:old=2,1",
        "DIGITAL_IMAGE_PAGES:old=3",  # page > page_count (2)
        "DIGITAL_IMAGE_PAGES:new=1;old=2",
        "DIGITAL_IMAGE_PAGES:",
    ):
        forged = copy.deepcopy(res_old_only)
        forged["warnings"] = [bad_warn]
        with pytest.raises(ValidationError):
            StructuredComparisonResponse.model_validate(forged)


# ---------------------------------------------------------------------------
# 4. Deadline-after-return & pre-commit discard + engine timeout propagation
# ---------------------------------------------------------------------------


def test_deadline_after_return_and_before_commit_discards_staged_ocr_batch(tmp_path, monkeypatch):
    """Codex Finding 3 controlled-clock probe:
    If the second side returns a successful OCR result AFTER the supplied job deadline (or OCR budget cutoff),
    apply_ocr must discard the entire staged batch across both sides and mark processing_status='INCOMPLETE'.
    The exact same OCR result returned in time serves as the COMPLETE control.
    """
    full_scan = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    old_scan = _write_pdf(tmp_path, "late_old.pdf", [{"images": [full_scan]}])
    new_scan = _write_pdf(tmp_path, "late_new.pdf", [{"images": [full_scan]}])
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    def _run_with_clock(advance_on_second_s: float, advance_before_commit_s: float = 0.0) -> dict:
        clock = {"t": 1000.0, "calls": 0}

        def _fake_monotonic() -> float:
            val = clock["t"]
            # Optional extra tick after second return to exercise the pre-commit check specifically
            if clock["calls"] == 2 and advance_before_commit_s > 0.0:
                clock["t"] += advance_before_commit_s
            return val

        def _fake_ocr(path: str, *, limits=None, only_pages=None, **_kw):
            clock["calls"] += 1
            if clock["calls"] == 1:
                clock["t"] += 1.0
                token = "1. Old recognized amount 125,000,000 VND."
            else:
                clock["t"] += advance_on_second_s
                token = "1. New recognized amount 175,000,000 VND."
            return OCRDocumentResult(
                pages=[_ocr_stub_page(1, [(token, [40.0, 50.0, 440.0, 64.0])])],
                timing_s=0.1,
                peak_rss_mb=1.0,
            )

        monkeypatch.setattr(ocr_bridge.time, "monotonic", _fake_monotonic)
        with open(old_scan, "rb") as fo, open(new_scan, "rb") as fn:
            pages_by_side = {
                "old": extract_pdf_lines(fo, 10),
                "new": extract_pdf_lines(fn, 10),
            }
        # Supplied job deadline = 1015.0 (with OCR_RESERVE_SECONDS=5.0 -> cutoff at 1010.0)
        meta = ocr_bridge.apply_ocr(
            pages_by_side,
            {"old": old_scan, "new": new_scan},
            deadline=1015.0,
            max_pages=10,
            run_ocr=_fake_ocr,
        )
        trees = {s: parse_contract_pages(pages_by_side[s], "PDF_DIGITAL") for s in ("old", "new")}
        res = build_result(trees["old"], trees["new"])
        ocr_bridge.attach_ocr_review(res, meta)
        return json.loads(serialize_structured_response(res))

    # Control: second side finishes at t=1003.0 < 1010.0 -> COMPLETE and retains OCR text
    ctl = _run_with_clock(advance_on_second_s=2.0)
    assert ctl["ocr"]["processing_status"] == "COMPLETE"
    assert any("125,000,000" in n["own_text"] for n in ctl["old_document"]["nodes"])
    assert any("175,000,000" in n["own_text"] for n in ctl["new_document"]["nodes"])

    # Late return: second side finishes at t=1011.0 >= 1010.0 without reporting any timeout warning -> INCOMPLETE & discarded!
    late = _run_with_clock(advance_on_second_s=10.0)
    assert late["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in late["warnings"]
    for side in ("old_document", "new_document"):
        assert late[side].get("ocr_lines", []) == []
        assert all(
            "125,000,000" not in n["own_text"] and "175,000,000" not in n["own_text"]
            for n in late[side]["nodes"]
        )

    # Pre-commit expiry: post-return check sees t=1009.5 < 1010.0, then clock crosses 1010.0 right before commit -> INCOMPLETE & discarded!
    pre_commit = _run_with_clock(advance_on_second_s=8.5, advance_before_commit_s=1.0)
    assert pre_commit == late


def test_engine_propagates_orientation_probe_and_verification_render_timeouts(tmp_path, monkeypatch):
    """Codex Finding 3 engine paths:
    1. _detect_best_orientation probe raising OCRTimeoutError records OCR_PAGE_TIMEOUT_DEGRADED.
    2. 400-DPI verification render raising OCRTimeoutError records OCR_PAGE_TIMEOUT_DEGRADED.
    Both propagate to INCOMPLETE and discard staged text in apply_ocr.
    """
    full_scan = {"data": _scan_gray(["1. Contract value 125,000,000 VND."]), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    pdf_bytes = _synthetic_pdf([{"images": [full_scan]}])

    # Path A: orientation probe timeout in _detect_best_orientation
    warns_orient: list[str] = []
    monkeypatch.setattr(engine_mod, "run_tesseract_osd_orientation", lambda *a, **k: (90, 0.9))

    def _timeout_probe(*a, **k):
        raise OCRTimeoutError("orientation probe timed out")

    monkeypatch.setattr(engine_mod, "run_tesseract_tsv", _timeout_probe)
    deg = engine_mod._detect_best_orientation(
        np.full((120, 240), 220, dtype=np.uint8),
        300,
        True,
        lang="eng",
        deadline=DeadlineTracker(10.0, 10.0),
        limits=OCRLimits(),
        binary="tesseract",
        warnings=warns_orient,
    )
    assert deg == 0
    assert "OCR_PAGE_TIMEOUT_DEGRADED" in warns_orient

    # Path B: 400-DPI verification render timeout in _run_adaptive_recognition
    gray_300 = np.full((300, 600), 250, dtype=np.uint8)
    gray_300[80:110, 80:420] = 20
    render_calls = {"n": 0}

    def _fake_render(pdf_doc, page_index, *, target_dpi, **kw):
        render_calls["n"] += 1
        if target_dpi >= 400:
            raise OCRTimeoutError("400-DPI verification render timed out")
        return RenderedPage(gray=gray_300, effective_dpi=300, dpi_clamped=False, pdf_width=PAGE_W, pdf_height=PAGE_H, rotation=0)

    from app.extractors.ocr.tesseract import TSVWord

    monkeypatch.setattr(engine_mod, "render_pdfium_page_gray", _fake_render)
    monkeypatch.setattr(engine_mod, "_detect_best_orientation", lambda *a, **k: 0)
    monkeypatch.setattr(
        engine_mod,
        "choose_preprocess_plan",
        lambda *a, **k: PreprocessPlan(dpi=300, recipe="clean", psm=6, lang="eng"),
    )
    monkeypatch.setattr(
        engine_mod,
        "run_tesseract_tsv",
        lambda *a, **k: [TSVWord(1, 1, 1, 1, 80, 80, 180, 28, 92.0, "125,000,000")],
    )
    monkeypatch.setattr(engine_mod, "verify_page_words", lambda *a, **k: [])

    pg = engine_mod.ocr_full_page(
        PDFBytesDocument(pdf_bytes=pdf_bytes),
        0,
        page_number=1,
        width_pt=PAGE_W,
        height_pt=PAGE_H,
        rotation=0,
        limits=OCRLimits(),
        deadline=DeadlineTracker(20.0, 20.0),
        lang="eng",
    )
    assert render_calls["n"] >= 2
    assert "OCR_PAGE_TIMEOUT_DEGRADED" in pg.warnings

    # Path C: mixed-region Tesseract retry timeout inside ocr_mixed_page propagates OCR_PAGE_TIMEOUT_DEGRADED
    monkeypatch.setattr(engine_mod, "_run_adaptive_recognition", lambda *a, **k: ([], [], [], True))
    monkeypatch.setattr(engine_mod, "run_tesseract_tsv", _timeout_probe)
    monkeypatch.setattr(
        engine_mod,
        "render_pdfium_page_gray",
        lambda *a, **k: RenderedPage(gray=gray_300, effective_dpi=300, dpi_clamped=False, pdf_width=PAGE_W, pdf_height=PAGE_H, rotation=0),
    )
    dig_w = OCRWord(text="AGREEMENT", bbox=[40.0, 6.0, 110.0, 16.0], conf=None, source="PDF_TEXT")
    dig_ln = OCRLine(text="AGREEMENT", bbox=[40.0, 6.0, 110.0, 16.0], words=[dig_w])
    pg_mix = engine_mod.ocr_mixed_page(
        PDFBytesDocument(pdf_bytes=pdf_bytes),
        0,
        page_number=1,
        width_pt=PAGE_W,
        height_pt=PAGE_H,
        rotation=0,
        digital_raw_text="AGREEMENT",
        digital_lines=[dig_ln],
        untexted_image_bboxes=[[0.0, 20.0, PAGE_W, PAGE_H]],
        limits=OCRLimits(),
        deadline=DeadlineTracker(30.0, 30.0),
    )
    assert "OCR_PAGE_TIMEOUT_DEGRADED" in pg_mix.warnings


def test_twelve_page_digital_logo_pair_has_baseline_latency_and_deterministic_option_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ocr_pkg,
        "process_pdf",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("OCR must not run on digital pages")),
    )
    logo = {"data": _decorative_gray(), "rect": (360.0, 165.0, 569.0, 285.0)}
    pages_gfx, pages_ctl = [], []
    for p in range(1, 13):
        clauses = [
            f"Điều {p}: Terms for section {p}",
            f"{p}.1 Clause {p}A establishes service fee {p * 10},000,000 VND.",
            f"{p}.2 Clause {p}B sets delivery within {p + 10} working days.",
        ]
        pages_gfx.append({"lines": clauses, "images": [logo]})
        pages_ctl.append({"lines": clauses})
    ctl_old = _write_pdf(tmp_path, "ctl12_o.pdf", pages_ctl)
    ctl_new = _write_pdf(tmp_path, "ctl12_n.pdf", pages_ctl)
    gfx_old = _write_pdf(tmp_path, "gfx12_o.pdf", pages_gfx)
    gfx_new = _write_pdf(tmp_path, "gfx12_n.pdf", pages_gfx)

    t0 = time.monotonic()
    serialize_structured_response(jobs.compare_structured_pdf_files(ctl_old, ctl_new))
    t_ctl = time.monotonic() - t0

    raws, durs = [], []
    for _ in range(3):
        ts = time.monotonic()
        raws.append(serialize_structured_response(jobs.compare_structured_pdf_files(gfx_old, gfx_new)))
        durs.append(time.monotonic() - ts)
    assert raws[0] == raws[1] == raws[2]
    assert max(durs) < max(0.8, t_ctl * 5.0), (durs, t_ctl)
    parsed = json.loads(raws[0])
    pages_csv = ",".join(str(i) for i in range(1, 13))
    assert parsed["warnings"] == [f"DIGITAL_IMAGE_PAGES:old={pages_csv};new={pages_csv}"]
    assert parsed["scope_notice"] == PDF_SCOPE_NOTICE
    assert "ocr" not in parsed


# ---------------------------------------------------------------------------
# 5. Malformed image metadata on a digital PDF never causes HTTP 500
# ---------------------------------------------------------------------------


def test_malformed_image_metadata_on_digital_pdf_never_causes_500_in_worker(tmp_path):
    """Codex Finding 2: digital PDF with valid visible text and malformed nonnumeric / non-ASCII image metadata
    must succeed through both jobs.compare_structured_pdf_files and the isolated production worker without 500."""
    comp_px = zlib.compress(bytes([200]) * 64, 6)
    malformed_img_obj = (
        b"<< /Type /XObject /Subtype /Image /Width (\xffbad-width) /Height /NotNumeric "
        b"/ColorSpace 12345 /BitsPerComponent (bad) /Filter /FlateDecode /Length %d >>\nstream\n"
        % len(comp_px)
        + comp_px
        + b"\nendstream"
    )
    old_bytes = _synthetic_pdf(
        [
            {
                "lines": ["Điều 1: Payment", "1.1 Buyer shall pay 125,000,000 VND within 30 days."],
                "images": [{"raw_obj": malformed_img_obj, "rect": (380.0, 60.0, 500.0, 140.0)}],
            }
        ]
    )
    new_bytes = _synthetic_pdf(
        [
            {
                "lines": ["Điều 1: Payment", "1.1 Buyer shall pay 175,000,000 VND within 30 days."],
                "images": [{"raw_obj": malformed_img_obj, "rect": (380.0, 60.0, 500.0, 140.0)}],
            }
        ]
    )
    old_path = tmp_path / "malformed_old.pdf"
    new_path = tmp_path / "malformed_new.pdf"
    old_path.write_bytes(old_bytes)
    new_path.write_bytes(new_bytes)

    direct = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(str(old_path), str(new_path))))
    worker_res = json.loads(
        serialize_structured_response(
            run_structured(
                jobs.compare_structured_pdf_files,
                files=[io.BytesIO(old_bytes), io.BytesIO(new_bytes)],
                names={"old": "old.pdf", "new": "new.pdf"},
            )
        )
    )
    assert direct == worker_res
    assert direct["scope_notice"] == PDF_SCOPE_NOTICE
    assert "DIGITAL_IMAGE_PAGES:old=1;new=1" in direct["warnings"]
    assert any(r["category"] == "MODIFIED" for r in direct["alignments"])


# ---------------------------------------------------------------------------
# 6. Conflicts' union: Overlay geometry + moved_text + OCR fields coexist additively
# ---------------------------------------------------------------------------


def test_conflicts_union_overlay_moved_text_and_ocr_coexist_and_wire_cap_fallback_works(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ocr_pkg,
        "process_pdf",
        lambda path, *, limits=None, only_pages=None, **_kw: OCRDocumentResult(
            pages=[
                _ocr_stub_page(p, [("3.1 Scanned warranty fee is 50,000,000 VND.", [42.0, 60.0, 430.0, 74.0])])
                for p in sorted(only_pages or ())
            ],
            timing_s=0.01,
            peak_rss_mb=1.0,
        ),
    )
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    logo = {"data": _decorative_gray(), "rect": (400.0, 180.0, 540.0, 260.0)}
    scan = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    moved_sentence = "1.2 Supplier provides original certificate of origin from the chamber of commerce."

    # 3-page hybrid PDFs:
    # Page 1 & 2 carry a multi-page digital clause (producing layout_boxes across pages) + moved text + digital image on p1;
    # Page 3 is a text-free scan (producing ocr_pages, ocr_lines, ocr_evidence, ocr summary).
    old_union = _write_pdf(
        tmp_path,
        "old_union.pdf",
        [
            {
                "lines": [
                    "Điều 1: Delivery",
                    "1.1 Buyer inspects outer packaging of all equipment crates upon arrival at warehouse",
                ],
                "images": [logo],
            },
            {
                "lines": [
                    "before signing the delivery receipt.",
                    moved_sentence,
                    "Điều 2: Settlement",
                    "2.1 Buyer pays within fifteen business days after receiving valid invoice.",
                ]
            },
            {"images": [scan]},
        ],
    )
    new_union = _write_pdf(
        tmp_path,
        "new_union.pdf",
        [
            {
                "lines": [
                    "Điều 1: Delivery",
                    "1.1 Buyer inspects outer packaging of all equipment crates upon arrival at warehouse",
                ],
                "images": [logo],
            },
            {
                "lines": [
                    "before signing the delivery receipt.",
                    "Điều 2: Settlement",
                    "2.1 Buyer pays within fifteen business days after receiving valid invoice.",
                    moved_sentence,
                ]
            },
            {"images": [scan]},
        ],
    )

    res = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_union, new_union)))
    assert res["scope_notice"] == PDF_SCOPE_NOTICE
    assert "DIGITAL_IMAGE_PAGES:old=1;new=1" in res["warnings"]
    assert "SCANNED_PAGES_OCR" in res["warnings"]
    assert "TEXT_MOVED_ELSEWHERE" in res["warnings"]
    assert res["ocr"]["old_pages"] == [3] and res["ocr"]["new_pages"] == [3]

    for side in ("old_document", "new_document"):
        doc = res[side]
        assert len(doc["page_dimensions"]) == 3
        assert any(n.get("layout_boxes") for n in doc["nodes"])
        assert doc["ocr_pages"] == [3]
        assert doc["ocr_lines"] and doc["ocr_evidence"]
    assert any(r.get("moved_text") for r in res["alignments"])

    # Wire-cap geometry drop fallback preserves OCR fields, scope_notice, and moved_text when optional overlay geometry is dropped
    orig_check = jobs.check_compact_size

    def _cap_when_overlay(payload):
        if "page_dimensions" in payload["old_document"]:
            raise AlignmentResultTooLargeError("compact JSON exceeds 8 MiB")
        orig_check(payload)

    monkeypatch.setattr(jobs, "check_compact_size", _cap_when_overlay)
    dropped = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_union, new_union)))
    assert "page_dimensions" not in dropped["old_document"]
    assert all("layout_boxes" not in n for n in dropped["old_document"]["nodes"])
    assert dropped["old_document"]["ocr_pages"] == [3]
    assert dropped["scope_notice"] == PDF_SCOPE_NOTICE
    assert any(r.get("moved_text") for r in dropped["alignments"])


# ---------------------------------------------------------------------------
# 7. Fix Round 1 regressions (Codex review of 2155693, Findings 1-4)
# ---------------------------------------------------------------------------


def test_fix1_f1_image_presence_before_clipping_shifted_mediabox_eligibility_hints_and_cap(tmp_path, monkeypatch):
    """Finding 1 [P1]: MediaBox [1000 0 1595 300] full-page image has clipped image_coverage == 0.0,
    but has_images is True from the already-collected layout image list:
    - text-free variant is OCR-eligible and produces an OCR summary;
    - variant with extracted text does not enter OCR and emits DIGITAL_IMAGE_PAGES;
    - 11 + 11 pages of the text-free variant triggers the 20-page cap (OCR_PAGE_LIMIT_EXCEEDED).
    """
    mb = (1000.0, 0.0, 1595.0, 300.0)
    shifted_decor = {"data": _decorative_gray(), "rect": mb}

    text_free_bytes = _synthetic_pdf([{"mediabox": mb, "images": [shifted_decor]}])
    with_text_bytes = _synthetic_pdf(
        [{"mediabox": mb, "lines": ["1. Shifted digital clause 150,000,000 VND."], "images": [shifted_decor]}]
    )
    no_image_bytes = _synthetic_pdf([{"mediabox": mb, "lines": ["1. Shifted text without images."]}])

    tf_pages = extract_pdf_lines(io.BytesIO(text_free_bytes), 10)
    wt_pages = extract_pdf_lines(io.BytesIO(with_text_bytes), 10)
    ni_pages = extract_pdf_lines(io.BytesIO(no_image_bytes), 10)
    assert tf_pages[0]["image_coverage"] == 0.0
    assert wt_pages[0]["image_coverage"] == 0.0
    assert tf_pages[0]["has_images"] is True
    assert wt_pages[0]["has_images"] is True
    assert ni_pages[0]["has_images"] is False

    ocr_calls: list[tuple[str, set[int]]] = []

    def _recording_ocr(path: str, *, limits=None, only_pages=None, **_kw):
        asked = set(only_pages or ())
        ocr_calls.append((path, asked))
        return OCRDocumentResult(
            pages=[
                OCRPageResult(
                    page=p,
                    width=PAGE_W,
                    height=PAGE_H,
                    rotation=0,
                    disp_offset_x=1000.0,
                    disp_offset_y=0.0,
                    source="OCR",
                    text="1. Shifted OCR clause 150,000,000 VND.",
                    lines=[
                        OCRLine(
                            text="1. Shifted OCR clause 150,000,000 VND.",
                            bbox=[40.0, 50.0, 420.0, 64.0],
                            words=[
                                OCRWord(
                                    text="150,000,000",
                                    bbox=[220.0, 50.0, 340.0, 64.0],
                                    conf=93.0,
                                    source="OCR",
                                    critical="money",
                                )
                            ],
                        )
                    ],
                    warnings=["OCR_CONTENT_UNVERIFIED"],
                )
                for p in sorted(asked)
            ],
            timing_s=0.01,
            peak_rss_mb=1.0,
        )

    monkeypatch.setattr(ocr_pkg, "process_pdf", _recording_ocr)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    # Variant A: text-free shifted MediaBox page enters OCR and produces OCR summary
    tf_path = tmp_path / "shifted_scan.pdf"
    tf_path.write_bytes(text_free_bytes)
    res_tf = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(str(tf_path), str(tf_path))))
    assert len(ocr_calls) == 2 and all(pages == {1} for _, pages in ocr_calls)
    assert res_tf["ocr"]["processing_status"] == "COMPLETE"
    assert res_tf["ocr"]["old_pages"] == [1] and res_tf["ocr"]["new_pages"] == [1]
    assert not any(w.startswith("DIGITAL_IMAGE_PAGES") for w in res_tf["warnings"])

    # Variant B: shifted MediaBox page with extracted text skips OCR and emits DIGITAL_IMAGE_PAGES
    ocr_calls.clear()
    wt_path = tmp_path / "shifted_digital_img.pdf"
    wt_path.write_bytes(with_text_bytes)
    res_wt = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(str(wt_path), str(wt_path))))
    assert ocr_calls == []
    assert "ocr" not in res_wt
    assert "DIGITAL_IMAGE_PAGES:old=1;new=1" in res_wt["warnings"]
    assert res_wt["needs_review"] is True

    # Variant C: 11 + 11 pages of the text-free shifted MediaBox image PDF hits the 20-page OCR cap
    ocr_calls.clear()
    eleven_bytes = _synthetic_pdf([{"mediabox": mb, "images": [shifted_decor]} for _ in range(11)])
    eleven_old = tmp_path / "shifted_11_old.pdf"
    eleven_new = tmp_path / "shifted_11_new.pdf"
    eleven_old.write_bytes(eleven_bytes)
    eleven_new.write_bytes(eleven_bytes)
    with pytest.raises(ocr_bridge.OCRPageLimitError) as exc_info:
        jobs.compare_structured_pdf_files(str(eleven_old), str(eleven_new))
    assert exc_info.value.code == "OCR_PAGE_LIMIT_EXCEEDED"
    assert ocr_calls == []

    # Real OCR pipeline check on shifted MediaBox [1000 0 1595 300] text-free scan when Tesseract is installed
    monkeypatch.undo()
    if is_tesseract_available():
        real_scan = {"data": _scan_gray(["1. Shifted scan 150,000,000 VND."]), "rect": mb}
        real_tf = _write_pdf(tmp_path, "shifted_real_scan.pdf", [{"mediabox": mb, "images": [real_scan]}])
        res_real = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(real_tf, real_tf)))
        assert res_real["ocr"]["processing_status"] == "COMPLETE"
        assert res_real["ocr"]["old_pages"] == [1] and res_real["ocr"]["new_pages"] == [1]
        assert any("150" in n["own_text"] for n in res_real["old_document"]["nodes"])
        assert all(ln["x0"] >= 1000.0 and ln["x1"] <= 1595.0 for ln in res_real["old_document"]["ocr_lines"])


def test_fix1_f2_decode_cap_and_skipped_page_codes_yield_incomplete_with_located_evidence(tmp_path, monkeypatch):
    """Finding 2 [P1]: An eligible scan skipped by OCR_IMAGE_DECODE_CAP_DEGRADED (or other page-skip codes)
    must report processing_status='INCOMPLETE' while keeping the located bbox evidence.
    """
    from dataclasses import replace
    from app.extractors.ocr import process_pdf as real_process_pdf

    img_rect = (60.0, 40.0, 520.0, 260.0)
    scan_img = {"data": _decorative_gray(320, 220), "rect": img_rect}
    old_scan = _write_pdf(tmp_path, "cap_old.pdf", [{"images": [scan_img]}])
    new_scan = _write_pdf(tmp_path, "cap_new.pdf", [{"images": [scan_img]}])

    def _capped_process_pdf(path: str, *, limits=None, only_pages=None, **kw):
        eff = replace(limits or OCRLimits(), max_image_pixels=1_000)
        return real_process_pdf(path, limits=eff, only_pages=only_pages, **kw)

    monkeypatch.setattr(ocr_pkg, "process_pdf", _capped_process_pdf)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    res = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_scan, new_scan)))
    assert res["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in res["warnings"]
    for side in ("old_document", "new_document"):
        doc = res[side]
        assert "OCR_INCOMPLETE" in doc["warnings"]
        assert "OCR_LOW_QUALITY_PAGE" in doc["warnings"]
        assert doc.get("ocr_lines", []) == []
        p_warns = doc["page_warnings"][0]["warnings"]
        assert "OCR_IMAGE_DECODE_CAP_DEGRADED" in p_warns
        assert "OCR_INCOMPLETE" in p_warns
        assert len(doc["ocr_evidence"]) == 1
        ev = doc["ocr_evidence"][0]
        assert ev["page"] == 1
        assert (ev["x0"], ev["top"], ev["x1"], ev["bottom"]) == img_rect
        assert "embedded_image_not_rendered_decode_cap=70400px" in ev["warning"]

    # Any other non-timeout "page skipped" warning code must also yield INCOMPLETE with located evidence kept
    for skip_warnings in (
        ["OCR_CONTENT_UNVERIFIED", "OCR_RENDER_FAILED_DEGRADED", "OCR_UNVERIFIED bbox=[10.00,20.00,300.00,180.00] render_failed"],
        ["OCR_CONTENT_UNVERIFIED", "OCR_INCOMPLETE", "OCR_UNVERIFIED bbox=[0.00,0.00,595.00,300.00] ocr_time_budget_exhausted"],
        ["OCR_CONTENT_UNVERIFIED", "OCR_UNVERIFIED bbox=[15.00,25.00,400.00,200.00] preview_unavailable"],
    ):
        monkeypatch.setattr(
            ocr_pkg,
            "process_pdf",
            lambda path, *, limits=None, only_pages=None, sw=skip_warnings, **_kw: OCRDocumentResult(
                pages=[_ocr_stub_page(1, [], warnings=sw)],
                timing_s=0.01,
                peak_rss_mb=1.0,
            ),
        )
        res_skip = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_scan, new_scan)))
        assert res_skip["ocr"]["processing_status"] == "INCOMPLETE", skip_warnings
        assert "OCR_INCOMPLETE" in res_skip["warnings"]
        for side in ("old_document", "new_document"):
            assert len(res_skip[side]["ocr_evidence"]) == 1
            assert res_skip[side]["ocr_evidence"][0]["warning"] == skip_warnings[-1]


def test_fix1_f3_deadline_crossing_during_ocr_page_to_layout_discards_both_sides(tmp_path, monkeypatch):
    """Finding 3 [P1]: If both OCR calls return before cutoff, and the clock crosses the deadline during
    ocr_page_to_layout, apply_ocr must not publish partial or full converted layouts and must discard
    both sides as INCOMPLETE.
    """
    full_scan = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    old_scan = _write_pdf(tmp_path, "conv_old.pdf", [{"images": [full_scan]}])
    new_scan = _write_pdf(tmp_path, "conv_new.pdf", [{"images": [full_scan]}])
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    orig_to_layout = ocr_bridge.ocr_page_to_layout

    for expire_on_conv_call, crossed_clock in ((1, 1016.0), (2, 1016.0), (1, 1010.5)):
        clock = {"t": 1000.0, "ocr_calls": 0, "conv_calls": 0}

        def _fake_monotonic(c=clock) -> float:
            return c["t"]

        def _fake_ocr(path: str, *, limits=None, only_pages=None, c=clock, **_kw):
            c["ocr_calls"] += 1
            c["t"] += 1.0
            tok = (
                "1. Old converted amount 125,000,000 VND."
                if c["ocr_calls"] == 1
                else "1. New converted amount 175,000,000 VND."
            )
            return OCRDocumentResult(
                pages=[_ocr_stub_page(1, [(tok, [40.0, 50.0, 440.0, 64.0])])],
                timing_s=0.1,
                peak_rss_mb=1.0,
            )

        def _slow_to_layout(ocr_page, digital_page, c=clock, target_call=expire_on_conv_call, target_t=crossed_clock):
            c["conv_calls"] += 1
            out = orig_to_layout(ocr_page, digital_page)
            if c["conv_calls"] == target_call:
                c["t"] = target_t
            return out

        monkeypatch.setattr(ocr_bridge.time, "monotonic", _fake_monotonic)
        monkeypatch.setattr(ocr_bridge, "ocr_page_to_layout", _slow_to_layout)

        with open(old_scan, "rb") as fo, open(new_scan, "rb") as fn:
            pages_by_side = {
                "old": extract_pdf_lines(fo, 10),
                "new": extract_pdf_lines(fn, 10),
            }
        meta = ocr_bridge.apply_ocr(
            pages_by_side,
            {"old": old_scan, "new": new_scan},
            deadline=1015.0,
            max_pages=10,
            run_ocr=_fake_ocr,
        )
        assert pages_by_side["old"][0]["text"] == ""
        assert pages_by_side["new"][0]["text"] == ""
        trees = {s: parse_contract_pages(pages_by_side[s], "PDF_DIGITAL") for s in ("old", "new")}
        res = build_result(trees["old"], trees["new"])
        ocr_bridge.attach_ocr_review(res, meta)
        wire = json.loads(serialize_structured_response(res))
        assert wire["ocr"]["processing_status"] == "INCOMPLETE"
        assert "OCR_INCOMPLETE" in wire["warnings"]
        for side in ("old_document", "new_document"):
            assert wire[side].get("ocr_lines", []) == []
            assert all(
                "125,000,000" not in n["own_text"] and "175,000,000" not in n["own_text"]
                for n in wire[side]["nodes"]
            )
            assert all("ocr_time_budget_exhausted" in ev["warning"] for ev in wire[side]["ocr_evidence"])


def test_fix1_f4_osd_and_language_probe_wrappers_propagate_per_call_timeouts_to_batch_discard(tmp_path, monkeypatch):
    """Finding 4 [P2]: Test the real run_tesseract_osd_orientation and get_available_languages wrappers
    with _run_contained raising OCRTimeoutError (no mocking of either wrapper itself) while ample time
    remains on the page/document DeadlineTracker; verify engine timeout recording and bridge batch discard.
    """
    from app.extractors.ocr import tesseract as tess_mod
    from app.extractors.ocr import verify as verify_mod
    from app.extractors.ocr.models import OCRReading

    monkeypatch.setattr(tess_mod, "resolve_tesseract_binary", lambda binary="tesseract": "/usr/bin/tesseract")
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    sample_gray = np.full((120, 240), 220, dtype=np.uint8)
    sample_gray[35:65, 30:200] = 20

    # --- Part A: Real get_available_languages wrapper with _run_contained raising OCRTimeoutError ---
    monkeypatch.setattr(tess_mod, "_LANG_CACHE", {})

    def _timeout_list_langs(cmd, *, input_data, timeout_s, text=False):
        if "--list-langs" in cmd:
            raise OCRTimeoutError("per-call language probe timed out")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(tess_mod, "_run_contained", _timeout_list_langs)
    with pytest.raises(OCRTimeoutError):
        tess_mod.get_available_languages("tesseract", timeout_s=2.0)
    assert tess_mod._LANG_CACHE == {}

    monkeypatch.setattr(
        tess_mod,
        "_run_contained",
        lambda cmd, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, kw["timeout_s"])),
    )
    with pytest.raises(OCRTimeoutError):
        tess_mod.get_available_languages("tesseract", timeout_s=2.0)
    monkeypatch.setattr(tess_mod, "_run_contained", _timeout_list_langs)

    # Real verify_page_words calling real get_available_languages with ample page deadline left (20s)
    tracker_v = DeadlineTracker(total_timeout_s=20.0, page_timeout_s=20.0)
    tracker_v.start_page(20.0)
    crit_word = OCRWord(
        text="125,000,000",
        bbox=[40.0, 30.0, 150.0, 45.0],
        conf=91.0,
        source="OCR",
        critical="money",
        readings=[OCRReading(text="125,000,000", conf=91.0, config="primary")],
    )
    v_warns = verify_mod.verify_page_words(
        [OCRLine(text="125,000,000", bbox=[40.0, 30.0, 150.0, 45.0], words=[crit_word])],
        raw_gray_hi=sample_gray,
        hi_dpi=300,
        pdf_width=PAGE_W,
        pdf_height=PAGE_H,
        primary_plan=PreprocessPlan(dpi=300, recipe="clean", psm=6, lang="eng"),
        limits=OCRLimits(),
        deadline=tracker_v,
        binary="tesseract",
    )
    assert "VERIFICATION_TIMEOUT_DEGRADED" in v_warns

    # --- Part B: Real run_tesseract_osd_orientation wrapper with _run_contained raising OCRTimeoutError ---
    monkeypatch.setattr(tess_mod, "_LANG_CACHE", {"tesseract": frozenset({"eng", "vie", "osd"})})
    tsv_header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv_row = "5\t1\t1\t1\t1\t1\t40\t40\t160\t24\t93.0\t125,000,000\n"

    def _timeout_on_osd_only(cmd, *, input_data, timeout_s, text=False):
        if "--psm" in cmd and cmd[cmd.index("--psm") + 1] == "0":
            raise OCRTimeoutError("per-call OSD child timed out")
        out = (tsv_header + tsv_row) if text else (tsv_header + tsv_row).encode("utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="" if text else b"")

    monkeypatch.setattr(tess_mod, "_run_contained", _timeout_on_osd_only)
    with pytest.raises(OCRTimeoutError):
        tess_mod.run_tesseract_osd_orientation(sample_gray, dpi=300, timeout_s=2.0, binary="tesseract")

    monkeypatch.setattr(
        tess_mod,
        "_run_contained",
        lambda cmd, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, kw["timeout_s"])),
    )
    with pytest.raises(OCRTimeoutError):
        tess_mod.run_tesseract_osd_orientation(sample_gray, dpi=300, timeout_s=2.0, binary="tesseract")
    monkeypatch.setattr(tess_mod, "_run_contained", _timeout_on_osd_only)

    tracker_o = DeadlineTracker(total_timeout_s=20.0, page_timeout_s=20.0)
    tracker_o.start_page(20.0)
    orient_warns: list[str] = []
    deg = engine_mod._detect_best_orientation(
        sample_gray,
        300,
        False,
        lang="eng",
        deadline=tracker_o,
        limits=OCRLimits(),
        binary="tesseract",
        warnings=orient_warns,
    )
    assert deg == 0
    assert "OCR_PAGE_TIMEOUT_DEGRADED" in orient_warns

    # --- Part C: End-to-end bridge discards batch on BOTH real OSD timeout and real verify lang-probe timeout ---
    full_scan = {"data": _decorative_gray(), "rect": (0.0, 0.0, PAGE_W, PAGE_H)}
    old_scan = _write_pdf(tmp_path, "osd_old.pdf", [{"images": [full_scan]}])
    new_scan = _write_pdf(tmp_path, "osd_new.pdf", [{"images": [full_scan]}])
    monkeypatch.setattr(
        engine_mod,
        "render_pdfium_page_gray",
        lambda *a, **k: RenderedPage(
            gray=sample_gray, effective_dpi=300, dpi_clamped=False, pdf_width=PAGE_W, pdf_height=PAGE_H, rotation=0
        ),
    )

    # C1: OSD timeout on new side discards old side's recognized text too
    osd_calls = {"n": 0}

    def _osd_timeout_on_second_doc(cmd, *, input_data, timeout_s, text=False):
        if "--psm" in cmd and cmd[cmd.index("--psm") + 1] == "0":
            osd_calls["n"] += 1
            if osd_calls["n"] >= 2:
                raise OCRTimeoutError("second side OSD timed out")
            return subprocess.CompletedProcess(
                cmd, 0, stdout=b"Rotate: 0\nOrientation confidence: 8.0\n", stderr=b""
            )
        out = (tsv_header + tsv_row) if text else (tsv_header + tsv_row).encode("utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="" if text else b"")

    monkeypatch.setattr(tess_mod, "_run_contained", _osd_timeout_on_second_doc)
    res_osd = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_scan, new_scan)))
    assert res_osd["ocr"]["processing_status"] == "INCOMPLETE"
    assert res_osd["old_document"].get("ocr_lines", []) == []
    assert res_osd["new_document"].get("ocr_lines", []) == []

    # C2: Verify language-probe timeout on new side discards old side's recognized text too
    def _lang_probe_timeout_in_verify(cmd, *, input_data, timeout_s, text=False):
        if "--list-langs" in cmd:
            raise OCRTimeoutError("verify language probe timed out")
        if "--psm" in cmd and cmd[cmd.index("--psm") + 1] == "0":
            # Clear cache right before primary TSV/verify so verify_page_words probes --list-langs
            return subprocess.CompletedProcess(
                cmd, 0, stdout=b"Rotate: 0\nOrientation confidence: 8.0\n", stderr=b""
            )
        tess_mod._LANG_CACHE.clear()
        out = (tsv_header + tsv_row) if text else (tsv_header + tsv_row).encode("utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="" if text else b"")

    monkeypatch.setattr(tess_mod, "_LANG_CACHE", {"tesseract": frozenset({"eng", "vie", "osd"})})
    monkeypatch.setattr(tess_mod, "_run_contained", _lang_probe_timeout_in_verify)
    res_lp = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(old_scan, new_scan)))
    assert res_lp["ocr"]["processing_status"] == "INCOMPLETE"
    assert res_lp["old_document"].get("ocr_lines", []) == []
    assert res_lp["new_document"].get("ocr_lines", []) == []

