"""OCR failures must never produce a clean comparison (CONTRACT §1, §3, §5).

Whole-file failures (total timeout, runner crash), per-page failures (page timeout, missing Tesseract,
page limit, unreadable page) and the rows whose counterpart lies on a page OCR could not read.
"""

import io
import json
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from app.extractors.ocr_lite.engines import TesseractEngine
from app.main import app

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
PAIRS = ROOT / "experiments" / "ocr_bench" / "data" / "pairs"
URL = "/api/v1/comparisons/structured/pdf"

needs_tesseract = pytest.mark.skipif(not TesseractEngine().available(), reason="tesseract with vie not installed")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def ocr_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path / "ocr-cache"))
    monkeypatch.setenv("CONTRACTDIFF_OCR", "1")


def scan_pdf(source: Path, dpi: int = 200) -> bytes:
    pdf = pdfium.PdfDocument(str(source))
    images = [pdf[i].render(scale=dpi / 72, grayscale=True).to_pil().convert("L") for i in range(len(pdf))]
    pdf.close()
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=dpi)
    return out.getvalue()


def blank_scan(pages: int = 1) -> bytes:
    """Image-only pages with nothing on them: OCR reads no line, so the page status is "failed"."""
    from PIL import Image

    images = [Image.new("L", (1000, 1400), 255) for _ in range(pages)]
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=200)
    return out.getvalue()


def replace_pages(base: bytes | Path, other: bytes, pages: dict[int, int]) -> bytes:
    """Copy of ``base`` where page i (1-based) is page pages[i] of ``other``."""
    src = pdfium.PdfDocument(str(base) if isinstance(base, Path) else base)
    alt = pdfium.PdfDocument(other)
    out = pdfium.PdfDocument.new()
    for index in range(len(src)):
        if index + 1 in pages:
            out.import_pages(alt, [pages[index + 1] - 1])
        else:
            out.import_pages(src, [index])
    buffer = io.BytesIO()
    out.save(buffer)
    return buffer.getvalue()


def post(client, old: bytes, new: bytes, **data):
    resp = client.post(URL, files={"old_file": ("old.pdf", old, "application/pdf"),
                                   "new_file": ("new.pdf", new, "application/pdf")}, data=data)
    assert resp.status_code == 200, resp.text
    return resp.json()


def assert_never_clean(body, side, status, message_part):
    doc = body[side + "_document"]
    pages = doc["ocr_pages"]
    assert pages, "every page that needed OCR must be listed"
    for page in pages:
        assert page["status"] == status and page["lines"] == [] and page["mean_confidence"] is None
        assert message_part in page["message"]
        assert "quá 0 giây" not in page["message"]
    numbers = ",".join(str(p["page_number"]) for p in pages)
    assert f"OCR_FAILED_PAGES:{side}={numbers}" in doc["warnings"]
    assert doc["needs_review"] is True and body["needs_review"] is True
    assert any(w.startswith("OCR_FAILED_PAGES:") and f"{side}={numbers}" in w for w in body["warnings"])


@needs_tesseract
def test_total_timeout_reports_every_page_instead_of_a_clean_result(client, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", "0.5")
    body = post(client, (PAIRS / "chg-06-old.pdf").read_bytes(), (PAIRS / "chg-06-new.pdf").read_bytes())
    for side in ("old", "new"):
        assert_never_clean(body, side, "timeout", "Hết thời gian nhận dạng chữ cho cả tệp")
        assert [p["page_number"] for p in body[side + "_document"]["ocr_pages"]] == [1, 2]
        assert f"OCR_UNAVAILABLE:{side}" in body[side + "_document"]["warnings"]
        assert f"OCR_UNAVAILABLE:{side}" in body["warnings"]
    assert "OCR_PAGES:old=1,2;new=1,2" in body["warnings"]
    assert "quá giới hạn thời gian" in body["old_document"]["ocr_pages"][0]["message"]


@needs_tesseract
def test_total_timeout_message_rounds_seconds_up(client, monkeypatch):
    # Larger than a second but still far too short for two 300 DPI pages.
    monkeypatch.setenv("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", "1.2")
    body = post(client, (PAIRS / "chg-06-old.pdf").read_bytes(), (PAIRS / "chg-06-new.pdf").read_bytes())
    message = body["new_document"]["ocr_pages"][0]["message"]
    assert message == "Hết thời gian nhận dạng chữ cho cả tệp (quá 2 giây)"


def test_runner_crash_without_plan_uses_text_layer_to_find_pages(client, monkeypatch):
    # Unknown engine: the runner exits before writing its plan (the path taken when it cannot start,
    # for example on Windows). The comparison job then finds the image-only pages itself.
    monkeypatch.setenv("CONTRACTDIFF_OCR_ENGINE", "no-such-engine")
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    hybrid = replace_pages(FIXTURES / "contract_new.pdf", scan, {2: 2})
    body = post(client, (FIXTURES / "contract_old.pdf").read_bytes(), hybrid)
    assert_never_clean(body, "new", "failed", "Bộ nhận dạng chữ dừng bất thường")
    assert [p["page_number"] for p in body["new_document"]["ocr_pages"]] == [2]
    assert "OCR_UNAVAILABLE:new" in body["warnings"]
    # The digital old side needed no OCR: nothing about it changes.
    assert "ocr_pages" not in body["old_document"]
    assert not any(w.startswith("OCR") for w in body["old_document"]["warnings"])
    # Old content whose counterpart was on the unread page is not "deleted".
    rows = [row for row in body["alignments"] if row["category"] == "UNCOMPARED"]
    assert rows and all(row["uncompared"] == {"failed_side": "new", "pages": [2]} for row in rows)
    assert not [row for row in body["alignments"] if row["category"] == "DELETED"]


@needs_tesseract
def test_page_timeout_marks_pages_timeout(client, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_PAGE_TIMEOUT", "0.001")
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    body = post(client, (FIXTURES / "contract_old.pdf").read_bytes(), scan)
    assert_never_clean(body, "new", "timeout", "Hết thời gian nhận dạng chữ trang này (quá giới hạn thời gian)")
    assert "OCR_UNAVAILABLE:new" not in body["warnings"]


def test_missing_tesseract_is_reported_per_page(client, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_TESSERACT", "/nonexistent/tesseract")
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    body = post(client, (FIXTURES / "contract_old.pdf").read_bytes(), scan)
    assert_never_clean(body, "new", "failed", "Không tìm thấy Tesseract trên máy")
    assert [p["page_number"] for p in body["new_document"]["ocr_pages"]] == [1, 2]
    # Nothing on the new side could be read: old rows are uncompared, not deleted.
    assert {row["category"] for row in body["alignments"]} == {"UNCOMPARED"}


@needs_tesseract
def test_max_pages_limit_reports_the_pages_left_unread(client, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_MAX_PAGES", "1")
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    body = post(client, (FIXTURES / "contract_old.pdf").read_bytes(), scan)
    pages = body["new_document"]["ocr_pages"]
    assert pages[0]["status"] in ("ok", "low_confidence")
    assert pages[1]["status"] == "failed"
    assert pages[1]["message"] == "Vượt giới hạn 1 trang OCR, trang này chưa được nhận dạng"
    assert "OCR_FAILED_PAGES:new=2" in body["warnings"]
    assert body["needs_review"] is True


@needs_tesseract
def test_unreadable_scanned_page_makes_rows_uncompared(client):
    hybrid = replace_pages(FIXTURES / "contract_new.pdf", blank_scan(), {2: 1})
    body = post(client, (FIXTURES / "contract_old.pdf").read_bytes(), hybrid)
    [page] = body["new_document"]["ocr_pages"]
    assert page["page_number"] == 2 and page["status"] == "failed"
    assert page["message"] == "Không nhận dạng được chữ nào trên trang"
    rows = [row for row in body["alignments"] if row["category"] == "UNCOMPARED"]
    assert rows
    for row in rows:
        assert row["new_node_id"] is None and row["old_node_id"]
        assert row["uncompared"] == {"failed_side": "new", "pages": [2]}
        assert row["word_changes"] == [] and row["needs_review"] is True
        assert "OCR_PAGE_UNCOMPARED" in row["warnings"] and "OCR_PAGE_UNCOMPARED" in row["review_reasons"]
    assert "OCR_PAGE_UNCOMPARED" in body["warnings"]
    assert not [row for row in body["alignments"] if row["category"] == "DELETED"]
    # Rows from page 1 are still compared normally.
    assert any(row["category"] in ("UNCHANGED", "MODIFIED") for row in body["alignments"])


def test_digital_pair_is_byte_identical_when_ocr_fails(client, monkeypatch):
    old = (FIXTURES / "contract_old.pdf").read_bytes()
    new = (FIXTURES / "contract_new.pdf").read_bytes()
    files = lambda: {"old_file": ("a.pdf", old, "application/pdf"), "new_file": ("b.pdf", new, "application/pdf")}
    monkeypatch.setenv("CONTRACTDIFF_OCR", "0")
    baseline = client.post(URL, files=files()).content
    monkeypatch.setenv("CONTRACTDIFF_OCR", "1")
    assert client.post(URL, files=files()).content == baseline
    for env, value in (("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", "0.01"), ("CONTRACTDIFF_OCR_ENGINE", "no-such-engine")):
        monkeypatch.setenv(env, value)
        assert client.post(URL, files=files()).content == baseline
        monkeypatch.delenv(env)


@needs_tesseract
def test_confirming_a_line_without_editing_it(client):
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    hybrid = replace_pages(FIXTURES / "contract_new.pdf", scan, {2: 2})
    old = (FIXTURES / "contract_old.pdf").read_bytes()
    first = post(client, old, hybrid)
    lines = first["new_document"]["ocr_pages"][0]["lines"]
    reviewed = {(item["row"], item["change"]) for item in first.get("ocr_review", [])}
    # Every word change on OCR text carries exactly one ocr_review item.
    assert reviewed
    confirm = {"new": {line["id"]: line["text"] for line in lines}}
    second = post(client, old, hybrid, ocr_corrections=json.dumps(confirm, ensure_ascii=False))
    confirmed = second["new_document"]["ocr_pages"][0]["lines"]
    for before, after in zip(lines, confirmed):
        assert after["corrected"] is True and after["needs_review"] is False
        assert after["text"] == before["text"]
        assert after["ocr_text"] == before.get("ocr_text", before["text"])
    assert second["new_document"]["ocr_pages"][0]["status"] == "ok"
    # Confirmed lines are no longer "OCR text to check".
    assert not second.get("ocr_review")
    assert "OCR_LOW_CONFIDENCE:new=2" not in second["warnings"]
