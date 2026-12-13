"""P1 default-off API and synthetic forced-page worker checks."""

import asyncio
import hashlib
from io import BytesIO
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.core.config import MAX_PDF_PAGES, MAX_UPLOAD_FILE_BYTES
from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError, ScanOCRDisabledError
from app.core.scan_ocr_worker import ScanContainmentManager
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError, read_page_texts
from app.main import app
from test_ocr_api import _build_pdf_ex
from test_scan_ocr_containment import off_main


SESSION = "/api/v1/ocr/sessions"
PAGE = f"{SESSION}/fixture_session_01/pages/2"
DISABLED_ROUTES = [
    ("POST", SESSION),
    ("GET", f"{SESSION}/fixture_session_01"),
    ("PUT", f"{SESSION}/fixture_session_01/selection"),
    ("POST", f"{PAGE}/preview"),
    ("GET", f"{PAGE}/image"),
    ("POST", f"{PAGE}/recognize"),
    ("GET", PAGE),
    ("PUT", f"{PAGE}/review"),
    ("POST", f"{SESSION}/fixture_session_01/operations/invalid/cancel"),
    ("POST", "/api/v1/comparisons/structured/ocr"),
    ("DELETE", f"{SESSION}/fixture_session_01"),
]


async def _request(method, url, **kwargs):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver",
    ) as client:
        return await client.request(method, url, **kwargs)


@pytest.mark.parametrize(("method", "url"), DISABLED_ROUTES)
def test_routes_are_registered_and_disabled_by_default(monkeypatch, method, url):
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    response = asyncio.run(_request(
        method, url, content=b"invalid request", headers={"content-type": "application/json"},
    ))
    assert response.status_code == 404
    assert response.json()["error_code"] == "OCR_DISABLED"
    assert len(response.json()["detail"]) <= 256
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_opt_in_without_containment_stays_closed(monkeypatch):
    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")
    monkeypatch.setenv("OCR_FIRST_CLASS_TMP_ROOT", "/fixture-path-not-for-disclosure")
    response = asyncio.run(_request("POST", SESSION))
    assert response.status_code == 503
    assert response.json()["error_code"] == "OCR_CONTAINMENT_UNAVAILABLE"
    assert response.headers["cache-control"] == "no-store"
    assert "fixture-path" not in response.text


@pytest.fixture
def disagreement_pdf():
    bitmap = Image.new("L", (1080, 400), 255)
    draw = ImageDraw.Draw(bitmap)
    font = ImageFont.load_default(size=68)
    draw.text((50, 90), "RASTER AMOUNT 2471", font=font, fill=0)
    draw.text((50, 195), "PAYMENT DUE TODAY", font=font, fill=0)
    return _build_pdf_ex([
        {"text": [(30, 140, 16, "FIRST PAGE 1138")]},
        {
            "mediabox": (0, 0, 540, 200),
            "image": np.asarray(bitmap),
            "invisible": True,
            "text": [(25, 128, 34, "HIDDEN AMOUNT 9999")],
        },
    ])


@pytest.fixture
def local_scan_manager():
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux Local containment required for live scan worker tests")
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if not xdg or not os.path.isdir(xdg):
        pytest.skip("XDG_RUNTIME_DIR user tmpfs required for live scan worker tests")
    root = Path(tempfile.mkdtemp(prefix="cdiff-slice-", dir=xdg))
    os.chmod(root, 0o700)
    mgr = ScanContainmentManager(environ={
        "OCR_FIRST_CLASS_ENABLED": "1",
        "OCR_FIRST_CLASS_TMP_ROOT": str(root),
        "OCR_FIRST_CLASS_SWAP_ATTESTED": "1",
        "OCR_FIRST_CLASS_COREDUMP_ATTESTED": "1",
    })
    off_main(mgr.startup)
    try:
        yield mgr
    finally:
        off_main(mgr.shutdown)
        shutil.rmtree(root, ignore_errors=True)


def test_fixture_storage_and_count(tmp_path, disagreement_pdf, local_scan_manager):
    from app.core.scan_ocr_jobs import count_scan_ocr_fixture, stage_scan_ocr_fixture

    with stage_scan_ocr_fixture(tmp_path, disagreement_pdf) as source:
        assert source.parent.parent == tmp_path
        if os.name == "posix":
            assert stat.S_IMODE(source.parent.stat().st_mode) == 0o700
            assert stat.S_IMODE(source.stat().st_mode) == 0o600
        assert off_main(count_scan_ocr_fixture, source, manager=local_scan_manager) == 2
    assert not list(tmp_path.iterdir())

    with pytest.raises(ValueError):
        with stage_scan_ocr_fixture(tmp_path, b"x" * (MAX_UPLOAD_FILE_BYTES + 1)):
            pytest.fail("oversized fixture reached storage")
    assert not list(tmp_path.iterdir())


def test_count_enforces_full_document_page_limit(tmp_path, local_scan_manager):
    from app.core.scan_ocr_jobs import count_scan_ocr_fixture, stage_scan_ocr_fixture

    oversized = _build_pdf_ex([{}] * (MAX_PDF_PAGES + 1))
    with stage_scan_ocr_fixture(tmp_path, oversized) as source:
        with pytest.raises(PDFPageLimitError):
            off_main(count_scan_ocr_fixture, source, manager=local_scan_manager)


def test_count_rejects_encrypted_pdf_even_with_empty_user_password(tmp_path, make_pdf, local_scan_manager):
    from app.core.scan_ocr_jobs import count_scan_ocr_fixture, stage_scan_ocr_fixture

    with stage_scan_ocr_fixture(tmp_path, make_pdf(["Synthetic"], encryption="owner_only")) as source:
        with pytest.raises(InvalidPDFError):
            off_main(count_scan_ocr_fixture, source, manager=local_scan_manager)


def test_forced_page_rejects_invalid_and_missing_physical_pages(tmp_path, disagreement_pdf, local_scan_manager):
    from app.core.scan_ocr_jobs import recognize_scan_ocr_fixture, stage_scan_ocr_fixture

    with stage_scan_ocr_fixture(tmp_path, disagreement_pdf) as source:
        for page in (0, True, 2.0, 3):
            with pytest.raises(ValueError):
                off_main(recognize_scan_ocr_fixture, source, page, manager=local_scan_manager)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="local Tesseract required")
def test_forced_worker_reads_page_two_raster_instead_of_hidden_text(tmp_path, disagreement_pdf, local_scan_manager):
    from app.core.scan_ocr_jobs import recognize_scan_ocr_fixture, stage_scan_ocr_fixture

    assert read_page_texts(BytesIO(disagreement_pdf)) == ["FIRST PAGE 1138", "HIDDEN AMOUNT 9999"]
    with stage_scan_ocr_fixture(tmp_path, disagreement_pdf) as source:
        result = off_main(recognize_scan_ocr_fixture, source, 2, manager=local_scan_manager)
    assert result.page == 2
    assert result.source == "OCR"
    assert "2471" in result.text
    assert "9999" not in result.text
    assert "1138" not in result.text
    print(
        "forced-raster worker trace",
        f"fixture_sha256={hashlib.sha256(disagreement_pdf).hexdigest()}",
        f"physical_page={result.page} source={result.source}",
        "raster_match=true hidden_match=false other_page_match=false",
        f"transcript_sha256={hashlib.sha256(result.text.encode()).hexdigest()}",
    )


def test_fixture_workers_fail_closed_when_disabled_or_uninitialized(tmp_path, disagreement_pdf, monkeypatch):
    from app.core.scan_ocr_jobs import count_scan_ocr_fixture, stage_scan_ocr_fixture

    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    with stage_scan_ocr_fixture(tmp_path, disagreement_pdf) as source:
        with pytest.raises(ScanOCRDisabledError):
            off_main(count_scan_ocr_fixture, source, manager=ScanContainmentManager(environ={}))
        with pytest.raises(ScanOCRContainmentUnavailableError):
            off_main(count_scan_ocr_fixture, source, manager=ScanContainmentManager(environ={"OCR_FIRST_CLASS_ENABLED": "1"}))
