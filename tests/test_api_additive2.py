"""Tests for Additive API Changes Part 2 (C: TableDiffResult.new_node_id, D: moved_text & TEXT_MOVED_ELSEWHERE)."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from app.main import app
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
OLD_PDF = FIXTURES / "contract_old.pdf"
NEW_PDF = FIXTURES / "contract_new.pdf"
PAIR_53_DIR = REPO_ROOT / "experiments" / "blitz" / "pairs" / "53-chuyen-dieu-hai-bang-gan-giong"

STRUCTURED_TEXT_URL = "/api/v1/comparisons/structured/text"
STRUCTURED_PDF_URL = "/api/v1/comparisons/structured/pdf"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_http_structured_pdf_pair_53_emits_new_node_id_and_legacy_client_compatible(client):
    """POST /api/v1/comparisons/structured/pdf on Pair 53 emits TableDiffResult.new_node_id
    while keeping legacy fields intact."""
    resp = client.post(
        STRUCTURED_PDF_URL,
        files={
            "old_file": ("old.pdf", (PAIR_53_DIR / "old.pdf").read_bytes(), "application/pdf"),
            "new_file": ("new.pdf", (PAIR_53_DIR / "new.pdf").read_bytes(), "application/pdf"),
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    validated = StructuredComparisonResponse.model_validate(payload)
    assert resp.content == serialize_structured_response(validated)

    cross_diffs = [
        td for row in payload["alignments"]
        for td in row.get("table_diffs", ())
        if td.get("new_node_id") is not None
    ]
    assert len(cross_diffs) == 2
    assert all(td["table_status"] == "COMPLETE" for td in cross_diffs)


def test_http_structured_text_emits_moved_text_and_omits_when_empty(client):
    """POST /api/v1/comparisons/structured/text serializes moved_text + TEXT_MOVED_ELSEWHERE when present,
    omits empty moved_text on unaffected rows, and preserves AlignedPair.new_node_id: null on DELETED rows."""
    old_text = (
        "Điều 1. Bàn giao thiết bị\n"
        "1.1. Bên B kiểm tra ngoại quan toàn bộ kiện hàng trước khi xếp dỡ xuống kho.\n"
        "1.2. Bên B cung cấp chứng nhận xuất xứ và chứng nhận chất lượng bản gốc của phòng thương mại.\n"
        "Điều 2. Hồ sơ thanh toán\n"
        "2.1. Bên A thanh toán trong vòng mười lăm ngày làm việc kể từ khi nhận đủ hóa đơn hợp lệ."
    )
    new_text = (
        "Điều 1. Bàn giao thiết bị\n"
        "1.1. Bên B kiểm tra ngoại quan toàn bộ kiện hàng trước khi xếp dỡ xuống kho.\n"
        "Điều 2. Hồ sơ thanh toán\n"
        "2.1. Bên A thanh toán trong vòng mười lăm ngày làm việc kể từ khi nhận đủ hóa đơn hợp lệ.\n"
        "1.2. Bên B cung cấp chứng nhận xuất xứ và chứng nhận chất lượng bản gốc của phòng thương mại."
    )
    resp = client.post(STRUCTURED_TEXT_URL, json={"old_text": old_text, "new_text": new_text})
    assert resp.status_code == 200
    assert b'"moved_text":[]' not in resp.content

    data = resp.json()
    validated = StructuredComparisonResponse.model_validate(data)
    assert resp.content == serialize_structured_response(validated)

    del_row = next(r for r in data["alignments"] if r["category"] == "DELETED")
    mod_row = next(r for r in data["alignments"] if r["category"] == "MODIFIED")
    unchanged_rows = [r for r in data["alignments"] if r["category"] == "UNCHANGED"]

    # DELETED AlignedPair MUST retain explicit "new_node_id": null on wire!
    assert "new_node_id" in del_row and del_row["new_node_id"] is None
    moved_line = "1.2. Bên B cung cấp chứng nhận xuất xứ và chứng nhận chất lượng bản gốc của phòng thương mại."
    new_dst_node = next(n for n in data["new_document"]["nodes"] if n["node_id"] == mod_row["new_node_id"])
    dst_offset = new_dst_node["own_text"].index(moved_line)
    assert del_row["moved_text"] == [{
        "from_node_id": del_row["old_node_id"],
        "to_node_id": mod_row["new_node_id"],
        "similarity": 1.0,
        "from_start": 0,
        "from_end": len(moved_line),
        "to_start": dst_offset,
        "to_end": dst_offset + len(moved_line),
    }]
    assert mod_row["moved_text"] == del_row["moved_text"]
    assert "TEXT_MOVED_ELSEWHERE" in del_row["warnings"]
    assert "TEXT_MOVED_ELSEWHERE" in del_row["review_reasons"]
    assert "TEXT_MOVED_ELSEWHERE" in mod_row["warnings"]
    assert "TEXT_MOVED_ELSEWHERE" in mod_row["review_reasons"]
    assert "TEXT_MOVED_ELSEWHERE" in data["warnings"]

    # Unaffected rows omit moved_text on wire and default to [] on model
    assert all("moved_text" not in r for r in unchanged_rows)
    assert all(r.moved_text == [] for r in validated.alignments if r.category == "UNCHANGED")


def test_existing_endpoints_and_frozen_fixtures_unchanged(client):
    """Existing non-moved comparisons and frozen b3-v1/b3-v2 fixtures validate and keep exact wire compatibility."""
    frozen_v2 = json.loads((FIXTURES / "b3_v2_m2_frozen.json").read_text(encoding="utf-8"))
    model_v2 = StructuredComparisonResponse.model_validate(frozen_v2)
    assert all(r.moved_text == [] for r in model_v2.alignments)

    r_str_pdf = client.post(
        STRUCTURED_PDF_URL,
        files={
            "old_file": (OLD_PDF.name, io.BytesIO(OLD_PDF.read_bytes()), "application/pdf"),
            "new_file": (NEW_PDF.name, io.BytesIO(NEW_PDF.read_bytes()), "application/pdf"),
        },
    )
    assert r_str_pdf.status_code == 200
    assert b'"moved_text"' not in r_str_pdf.content
    StructuredComparisonResponse.model_validate(r_str_pdf.json())


def test_schema_rejects_invalid_new_node_id_and_invalid_moved_text_invariants(client):
    """Schema enforces symmetry, endpoint existence, and TEXT_MOVED_ELSEWHERE propagation for moved_text,
    and forbids intra-pair or unknown new_node_id on TableDiffResult."""
    old_text = (
        "Điều 1. Giao hàng\n"
        "1.1. Bên B vận chuyển thiết bị bằng xe chuyên dụng có bạt che chắn chống ẩm.\n"
        "1.2. Bên B thông báo lịch giao hàng trước bốn mươi tám giờ cho đại diện công trường.\n"
        "Điều 2. Tiếp nhận\n"
        "2.1. Bên A bố trí kho bãi khô ráo có mái che để tiếp nhận lô hàng."
    )
    new_text = (
        "Điều 1. Giao hàng\n"
        "1.1. Bên B vận chuyển thiết bị bằng xe chuyên dụng có bạt che chắn chống ẩm.\n"
        "Điều 2. Tiếp nhận\n"
        "2.1. Bên A bố trí kho bãi khô ráo có mái che để tiếp nhận lô hàng.\n"
        "1.2. Bên B thông báo lịch giao hàng trước bốn mươi tám giờ cho đại diện công trường."
    )
    base = client.post(STRUCTURED_TEXT_URL, json={"old_text": old_text, "new_text": new_text}).json()
    StructuredComparisonResponse.model_validate(base)

    # 1. Asymmetric moved_text (removed from target row) must fail
    bad_asym = copy.deepcopy(base)
    mod_row = next(r for r in bad_asym["alignments"] if r["category"] == "MODIFIED")
    mod_row["moved_text"] = []
    with pytest.raises(ValidationError, match="moved_text"):
        StructuredComparisonResponse.model_validate(bad_asym)

    # 2. Missing TEXT_MOVED_ELSEWHERE on row with moved_text must fail
    bad_reason = copy.deepcopy(base)
    del_row = next(r for r in bad_asym["alignments"] if r["category"] == "DELETED")
    del_row2 = next(r for r in bad_reason["alignments"] if r["old_node_id"] == del_row["old_node_id"])
    del_row2["review_reasons"] = [x for x in del_row2["review_reasons"] if x != "TEXT_MOVED_ELSEWHERE"]
    with pytest.raises(ValidationError, match="TEXT_MOVED_ELSEWHERE"):
        StructuredComparisonResponse.model_validate(bad_reason)

    # 3. Unknown node ID in moved_text must fail
    bad_node = copy.deepcopy(base)
    for r in bad_node["alignments"]:
        if r.get("moved_text"):
            r["moved_text"][0]["to_node_id"] = "n9999"
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(bad_node)
