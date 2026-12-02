"""Comprehensive tests for M2 (P2.a): multi-dimensional change evidence, b3-v2 base,
SHARED-DATA-MODEL Rev 4 truth table & 8 SDM-1 relation invariants, wire-exact serializer, F-07.1..5."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.jobs import compare_structured_texts
from app.engines import compact_alignment
from app.engines.alignment_budget import AlignmentBudget
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import extract_entities
from app.engines.similarity import canonical_label_key, extract_number_span
from app.main import app
from app.schemas.alignment import (
    StructuredComparisonResponse,
    serialize_structured_response,
)
from experiments.aedd.cases import get_cases
from experiments.aedd.harness import quality, run_once


FIXTURES = Path(__file__).resolve().parent / "fixtures"


# ── 1. Canonical Label Equivalence kappa(l) & Number Span Extraction ──────

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Điều 2", "2"),
        ("ĐIỀU 2.", "2"),
        ("Điều   2:", "2"),
        ("Khoản 1", "1"),
        ("1.", "1"),
        ("1)", "1"),
        ("2.1", "2.1"),
        ("Phụ lục A", "a"),
        ("  ", None),
        (None, None),
    ],
)
def test_canonical_label_key_equivalence(raw, expected):
    assert canonical_label_key(raw) == expected


def test_extract_number_span_exact_and_bom_safe():
    text = "\ufeffĐiều 3: Ca trực"
    sp = extract_number_span(text, "Điều 3", 9)
    assert sp is not None
    assert text[sp["start"]:sp["end"]] == "3"
    assert 0 <= sp["start"] < sp["end"] <= 9

    text2 = "1. Bên đóng gói."
    sp2 = extract_number_span(text2, "1", 3)
    assert sp2 == {"start": 0, "end": 1}


# ── 2. Exhaustive 7-Row Truth Table (SHARED-DATA-MODEL Rev 4 §1.3) ────────

def test_truth_table_format_only_label_dieu_and_khoan():
    """Điều 2 -> ĐIỀU 2 and Khoản 1 -> 1. (same body): UNCHANGED + FORMAT_CHANGED, label_change=None."""
    old = "Điều 2: Thanh toán\n1. Bên B bàn giao tài liệu."
    new = "ĐIỀU 2: Thanh toán\n1. Bên B bàn giao tài liệu."
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    art = next(r for r in res["alignments"] if r["node_type"] == "ARTICLE")
    assert art["category"] == "UNCHANGED"
    assert art["change_types"] == ["FORMAT_CHANGED"]
    assert art["label_change"] is None


def test_truth_table_renumbered_only_and_renumbered_modified():
    old = "Điều 3: Ca trực\n1. Bên trực bàn giao chìa khóa vào buổi sáng."
    new = "Điều 4: Ca trực\n2. Bên trực bàn giao chìa khóa vào buổi chiều."
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    art = next(r for r in res["alignments"] if r["node_type"] == "ARTICLE")
    clause = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")

    assert art["category"] == "RENUMBERED"
    assert art["change_types"] == ["RENUMBERED"]
    assert art["label_change"]["kind"] == "RENUMBERED"
    assert art["label_change"]["old_canonical"] == "3"
    assert art["label_change"]["new_canonical"] == "4"
    old_art = next(n for n in res["old_document"]["nodes"] if n["node_id"] == art["old_node_id"])
    assert old_art["own_text"][art["label_change"]["old_span"]["start"]:art["label_change"]["old_span"]["end"]] == "3"

    assert clause["category"] == "MODIFIED"
    assert clause["change_types"] == ["CONTENT_MODIFIED", "RENUMBERED"]
    assert clause["label_change"]["kind"] == "RENUMBERED"
    assert clause["label_change"]["old_canonical"] == "1"
    assert clause["label_change"]["new_canonical"] == "2"


def test_truth_table_polarity_safe_format_changed_vs_accounting_parens():
    """M2-3: 1.000.000 đồng -> 1.000.000 VND is clean FORMAT_CHANGED; 100.000 đồng -> 100.000 VND keeps H1-H2 AMBIGUOUS_ENTITY;
    (5 triệu đồng) -> 5 triệu VND and sign flips are CONTENT_MODIFIED + review."""
    fmt_old = "Điều 1: Phí\n1. Phí dịch vụ là 1.000.000 đồng."
    fmt_new = "Điều 1: Phí\n1. Phí dịch vụ là 1.000.000 VND."
    res_fmt = compare_structured_texts(fmt_old, fmt_new)
    StructuredComparisonResponse.model_validate(res_fmt)
    row_fmt = next(r for r in res_fmt["alignments"] if r["node_type"] == "CLAUSE")
    assert row_fmt["category"] == "MODIFIED"
    assert row_fmt["change_types"] == ["FORMAT_CHANGED"]
    assert row_fmt["needs_review"] is False
    assert row_fmt["review_priority"] == "LOW"

    # Single-dot 100.000 preserves H1-H2 GROUPING_SEPARATOR_AMBIGUOUS review while tagging currency format change.
    amb_old = "Điều 1: Phí\n1. Phí dịch vụ là 100.000 đồng."
    amb_new = "Điều 1: Phí\n1. Phí dịch vụ là 100.000 VND."
    res_amb = compare_structured_texts(amb_old, amb_new)
    StructuredComparisonResponse.model_validate(res_amb)
    row_amb = next(r for r in res_amb["alignments"] if r["node_type"] == "CLAUSE")
    assert row_amb["category"] == "MODIFIED"
    assert row_amb["change_types"] == ["FORMAT_CHANGED"]
    assert row_amb["needs_review"] is True
    assert "AMBIGUOUS_ENTITY" in row_amb["warnings"]

    # Ambiguous separator change MUST remain CONTENT_MODIFIED.
    sep_res = compare_structured_texts(
        "Điều 1: Phí\n1. Phí dịch vụ là 100.000 đồng.",
        "Điều 1: Phí\n1. Phí dịch vụ là 100,000 đồng.",
    )
    StructuredComparisonResponse.model_validate(sep_res)
    row_sep = next(r for r in sep_res["alignments"] if r["node_type"] == "CLAUSE")
    assert row_sep["change_types"] == ["CONTENT_MODIFIED"]
    assert row_sep["needs_review"] is True

    # Accounting parentheses removed MUST NOT be downgraded to FORMAT_CHANGED!
    pol_old = "Điều 1: Phí\n1. Số dư tài khoản ký quỹ kỳ này là (5 triệu đồng) theo bảng đối chiếu."
    pol_new = "Điều 1: Phí\n1. Số dư tài khoản ký quỹ kỳ này là 5 triệu VND theo bảng đối chiếu."
    res_pol = compare_structured_texts(pol_old, pol_new)
    StructuredComparisonResponse.model_validate(res_pol)
    row_pol = next(r for r in res_pol["alignments"] if r["node_type"] == "CLAUSE")
    assert row_pol["category"] == "MODIFIED"
    assert row_pol["change_types"] == ["CONTENT_MODIFIED"]
    assert row_pol["needs_review"] is True
    assert "UNEXPLAINED_NUMBER_CHANGE" in row_pol["warnings"]

    # Sign flip on paired clause MUST NOT be downgraded to FORMAT_CHANGED!
    sign_res = compare_structured_texts(
        "Điều 1: Phí\n1. Khoản điều chỉnh công nợ kỳ này là -5 triệu đồng theo biên bản.",
        "Điều 1: Phí\n1. Khoản điều chỉnh công nợ kỳ này là +5 triệu VND theo biên bản.",
    )
    StructuredComparisonResponse.model_validate(sign_res)
    row_sign = next(r for r in sign_res["alignments"] if r["node_type"] == "CLAUSE")
    assert row_sign["category"] == "MODIFIED"
    assert row_sign["change_types"] == ["CONTENT_MODIFIED"]
    assert row_sign["needs_review"] is True


def test_truth_table_incomplete_budget_forbids_format_changed(monkeypatch):
    orig_budget = AlignmentBudget
    monkeypatch.setattr(compact_alignment, "AlignmentBudget", lambda *a, **kw: orig_budget(max_b3_entities=0))
    old = "Điều 1: Phí\n1. Phí dịch vụ là 100.000 đồng."
    new = "Điều 1: Phí\n1. Phí dịch vụ là 100.000 VND."
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    assert res["semantic_stage"]["status"] == "INCOMPLETE_BUDGET"
    row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    assert row["change_types"] == ["CONTENT_MODIFIED"]
    assert "FORMAT_CHANGED" not in row["change_types"]


def test_truth_table_added_deleted_and_moved_rows():
    old = "Điều 1: A\nBên giữ dán tem xanh.\nĐiều 2: B\nBên phụ trách ghi đủ mã hộp vào sổ kho trước lúc đóng cửa.\nĐiều 3: C\nKhay mẫu được đặt trên giá gỗ có nắp che bụi."
    new = "Điều 2: B\nBên phụ trách ghi đủ mã hộp vào sổ kho trước lúc đóng cửa.\nĐiều 3: C\nKhay mẫu được đặt trên giá gỗ có nắp che bụi.\nĐiều 1: A\nBên giữ dán tem xanh.\nĐiều 4: D\nĐiều khoản mới hoàn toàn."
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    moved = next(r for r in res["alignments"] if r["category"] == "MOVED")
    added = next(r for r in res["alignments"] if r["category"] == "ADDED")
    assert "MOVED" in moved["change_types"]
    assert added["change_types"] == ["ADDED"]
    assert added["label_change"] is None


def test_truth_table_unchanged_one_sided_label_changed_and_split_deleted_added():
    """M2-2 & SDM-3: UNCHANGED + one-sided None kappa LABEL_CHANGED (parent_status=None per N4-2),
    and ADDED/DELETED rows legally carrying SPLIT/MERGED/RESTRUCTURED matching relations."""
    # Construct valid b3-v2 cross-type UNCHANGED + LABEL_CHANGED payload
    base = compare_structured_texts("Điều 1: Tiêu đề\n1. Nội dung giống hệt nhau.", "Nội dung giống hệt nhau.")
    # Rewrite into a cross-type STAGE3_RECOVERY match on the identical clause <-> paragraph
    old_clause = next(n for n in base["old_document"]["nodes"] if n["node_type"] == "CLAUSE")
    new_para = next(n for n in base["new_document"]["nodes"] if n["node_type"] == "PARAGRAPH")
    old_art = next(n for n in base["old_document"]["nodes"] if n["node_type"] == "ARTICLE")
    payload = copy.deepcopy(base)
    payload["alignments"] = [
        {
            **next(r for r in base["alignments"] if r["old_node_id"] == old_art["node_id"]),
            "relation_ids": [],
        },
        {
            "old_node_id": old_clause["node_id"],
            "new_node_id": new_para["node_id"],
            "node_type": "CLAUSE",
            "category": "UNCHANGED",
            "alignment_stage": "STAGE3_RECOVERY",
            "parent_status": None,
            "parent_changed": None,
            "similarity_score": 1.0,
            "alignment_confidence": 0.9,
            "second_best_gap": 0.5,
            "alternative_candidates": [],
            "warnings": ["AMBIGUOUS_CLAUSE_ALIGNMENT"],
            "needs_review": True,
            "word_changes": [],
            "old_entities": [],
            "new_entities": [],
            "entity_deltas": [],
            "semantic_signals": [],
            "review_priority": "HIGH",
            "review_reasons": ["AMBIGUOUS_CLAUSE_ALIGNMENT"],
            "change_types": ["LABEL_CHANGED"],
            "label_change": {
                "old_label": "1",
                "new_label": None,
                "old_canonical": "1",
                "new_canonical": None,
                "old_span": old_clause["number_span"],
                "new_span": None,
                "kind": "DELETED",
            },
            "relation_ids": ["rel-cross-1"],
            "cross_type_match": True,
            "new_node_type": "PARAGRAPH",
        },
    ]
    payload["relations"] = [
        {
            "relation_id": "rel-cross-1",
            "relation_type": "CROSS_TYPE_MATCH",
            "members": [
                {"side": "old", "node_id": old_clause["node_id"], "role": "PRIMARY"},
                {"side": "new", "node_id": new_para["node_id"], "role": "PRIMARY"},
            ],
            "evidence": [],
            "confidence": 0.9,
            "warnings": ["AMBIGUOUS_CLAUSE_ALIGNMENT"],
            "needs_review": True,
            "review_priority": "HIGH",
            "review_reasons": ["AMBIGUOUS_CLAUSE_ALIGNMENT"],
        }
    ]
    payload["warnings"] = sorted(
        set(payload["old_document"]["warnings"])
        | set(payload["new_document"]["warnings"])
        | {w for r in payload["alignments"] for w in r["warnings"]}
        | {w for rel in payload["relations"] for w in rel["warnings"]}
    )
    payload["needs_review"] = True
    validated = StructuredComparisonResponse.model_validate(payload)
    assert validated.alignments[1].change_types == ["LABEL_CHANGED"]
    assert validated.alignments[1].label_change.kind == "DELETED"

    # Also validate ADDED/DELETED rows legally carrying SPLIT/MERGED/RESTRUCTURED matching relations!
    split_base = compare_structured_texts(
        "Điều 1: Quy định\n1. Nội dung gốc đầy đủ của điều khoản này.",
        "Điều 1: Quy định\n1. Nội dung gốc đầy đủ.\n2. Phần tách thêm của điều khoản này.",
    )
    s_payload = copy.deepcopy(split_base)
    c1 = next(r for r in s_payload["alignments"] if r["node_type"] == "CLAUSE" and r["old_node_id"] is not None)
    c2 = next(r for r in s_payload["alignments"] if r["node_type"] == "CLAUSE" and r["category"] == "ADDED")
    c1["change_types"] = sorted(set(c1["change_types"]) | {"SPLIT"})
    c1["relation_ids"] = ["rel-split-1"]
    c2["change_types"] = sorted(set(c2["change_types"]) | {"SPLIT"})
    c2["relation_ids"] = ["rel-split-1"]
    s_payload["relations"] = [
        {
            "relation_id": "rel-split-1",
            "relation_type": "ONE_TO_MANY_SPLIT",
            "members": [
                {"side": "old", "node_id": c1["old_node_id"], "role": "SOURCE"},
                {"side": "new", "node_id": c1["new_node_id"], "role": "PART"},
                {"side": "new", "node_id": c2["new_node_id"], "role": "PART"},
            ],
            "evidence": [],
            "confidence": 0.85,
            "warnings": ["SPLIT_RESTRUCTURE_REVIEW"],
            "needs_review": True,
            "review_priority": "HIGH",
            "review_reasons": ["SPLIT_RESTRUCTURE_REVIEW"],
        }
    ]
    s_payload["warnings"] = sorted(
        set(s_payload["old_document"]["warnings"])
        | set(s_payload["new_document"]["warnings"])
        | {w for r in s_payload["alignments"] for w in r["warnings"]}
        | {w for rel in s_payload["relations"] for w in rel["warnings"]}
    )
    s_payload["needs_review"] = True
    s_val = StructuredComparisonResponse.model_validate(s_payload)
    added_row = next(r for r in s_val.alignments if r.category == "ADDED")
    assert set(added_row.change_types) == {"ADDED", "SPLIT"}


# ── 3. Zero-Length Opposite-Side Anchors & Wire-Exact Serializer (SDM-2) ─

def test_zero_length_anchors_and_wire_exact_http_serialization():
    """Insert emits old_anchor, delete emits new_anchor, replace omits both; HTTP wire == serializer."""
    old = "Điều 1: Mở hộp\n1. Bên trông mẫu được mở hộp sau khi ghi sổ."
    new = "Điều 1: Mở hộp\n1. Bên trông mẫu không được mở hộp ghi sổ."
    res = compare_structured_texts(old, new)
    clause = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
    ins = next(wc for wc in clause["word_changes"] if wc["type"] == "insert")
    dels = next(wc for wc in clause["word_changes"] if wc["type"] == "delete")
    assert isinstance(ins["old_anchor"], int) and ins.get("new_anchor") is None
    assert isinstance(dels["new_anchor"], int) and dels.get("old_anchor") is None

    # Replace opcodes MUST omit "old_anchor":null / "new_anchor":null on wire!
    rep_old = "Điều 1: Giá\n1. Giá là 10 triệu đồng."
    rep_new = "Điều 1: Giá\n1. Giá là 20 triệu đồng."
    expected_bytes = serialize_structured_response(compare_structured_texts(rep_old, rep_new))
    assert b'"old_anchor":null' not in expected_bytes
    assert b'"new_anchor":null' not in expected_bytes
    assert b'"label_change":null' not in expected_bytes
    assert b'"relations":[]' not in expected_bytes

    with TestClient(app) as client:
        resp = client.post("/api/v1/comparisons/structured/text", json={"old_text": rep_old, "new_text": rep_new})
        assert resp.status_code == 200
        assert resp.content == expected_bytes


# ── 4. All 8 SDM-1 Negative Relation Validator Invariants ─────────────────

def _make_split_base_payload():
    old = "Điều 1: Xếp khay\n1. Câu một dài đủ nghĩa. Câu hai cũng dài đủ nghĩa."
    new = "Điều 1: Xếp khay\n1. Câu một dài đủ nghĩa.\n2. Câu hai cũng dài đủ nghĩa."
    res = compare_structured_texts(old, new)
    old_c = next(n for n in res["old_document"]["nodes"] if n["node_type"] == "CLAUSE")
    new_cs = [n for n in res["new_document"]["nodes"] if n["node_type"] == "CLAUSE"]
    payload = copy.deepcopy(res)
    for row in payload["alignments"]:
        if row["old_node_id"] == old_c["node_id"] or row["new_node_id"] in {new_cs[0]["node_id"], new_cs[1]["node_id"]}:
            row["relation_ids"] = ["rel-split-1"]
            row["change_types"] = sorted(set(row["change_types"]) | {"SPLIT"})
    payload["relations"] = [
        {
            "relation_id": "rel-split-1",
            "relation_type": "ONE_TO_MANY_SPLIT",
            "members": [
                {"side": "old", "node_id": old_c["node_id"], "role": "SOURCE"},
                {"side": "new", "node_id": new_cs[0]["node_id"], "role": "PART"},
                {"side": "new", "node_id": new_cs[1]["node_id"], "role": "PART"},
            ],
            "evidence": [
                {"side": "old", "node_id": old_c["node_id"], "span": {"start": 3, "end": 10}, "kind": "SPLIT_SOURCE", "paired_with_index": 1},
                {"side": "new", "node_id": new_cs[0]["node_id"], "span": {"start": 3, "end": 10}, "kind": "SPLIT_PART", "paired_with_index": 0},
            ],
            "confidence": 0.9,
            "warnings": ["SPLIT_RESTRUCTURE_REVIEW"],
            "needs_review": True,
            "review_priority": "MEDIUM",
            "review_reasons": ["SPLIT_RESTRUCTURE_REVIEW"],
        }
    ]
    payload["warnings"] = sorted(set(payload["warnings"]) | {"SPLIT_RESTRUCTURE_REVIEW"})
    payload["needs_review"] = True
    StructuredComparisonResponse.model_validate(payload)
    return payload


def test_sdm1_all_8_relation_invariants_reject_violations():
    valid = _make_split_base_payload()

    # Inv 1: duplicate relation_id
    p1 = copy.deepcopy(valid)
    p1["relations"].append(copy.deepcopy(p1["relations"][0]))
    with pytest.raises(ValidationError, match="duplicate relation_id"):
        StructuredComparisonResponse.model_validate(p1)

    # Inv 2: invalid role cardinality (only 1 PART in ONE_TO_MANY_SPLIT)
    p2 = copy.deepcopy(valid)
    p2["relations"][0]["members"].pop()
    with pytest.raises(ValidationError, match="ONE_TO_MANY_SPLIT"):
        StructuredComparisonResponse.model_validate(p2)

    # Inv 3: duplicate (side, node_id) in restructuring relation
    p3 = copy.deepcopy(valid)
    p3["relations"][0]["members"][2]["node_id"] = p3["relations"][0]["members"][1]["node_id"]
    with pytest.raises(ValidationError, match="duplicate"):
        StructuredComparisonResponse.model_validate(p3)

    # Inv 4: evidence references non-member node
    p4 = copy.deepcopy(valid)
    art_id = next(n["node_id"] for n in p4["old_document"]["nodes"] if n["node_type"] == "ARTICLE")
    p4["relations"][0]["evidence"][0]["node_id"] = art_id
    with pytest.raises(ValidationError, match="non-member"):
        StructuredComparisonResponse.model_validate(p4)

    # Inv 5: asymmetric paired_with_index
    p5 = copy.deepcopy(valid)
    p5["relations"][0]["evidence"][1]["paired_with_index"] = None
    with pytest.raises(ValidationError, match="paired_with_index"):
        StructuredComparisonResponse.model_validate(p5)

    # Inv 6: missing bidirectional row.relation_ids link
    p6 = copy.deepcopy(valid)
    for row in p6["alignments"]:
        if "rel-split-1" in row.get("relation_ids", []):
            row["relation_ids"] = []
            break
    with pytest.raises(ValidationError, match="relation_ids"):
        StructuredComparisonResponse.model_validate(p6)

    # Inv 7: node claimed by two restructuring relations
    p7 = copy.deepcopy(valid)
    rel2 = copy.deepcopy(p7["relations"][0])
    rel2["relation_id"] = "rel-split-2"
    p7["relations"].append(rel2)
    for row in p7["alignments"]:
        if "rel-split-1" in row.get("relation_ids", []):
            row["relation_ids"].append("rel-split-2")
    with pytest.raises(ValidationError, match="multiple restructuring"):
        StructuredComparisonResponse.model_validate(p7)

    # Inv 8: relation needs_review inconsistent with warnings / result warnings missing relation warning
    p8 = copy.deepcopy(valid)
    p8["relations"][0]["needs_review"] = False
    with pytest.raises(ValidationError, match="relation review status"):
        StructuredComparisonResponse.model_validate(p8)


# ── 5. Backward Compatibility (b3-v1 & Frozen M2 b3-v2 Fixture — SDM-4) ──

def test_frozen_b3_v1_and_frozen_m2_b3_v2_fixtures_validate():
    # Frozen M2 b3-v2 fixture
    frozen_v2 = json.loads((FIXTURES / "b3_v2_m2_frozen.json").read_text(encoding="utf-8"))
    parsed_v2 = StructuredComparisonResponse.model_validate(frozen_v2)
    assert parsed_v2.b3_schema_version == "b3-v2"

    # Legacy b3-v1 payload (without b3-v2 fields) MUST validate cleanly forever!
    v1_payload = copy.deepcopy(frozen_v2)
    v1_payload["b3_schema_version"] = "b3-v1"
    v1_payload.pop("relations", None)
    for doc in (v1_payload["old_document"], v1_payload["new_document"]):
        for node in doc["nodes"]:
            node.pop("number_span", None)
    for row in v1_payload["alignments"]:
        row.pop("change_types", None)
        row.pop("label_change", None)
        row.pop("relation_ids", None)
        for wc in row["word_changes"]:
            wc.pop("old_anchor", None)
            wc.pop("new_anchor", None)
    parsed_v1 = StructuredComparisonResponse.model_validate(v1_payload)
    assert parsed_v1.b3_schema_version == "b3-v1"


# ── 6. All 5 Cross-Reference Fixes (F-07.1..5) ────────────────────────────

def test_f07_1_vietnamese_diem_d_and_dotted_khoan():
    node = {
        "node_id": "c1",
        "own_text": "1. Áp dụng điểm đ khoản 2 Điều 4 và khoản 2.1 Điều 3.",
        "body_offset": 3,
        "source_segments": [{"page": 1, "own_start": 0, "own_end": 53, "clean_start": 0, "clean_end": 53, "raw_start": 0, "raw_end": 53, "raw_exact": True}],
    }
    ents = [e for e in extract_entities(node) if e["signal_type"] == "CROSS_REF"]
    targets = {e["cross_ref_target"] for e in ents}
    assert "ĐIỂM Đ KHOẢN 2 ĐIỀU 4" in targets
    assert "KHOẢN 2.1 ĐIỀU 3" in targets


def test_f07_2_unresolved_cross_ref_wrap_and_case_pair_as_unchanged():
    old_e = [{"entity_id": "r1", "signal_type": "CROSS_REF", "raw_text": "Điều\nnày", "char_start": 0, "char_end": 8,
              "cross_ref_target": None, "evidence_scope": "UNRESOLVED", "is_ambiguous": True}]
    new_e = [{"entity_id": "r2", "signal_type": "CROSS_REF", "raw_text": "điều này", "char_start": 0, "char_end": 8,
              "cross_ref_target": None, "evidence_scope": "UNRESOLVED", "is_ambiguous": True}]
    deltas = pair_entities(old_e, new_e, [{"type": "replace", "old_span": {"start": 0, "end": 8}, "new_span": {"start": 0, "end": 8}}])
    assert len(deltas) == 1
    assert deltas[0]["pairing_status"] == "PAIRED"
    assert deltas[0]["is_value_changed"] is False

    # Distinct unresolved references ("khoản nêu trên" -> "điều này") MUST emit CHANGED (is_value_changed=True)!
    old_d = [{"entity_id": "r3", "signal_type": "CROSS_REF", "raw_text": "khoản nêu trên", "char_start": 0, "char_end": 14,
              "cross_ref_target": None, "evidence_scope": "UNRESOLVED", "is_ambiguous": True}]
    new_d = [{"entity_id": "r4", "signal_type": "CROSS_REF", "raw_text": "điều này", "char_start": 0, "char_end": 8,
              "cross_ref_target": None, "evidence_scope": "UNRESOLVED", "is_ambiguous": True}]
    changed = pair_entities(old_d, new_d, [{"type": "replace", "old_span": {"start": 0, "end": 14}, "new_span": {"start": 0, "end": 8}}])
    assert len(changed) == 1
    assert changed[0]["pairing_status"] == "PAIRED"
    assert changed[0]["is_value_changed"] is True


def test_extract_number_span_bom_nbsp_and_nfd():
    import unicodedata
    bom_text = "\ufeffĐiều\u00a03: Nội dung hợp đồng."
    sp = extract_number_span(bom_text, "Điều 3", 9)
    assert sp is not None
    assert bom_text[sp["start"]:sp["end"]] == "3"

    nfd_text = unicodedata.normalize("NFD", "Điều 12: Tiêu đề")
    body_off = nfd_text.index(":") + 2
    sp_nfd = extract_number_span(nfd_text, "Điều 12", body_off)
    assert sp_nfd is not None
    assert nfd_text[sp_nfd["start"]:sp_nfd["end"]] == "12"


def test_f07_3_4_5_renumbered_and_modified_clause_triggers_cross_ref_risk_without_self_map():
    # F-07.3 + F-07.5: clause 1 is BOTH renumbered to 2 AND modified; clause 3 references "Khoản 1 Điều 1"
    old = (
        "Điều 1: Quy định\n"
        "1. Bên B thanh toán trong buổi sáng.\n"
        "3. Theo Khoản 1 Điều 1, Bên A xác nhận.\n"
    )
    new = (
        "Điều 1: Quy định\n"
        "2. Bên B thanh toán trong buổi chiều.\n"
        "3. Theo Khoản 1 Điều 1, Bên A xác nhận.\n"
    )
    res = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(res)
    ref_row = next(
        r for r in res["alignments"]
        if r["node_type"] == "CLAUSE" and any(e["signal_type"] == "CROSS_REF" for e in r["old_entities"])
    )
    assert "INTERNAL_CROSS_REFERENCE_RISK" in ref_row["warnings"]
    assert ref_row["needs_review"] is True

    # F-07.4: format-only Điều 1 -> ĐIỀU 1 must NOT trigger false INTERNAL_CROSS_REFERENCE_RISK
    fmt_old = "Điều 1: Quy định\n1. Theo Điều 1, Bên A xác nhận."
    fmt_new = "ĐIỀU 1: Quy định\n1. Theo Điều 1, Bên A xác nhận."
    res_fmt = compare_structured_texts(fmt_old, fmt_new)
    ref_fmt = next(r for r in res_fmt["alignments"] if r["node_type"] == "CLAUSE")
    assert "INTERNAL_CROSS_REFERENCE_RISK" not in ref_fmt["warnings"]


# ── 7. All 4 LABEL Dev Cases Score 1/1 ────────────────────────────────────

def test_four_label_dev_cases_hit_1_of_1():
    label_cases = {
        "dev_article_renumber_edit",
        "dev_article_renumber_only",
        "dev_clause_renumber_edit",
        "dev_clause_renumber_only",
    }
    for case in get_cases():
        if case["id"] not in label_cases:
            continue
        status, result, _ = run_once(case)
        assert status == "ok"
        q = quality(case, result, whole_node=False)
        assert q["by_kind"]["LABEL"]["typed"] == {"hit": 1, "total": 1}, (case["id"], q["by_kind"]["LABEL"])


# ── 8. M2-B1 & M2-B3 Gate 6 Delta Regressions ────────────────────────────


def test_m2_b1_schema_rejects_forged_format_changed_on_modified_and_moved_modified():
    """M2-B1: b3-v2 validator/serializer MUST reject forged FORMAT_CHANGED when any precondition fails."""
    # (a) Changed money value ("10 triệu đồng" -> "20 triệu đồng") and accounting parens ("(5 triệu đồng)" -> "5 triệu VND")
    for before, after in [
        ("10 triệu đồng", "20 triệu đồng"),
        ("(5 triệu đồng)", "5 triệu VND"),
        ("-5 triệu đồng", "+5 triệu đồng"),
    ]:
        res = compare_structured_texts(
            f"Điều 1: Phí\n1. Số dư tài khoản kỳ này là {before} theo biên bản.",
            f"Điều 1: Phí\n1. Số dư tài khoản kỳ này là {after} theo biên bản.",
        )
        row = next(r for r in res["alignments"] if r["node_type"] == "CLAUSE")
        assert "CONTENT_MODIFIED" in row["change_types"]
        forged = copy.deepcopy(res)
        forged_row = next(r for r in forged["alignments"] if r["node_type"] == "CLAUSE")
        forged_row["change_types"] = ["FORMAT_CHANGED"]
        with pytest.raises(ValidationError):
            serialize_structured_response(forged)

    # (b) Empty entity_deltas on MODIFIED prose edit MUST NOT accept FORMAT_CHANGED
    prose = compare_structured_texts(
        "Điều 1: Quy định\n1. Bên B bàn giao hàng tại kho Hà Nội.",
        "Điều 1: Quy định\n1. Bên B bàn giao hàng tại kho Đà Nẵng.",
    )
    forged_empty = copy.deepcopy(prose)
    clause = next(r for r in forged_empty["alignments"] if r["node_type"] == "CLAUSE")
    assert clause["entity_deltas"] == []
    clause["change_types"] = ["FORMAT_CHANGED"]
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(forged_empty)

    # (c) Non-format prose residue alongside unchanged formatting-only money delta MUST reject FORMAT_CHANGED
    mixed = compare_structured_texts(
        "Điều 1: Phí\n1. Phí dịch vụ chuẩn của hợp đồng này là 1.000.000 đồng tại kho Hà Nội.",
        "Điều 1: Phí\n1. Phí dịch vụ chuẩn của hợp đồng này là 1.000.000 VND tại kho Đà Nẵng.",
    )
    forged_residue = copy.deepcopy(mixed)
    m_clause = next(r for r in forged_residue["alignments"] if r["node_type"] == "CLAUSE")
    assert m_clause["category"] == "MODIFIED"
    assert m_clause["entity_deltas"] and all(not d["is_value_changed"] for d in m_clause["entity_deltas"])
    m_clause["change_types"] = ["FORMAT_CHANGED"]
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(forged_residue)

    # (d) Forged FORMAT_CHANGED on MOVED_AND_MODIFIED with changed money MUST also be rejected
    moved_old = (
        "Điều 1: Chung\n"
        "1. Bên A giữ nguyên nghĩa vụ bảo hành dài hạn cho toàn bộ lô hàng.\n"
        "2. Bên B thanh toán 10 triệu đồng ngay khi ký hợp đồng.\n"
        "Điều 2: Khác\n"
        "1. Điều khoản bổ sung của hai bên.\n"
    )
    moved_new = (
        "Điều 1: Chung\n"
        "1. Bên A giữ nguyên nghĩa vụ bảo hành dài hạn cho toàn bộ lô hàng.\n"
        "Điều 2: Khác\n"
        "1. Điều khoản bổ sung của hai bên.\n"
        "2. Bên B thanh toán 20 triệu đồng ngay khi ký hợp đồng.\n"
    )
    moved = compare_structured_texts(moved_old, moved_new)
    mm_row = next(r for r in moved["alignments"] if r["category"] == "MOVED_AND_MODIFIED")
    forged_mm = copy.deepcopy(moved)
    forged_mm_row = next(r for r in forged_mm["alignments"] if r["category"] == "MOVED_AND_MODIFIED")
    forged_mm_row["change_types"] = [
        "FORMAT_CHANGED" if ct == "CONTENT_MODIFIED" else ct for ct in mm_row["change_types"]
    ]
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(forged_mm)


def test_m2_b3_sdm1_table_cell_change_zero_width_allowed_only_for_empty_cell():
    """M2-B3: SDM-1 inv 4 allows start==end on TABLE_CELL_CHANGE ONLY for a validated empty cell."""
    # (1) Zero-width TABLE_CELL_CHANGE on a NON-EMPTY cell [3, 6) ("Câu") MUST fail validation.
    bad_nonempty = _make_split_base_payload()
    old_clause = next(n for n in bad_nonempty["old_document"]["nodes"] if n["node_type"] == "CLAUSE")
    old_clause["table_grids"] = [{
        "delimiter": "PIPE",
        "span": {"start": 3, "end": 18},
        "col_count": 2,
        "rows": [
            {
                "row_index": 0,
                "span": {"start": 3, "end": 10},
                "cells": [
                    {"col_index": 0, "span": {"start": 3, "end": 6}},
                    {"col_index": 1, "span": {"start": 7, "end": 10}},
                ],
            },
            {
                "row_index": 1,
                "span": {"start": 11, "end": 18},
                "cells": [
                    {"col_index": 0, "span": {"start": 11, "end": 14}},
                    {"col_index": 1, "span": {"start": 15, "end": 18}},
                ],
            },
        ],
    }]
    bad_nonempty["relations"][0]["evidence"][0] = {
        "side": "old",
        "node_id": old_clause["node_id"],
        "kind": "TABLE_CELL_CHANGE",
        "span": {"start": 3, "end": 3},
        "cell_ref": {"table_index": 0, "row_index": 0, "col_index": 0},
        "paired_with_index": 1,
    }
    with pytest.raises(ValidationError, match="non-empty"):
        StructuredComparisonResponse.model_validate(bad_nonempty)

    # (2) Zero-width TABLE_CELL_CHANGE without cell_ref MUST also fail validation.
    bad_no_ref = copy.deepcopy(bad_nonempty)
    bad_no_ref["relations"][0]["evidence"][0]["cell_ref"] = None
    with pytest.raises(ValidationError, match="cell_ref"):
        StructuredComparisonResponse.model_validate(bad_no_ref)

    # (3) Positive case: zero-width TABLE_CELL_CHANGE pointing to a genuinely EMPTY cell [6, 6) MUST pass.
    good_empty = copy.deepcopy(bad_nonempty)
    good_old_clause = next(n for n in good_empty["old_document"]["nodes"] if n["node_type"] == "CLAUSE")
    good_old_clause["table_grids"][0]["rows"][0]["cells"][0]["span"] = {"start": 6, "end": 6}
    good_empty["relations"][0]["evidence"][0]["span"] = {"start": 6, "end": 6}
    StructuredComparisonResponse.model_validate(good_empty)
