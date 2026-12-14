"""P5b dual-session compare route, additive scan_ocr response, races, scope, and 8 MiB shedding."""

from __future__ import annotations

import copy
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core import config, jobs, scan_ocr_jobs
from app.core.scan_ocr_config import SCAN_JOB_ENVELOPES, SCAN_MANIFEST_MAX_BYTES, ScanOCRStorageQuotaError
from app.core.worker import WorkerBusyError, WorkerTimeoutError
from app.engines.alignment_budget import AlignmentResultTooLargeError
from app.main import app
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.schemas.scan_ocr import (
    HintCell,
    Line,
    PageRange,
    Recognition,
    ReviewWrite,
    ScanSelection,
    TableHint,
    Warning,
    Word,
)
from app.services.scan_ocr_review import REVIEW_BYTES, build_review
from app.services.scan_ocr_service import (
    RECOGNITION_BYTES,
    _Page,
    _Record,
    _ReviewRecord,
    _revision,
)
from test_scan_ocr_lifecycle import cancel, clock, create, headers, recognize, runtime, status
from test_scan_ocr_preview import preview, preview_worker
from test_scan_ocr_review import _make_worker_payload, put_review
from test_scan_ocr_storage import COMPARE, ORIGIN, expect, request, upload

try:
    from test_pdf_dos_hardening import build_pdf as _build_pdf_raw
except Exception:  # pragma: no cover
    _build_pdf_raw = None


def _build_digital_pdf(page_texts: list[str], *, image_pages: set[int] | None = None) -> bytes:
    """Build a valid multi-page digital PDF (pure Python), optionally embedding a tiny XObject image."""
    image_pages = image_pages or set()
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    img_id = add(
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 4 >>\n"
        b"stream\n\xff\x00\x00\xff\nendstream"
    )
    pages_id = add(b"")  # placeholder
    page_ids: list[int] = []
    for idx, text in enumerate(page_texts, start=1):
        stream_parts = []
        y = 740
        for line in text.split("\n"):
            if line:
                esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                stream_parts.append(f"BT /F1 12 Tf 50 {y} Td ({esc}) Tj ET")
            y -= 18
        if idx in image_pages:
            stream_parts.append("q 100 0 0 100 50 400 cm /Im0 Do Q")
        content = "\n".join(stream_parts).encode("latin-1")
        content_id = add(
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream"
        )
        res = f"<< /Font << /F1 {font_id} 0 R >>"
        if idx in image_pages:
            res += f" /XObject << /Im0 {img_id} 0 R >>"
        res += " >>"
        page_id = add(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources {res} /Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii")
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii"))

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def expect_err(
    response,
    status_code: int,
    code: str,
    *,
    side: str | None = None,
    missing_pages: list[int] | None = None,
):
    assert response.status_code == status_code, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    body = response.json()
    expected_keys = {"error_code", "detail"}
    if side is not None:
        expected_keys.add("side")
    if missing_pages is not None:
        expected_keys.add("missing_pages")
    assert set(body.keys()) == expected_keys, body
    assert body["error_code"] == code
    assert isinstance(body["detail"], str) and 0 < len(body["detail"]) <= 256
    if side is not None:
        assert body["side"] == side
    if missing_pages is not None:
        assert body["missing_pages"] == missing_pages
    return body


def _compare_headers(old_token: str | None, new_token: str | None, *, origin: str = ORIGIN) -> dict[str, str]:
    hdrs = {"Origin": origin, "Content-Type": "application/json"}
    if old_token is not None:
        hdrs["X-OCR-Old-Token"] = old_token
    if new_token is not None:
        hdrs["X-OCR-New-Token"] = new_token
    return hdrs


def post_compare(
    old_ref: dict,
    new_ref: dict,
    old_token: str | None,
    new_token: str | None,
    *,
    op_id: str | None = None,
    extra: dict | None = None,
    origin: str = ORIGIN,
):
    body: dict = {"operation_id": op_id or str(uuid4()), "old": old_ref, "new": new_ref}
    if extra:
        body.update(extra)
    return request(
        "POST",
        COMPARE,
        headers=_compare_headers(old_token, new_token, origin=origin),
        content=json.dumps(body, ensure_ascii=False),
    )


def _create_pdf_session(pdf_bytes: bytes, *, kind: str = "DIGITAL", filename: bytes = b"doc.pdf"):
    response = request(
        "POST",
        "/api/v1/ocr/sessions",
        headers={"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test"},
        content=upload(pdf=pdf_bytes, filename=filename, kind=kind.encode("ascii")),
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    session_id = payload["session"]["session_id"]
    return f"/api/v1/ocr/sessions/{session_id}", session_id, payload["session_token"], payload["session"]


def _install_compare_worker(monkeypatch, *, page_texts_by_page=None, page_counts=None, compare_hook=None):
    """Route intake_count, page_preview, page_recognize_force, and REAL structured_compare execution."""
    from app.core.scan_ocr_jobs import _descriptor_to_payload, _encode_preview_png, execute_scan_worker_job
    from app.extractors.pdf_extractor import count_pdf_pages
    from io import BytesIO

    page_texts_by_page = page_texts_by_page or {1: [("Dieu 1. Pham vi", [("1.", "number")]), ("Gia 100 dong.", [("100", "number")])]}
    png_cache: dict[int, bytes] = {}

    def _png(page: int) -> bytes:
        if page not in png_cache:
            png_cache[page] = _encode_preview_png(bytes([240, 120, 60]) * 400, 20, 20, (200, 200, 0), page)
        return png_cache[page]

    def run(descriptor, *, cancel_token=None, timeout_s=None, **kwargs):
        if descriptor.kind == "intake_count":
            if page_counts is not None:
                return SimpleNamespace(payload={"page_count": page_counts.pop(0)})
            with open(descriptor.source_path, "rb") as fh:
                return SimpleNamespace(payload={"page_count": count_pdf_pages(BytesIO(fh.read()), 100)})
        if descriptor.kind == "page_preview":
            return SimpleNamespace(payload=_png(descriptor.page))
        if descriptor.kind == "page_recognize_force":
            spec = page_texts_by_page[descriptor.page]
            if callable(spec):
                return spec(descriptor, cancel_token=cancel_token)
            return _make_worker_payload(descriptor.page, spec)
        if descriptor.kind == "structured_compare":
            payload = _descriptor_to_payload(descriptor)
            raw_manifest = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            assert len(raw_manifest) <= SCAN_MANIFEST_MAX_BYTES, f"manifest exceeded 16 KiB: {len(raw_manifest)}"
            if compare_hook is not None:
                hook_res = compare_hook(descriptor, payload, cancel_token=cancel_token)
                if hook_res is not None:
                    return hook_res
            if cancel_token is not None and cancel_token.is_cancelled():
                from app.core.scan_ocr_config import ScanOCRCancelledError
                raise ScanOCRCancelledError()
            deadline = time.monotonic() + (timeout_s if timeout_s is not None else 29.0)
            cap = SCAN_JOB_ENVELOPES["structured_compare"].result_cap_bytes
            out_bytes = execute_scan_worker_job(
                "structured_compare", payload, worker_deadline=deadline, result_cap_bytes=cap,
            )
            return SimpleNamespace(
                kind="structured_compare",
                payload=json.loads(out_bytes.decode("utf-8")),
                duration_s=0.05,
                raw_bytes=out_bytes,
            )
        raise AssertionError(f"unexpected job kind: {descriptor.kind}")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)


def _prepare_reviewed_scan_page(
    path: str,
    token: str,
    page: int,
    *,
    disposition: str = "CHECKED_AGAINST_IMAGE",
    text: str | None = None,
    excluded_line_ids: list[str] | None = None,
):
    assert preview(path, token, page=page).status_code == 200
    rec = recognize(path, str(uuid4()), token, page=page)
    assert rec.status_code == 200, rec.text
    rec_json = rec.json()
    write_text = rec_json["text"] if text is None else text
    if disposition in ("CONFIRMED_BLANK", "EXCLUDED"):
        write_text = ""
    rev = put_review(
        path,
        token,
        {
            "recognition_revision": rec_json["recognition_revision"],
            "expected_review_revision": None,
            "disposition": disposition,
            "text": write_text,
            "excluded_line_ids": excluded_line_ids or [],
        },
        page=page,
    )
    assert rev.status_code == 200, rev.text
    return rec_json, rev.json()


def _seed_custom_scan_session(
    intake,
    session_id: str,
    *,
    policy: str = "FORCE_OCR",
    first_page: int = 1,
    last_page: int = 1,
    pages_spec: dict[int, dict],
) -> str:
    """Seed committed immutable Recognition + Review artifacts directly into a live ScanRegistry session."""
    registry = intake.registry if hasattr(intake, "registry") else intake
    sess = registry._sessions[session_id]
    sess.selection = ScanSelection(first_page=first_page, last_page=last_page, language="vie+eng", policy=policy)
    sess.locked = True
    for page_num, spec in pages_spec.items():
        st = sess.pages.get(page_num) or _Page()
        rec_obj: Recognition | None = spec.get("recognition")
        rec_status = spec.get("recognition_status", rec_obj.status if rec_obj is not None else None)
        rec_rev = rec_obj.recognition_revision if rec_obj is not None else spec.get("recognition_revision")
        rec_warnings = tuple(sorted({w.code for w in rec_obj.warnings})) if rec_obj is not None else tuple(spec.get("retained_warning_codes", ()))
        if rec_obj is not None and rec_obj.status in ("COMPLETE", "PARTIAL"):
            rec_art = sess.storage.stage(RECOGNITION_BYTES)
            rec_art.write(rec_obj.model_dump_json(exclude_none=False).encode("utf-8"))
            rec_art.promote()
            st.retained = _Record(rec_obj.recognition_revision, rec_obj.status, rec_art, rec_warnings, tuple(rec_obj.warnings))
        elif rec_status in ("FAILED", "CANCELLED"):
            st.retained = _Record(rec_rev or _revision(), rec_status, None, rec_warnings, ())
        st.failures = set(spec.get("failed_attempt_warning_codes", ()))
        if "review_write" in spec:
            write = ReviewWrite.model_validate(spec["review_write"])
            built, raw = build_review(
                write,
                review_revision=_revision(),
                recognition=rec_obj,
                retained_warning_codes=rec_warnings,
                failed_attempt_warning_codes=sorted(st.failures),
            )
            rev_art = sess.storage.stage(REVIEW_BYTES)
            rev_art.write(raw)
            rev_art.promote()
            st.review = _ReviewRecord(
                revision=built.review_revision,
                recognition_revision=built.recognition_revision,
                disposition=built.disposition,
                artifact=rev_art,
                warning_codes=tuple(built.warning_codes),
            )
            if built.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK"):
                sess.confirmed = True
        sess.pages[page_num] = st
    sess.revision = _revision()
    return sess.revision


def test_compare_default_off_access_auth_and_orientations(runtime, monkeypatch):
    pdf_a = _build_digital_pdf(["Dieu 1. Pham vi\n1. Gia tri hop dong la 100 dong."])
    pdf_b = _build_digital_pdf(["Dieu 1. Pham vi\n1. Gia tri hop dong la 200 dong."])
    _install_compare_worker(
        monkeypatch,
        page_texts_by_page={
            1: [
                ("Dieu 1. Pham vi", [("1.", "number")]),
                ("1. Gia tri hop dong la 100 dong.", [("100", "money")]),
            ]
        },
    )

    old_path, old_id, old_tok, _ = _create_pdf_session(pdf_a, kind="SCAN")
    new_path, new_id, new_tok, _ = _create_pdf_session(pdf_b, kind="DIGITAL")
    dig2_path, dig2_id, dig2_tok, dig2_sess = _create_pdf_session(pdf_a, kind="DIGITAL")
    _prepare_reviewed_scan_page(old_path, old_tok, 1)
    old_rev = status(old_path, old_tok)["revision"]
    new_rev = status(new_path, new_tok)["revision"]

    # Default-off returns 404 OCR_DISABLED with no-store/nosniff.
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED")
    disabled = post_compare(
        {"session_id": old_id, "revision": old_rev},
        {"session_id": new_id, "revision": new_rev},
        old_tok,
        new_tok,
    )
    expect(disabled, 404, "OCR_DISABLED")
    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")

    # Wrong Origin rejected 403.
    expect(
        post_compare(
            {"session_id": old_id, "revision": old_rev},
            {"session_id": new_id, "revision": new_rev},
            old_tok,
            new_tok,
            origin="http://127.0.0.1:9999",
        ),
        403,
        "OCR_ORIGIN_NOT_ALLOWED",
    )

    # Dual auth precedes side-specific errors (stale revision on valid side not leaked when other token wrong).
    bad_auth = post_compare(
        {"session_id": old_id, "revision": "stale-rev"},
        {"session_id": new_id, "revision": new_rev},
        old_tok,
        "0" * 43,
    )
    expect(bad_auth, 404, "OCR_SESSION_NOT_FOUND")
    assert "side" not in bad_auth.json()

    # DIGITAL vs DIGITAL rejected 422.
    expect(
        post_compare(
            {"session_id": dig2_id, "revision": dig2_sess["revision"]},
            {"session_id": new_id, "revision": new_rev},
            dig2_tok,
            new_tok,
        ),
        422,
        "OCR_INVALID_REQUEST",
    )

    # Same session on both sides rejected 422.
    expect(
        post_compare(
            {"session_id": old_id, "revision": old_rev},
            {"session_id": old_id, "revision": old_rev},
            old_tok,
            old_tok,
        ),
        422,
        "OCR_INVALID_REQUEST",
    )

    # Strict request validation: explicit range=null and extra keys rejected 422.
    expect(
        post_compare(
            {"session_id": old_id, "revision": old_rev, "range": None},
            {"session_id": new_id, "revision": new_rev},
            old_tok,
            new_tok,
        ),
        422,
        "OCR_INVALID_REQUEST",
    )
    expect(
        post_compare(
            {"session_id": old_id, "revision": old_rev},
            {"session_id": new_id, "revision": new_rev},
            old_tok,
            new_tok,
            extra={"unexpected": 1},
        ),
        422,
        "OCR_INVALID_REQUEST",
    )

    # 1) SCAN vs DIGITAL succeeds.
    r1 = post_compare(
        {"session_id": old_id, "revision": old_rev},
        {"session_id": new_id, "revision": new_rev},
        old_tok,
        new_tok,
    )
    assert r1.status_code == 200, r1.text
    assert r1.headers["cache-control"] == "no-store"
    assert r1.headers["x-content-type-options"] == "nosniff"
    body1 = r1.json()
    StructuredComparisonResponse.model_validate(body1)
    assert body1["scan_ocr"]["processing_status"] == "COMPLETE"
    assert body1["scan_ocr"]["old"]["kind"] == "SCAN"
    assert body1["scan_ocr"]["new"]["kind"] == "DIGITAL"
    assert body1["scope_notice"] == config.PDF_SCOPE_NOTICE
    assert "ocr" not in body1
    for doc_key in ("old_document", "new_document"):
        assert "ocr_pages" not in body1[doc_key]
        assert "ocr_lines" not in body1[doc_key]
        assert "ocr_evidence" not in body1[doc_key]
    assert "OCR_CONTENT_UNVERIFIED" in body1["old_document"]["warnings"]
    assert "OCR_CONTENT_UNVERIFIED" not in body1["new_document"]["warnings"]
    # Compare does NOT mutate session revisions!
    assert status(old_path, old_tok)["revision"] == old_rev
    assert status(new_path, new_tok)["revision"] == new_rev

    # 2) DIGITAL vs SCAN succeeds in reverse orientation.
    r2 = post_compare(
        {"session_id": new_id, "revision": new_rev},
        {"session_id": old_id, "revision": old_rev},
        new_tok,
        old_tok,
    )
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["scan_ocr"]["old"]["kind"] == "DIGITAL"
    assert body2["scan_ocr"]["new"]["kind"] == "SCAN"
    assert body2["scope_notice"] == config.PDF_SCOPE_NOTICE

    # 3) SCAN vs SCAN succeeds and STILL emits scope_notice while omitting legacy OCR keys!
    scan2_path, scan2_id, scan2_tok, _ = _create_pdf_session(pdf_b, kind="SCAN")
    _prepare_reviewed_scan_page(scan2_path, scan2_tok, 1)
    scan2_rev = status(scan2_path, scan2_tok)["revision"]
    r3 = post_compare(
        {"session_id": old_id, "revision": old_rev},
        {"session_id": scan2_id, "revision": scan2_rev},
        old_tok,
        scan2_tok,
    )
    assert r3.status_code == 200, r3.text
    body3 = r3.json()
    assert body3["old_document"]["source_type"] == "PLAIN_TEXT"
    assert body3["new_document"]["source_type"] == "PLAIN_TEXT"
    assert body3["scope_notice"] == config.PDF_SCOPE_NOTICE
    assert "ocr" not in body3
    assert "OCR_CONTENT_UNVERIFIED" in body3["old_document"]["warnings"]
    assert "OCR_CONTENT_UNVERIFIED" in body3["new_document"]["warnings"]


def test_reverse_lock_order_no_deadlock_and_operation_id_lifecycle(runtime, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung mot."])
    entered = threading.Event()
    release = threading.Event()

    def hook(descriptor, payload, *, cancel_token=None):
        entered.set()
        release.wait(5.0)
        return None  # fall through to real execute_scan_worker_job

    _install_compare_worker(
        monkeypatch,
        page_texts_by_page={1: [("Dieu 1. Pham vi", []), ("1. Noi dung mot.", [])]},
        compare_hook=hook,
    )
    p1, id1, tok1, _ = _create_pdf_session(pdf, kind="SCAN")
    p2, id2, tok2, _ = _create_pdf_session(pdf, kind="SCAN")
    _prepare_reviewed_scan_page(p1, tok1, 1)
    _prepare_reviewed_scan_page(p2, tok2, 1)
    rev1 = status(p1, tok1)["revision"]
    rev2 = status(p2, tok2)["revision"]

    op_ab = str(uuid4())
    results: dict[str, object] = {}

    def run_ab():
        results["ab"] = post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
            op_id=op_ab,
        )

    def run_ba():
        assert entered.wait(5.0)
        # Both session GETs must expose active COMPARE without changing revisions.
        s1 = status(p1, tok1)
        s2 = status(p2, tok2)
        assert s1["active"] == {"operation_id": op_ab, "stage": "COMPARE", "page": None}
        assert s2["active"] == {"operation_id": op_ab, "stage": "COMPARE", "page": None}
        assert s1["revision"] == rev1
        assert s2["revision"] == rev2
        # Reverse-order compare (B, A) must fail fast with 409 OCR_SESSION_BUSY, never deadlock.
        results["ba"] = post_compare(
            {"session_id": id2, "revision": rev2},
            {"session_id": id1, "revision": rev1},
            tok2,
            tok1,
        )
        # Duplicate in-flight op_id on (A, B) also returns busy.
        results["dup"] = post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
            op_id=op_ab,
        )
        # Review write while compare is active returns 409 OCR_SESSION_BUSY.
        results["rev_busy"] = put_review(
            p1,
            tok1,
            {
                "recognition_revision": None,
                "expected_review_revision": None,
                "disposition": "EXCLUDED",
                "text": "",
                "excluded_line_ids": [],
            },
            page=1,
        )
        release.set()

    t1 = threading.Thread(target=run_ab)
    t2 = threading.Thread(target=run_ba)
    t1.start()
    t2.start()
    t1.join(10.0)
    t2.join(10.0)
    assert not t1.is_alive() and not t2.is_alive()

    assert results["ab"].status_code == 200
    expect_err(results["ba"], 409, "OCR_SESSION_BUSY", side="old")
    expect_err(results["dup"], 409, "OCR_SESSION_BUSY", side="old")
    expect(results["rev_busy"], 409, "OCR_SESSION_BUSY")

    # True simultaneous reverse-lock-order barrier race: (A, B) vs (B, A) -> one wins 200, other gets 409 OCR_SESSION_BUSY.
    entered.clear()
    release.clear()
    barrier = threading.Barrier(2)
    race_out: dict[str, object] = {}

    def race(label, a_id, a_rev, a_tok, b_id, b_rev, b_tok):
        barrier.wait(5.0)
        race_out[label] = post_compare(
            {"session_id": a_id, "revision": a_rev},
            {"session_id": b_id, "revision": b_rev},
            a_tok,
            b_tok,
        )

    def unblocker():
        if entered.wait(5.0):
            time.sleep(0.05)
            release.set()

    rt1 = threading.Thread(target=race, args=("ab", id1, rev1, tok1, id2, rev2, tok2))
    rt2 = threading.Thread(target=race, args=("ba", id2, rev2, tok2, id1, rev1, tok1))
    ru = threading.Thread(target=unblocker)
    rt1.start()
    rt2.start()
    ru.start()
    rt1.join(10.0)
    rt2.join(10.0)
    ru.join(10.0)
    assert not rt1.is_alive() and not rt2.is_alive()
    statuses = sorted((race_out["ab"].status_code, race_out["ba"].status_code))
    assert statuses == [200, 409], (race_out["ab"].text, race_out["ba"].text)
    loser = race_out["ab"] if race_out["ab"].status_code == 409 else race_out["ba"]
    expect_err(loser, 409, "OCR_SESSION_BUSY", side=loser.json()["side"])

    # Terminal compare ID is superseded; cancel on terminal returns TERMINAL.
    expect(
        post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
            op_id=op_ab,
        ),
        409,
        "OCR_ATTEMPT_SUPERSEDED",
    )
    assert cancel(p1, op_ab, tok1).json() == {"status": "TERMINAL"}

    # Reusing a known RECOGNIZE op_id for COMPARE is rejected 422 OCR_INVALID_REQUEST.
    known_rec_op = next(iter(runtime.registry._sessions[id1].operations))
    assert runtime.registry._sessions[id1].operations[known_rec_op].view.stage != "COMPARE"
    expect(
        post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
            op_id=known_rec_op,
        ),
        422,
        "OCR_INVALID_REQUEST",
    )


def test_digital_primary_cancellation_and_secondary_isolation(runtime, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung hop dong."])
    entered = threading.Event()
    cancelled_seen = threading.Event()

    def hook(descriptor, payload, *, cancel_token=None):
        entered.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if cancel_token is not None and cancel_token.is_cancelled():
                cancelled_seen.set()
                from app.core.scan_ocr_config import ScanOCRCancelledError
                raise ScanOCRCancelledError()
            time.sleep(0.01)
        return None

    _install_compare_worker(
        monkeypatch,
        page_texts_by_page={1: [("Dieu 1. Pham vi", []), ("1. Noi dung hop dong.", [])]},
        compare_hook=hook,
    )
    dig_path, dig_id, dig_tok, _ = _create_pdf_session(pdf, kind="DIGITAL")
    scan_path, scan_id, scan_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    _prepare_reviewed_scan_page(scan_path, scan_tok, 1)
    dig_rev = status(dig_path, dig_tok)["revision"]
    scan_rev = status(scan_path, scan_tok)["revision"]

    # 1) Pre-admission cancel on DIGITAL primary returns CANCEL_REQUESTED and rejects dispatch with 0 attempts charged.
    pre_op = str(uuid4())
    c_pre = cancel(dig_path, pre_op, dig_tok)
    assert c_pre.status_code == 200 and c_pre.json() == {"status": "CANCEL_REQUESTED"}
    expect(
        post_compare(
            {"session_id": dig_id, "revision": dig_rev},
            {"session_id": scan_id, "revision": scan_rev},
            dig_tok,
            scan_tok,
            op_id=pre_op,
        ),
        409,
        "OCR_OPERATION_CANCELLED",
    )
    assert runtime.registry._sessions[dig_id].compare_attempts == 0
    assert runtime.registry._sessions[scan_id].compare_attempts == 0

    # 2) Active cancel addressed to secondary SCAN does NOT cancel; cancel addressed to DIGITAL primary DOES cancel.
    active_op = str(uuid4())
    outcome = {}

    def run_cmp():
        outcome["resp"] = post_compare(
            {"session_id": dig_id, "revision": dig_rev},
            {"session_id": scan_id, "revision": scan_rev},
            dig_tok,
            scan_tok,
            op_id=active_op,
        )

    th = threading.Thread(target=run_cmp)
    th.start()
    assert entered.wait(5.0)
    # Cancel addressed to secondary must NOT cancel the running compare!
    sec_cancel = cancel(scan_path, active_op, scan_tok)
    assert sec_cancel.status_code == 200
    time.sleep(0.05)
    assert not cancelled_seen.is_set()
    # Now cancel addressed to DIGITAL primary (even with rate budget drained!) MUST cancel.
    runtime.registry._sessions[dig_id].rate = 0
    prim_cancel = cancel(dig_path, active_op, dig_tok)
    assert prim_cancel.status_code == 200 and prim_cancel.json() == {"status": "CANCEL_REQUESTED"}
    assert cancelled_seen.wait(5.0)
    th.join(5.0)
    expect(outcome["resp"], 409, "OCR_OPERATION_CANCELLED")
    assert runtime.registry._sessions[dig_id].compare_attempts == 1
    assert runtime.registry._sessions[scan_id].compare_attempts == 1
    # Terminal cancel is rate-limited (only active cancel bypasses rate limit); after refill it returns TERMINAL.
    expect(cancel(dig_path, active_op, dig_tok), 429, "OCR_OPERATION_QUOTA")
    runtime.registry._sessions[dig_id].rate = 20
    assert cancel(dig_path, active_op, dig_tok).json() == {"status": "TERMINAL"}


def test_compare_review_stale_and_expiry_or_delete_races(runtime, clock, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung hop dong."])
    entered = threading.Event()
    release = threading.Event()

    def hook(descriptor, payload, *, cancel_token=None):
        entered.set()
        release.wait(5.0)
        return None

    _install_compare_worker(
        monkeypatch,
        page_texts_by_page={1: [("Dieu 1. Pham vi", []), ("1. Noi dung hop dong.", [])]},
        compare_hook=hook,
    )
    p1, id1, tok1, _ = _create_pdf_session(pdf, kind="SCAN")
    p2, id2, tok2, _ = _create_pdf_session(pdf, kind="DIGITAL")
    rec1, rev1_res = _prepare_reviewed_scan_page(p1, tok1, 1)
    old_rev = status(p1, tok1)["revision"]
    new_rev = status(p2, tok2)["revision"]

    # Review update advances revision -> stale compare returns 409 OCR_STALE_REVISION with side="old".
    upd = put_review(
        p1,
        tok1,
        {
            "recognition_revision": rec1["recognition_revision"],
            "expected_review_revision": rev1_res["review"]["review_revision"],
            "disposition": "CHECKED_AGAINST_IMAGE",
            "text": "Dieu 1. Pham vi\n1. Noi dung da sua.",
            "excluded_line_ids": [],
        },
        page=1,
    )
    assert upd.status_code == 200
    stale = post_compare(
        {"session_id": id1, "revision": old_rev},
        {"session_id": id2, "revision": new_rev},
        tok1,
        tok2,
    )
    expect_err(stale, 409, "OCR_STALE_REVISION", side="old")
    fresh_rev = upd.json()["revision"]

    # Expiry of secondary session while compare is running cancels compare and cleans up cleanly.
    out = {}

    def run_cmp():
        out["resp"] = post_compare(
            {"session_id": id1, "revision": fresh_rev},
            {"session_id": id2, "revision": new_rev},
            tok1,
            tok2,
        )

    th = threading.Thread(target=run_cmp)
    th.start()
    assert entered.wait(5.0)
    # Digital PUT /selection while leased returns 409 OCR_SESSION_BUSY.
    sel_busy = request(
        "PUT",
        f"{p2}/selection",
        headers=headers(tok2),
        content=json.dumps({"first_page": 1, "last_page": 1}),
    )
    expect(sel_busy, 409, "OCR_SESSION_BUSY")
    # Advance clock past DIGITAL unconfirmed idle TTL (5 min) and sweep while compare is leased.
    clock.now += 6 * 60
    runtime.registry.sweep()
    release.set()
    th.join(5.0)
    expect(out["resp"], 409, "OCR_OPERATION_CANCELLED")
    assert id2 not in runtime.registry._sessions
    # Subsequent compare with expired secondary returns 410 OCR_SESSION_EXPIRED (side="new").
    exp_resp = post_compare(
        {"session_id": id1, "revision": fresh_rev},
        {"session_id": id2, "revision": new_rev},
        tok1,
        tok2,
    )
    expect_err(exp_resp, 410, "OCR_SESSION_EXPIRED", side="new")

    # DELETE of primary while compare is running cancels compare and disposes cleanly once leases release.
    p3, id3, tok3, s3 = _create_pdf_session(pdf, kind="DIGITAL")
    entered.clear()
    release.clear()
    del_out = {}

    def run_cmp_del():
        del_out["resp"] = post_compare(
            {"session_id": id1, "revision": fresh_rev},
            {"session_id": id3, "revision": s3["revision"]},
            tok1,
            tok3,
        )

    th2 = threading.Thread(target=run_cmp_del)
    th2.start()
    assert entered.wait(5.0)
    del_resp = request("DELETE", p1, headers=headers(tok1))
    assert del_resp.status_code == 204
    release.set()
    th2.join(5.0)
    expect(del_out["resp"], 409, "OCR_OPERATION_CANCELLED")
    assert id1 not in runtime.registry._sessions


def test_range_projection_digital_f11_and_20_21_cap(runtime, monkeypatch):
    # 4-page digital PDF: page 1 has off-scope image & unique text, page 2-3 have clauses + in-scope image on page 3, page 4 off-scope.
    digital_pdf = _build_digital_pdf(
        [
            "Dieu 1. Offscope\nOFFSCOPE_PAGE_ONE_TEXT",
            "2. Khoan hai tren trang hai.",
            "Dieu 3. Gia tri\n1. Gia 500 dong.",
            "Dieu 4. Offscope\nOFFSCOPE_PAGE_FOUR_TEXT",
        ],
        image_pages={1, 3},
    )
    scan_pdf_15 = _build_digital_pdf([f"Dieu {i}. Muc {i}\n1. Noi dung {i}." for i in range(1, 16)])
    scan_pdf_20 = _build_digital_pdf([f"Dieu {i}. Muc {i}\n1. Noi dung {i}." for i in range(1, 21)])
    digital_pdf_25 = _build_digital_pdf([f"Dieu {i}. Muc {i}\n1. Noi dung {i}." for i in range(1, 26)])
    _install_compare_worker(monkeypatch)

    dig_path, dig_id, dig_tok, dig_sess = _create_pdf_session(digital_pdf, kind="DIGITAL")
    s1_path, s1_id, s1_tok, _ = _create_pdf_session(scan_pdf_15, kind="SCAN")
    s2_path, s2_id, s2_tok, _ = _create_pdf_session(scan_pdf_15, kind="SCAN")

    # Seed pages 1..11 of s1 and 1..10 of s2 as reviewed (with page 11 of s1 EXCLUDED to prove cap counts BEFORE exclusions!).
    s1_pages = {}
    for p in range(1, 11):
        txt = f"Dieu {p}. Muc {p}\n1. Noi dung {p}."
        rec = Recognition(
            page=p, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
            effective_language="vie+eng", source="OCR", text=txt,
            lines=[Line(line_id="1", span=(0, len(txt)), source="OCR", box=(0.0, 0.0, 100.0, 20.0), words=[])],
            tables=[], warnings=[], blank_suggested=False, wall_ms=10,
        )
        s1_pages[p] = {
            "recognition": rec,
            "review_write": {
                "recognition_revision": rec.recognition_revision,
                "expected_review_revision": None,
                "disposition": "CHECKED_AGAINST_IMAGE",
                "text": txt,
                "excluded_line_ids": [],
            },
        }
    s1_pages[11] = {
        "recognition": None,
        "review_write": {
            "recognition_revision": None,
            "expected_review_revision": None,
            "disposition": "EXCLUDED",
            "text": "",
            "excluded_line_ids": [],
        },
    }
    rev_s1 = _seed_custom_scan_session(runtime, s1_id, first_page=1, last_page=15, pages_spec=s1_pages)
    rev_s2 = _seed_custom_scan_session(
        runtime, s2_id, first_page=1, last_page=15, pages_spec={p: s1_pages[p] for p in range(1, 11)},
    )

    # 11 projected scan pages (even with page 11 EXCLUDED!) + 10 projected scan pages = 21 -> 422 OCR_PAGE_LIMIT_EXCEEDED.
    expect(
        post_compare(
            {"session_id": s1_id, "revision": rev_s1, "range": {"first_page": 1, "last_page": 11}},
            {"session_id": s2_id, "revision": rev_s2, "range": {"first_page": 1, "last_page": 10}},
            s1_tok,
            s2_tok,
        ),
        422,
        "OCR_PAGE_LIMIT_EXCEEDED",
    )

    # Projecting to 10 + 10 = 20 -> ALLOWED even though full selection is 15 + 15 and pages 12..15 are unreviewed!
    ok20 = post_compare(
        {"session_id": s1_id, "revision": rev_s1, "range": {"first_page": 1, "last_page": 10}},
        {"session_id": s2_id, "revision": rev_s2, "range": {"first_page": 1, "last_page": 10}},
        s1_tok,
        s2_tok,
    )
    assert ok20.status_code == 200, ok20.text
    b20 = ok20.json()
    assert len(b20["scan_ocr"]["old"]["pages"]) == 10
    assert b20["scan_ocr"]["old"]["selection"]["last_page"] == 15
    assert b20["scan_ocr"]["old"]["range"] == {"first_page": 1, "last_page": 10}
    assert "OCR_SCOPE_PARTIAL" in b20["old_document"]["warnings"]

    # Missing confirmation on projected page 12 returns 409 OCR_CONFIRMATION_REQUIRED with side and missing_pages=[12].
    unconf = post_compare(
        {"session_id": s1_id, "revision": rev_s1, "range": {"first_page": 10, "last_page": 12}},
        {"session_id": dig_id, "revision": dig_sess["revision"]},
        s1_tok,
        dig_tok,
    )
    expect_err(unconf, 409, "OCR_CONFIRMATION_REQUIRED", side="old", missing_pages=[12])

    # Out-of-selection range returns 422 OCR_INVALID_PAGE_RANGE with side.
    expect_err(
        post_compare(
            {"session_id": s1_id, "revision": rev_s1, "range": {"first_page": 1, "last_page": 16}},
            {"session_id": dig_id, "revision": dig_sess["revision"]},
            s1_tok,
            dig_tok,
        ),
        422,
        "OCR_INVALID_PAGE_RANGE",
        side="old",
    )

    # Digital F-11 projection: pages 2..3 of 4-page digital PDF excludes page 1 & 4 text/image warnings while keeping page 3 image!
    dig_proj = post_compare(
        {"session_id": s1_id, "revision": rev_s1, "range": {"first_page": 1, "last_page": 2}},
        {"session_id": dig_id, "revision": dig_sess["revision"], "range": {"first_page": 2, "last_page": 3}},
        s1_tok,
        dig_tok,
    )
    assert dig_proj.status_code == 200, dig_proj.text
    bdp = dig_proj.json()
    StructuredComparisonResponse.model_validate(bdp)
    assert bdp["new_document"]["page_count"] == 4
    new_texts = "\n".join(n["own_text"] for n in bdp["new_document"]["nodes"])
    assert "OFFSCOPE_PAGE_ONE_TEXT" not in new_texts
    assert "OFFSCOPE_PAGE_FOUR_TEXT" not in new_texts
    assert "Khoan hai tren trang hai" in new_texts
    assert "DIGITAL_IMAGE_PAGES:new=3" in bdp["warnings"]
    assert not any("new=1" in w for w in bdp["warnings"])
    assert bdp["new_document"]["page_warnings"][0]["warnings"] == []
    assert bdp["new_document"]["page_warnings"][3]["warnings"] == []
    assert "OCR_SCOPE_PARTIAL" in bdp["new_document"]["warnings"]
    assert any("OCR_SCOPE_PARENT_UNAVAILABLE" in n["warnings"] for n in bdp["new_document"]["nodes"])
    assert bdp["scan_ocr"]["new"]["selection"] == {"first_page": 1, "last_page": 4}
    assert bdp["scan_ocr"]["new"]["range"] == {"first_page": 2, "last_page": 3}

    # 20 scan pages + 25 digital pages -> digital contributes 0 to 20-page scan cap -> ALLOWED!
    s20_path, s20_id, s20_tok, _ = _create_pdf_session(scan_pdf_20, kind="SCAN")
    d25_path, d25_id, d25_tok, d25_sess = _create_pdf_session(digital_pdf_25, kind="DIGITAL")
    s20_spec = {}
    for p in range(1, 21):
        txt = f"Dieu {p}. Muc {p}\n1. Noi dung {p}."
        rec = Recognition(
            page=p, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
            effective_language="vie+eng", source="OCR", text=txt,
            lines=[Line(line_id="1", span=(0, len(txt)), source="OCR", box=(0.0, 0.0, 100.0, 20.0), words=[])],
            tables=[], warnings=[], blank_suggested=False, wall_ms=10,
        )
        s20_spec[p] = {
            "recognition": rec,
            "review_write": {
                "recognition_revision": rec.recognition_revision,
                "expected_review_revision": None,
                "disposition": "CHECKED_AGAINST_IMAGE",
                "text": txt,
                "excluded_line_ids": [],
            },
        }
    rev_s20 = _seed_custom_scan_session(runtime, s20_id, first_page=1, last_page=20, pages_spec=s20_spec)
    ok_20_25 = post_compare(
        {"session_id": s20_id, "revision": rev_s20},
        {"session_id": d25_id, "revision": d25_sess["revision"]},
        s20_tok,
        d25_tok,
    )
    assert ok_20_25.status_code == 200, ok_20_25.text


def test_no_false_definitive_result_on_empty_side(runtime, monkeypatch):
    valid_pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Co noi dung."])
    blank_digital_pdf = _build_digital_pdf(["", "   "])
    _install_compare_worker(monkeypatch)

    s_path, s_id, s_tok, _ = _create_pdf_session(valid_pdf, kind="SCAN")
    d_valid_path, d_valid_id, d_valid_tok, d_valid_sess = _create_pdf_session(valid_pdf, kind="DIGITAL")
    d_blank_path, d_blank_id, d_blank_tok, d_blank_sess = _create_pdf_session(blank_digital_pdf, kind="DIGITAL")

    # 1) SCAN side with only EXCLUDED page -> 409 OCR_NO_COMPARABLE_TEXT (side="old").
    rev_excl = _seed_custom_scan_session(
        runtime,
        s_id,
        first_page=1,
        last_page=1,
        pages_spec={
            1: {
                "recognition": None,
                "review_write": {
                    "recognition_revision": None,
                    "expected_review_revision": None,
                    "disposition": "EXCLUDED",
                    "text": "",
                    "excluded_line_ids": [],
                },
            }
        },
    )
    r_excl = post_compare(
        {"session_id": s_id, "revision": rev_excl},
        {"session_id": d_valid_id, "revision": d_valid_sess["revision"]},
        s_tok,
        d_valid_tok,
    )
    expect_err(r_excl, 409, "OCR_NO_COMPARABLE_TEXT", side="old")

    # 2) Valid SCAN vs blank DIGITAL -> 409 OCR_NO_COMPARABLE_TEXT (side="new"), never a false DELETED result!
    rec = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text="Dieu 1. Pham vi\n1. Co noi dung.",
        lines=[Line(line_id="1", span=(0, 31), source="OCR", box=(0.0, 0.0, 100.0, 20.0), words=[])],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rev_ok = _seed_custom_scan_session(
        runtime,
        s_id,
        first_page=1,
        last_page=1,
        pages_spec={
            1: {
                "recognition": rec,
                "review_write": {
                    "recognition_revision": rec.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": rec.text,
                    "excluded_line_ids": [],
                },
            }
        },
    )
    r_blank = post_compare(
        {"session_id": s_id, "revision": rev_ok},
        {"session_id": d_blank_id, "revision": d_blank_sess["revision"]},
        s_tok,
        d_blank_tok,
    )
    expect_err(r_blank, 409, "OCR_NO_COMPARABLE_TEXT", side="new")


def test_clean_auto_mixed_and_digital_image_pages_validation(runtime, monkeypatch):
    txt = "Dieu 1. Pham vi\n1. Noi dung sach."
    pdf = _build_digital_pdf([txt])
    _install_compare_worker(monkeypatch)

    s_path, s_id, s_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    d_path, d_id, d_tok, d_sess = _create_pdf_session(pdf, kind="DIGITAL")

    rec_pdf_text = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language=None, source="PDF_TEXT", text=txt,
        lines=[
            Line(line_id="1", span=(0, 15), source="PDF_TEXT", box=(0.0, 0.0, 100.0, 14.0), words=[]),
            Line(line_id="2", span=(16, len(txt)), source="PDF_TEXT", box=(0.0, 20.0, 100.0, 34.0), words=[]),
        ],
        tables=[],
        warnings=[Warning(code="DIGITAL_IMAGE_PAGES", detail="Trang có hình ảnh nhúng")],
        blank_suggested=False,
        wall_ms=5,
    )
    rev_s = _seed_custom_scan_session(
        runtime,
        s_id,
        policy="AUTO_MIXED",
        first_page=1,
        last_page=1,
        pages_spec={
            1: {
                "recognition": rec_pdf_text,
                "review_write": {
                    "recognition_revision": rec_pdf_text.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": txt,
                    "excluded_line_ids": [],
                },
            }
        },
    )
    resp = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok,
        d_tok,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    StructuredComparisonResponse.model_validate(body)
    # Clean AUTO_MIXED PDF_TEXT: doc still carries OCR_CONTENT_UNVERIFIED, nodes stay clean PDF_TEXT without OCR warnings,
    # and DIGITAL_IMAGE_PAGES:old=1 is accepted on the PLAIN_TEXT side!
    assert "OCR_CONTENT_UNVERIFIED" in body["old_document"]["warnings"]
    assert body["old_document"]["needs_review"] is True
    assert "DIGITAL_IMAGE_PAGES:old=1" in body["warnings"]
    assert all("OCR_CONTENT_UNVERIFIED" not in n["warnings"] for n in body["old_document"]["nodes"])
    assert all(r["kind"] == "PDF_TEXT" for r in body["scan_ocr"]["old"]["pages"][0]["provenance_runs"])

    # Validator rejects DIGITAL_IMAGE_PAGES on PLAIN_TEXT when policy is FORCE_OCR or source is OCR or legacy (no scan_ocr).
    bad_force = copy.deepcopy(body)
    bad_force["scan_ocr"]["old"]["selection"]["policy"] = "FORCE_OCR"
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(bad_force)

    bad_ocr_src = copy.deepcopy(body)
    bad_ocr_src["scan_ocr"]["old"]["pages"][0]["recognition_source"] = "OCR"
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(bad_ocr_src)

    bad_legacy = copy.deepcopy(body)
    bad_legacy["scan_ocr"] = None
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(bad_legacy)

    # Also verify DIGITAL out-of-range DIGITAL_IMAGE_PAGES is rejected when scan_ocr is present.
    pdf2 = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung sach.", "Dieu 2. Khac\n1. Trang hai."], image_pages={2})
    d2_path, d2_id, d2_tok, d2_sess = _create_pdf_session(pdf2, kind="DIGITAL")
    resp2 = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d2_id, "revision": d2_sess["revision"], "range": {"first_page": 1, "last_page": 1}},
        s_tok,
        d2_tok,
    )
    assert resp2.status_code == 200, resp2.text
    b2 = resp2.json()
    bad_dig_scope = copy.deepcopy(b2)
    bad_dig_scope["warnings"] = sorted(
        [w for w in bad_dig_scope["warnings"] if not w.startswith("DIGITAL_IMAGE_PAGES")]
        + ["DIGITAL_IMAGE_PAGES:new=2"]
    )
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(bad_dig_scope)


def test_nodeless_warnings_processing_status_and_scope_gap_barriers(runtime, monkeypatch):
    # 3-page scan: page 1 COMPLETE (identical), page 2 EXCLUDED (with failed attempt + warning), page 3 COMPLETE continuation!
    p1_txt = "Dieu 1. Pham vi\n1. Khong chap nhan thay doi 500."
    p3_txt = "2. Khoan sau trang loai tru."
    pdf3 = _build_digital_pdf([p1_txt, "Trang 2", p3_txt])
    _install_compare_worker(monkeypatch)

    s1_path, s1_id, s1_tok, _ = _create_pdf_session(pdf3, kind="SCAN")
    s2_path, s2_id, s2_tok, _ = _create_pdf_session(pdf3, kind="SCAN")

    rec1 = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=p1_txt,
        lines=[
            Line(line_id="1", span=(0, 15), source="OCR", box=(0.0, 0.0, 100.0, 14.0), words=[]),
            Line(line_id="2", span=(16, len(p1_txt)), source="OCR", box=(0.0, 20.0, 100.0, 34.0), words=[]),
        ],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rec3 = Recognition(
        page=3, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=p3_txt,
        lines=[Line(line_id="1", span=(0, len(p3_txt)), source="OCR", box=(0.0, 0.0, 100.0, 14.0), words=[])],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    pages_spec = {
        1: {
            "recognition": rec1,
            "review_write": {
                "recognition_revision": rec1.recognition_revision,
                "expected_review_revision": None,
                "disposition": "CHECKED_AGAINST_IMAGE",
                "text": p1_txt,
                "excluded_line_ids": [],
            },
        },
        2: {
            "recognition": None,
            "failed_attempt_warning_codes": ["PROCESSING_TIMEOUT"],
            "review_write": {
                "recognition_revision": None,
                "expected_review_revision": None,
                "disposition": "EXCLUDED",
                "text": "",
                "excluded_line_ids": [],
            },
        },
        3: {
            "recognition": rec3,
            "review_write": {
                "recognition_revision": rec3.recognition_revision,
                "expected_review_revision": None,
                "disposition": "CHECKED_AGAINST_IMAGE",
                "text": p3_txt,
                "excluded_line_ids": [],
            },
        },
    }
    rev1 = _seed_custom_scan_session(runtime, s1_id, first_page=1, last_page=3, pages_spec=pages_spec)
    rev2 = _seed_custom_scan_session(runtime, s2_id, first_page=1, last_page=3, pages_spec=pages_spec)

    resp = post_compare(
        {"session_id": s1_id, "revision": rev1},
        {"session_id": s2_id, "revision": rev2},
        s1_tok,
        s2_tok,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    StructuredComparisonResponse.model_validate(body)
    # Identical text on both sides (all rows UNCHANGED), YET nodeless warnings, scope gap, and critical spans survive!
    assert all(row["category"] == "UNCHANGED" for row in body["alignments"])
    assert body["scan_ocr"]["processing_status"] == "PARTIAL"
    assert "OCR_PAGES_EXCLUDED" in body["warnings"]
    assert "OCR_SCOPE_PARTIAL" in body["warnings"]
    assert "OCR_SCOPE_GAP_CONTINUATION" in body["warnings"]
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in body["warnings"]
    assert "PROCESSING_TIMEOUT" in body["scan_ocr"]["old"]["pages"][1]["failed_attempt_warning_codes"]
    assert "PROCESSING_TIMEOUT" in body["old_document"]["warnings"]
    assert all(row["needs_review"] for row in body["alignments"])

    # Manual recovery on FAILED only -> processing_status == INCOMPLETE.
    s3_path, s3_id, s3_tok, _ = _create_pdf_session(_build_digital_pdf(["Page 1"]), kind="SCAN")
    d3_path, d3_id, d3_tok, d3_sess = _create_pdf_session(_build_digital_pdf([p1_txt]), kind="DIGITAL")
    failed_rev = _revision()
    rev3 = _seed_custom_scan_session(
        runtime,
        s3_id,
        first_page=1,
        last_page=1,
        pages_spec={
            1: {
                "recognition": Recognition(
                    page=1, recognition_revision=failed_rev, status="FAILED", requested_language="vie+eng",
                    effective_language=None, source=None, text="", lines=[], tables=[],
                    warnings=[Warning(code="OCR_UNRECOGNIZED_INK", detail="Không nhận dạng được chữ")],
                    blank_suggested=False, wall_ms=0,
                ),
                "recognition_status": "FAILED",
                "recognition_revision": failed_rev,
                "retained_warning_codes": ("OCR_UNRECOGNIZED_INK",),
                "failed_attempt_warning_codes": ["OCR_UNRECOGNIZED_INK"],
                "review_write": {
                    "recognition_revision": failed_rev,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": p1_txt,
                    "excluded_line_ids": [],
                },
            }
        },
    )
    r_inc = post_compare(
        {"session_id": s3_id, "revision": rev3},
        {"session_id": d3_id, "revision": d3_sess["revision"]},
        s3_tok,
        d3_tok,
    )
    assert r_inc.status_code == 200, r_inc.text
    b_inc = r_inc.json()
    assert b_inc["scan_ocr"]["processing_status"] == "INCOMPLETE"
    assert "OCR_FAILED" in b_inc["warnings"]
    assert "OCR_USER_EDITED" in b_inc["warnings"]
    assert b_inc["scan_ocr"]["old"]["pages"][0]["edited_line_count"] == 2


def test_table_unassessed_and_p3c_adapter_seam(runtime, monkeypatch):
    # Two tables on page 1: t_ok (CANDIDATE preserved) and t_broken (CANDIDATE with tab dropped -> UNASSESSED),
    # plus page 2 with UNRESOLVED hint.
    p1_orig = "Dieu 1. Bieu phi\nHang muc\tGia\nGoi A\t100\nTen\tSo luong\nMuc 1\t5"
    p1_edit = "Dieu 1. Bieu phi\nHang muc\tGia\nGoi A\t100\nTen So luong\nMuc 1 5"
    p2_txt = "Ghi chu khong co bang ro rang"
    pdf = _build_digital_pdf([p1_orig, p2_txt])
    _install_compare_worker(monkeypatch)

    s1_path, s1_id, s1_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    s2_path, s2_id, s2_tok, _ = _create_pdf_session(pdf, kind="SCAN")

    def _lines_from_text(text: str) -> list[Line]:
        out, pos = [], 0
        for idx, line in enumerate(text.split("\n"), start=1):
            out.append(Line(line_id=str(idx), span=(pos, pos + len(line)), source="OCR", box=(0.0, float(idx * 15), 100.0, float(idx * 15 + 12)), words=[]))
            pos += len(line) + 1
        return out

    lines1 = _lines_from_text(p1_orig)
    rec1 = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=p1_orig, lines=lines1,
        tables=[
            TableHint(
                table_id="t_ok", box=(0.0, 20.0, 100.0, 60.0), line_ids=["2", "3"],
                rows=[
                    [HintCell(spans=[lines1[1].span], box=None), HintCell(spans=[lines1[1].span], box=None)],
                    [HintCell(spans=[lines1[2].span], box=None), HintCell(spans=[lines1[2].span], box=None)],
                ],
                assessment="CANDIDATE",
            ),
            TableHint(
                table_id="t_broken", box=(0.0, 70.0, 100.0, 110.0), line_ids=["4", "5"],
                rows=[
                    [HintCell(spans=[lines1[3].span], box=None), HintCell(spans=[lines1[3].span], box=None)],
                    [HintCell(spans=[lines1[4].span], box=None), HintCell(spans=[lines1[4].span], box=None)],
                ],
                assessment="CANDIDATE",
            ),
        ],
        warnings=[], blank_suggested=False, wall_ms=10,
    )
    lines2 = _lines_from_text(p2_txt)
    rec2 = Recognition(
        page=2, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=p2_txt, lines=lines2,
        tables=[
            TableHint(
                table_id="t_unres", box=(0.0, 10.0, 100.0, 40.0), line_ids=["1"],
                rows=[], assessment="UNRESOLVED",
            )
        ],
        warnings=[], blank_suggested=False, wall_ms=10,
    )

    rev1 = _seed_custom_scan_session(
        runtime, s1_id, first_page=1, last_page=2,
        pages_spec={
            1: {
                "recognition": rec1,
                "review_write": {
                    "recognition_revision": rec1.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": p1_edit,
                    "excluded_line_ids": [],
                },
            },
            2: {
                "recognition": rec2,
                "review_write": {
                    "recognition_revision": rec2.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": p2_txt,
                    "excluded_line_ids": [],
                },
            },
        },
    )
    rev2 = _seed_custom_scan_session(
        runtime, s2_id, first_page=1, last_page=2,
        pages_spec={
            1: {
                "recognition": rec1,
                "review_write": {
                    "recognition_revision": rec1.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": p1_orig,
                    "excluded_line_ids": [],
                },
            },
            2: {
                "recognition": rec2,
                "review_write": {
                    "recognition_revision": rec2.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": p2_txt,
                    "excluded_line_ids": [],
                },
            },
        },
    )
    resp = post_compare(
        {"session_id": s1_id, "revision": rev1},
        {"session_id": s2_id, "revision": rev2},
        s1_tok,
        s2_tok,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    StructuredComparisonResponse.model_validate(body)
    old_p1_tables = {t["table_id"]: t for t in body["scan_ocr"]["old"]["pages"][0]["tables"]}
    assert old_p1_tables["t_ok"]["assessment"] == "STRUCTURED"
    assert old_p1_tables["t_ok"]["node_id"] is not None
    assert old_p1_tables["t_ok"]["table_index"] == 0
    assert old_p1_tables["t_broken"]["assessment"] == "UNASSESSED"
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in old_p1_tables["t_broken"]["warning_codes"]
    old_p2_tables = {t["table_id"]: t for t in body["scan_ocr"]["old"]["pages"][1]["tables"]}
    assert old_p2_tables["t_unres"]["assessment"] == "UNASSESSED"
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in body["warnings"]
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in body["old_document"]["warnings"]
    # Complete semantics must NEVER set row review_priority=UNASSESSED solely for a table refusal!
    assert body["semantic_stage"]["status"] == "COMPLETE"
    assert all(row["review_priority"] != "UNASSESSED" for row in body["alignments"])

    # Now verify overlapping UNRESOLVED hint on a parsed paired grid converts TableDiffResult -> REFUSED_IRREGULAR
    # (omitting unsupported cell diffs while keeping row review_priority != UNASSESSED).
    tbl_txt = "Dieu 1. Bieu phi\nHang muc\tGia\nGoi A\t100"
    tbl_txt2 = "Dieu 1. Bieu phi\nHang muc\tGia\nGoi A\t200"
    pdf_t = _build_digital_pdf([tbl_txt])
    st1_path, st1_id, st1_tok, _ = _create_pdf_session(pdf_t, kind="SCAN")
    st2_path, st2_id, st2_tok, _ = _create_pdf_session(pdf_t, kind="SCAN")
    lt1 = _lines_from_text(tbl_txt)
    lt2 = _lines_from_text(tbl_txt2)
    rec_unres_grid = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=tbl_txt, lines=lt1,
        tables=[TableHint(table_id="t_ambig", box=(0.0, 20.0, 100.0, 60.0), line_ids=["2", "3"], rows=[], assessment="UNRESOLVED")],
        warnings=[], blank_suggested=False, wall_ms=10,
    )
    rec_clean_grid = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text=tbl_txt2, lines=lt2,
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rt1 = _seed_custom_scan_session(
        runtime, st1_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_unres_grid, "review_write": {
            "recognition_revision": rec_unres_grid.recognition_revision,
            "expected_review_revision": None, "disposition": "CHECKED_AGAINST_IMAGE",
            "text": tbl_txt, "excluded_line_ids": [],
        }}},
    )
    rt2 = _seed_custom_scan_session(
        runtime, st2_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_clean_grid, "review_write": {
            "recognition_revision": rec_clean_grid.recognition_revision,
            "expected_review_revision": None, "disposition": "CHECKED_AGAINST_IMAGE",
            "text": tbl_txt2, "excluded_line_ids": [],
        }}},
    )
    r_ref = post_compare({"session_id": st1_id, "revision": rt1}, {"session_id": st2_id, "revision": rt2}, st1_tok, st2_tok)
    assert r_ref.status_code == 200, r_ref.text
    b_ref = r_ref.json()
    StructuredComparisonResponse.model_validate(b_ref)
    all_tds = [td for row in b_ref["alignments"] for td in row.get("table_diffs", [])]
    assert all_tds, "expected matched table_diff converted to REFUSED_IRREGULAR"
    assert all(td["table_status"] == "REFUSED_IRREGULAR" and td["rows"] == [] and td["columns"] == [] for td in all_tds)
    assert all("TABLE_REQUIRES_MANUAL_REVIEW" in td["warnings"] for td in all_tds)
    assert all(row["review_priority"] != "UNASSESSED" for row in b_ref["alignments"])


def test_8mib_trim_overlay_then_excerpts_then_reject(runtime, monkeypatch):
    # Scan vs Digital with edits on old SCAN so we can test all 3 steps of F-12 size shedding:
    # Step 1: drop overlay geometry; Step 2: drop scan edit excerpts (setting edits_truncated=True on affected side only,
    # keeping edited_line_count); Step 3: reject with 422 RESULT_TOO_LARGE!
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung hop dong."])
    _install_compare_worker(monkeypatch)
    s_path, s_id, s_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    d_path, d_id, d_tok, d_sess = _create_pdf_session(pdf, kind="DIGITAL")
    rec = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE", requested_language="vie+eng",
        effective_language="vie+eng", source="OCR", text="Dieu 1. Pham vi\n1. Noi dung goc.",
        lines=[
            Line(line_id="1", span=(0, 15), source="OCR", box=(0.0, 0.0, 100.0, 14.0), words=[]),
            Line(line_id="2", span=(16, 32), source="OCR", box=(0.0, 20.0, 100.0, 34.0), words=[]),
        ],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rev_s = _seed_custom_scan_session(
        runtime, s_id, first_page=1, last_page=1,
        pages_spec={
            1: {
                "recognition": rec,
                "review_write": {
                    "recognition_revision": rec.recognition_revision,
                    "expected_review_revision": None,
                    "disposition": "CHECKED_AGAINST_IMAGE",
                    "text": "Dieu 1. Pham vi\n1. Noi dung da sua.",
                    "excluded_line_ids": [],
                },
            }
        },
    )

    real_check = jobs.check_compact_size

    # Step 1 only: shedding overlay geometry alone suffices -> scan edits stay intact with edits_truncated=False.
    def shed_overlay_only(payload):
        if "page_dimensions" in payload.get("new_document", {}):
            raise AlignmentResultTooLargeError("simulated overlay-only overflow")
        real_check(payload)

    monkeypatch.setattr(jobs, "check_compact_size", shed_overlay_only)
    r_ov = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok,
        d_tok,
    )
    assert r_ov.status_code == 200, r_ov.text
    bov = r_ov.json()
    assert "page_dimensions" not in bov["new_document"]
    assert len(bov["scan_ocr"]["old"]["pages"][0]["edits"]) == 1
    assert bov["scan_ocr"]["old"]["edits_truncated"] is False

    # Step 1 + Step 2: fail while page_dimensions OR edits are present; pass once both shed.
    def shed_both(payload):
        if "page_dimensions" in payload.get("new_document", {}):
            raise AlignmentResultTooLargeError("simulated overlay overflow")
        if any(p["edits"] for side in ("old", "new") for p in payload["scan_ocr"][side]["pages"]):
            raise AlignmentResultTooLargeError("simulated excerpt overflow")
        real_check(payload)

    monkeypatch.setattr(jobs, "check_compact_size", shed_both)
    r_shed = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok,
        d_tok,
    )
    assert r_shed.status_code == 200, r_shed.text
    bs = r_shed.json()
    assert "page_dimensions" not in bs["new_document"]
    assert bs["scan_ocr"]["old"]["pages"][0]["edits"] == []
    assert bs["scan_ocr"]["old"]["pages"][0]["edited_line_count"] == 1
    assert bs["scan_ocr"]["old"]["edits_truncated"] is True
    # Unaffected DIGITAL side keeps edits_truncated=False.
    assert bs["scan_ocr"]["new"]["edits_truncated"] is False

    # Step 2 on SCAN vs SCAN (NO page_dimensions exist on either side!): must STILL shed excerpts without requiring dimensions!
    s2_path, s2_id, s2_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    rev_s2 = _seed_custom_scan_session(
        runtime, s2_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec, "review_write": {
            "recognition_revision": rec.recognition_revision,
            "expected_review_revision": None, "disposition": "CHECKED_AGAINST_IMAGE",
            "text": rec.text, "excluded_line_ids": [],
        }}},
    )
    r_ss = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": s2_id, "revision": rev_s2},
        s_tok,
        s2_tok,
    )
    assert r_ss.status_code == 200, r_ss.text
    bss = r_ss.json()
    assert bss["scan_ocr"]["old"]["pages"][0]["edits"] == []
    assert bss["scan_ocr"]["old"]["pages"][0]["edited_line_count"] == 1
    assert bss["scan_ocr"]["old"]["edits_truncated"] is True
    assert bss["scan_ocr"]["new"]["edits_truncated"] is False

    # Step 3: always exceeds 8 MiB -> 422 RESULT_TOO_LARGE.
    def always_too_large(payload):
        raise AlignmentResultTooLargeError("still exceeds 8 MiB")

    monkeypatch.setattr(jobs, "check_compact_size", always_too_large)
    r_big = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok,
        d_tok,
    )
    expect(r_big, 422, "RESULT_TOO_LARGE")


def test_compare_quota_12_and_worker_busy_zero_charge(runtime, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\n1. Noi dung hop dong."])
    busy_once = {"busy": True}

    def hook(descriptor, payload, *, cancel_token=None):
        if busy_once["busy"]:
            busy_once["busy"] = False
            raise WorkerBusyError()
        return None

    _install_compare_worker(
        monkeypatch,
        page_texts_by_page={1: [("Dieu 1. Pham vi", []), ("1. Noi dung hop dong.", [])]},
        compare_hook=hook,
    )
    p1, id1, tok1, _ = _create_pdf_session(pdf, kind="SCAN")
    p2, id2, tok2, _ = _create_pdf_session(pdf, kind="DIGITAL")
    _prepare_reviewed_scan_page(p1, tok1, 1)
    rev1 = status(p1, tok1)["revision"]
    rev2 = status(p2, tok2)["revision"]

    # Worker busy returns 503 SERVER_BUSY with Retry-After: 5 and charges ZERO compare attempts!
    op_busy = str(uuid4())
    r_busy = post_compare(
        {"session_id": id1, "revision": rev1},
        {"session_id": id2, "revision": rev2},
        tok1,
        tok2,
        op_id=op_busy,
    )
    expect(r_busy, 503, "SERVER_BUSY")
    assert r_busy.headers.get("retry-after") == "5"
    assert runtime.registry._sessions[id1].compare_attempts == 0
    assert runtime.registry._sessions[id2].compare_attempts == 0

    # Same op_id can now succeed once slot frees, and 12 total compares succeed; 13th returns 429 OCR_OPERATION_QUOTA.
    for i in range(12):
        runtime.registry._sessions[id1].rate = 20
        runtime.registry._sessions[id2].rate = 20
        r = post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
            op_id=op_busy if i == 0 else str(uuid4()),
        )
        assert r.status_code == 200, r.text
    expect_err(
        post_compare(
            {"session_id": id1, "revision": rev1},
            {"session_id": id2, "revision": rev2},
            tok1,
            tok2,
        ),
        429,
        "OCR_OPERATION_QUOTA",
        side="old",
    )


def test_legacy_structured_routes_byte_exact_and_omit_scan_ocr(monkeypatch):
    import hashlib

    # Legacy /comparisons/structured/text and /comparisons/structured/pdf stay byte-exact and never emit scan_ocr.
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    text_res = jobs.compare_structured_texts("Điều 1. Giá\n1. 100 đồng.", "Điều 1. Giá\n1. 200 đồng.")
    text_bytes = serialize_structured_response(text_res)
    assert b'"scan_ocr"' not in text_bytes
    assert hashlib.sha256(text_bytes).hexdigest() == "4c47929e3d77a2a415a4ddcfa7b84f59da9777a4f1d148606f036b5777f604fb"

    http_text = request(
        "POST",
        "/api/v1/comparisons/structured/text",
        headers={"Content-Type": "application/json"},
        content=json.dumps({"old_text": "Điều 1. Giá\n1. 100 đồng.", "new_text": "Điều 1. Giá\n1. 200 đồng."}, ensure_ascii=False),
    )
    assert http_text.status_code == 200
    assert hashlib.sha256(http_text.content).hexdigest() == "4c47929e3d77a2a415a4ddcfa7b84f59da9777a4f1d148606f036b5777f604fb"

    old_pdf = Path("tests/fixtures/contract_old.pdf")
    new_pdf = Path("tests/fixtures/contract_new.pdf")
    pdf_res = jobs.compare_structured_pdf_files(old_pdf, new_pdf)
    pdf_bytes = serialize_structured_response(pdf_res)
    assert b'"scan_ocr"' not in pdf_bytes
    assert hashlib.sha256(pdf_bytes).hexdigest() == "cf026ddc37e3729ef07d7d215274870bf612deeb97ba4678b40641e8c5aff27e"


def test_empty_tab_row_table_preserved_and_non_contiguous_or_partial_hint_refused(runtime, monkeypatch):
    _install_compare_worker(monkeypatch)
    # 1. All-empty TAB row ("\t\t") inside a scan table must pass compact_alignment without crashing.
    tab_with_empty = "Điều 1. Bảng\nA\tB\tC\n\t\t\n1\t2\t3"
    dig_text = "Dieu 1. Bang\nA\tB\tC\n1\t2\t3"
    _, s_empty_id, s_empty_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    _, d_empty_id, d_empty_tok, d_empty_sess = _create_pdf_session(_build_digital_pdf([dig_text]), kind="DIGITAL")
    lines_e = tab_with_empty.split("\n")
    rec_e_lines = []
    pos = 0
    for idx, ln in enumerate(lines_e, start=1):
        rec_e_lines.append(Line(line_id=f"L{idx}", span=(pos, pos + len(ln)), source="OCR", box=None, words=[]))
        pos += len(ln) + 1
    rec_e = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text=tab_with_empty, lines=rec_e_lines, tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rev_e = _seed_custom_scan_session(
        runtime, s_empty_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_e, "review_write": {
            "recognition_revision": rec_e.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": tab_with_empty, "excluded_line_ids": [],
        }}},
    )
    r_empty = post_compare(
        {"session_id": s_empty_id, "revision": rev_e},
        {"session_id": d_empty_id, "revision": d_empty_sess["revision"]},
        s_empty_tok, d_empty_tok,
    )
    assert r_empty.status_code == 200, r_empty.text
    b_empty = r_empty.json()
    StructuredComparisonResponse.model_validate(b_empty)
    assert any(t["assessment"] == "STRUCTURED" and t["row_count"] == 3 for t in b_empty["scan_ocr"]["old"]["pages"][0]["tables"])

    # 2. CANDIDATE 3-row hint split by an inserted line (non-contiguous anchors) must become UNASSESSED.
    base_tbl = "Điều 1. Bảng giá\nMục\tGiá\nA\t100\nB\t200"
    split_tbl = "Điều 1. Bảng giá\nMục\tGiá\nGhi chú xen giữa\nA\t100\nB\t200"
    b_lines = base_tbl.split("\n")
    rec_b_lines = []
    pos = 0
    for idx, ln in enumerate(b_lines, start=1):
        rec_b_lines.append(Line(line_id=f"L{idx}", span=(pos, pos + len(ln)), source="OCR", box=None, words=[]))
        pos += len(ln) + 1
    cand_hint = TableHint(
        table_id="t_cand_split", box=None, line_ids=["L2", "L3", "L4"],
        rows=[
            [HintCell(spans=[rec_b_lines[1].span], box=None), HintCell(spans=[rec_b_lines[1].span], box=None)],
            [HintCell(spans=[rec_b_lines[2].span], box=None), HintCell(spans=[rec_b_lines[2].span], box=None)],
            [HintCell(spans=[rec_b_lines[3].span], box=None), HintCell(spans=[rec_b_lines[3].span], box=None)],
        ],
        assessment="CANDIDATE",
    )
    rec_split = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text=base_tbl, lines=rec_b_lines, tables=[cand_hint], warnings=[], blank_suggested=False, wall_ms=10,
    )
    _, s_sp_id, s_sp_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    _, s_sp2_id, s_sp2_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    rev_sp1 = _seed_custom_scan_session(
        runtime, s_sp_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_split, "review_write": {
            "recognition_revision": rec_split.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": split_tbl, "excluded_line_ids": [],
        }}},
    )
    rev_sp2 = _seed_custom_scan_session(
        runtime, s_sp2_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_split, "review_write": {
            "recognition_revision": rec_split.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": base_tbl, "excluded_line_ids": [],
        }}},
    )
    r_sp = post_compare(
        {"session_id": s_sp_id, "revision": rev_sp1},
        {"session_id": s_sp2_id, "revision": rev_sp2},
        s_sp_tok, s_sp2_tok,
    )
    assert r_sp.status_code == 200, r_sp.text
    b_sp = r_sp.json()
    StructuredComparisonResponse.model_validate(b_sp)
    t_sp = next(t for t in b_sp["scan_ocr"]["old"]["pages"][0]["tables"] if t["table_id"] == "t_cand_split")
    assert t_sp["assessment"] == "UNASSESSED"
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in t_sp["warning_codes"]

    # 3. Single edit window with 4 edited lines where 3 form a TAB grid and 1 lost its tab must NOT match 3-row hint.
    partial_win = "Điều 1. Bảng giá\nMục mới\tGiá mới\nA mới\t110\nB mới\t220\nDòng hỏng tab"
    _, s_pw_id, s_pw_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    rev_pw = _seed_custom_scan_session(
        runtime, s_pw_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_split, "review_write": {
            "recognition_revision": rec_split.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": partial_win, "excluded_line_ids": [],
        }}},
    )
    r_pw = post_compare(
        {"session_id": s_pw_id, "revision": rev_pw},
        {"session_id": s_sp2_id, "revision": rev_sp2},
        s_pw_tok, s_sp2_tok,
    )
    assert r_pw.status_code == 200, r_pw.text
    b_pw = r_pw.json()
    StructuredComparisonResponse.model_validate(b_pw)
    t_pw = next(t for t in b_pw["scan_ocr"]["old"]["pages"][0]["tables"] if t["table_id"] == "t_cand_split")
    assert t_pw["assessment"] == "UNASSESSED"
    for row in b_pw["alignments"]:
        for td in row.get("table_diffs", []):
            assert td["table_status"] == "REFUSED_IRREGULAR"
            assert td["rows"] == []

    # 4. UNRESOLVED hint overlapping a reordered TAB table must strip TABLE_ROW_MOVE relations too.
    t_old = "Điều 1. Bảng\nHạng mục\tĐơn giá\nBơm nước\t100\nVan cổng\t200"
    t_new = "Điều 1. Bảng\nHạng mục\tĐơn giá\nVan cổng\t200\nBơm nước\t100"
    o_lines = t_old.split("\n")
    rec_o_lines = []
    pos = 0
    for idx, ln in enumerate(o_lines, start=1):
        rec_o_lines.append(Line(line_id=f"L{idx}", span=(pos, pos + len(ln)), source="OCR", box=None, words=[]))
        pos += len(ln) + 1
    unres_hint = TableHint(
        table_id="t_unres_move", box=None, line_ids=["L2", "L3", "L4"], rows=[], assessment="UNRESOLVED",
    )
    rec_mv_old = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text=t_old, lines=rec_o_lines, tables=[unres_hint], warnings=[], blank_suggested=False, wall_ms=10,
    )
    n_lines = t_new.split("\n")
    rec_n_lines = []
    pos = 0
    for idx, ln in enumerate(n_lines, start=1):
        rec_n_lines.append(Line(line_id=f"L{idx}", span=(pos, pos + len(ln)), source="OCR", box=None, words=[]))
        pos += len(ln) + 1
    rec_mv_new = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text=t_new, lines=rec_n_lines, tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    _, sm1_id, sm1_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    _, sm2_id, sm2_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    revm1 = _seed_custom_scan_session(
        runtime, sm1_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_mv_old, "review_write": {
            "recognition_revision": rec_mv_old.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": t_old, "excluded_line_ids": [],
        }}},
    )
    revm2 = _seed_custom_scan_session(
        runtime, sm2_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_mv_new, "review_write": {
            "recognition_revision": rec_mv_new.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": t_new, "excluded_line_ids": [],
        }}},
    )
    r_mv = post_compare(
        {"session_id": sm1_id, "revision": revm1},
        {"session_id": sm2_id, "revision": revm2},
        sm1_tok, sm2_tok,
    )
    assert r_mv.status_code == 200, r_mv.text
    b_mv = r_mv.json()
    StructuredComparisonResponse.model_validate(b_mv)
    assert not any(rel["relation_type"] == "TABLE_ROW_MOVE" for rel in b_mv.get("relations", []))
    for row in b_mv["alignments"]:
        for td in row.get("table_diffs", []):
            assert td["table_status"] == "REFUSED_IRREGULAR"
            assert td["rows"] == []


def test_before_classification_sees_scan_warnings_and_span_scoped_auto_mixed(runtime, monkeypatch):
    from app.engines import compact_alignment as ca

    _install_compare_worker(monkeypatch)
    seen_in_semantic: list[list[str]] = []
    orig_sem = ca.add_semantic_entities

    def spy_sem(records, *args, **kwargs):
        seen_in_semantic.append([sorted(r["warnings"]) for r in records])
        return orig_sem(records, *args, **kwargs)

    monkeypatch.setattr(ca, "add_semantic_entities", spy_sem)

    # AUTO_MIXED PDF_TEXT page with 2 articles: Article 1 untouched clean PDF_TEXT, Article 2 edited with money.
    orig_text = "Điều 1. Mục đích\nThỏa thuận cung cấp dịch vụ.\nĐiều 2. Thanh toán\nGiá hợp đồng là một trăm."
    edited_text = "Điều 1. Mục đích\nThỏa thuận cung cấp dịch vụ.\nĐiều 2. Thanh toán\nGiá hợp đồng là 500.000 VND."
    raw_lines = orig_text.split("\n")
    rec_lines = []
    pos = 0
    for idx, ln in enumerate(raw_lines, start=1):
        rec_lines.append(Line(line_id=f"L{idx}", span=(pos, pos + len(ln)), source="PDF_TEXT", box=None, words=[]))
        pos += len(ln) + 1
    rec_mix = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language=None, source="PDF_TEXT",
        text=orig_text, lines=rec_lines, tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    _, s_id, s_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    _, d_id, d_tok, d_sess = _create_pdf_session(_build_digital_pdf(["Dieu 1. Muc dich\nThoa thuan.\nDieu 2. Thanh toan\nGia 500.000 VND."]), kind="DIGITAL")
    rev_s = _seed_custom_scan_session(
        runtime, s_id, policy="AUTO_MIXED", first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_mix, "review_write": {
            "recognition_revision": rec_mix.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": edited_text, "excluded_line_ids": [],
        }}},
    )
    r = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok, d_tok,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    StructuredComparisonResponse.model_validate(body)
    # 1. add_semantic_entities MUST see scan warnings attached by before_classification!
    assert seen_in_semantic and any("OCR_USER_EDITED" in w for w in seen_in_semantic[0])
    # 2. Article 1 (clean untouched PDF_TEXT) must NOT falsely inherit Article 2's OCR_USER_EDITED / OCR_CRITICAL_TOKEN_UNVERIFIED!
    art1 = next(n for n in body["old_document"]["nodes"] if n["number_label"] == "Điều 1")
    art2 = next(n for n in body["old_document"]["nodes"] if n["number_label"] == "Điều 2")
    assert "OCR_USER_EDITED" not in art1["warnings"]
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" not in art1["warnings"]
    assert "OCR_CONTENT_UNVERIFIED" not in art1["warnings"]
    assert "OCR_USER_EDITED" in art2["warnings"]
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in art2["warnings"]
    assert "OCR_CONTENT_UNVERIFIED" in body["old_document"]["warnings"]

    # 3. Full-range 1-page unstructured scan (no exclusions, no unselected pages) must NOT emit OCR_SCOPE_PARTIAL.
    plain = "Hai bên thống nhất thực hiện dịch vụ bảo trì."
    rec_plain = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text=plain, lines=[Line(line_id="L1", span=(0, len(plain)), source="OCR", box=None, words=[])],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    _, sp_id, sp_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    rev_p = _seed_custom_scan_session(
        runtime, sp_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_plain, "review_write": {
            "recognition_revision": rec_plain.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": plain, "excluded_line_ids": [],
        }}},
    )
    r_plain = post_compare(
        {"session_id": sp_id, "revision": rev_p},
        {"session_id": d_id, "revision": d_sess["revision"]},
        sp_tok, d_tok,
    )
    assert r_plain.status_code == 200, r_plain.text
    b_plain = r_plain.json()
    StructuredComparisonResponse.model_validate(b_plain)
    assert "OCR_SCOPE_PARTIAL" not in b_plain["old_document"]["warnings"]
    assert "OCR_SCOPE_PARTIAL" not in b_plain["scan_ocr"]["old"]["warning_codes"]


def test_digital_extraction_timeout_and_artifact_cap_error_mapping(runtime, monkeypatch):
    from app.core.scan_ocr_config import ScanOCRArtifactTooLargeError
    from app.core.worker import PDFExtractionTimeoutError
    from app.services import scan_ocr_compare as cmp_mod

    _install_compare_worker(monkeypatch)
    _, s_id, s_tok, _ = _create_pdf_session(_build_digital_pdf(["s"]), kind="SCAN")
    _, d_id, d_tok, d_sess = _create_pdf_session(_build_digital_pdf(["Dieu 1. Test"]), kind="DIGITAL")
    rec_s = Recognition(
        page=1, recognition_revision=_revision(), status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text="Điều 1. Test", lines=[Line(line_id="L1", span=(0, 12), source="OCR", box=None, words=[])],
        tables=[], warnings=[], blank_suggested=False, wall_ms=10,
    )
    rev_s = _seed_custom_scan_session(
        runtime, s_id, first_page=1, last_page=1,
        pages_spec={1: {"recognition": rec_s, "review_write": {
            "recognition_revision": rec_s.recognition_revision, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1. Test", "excluded_line_ids": [],
        }}},
    )

    orig_extract = cmp_mod.extract_pdf_lines

    def timeout_extract(*args, **kwargs):
        raise PDFExtractionTimeoutError("timeout")

    monkeypatch.setattr(cmp_mod, "extract_pdf_lines", timeout_extract)
    r_to = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok, d_tok,
    )
    expect_err(r_to, 504, "PROCESSING_TIMEOUT", side="new")
    monkeypatch.setattr(cmp_mod, "extract_pdf_lines", orig_extract)

    def raise_cap(*args, **kwargs):
        raise ScanOCRArtifactTooLargeError("exceeds 8 MiB")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", raise_cap)
    r_cap = post_compare(
        {"session_id": s_id, "revision": rev_s},
        {"session_id": d_id, "revision": d_sess["revision"]},
        s_tok, d_tok,
    )
    expect_err(r_cap, 422, "RESULT_TOO_LARGE")


def test_surviving_session_after_peer_delete_records_terminal_and_parent_binding(runtime, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\nGia tri 100 dong."])
    entered = threading.Event()
    release = threading.Event()

    def hook(descriptor, payload, *, cancel_token=None):
        entered.set()
        release.wait(timeout=5.0)
        return None

    _install_compare_worker(monkeypatch, compare_hook=hook)
    s_path, s_id, s_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    d_path, d_id, d_tok, d_sess = _create_pdf_session(pdf, kind="DIGITAL")
    _, rev_s = _prepare_reviewed_scan_page(s_path, s_tok, 1)

    op_del = str(uuid4())
    holder: dict[str, object] = {}

    def run_cmp():
        holder["resp"] = post_compare(
            {"session_id": s_id, "revision": rev_s["revision"]},
            {"session_id": d_id, "revision": d_sess["revision"]},
            s_tok, d_tok, op_id=op_del,
        )

    t = threading.Thread(target=run_cmp)
    t.start()
    assert entered.wait(timeout=5.0)
    # Delete secondary session while compare is running.
    del_resp = request("DELETE", d_path, headers=headers(d_tok))
    assert del_resp.status_code == 204
    release.set()
    t.join(timeout=5.0)
    expect_err(holder["resp"], 409, "OCR_OPERATION_CANCELLED")

    # Surviving primary session MUST record op_del as terminal and charge 1 compare attempt!
    assert runtime.registry._sessions[s_id].compare_attempts == 1
    cancel_after = cancel(s_path, op_del, s_tok)
    assert cancel_after.status_code == 200
    assert cancel_after.json() == {"status": "TERMINAL"}

    _, d2_id, d2_tok, d2_sess = _create_pdf_session(pdf, kind="DIGITAL")
    reuse = post_compare(
        {"session_id": s_id, "revision": rev_s["revision"]},
        {"session_id": d2_id, "revision": d2_sess["revision"]},
        s_tok, d2_tok, op_id=op_del,
    )
    expect_err(reuse, 409, "OCR_ATTEMPT_SUPERSEDED")

    # Parent trust boundary must reject a worker result whose scan_ocr revision disagrees with pinned session.
    def tamper_hook(descriptor, payload, *, cancel_token=None):
        cap = SCAN_JOB_ENVELOPES["structured_compare"].result_cap_bytes
        raw = scan_ocr_jobs.execute_scan_worker_job(
            "structured_compare", payload, worker_deadline=time.monotonic() + 20.0, result_cap_bytes=cap,
        )
        tampered = json.loads(raw.decode("utf-8"))
        tampered["scan_ocr"]["old"]["revision"] = "tampered-rev"
        return SimpleNamespace(kind="structured_compare", payload=tampered, duration_s=0.05, raw_bytes=raw)

    _install_compare_worker(monkeypatch, compare_hook=tamper_hook)
    r_tamper = post_compare(
        {"session_id": s_id, "revision": rev_s["revision"]},
        {"session_id": d2_id, "revision": d2_sess["revision"]},
        s_tok, d2_tok,
    )
    expect_err(r_tamper, 500, "PROCESSING_FAILED")


def test_revision_ascii_and_secondary_op_id_isolation(runtime, monkeypatch):
    pdf = _build_digital_pdf(["Dieu 1. Pham vi\nGia tri 100 dong."])
    entered = threading.Event()
    release = threading.Event()

    def hook(descriptor, payload, *, cancel_token=None):
        entered.set()
        release.wait(timeout=5.0)
        return None

    _install_compare_worker(monkeypatch, compare_hook=hook)
    d_path, d_id, d_tok, d_sess = _create_pdf_session(pdf, kind="DIGITAL")
    s_path, s_id, s_tok, _ = _create_pdf_session(pdf, kind="SCAN")
    _, rev_s = _prepare_reviewed_scan_page(s_path, s_tok, 1)

    # Non-ASCII revision must be rejected with 422 OCR_INVALID_REQUEST.
    r_bad_rev = post_compare(
        {"session_id": d_id, "revision": "phiên-bản-không-ascii"},
        {"session_id": s_id, "revision": rev_s["revision"]},
        d_tok, s_tok,
    )
    expect_err(r_bad_rev, 422, "OCR_INVALID_REQUEST")

    # While DIGITAL(old) vs SCAN(new) compare is active with op_id=U1, calling recognize on SCAN(new)
    # with op_id=U1 must report 409 OCR_SESSION_BUSY (not 422), since new does not own old's op_id.
    op_cmp = str(uuid4())
    holder: dict[str, object] = {}

    def run_cmp():
        holder["resp"] = post_compare(
            {"session_id": d_id, "revision": d_sess["revision"]},
            {"session_id": s_id, "revision": rev_s["revision"]},
            d_tok, s_tok, op_id=op_cmp,
        )

    t = threading.Thread(target=run_cmp)
    t.start()
    assert entered.wait(timeout=5.0)
    rec_on_new = recognize(s_path, op_cmp, s_tok, page=1)
    expect(rec_on_new, 409, "OCR_SESSION_BUSY")
    release.set()
    t.join(timeout=5.0)
    assert holder["resp"].status_code == 200, holder["resp"].text



def test_scoped_selection_does_not_lower_repeated_header_threshold():
    from app.extractors.layout_cleaner import mask_layout_lines

    def line(page):
        return {"text": "Lot code 200", "page_number": page, "masked": False,
                "bbox": {"top": 20.0, "bottom": 30.0, "x0": 10.0, "x1": 100.0}}

    pages = [{"page_number": n, "height": 800.0, **({} if n <= 3 else {"scoped_placeholder": True})} for n in range(1, 6)]
    lines = [line(1), line(2), line(3)]
    mask_layout_lines(lines, pages)
    assert not any(item["masked"] for item in lines)
