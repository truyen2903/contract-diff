"""OCR in the structured PDF comparison API (app/extractors/ocr_bridge.py).

All PDFs are generated in the test (PIL-rendered scans, hand-built digital text PDFs); no network,
no third-party documents. OCR-dependent tests skip cleanly when tesseract is missing.
"""

from __future__ import annotations

import json
import zlib

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

import app.extractors.ocr as ocr_pkg
from app.core import config, jobs
from app.extractors import ocr_bridge
from app.extractors.ocr import is_tesseract_available
from app.main import app
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.services.document_service import document_error

REQUIRES_TESSERACT = pytest.mark.skipif(not is_tesseract_available(), reason="tesseract binary not available")

DPI = 300
PAGE_W, PAGE_H = 595.0, 300.0
LINES_OLD = [
    "1. The total contract value is 125,000,000 VND.",
    "2. Payment is due within 30 days of invoice.",
    "3. This contract is valid until 31/12/2027.",
]
LINES_NEW = [LINES_OLD[0].replace("125,000,000", "175,000,000"), LINES_OLD[1], LINES_OLD[2]]
LINE_Y_PX = [150, 380, 610]


def _font(size_px: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(path, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _scan(lines: list[str]) -> np.ndarray:
    w_px, h_px = int(PAGE_W / 72 * DPI), int(PAGE_H / 72 * DPI)
    canvas = Image.new("L", (w_px, h_px), color=250)
    draw = ImageDraw.Draw(canvas)
    font = _font(46)
    for text, y in zip(lines, LINE_Y_PX):
        draw.text((150, y), text, fill=15, font=font)
    return np.array(canvas, dtype=np.uint8)


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf(pages: list[dict]) -> bytes:
    """pages: {"lines": [...]} for a digital text page or {"image": gray ndarray} for a scanned page."""
    objects: list[bytes | None] = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        if "image" in page:
            gray = page["image"]
            h_px, w_px = gray.shape[:2]
            data = zlib.compress(gray.tobytes(), 6)
            objects.append(
                f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceGray "
                f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode() + data
                + b"\nendstream")
            img_no = len(objects)
            content = f"q {PAGE_W:.2f} 0 0 {PAGE_H:.2f} 0 0 cm /Im1 Do Q".encode()
            resources = f"<< /XObject << /Im1 {img_no} 0 R >> >>"
        else:
            ops = [f"BT /F1 11 Tf 14 TL 60 {PAGE_H - 40:.0f} Td"]
            for i, line in enumerate(page["lines"]):
                ops.append(f"({_escape(line)}) Tj" if i == 0 else f"T* ({_escape(line)}) Tj")
            ops.append("ET")
            content = " ".join(ops).encode("latin-1")
            resources = "<< /Font << /F1 3 0 R >> >>"
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_no = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.0f} {PAGE_H:.0f}] "
                       f"/Resources {resources} /Contents {content_no} 0 R >>".encode())
        kids.append(len(objects))
    objects[1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>").encode()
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


def _write(tmp_path, name: str, pages: list[dict]) -> str:
    path = tmp_path / name
    path.write_bytes(_build_pdf(pages))
    return str(path)


def _compare(old_path: str, new_path: str) -> dict:
    result = jobs.compare_structured_pdf_files(old_path, new_path)
    StructuredComparisonResponse.model_validate(result)  # same trust-boundary validation as the route
    return json.loads(serialize_structured_response(result))


def _nodes(doc: dict) -> dict:
    return {n["node_id"]: n for n in doc["nodes"]}


@REQUIRES_TESSERACT
def test_scanned_vs_scanned_changed_amount_is_detected_flagged_and_located(tmp_path):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _scan(LINES_OLD)}])
    new = _write(tmp_path, "new_scan.pdf", [{"image": _scan(LINES_NEW)}])
    res = _compare(old, new)

    assert "SCANNED_PAGES_OCR" in res["warnings"] and res["needs_review"] is True
    assert res["ocr"]["old_pages"] == [1] and res["ocr"]["new_pages"] == [1]
    assert res["ocr"]["review_required"] is True
    new_doc, old_doc = res["new_document"], res["old_document"]
    assert new_doc["ocr_pages"] == [1] and "SCANNED_PAGES_OCR" in new_doc["warnings"]
    assert "SCANNED_PAGE_OCR" in new_doc["page_warnings"][0]["warnings"]
    assert "OCR_CONTENT_UNVERIFIED" in new_doc["page_warnings"][0]["warnings"]

    # Every OCR line carries source=OCR + confidence, in page points (top-left), inside the page.
    assert new_doc["ocr_lines"]
    for line in new_doc["ocr_lines"]:
        assert line["source"] == "OCR" and line["conf"] is not None
        assert 0 <= line["x0"] < line["x1"] <= PAGE_W and 0 <= line["top"] < line["bottom"] <= PAGE_H

    # The changed amount is detected.
    new_nodes = _nodes(new_doc)
    changed = [r for r in res["alignments"] if r["new_node_id"] and "175,000,000" in new_nodes[r["new_node_id"]]["own_text"]]
    assert changed, [n["own_text"] for n in new_doc["nodes"]]
    row = changed[0]
    assert row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED", "ADDED")
    # ... flagged for review ...
    assert row["needs_review"] is True
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in row["warnings"] and "OCR_CONTENT_UNVERIFIED" in row["warnings"]
    # ... and located with a bbox on the original page, linked to the node.
    ev = [e for e in new_doc["ocr_evidence"] if e["text"] and "175,000,000" in e["text"]]
    assert ev, new_doc["ocr_evidence"]
    ev = ev[0]
    assert ev["critical"] in ("money", "number") and ev["warning"].startswith("OCR_UNVERIFIED ")
    assert ev["node_id"] == row["new_node_id"] and ev["page"] == 1
    expected_top = LINE_Y_PX[0] * 72 / DPI
    assert abs(ev["top"] - expected_top) < 12 and ev["x1"] > ev["x0"]
    page_text_line = new_doc["ocr_lines"][ev["line_index"]]["text"]
    assert "175,000,000" in page_text_line
    # Located OCR_UNVERIFIED strings of the OCR module are kept in the page warnings.
    assert ev["warning"] in new_doc["page_warnings"][0]["warnings"] or "single_reading" in ev["warning"]
    # Every OCR critical token is located (review-required policy).
    for line in new_doc["ocr_lines"]:
        for word in line["words"]:
            if word["critical"]:
                assert any(e["text"] == word["text"] and e["critical"] for e in new_doc["ocr_evidence"])


@REQUIRES_TESSERACT
def test_scanned_vs_digital_unchanged_is_needs_review_not_silently_equal(tmp_path):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _scan(LINES_OLD)}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])
    res = _compare(old, new)
    assert res["ocr"]["old_pages"] == [1] and res["ocr"]["new_pages"] == []
    assert "ocr_pages" not in res["new_document"]  # digital side carries no OCR data
    assert res["needs_review"] is True and "SCANNED_PAGES_OCR" in res["warnings"]
    old_nodes = _nodes(res["old_document"])
    touched = [r for r in res["alignments"] if r["old_node_id"] in old_nodes]
    assert touched
    for row in touched:
        assert row["needs_review"] is True and "OCR_CONTENT_UNVERIFIED" in row["warnings"]
    assert any(r["category"] == "UNCHANGED" for r in touched) or any(r["word_changes"] for r in touched)


@REQUIRES_TESSERACT
def test_hybrid_pdf_ocrs_only_the_scanned_page(tmp_path):
    hybrid = _write(tmp_path, "hybrid.pdf", [{"lines": ["Preamble digital page", "Second digital line here"]},
                                             {"image": _scan(LINES_OLD)}])
    digital = _write(tmp_path, "digital.pdf", [{"lines": ["Preamble digital page", "Second digital line here"]},
                                               {"lines": LINES_OLD}])
    res = _compare(hybrid, digital)
    assert res["ocr"]["old_pages"] == [2]
    old_doc = res["old_document"]
    assert {line["page"] for line in old_doc["ocr_lines"]} == {2}
    assert "SCANNED_PAGE_OCR" not in old_doc["page_warnings"][0]["warnings"]
    assert "SCANNED_PAGE_OCR" in old_doc["page_warnings"][1]["warnings"]
    digital_rows = [r for r in res["alignments"]
                    if r["old_node_id"] and {s["page"] for s in _nodes(old_doc)[r["old_node_id"]]["source_segments"]} == {1}]
    assert all("OCR_CONTENT_UNVERIFIED" not in r["warnings"] for r in digital_rows)
    # The digital page keeps its text layer verbatim.
    assert any("Preamble digital page" in n["own_text"] for n in old_doc["nodes"])


def test_digital_pdfs_unchanged_and_never_reach_ocr(tmp_path, monkeypatch):
    old = _write(tmp_path, "old.pdf", [{"lines": LINES_OLD}])
    new = _write(tmp_path, "new.pdf", [{"lines": LINES_NEW}])

    def _boom(*args, **kwargs):
        raise AssertionError("OCR must not run for digital PDFs")

    monkeypatch.setattr(ocr_pkg, "process_pdf", _boom)
    with_bridge = serialize_structured_response(jobs.compare_structured_pdf_files(old, new))
    monkeypatch.setattr(ocr_bridge, "apply_ocr", lambda *a, **k: {})
    without_bridge = serialize_structured_response(jobs.compare_structured_pdf_files(old, new))
    assert with_bridge == without_bridge
    data = json.loads(with_bridge)
    assert "ocr" not in data and "SCANNED_PAGES_OCR" not in data["warnings"]
    assert all("ocr_pages" not in data[k] for k in ("old_document", "new_document"))


def _blank_ink_scan() -> np.ndarray:
    img = np.full((60, 120), 255, dtype=np.uint8)
    img[20:40, 10:110] = 0
    return img


def test_ocr_page_cap_returns_clear_422(tmp_path):
    many = [{"image": _blank_ink_scan()} for _ in range(11)]
    old = _write(tmp_path, "old_many.pdf", many)
    new = _write(tmp_path, "new_many.pdf", many)
    with pytest.raises(ocr_bridge.OCRPageLimitError) as exc:
        jobs.compare_structured_pdf_files(old, new)
    http = document_error(None, exc.value)
    assert isinstance(http, HTTPException) and http.status_code == 422
    assert http.detail["error_code"] == "OCR_PAGE_LIMIT_EXCEEDED"
    assert str(config.OCR_MAX_PAGES_PER_REQUEST) in http.detail["detail"]

    # Through the real API + worker process.
    client = TestClient(app)
    with open(old, "rb") as fo, open(new, "rb") as fn:
        resp = client.post("/api/v1/comparisons/structured/pdf",
                           files={"old_file": ("old.pdf", fo, "application/pdf"),
                                  "new_file": ("new.pdf", fn, "application/pdf")})
    assert resp.status_code == 422, resp.text
    assert resp.json()["error_code"] == "OCR_PAGE_LIMIT_EXCEEDED"


def test_ocr_failure_becomes_warning_not_500(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])

    def _crash(*args, **kwargs):
        raise RuntimeError("engine exploded")

    monkeypatch.setattr(ocr_pkg, "process_pdf", _crash)
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "FAILED"
    assert {"OCR_FAILED", "SCANNED_PAGES_OCR"} <= set(res["warnings"]) and res["needs_review"] is True
    page_warns = res["old_document"]["page_warnings"][0]["warnings"]
    assert "OCR_FAILED" in page_warns and any(w.startswith("OCR_UNVERIFIED bbox=") for w in page_warns)
    assert res["old_document"]["ocr_evidence"][0]["warning"].startswith("OCR_UNVERIFIED bbox=")


def test_missing_engine_is_a_warning(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: False)
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "FAILED"
    assert "OCR_ENGINE_UNAVAILABLE" in res["old_document"]["page_warnings"][0]["warnings"]


def test_exhausted_ocr_budget_is_explicit_incomplete(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_scan.pdf", [{"image": _blank_ink_scan()}])
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    monkeypatch.setattr(config, "OCR_TOTAL_BUDGET_SECONDS", 0.0)
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in res["warnings"] and res["needs_review"] is True
    assert res["ocr"]["old_pages"] == [1] and res["ocr"]["new_pages"] == [1]


@REQUIRES_TESSERACT
def test_scanned_api_end_to_end(tmp_path):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _scan(LINES_OLD)}])
    new = _write(tmp_path, "new_scan.pdf", [{"image": _scan(LINES_NEW)}])
    client = TestClient(app)
    with open(old, "rb") as fo, open(new, "rb") as fn:
        resp = client.post("/api/v1/comparisons/structured/pdf",
                           files={"old_file": ("old.pdf", fo, "application/pdf"),
                                  "new_file": ("new.pdf", fn, "application/pdf")})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "SCANNED_PAGES_OCR" in data["warnings"] and data["needs_review"] is True
    assert data["ocr"]["processing_status"] in ("COMPLETE", "INCOMPLETE")
    assert data["new_document"]["ocr_evidence"]


# =========================================================================================================
# Fix round 1 (Codex review of 5677e33): failing-first regression tests for P1-1 .. P2-6.
# All PDFs are generated here; no third-party documents.
# =========================================================================================================

import io  # noqa: E402
import os  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import textwrap  # noqa: E402
import time  # noqa: E402

import pdfplumber  # noqa: E402

from app.core.worker import WorkerCrashedError  # noqa: E402
from app.engines.alignment_budget import StructureTooLargeError  # noqa: E402
from app.extractors.ocr.models import OCRDocumentResult, OCRLine, OCRPageResult, OCRWord  # noqa: E402
from app.extractors.pdf_extractor import InvalidPDFError, extract_pdf_lines  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREAMBLE = "AGREEMENT No. 12/2026 between the Seller and the Buyer, under Vietnamese law."


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _build_pdf_ex(pages: list[dict]) -> bytes:
    """Flexible synthetic PDF builder.

    page keys: image (gray ndarray), image_rect (user-space x0,y0,x1,y1; default MediaBox),
    text [(x, y, size, string)], invisible (Tr 3 text), rects [(x, y, w, h)], mediabox, cropbox, rotate,
    clip (wrap text in a page-sized clip path).
    """
    objects: list[bytes | None] = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        mb = page.get("mediabox", (0.0, 0.0, PAGE_W, PAGE_H))
        ops: list[str] = []
        resources = ["/Font << /F1 3 0 R >>"]
        if "image" in page:
            gray = page["image"]
            h_px, w_px = gray.shape[:2]
            data = zlib.compress(gray.tobytes(), 6)
            objects.append(
                f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceGray "
                f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode() + data
                + b"\nendstream")
            resources.append(f"/XObject << /Im1 {len(objects)} 0 R >>")
            ix0, iy0, ix1, iy1 = page.get("image_rect", mb)
            ops.append(f"q {_fmt(ix1 - ix0)} 0 0 {_fmt(iy1 - iy0)} {_fmt(ix0)} {_fmt(iy0)} cm /Im1 Do Q")
        for x, y, w, h in page.get("rects", []):
            ops.append(f"0 g {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re f")
        if page.get("clip"):
            ops.append(f"q {_fmt(mb[0])} {_fmt(mb[1])} {_fmt(mb[2] - mb[0])} {_fmt(mb[3] - mb[1])} re W n")
        tr = 3 if page.get("invisible") else 0
        for x, y, size, s in page.get("text", []):
            ops.append(f"BT {tr} Tr /F1 {_fmt(size)} Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm ({_escape(s)}) Tj ET")
        if page.get("clip"):
            ops.append("Q")
        content = "\n".join(ops).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_no = len(objects)
        extra = ""
        if "cropbox" in page:
            extra += " /CropBox [" + " ".join(_fmt(v) for v in page["cropbox"]) + "]"
        if page.get("rotate"):
            extra += f" /Rotate {int(page['rotate'])}"
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(_fmt(v) for v in mb)}]{extra} "
                        f"/Resources << {' '.join(resources)} >> /Contents {content_no} 0 R >>").encode())
        kids.append(len(objects))
    objects[1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>").encode()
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


def _write_ex(tmp_path, name: str, pages: list[dict]) -> str:
    path = tmp_path / name
    path.write_bytes(_build_pdf_ex(pages))
    return str(path)


def _row_text(res: dict, row: dict) -> str:
    out = []
    for side in ("old", "new"):
        node_id = row.get(f"{side}_node_id")
        if node_id:
            out.append(_nodes(res[f"{side}_document"])[node_id]["own_text"])
    return " | ".join(out)


def _fake_doc(pages: list[OCRPageResult]):
    def _run(path, *, limits=None, only_pages=None, **_kw):
        return OCRDocumentResult(pages=[p for p in pages if only_pages is None or p.page in only_pages],
                                 timing_s=0.0, peak_rss_mb=0.0)
    return _run


def _ocr_page(page: int, lines: list[tuple[str, list[float]]], warnings: list[str], source: str = "OCR",
              width: float = PAGE_W, height: float = PAGE_H) -> OCRPageResult:
    out_lines = []
    for text, bbox in lines:
        words, x = [], bbox[0]
        step = (bbox[2] - bbox[0]) / max(1, len(text.split()))
        for token in text.split():
            critical = "money" if any(ch.isdigit() for ch in token) else None
            words.append(OCRWord(text=token, bbox=[x, bbox[1], x + step - 2, bbox[3]], conf=88.0,
                                 source="OCR" if source == "OCR" else "PDF_TEXT", critical=critical))
            x += step
        out_lines.append(OCRLine(text=text, bbox=list(bbox), words=words))
    return OCRPageResult(page=page, width=width, height=height, rotation=0, source=source,
                         text="\n".join(t for t, _ in lines), lines=out_lines, warnings=list(warnings))


# ---------------------------------------------------------------------------------------------------------
# P1-1: a text layer must not hide a changed raster amount.
# ---------------------------------------------------------------------------------------------------------


def test_p1_1_module_cross_check_that_cannot_run_is_an_explicit_warning(tmp_path, monkeypatch):
    from app.extractors.ocr import pipeline as pipeline_mod

    path = _write_ex(tmp_path, "clip.pdf", [{"text": [(60.0, 250.0, 11.0, LINES_OLD[0])], "clip": True}])
    monkeypatch.setattr(pipeline_mod, "is_tesseract_available", lambda *a, **k: False)
    page = pipeline_mod.process_pdf(path).pages[0]
    assert page.source == "PDF_TEXT"
    assert any(w.startswith("PDF_TEXT_VISIBILITY_UNCONFIRMED") for w in page.warnings), page.warnings
    assert "OCR_CROSS_CHECK_UNAVAILABLE" in page.warnings, page.warnings
    assert any(w.startswith("OCR_UNVERIFIED bbox=") and "cross_check_unavailable" in w for w in page.warnings)


# ---------------------------------------------------------------------------------------------------------
# P1-2: inherited BLAS/OpenMP thread settings must not crash the production worker.
# ---------------------------------------------------------------------------------------------------------


@REQUIRES_TESSERACT
def test_p1_2_real_worker_survives_inherited_blas_thread_settings(monkeypatch):
    from app.services.structured_comparison_service import run_structured

    for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENCV_FOR_THREADS_NUM"):
        monkeypatch.setenv(name, "32")
    old = io.BytesIO(_build_pdf([{"image": _scan(LINES_OLD)}]))
    new = io.BytesIO(_build_pdf([{"image": _scan(LINES_NEW)}]))
    try:
        res = run_structured(jobs.compare_structured_pdf_files, files=[old, new], names={"old": "o", "new": "n"})
    except WorkerCrashedError as error:  # pragma: no cover - the failure being fixed
        pytest.fail(f"worker crashed with inherited thread settings: {error!r}")
    assert res["ocr"]["old_pages"] == [1] and res["ocr"]["new_pages"] == [1]


def test_p1_2_ocr_children_and_import_get_single_threaded_env(monkeypatch):
    from app.extractors.ocr import sandbox

    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "32")
    monkeypatch.setenv("OMP_NUM_THREADS", "32")
    env = sandbox.child_env()
    for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "MKL_NUM_THREADS",
                 "OPENCV_FOR_THREADS_NUM"):
        assert env[name] == "1", name
    target: dict = {"OPENBLAS_NUM_THREADS": "32"}
    sandbox.force_single_thread_env(target)
    assert target["OPENBLAS_NUM_THREADS"] == "1" and target["OMP_NUM_THREADS"] == "1"


def test_p1_2_ocr_import_failure_is_a_warning_not_500(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])
    monkeypatch.setitem(sys.modules, "app.extractors.ocr", None)  # any import of the package now fails
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "FAILED"
    page_warns = res["old_document"]["page_warnings"][0]["warnings"]
    assert "OCR_FAILED" in page_warns and "OCR_ENGINE_UNAVAILABLE" in page_warns
    assert any(w.startswith("OCR_UNVERIFIED bbox=") and "ocr_init_failed" in w for w in page_warns)


# ---------------------------------------------------------------------------------------------------------
# P1-3: OCR subprocesses are contained from the OCR side.
# ---------------------------------------------------------------------------------------------------------

_PROBE = textwrap.dedent("""
    import ctypes, json, resource
    libc = ctypes.CDLL(None, use_errno=True)
    sig = ctypes.c_int(0)
    libc.prctl(2, ctypes.byref(sig), 0, 0, 0)  # PR_GET_PDEATHSIG
    print(json.dumps({"as": resource.getrlimit(resource.RLIMIT_AS), "cpu": resource.getrlimit(resource.RLIMIT_CPU),
                      "core": resource.getrlimit(resource.RLIMIT_CORE), "pdeathsig": sig.value}))
""")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux containment")
def test_p1_3_children_get_rlimits_and_parent_death_signal():
    from app.extractors.ocr import sandbox

    proc = sandbox.contained_popen([sys.executable, "-I", "-c", _PROBE], as_bytes=300 << 20, cpu_seconds=7,
                                   stdout=subprocess.PIPE)
    out, _ = proc.communicate(timeout=20)
    data = json.loads(out)
    assert data["as"] == [300 << 20, 300 << 20]
    assert data["cpu"][0] == 7 and data["cpu"][1] <= 8
    assert data["core"] == [0, 0]
    assert data["pdeathsig"] == int(signal.SIGKILL)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux containment")
def test_p1_3_children_die_when_the_worker_dies(tmp_path):
    script = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {REPO_ROOT!r})
        from app.extractors.ocr import sandbox
        p = sandbox.contained_popen(["sleep", "41.5"], as_bytes=64 << 20, cpu_seconds=60)
        print(p.pid, flush=True)
        time.sleep(60)
    """)
    parent = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        child_pid = int(parent.stdout.readline().strip())
        os.kill(child_pid, 0)  # alive while the parent lives
        parent.send_signal(signal.SIGKILL)  # what the RSS watchdog / hard timeout does to the worker
        parent.wait(timeout=10)
        deadline = time.monotonic() + 5.0
        alive = True
        while time.monotonic() < deadline:
            try:
                with open(f"/proc/{child_pid}/stat", encoding="ascii") as fh:
                    alive = fh.read().split()[2] != "Z"
            except OSError:
                alive = False
            if not alive:
                break
            time.sleep(0.05)
        assert not alive, "OCR child survived the death of its worker"
    finally:
        if parent.poll() is None:
            parent.kill()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux containment")
def test_p1_3_tesseract_call_has_hard_timeout_and_is_killed(tmp_path):
    from app.extractors.ocr import tesseract as tess_mod
    from app.extractors.ocr.limits import OCRTimeoutError

    marker = "43.217"
    fake = tmp_path / "fake-tesseract"
    fake.write_text(f"#!/bin/sh\nexec sleep {marker}\n")
    fake.chmod(0o755)
    t0 = time.monotonic()
    with pytest.raises(OCRTimeoutError):
        tess_mod.run_tesseract_tsv(np.full((40, 40), 255, dtype=np.uint8), lang="eng", timeout_s=0.6,
                                   binary=str(fake))
    assert time.monotonic() - t0 < 3.0
    time.sleep(0.2)
    leftovers = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    if marker.encode() in fh.read():
                        leftovers.append(pid)
            except OSError:
                pass
    assert not leftovers, f"timed-out OCR child still running: {leftovers}"


@REQUIRES_TESSERACT
def test_p1_3_one_contained_child_at_a_time_within_the_worker_memory_budget(tmp_path):
    from app.extractors.ocr import render as render_mod
    from app.extractors.ocr import sandbox

    old = _write(tmp_path, "old_scan.pdf", [{"image": _scan(LINES_OLD)}])
    new = _write(tmp_path, "new_scan.pdf", [{"image": _scan(LINES_NEW)}])
    sandbox.reset_stats()
    res = _compare(old, new)
    assert res["ocr"]["old_pages"] == [1]
    stats = sandbox.stats()
    assert stats["children"] >= 2, stats  # at least one render and one tesseract child
    assert stats["peak_active"] == 1, stats
    assert stats["uncapped"] == 0, stats
    assert stats["max_rss_plus_cap"] <= config.OCR_CHILD_MEMORY_BUDGET_BYTES, stats
    # the PDFium child does not linger between calls (no idle child outside the accounting)
    proc = render_mod._RENDER_WORKER._proc
    assert proc is None or proc.poll() is not None


def test_p1_3_child_memory_cap_is_enforced_and_failure_degrades_to_warnings(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _scan(LINES_OLD)}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    # 24 MiB is far below what the PDFium child needs: it must die inside its own limit, not grow outside it.
    monkeypatch.setattr(config, "OCR_CHILD_MAX_AS_BYTES", 24 << 20)
    monkeypatch.setattr(config, "OCR_CHILD_MIN_AS_BYTES", 16 << 20)
    res = _compare(old, new)
    page_warns = res["old_document"]["page_warnings"][0]["warnings"]
    assert res["ocr"]["processing_status"] in ("INCOMPLETE", "FAILED")
    assert "OCR_LOW_QUALITY_PAGE" in page_warns
    assert any(w.startswith("OCR_UNVERIFIED bbox=") for w in page_warns)
    assert all(r["needs_review"] for r in res["alignments"] if r["old_node_id"])


# ---------------------------------------------------------------------------------------------------------
# P2-4: coordinates use exactly pdfplumber's digital convention (MediaBox origin, CropBox, /Rotate).
# ---------------------------------------------------------------------------------------------------------

_MB = (10.0, 20.0, 605.0, 320.0)
_CB = (25.0, 30.0, 590.0, 310.0)


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_p2_4_module_offsets_match_pdfplumber_coordinates_exactly(tmp_path, rotate):
    from app.extractors.ocr.geometry import displayed_bbox_to_unrotated, get_unrotated_cropbox_info

    user_rects = [(60.0, 200.0, 80.0, 14.0), (300.0, 60.0, 30.0, 40.0)]
    path = _write_ex(tmp_path, f"r{rotate}.pdf", [{"mediabox": _MB, "cropbox": _CB, "rotate": rotate,
                                                   "rects": user_rects}])
    cx0, cy0, cx1, cy1 = _CB
    with pdfplumber.open(path) as pdf:
        pl_page = pdf.pages[0]
        width, height, rot, off_x, off_y = get_unrotated_cropbox_info(pl_page)
        assert (round(width, 3), round(height, 3), rot) == (cx1 - cx0, cy1 - cy0, rotate)
        plumber = sorted((round(r["x0"], 3), round(r["top"], 3), round(r["x1"], 3), round(r["bottom"], 3))
                         for r in pl_page.rects)
    module = []
    for x, y, w, h in user_rects:
        unrot = [x - cx0, cy1 - (y + h), x + w - cx0, cy1 - y]  # PDFium raster space of the OCR module
        module.append(tuple(round(v, 3) for v in ocr_bridge._to_displayed(unrot, width, height, rot, off_x, off_y)))
        back = displayed_bbox_to_unrotated([module[-1][0] - off_x, module[-1][1] - off_y,
                                            module[-1][2] - off_x, module[-1][3] - off_y], width, height, rot)
        assert [round(v, 3) for v in back] == [round(v, 3) for v in unrot]
    assert sorted(module) == plumber


# ---------------------------------------------------------------------------------------------------------
# P2-5: budget expiry / verification timeouts give INCOMPLETE; module timeouts are not FAILED.
# ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("warning", ["VERIFICATION_PASS_DEGRADED", "VERIFICATION_TIMEOUT_DEGRADED",
                                     "OCR_UNVERIFIED line=1 word=6 ocr_needs_review verification_timeout"])
def test_p2_5_verification_timeouts_give_incomplete(tmp_path, monkeypatch, warning):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])
    fake = _ocr_page(1, [(LINES_OLD[0], [36.0, 36.0, 400.0, 48.0])], ["OCR_CONTENT_UNVERIFIED", warning])
    monkeypatch.setattr(ocr_pkg, "process_pdf", _fake_doc([fake]))
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "INCOMPLETE", res["ocr"]
    assert "OCR_INCOMPLETE" in res["warnings"] and "OCR_INCOMPLETE" in res["old_document"]["warnings"]


def test_p2_5_module_timeout_is_incomplete_not_failed(tmp_path, monkeypatch):
    from app.extractors.ocr.limits import OCRTimeoutError

    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    new = _write(tmp_path, "new_digital.pdf", [{"lines": LINES_OLD}])

    def _timeout(*a, **k):
        raise OCRTimeoutError("OCR timeout exceeded during total")

    monkeypatch.setattr(ocr_pkg, "process_pdf", _timeout)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    res = _compare(old, new)
    assert res["ocr"]["processing_status"] == "INCOMPLETE", res["ocr"]
    page_warns = res["old_document"]["page_warnings"][0]["warnings"]
    assert "OCR_INCOMPLETE" in page_warns and "OCR_FAILED" not in page_warns


# ---------------------------------------------------------------------------------------------------------
# P2-6: digital error precedence -- the old document's errors come first (as at 99c6d24).
# ---------------------------------------------------------------------------------------------------------


def test_p2_6_old_document_error_precedes_new_document_error(tmp_path, monkeypatch):
    old = _write(tmp_path, "old.pdf", [{"lines": LINES_OLD}])
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nthis is not a pdf\n")
    monkeypatch.setattr(config, "MAX_STRUCTURE_NODES", 0)  # any parsed document exceeds it
    with pytest.raises(StructureTooLargeError) as exc:
        jobs.compare_structured_pdf_files(old, str(bad))
    assert getattr(exc.value, "side", None) == "old"
    # sanity: the new document is invalid on its own
    monkeypatch.setattr(config, "MAX_STRUCTURE_NODES", 3000)
    with pytest.raises(InvalidPDFError) as exc2:
        jobs.compare_structured_pdf_files(old, str(bad))
    assert getattr(exc2.value, "side", None) == "new"


def test_p2_6_old_side_error_first_even_when_old_needs_ocr(tmp_path, monkeypatch):
    old = _write(tmp_path, "old_scan.pdf", [{"image": _blank_ink_scan()}])
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nthis is not a pdf\n")
    fake = _ocr_page(1, [(LINES_OLD[0], [36.0, 36.0, 400.0, 48.0]), (LINES_OLD[1], [36.0, 90.0, 400.0, 102.0])],
                     ["OCR_CONTENT_UNVERIFIED"])
    monkeypatch.setattr(ocr_pkg, "process_pdf", _fake_doc([fake]))
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    monkeypatch.setattr(config, "MAX_STRUCTURE_NODES", 0)  # any parsed document exceeds it
    with pytest.raises(StructureTooLargeError) as exc:
        jobs.compare_structured_pdf_files(old, str(bad))
    assert getattr(exc.value, "side", None) == "old"


# =========================================================================================================
# Fix round 2 (design change after Codex review of 3a36d35):
# - Digital pages with embedded images: never OCR, deterministic embedded-image hash comparison.
# - Scanned pages: upfront static budget selection + atomic discard-on-timeout determinism.
# - Containment fail-closed prctl + bounded Tesseract stdout/stderr transfers; P2-5 & P2-6 remainders.
# All fixtures are purely synthetic.
# =========================================================================================================


def _raster_box_image(text: str, w_px: int = 580, h_px: int = 216) -> np.ndarray:
    canvas = Image.new("L", (w_px, h_px), color=252)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([(4, 4), (w_px - 5, h_px - 5)], outline=40, width=2)
    draw.text((22, h_px // 3), text, fill=12, font=_font(40))
    return np.array(canvas, dtype=np.uint8)


def _decorative_logo_image(w_px: int = 418, h_px: int = 240) -> np.ndarray:
    """Text-free synthetic logo made from an ellipse and a triangle (209x120 pt = 14.05% of 595x300 pt)."""
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    draw.ellipse([(18, 24), (200, 216)], outline=20, width=14)
    draw.polygon([(235, 214), (320, 28), (402, 214)], outline=20, fill=235)
    draw.line([(262, 152), (375, 152)], fill=20, width=12)
    return np.array(canvas, dtype=np.uint8)


def _stamp_2026_image(w_px: int = 260, h_px: int = 130) -> np.ndarray:
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([(8, 8), (w_px - 9, h_px - 9)], radius=14, outline=30, width=5)
    draw.text((48, 34), "2026", fill=25, font=_font(52))
    return np.array(canvas, dtype=np.uint8)


def _build_digital_with_images_pdf(pages: list[dict]) -> bytes:
    """Build synthetic PDFs with 0..N XObject images (with optional SMask) + visible digital text lines."""
    objects: list[bytes | None] = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                                   b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        mb = page.get("mediabox", (0.0, 0.0, PAGE_W, PAGE_H))
        ops: list[str] = []
        xobjs: list[str] = []
        for idx, img_spec in enumerate(page.get("images", []), start=1):
            gray = img_spec["data"]
            h_px, w_px = gray.shape[:2]
            smask_entry = ""
            if "smask" in img_spec and img_spec["smask"] is not None:
                sm = img_spec["smask"]
                sh, sw = sm.shape[:2]
                sdata = zlib.compress(sm.tobytes(), 6)
                objects.append(
                    f"<< /Type /XObject /Subtype /Image /Width {sw} /Height {sh} /ColorSpace /DeviceGray "
                    f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(sdata)} >>\nstream\n".encode()
                    + sdata + b"\nendstream"
                )
                smask_entry = f" /SMask {len(objects)} 0 R"
            data = zlib.compress(gray.tobytes(), 6)
            objects.append(
                f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace /DeviceGray "
                f"/BitsPerComponent 8{smask_entry} /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode()
                + data + b"\nendstream"
            )
            xobjs.append(f"/Im{idx} {len(objects)} 0 R")
            ix0, iy0, ix1, iy1 = img_spec["rect"]
            ops.append(f"q {_fmt(ix1 - ix0)} 0 0 {_fmt(iy1 - iy0)} {_fmt(ix0)} {_fmt(iy0)} cm /Im{idx} Do Q")
        if page.get("lines"):
            tx = float(page.get("text_x", 60.0))
            ty = float(page.get("text_y", mb[3] - 40.0))
            ops.append(f"BT /F1 11 Tf 14 TL {_fmt(tx)} {_fmt(ty)} Td")
            for i, line in enumerate(page["lines"]):
                ops.append(f"({_escape(line)}) Tj" if i == 0 else f"T* ({_escape(line)}) Tj")
            ops.append("ET")
        for x, y, size, s in page.get("text", []):
            ops.append(f"BT /F1 {_fmt(size)} Tf 1 0 0 1 {_fmt(x)} {_fmt(y)} Tm ({_escape(s)}) Tj ET")
        res_parts = ["/Font << /F1 3 0 R >>"]
        if xobjs:
            res_parts.append("/XObject << " + " ".join(xobjs) + " >>")
        content = "\n".join(ops).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_no = len(objects)
        extra = ""
        if "cropbox" in page:
            extra += " /CropBox [" + " ".join(_fmt(v) for v in page["cropbox"]) + "]"
        if page.get("rotate"):
            extra += f" /Rotate {int(page['rotate'])}"
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(_fmt(v) for v in mb)}]{extra} "
                        f"/Resources << {' '.join(res_parts)} >> /Contents {content_no} 0 R >>").encode())
        kids.append(len(objects))
    objects[1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>").encode()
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


def _write_digital_imgs(tmp_path, name: str, pages: list[dict]) -> str:
    path = tmp_path / name
    path.write_bytes(_build_digital_with_images_pdf(pages))
    return str(path)


STRUCTURED_CLAUSES = [
    "Article 1. Payment and Term",
    "1.1 The total contract value is 125,000,000 VND.",
    "1.2 Payment is due within 30 days of invoice.",
    "1.3 This contract is valid until 31/12/2027.",
]


def test_fix2_static_ocr_budget_selects_pages_up_front_and_skips_overflow_deterministically(tmp_path, monkeypatch):
    """Requirement 3a: static cost estimate decides the OCR page set up front; pages that do not fit are never
    OCRed and get deterministic INCOMPLETE warnings + needs_review=True."""
    pages = [{"image": _blank_ink_scan()}, {"image": _blank_ink_scan()}, {"image": _blank_ink_scan()}]
    old = _write(tmp_path, "old3.pdf", pages)
    new = _write(tmp_path, "new3.pdf", pages)

    seen_calls: list[set[int]] = []

    def _fake_ocr(path, *, limits=None, only_pages=None, **_kw):
        asked = set(only_pages or ())
        seen_calls.append(asked)
        return OCRDocumentResult(
            pages=[_ocr_page(p, [(f"{p}. Clause {p} text", [36.0, 36.0, 360.0, 48.0])], ["OCR_CONTENT_UNVERIFIED"])
                   for p in sorted(asked)],
            timing_s=0.0, peak_rss_mb=0.0,
        )

    monkeypatch.setattr(ocr_pkg, "process_pdf", _fake_ocr)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)
    # Budget enough for 2 small scan pages statically, not all 6 pages across old+new.
    monkeypatch.setattr(config, "OCR_TOTAL_BUDGET_SECONDS", 3.0)

    runs = [serialize_structured_response(jobs.compare_structured_pdf_files(old, new)) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    assert seen_calls, "expected planned subset to run OCR"
    assert all(len(c) < 3 for c in seen_calls), f"unfitted pages should not be sent to OCR: {seen_calls}"
    res = json.loads(runs[0])
    assert res["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in res["warnings"] and res["needs_review"] is True
    assert res["ocr"]["old_pages"] == [1, 2, 3] and res["ocr"]["new_pages"] == [1, 2, 3]


def test_fix2_deadline_near_scan_pair_discards_partial_ocr_and_is_byte_identical_across_runs(tmp_path, monkeypatch):
    """Codex probe 4 (Requirement 3b): if runtime OCR budget expires at DIFFERENT progress points across runs
    (e.g. Run 1 finishes old+page1 of new before timeout, Run 2 hits verification timeout on page 1, Run 3 raises
    OCRTimeoutError immediately), partial OCR text is discarded and all runs return byte-identical output."""
    from app.extractors.ocr.limits import OCRTimeoutError

    scan_pages_old = [{"image": _scan(LINES_OLD)}, {"image": _scan(LINES_OLD)}]
    scan_pages_new = [{"image": _scan(LINES_NEW)}, {"image": _scan(LINES_NEW)}]
    old = _write(tmp_path, "old_near.pdf", scan_pages_old)
    new = _write(tmp_path, "new_near.pdf", scan_pages_new)
    monkeypatch.setattr(ocr_pkg, "is_tesseract_available", lambda *a, **k: True)

    # Run 1: old finishes completely; new finishes page 1 with changed amount and times out on page 2.
    def _run1(path, *, limits=None, only_pages=None, **_kw):
        if path == old:
            return OCRDocumentResult(pages=[
                _ocr_page(1, [(LINES_OLD[0], [36.0, 36.0, 420.0, 48.0])], ["OCR_CONTENT_UNVERIFIED"]),
                _ocr_page(2, [(LINES_OLD[1], [36.0, 36.0, 420.0, 48.0])], ["OCR_CONTENT_UNVERIFIED"]),
            ], timing_s=0.1, peak_rss_mb=1.0)
        return OCRDocumentResult(pages=[
            _ocr_page(1, [(LINES_NEW[0], [36.0, 36.0, 420.0, 48.0])], ["OCR_CONTENT_UNVERIFIED"]),
            _ocr_page(2, [], ["OCR_CONTENT_UNVERIFIED", "OCR_DOCUMENT_TIMEOUT_DEGRADED", "EMPTY_RESULT",
                              "OCR_UNVERIFIED bbox=[0.00,0.00,595.00,300.00] document_timeout_unprocessed_page"]),
        ], timing_s=0.1, peak_rss_mb=1.0)

    # Run 2: old degrades during verification pass on page 1; new raises OCRTimeoutError.
    def _run2(path, *, limits=None, only_pages=None, **_kw):
        if path == old:
            return OCRDocumentResult(pages=[
                _ocr_page(1, [(LINES_OLD[0], [36.0, 36.0, 420.0, 48.0])],
                          ["OCR_CONTENT_UNVERIFIED", "VERIFICATION_PASS_DEGRADED"]),
                _ocr_page(2, [(LINES_OLD[1], [36.0, 36.0, 420.0, 48.0])], ["OCR_CONTENT_UNVERIFIED"]),
            ], timing_s=0.1, peak_rss_mb=1.0)
        raise OCRTimeoutError("OCR timeout exceeded during total")

    # Run 3: old immediately raises OCRTimeoutError on page 1 before any text is recognized.
    def _run3(path, *, limits=None, only_pages=None, **_kw):
        raise OCRTimeoutError("OCR deadline exceeded")

    outputs = []
    for fn in (_run1, _run2, _run3):
        monkeypatch.setattr(ocr_pkg, "process_pdf", fn)
        outputs.append(serialize_structured_response(jobs.compare_structured_pdf_files(old, new)))

    assert outputs[0] == outputs[1] == outputs[2]
    data = json.loads(outputs[0])
    assert data["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in data["warnings"] and data["needs_review"] is True
    # Partial OCR text ("175,000,000" / "125,000,000") was discarded rather than partially merged.
    for side in ("old_document", "new_document"):
        assert data[side].get("ocr_lines", []) == []
        assert all("175,000,000" not in n["own_text"] and "125,000,000" not in n["own_text"]
                   for n in data[side]["nodes"])


@REQUIRES_TESSERACT
def test_fix2_real_tesseract_deadline_near_scan_pair_is_byte_identical_across_runs(tmp_path, monkeypatch):
    """Real Tesseract end-to-end determinism on a multi-page scan pair under a tight runtime deadline:
    even when wall-clock OCR gets cut off mid-batch, all 3 runs discard partial OCR and return byte-identical JSON."""
    four_old = [{"image": _scan(LINES_OLD)} for _ in range(4)]
    four_new = [{"image": _scan(LINES_NEW)} for _ in range(4)]
    old = _write(tmp_path, "real_near_old.pdf", four_old)
    new = _write(tmp_path, "real_near_new.pdf", four_new)
    # Leaves ~2.6 s runtime OCR budget (> 1.0 s per side so Tesseract actually starts, < ~8 s needed for 8 pages)
    monkeypatch.setattr(config, "COMPARISON_TIMEOUT_SECONDS", 8.6)
    monkeypatch.setattr(config, "OCR_RESERVE_SECONDS", 5.0)

    runs = [serialize_structured_response(jobs.compare_structured_pdf_files(old, new)) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    data = json.loads(runs[0])
    assert data["ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_INCOMPLETE" in data["warnings"] and data["needs_review"] is True
    assert data["old_document"].get("ocr_lines", []) == [] and data["new_document"].get("ocr_lines", []) == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux containment")
def test_fix2_p1_3_prctl_failure_or_unavailable_fails_closed_before_exec(tmp_path, monkeypatch):
    """Codex probe 5 (Requirement 4a): if prctl fails (returns -1) or is unavailable (None) on Linux, the child
    must exit before exec and never execute the target command."""
    from app.extractors.ocr import sandbox

    sentinel_fail = tmp_path / "ran_on_prctl_error.txt"
    monkeypatch.setattr(sandbox, "_prctl", lambda *a: -1)
    proc1 = sandbox.contained_popen(
        [sys.executable, "-I", "-c", f"open({str(sentinel_fail)!r}, 'w').write('ran')"],
        as_bytes=256 << 20, cpu_seconds=5, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    out1, _ = proc1.communicate(timeout=10)
    assert proc1.returncode != 0
    assert out1 == b"" and not sentinel_fail.exists(), "child executed despite prctl returning -1!"

    sentinel_none = tmp_path / "ran_on_prctl_missing.txt"
    monkeypatch.setattr(sandbox, "_prctl", None)
    proc2 = sandbox.contained_popen(
        [sys.executable, "-I", "-c", f"open({str(sentinel_none)!r}, 'w').write('ran')"],
        as_bytes=256 << 20, cpu_seconds=5, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    out2, _ = proc2.communicate(timeout=10)
    assert proc2.returncode != 0
    assert out2 == b"" and not sentinel_none.exists(), "child executed despite prctl being unavailable!"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux containment")
def test_fix2_p1_3_tesseract_stdout_and_stderr_transfers_are_bounded_and_reserved(tmp_path, monkeypatch):
    """Requirement 4b: Tesseract stdout/stderr pipe reads are hard-bounded in the parent and included in the
    memory reserve passed to child_as_limit."""
    from app.extractors.ocr import sandbox
    from app.extractors.ocr import tesseract as tess_mod

    monkeypatch.setattr(config, "OCR_TESSERACT_MAX_STDOUT_BYTES", 32 * 1024)
    monkeypatch.setattr(config, "OCR_TESSERACT_MAX_STDERR_BYTES", 8 * 1024)
    monkeypatch.setattr(tess_mod, "_LANG_CACHE", {})

    flood_out = tmp_path / "fake-tess-stdout"
    flood_out.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"--list-langs\" ]; then printf 'List of available languages\\neng\\n'; exit 0; fi\n"
        "dd if=/dev/zero bs=1024 count=256 2>/dev/null | tr '\\0' 'A'\n"
    )
    flood_out.chmod(0o755)
    with pytest.raises(tess_mod.TesseractOutputLimitError):
        tess_mod.run_tesseract_tsv(np.full((32, 32), 255, dtype=np.uint8), lang="eng", timeout_s=5.0,
                                   binary=str(flood_out))

    flood_err = tmp_path / "fake-tess-stderr"
    flood_err.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"--list-langs\" ]; then printf 'List of available languages\\neng\\n'; exit 0; fi\n"
        "dd if=/dev/zero bs=1024 count=64 2>/dev/null | tr '\\0' 'E' >&2\n"
        "exit 1\n"
    )
    flood_err.chmod(0o755)
    with pytest.raises(tess_mod.TesseractOutputLimitError):
        tess_mod.run_tesseract_tsv(np.full((32, 32), 255, dtype=np.uint8), lang="eng", timeout_s=5.0,
                                   binary=str(flood_err))

    reserves_seen: list[int] = []
    orig_limit = sandbox.child_as_limit

    def _spy_limit(reserve_bytes: int = 0):
        reserves_seen.append(int(reserve_bytes))
        return orig_limit(reserve_bytes)

    ok_tess = tmp_path / "fake-tess-ok"
    ok_tess.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"--list-langs\" ]; then printf 'List of available languages\\neng\\n'; exit 0; fi\n"
        "cat >/dev/null\n"
        "printf 'level\\tpage_num\\tblock_num\\tpar_num\\tline_num\\tword_num\\tleft\\ttop\\twidth\\theight\\tconf\\ttext\\n'\n"
    )
    ok_tess.chmod(0o755)
    monkeypatch.setattr(sandbox, "child_as_limit", _spy_limit)
    tess_mod.run_tesseract_tsv(np.full((32, 32), 255, dtype=np.uint8), lang="eng", timeout_s=5.0, binary=str(ok_tess))
    min_expected = 2 * (32 * 1024) + 2 * (8 * 1024) + (16 << 20)
    assert reserves_seen and max(reserves_seen) >= min_expected, (reserves_seen, min_expected)


def test_fix2_p2_5_cross_check_recomputes_timeout_after_preview_render(monkeypatch):
    """Requirement 5b: _cross_check_text_layer must recompute its Tesseract allowance AFTER get_preview()."""
    from app.extractors.ocr import limits as limits_mod
    from app.extractors.ocr import pipeline as pipeline_mod
    from app.extractors.ocr.limits import DeadlineTracker, OCRLimits

    clock = {"t": 100.0}
    monkeypatch.setattr(limits_mod.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(pipeline_mod, "is_tesseract_available", lambda *a, **k: True)

    seen_timeouts: list[float] = []

    def _spy_tsv(img, **kw):
        seen_timeouts.append(float(kw["timeout_s"]))
        return []

    monkeypatch.setattr(pipeline_mod, "run_tesseract_tsv", _spy_tsv)
    dw = OCRWord(text="125,000,000", bbox=[60.0, 40.0, 160.0, 54.0], conf=None, source="PDF_TEXT", critical="money")
    dln = OCRLine(text="125,000,000", bbox=[60.0, 40.0, 160.0, 54.0], words=[dw])

    # Case A: 1.8s left before preview, preview consumes 1.1s -> Tesseract must get <= 0.7s, NOT stale 1.8s.
    tracker_a = DeadlineTracker(total_timeout_s=1.8, page_timeout_s=1.8)
    tracker_a.start_page(1.8)

    def _slow_preview_a():
        clock["t"] += 1.1
        return np.full((80, 160), 255, dtype=np.uint8), None

    pipeline_mod._cross_check_text_layer(
        [dln], None, _slow_preview_a, width_pt=PAGE_W, height_pt=PAGE_H,
        limits=OCRLimits(), deadline=tracker_a, lang="eng", binary="tesseract",
    )
    assert seen_timeouts and seen_timeouts[-1] <= 0.75, f"stale pre-preview allowance passed: {seen_timeouts}"

    # Case B: 1.6s left before preview, preview consumes 1.5s (leaving 0.1s < 0.5s) -> skips TSV with timeout warning.
    seen_timeouts.clear()
    tracker_b = DeadlineTracker(total_timeout_s=1.6, page_timeout_s=1.6)
    tracker_b.start_page(1.6)

    def _slow_preview_b():
        clock["t"] += 1.5
        return np.full((80, 160), 255, dtype=np.uint8), None

    warns_b = pipeline_mod._cross_check_text_layer(
        [dln], None, _slow_preview_b, width_pt=PAGE_W, height_pt=PAGE_H,
        limits=OCRLimits(), deadline=tracker_b, lang="eng", binary="tesseract",
    )
    assert seen_timeouts == [], f"should not launch Tesseract with exhausted post-preview budget: {seen_timeouts}"
    assert "OCR_CROSS_CHECK_UNAVAILABLE" in warns_b and "OCR_PAGE_TIMEOUT_DEGRADED" in warns_b, warns_b


def test_fix2_p2_6_old_structure_error_precedes_new_side_ocr_page_limit(tmp_path, monkeypatch):
    """Codex probe 7 (Requirement 6): with MAX_STRUCTURE_NODES=0 and OCR_MAX_PAGES_PER_REQUEST=1, an old PDF
    carrying digital clauses and an image (14.05% embedded logo OR 100% full-page raster) must raise old-side
    StructureTooLargeError before the new two-scan PDF triggers OCRPageLimitError."""
    monkeypatch.setattr(config, "MAX_STRUCTURE_NODES", 0)
    monkeypatch.setattr(config, "OCR_MAX_PAGES_PER_REQUEST", 1)
    two_scans_new = _write(tmp_path, "two_scans_new.pdf", [{"image": _blank_ink_scan()}, {"image": _blank_ink_scan()}])

    old_logo = _write_digital_imgs(tmp_path, "old_logo.pdf", [
        {"lines": LINES_OLD, "images": [{"data": _decorative_logo_image(), "rect": (360.0, 165.0, 569.0, 285.0)}]},
    ])
    with pytest.raises(StructureTooLargeError) as exc_a:
        jobs.compare_structured_pdf_files(old_logo, two_scans_new)
    assert getattr(exc_a.value, "side", None) == "old"

    old_full_raster = _write_ex(tmp_path, "old_full.pdf", [
        {"image": _blank_ink_scan(), "text": [(60.0, 250.0, 11.0, LINES_OLD[0]), (60.0, 210.0, 11.0, LINES_OLD[1])]},
    ])
    with pytest.raises(StructureTooLargeError) as exc_b:
        jobs.compare_structured_pdf_files(old_full_raster, two_scans_new)
    assert getattr(exc_b.value, "side", None) == "old"


def test_ocr_switched_off_by_default_leaves_scanned_page_flagged_and_never_runs_ocr(tmp_path, monkeypatch):
    monkeypatch.delenv(config.OCR_ENABLED_ENV, raising=False)
    hybrid = _write(tmp_path, "hybrid.pdf", [{"lines": ["Preamble digital page", "Second digital line here"]},
                                             {"image": _scan(LINES_OLD)}])
    digital = _write(tmp_path, "digital.pdf", [{"lines": ["Preamble digital page", "Second digital line here"]},
                                               {"lines": LINES_OLD}])

    def _boom(*args, **kwargs):
        raise AssertionError("OCR must not run while switched off")

    monkeypatch.setattr(ocr_bridge, "apply_ocr", _boom)
    res = _compare(hybrid, digital)
    assert "ocr" not in res and "SCANNED_PAGES_OCR" not in res["warnings"]
    old_doc = res["old_document"]
    assert "ocr_lines" not in old_doc or not old_doc["ocr_lines"]
    assert "EMPTY_OR_SCANNED_PAGE" in old_doc["page_warnings"][1]["warnings"]
    assert any("Preamble digital page" in n["own_text"] for n in old_doc["nodes"])
