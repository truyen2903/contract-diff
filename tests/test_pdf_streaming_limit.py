"""Verification tests for SEC-F15.2-A: streaming MAX_TEXT_CHARS and verified page.close() cache release."""

import functools
import gc
import io
import tracemalloc

import pdfplumber
import pdfplumber.page
import pytest
from fastapi.testclient import TestClient

from app.core import jobs
from app.extractors import pdf_extractor
from app.main import app
from app.services import comparison_service, document_service, structured_comparison_service


def test_text_too_long_error_identity():
    assert jobs.TextTooLongError is pdf_extractor.TextTooLongError


def test_streaming_exact_boundaries_and_join_separator(make_pdf):
    # Single page: exact limit passes, +1 raises TextTooLongError (never InvalidPDFError).
    pdf_exact = make_pdf(["A" * 20])
    pages = pdf_extractor.extract_pdf(io.BytesIO(pdf_exact), max_pages=10, max_text_chars=20)
    assert len(pages) == 1 and len(pages[0]["text"]) == 20
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf(io.BytesIO(pdf_exact), max_pages=10, max_text_chars=19)

    layouts = pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_exact), max_pages=10, max_text_chars=20)
    assert len(layouts) == 1 and len(layouts[0]["text"]) == 20
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_exact), max_pages=10, max_text_chars=19)

    # Two pages joined by "\n\n" (2 chars): 10 + 2 + 10 == 22 passes, 21 raises.
    pdf_two = make_pdf(["A" * 10, "B" * 10])
    assert len(pdf_extractor.extract_pdf(io.BytesIO(pdf_two), max_pages=10, max_text_chars=22)) == 2
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf(io.BytesIO(pdf_two), max_pages=10, max_text_chars=21)
    assert len(pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_two), max_pages=10, max_text_chars=22)) == 2
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_two), max_pages=10, max_text_chars=21)

    # Page 1 == max_text_chars followed by an empty page 2: join separator "\n\n" pushes over limit!
    pdf_trailing_empty = make_pdf(["A" * 10, ""])
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf(io.BytesIO(pdf_trailing_empty), max_pages=10, max_text_chars=10)
    with pytest.raises(pdf_extractor.TextTooLongError):
        pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_trailing_empty), max_pages=10, max_text_chars=10)


@pytest.mark.parametrize("mode", ["text", "layout"])
def test_streaming_stops_early_without_extracting_subsequent_pages(make_pdf, monkeypatch, mode):
    pdf_bytes = make_pdf([f"Page {i:02d} " + "X" * 30 for i in range(1, 21)])
    extracted_pages = []
    orig_extract = pdfplumber.page.Page.extract_text

    def tracking_extract(self, *args, **kwargs):
        extracted_pages.append(self.page_number)
        return orig_extract(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "extract_text", tracking_extract)
    fn = pdf_extractor.extract_pdf if mode == "text" else pdf_extractor.extract_pdf_lines
    with pytest.raises(pdf_extractor.TextTooLongError):
        fn(io.BytesIO(pdf_bytes), max_pages=30, max_text_chars=60)
    # Page 1 (~38 chars) passes; Page 2 (~38 + 2 + 38 = 78 > 60) triggers abort; pages 3..20 NEVER read!
    assert extracted_pages == [1, 2]


def test_read_page_layouts_programming_bug_is_not_mislabelled_invalid_pdf(make_pdf, monkeypatch):
    pdf_bytes = make_pdf(["Dieu 1: Noi dung hop dong"])

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic bug outside library try")

    monkeypatch.setattr(pdf_extractor, "page_line_boxes", boom)
    with pytest.raises(RuntimeError, match="synthetic bug"):
        pdf_extractor.extract_pdf_lines(io.BytesIO(pdf_bytes), max_pages=10, max_text_chars=500)


def test_page_close_evicts_get_textmap_cache_and_bounds_retained_memory(make_pdf, monkeypatch):
    """SEC-1 & SEC-4 & N-A1: verify real extract_pdf / extract_pdf_lines evict get_textmap cache per page (< 1 MiB at 25 pages)."""
    # Unpadded realistic multi-page PDFs (N=5 vs N=25, ~20 lines per page).
    page_body = "\n".join(f"Dieu {k}: Noi dung thanh toan dot {k} la 10000000 dong trong 30 ngay." for k in range(1, 21))
    pdf_5 = make_pdf([page_body] * 5)
    pdf_25 = make_pdf([page_body] * 25)

    # 1. Verify page.close() clears get_textmap lru_cache (currsize == 0) AND page 1 can still be re-read identically.
    with pdfplumber.open(io.BytesIO(pdf_5)) as pdf:
        first_read = pdf.pages[0].extract_text() or ""
        assert pdf.pages[0].get_textmap.cache_info().currsize == 1
        pdf_extractor._close_page(pdf.pages[0])
        assert pdf.pages[0].get_textmap.cache_info().currsize == 0
        second_read = pdf.pages[0].extract_text() or ""
        assert second_read == first_read
        pdf_extractor._close_page(pdf.pages[0])
        assert pdf.pages[0].get_textmap.cache_info().currsize == 0

    # 2. Verify inside REAL extract_pdf and extract_pdf_lines (BEFORE pdf.close() exits!) that every
    #    processed page has currsize == 0 AND live retained memory stays < 1 MiB at 25 pages (N-A1).
    orig_open = pdfplumber.open

    def _run_and_measure_live(pdf_data: bytes, fn):
        observed = {}

        class MeasuringPDF:
            def __init__(self, inner):
                self._inner = inner
                self.pages = inner.pages

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                # Measure BEFORE pdf.close() runs — proves per-page page.close() evicted caches while PDF was open!
                observed["currsize"] = [p.get_textmap.cache_info().currsize for p in self._inner.pages]
                gc.collect()
                observed["live_current_bytes"] = tracemalloc.get_traced_memory()[0]
                return self._inner.__exit__(*exc)

        monkeypatch.setattr(pdfplumber, "open", lambda stream, *a, **kw: MeasuringPDF(orig_open(stream, *a, **kw)))
        gc.collect()
        tracemalloc.start()
        try:
            baseline_bytes = tracemalloc.get_traced_memory()[0]
            result = fn(io.BytesIO(pdf_data), max_pages=50, max_text_chars=500_000)
            retained_live = max(0, observed["live_current_bytes"] - baseline_bytes)
            return len(result), observed["currsize"], retained_live
        finally:
            tracemalloc.stop()
            monkeypatch.setattr(pdfplumber, "open", orig_open)

    for fn in (pdf_extractor.extract_pdf, pdf_extractor.extract_pdf_lines):
        n5, curr5, live5 = _run_and_measure_live(pdf_5, fn)
        n25, curr25, live25 = _run_and_measure_live(pdf_25, fn)
        assert n5 == 5 and n25 == 25
        assert curr5 == [0] * 5, f"{fn.__name__} left live get_textmap cache on 5p: {curr5}"
        assert curr25 == [0] * 25, f"{fn.__name__} left live get_textmap cache on 25p: {curr25}"
        # N-A1 verified threshold: unpadded 25-page PDF retains < 1 MiB live (vs ~88 MiB with flush_cache() alone!).
        assert live25 < 1024 * 1024, f"{fn.__name__} retained {live25} bytes live at 25 pages (>= 1 MiB)"
        assert live25 <= max(live5 * 4, 512 * 1024), f"{fn.__name__} scaled unexpectedly: 5p={live5}B, 25p={live25}B"


def test_all_three_pdf_routes_enforce_streaming_max_text_chars_and_side_attribution(make_pdf, monkeypatch):
    client = TestClient(app)
    limit = 35
    monkeypatch.setattr(document_service, "MAX_TEXT_CHARS", limit)
    monkeypatch.setattr(comparison_service, "MAX_TEXT_CHARS", limit)
    monkeypatch.setattr(
        structured_comparison_service,
        "compare_structured_pdf_files",
        functools.partial(jobs.compare_structured_pdf_files, max_text_chars=limit),
    )

    ok_pdf = make_pdf(["Dieu 1: Hop dong ok"])  # 19 chars <= 35
    too_long_pdf = make_pdf(["A" * 20, "B" * 20])  # 20 + 2 + 20 = 42 > 35

    # 1. /api/v1/documents/extract
    r_ok = client.post("/api/v1/documents/extract", files={"file": ("ok.pdf", ok_pdf, "application/pdf")})
    assert r_ok.status_code == 200
    r_long = client.post("/api/v1/documents/extract", files={"file": ("big_extract.pdf", too_long_pdf, "application/pdf")})
    assert r_long.status_code == 422
    assert r_long.json()["error_code"] == "TEXT_TOO_LONG"
    assert "big_extract.pdf" in r_long.json()["detail"]

    # 2. /api/v1/comparisons/pdf (both old-side and new-side attribution)
    r_cmp_old = client.post(
        "/api/v1/comparisons/pdf",
        files={
            "old_file": ("old_big.pdf", too_long_pdf, "application/pdf"),
            "new_file": ("new_ok.pdf", ok_pdf, "application/pdf"),
        },
    )
    assert r_cmp_old.status_code == 422
    assert r_cmp_old.json()["error_code"] == "TEXT_TOO_LONG"
    assert "old_big.pdf" in r_cmp_old.json()["detail"]

    r_cmp_new = client.post(
        "/api/v1/comparisons/pdf",
        files={
            "old_file": ("old_ok.pdf", ok_pdf, "application/pdf"),
            "new_file": ("new_big.pdf", too_long_pdf, "application/pdf"),
        },
    )
    assert r_cmp_new.status_code == 422
    assert r_cmp_new.json()["error_code"] == "TEXT_TOO_LONG"
    assert "new_big.pdf" in r_cmp_new.json()["detail"]

    # 3. /api/v1/comparisons/structured/pdf (both old-side and new-side attribution)
    r_str_old = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("old_struct_big.pdf", too_long_pdf, "application/pdf"),
            "new_file": ("new_struct_ok.pdf", ok_pdf, "application/pdf"),
        },
    )
    assert r_str_old.status_code == 422
    assert r_str_old.json()["error_code"] == "TEXT_TOO_LONG"
    assert "old_struct_big.pdf" in r_str_old.json()["detail"]

    r_str_new = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("old_struct_ok.pdf", ok_pdf, "application/pdf"),
            "new_file": ("new_struct_big.pdf", too_long_pdf, "application/pdf"),
        },
    )
    assert r_str_new.status_code == 422
    assert r_str_new.json()["error_code"] == "TEXT_TOO_LONG"
    assert "new_struct_big.pdf" in r_str_new.json()["detail"]


def test_error_contract_non_regression_invalid_pages_and_empty_scanned(make_pdf, monkeypatch):
    client = TestClient(app)

    # Corrupted PDF -> 400 INVALID_OR_ENCRYPTED_PDF
    r_bad = client.post("/api/v1/documents/extract", files={"file": ("corrupt.pdf", b"%PDF-1.4\ncorrupt", "application/pdf")})
    assert r_bad.status_code == 400
    assert r_bad.json()["error_code"] == "INVALID_OR_ENCRYPTED_PDF"

    # Too many pages -> 422 PDF_TOO_MANY_PAGES
    monkeypatch.setattr(document_service, "MAX_PDF_PAGES", 2)
    r_pages = client.post(
        "/api/v1/documents/extract",
        files={"file": ("three.pdf", make_pdf(["p1", "p2", "p3"]), "application/pdf")},
    )
    assert r_pages.status_code == 422
    assert r_pages.json()["error_code"] == "PDF_TOO_MANY_PAGES"

    # Empty/scanned page preserves EMPTY_TEXT & EMPTY_OR_SCANNED_PAGE warnings
    blank = make_pdf([""])
    r_blank = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={"old_file": ("b1.pdf", blank, "application/pdf"), "new_file": ("b2.pdf", blank, "application/pdf")},
    )
    assert r_blank.status_code == 200
    body = r_blank.json()
    assert body["needs_review"] is True
    assert "EMPTY_TEXT" in body["old_document"]["page_warnings"][0]["warnings"]
    assert "EMPTY_OR_SCANNED_PAGE" in body["old_document"]["page_warnings"][0]["warnings"]


def test_legacy_body_limit_remains_plain_and_scan_neighbor_unscoped(monkeypatch, make_pdf):
    import asyncio
    import httpx
    from app.core.config import MAX_REQUEST_BODY_BYTES

    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            legacy = await client.post(
                "/api/v1/comparisons/structured/pdf",
                headers={"Content-Length": str(MAX_REQUEST_BODY_BYTES + 1)},
            )
            neighbor = await client.get("/api/v1/ocr-copy", headers={"Host": "legacy.example"})
            upload = await client.post(
                "/api/v1/documents/extract",
                headers={"Host": "legacy.example", "Origin": "https://legacy.example"},
                files={"file": ("normal.pdf", make_pdf(["Legacy document"]), "application/pdf")},
            )
            return legacy, neighbor, upload

    legacy, neighbor, upload = asyncio.run(run())
    assert legacy.status_code == 413 and legacy.text == "Content Too Large"
    assert "cache-control" not in legacy.headers
    assert neighbor.status_code == 404 and neighbor.json() == {"detail": "Not Found"}
    assert upload.status_code == 200
    assert "cache-control" not in upload.headers


def test_legacy_upload_with_non_loopback_host_still_works(make_pdf, monkeypatch):
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    client = TestClient(app)
    response = client.post(
        "/api/v1/documents/extract",
        headers={"Host": "legacy.example", "Origin": "https://legacy.example"},
        files={"file": ("normal.pdf", make_pdf(["Legacy document"]), "application/pdf")},
    )
    assert response.status_code == 200
