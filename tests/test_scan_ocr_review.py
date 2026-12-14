"""P4 review revisions, edits/exclusions, provenance, critical offsets, and races."""

from __future__ import annotations

import threading
import unicodedata
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core import scan_ocr_jobs
from app.core.scan_ocr_config import ScanOCRStorageQuotaError
from app.core.worker import WorkerTimeoutError
from app.schemas.scan_ocr import Line, Recognition, Warning, Word
from test_scan_ocr_lifecycle import cancel, clock, create, headers, recognize, runtime, status, worker_result
from test_scan_ocr_preview import preview, preview_worker
from test_scan_ocr_storage import ORIGIN, expect, request


def put_review(path, token, payload, page=1):
    import json
    body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload, ensure_ascii=False)
    return request("PUT", f"{path}/pages/{page}/review", headers=headers(token), content=body)


def get_page(path, token, page=1):
    return request("GET", f"{path}/pages/{page}", headers=headers(token))


def _make_worker_payload(
    page: int,
    lines_spec: list[tuple[str, list[tuple[str, str | None]]]],
    *,
    warnings: list[str] | None = None,
    source: str = "OCR",
):
    lines = []
    texts = []
    for idx, (text, words_spec) in enumerate(lines_spec):
        texts.append(text)
        y0 = float(idx * 20 + 2)
        words = []
        for w_idx, (w_text, crit) in enumerate(words_spec):
            x0 = float(w_idx * 30 + 1)
            words.append({
                "text": w_text,
                "bbox": [x0, y0, x0 + 25.0, y0 + 14.0],
                "conf": 90.0 if source == "OCR" else None,
                "source": source,
                "critical": crit,
                "verified": False,
                "readings": [],
            })
        lines.append({
            "text": text,
            "bbox": [1.0, y0, 180.0, y0 + 16.0],
            "words": words,
        })
    return SimpleNamespace(
        duration_s=0.05,
        payload={
            "page": page,
            "source": source,
            "width": 200,
            "height": 200,
            "rotation": 0,
            "text": "\n".join(texts),
            "lines": lines,
            "warnings": list(warnings or []),
        },
    )


def _install_custom_worker(monkeypatch, preview_worker, recognizer):
    from app.core.scan_ocr_jobs import _encode_preview_png

    png = _encode_preview_png(bytes([247, 123, 60]) * 400, 20, 20, (200, 200, 0), 1)
    png2 = _encode_preview_png(bytes([100, 200, 150]) * 400, 20, 20, (200, 200, 0), 2)

    def run(descriptor, **kwargs):
        if descriptor.kind == "intake_count":
            return SimpleNamespace(payload={"page_count": 2})
        if descriptor.kind == "page_preview":
            return SimpleNamespace(payload=png if descriptor.page == 1 else png2)
        return recognizer(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)


def test_review_default_off_and_access_guards(runtime, preview_worker, monkeypatch):
    path, token = create()
    wrong_path, wrong_token = create()
    digital_path, digital_token = create("DIGITAL")

    # Wrong token and wrong session kind fail closed.
    expect(put_review(path, wrong_token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    }), 404, "OCR_SESSION_NOT_FOUND")
    expect(put_review(digital_path, digital_token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    }), 422, "OCR_INVALID_REQUEST")

    # Out-of-range page and unknown extra field rejected.
    expect(put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    }, page=9), 422, "OCR_INVALID_PAGE_RANGE")
    expect(put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
        "extra": True,
    }), 422, "OCR_INVALID_REQUEST")

    # Non-Origin / wrong Origin rejected 403.
    resp = request("PUT", f"{path}/pages/1/review", headers={
        "Origin": "http://127.0.0.1:9999",
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
    }, content='{"recognition_revision":null,"expected_review_revision":null,"disposition":"EXCLUDED","text":"","excluded_line_ids":[]}')
    expect(resp, 403, "OCR_ORIGIN_NOT_ALLOWED")

    # Default-off returns 404 OCR_DISABLED.
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED")
    expect(put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    }), 404, "OCR_DISABLED")


def test_review_revisions_resave_replay_stale_and_retry_transition(runtime, preview_worker, monkeypatch):
    # Page 1 initially PARTIAL, then on retry becomes COMPLETE.
    attempt_num = {"n": 0}

    def recognizer(descriptor, **kwargs):
        attempt_num["n"] += 1
        if attempt_num["n"] == 1:
            return _make_worker_payload(
                descriptor.page,
                [("Điều 1: 100 VNĐ", [("Điều", None), ("1:", "number"), ("100", "money"), ("VNĐ", "money")])],
                warnings=["OCR_CONTENT_UNVERIFIED", "OCR_UNVERIFIED bbox=[1,25,60,40] ink_without_recognized_text"],
            )
        return _make_worker_payload(
            descriptor.page,
            [("Điều 1: 200 VNĐ", [("Điều", None), ("1:", "number"), ("200", "money"), ("VNĐ", "money")])],
            warnings=["OCR_CONTENT_UNVERIFIED"],
        )

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()

    # Recognize BEFORE preview -> positive confirmation fails with 409 OCR_PREVIEW_REQUIRED.
    rec1 = recognize(path, str(uuid4()), token)
    assert rec1.status_code == 200 and rec1.json()["status"] == "PARTIAL"
    rec1_rev = rec1.json()["recognition_revision"]

    expect(put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1: 100 VNĐ", "excluded_line_ids": [],
    }), 409, "OCR_PREVIEW_REQUIRED")

    # Now commit preview -> positive confirmation succeeds!
    assert preview(path, token).status_code == 200
    before = status(path, token)
    write1 = {
        "recognition_revision": rec1_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1: 100 VNĐ", "excluded_line_ids": [],
    }
    res1 = put_review(path, token, write1)
    assert res1.status_code == 200, res1.text
    assert res1.headers["cache-control"] == "no-store"
    assert res1.headers["x-content-type-options"] == "nosniff"
    body1 = res1.json()
    assert set(body1.keys()) == {"review", "revision"}
    assert body1["revision"] != before["revision"]
    rev1 = body1["review"]["review_revision"]
    assert body1["review"]["disposition"] == "CHECKED_AGAINST_IMAGE"
    assert body1["review"]["provenance_runs"] == [
        {"span": [0, 15], "kind": "OCR", "recognition_span": [0, 15]},
    ]
    assert "OCR_CONTENT_UNVERIFIED" in body1["review"]["warning_codes"]
    assert "OCR_UNRECOGNIZED_INK" in body1["review"]["warning_codes"]
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in body1["review"]["warning_codes"]
    assert "OCR_USER_EDITED" not in body1["review"]["warning_codes"]

    # Exact replay of latest successful PUT returns identical review & session revision while current!
    replay1 = put_review(path, token, write1)
    assert replay1.status_code == 200
    assert replay1.json() == body1
    assert status(path, token)["revision"] == body1["revision"]

    # Different write with stale expected_review_revision=None fails 409 OCR_STALE_REVISION.
    expect(put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1: 150 VNĐ", "excluded_line_ids": [],
    }), 409, "OCR_STALE_REVISION")

    # Re-save with matching expected_review_revision advances review_revision and session revision.
    write2 = {
        "recognition_revision": rec1_rev, "expected_review_revision": rev1,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1: 150 VNĐ", "excluded_line_ids": [],
    }
    res2 = put_review(path, token, write2)
    assert res2.status_code == 200, res2.text
    body2 = res2.json()
    rev2 = body2["review"]["review_revision"]
    assert rev2 != rev1
    assert body2["revision"] != body1["revision"]
    assert body2["review"]["provenance_runs"] == [{"span": [0, 15], "kind": "USER_EDITED"}]
    assert "recognition_span" not in body2["review"]["provenance_runs"][0]
    assert "OCR_USER_EDITED" in body2["review"]["warning_codes"]
    assert "OCR_CONTENT_UNVERIFIED" in body2["review"]["warning_codes"]
    assert "OCR_UNRECOGNIZED_INK" in body2["review"]["warning_codes"]

    # Now replay of write1 (superseded) fails 409 OCR_STALE_REVISION!
    expect(put_review(path, token, write1), 409, "OCR_STALE_REVISION")

    # Confirmed page blocks recognize with 409 OCR_PAGE_ALREADY_CONFIRMED.
    expect(recognize(path, str(uuid4()), token), 409, "OCR_PAGE_ALREADY_CONFIRMED")

    # GET /pages/1 returns full review coherent with PageState.
    detail = get_page(path, token)
    assert detail.status_code == 200
    assert detail.json()["review"] == body2["review"]
    assert detail.json()["state"]["review_revision"] == rev2
    assert detail.json()["state"]["review_status"] == "CHECKED_AGAINST_IMAGE"
    assert detail.json()["state"]["warning_codes"] == body2["review"]["warning_codes"]

    # Another page changing session.revision invalidates replay of write2!
    assert preview(path, token, page=2).status_code == 200
    expect(put_review(path, token, write2), 409, "OCR_STALE_REVISION")

    # Explicit transition CHECKED_AGAINST_IMAGE -> UNREVIEWED permits retry of PARTIAL page!
    reset = put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": rev2,
        "disposition": "UNREVIEWED", "text": "", "excluded_line_ids": [],
    })
    assert reset.status_code == 200, reset.text
    assert reset.json()["review"]["disposition"] == "UNREVIEWED"
    assert reset.json()["review"]["provenance_runs"] == []
    assert reset.json()["review"]["critical_spans"] == []
    assert "OCR_USER_EDITED" not in reset.json()["review"]["warning_codes"]
    assert "OCR_CONTENT_UNVERIFIED" in reset.json()["review"]["warning_codes"]

    # Retry succeeds (COMPLETE) and invalidates the review bound to rec1_rev!
    rec2 = recognize(path, str(uuid4()), token)
    assert rec2.status_code == 200 and rec2.json()["status"] == "COMPLETE"
    rec2_rev = rec2.json()["recognition_revision"]
    assert rec2_rev != rec1_rev

    page_after = get_page(path, token).json()
    assert page_after["review"] is None
    assert page_after["state"]["review_revision"] is None
    assert page_after["state"]["review_status"] == "UNREVIEWED"

    # Stale PUT referencing rec1_rev fails 409 OCR_STALE_REVISION.
    expect(put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Điều 1: 150 VNĐ", "excluded_line_ids": [],
    }), 409, "OCR_STALE_REVISION")

    # COMPLETE page cannot be rerun even in UNREVIEWED state -> 409 OCR_PAGE_ALREADY_COMPLETE.
    expect(recognize(path, str(uuid4()), token), 409, "OCR_PAGE_ALREADY_COMPLETE")


def test_review_failed_retry_preserves_partial_and_failed_warnings(runtime, preview_worker, monkeypatch):
    attempt = {"n": 0}

    def recognizer(descriptor, **kwargs):
        attempt["n"] += 1
        if attempt["n"] == 1:
            return _make_worker_payload(
                descriptor.page,
                [("Khoản 1", [("Khoản", None), ("1", "number")])],
                warnings=["OCR_UNVERIFIED bbox=[1,25,60,40] ink_without_recognized_text"],
            )
        raise WorkerTimeoutError("private stderr /tmp/secret")

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec = recognize(path, str(uuid4()), token)
    assert rec.status_code == 200 and rec.json()["status"] == "PARTIAL"
    rec_rev = rec.json()["recognition_revision"]

    r1 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    })
    assert r1.status_code == 200
    v1 = r1.json()["review"]["review_revision"]

    r2 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": v1,
        "disposition": "UNREVIEWED", "text": "", "excluded_line_ids": [],
    })
    assert r2.status_code == 200
    v2 = r2.json()["review"]["review_revision"]

    # Retry fails with timeout -> retained PARTIAL stays, failed_attempt_warning_codes updated on state & review.
    expect(recognize(path, str(uuid4()), token), 504, "PROCESSING_TIMEOUT")
    detail = get_page(path, token).json()
    assert detail["state"]["recognition_revision"] == rec_rev
    assert detail["state"]["failed_attempt_warning_codes"] == ["PROCESSING_TIMEOUT"]
    assert detail["review"]["review_revision"] == v2
    assert detail["review"]["failed_attempt_warning_codes"] == ["PROCESSING_TIMEOUT"]

    # Re-confirming after failed retry keeps PROCESSING_TIMEOUT in failed_attempt_warning_codes.
    r3 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": v2,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 sửa", "excluded_line_ids": [],
    })
    assert r3.status_code == 200
    assert r3.json()["review"]["failed_attempt_warning_codes"] == ["PROCESSING_TIMEOUT"]
    assert "OCR_UNRECOGNIZED_INK" in r3.json()["review"]["warning_codes"]
    assert "OCR_USER_EDITED" in r3.json()["review"]["warning_codes"]


def test_review_blank_and_manual_failed_or_cancelled_pages(runtime, preview_worker, monkeypatch):
    mode = {"kind": "fail"}

    def recognizer(descriptor, **kwargs):
        if mode["kind"] == "fail":
            return _make_worker_payload(descriptor.page, [], warnings=["OCR_UNVERIFIED bbox=[1,1,10,10] page_ink_without_recognized_text"])
        if mode["kind"] == "cancel":
            kwargs["cancel_token"].cancel()
            return _make_worker_payload(descriptor.page, [("ignored", [])])
        return _make_worker_payload(descriptor.page, [("Noise", [])], warnings=["OCR_CONTENT_UNVERIFIED"])

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token, page=1).status_code == 200
    assert preview(path, token, page=2).status_code == 200

    # Page 1: FAILED (OCR_UNRECOGNIZED_INK) -> manual CHECKED_AGAINST_IMAGE allowed!
    expect(recognize(path, str(uuid4()), token, page=1), 422, "OCR_UNRECOGNIZED_INK")
    p1_state = status(path, token)["pages"][0]
    assert p1_state["recognition_status"] == "FAILED"
    p1_rec_rev = p1_state["recognition_revision"]
    assert p1_rec_rev is not None

    # Unknown excluded_line_ids rejected on manual fallback.
    expect(put_review(path, token, {
        "recognition_revision": p1_rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Không quá 500 VNĐ", "excluded_line_ids": ["1"],
    }, page=1), 422, "OCR_INVALID_REQUEST")

    manual = put_review(path, token, {
        "recognition_revision": p1_rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Không quá 500 VNĐ\nĐiều 2", "excluded_line_ids": [],
    }, page=1)
    assert manual.status_code == 200, manual.text
    mrev = manual.json()["review"]
    assert mrev["provenance_runs"] == [
        {"span": [0, 17], "kind": "USER_EDITED"},
        {"span": [18, 24], "kind": "USER_EDITED"},
    ]
    assert all("recognition_span" not in run for run in mrev["provenance_runs"])
    assert "OCR_USER_EDITED" in mrev["warning_codes"]
    assert "OCR_UNRECOGNIZED_INK" in mrev["warning_codes"]
    assert "OCR_UNRECOGNIZED_INK" in mrev["failed_attempt_warning_codes"]
    # Critical spans still extracted on manual fallback text!
    spans_by_text = {(mrev["text"][s["span"][0]:s["span"][1]], s["kind"]) for s in mrev["critical_spans"]}
    assert ("Không", "negation") in spans_by_text
    assert ("500", "money") in spans_by_text
    assert ("VNĐ", "money") in spans_by_text
    assert ("2", "number") in spans_by_text

    # Page 2: CANCELLED -> CONFIRMED_BLANK allowed (empty text, empty excluded_line_ids)!
    mode["kind"] = "cancel"
    expect(recognize(path, str(uuid4()), token, page=2), 409, "OCR_OPERATION_CANCELLED")
    p2_state = status(path, token)["pages"][1]
    assert p2_state["recognition_status"] == "CANCELLED"
    p2_rec_rev = p2_state["recognition_revision"]

    # Non-empty text rejected for CONFIRMED_BLANK.
    expect(put_review(path, token, {
        "recognition_revision": p2_rec_rev, "expected_review_revision": None,
        "disposition": "CONFIRMED_BLANK", "text": " ", "excluded_line_ids": [],
    }, page=2), 422, "OCR_INVALID_REQUEST")

    blank = put_review(path, token, {
        "recognition_revision": p2_rec_rev, "expected_review_revision": None,
        "disposition": "CONFIRMED_BLANK", "text": "", "excluded_line_ids": [],
    }, page=2)
    assert blank.status_code == 200, blank.text
    brev = blank.json()["review"]
    assert brev["disposition"] == "CONFIRMED_BLANK"
    assert brev["text"] == ""
    assert brev["provenance_runs"] == []
    assert brev["critical_spans"] == []
    assert brev["failed_attempt_warning_codes"] == ["OCR_OPERATION_CANCELLED"]

    # Transition CONFIRMED_BLANK -> UNREVIEWED allows retry on CANCELLED page!
    reset2 = put_review(path, token, {
        "recognition_revision": p2_rec_rev, "expected_review_revision": brev["review_revision"],
        "disposition": "UNREVIEWED", "text": "", "excluded_line_ids": [],
    }, page=2)
    assert reset2.status_code == 200
    mode["kind"] = "complete"
    rec2 = recognize(path, str(uuid4()), token, page=2)
    assert rec2.status_code == 200 and rec2.json()["status"] == "COMPLETE"

    # Overriding non-empty OCR text with CONFIRMED_BLANK emits OCR_USER_EDITED and preserves warnings.
    blank_override = put_review(path, token, {
        "recognition_revision": rec2.json()["recognition_revision"], "expected_review_revision": None,
        "disposition": "CONFIRMED_BLANK", "text": "", "excluded_line_ids": [],
    }, page=2)
    assert blank_override.status_code == 200
    assert "OCR_USER_EDITED" in blank_override.json()["review"]["warning_codes"]
    assert "OCR_CONTENT_UNVERIFIED" in blank_override.json()["review"]["warning_codes"]


def test_review_pending_exclusion_selection_protection_and_idle_ttl(runtime, preview_worker, clock):
    path, token = create()

    # Pending page cannot be positively confirmed (needs preview & retained terminal recognition).
    expect(put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Hello", "excluded_line_ids": [],
    }, page=2), 409, "OCR_PREVIEW_REQUIRED")
    assert preview(path, token, page=2).status_code == 200
    expect(put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Hello", "excluded_line_ids": [],
    }, page=2), 422, "OCR_INVALID_REQUEST")

    # EXCLUDED on pending page with recognition_revision=None succeeds without recognition!
    excl = put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    }, page=2)
    assert excl.status_code == 200, excl.text
    ex_rev = excl.json()["review"]["review_revision"]
    assert excl.json()["review"]["warning_codes"] == ["OCR_PAGES_EXCLUDED"]
    assert excl.json()["review"]["provenance_runs"] == []

    # EXCLUDED blocks recognize on that page.
    expect(recognize(path, str(uuid4()), token, page=2), 409, "OCR_PAGE_ALREADY_CONFIRMED")

    # EXCLUDED does NOT extend idle TTL (stays 5 min = 300s).
    clock.now += 290
    assert request("GET", path, headers=headers(token)).status_code == 200

    # Pre-recognition selection change that drops excluded page 2 is rejected!
    expect(request("PUT", path + "/selection", headers=headers(token),
                   content='{"first_page":1,"last_page":1,"policy":"FORCE_OCR","language":"vie"}'),
           409, "OCR_PAGE_ALREADY_CONFIRMED")

    # Pre-recognition selection change keeping page 2 in range preserves the exclusion!
    kept = request("PUT", path + "/selection", headers=headers(token),
                   content='{"first_page":1,"last_page":2,"policy":"FORCE_OCR","language":"vie"}')
    assert kept.status_code == 200
    assert kept.json()["pages"][1]["review_status"] == "EXCLUDED"
    assert kept.json()["pages"][1]["review_revision"] == ex_rev

    # Restore page 2 to UNREVIEWED -> now selection can drop page 2 and discard its review artifact!
    restored = put_review(path, token, {
        "recognition_revision": None, "expected_review_revision": ex_rev,
        "disposition": "UNREVIEWED", "text": "", "excluded_line_ids": [],
    }, page=2)
    assert restored.status_code == 200
    assert restored.json()["review"]["warning_codes"] == []

    shrunk = request("PUT", path + "/selection", headers=headers(token),
                     content='{"first_page":1,"last_page":1,"policy":"FORCE_OCR","language":"vie"}')
    assert shrunk.status_code == 200
    # Re-expanding shows page 2 clean (discarded review artifact).
    expanded = request("PUT", path + "/selection", headers=headers(token),
                       content='{"first_page":1,"last_page":2,"policy":"FORCE_OCR","language":"vie"}')
    assert expanded.status_code == 200
    assert expanded.json()["pages"][1]["review_revision"] is None

    # Positive confirmation extends idle TTL from 5 min to 15 min!
    assert preview(path, token, page=1).status_code == 200
    rec = recognize(path, str(uuid4()), token, page=1)
    assert rec.status_code == 200
    conf = put_review(path, token, {
        "recognition_revision": rec.json()["recognition_revision"], "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    }, page=1)
    assert conf.status_code == 200
    # Advance 10 minutes (> 5 min unconfirmed idle, < 15 min confirmed idle) -> still live!
    clock.now += 600
    assert request("GET", path, headers=headers(token)).status_code == 200


def test_review_provenance_exclusions_reinsertion_splits_repeats_reorders_and_unicode(runtime, preview_worker, monkeypatch):
    def recognizer(descriptor, **kwargs):
        return _make_worker_payload(
            descriptor.page,
            [
                ("Header line", [("Header", None), ("line", None)]),
                ("Line A 😀 100", [("Line", None), ("A", None), ("😀", None), ("100", "number")]),
                ("Line B không", [("Line", None), ("B", None), ("không", "negation")]),
                ("Dup line", [("Dup", None), ("line", None)]),
                ("Dup line", [("Dup", None), ("line", None)]),
                ("Tail stable", [("Tail", None), ("stable", None)]),
            ],
            warnings=["OCR_CONTENT_UNVERIFIED", "LOW_CONFIDENCE"],
        )

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec = recognize(path, str(uuid4()), token).json()
    rec_rev = rec["recognition_revision"]
    rec_text = rec["text"]

    # 1. Complete identity match (even with duplicate lines and NFD/CRLF input!) -> all OCR, exact spans!
    nfd_crlf = unicodedata.normalize("NFD", rec_text).replace("\n", "\r\n")
    r1 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": nfd_crlf, "excluded_line_ids": [],
    })
    assert r1.status_code == 200, r1.text
    rev1 = r1.json()["review"]
    assert rev1["text"] == rec_text
    assert len(rev1["provenance_runs"]) == 6
    assert all(run["kind"] == "OCR" and run["recognition_span"] == run["span"] for run in rev1["provenance_runs"])
    assert "OCR_USER_EDITED" not in rev1["warning_codes"]
    assert {"OCR_CONTENT_UNVERIFIED", "LOW_CONFIDENCE", "OCR_CRITICAL_TOKEN_UNVERIFIED"} <= set(rev1["warning_codes"])

    # Verify non-BMP code-point offsets for "100" after "😀" and "không"!
    for cspan in rev1["critical_spans"]:
        s, e = cspan["span"]
        assert rev1["text"][s:e] in ("100", "không")
    line2 = rec["lines"][1]
    assert rev1["text"][line2["span"][0]:line2["span"][1]] == "Line A 😀 100"

    # 2. Split + insert above untouched unique later line -> "Tail stable" keeps OCR & exact recognition_span!
    #    Duplicate "Dup line" lines lose safe anchoring when whole transcript differs!
    split_text = "Header line\nLine A 😀\n100\nInserted row\nLine B không\nDup line\nDup line\nTail stable"
    r2 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev1["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": split_text, "excluded_line_ids": [],
    })
    assert r2.status_code == 200, r2.text
    rev2 = r2.json()["review"]
    runs2 = [(rev2["text"][r["span"][0]:r["span"][1]], r["kind"], r.get("recognition_span")) for r in rev2["provenance_runs"]]
    assert runs2[0] == ("Header line", "OCR", rec["lines"][0]["span"])
    assert runs2[1] == ("Line A 😀", "USER_EDITED", None)
    assert runs2[2] == ("100", "USER_EDITED", None)
    assert runs2[3] == ("Inserted row", "USER_EDITED", None)
    assert runs2[4] == ("Line B không", "OCR", rec["lines"][2]["span"])
    # Duplicated lines cannot anchor safely when transcript changed:
    assert runs2[5] == ("Dup line", "USER_EDITED", None)
    assert runs2[6] == ("Dup line", "USER_EDITED", None)
    # Stable later unique line retains exact OCR provenance and original recognition_span!
    assert runs2[7] == ("Tail stable", "OCR", rec["lines"][5]["span"])
    assert "OCR_USER_EDITED" in rev2["warning_codes"]

    # 3. Reordering (inversion): swap Line A and Line B between Header and Tail -> both inverted lines USER_EDITED,
    #    while non-inverted Header and Tail retain OCR provenance!
    reordered = "Header line\nLine B không\nLine A 😀 100\nTail stable"
    r3 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev2["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": reordered, "excluded_line_ids": [],
    })
    assert r3.status_code == 200, r3.text
    rev3 = r3.json()["review"]
    runs3 = [(rev3["text"][r["span"][0]:r["span"][1]], r["kind"], r.get("recognition_span")) for r in rev3["provenance_runs"]]
    assert runs3 == [
        ("Header line", "OCR", rec["lines"][0]["span"]),
        ("Line B không", "USER_EDITED", None),
        ("Line A 😀 100", "USER_EDITED", None),
        ("Tail stable", "OCR", rec["lines"][5]["span"]),
    ]

    # 4. Line exclusion: exclude lines "4", "5" (canonicalized even if passed as ["5", "4"]), keep rest untouched!
    filtered_text = "Header line\nLine A 😀 100\nLine B không\nTail stable"
    r4 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev3["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": filtered_text, "excluded_line_ids": ["5", "4"],
    })
    assert r4.status_code == 200, r4.text
    rev4 = r4.json()["review"]
    assert rev4["excluded_line_ids"] == ["4", "5"]
    assert all(r["kind"] == "OCR" for r in rev4["provenance_runs"])
    assert "OCR_LINES_EXCLUDED" in rev4["warning_codes"]
    assert "OCR_USER_EDITED" not in rev4["warning_codes"]
    # Duplicate excluded_line_ids rejected 422.
    expect(put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev4["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": filtered_text, "excluded_line_ids": ["4", "4"],
    }), 422, "OCR_INVALID_REQUEST")

    # 5. Reinsertion while line remains excluded -> excluded baseline drops it first, so reinserted text is USER_EDITED!
    reinserted_while_excluded = "Header line\nLine A 😀 100\nLine B không\nTail stable"
    r5 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev4["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": reinserted_while_excluded, "excluded_line_ids": ["3"],
    })
    assert r5.status_code == 200, r5.text
    rev5 = r5.json()["review"]
    runs5 = [(rev5["text"][r["span"][0]:r["span"][1]], r["kind"]) for r in rev5["provenance_runs"]]
    assert ("Line B không", "USER_EDITED") in runs5
    assert ("Header line", "OCR") in runs5
    assert ("Tail stable", "OCR") in runs5
    assert {"OCR_LINES_EXCLUDED", "OCR_USER_EDITED"} <= set(rev5["warning_codes"])

    # 6. Full reinsertion / undo back to baseline restores OCR provenance and clears OCR_USER_EDITED & OCR_LINES_EXCLUDED!
    r6 = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": rev5["review_revision"],
        "disposition": "CHECKED_AGAINST_IMAGE", "text": rec_text, "excluded_line_ids": [],
    })
    assert r6.status_code == 200, r6.text
    rev6 = r6.json()["review"]
    assert all(r["kind"] == "OCR" for r in rev6["provenance_runs"])
    assert "OCR_USER_EDITED" not in rev6["warning_codes"]
    assert "OCR_LINES_EXCLUDED" not in rev6["warning_codes"]
    assert {"OCR_CONTENT_UNVERIFIED", "LOW_CONFIDENCE"} <= set(rev6["warning_codes"])


def test_review_text_limits_controls_combining_and_artifact_cap(runtime, preview_worker, monkeypatch):
    def recognizer(descriptor, **kwargs):
        return _make_worker_payload(descriptor.page, [("A", [])], warnings=["OCR_CONTENT_UNVERIFIED"])

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec_rev = recognize(path, str(uuid4()), token).json()["recognition_revision"]

    # NUL / C0 / C1 controls rejected 422 OCR_INVALID_REQUEST (TAB allowed).
    for bad in ("a\x00b", "a\x07b", "a\x7fb", "a\x85b"):
        expect(put_review(path, token, {
            "recognition_revision": rec_rev, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": bad, "excluded_line_ids": [],
        }), 422, "OCR_INVALID_REQUEST")

    # >16 consecutive combining marks -> 422 INVALID_TEXT_COMBINING_RUN.
    expect(put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "a" + "\u0301" * 17, "excluded_line_ids": [],
    }), 422, "INVALID_TEXT_COMBINING_RUN")

    # >20,000 code points -> 422 TEXT_TOO_LONG.
    expect(put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "a" * 20_001, "excluded_line_ids": [],
    }), 422, "TEXT_TOO_LONG")

    # First save a valid review so we can verify rejected oversized artifact preserves committed state!
    ok = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "A\t100", "excluded_line_ids": [],
    })
    assert ok.status_code == 200
    committed_rev = ok.json()["review"]["review_revision"]
    committed_session_rev = ok.json()["revision"]

    # Mandatory fields exceeding 256 KiB (e.g. 9,000 1-char lines -> 9,000 provenance_runs > 256 KiB JSON)
    # fail before publish with 422 OCR_ARTIFACT_TOO_LARGE, preserving committed review!
    huge_runs_text = "\n".join("a" for _ in range(9_000))  # 17,999 chars <= 20,000, but 9,000 runs > 256 KiB JSON
    assert len(huge_runs_text) <= 20_000
    expect(put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": committed_rev,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": huge_runs_text, "excluded_line_ids": [],
    }), 422, "OCR_ARTIFACT_TOO_LARGE")

    assert status(path, token)["revision"] == committed_session_rev
    assert get_page(path, token).json()["review"]["review_revision"] == committed_rev


def test_review_close_busy_and_reader_races(runtime, preview_worker, monkeypatch):
    path, token = create()
    assert preview(path, token, page=1).status_code == 200
    assert preview(path, token, page=2).status_code == 200
    rec1 = recognize(path, str(uuid4()), token, page=1).json()
    rec1_rev = rec1["recognition_revision"]

    # 1. Busy race: PUT review on page 1 while recognize on page 1 is running -> OCR_PAGE_BUSY;
    #    PUT review on page 2 while recognize on page 1 is running -> OCR_SESSION_BUSY.
    started = threading.Event()
    release = threading.Event()
    orig_run = scan_ocr_jobs.run_scan_job

    def slow_rec(descriptor, **kwargs):
        if descriptor.kind == "page_recognize_force":
            started.set()
            release.wait(timeout=5)
        return orig_run(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", slow_rec)
    rec_thread = threading.Thread(target=lambda: recognize(path, str(uuid4()), token, page=1))
    rec_thread.start()
    assert started.wait(timeout=5)
    try:
        expect(put_review(path, token, {
            "recognition_revision": rec1_rev, "expected_review_revision": None,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
        }, page=1), 409, "OCR_PAGE_BUSY")
        expect(put_review(path, token, {
            "recognition_revision": None, "expected_review_revision": None,
            "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
        }, page=2), 409, "OCR_SESSION_BUSY")
    finally:
        release.set()
        rec_thread.join(timeout=5)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", orig_run)
    rec1_rev = status(path, token)["pages"][0]["recognition_revision"]

    # 2. Storage quota refusal preserves previously committed review.
    first = put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    }, page=1)
    assert first.status_code == 200
    v1 = first.json()["review"]["review_revision"]

    sid = path.rsplit("/", 1)[-1]
    stor = runtime.registry._sessions[sid].storage
    orig_stage = stor.stage

    def quota_fail(limit):
        raise ScanOCRStorageQuotaError()

    monkeypatch.setattr(stor, "stage", quota_fail)
    expect(put_review(path, token, {
        "recognition_revision": rec1_rev, "expected_review_revision": v1,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 mới", "excluded_line_ids": [],
    }, page=1), 429, "OCR_STORAGE_QUOTA")
    monkeypatch.setattr(stor, "stage", orig_stage)
    assert get_page(path, token, page=1).json()["review"]["review_revision"] == v1

    # 3. Concurrent PUT review blocked mid-stage:
    #    - Another PUT on same page gets OCR_PAGE_BUSY, on page 2 gets OCR_SESSION_BUSY.
    #    - DELETE racing in-flight PUT causes PUT to fail closed (404), publish nothing, and leave 0 storage usage!
    in_stage = threading.Event()
    unblock_stage = threading.Event()

    def slow_stage(limit):
        art = orig_stage(limit)
        in_stage.set()
        unblock_stage.wait(timeout=5)
        return art

    monkeypatch.setattr(stor, "stage", slow_stage)
    outcome = {}

    def run_put():
        outcome["resp"] = put_review(path, token, {
            "recognition_revision": rec1_rev, "expected_review_revision": v1,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 race", "excluded_line_ids": [],
        }, page=1)

    t = threading.Thread(target=run_put)
    t.start()
    assert in_stage.wait(timeout=5)
    try:
        expect(put_review(path, token, {
            "recognition_revision": rec1_rev, "expected_review_revision": v1,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 other", "excluded_line_ids": [],
        }, page=1), 409, "OCR_PAGE_BUSY")
        expect(put_review(path, token, {
            "recognition_revision": None, "expected_review_revision": None,
            "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
        }, page=2), 409, "OCR_SESSION_BUSY")
        assert request("DELETE", path, headers=headers(token)).status_code == 204
    finally:
        unblock_stage.set()
        t.join(timeout=5)

    expect(outcome["resp"], 409, "OCR_OPERATION_CANCELLED")
    snap = runtime.storage.snapshot()
    assert snap.sessions == 0 and snap.reserved_bytes == 0 and snap.reserved_inodes == 0


def test_review_reader_lease_and_expiry_race(runtime, preview_worker, clock, monkeypatch):
    path, token = create()
    assert preview(path, token, page=1).status_code == 200
    rec_rev = recognize(path, str(uuid4()), token, page=1).json()["recognition_revision"]

    first = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    }, page=1)
    assert first.status_code == 200
    v1 = first.json()["review"]["review_revision"]

    # 1. Reader lease race: GET /pages/1 holds v1 while PUT replaces it with v2.
    sid = path.rsplit("/", 1)[-1]
    reg = runtime.registry
    orig_read = reg._read_artifact_bytes
    reading_review = threading.Event()
    release_reader = threading.Event()
    rev1_artifact = reg._sessions[sid].pages[1].review.artifact

    def paused_read(session, artifact, max_bytes):
        if artifact is rev1_artifact:
            reading_review.set()
            release_reader.wait(timeout=5)
        return orig_read(session, artifact, max_bytes)

    monkeypatch.setattr(reg, "_read_artifact_bytes", paused_read)
    read_out = {}

    def run_get():
        read_out["resp"] = get_page(path, token, page=1)

    reader = threading.Thread(target=run_get)
    reader.start()
    assert reading_review.wait(timeout=5)
    try:
        second = put_review(path, token, {
            "recognition_revision": rec_rev, "expected_review_revision": v1,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 mới", "excluded_line_ids": [],
        }, page=1)
        assert second.status_code == 200
        v2 = second.json()["review"]["review_revision"]
        assert v2 != v1
    finally:
        release_reader.set()
        reader.join(timeout=5)

    monkeypatch.setattr(reg, "_read_artifact_bytes", orig_read)
    assert read_out["resp"].status_code == 200
    assert read_out["resp"].json()["review"]["review_revision"] == v1
    assert get_page(path, token, page=1).json()["review"]["review_revision"] == v2
    assert runtime.storage.available

    # 2. Expiry racing in-flight PUT review prevents publication and disposes storage cleanly.
    stor = reg._sessions[sid].storage
    orig_stage = stor.stage
    in_stage = threading.Event()
    unblock = threading.Event()

    def slow_stage(limit):
        art = orig_stage(limit)
        in_stage.set()
        unblock.wait(timeout=5)
        return art

    monkeypatch.setattr(stor, "stage", slow_stage)
    put_out = {}

    def run_expiring_put():
        put_out["resp"] = put_review(path, token, {
            "recognition_revision": rec_rev, "expected_review_revision": v2,
            "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1 hết hạn", "excluded_line_ids": [],
        }, page=1)

    writer = threading.Thread(target=run_expiring_put)
    writer.start()
    assert in_stage.wait(timeout=5)
    try:
        # Advance past 30-minute absolute TTL while write is in flight.
        clock.now += 31 * 60
    finally:
        unblock.set()
        writer.join(timeout=5)

    expect(put_out["resp"], 409, "OCR_OPERATION_CANCELLED")
    expect(get_page(path, token, page=1), 410, "OCR_SESSION_EXPIRED")
    snap = runtime.storage.snapshot()
    assert snap.sessions == 0 and snap.reserved_bytes == 0 and snap.reserved_inodes == 0


def test_review_edge_cases_inversions_deletions_nfd_mismatch_and_byte_coalescing():
    from app.schemas.scan_ocr import ReviewWrite
    from app.services.scan_ocr_review import REVIEW_BYTES, build_review

    # 1. Move-past-multiple-lines inversion: H, A, B, C, T -> H, B, C, A, T.
    rec_inv = Recognition(
        page=1, recognition_revision="r-inv", status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text="H\nA\nB\nC\nT",
        lines=[
            Line(line_id="1", span=(0, 1), source="OCR", box=None, words=[]),
            Line(line_id="2", span=(2, 3), source="OCR", box=None, words=[]),
            Line(line_id="3", span=(4, 5), source="OCR", box=None, words=[]),
            Line(line_id="4", span=(6, 7), source="OCR", box=None, words=[]),
            Line(line_id="5", span=(8, 9), source="OCR", box=None, words=[]),
        ],
        tables=[], warnings=[], blank_suggested=False, wall_ms=1,
    )
    rev_inv, _ = build_review(
        ReviewWrite(
            recognition_revision="r-inv", expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE", text="H\nB\nC\nA\nT", excluded_line_ids=[],
        ),
        review_revision="v-inv", recognition=rec_inv, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert [(rev_inv.text[r.span[0]:r.span[1]], r.kind, r.recognition_span) for r in rev_inv.provenance_runs] == [
        ("H", "OCR", (0, 1)),
        ("B", "USER_EDITED", None),
        ("C", "USER_EDITED", None),
        ("A", "USER_EDITED", None),
        ("T", "OCR", (8, 9)),
    ]

    # 2. Line deletion without excluded_line_ids and blank-line insertion both emit OCR_USER_EDITED!
    rev_del, _ = build_review(
        ReviewWrite(
            recognition_revision="r-inv", expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE", text="H\nT", excluded_line_ids=[],
        ),
        review_revision="v-del", recognition=rec_inv, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert [r.kind for r in rev_del.provenance_runs] == ["OCR", "OCR"]
    assert "OCR_USER_EDITED" in rev_del.warning_codes

    rev_blank_line, _ = build_review(
        ReviewWrite(
            recognition_revision="r-inv", expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE", text="H\n\nA\nB\nC\nT", excluded_line_ids=[],
        ),
        review_revision="v-bl", recognition=rec_inv, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert all(r.span[1] > r.span[0] for r in rev_blank_line.provenance_runs)
    assert "OCR_USER_EDITED" in rev_blank_line.warning_codes

    # 3. Non-exact NFD recognition vs NFC review never asserts false recognition_span!
    nfd_rec = Recognition(
        page=1, recognition_revision="r-nfd", status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text="e\u0301",
        lines=[Line(line_id="1", span=(0, 2), source="OCR", box=None, words=[])],
        tables=[], warnings=[], blank_suggested=False, wall_ms=1,
    )
    rev_nfd, _ = build_review(
        ReviewWrite(
            recognition_revision="r-nfd", expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE", text="e\u0301", excluded_line_ids=[],
        ),
        review_revision="v-nfd", recognition=nfd_rec, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert rev_nfd.text == "\u00e9"
    assert [(r.span, r.kind, r.recognition_span) for r in rev_nfd.provenance_runs] == [((0, 1), "USER_EDITED", None)]

    # 4. Blank-suggested empty COMPLETE confirmed blank does NOT emit OCR_USER_EDITED.
    blank_rec = Recognition(
        page=1, recognition_revision="r-blank", status="COMPLETE",
        requested_language="vie+eng", effective_language="vie+eng", source="OCR",
        text="", lines=[], tables=[], warnings=[], blank_suggested=True, wall_ms=1,
    )
    rev_blank, _ = build_review(
        ReviewWrite(
            recognition_revision="r-blank", expected_review_revision=None,
            disposition="CONFIRMED_BLANK", text="", excluded_line_ids=[],
        ),
        review_revision="v-blank", recognition=blank_rec, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert "OCR_USER_EDITED" not in rev_blank.warning_codes

    # 5. Byte-cap coalescing when critical spans + mandatory runs exceed 256 KiB:
    #    3,000 lines of "1 2" -> 3,000 USER_EDITED runs + 6,000 critical spans -> coalesces critical_spans to fit <= 256 KiB!
    dense_text = "\n".join("1 2" for _ in range(3_000))
    assert len(dense_text) <= 20_000
    rev_coal, raw_coal = build_review(
        ReviewWrite(
            recognition_revision="r-blank", expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE", text=dense_text, excluded_line_ids=[],
        ),
        review_revision="v-coal", recognition=blank_rec, retained_warning_codes=(), failed_attempt_warning_codes=[],
    )
    assert len(raw_coal) <= REVIEW_BYTES
    assert 0 < len(rev_coal.critical_spans) < 4_096
    assert {"OCR_CRITICAL_TOKEN_UNVERIFIED", "OCR_WARNING_DETAILS_TRUNCATED", "OCR_USER_EDITED"} <= set(rev_coal.warning_codes)
    for cs in rev_coal.critical_spans:
        assert rev_coal.text[cs.span[0]:cs.span[1]] in ("1", "2") and cs.kind == "number"


def test_review_wire_framing_revision_and_error_sanitization(runtime, preview_worker):
    path, token = create()
    secret_text = "SECRET_USER_CLAUSE_99999"

    # Empty string revision, >64 char revision, non-ASCII revision, lone surrogate JSON, wrong Content-Type, >256 KiB body.
    for bad_rev in ("", "a" * 65, "rev-tiếng-việt", "rev with space"):
        resp = put_review(path, token, {
            "recognition_revision": bad_rev, "expected_review_revision": None,
            "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
        })
        expect(resp, 422, "OCR_INVALID_REQUEST")
        assert bad_rev not in resp.text if bad_rev else True
        assert token not in resp.text

    # Lone surrogate in JSON string rejected 422 OCR_INVALID_REQUEST.
    surrogate_resp = put_review(
        path, token,
        '{"recognition_revision":null,"expected_review_revision":null,"disposition":"CHECKED_AGAINST_IMAGE","text":"\\ud800","excluded_line_ids":[]}',
    )
    expect(surrogate_resp, 422, "OCR_INVALID_REQUEST")

    # Wrong Content-Type rejected 422.
    bad_ct = request("PUT", f"{path}/pages/1/review", headers={
        "Origin": ORIGIN, "Authorization": "Bearer " + token, "Content-Type": "text/plain",
    }, content="{}")
    expect(bad_ct, 422, "OCR_INVALID_REQUEST")

    # Body > 256 KiB rejected 413 PAYLOAD_TOO_LARGE and never echoes user content.
    big = request("PUT", f"{path}/pages/1/review", headers=headers(token),
                  content='{"recognition_revision":null,"expected_review_revision":null,"disposition":"EXCLUDED","text":"'
                  + secret_text + "x" * (260 * 1024) + '","excluded_line_ids":[]}')
    expect(big, 413, "PAYLOAD_TOO_LARGE")
    assert secret_text not in big.text
    assert big.headers["cache-control"] == "no-store"
    assert big.headers["x-content-type-options"] == "nosniff"


def test_review_unit_edit_excerpts_and_pdf_text_provenance():
    from app.services.scan_ocr_review import build_edit_excerpts, build_review
    from app.schemas.scan_ocr import ReviewWrite

    rec = Recognition(
        page=1,
        recognition_revision="rec-pdf-1",
        status="COMPLETE",
        requested_language="vie+eng",
        effective_language=None,
        source="PDF_TEXT",
        text="Dup\nDup\nAnchor\nOld tail",
        lines=[
            Line(line_id="1", span=(0, 3), source="PDF_TEXT", box=None, words=[]),
            Line(line_id="2", span=(4, 7), source="PDF_TEXT", box=None, words=[]),
            Line(line_id="3", span=(8, 14), source="PDF_TEXT", box=None, words=[]),
            Line(line_id="4", span=(15, 23), source="PDF_TEXT", box=None, words=[]),
        ],
        tables=[],
        warnings=[Warning(code="DIGITAL_IMAGE_PAGES", detail="Có ảnh")],
        blank_suggested=False,
        wall_ms=1,
    )
    write = ReviewWrite(
        recognition_revision="rec-pdf-1",
        expected_review_revision=None,
        disposition="CHECKED_AGAINST_IMAGE",
        text="Dup\nDup\nAnchor\nNew tail",
        excluded_line_ids=[],
    )
    review, raw = build_review(
        write,
        review_revision="rev-1",
        recognition=rec,
        retained_warning_codes=("DIGITAL_IMAGE_PAGES",),
        failed_attempt_warning_codes=[],
    )
    assert len(raw) <= 256 * 1024
    # Identical duplicate window loses safe geometry (USER_EDITED) while unique "Anchor" keeps PDF_TEXT!
    assert [(review.text[r.span[0]:r.span[1]], r.kind, r.recognition_span) for r in review.provenance_runs] == [
        ("Dup", "USER_EDITED", None),
        ("Dup", "USER_EDITED", None),
        ("Anchor", "PDF_TEXT", (8, 14)),
        ("New tail", "USER_EDITED", None),
    ]
    assert "DIGITAL_IMAGE_PAGES" in review.warning_codes
    assert "OCR_USER_EDITED" in review.warning_codes

    # Identical duplicate window between start and "Anchor" generates NO EditExcerpt!
    excerpts, truncated, edited_lines = build_edit_excerpts(review.text, rec, [])
    assert truncated is False
    assert edited_lines == 1
    assert excerpts == [{
        "recognition_span": (15, 23),
        "transcript_span": (15, 23),
        "before": "Old tail",
        "after": "New tail",
    }]
