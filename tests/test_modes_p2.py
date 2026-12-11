import pytest

from app.core.jobs import compare_structured_texts
from app.engines.entity_extractor import extract_entities
from app.schemas.alignment import StructuredComparisonResponse


def compare_clause(old, new):
    prefix = "Điều 1. Chung\n1. "
    result = compare_structured_texts(prefix + old, prefix + new)
    StructuredComparisonResponse.model_validate(result)
    return next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")


@pytest.mark.parametrize(("old", "new", "signal"), [
    ("Bên A trả 100.000.000 đồng, Bên B trả 50.000.000 đồng.",
     "Bên A trả 50.000.000 đồng, Bên B trả 100.000.000 đồng.", "MONEY_CHANGE"),
    ("Bên A hưởng 60%, Bên B hưởng 40%.", "Bên A hưởng 40%, Bên B hưởng 60%.", "PERCENTAGE_CHANGE"),
    ("Tối thiểu 5.000.000 đồng, tối đa 10.000.000 đồng.",
     "Tối thiểu 10.000.000 đồng, tối đa 5.000.000 đồng.", "MONEY_CHANGE"),
    ("Tối thiểu 5%, tối đa 10%.", "Tối thiểu 10%, tối đa 5%.", "PERCENTAGE_CHANGE"),
])
def test_d3_value_reordering(old, new, signal):
    for before, after in [(old, new), (new, old)]:
        row = compare_clause(before, after)
        assert row["review_priority"] in {"HIGH", "CRITICAL"}
        deltas = [delta for delta in row["entity_deltas"] if delta["signal_type"] == signal]
        assert len(deltas) == 2
        assert all(delta["pairing_status"] == "ORDER_CHANGED" for delta in deltas)


@pytest.mark.parametrize(("old", "new"), [
    ("Bên B chịu mọi chi phí.", "Bên B không chịu mọi chi phí."),
    ("Giá đã bao gồm thuế.", "Giá chưa bao gồm thuế."),
    ("Bên B có thể gia hạn.", "Bên B không thể gia hạn."),
    ("Bên B chẳng chịu mọi chi phí.", "Bên B chịu mọi chi phí."),
    ("Bên B chả chịu mọi chi phí.", "Bên B chịu mọi chi phí."),
    ("Bồi thường tối thiểu là 8%.", "Bồi thường tối đa là 8%."),
    ("Phạt không quá 8%.", "Phạt không dưới 8%."),
    ("Thanh toán trước khi giao hàng.", "Thanh toán sau khi giao hàng."),
    ("Mua bảo hiểm là bắt buộc.", "Mua bảo hiểm là tùy chọn."),
    ("Bên A phải thanh toán tiền phạt cho Bên B.", "Bên B phải thanh toán tiền phạt cho Bên A."),
])
def test_d4_polarity_and_party_swaps(old, new):
    assert compare_clause(old, new)["review_priority"] in {"HIGH", "CRITICAL"}


def test_d4_format_only_remains_low():
    row = compare_clause("Bên B không chịu mọi chi phí.", "BÊN B KHÔNG CHỊU  mọi chi phí.")
    assert row["review_priority"] == "LOW"


def test_d4_symmetric_party_list_is_not_a_role_swap():
    row = compare_clause("Bên A và Bên B ký hợp đồng.", "Bên B và Bên A ký hợp đồng.")
    assert "PARTY_SWAP" not in row["warnings"]


@pytest.mark.parametrize(("old", "new", "amount", "currency"), [
    ("USD 5,000", "USD 50,000", "50000", "USD"),
    ("VND 5.000.000", "VND 50.000.000", "50000000", "VND"),
    ("$5,000", "$50,000", "50000", "USD"),
    ("5 triệu", "50 triệu", "50000000", None),
    ("5 tỷ", "50 tỷ", "50000000000", None),
    ("5 nghìn", "50 nghìn", "50000", None),
    ("năm triệu đồng", "năm mươi triệu đồng", "50000000", "VND"),
])
def test_d5_money_variants(old, new, amount, currency):
    row = compare_clause(f"Phí là {old}.", f"Phí là {new}.")
    assert row["review_priority"] in {"HIGH", "CRITICAL"}
    entity = next(entity for entity in row["new_entities"] if entity["signal_type"] == "MONEY")
    assert entity["raw_text"] == new
    assert entity["money_amount"] == amount
    assert entity["money_currency"] == currency


def test_d5_unmatched_number_near_amount_cue():
    row = compare_clause("Giá trị hợp đồng là 5.000.000.000.", "Giá trị hợp đồng là 50.000.000.000.")
    assert row["review_priority"] == "HIGH"
    assert "UNEXPLAINED_NUMBER_CHANGE" in row["warnings"]
    assert compare_clause("Có 02 bản hợp đồng.", "Có 20 bản hợp đồng.")["review_priority"] == "MEDIUM"


@pytest.mark.parametrize(("old", "new"), [
    ("Phụ lục 1", "Phụ lục 2"),
    ("Mục 4.2", "Mục 4.3"),
    ("Bảng 1", "Bảng 2"),
    ("Chương II", "Chương III"),
    ("Phần A", "Phần B"),
])
def test_d6_named_references(old, new):
    row = compare_clause(f"Thực hiện theo {old}.", f"Thực hiện theo {new}.")
    assert row["review_priority"] == "HIGH"
    assert "INTERNAL_CROSS_REFERENCE_RISK" in row["warnings"]
    assert row["entity_deltas"][0]["new_entity"]["cross_ref_target"] == new.upper()


def test_d6_reference_formatting_is_low():
    row = compare_clause("Áp dụng theo Phụ lục 1.", "Áp dụng theo PHỤ LỤC  1!")
    assert row["review_priority"] == "LOW"
    assert "INTERNAL_CROSS_REFERENCE_RISK" not in row["warnings"]


def test_d6_swapped_references_do_not_cancel_out():
    row = compare_clause(
        "Giá theo Phụ lục 1, tiến độ theo Phụ lục 2.",
        "Giá theo Phụ lục 2, tiến độ theo Phụ lục 1.",
    )
    assert row["review_priority"] == "HIGH"
    assert "INTERNAL_CROSS_REFERENCE_RISK" in row["warnings"]


@pytest.mark.parametrize(("old", "new"), [("Chương II", "Chương III"), ("Mục 2", "Mục 3"), ("Phần A", "Phần B")])
def test_d6_renumbered_heading_with_unchanged_reference(old, new):
    prefix = f"Điều 1. Chung\n1. Áp dụng theo {old}.\n"
    result = compare_structured_texts(prefix + f"{old}: Thanh toán", prefix + f"{new}: Thanh toán")
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert "CROSS_REFERENCE_TARGET_RENUMBERED" in row["review_reasons"]
    assert row["review_priority"] == "HIGH"


@pytest.mark.parametrize("renumbered", [True, False])
def test_d6_annex_swap_with_and_without_renumbering(renumbered):
    prefix = "Điều 1. Chung\n1. Áp dụng theo Phụ lục 1."
    price = "Giá\nNội dung về giá."
    delivery = "Giao hàng\nNội dung về giao hàng."
    before = f"{prefix}\nPhụ lục 1: {price}\nPhụ lục 2: {delivery}"
    first, second = (1, 2) if renumbered else (2, 1)
    after = f"{prefix}\nPhụ lục {first}: {delivery}\nPhụ lục {second}: {price}"
    result = compare_structured_texts(before, after)
    StructuredComparisonResponse.model_validate(result)
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert ("INTERNAL_CROSS_REFERENCE_RISK" in row["warnings"]) == renumbered
    assert row["review_priority"] == ("HIGH" if renumbered else "LOW")
    heading_rows = [row for row in result["alignments"] if row["node_type"] == "PARAGRAPH"]
    assert all(("CROSS_REFERENCE_TARGET_RENUMBERED" in row["review_reasons"]) == renumbered for row in heading_rows)
    if renumbered:
        assert all(row["review_priority"] in {"HIGH", "CRITICAL"} for row in heading_rows)


def test_d10_citation_and_contact_identifiers_are_not_durations():
    text = "Luật số 91/2015/QH13 ngày 24/11/2015, áp dụng sau 30 ngày."
    entities = extract_entities({"node_id": "n", "own_text": text})
    assert [entity["raw_text"] for entity in entities if entity["signal_type"] == "DURATION"] == ["30 ngày"]
    for old, new in [
        ("Mã số thuế 0101234567 ngày đăng ký", "Mã số thuế 0101234576 ngày đăng ký"),
        ("Điện thoại 0243 123 4567 ngày làm việc", "Điện thoại 0243 765 4321 ngày làm việc"),
    ]:
        assert "DATE_DURATION_CHANGE" not in compare_clause(old, new)["semantic_signals"]


def test_d10_trailing_punctuation_is_outside_money_span():
    text = "Phí là USD 5,000, chưa tính thuế."
    money = next(entity for entity in extract_entities({"node_id": "n", "own_text": text})
                 if entity["signal_type"] == "MONEY")
    assert text[money["char_start"]:money["char_end"]] == "USD 5,000"


@pytest.mark.parametrize(("text", "signal", "field", "value"), [
    ("Giá 100.000. đồng.", "MONEY", "money_amount", "100000"),
    ("chậm30 ngày", "DURATION", "duration_value", "30"),
])
def test_d10_existing_money_and_duration_boundaries_survive(text, signal, field, value):
    entity = next(entity for entity in extract_entities({"node_id": "n", "own_text": text})
                  if entity["signal_type"] == signal)
    assert entity[field] == value
