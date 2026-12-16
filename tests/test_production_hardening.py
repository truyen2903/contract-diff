"""M9 (P7-HARDENING Rev 3 + N4-1/N4-9) fallback-safe diff, F-20 symmetry, security, and hardening tests."""

from __future__ import annotations

import io
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app.core import config
from app.core.worker import (
    WORKER_MARKER_FILENAME,
    sweep_stale_worker_temp_dirs,
)
from app.engines.compact_alignment import build_result
from app.engines.entity_delta import pair_entities
from app.engines.review_priority import PRIORITY_RANK
from app.engines.text_diff import diff_words_with_meta
from app.main import app
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse
from app.services.document_service import safe_filename
from experiments.aedd.cases import get_cases


def _parse_text(text: str) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


def test_m9_1_forced_coarse_fallback_swapped_negation_enforces_s3_and_s8_n4_1():
    """M9-1 + N4-1: Forcing swapped negation through coarse fallback (max_gap_steps=1) MUST set
    DIFF_SEGMENT_APPROXIMATED, needs_review=True, review_priority >= HIGH (S8), and processing_status='PARTIAL'."""
    old_text = "Điều 1. Quyền sử dụng\n1. A không được bán còn B được thuê."
    new_text = "Điều 1. Quyền sử dụng\n1. A được bán còn B không được thuê."
    res = build_result(_parse_text(old_text), _parse_text(new_text), diff_max_gap_steps=1)
    StructuredComparisonResponse.model_validate(res)

    clause_row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    assert "DIFF_SEGMENT_APPROXIMATED" in clause_row["warnings"]
    assert "DIFF_SEGMENT_APPROXIMATED" in clause_row["review_reasons"]
    assert clause_row["needs_review"] is True
    assert PRIORITY_RANK[clause_row["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert res["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "DIFF_SEGMENT_APPROXIMATED" in res["routing_metadata"]["limitations"]


def test_m9_2_large_3k_structured_20k_phase_a_zero_approx_and_alternating_tokens():
    """M9-2: 3,000-token structured clause & 20,000-token Phase A doc succeed with 0% approximation;
    200/400/800/1400 alternating token rows finish fast and bounded; 0% approx across all 27 dev cases."""
    # 1. 3,000-token structured clause with 1 edit (legacy product = 9,000,000 > MAX_DIFF_PAIR_WORK = 2,000,000!)
    tokens_3k = [f"tok{i}" for i in range(3000)]
    old_3k = "Điều 1. Quy định dài\n1. Nội dung " + " ".join(tokens_3k) + "\n2. Hai bên xác nhận thực hiện."
    tokens_3k_new = list(tokens_3k)
    tokens_3k_new[1500] = "tok1500_SUA"
    new_3k = "Điều 1. Quy định dài\n1. Nội dung " + " ".join(tokens_3k_new) + "\n2. Hai bên xác nhận thực hiện."
    res_3k = build_result(_parse_text(old_3k), _parse_text(new_3k))
    StructuredComparisonResponse.model_validate(res_3k)
    assert "DIFF_SEGMENT_APPROXIMATED" not in res_3k["warnings"]
    assert res_3k["routing_metadata"]["processing_status"] == "COMPLETE"
    cl_row = next(r for r in res_3k["alignments"] if r["node_type"] == "CLAUSE")
    assert len(cl_row["word_changes"]) == 1

    # 2. 20,000-token Phase A single-edit document -> 0% approximation
    tokens_20k = [f"w{i}" for i in range(20_000)]
    old_20k = " ".join(tokens_20k)
    tokens_20k[10_000] = "w10000_MOD"
    new_20k = " ".join(tokens_20k)
    changes_20k, approx_20k = diff_words_with_meta(old_20k, new_20k)
    assert approx_20k is False
    assert len(changes_20k) == 1
    assert changes_20k[0]["old_text"] == "w10000"
    assert changes_20k[0]["new_text"] == "w10000_MOD"

    # 3. Claude's 4 alternating-token rows (200, 400, 800, 1400 tokens): fast & bounded (< 0.5s each!)
    for n_tok in (200, 400, 800, 1400):
        a_alt = " ".join("a" if i % 2 == 0 else "b" for i in range(n_tok))
        b_alt = " ".join("b" if i % 2 == 0 else "a" for i in range(n_tok))
        t0 = time.perf_counter()
        ops, approx = diff_words_with_meta(a_alt, b_alt)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.5, f"alternating {n_tok} took {elapsed:.3f}s"
        assert approx is False
        assert len(ops) == 2

        # Adversarial disjoint alternating tokens (worst-case distance = 2*n_tok)
        c_alt = " ".join("c" if i % 2 == 0 else "d" for i in range(n_tok))
        t1 = time.perf_counter()
        ops_adv, approx_adv = diff_words_with_meta(a_alt, c_alt)
        elapsed_adv = time.perf_counter() - t1
        assert elapsed_adv < 1.5, f"adversarial alternating {n_tok} took {elapsed_adv:.3f}s"
        assert ops_adv
        if n_tok >= 800:
            # 2*800 = 1600 > sqrt(500k) = 707 -> step-capped with explicit approximated=True!
            assert approx_adv is True

    # 4. 0% coarse fallback across all 27 AEDD dev cases
    for case in get_cases():
        _, approx = diff_words_with_meta(case["old_text"], case["new_text"])
        assert approx is False, f"{case['id']} unexpectedly triggered coarse fallback"


def test_m9_3_f20_reversal_invariant_entity_pairing_1000_random_cases_and_long_prefix():
    """M9-3 (F-20): Long-prefix insertion preserves same-opcode pairing (no crossing) + 1,000 random
    property cases have 0 reversal asymmetries on BOTH exact-key and changed entities."""
    # 1. Long-prefix insertion before two amounts does NOT cross them
    old_ents = [
        {"entity_id": "m1", "signal_type": "MONEY", "raw_text": "10 triệu đồng", "char_start": 10, "char_end": 23,
         "money_amount": "10000000", "money_currency": "VND"},
        {"entity_id": "m2", "signal_type": "MONEY", "raw_text": "20 triệu đồng", "char_start": 40, "char_end": 53,
         "money_amount": "20000000", "money_currency": "VND"},
    ]
    new_ents = [
        {"entity_id": "n1", "signal_type": "MONEY", "raw_text": "12 triệu đồng", "char_start": 510, "char_end": 523,
         "money_amount": "12000000", "money_currency": "VND"},
        {"entity_id": "n2", "signal_type": "MONEY", "raw_text": "25 triệu đồng", "char_start": 540, "char_end": 553,
         "money_amount": "25000000", "money_currency": "VND"},
    ]
    changes = [
        {"type": "insert", "old_span": None, "new_span": {"start": 0, "end": 500}},
        {"type": "replace", "old_span": {"start": 10, "end": 23}, "new_span": {"start": 510, "end": 523}},
        {"type": "replace", "old_span": {"start": 40, "end": 53}, "new_span": {"start": 540, "end": 553}},
    ]
    deltas = pair_entities(old_ents, new_ents, changes)
    paired_raws = {(d["old_entity"]["raw_text"], d["new_entity"]["raw_text"]) for d in deltas if d["pairing_status"] == "PAIRED"}
    assert paired_raws == {("10 triệu đồng", "12 triệu đồng"), ("20 triệu đồng", "25 triệu đồng")}

    # 2. 1,000-case randomized reversal symmetry property test
    rng = random.Random(20261202)
    types = ("MONEY", "DURATION", "PERCENTAGE")
    for trial in range(1000):
        n_old = rng.randint(1, 6)
        n_new = rng.randint(1, 6)
        o_list = []
        n_list = []
        o_pos = 0
        for i in range(n_old):
            o_pos += rng.randint(10, 40)
            t = rng.choice(types)
            val = str(rng.choice([10, 20, 30, 40]))
            raw = f"{val} {t}" if rng.random() < 0.7 else f"{val}.0 {t}"
            ent = {"entity_id": f"o{i}", "signal_type": t, "raw_text": raw, "char_start": o_pos, "char_end": o_pos + 8}
            if t == "MONEY":
                ent.update(money_amount=val, money_currency="VND")
            elif t == "DURATION":
                ent.update(duration_value=val, duration_unit="DAY", calendar_type="UNSPECIFIED")
            else:
                ent.update(percentage_rate=val, percentage_period="NONE")
            o_list.append(ent)
        n_pos = 0
        for j in range(n_new):
            n_pos += rng.randint(10, 40)
            t = rng.choice(types)
            val = str(rng.choice([10, 20, 30, 50]))
            raw = f"{val} {t}" if rng.random() < 0.7 else f"{val}.0 {t}"
            ent = {"entity_id": f"n{j}", "signal_type": t, "raw_text": raw, "char_start": n_pos, "char_end": n_pos + 8}
            if t == "MONEY":
                ent.update(money_amount=val, money_currency="VND")
            elif t == "DURATION":
                ent.update(duration_value=val, duration_unit="DAY", calendar_type="UNSPECIFIED")
            else:
                ent.update(percentage_rate=val, percentage_period="NONE")
            n_list.append(ent)

        # Build mirrored synthetic opcodes covering spans
        fwd_ops = []
        rev_ops = []
        k_ops = rng.randint(1, 3)
        for k in range(k_ops):
            os_s = rng.randint(0, max(1, o_pos))
            ns_s = rng.randint(0, max(1, n_pos))
            fwd_ops.append({"type": "replace", "old_span": {"start": os_s, "end": os_s + 25}, "new_span": {"start": ns_s, "end": ns_s + 25}})
            rev_ops.append({"type": "replace", "old_span": {"start": ns_s, "end": ns_s + 25}, "new_span": {"start": os_s, "end": os_s + 25}})

        fwd = pair_entities(o_list, n_list, fwd_ops)
        rev = pair_entities(n_list, o_list, rev_ops)

        def canon_pairs(ds, flip=False):
            out = set()
            for d in ds:
                oe = d["new_entity"] if flip else d["old_entity"]
                ne = d["old_entity"] if flip else d["new_entity"]
                oid = oe["entity_id"] if oe else None
                nid = ne["entity_id"] if ne else None
                out.add((d["signal_type"], d["is_value_changed"], oid, nid))
            return out

        assert canon_pairs(fwd, flip=False) == canon_pairs(rev, flip=True), f"Asymmetry on trial {trial}"


def test_f09_raw_span_nfc_diff_ignores_nfd_nfc_equivalence_and_preserves_raw_offsets():
    """F-09: NFD vs NFC identical tokens produce 0 diff; real edits report exact raw char offsets."""
    old_nfd = unicodedata.normalize("NFD", "Hợp đồng thanh toán 100 USD tại Hà Nội.")
    new_nfc = unicodedata.normalize("NFC", "Hợp đồng thanh toán 200 USD tại Hà Nội.")
    assert old_nfd != new_nfc
    ops, approx = diff_words_with_meta(old_nfd, new_nfc)
    assert approx is False
    assert len(ops) == 1
    assert ops[0]["type"] == "replace"
    assert ops[0]["old_text"] == "100"
    assert ops[0]["new_text"] == "200"
    assert old_nfd[ops[0]["old_span"]["start"] : ops[0]["old_span"]["end"]] == "100"
    assert new_nfc[ops[0]["new_span"]["start"] : ops[0]["new_span"]["end"]] == "200"


def test_f17_safe_owner_marker_temp_sweep_refuses_foreign_junction_and_live_dirs(tmp_path):
    """F-17: Sweep removes ONLY dead-owner marker dirs; refuses foreign dirs, junctions/symlinks, and live dirs."""
    # 1. Foreign dir (no marker)
    foreign = tmp_path / "contractdiff-foreign"
    foreign.mkdir()
    (foreign / "user.txt").write_text("keep", encoding="utf-8")

    # 2. Live owner dir (current PID)
    live = tmp_path / "contractdiff-live"
    live.mkdir()
    (live / WORKER_MARKER_FILENAME).write_text(
        json.dumps({"owner_pid": os.getpid(), "owner_start_time": 0, "nonce": "abc"}),
        encoding="utf-8",
    )
    (live / "job.pickle").write_bytes(b"live")

    # 3. Dead owner dir (non-existent high PID) with known files
    dead = tmp_path / "contractdiff-dead"
    dead.mkdir()
    (dead / WORKER_MARKER_FILENAME).write_text(
        json.dumps({"owner_pid": 99999999, "owner_start_time": 0, "nonce": "def"}),
        encoding="utf-8",
    )
    (dead / "0.pdf").write_bytes(b"%PDF-1.4")
    (dead / "job.pickle").write_bytes(b"dead")

    # 4. Windows junction / POSIX symlink pointing to victim directory
    victim = tmp_path / "victim-outside"
    victim.mkdir()
    (victim / "important.txt").write_text("do-not-delete", encoding="utf-8")
    link_path = tmp_path / "contractdiff-link"
    created_link = False
    if sys.platform == "win32":
        cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(victim)], capture_output=True)
        created_link = cp.returncode == 0
    else:
        os.symlink(str(victim), str(link_path))
        created_link = True

    try:
        stats = sweep_stale_worker_temp_dirs(str(tmp_path))
        assert stats["removed"] == 1
        assert not dead.exists()
        assert foreign.exists() and (foreign / "user.txt").exists()
        assert live.exists() and (live / "job.pickle").exists()
        if created_link:
            assert stats["skipped_symlink"] >= 1
            assert victim.exists() and (victim / "important.txt").exists()
    finally:
        if created_link and link_path.exists():
            if sys.platform == "win32":
                subprocess.run(["cmd", "/c", "rmdir", str(link_path)], capture_output=True)
            else:
                link_path.unlink()


def test_f18_safe_filename_sanitization_and_route_reflection_guard():
    """F-18 / N4-9: Path traversal filenames collapse to basename across documents, comparisons, and structured routes."""
    assert safe_filename("../../../etc/passwd", "fallback.pdf") == "passwd"
    assert safe_filename("..\\..\\Windows\\secret.pdf", "fallback.pdf") == "secret.pdf"
    assert safe_filename("..", "fallback.pdf") == "fallback.pdf"
    assert safe_filename("bad\x00name\n.pdf", "fallback.pdf") == "bad_name_.pdf"

    client = TestClient(app)
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("../../../etc/passwd", io.BytesIO(b"not-a-pdf"), "application/pdf")},
    )
    assert resp.status_code == 400
    assert "../" not in resp.text and "etc/" not in resp.text

    resp_cmp = client.post(
        "/api/v1/comparisons/pdf",
        files={
            "old_file": ("../../../etc/passwd", io.BytesIO(b"not-a-pdf"), "application/pdf"),
            "new_file": ("..\\..\\secret.pdf", io.BytesIO(b"not-a-pdf"), "application/pdf"),
        },
    )
    assert resp_cmp.status_code == 400
    assert "../" not in resp_cmp.text and "..\\" not in resp_cmp.text


def test_a_n7_combining_mark_run_cap_rejects_dos_payload_in_under_half_second():
    """A-N7: 40,000 combining marks rejected with HTTP 422 INVALID_TEXT_COMBINING_RUN in < 0.5s."""
    client = TestClient(app)
    dos_text = "a" + ("\u0301\u0316" * 40_000)

    for endpoint in ("/api/v1/comparisons/text", "/api/v1/comparisons/structured/text"):
        t0 = time.perf_counter()
        resp = client.post(endpoint, json={"old_text": dos_text, "new_text": "Điều 1. Hợp đồng hợp lệ."})
        elapsed = time.perf_counter() - t0
        assert resp.status_code == 422
        assert resp.json()["error_code"] == "INVALID_TEXT_COMBINING_RUN"
        assert elapsed < 0.5, f"{endpoint} took {elapsed:.3f}s"

    # Valid Vietnamese NFD text passes cleanly
    valid_nfd = unicodedata.normalize("NFD", "Điều 1. Hợp đồng có hiệu lực 30 ngày.")
    resp_ok = client.post(
        "/api/v1/comparisons/structured/text",
        json={"old_text": valid_nfd, "new_text": valid_nfd},
    )
    assert resp_ok.status_code == 200


def test_f23_3_single_parent_side_validation_on_structured_endpoint(monkeypatch):
    """F-23.3: Structured HTTP endpoint validates StructuredComparisonResponse exactly ONCE on parent side."""
    calls = 0
    orig_validate = StructuredComparisonResponse.model_validate

    def counted_validate(cls, *args, **kwargs):
        nonlocal calls
        calls += 1
        return orig_validate(*args, **kwargs)

    monkeypatch.setattr(StructuredComparisonResponse, "model_validate", classmethod(counted_validate))
    client = TestClient(app)
    resp = client.post(
        "/api/v1/comparisons/structured/text",
        json={
            "old_text": "Điều 1. Thanh toán\n1. Bên A thanh toán 10 triệu đồng.",
            "new_text": "Điều 1. Thanh toán\n1. Bên A thanh toán 12 triệu đồng.",
        },
    )
    assert resp.status_code == 200
    assert calls == 1, f"Expected single parent-side model_validate, got {calls}"


def test_m9_4_valid_near_500k_char_pdf_succeeds_under_calibrated_worker_ram_cap():
    """M9-4: A valid near-500,000-char digital PDF succeeds HTTP 200 under calibrated MAX_WORKER_MEMORY_BYTES."""
    import pypdfium2 as pdfium

    # Construct a minimal valid multi-page uncompressed PDF (~460,000 ASCII chars across 40 pages).
    line_payload = "Contract clause text item payment schedule delivery acceptance warranty 1234567890. " * 2
    lines_per_page = 68  # ~11,500 chars/page x 40 pages = ~460,000 chars (< 500,000 MAX_TEXT_CHARS)
    n_pages = 40
    objs: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font
    objs.append(b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n")
    page_refs = " ".join(f"{4 + 2 * i} 0 R" for i in range(n_pages)).encode("ascii")
    objs.append(b"2 0 obj << /Type /Pages /Kids [" + page_refs + b"] /Count " + str(n_pages).encode("ascii") + b" >> endobj\n")
    objs.append(b"3 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n")
    for i in range(n_pages):
        page_id = 4 + 2 * i
        stream_id = 5 + 2 * i
        cmds = [b"BT /F1 10 Tf 36 780 Td 11 TL"]
        for li in range(lines_per_page):
            txt = f"P{i+1:02d}L{li+1:02d} {line_payload}".encode("ascii")
            cmds.append(b"(" + txt + b") Tj T*")
        cmds.append(b"ET")
        stream_bytes = b"\n".join(cmds)
        objs.append(
            f"{page_id} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >> endobj\n".encode("ascii")
        )
        objs.append(
            f"{stream_id} 0 obj << /Length {len(stream_bytes)} >> stream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream endobj\n"
        )

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for o in objs:
        offsets.append(buf.tell())
        buf.write(o)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    pdf_bytes = buf.getvalue()

    # Verify pypdfium2 reads it cleanly and test end-to-end through /api/v1/documents/extract under OS Job cap!
    doc = pdfium.PdfDocument(pdf_bytes)
    assert len(doc) == n_pages
    doc.close()

    client = TestClient(app)
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("large_valid.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["page_count"] == n_pages
    total_chars = sum(len(p["text"]) for p in payload["pages"])
    assert 400_000 <= total_chars <= config.MAX_TEXT_CHARS


def test_f_m9_1_table_aware_prose_no_product_gate_and_approx_safety():
    """F-M9-1: Nodes with BOTH >=3,000-token prose and a paired structured table grid MUST NOT hit
    the legacy product > MAX_DIFF_PAIR_WORK gate, MUST enforce coarse-approximation safety flags
    under diff_max_gap_steps=1, and MUST pass validate_edits across PIPE/no-space PIPE/TAB/PDF_GEOMETRY."""
    tokens_a = [f"tok{i}" for i in range(3000)]
    tokens_b = list(tokens_a)
    tokens_b[1500] = "tok1500_SUA"
    prose_old = " ".join(tokens_a)
    prose_new = " ".join(tokens_b)
    pipe_table_old = "Mã | Hạng mục | Đơn giá\nK1 | Khay tre | 100.000 đồng\nK2 | Hộp giấy | 200.000 đồng"
    pipe_table_new = "Mã | Hạng mục | Đơn giá\nK1 | Khay tre | 100.000 đồng\nK2 | Hộp giấy | 250.000 đồng"

    # 1. 3,000-token prose BEFORE paired PIPE table (1 prose edit + 1 table cell edit) -> COMPLETE, HTTP 200!
    old_before = f"Điều 1. Quy định kèm bảng\n1. Mở đầu {prose_old}\n{pipe_table_old}"
    new_before = f"Điều 1. Quy định kèm bảng\n1. Mở đầu {prose_new}\n{pipe_table_new}"
    res_before = build_result(_parse_text(old_before), _parse_text(new_before))
    StructuredComparisonResponse.model_validate(res_before)
    assert res_before["routing_metadata"]["processing_status"] == "COMPLETE"
    assert "DIFF_SEGMENT_APPROXIMATED" not in res_before["warnings"]
    cl_before = next(r for r in res_before["alignments"] if r["node_type"] == "CLAUSE")
    assert cl_before["table_diffs"]
    assert any(wc["type"] == "replace" for wc in cl_before["word_changes"])

    # Live HTTP endpoint verification (previously HTTP 422 ALIGNMENT_BUDGET_EXCEEDED!)
    client = TestClient(app)
    resp = client.post(
        "/api/v1/comparisons/structured/text",
        json={"old_text": old_before, "new_text": new_before},
    )
    assert resp.status_code == 200, resp.text
    http_body = resp.json()
    StructuredComparisonResponse.model_validate(http_body)
    assert http_body["routing_metadata"]["processing_status"] == "COMPLETE"

    # 2. Paired PIPE table BEFORE 3,000-token prose (1 prose edit) -> COMPLETE, approximated=False!
    old_after = f"Điều 1. Quy định kèm bảng\n1. Danh mục\n{pipe_table_old}\nGhi chú {prose_old}"
    new_after = f"Điều 1. Quy định kèm bảng\n1. Danh mục\n{pipe_table_old}\nGhi chú {prose_new}"
    res_after = build_result(_parse_text(old_after), _parse_text(new_after))
    StructuredComparisonResponse.model_validate(res_after)
    assert res_after["routing_metadata"]["processing_status"] == "COMPLETE"
    assert "DIFF_SEGMENT_APPROXIMATED" not in res_after["warnings"]
    cl_after = next(r for r in res_after["alignments"] if r["node_type"] == "CLAUSE")
    assert cl_after["table_diffs"]
    assert len(cl_after["word_changes"]) == 1

    # 3. Same 3,000-token prose + paired PIPE table with diff_max_gap_steps=1 -> full S3/S8 safety flags!
    tokens_c = list(tokens_a)
    tokens_c[10] = "không"
    tokens_c[11] = "được"
    tokens_c[20] = "phải"
    tokens_c[21] = "nộp"
    old_approx = f"Điều 1. Quy định kèm bảng\n1. Mở đầu {prose_old}\n{pipe_table_old}"
    new_approx = f"Điều 1. Quy định kèm bảng\n1. Mở đầu {' '.join(tokens_c)}\n{pipe_table_old}"
    res_approx = build_result(_parse_text(old_approx), _parse_text(new_approx), diff_max_gap_steps=1)
    StructuredComparisonResponse.model_validate(res_approx)
    cl_approx = next(r for r in res_approx["alignments"] if r["node_type"] == "CLAUSE")
    assert "DIFF_SEGMENT_APPROXIMATED" in cl_approx["warnings"]
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in cl_approx["warnings"]
    assert cl_approx["needs_review"] is True
    assert PRIORITY_RANK[cl_approx["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert res_approx["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "DIFF_SEGMENT_APPROXIMATED" in res_approx["routing_metadata"]["limitations"]

    # 4. validate_edits parity across no-space PIPE, spaced PIPE, TAB, and PDF_GEOMETRY grids
    for label, old_g, new_g in (
        (
            "nospace_pipe",
            "Điều 1. Bảng\n1. Ghi chú đầu câu.\nMã|Tên|Giá\nK1|Khay|100.000\nK2|Hộp|200.000\nGhi chú cuối.",
            "Điều 1. Bảng\n1. Ghi chú đầu mới.\nMã|Tên|Giá\nK1|Khay|150.000\nK2|Hộp|200.000\nGhi chú cuối.",
        ),
        (
            "spaced_pipe",
            "Điều 1. Bảng\n1. Ghi chú đầu câu.\nMã | Tên | Giá\nK1 | Khay | 100.000\nK2 | Hộp | 200.000\nGhi chú cuối.",
            "Điều 1. Bảng\n1. Ghi chú đầu mới.\nMã | Tên | Giá\nK1 | Khay | 150.000\nK2 | Hộp | 200.000\nGhi chú cuối.",
        ),
        (
            "tab",
            "Điều 1. Bảng\n1. Ghi chú đầu câu.\nMã\tTên\tGiá\nK1\tKhay\t100.000\nK2\tHộp\t200.000\nGhi chú cuối.",
            "Điều 1. Bảng\n1. Ghi chú đầu mới.\nMã\tTên\tGiá\nK1\tKhay\t150.000\nK2\tHộp\t200.000\nGhi chú cuối.",
        ),
    ):
        r = build_result(_parse_text(old_g), _parse_text(new_g))
        StructuredComparisonResponse.model_validate(r)
        cl = next(row for row in r["alignments"] if row["node_type"] == "CLAUSE")
        assert cl["table_diffs"], f"{label} missing table_diffs"

    # PDF_GEOMETRY table + prose edit -> validate_edits passes cleanly
    def _pdf_geo_page(price_text: str, note_word: str) -> list[dict]:
        return [{
            "page_number": 1,
            "text": f"Điều 1: Bảng giá\nGhi chú {note_word}\nMã Tên Đơn giá\nK1 Khay {price_text}\nK2 Hộp 200.000",
            "width": 600.0,
            "height": 800.0,
            "line_boxes": [
                {"x0": 50.0, "top": 100.0, "x1": 250.0, "bottom": 112.0},
                {"x0": 50.0, "top": 116.0, "x1": 250.0, "bottom": 128.0},
                {"x0": 50.0, "top": 136.0, "x1": 450.0, "bottom": 148.0},
                {"x0": 50.0, "top": 152.0, "x1": 450.0, "bottom": 164.0},
                {"x0": 50.0, "top": 168.0, "x1": 450.0, "bottom": 180.0},
            ],
            "line_words": [
                [("Điều", 50.0, 75.0), ("1:", 78.0, 90.0), ("Bảng", 93.0, 120.0), ("giá", 123.0, 140.0)],
                [("Ghi", 50.0, 70.0), ("chú", 73.0, 95.0), (note_word, 98.0, 120.0)],
                [("Mã", 50.0, 70.0), ("Tên", 180.0, 205.0), ("Đơn", 350.0, 375.0), ("giá", 378.0, 395.0)],
                [("K1", 50.0, 68.0), ("Khay", 180.0, 210.0), (price_text, 350.0, 398.0)],
                [("K2", 50.0, 68.0), ("Hộp", 180.0, 205.0), ("200.000", 350.0, 398.0)],
            ],
            "image_coverage": 0.0,
            "warnings": [],
        }]

    r_geo = build_result(
        parse_contract_pages(_pdf_geo_page("100.000", "cũ"), "PDF_DIGITAL"),
        parse_contract_pages(_pdf_geo_page("150.000", "mới"), "PDF_DIGITAL"),
    )
    StructuredComparisonResponse.model_validate(r_geo)
    art_geo = next(row for row in r_geo["alignments"] if row["node_type"] == "ARTICLE")
    assert art_geo["table_diffs"]


def test_fresh_worker_survives_startup_when_pid_is_invisible(tmp_path, monkeypatch):
    """Processes can share a temp mount while having distinct PID namespaces."""
    from app.core import worker

    folder = tmp_path / "contractdiff-in-progress"
    folder.mkdir()
    worker._write_worker_marker(str(folder))
    job = folder / "job.pickle"
    job.write_bytes(b"still needed")
    monkeypatch.setattr(worker, "_is_pid_alive", lambda pid: False)
    stats = sweep_stale_worker_temp_dirs(str(tmp_path))
    assert stats["skipped_live"] == 1 and job.exists()

    marker = folder / WORKER_MARKER_FILENAME
    data = json.loads(marker.read_text(encoding="utf8"))
    data["created_at"] -= 3600
    marker.write_text(json.dumps(data), encoding="utf8")
    assert sweep_stale_worker_temp_dirs(str(tmp_path))["removed"] == 1
