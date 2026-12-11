"""Tests for Part A: additive backward-compatible `side` on upload errors."""

from __future__ import annotations

import functools
import io
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core import jobs
from app.core.worker import WorkerBusyError, WorkerCrashedError, WorkerTimeoutError
from app.main import app
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.services import comparison_service, document_service, structured_comparison_service
from app.services.document_service import http_error


FIXTURES = Path(__file__).resolve().parent / "fixtures"
OLD_PDF = FIXTURES / "contract_old.pdf"
NEW_PDF = FIXTURES / "contract_new.pdf"

EXTRACT_URL = "/api/v1/documents/extract"
COMPARE_TEXT_URL = "/api/v1/comparisons/text"
COMPARE_PDF_URL = "/api/v1/comparisons/pdf"
STRUCTURED_TEXT_URL = "/api/v1/comparisons/structured/text"
STRUCTURED_PDF_URL = "/api/v1/comparisons/structured/pdf"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _many_clauses_pdf(count: int, *, prefix: str = "Clause") -> bytes:
    cmap = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin begincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        b"/CMapName /MiniVi def /CMapType 2 def\n"
        b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        b"1 beginbfrange\n<20> <7E> <0020>\nendbfrange\n"
        b"2 beginbfchar\n<80> <0110>\n<81> <1EC1>\nendbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end\n"
    )
    per_page = 65
    n_pages = (count + 1 + per_page - 1) // per_page
    objs: list[bytes] = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        (
            b"2 0 obj << /Type /Pages /Kids ["
            + " ".join(f"{5 + 2 * p} 0 R" for p in range(n_pages)).encode("ascii")
            + f"] /Count {n_pages} >> endobj\n".encode("ascii")
        ),
        b"3 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 4 0 R >> endobj\n",
        f"4 0 obj << /Length {len(cmap)} >> stream\n".encode("ascii") + cmap + b"endstream endobj\n",
    ]
    idx = 1
    for p in range(n_pages):
        page_id = 5 + 2 * p
        stream_id = 6 + 2 * p
        cmds = [b"BT /F1 9 Tf 36 770 Td 10 TL"]
        slots = per_page
        if p == 0:
            cmds.append(b"<8069817520313A205175792064696E68> Tj T*")
            slots -= 1
        for _ in range(min(slots, count - idx + 1)):
            tail = prefix if idx == count else "common"
            cmds.append(f"({idx}. Shared clause body {tail}) Tj T*".encode("ascii"))
            idx += 1
        cmds.append(b"ET")
        stream = b"\n".join(cmds)
        objs.append(
            f"{page_id} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >> endobj\n".encode("ascii")
        )
        objs.append(
            f"{stream_id} 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        )
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def test_http_error_adds_side_only_when_known():
    err_old = http_error(400, "INVALID_OR_ENCRYPTED_PDF", "a.pdf: không phải tệp PDF", side="old")
    assert err_old.status_code == 400
    assert err_old.detail == {
        "error_code": "INVALID_OR_ENCRYPTED_PDF",
        "detail": "a.pdf: không phải tệp PDF",
        "side": "old",
    }

    err_new = http_error(413, "PAYLOAD_TOO_LARGE", "b.pdf: quá lớn", side="new")
    assert err_new.status_code == 413
    assert err_new.detail == {
        "error_code": "PAYLOAD_TOO_LARGE",
        "detail": "b.pdf: quá lớn",
        "side": "new",
    }

    err_none = http_error(422, "ALIGNMENT_BUDGET_EXCEEDED", "quá giới hạn")
    assert err_none.detail == {
        "error_code": "ALIGNMENT_BUDGET_EXCEEDED",
        "detail": "quá giới hạn",
    }
    assert "side" not in err_none.detail

    err_explicit_none = http_error(422, "ALIGNMENT_BUDGET_EXCEEDED", "quá giới hạn", side=None)
    assert "side" not in err_explicit_none.detail


@pytest.mark.parametrize("url", [COMPARE_PDF_URL, STRUCTURED_PDF_URL])
def test_stream_validation_invalid_pdf_side_attribution_and_both_invalid_order(client, make_pdf, url):
    valid_pdf = make_pdf(["Dieu 1: Hop dong hop le."])
    invalid_bytes = b"not-a-pdf-stream"

    # Identical uploaded filenames prove `side` disambiguates without filename heuristics.
    resp_old = client.post(
        url,
        files={
            "old_file": ("contract.pdf", invalid_bytes, "application/pdf"),
            "new_file": ("contract.pdf", valid_pdf, "application/pdf"),
        },
    )
    assert resp_old.status_code == 400
    assert resp_old.json() == {
        "error_code": "INVALID_OR_ENCRYPTED_PDF",
        "detail": "contract.pdf: không phải tệp PDF",
        "side": "old",
    }

    resp_new = client.post(
        url,
        files={
            "old_file": ("contract.pdf", valid_pdf, "application/pdf"),
            "new_file": ("contract.pdf", invalid_bytes, "application/pdf"),
        },
    )
    assert resp_new.status_code == 400
    assert resp_new.json() == {
        "error_code": "INVALID_OR_ENCRYPTED_PDF",
        "detail": "contract.pdf: không phải tệp PDF",
        "side": "new",
    }

    # Both invalid -> the first checked ("old") is returned.
    resp_both = client.post(
        url,
        files={
            "old_file": ("first.pdf", invalid_bytes, "application/pdf"),
            "new_file": ("second.pdf", invalid_bytes, "application/pdf"),
        },
    )
    assert resp_both.status_code == 400
    assert resp_both.json() == {
        "error_code": "INVALID_OR_ENCRYPTED_PDF",
        "detail": "first.pdf: không phải tệp PDF",
        "side": "old",
    }


@pytest.mark.parametrize("url", [COMPARE_PDF_URL, STRUCTURED_PDF_URL])
def test_stream_validation_payload_too_large_side_attribution(client, make_pdf, monkeypatch, url):
    small_pdf = make_pdf(["Dieu 1: Ngan."])
    big_pdf = small_pdf + b"\n% extra padding bytes"
    monkeypatch.setattr(document_service, "MAX_UPLOAD_FILE_BYTES", len(small_pdf))

    resp_old = client.post(
        url,
        files={
            "old_file": ("same.pdf", big_pdf, "application/pdf"),
            "new_file": ("same.pdf", small_pdf, "application/pdf"),
        },
    )
    assert resp_old.status_code == 413
    assert resp_old.json() == {
        "error_code": "PAYLOAD_TOO_LARGE",
        "detail": f"same.pdf: tệp vượt quá {len(small_pdf)} byte",
        "side": "old",
    }

    resp_new = client.post(
        url,
        files={
            "old_file": ("same.pdf", small_pdf, "application/pdf"),
            "new_file": ("same.pdf", big_pdf, "application/pdf"),
        },
    )
    assert resp_new.status_code == 413
    assert resp_new.json() == {
        "error_code": "PAYLOAD_TOO_LARGE",
        "detail": f"same.pdf: tệp vượt quá {len(small_pdf)} byte",
        "side": "new",
    }

    resp_both = client.post(
        url,
        files={
            "old_file": ("same.pdf", big_pdf, "application/pdf"),
            "new_file": ("same.pdf", big_pdf, "application/pdf"),
        },
    )
    assert resp_both.status_code == 413
    assert resp_both.json()["side"] == "old"


@pytest.mark.parametrize("url", [COMPARE_PDF_URL, STRUCTURED_PDF_URL])
def test_worker_document_errors_carry_side_on_pair_pdf_endpoints(client, make_pdf, monkeypatch, url):
    valid_pdf = make_pdf(["Dieu 1: Hop le."])
    corrupt_pdf = b"%PDF-1.4\ncorrupt-body"

    for bad_side in ("old", "new"):
        files = {
            "old_file": ("doc.pdf", corrupt_pdf if bad_side == "old" else valid_pdf, "application/pdf"),
            "new_file": ("doc.pdf", corrupt_pdf if bad_side == "new" else valid_pdf, "application/pdf"),
        }
        resp = client.post(url, files=files)
        assert resp.status_code == 400
        body = resp.json()
        assert body["error_code"] == "INVALID_OR_ENCRYPTED_PDF"
        assert body["detail"].startswith("doc.pdf: ")
        assert body["side"] == bad_side

    # Page-limit worker error
    three_page_pdf = make_pdf(["Trang 1", "Trang 2", "Trang 3"])
    monkeypatch.setattr(comparison_service, "MAX_PDF_PAGES", 2)
    monkeypatch.setattr(
        structured_comparison_service,
        "compare_structured_pdf_files",
        functools.partial(jobs.compare_structured_pdf_files, max_pages=2),
    )
    for bad_side in ("old", "new"):
        files = {
            "old_file": ("doc.pdf", three_page_pdf if bad_side == "old" else valid_pdf, "application/pdf"),
            "new_file": ("doc.pdf", three_page_pdf if bad_side == "new" else valid_pdf, "application/pdf"),
        }
        resp = client.post(url, files=files)
        assert resp.status_code == 422
        body = resp.json()
        assert body["error_code"] == "PDF_TOO_MANY_PAGES"
        assert body["detail"].startswith("doc.pdf: ")
        assert body["side"] == bad_side


def test_structured_pdf_alignment_error_with_side_vs_pair_level_without_side(client, make_pdf):
    one_article = make_pdf(["1. Mot khoan."])
    too_many_nodes = _many_clauses_pdf(3005)

    for bad_side in ("old", "new"):
        resp = client.post(
            STRUCTURED_PDF_URL,
            files={
                "old_file": ("same.pdf", too_many_nodes if bad_side == "old" else one_article, "application/pdf"),
                "new_file": ("same.pdf", too_many_nodes if bad_side == "new" else one_article, "application/pdf"),
            },
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["error_code"] == "STRUCTURE_TOO_LARGE"
        assert body["detail"] == "same.pdf: structure exceeds 3000 nodes"
        assert body["side"] == bad_side

    # Pair-level alignment error (235 x 235 > 50,000 MAX_ALIGNMENT_PAIRS, side is None) -> omit `side`
    pair_budget_a = _many_clauses_pdf(235, prefix="Alpha")
    pair_budget_b = _many_clauses_pdf(235, prefix="Beta")
    resp_pair = client.post(
        STRUCTURED_PDF_URL,
        files={
            "old_file": ("a.pdf", pair_budget_a, "application/pdf"),
            "new_file": ("b.pdf", pair_budget_b, "application/pdf"),
        },
    )
    assert resp_pair.status_code == 422
    pair_body = resp_pair.json()
    assert pair_body["error_code"] == "ALIGNMENT_BUDGET_EXCEEDED"
    assert "side" not in pair_body


def test_single_file_text_and_worker_infra_errors_omit_side(client, make_pdf, monkeypatch):
    # 1. Single-file /documents/extract never emits `side`
    r_bad_hdr = client.post(EXTRACT_URL, files={"file": ("bad.pdf", b"plain-text", "application/pdf")})
    assert r_bad_hdr.status_code == 400
    assert "side" not in r_bad_hdr.json()

    r_corrupt = client.post(EXTRACT_URL, files={"file": ("bad.pdf", b"%PDF-1.4\nbroken", "application/pdf")})
    assert r_corrupt.status_code == 400
    assert "side" not in r_corrupt.json()

    valid_pdf = make_pdf(["Trang 1", "Trang 2"])
    monkeypatch.setattr(document_service, "MAX_PDF_PAGES", 1)
    r_pages = client.post(EXTRACT_URL, files={"file": ("two.pdf", valid_pdf, "application/pdf")})
    assert r_pages.status_code == 422
    assert r_pages.json()["error_code"] == "PDF_TOO_MANY_PAGES"
    assert "side" not in r_pages.json()

    # 2. Text endpoints never emit `side`, even when worker attaches error.side ("old"/"new")
    bad_comb = "a" + ("\u0301" * 40_000)
    for text_url in (COMPARE_TEXT_URL, STRUCTURED_TEXT_URL):
        r_comb = client.post(text_url, json={"old_text": bad_comb, "new_text": "Điều 1: Hợp lệ."})
        assert r_comb.status_code == 422
        assert r_comb.json()["error_code"] == "INVALID_TEXT_COMBINING_RUN"
        assert "side" not in r_comb.json()

    many_text_nodes = "\n".join(f"Điều {i}: Mục {i}" for i in range(1, 3003))
    r_struct_text = client.post(
        STRUCTURED_TEXT_URL,
        json={
            "old_text": "Điều 1: Một điều.",
            "new_text": many_text_nodes,
        },
    )
    assert r_struct_text.status_code == 422
    assert r_struct_text.json() == {
        "error_code": "STRUCTURE_TOO_LARGE",
        "detail": "new: structure exceeds 3000 nodes",
    }
    assert "side" not in r_struct_text.json()

    many_pairs_text = "\n".join(f"Điều {i}: A" for i in range(1, 226))
    r_pair_text = client.post(
        STRUCTURED_TEXT_URL,
        json={"old_text": many_pairs_text, "new_text": many_pairs_text},
    )
    assert r_pair_text.status_code == 422
    assert r_pair_text.json()["error_code"] == "ALIGNMENT_BUDGET_EXCEEDED"
    assert "side" not in r_pair_text.json()

    # 3. Worker infrastructure errors (503 / 504 / 500) omit `side`
    monkeypatch.setattr(document_service, "MAX_PDF_PAGES", 100)
    one_page = make_pdf(["Dieu 1: Noi dung."])
    for err, expected_status, expected_code in (
        (WorkerBusyError(), 503, "SERVER_BUSY"),
        (WorkerTimeoutError(), 504, "PROCESSING_TIMEOUT"),
        (WorkerCrashedError(), 500, "PROCESSING_FAILED"),
    ):
        monkeypatch.setattr(structured_comparison_service, "run_in_worker", lambda *a, _e=err, **kw: (_ for _ in ()).throw(_e))
        resp = client.post(
            STRUCTURED_PDF_URL,
            files={
                "old_file": ("old.pdf", one_page, "application/pdf"),
                "new_file": ("new.pdf", one_page, "application/pdf"),
            },
        )
        assert resp.status_code == expected_status
        assert resp.json()["error_code"] == expected_code
        assert "side" not in resp.json()


def test_success_responses_shape_unchanged_and_legacy_client_ignores_side(client):
    # Success responses across all endpoints keep exact shape & wire bytes
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json() == {"status": "ok"}

    old_bytes = OLD_PDF.read_bytes()
    new_bytes = NEW_PDF.read_bytes()

    r_extract = client.post(EXTRACT_URL, files={"file": (OLD_PDF.name, io.BytesIO(old_bytes), "application/pdf")})
    assert r_extract.status_code == 200
    assert set(r_extract.json().keys()) == {"filename", "page_count", "pages"}

    r_cmp_txt = client.post(COMPARE_TEXT_URL, json={"old_text": "Điều 1: 10 ngày", "new_text": "Điều 1: 20 ngày"})
    assert r_cmp_txt.status_code == 200
    assert set(r_cmp_txt.json().keys()) == {"is_identical", "is_token_identical", "old_length", "new_length", "changes"}

    r_cmp_pdf = client.post(
        COMPARE_PDF_URL,
        files={
            "old_file": (OLD_PDF.name, io.BytesIO(old_bytes), "application/pdf"),
            "new_file": (NEW_PDF.name, io.BytesIO(new_bytes), "application/pdf"),
        },
    )
    assert r_cmp_pdf.status_code == 200
    assert set(r_cmp_pdf.json().keys()) == {"old_document", "new_document", "changes", "needs_review"}

    r_str_pdf = client.post(
        STRUCTURED_PDF_URL,
        files={
            "old_file": (OLD_PDF.name, io.BytesIO(old_bytes), "application/pdf"),
            "new_file": (NEW_PDF.name, io.BytesIO(new_bytes), "application/pdf"),
        },
    )
    assert r_str_pdf.status_code == 200
    validated = StructuredComparisonResponse.model_validate(r_str_pdf.json())
    assert r_str_pdf.content == serialize_structured_response(validated)
    assert "side" not in r_str_pdf.json()

    # Legacy client ignoring unknown JSON keys continues to work identically
    def legacy_parse_error(response) -> tuple[int, str, str]:
        payload = response.json()
        return response.status_code, payload["error_code"], payload["detail"]

    err_resp = client.post(
        STRUCTURED_PDF_URL,
        files={
            "old_file": ("legacy_old.pdf", old_bytes, "application/pdf"),
            "new_file": ("legacy_new.pdf", b"not-a-pdf", "application/pdf"),
        },
    )
    assert legacy_parse_error(err_resp) == (
        400,
        "INVALID_OR_ENCRYPTED_PDF",
        "legacy_new.pdf: không phải tệp PDF",
    )
    assert err_resp.json()["side"] == "new"
