import pytest

from app.core.jobs import compare_structured_texts
from app.engines import compact_alignment
from app.engines.entity_extractor import extract_entities
from app.schemas.alignment import StructuredComparisonResponse


def extract(text):
    return extract_entities({"node_id": "t17", "own_text": text})


def compare_clause(old, new):
    prefix = "Điều 1. Nghĩa vụ\n1. "
    result = compare_structured_texts(prefix + old, prefix + new)
    StructuredComparisonResponse.model_validate(result)
    return next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")


@pytest.mark.parametrize("separator", ["-", " – ", "—", " tới "])
def test_explicit_scaled_range_claims_both_bounds(separator):
    old = f"Phí là 120 triệu{separator}240 triệu đồng."
    new = f"Phí là 150 triệu{separator}240 triệu đồng."
    row = compare_clause(old, new)
    delta, = row["entity_deltas"]
    assert delta["is_value_changed"]
    for side, lower in [("old", 120), ("new", 150)]:
        entity, = row[f"{side}_entities"]
        assert entity["raw_text"] == f"{lower} triệu{separator}240 triệu đồng"
        assert entity["ambiguity_reason"] == "RANGE_NUMBER"
        assert delta[f"{side}_entity"] == entity


@pytest.mark.parametrize("label", ["Mục", "Bảng", "Chương", "Phụ lục"])
def test_leading_named_label_is_not_a_cross_reference(label):
    row = compare_clause(f"{label} 3. 200.000 đồng", f"{label} 4. 200.000 đồng")
    assert not row["entity_deltas"]
    for side in ("old", "new"):
        entity, = row[f"{side}_entities"]
        assert entity["signal_type"] == "MONEY"
        assert entity["raw_text"] == "200.000 đồng"


@pytest.mark.parametrize("text", ["Áp dụng Mục 3.", "Theo Mục 3.", "Bồi thường (Mục 3).", "Chúng tôi sửa Mục 3."])
def test_named_reference_cues_preserve_the_target(text):
    entity, = extract(text)
    assert entity["signal_type"] == "CROSS_REF"
    assert entity["cross_ref_target"] == "MỤC 3"


@pytest.mark.parametrize(("text", "kind", "raw"), [
    ("đồng15phần trăm", "PERCENTAGE", "15phần trăm"),
    ("USD 15%", "PERCENTAGE", "15%"),
    ("đồng1,234.5 triệu đồng", "MONEY", "1,234.5 triệu đồng"),
    ("USD 5,000 đồng", "MONEY", "5,000 đồng"),
    ("chậm30 ngàytrễ", "DURATION", "30 ngày"),
])
def test_preexisting_entity_span_keeps_precedence(text, kind, raw):
    entity, = extract(text)
    assert (entity["signal_type"], entity["raw_text"]) == (kind, raw)
    assert text[entity["char_start"]:entity["char_end"]] == raw


def test_prefix_and_bare_scale_still_add_disjoint_evidence():
    entities = extract("Phí là USD 5,000 và mức tối đa là 50 triệu.")
    assert [(entity["raw_text"], entity["money_amount"]) for entity in entities] == [
        ("USD 5,000", "5000"), ("50 triệu", "50000000"),
    ]


def test_modal_edit_keeps_guard_warning_without_changing_priority(monkeypatch):
    old = "Khách hàng không được hủy đơn."
    new = "Khách hàng không phải hủy đơn."
    with_guard = compare_clause(old, new)
    monkeypatch.setattr(compact_alignment, "unexplained_changes", lambda *args: [])
    without_guard = compare_clause(old, new)
    assert "UNEXPLAINED_NEGATION_CHANGE" in with_guard["review_reasons"]
    assert "NEGATION_CHANGE" not in with_guard["review_reasons"]
    assert with_guard["needs_review"]
    assert with_guard["review_priority"] == without_guard["review_priority"] == "LOW"
    assert with_guard["semantic_signals"] == without_guard["semantic_signals"]


@pytest.mark.parametrize(("old", "new", "reason"), [
    ("Bên A không giao hàng, Bên B giao hàng.", "Bên A giao hàng, Bên B không giao hàng.", "NEGATION_CHANGE"),
    ("Giá trị hợp đồng là 8.000.000.", "Giá trị hợp đồng là 9.000.000.", "UNEXPLAINED_AMOUNT_CHANGE"),
])
def test_prose_risk_rules_work_independently_of_guard(monkeypatch, old, new, reason):
    with_guard = compare_clause(old, new)
    monkeypatch.setattr(compact_alignment, "unexplained_changes", lambda *args: [])
    without_guard = compare_clause(old, new)
    assert with_guard["review_priority"] == without_guard["review_priority"] == "HIGH"
    assert with_guard["semantic_signals"] == without_guard["semantic_signals"]
    assert reason in without_guard["review_reasons"]


@pytest.mark.parametrize(("old", "new", "signal"), [
    ("Bên A nộp 80.000.000 đồng, Bên B nộp 20.000.000 đồng.",
     "Bên A nộp 20.000.000 VND, Bên B nộp 80.000.000 VND.", "MONEY_CHANGE"),
    ("Phạt Bên A 0,4% và phạt Bên B 4,0%.",
     "Phạt Bên A 4% và phạt Bên B 0.4%.", "PERCENTAGE_CHANGE"),
])
def test_numeric_swap_keeps_guard_evidence_and_order_deltas(old, new, signal):
    for before, after in [(old, new), (new, old)]:
        row = compare_clause(before, after)
        assert row["category"] == "MODIFIED"
        assert row["review_priority"] in {"HIGH", "CRITICAL"}
        assert row["needs_review"]
        assert "UNEXPLAINED_NUMBER_CHANGE" in row["warnings"]
        assert "UNEXPLAINED_NUMBER_CHANGE" in row["review_reasons"]
        assert f"{signal}_MATERIAL" in row["review_reasons"]
        assert [(delta["signal_type"], delta["pairing_status"]) for delta in row["entity_deltas"]] == [
            (signal, "ORDER_CHANGED"), (signal, "ORDER_CHANGED"),
        ]
