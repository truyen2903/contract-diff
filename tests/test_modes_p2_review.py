import pytest

from app.core.jobs import compare_structured_texts
from app.engines.entity_extractor import extract_entities
from tests.test_modes_p2 import compare_clause


@pytest.mark.parametrize(("identifier", "before", "after", "kind"), [
    ("MST: 0101234567", "30 ngày", "60 ngày", "DURATION"),
    ("Điện thoại: 0912345678", "15/03/2024", "15/03/2026", "DATE"),
    ("Hotline: 1900 6868", "60 ngày", "100 ngày", "DURATION"),
    ("Tel: 028 3822 1234", "5 ngày", "10 ngày", "DURATION"),
    ("Tel: 0912 345 678", "300 ngày", "600 ngày", "DURATION"),
    ("Tel: 090.123.4567", "31-12-2025", "31-12-2026", "DATE"),
    ("MST: 0101234567-001", "300 ngày", "600 ngày", "DURATION"),
])
def test_contact_identifiers_leave_following_entities_visible(identifier, before, after, kind):
    row = compare_clause(f"{identifier} {before}.", f"{identifier} {after}.")
    assert row["review_priority"] == "HIGH"
    assert [e["raw_text"] for e in row["old_entities"] if e["signal_type"] == kind] == [before]
    assert [e["raw_text"] for e in row["new_entities"] if e["signal_type"] == kind] == [after]
    assert "DATE_OR_DURATION_CHANGE" in row["warnings"]


def test_contact_identifier_is_not_the_start_of_a_duration_range():
    prefix = "Điện thoại 0912345678 - "
    row = compare_clause(prefix + "30 ngày kể từ ngày ký", prefix + "60 ngày kể từ ngày ký")
    assert row["review_priority"] == "HIGH"
    assert [e["raw_text"] for e in row["old_entities"]] == ["30 ngày"]
    assert [e["raw_text"] for e in row["new_entities"]] == ["60 ngày"]


@pytest.mark.parametrize(("before", "after"), [
    ("Hợp đồng số 05/2024/HĐ-ABC.", "Hợp đồng số 06/2024/HĐ-ABC."),
    ("Điện thoại: 0912345678.", "Điện thoại: 0912 345 678."),
    ("Khoảng 20 nghìn người.", "Khoảng 30 nghìn người."),
    ("Phí đã trả. Mã số 05.", "Phí đã trả. Mã số 06."),
    ("Phí đã trả\nMã số 05.", "Phí đã trả\nMã số 06."),
    ("Giá\nKhoảng 20 nghìn người.", "Giá\nKhoảng 30 nghìn người."),
])
def test_amount_cues_do_not_cross_heading_or_sentence_boundaries(before, after):
    prefix = "Điều 1. Giá\n"
    result = compare_structured_texts(prefix + before, prefix + after)
    row = next(row for row in result["alignments"] if row["category"] == "MODIFIED")
    assert row["review_priority"] == "MEDIUM"
    assert "UNEXPLAINED_AMOUNT_CHANGE" not in row["warnings"]
    assert "MONEY_CHANGE" not in row["semantic_signals"]


def test_unreferenced_annex_renumbering_stays_medium():
    before = "Điều 1. Chung\nPhụ lục 1: Thanh toán\nNội dung về giá."
    after = "Điều 1. Chung\nPhụ lục 2: Thanh toán\nNội dung về giá."
    result = compare_structured_texts(before, after)
    row = next(row for row in result["alignments"] if row["node_type"] == "PARAGRAPH")
    assert row["review_priority"] == "MEDIUM"
    assert "CROSS_REFERENCE_TARGET_RENUMBERED" in row["review_reasons"]


@pytest.mark.parametrize(("before", "after"), [
    ("Phạt 100 đồng. Thưởng 200 đồng.", "Thưởng 200 đồng. Phạt 100 đồng."),
    ("Giai đoạn 1: 30%. Giai đoạn 2: 70%.", "Giai đoạn 2: 70%. Giai đoạn 1: 30%."),
    ("Phạt 100 đồng và thưởng 200 đồng.", "Thưởng 200 đồng và phạt 100 đồng."),
    ("Trả 5% trong 30 ngày, 10% trong 60 ngày.", "Trả 10% trong 60 ngày, 5% trong 30 ngày."),
])
def test_labeled_values_move_with_their_clauses(before, after):
    row = compare_clause(before, after)
    assert row["review_priority"] == "MEDIUM"
    assert row["word_changes"]
    assert all(delta["pairing_status"] != "ORDER_CHANGED" for delta in row["entity_deltas"])


@pytest.mark.parametrize(("before", "after"), [
    ("Phạt 100 đồng. Thưởng 200 đồng.", "Phạt 200 đồng. Thưởng 100 đồng."),
    ("Giai đoạn 1: 30%. Giai đoạn 2: 70%.", "Giai đoạn 1: 70%. Giai đoạn 2: 30%."),
    ("Bên A trả 100.000.000 đồng, Bên B trả 50.000.000 đồng.",
     "Bên A trả 50.000.000 đồng, Bên B trả 100.000.000 đồng."),
    ("Tối thiểu 5%, tối đa 10%.", "Tối thiểu 10%, tối đa 5%."),
    ("Bên A hưởng 60%, Bên B hưởng 40%.", "Bên A hưởng 40%, Bên B hưởng 60%."),
    ("Tối thiểu 5.000.000 đồng, tối đa 10.000.000 đồng.",
     "Tối thiểu 10.000.000 đồng, tối đa 5.000.000 đồng."),
    ("Trả 5% trong 30 ngày, 10% trong 60 ngày.", "Trả 10% trong 30 ngày, 5% trong 60 ngày."),
])
def test_labeled_value_swaps_are_critical(before, after):
    for old, new in ((before, after), (after, before)):
        row = compare_clause(old, new)
        assert row["review_priority"] == "CRITICAL"
        assert "UNEXPLAINED_NUMBER_CHANGE" in row["warnings"]
        assert [delta["pairing_status"] for delta in row["entity_deltas"]] == ["ORDER_CHANGED"] * 2


@pytest.mark.parametrize(("before", "after", "warning", "priority"), [
    ("Giá hàng không đổi.", "Giá hàng đổi.", "NEGATION_CHANGE", "HIGH"),
    ("Lô hàng không phải kiểm tra.", "Lô hàng phải kiểm tra.", "NEGATION_CHANGE", "CRITICAL"),
    ("Bên B chịu mọi chi phí.", "Bên B không chịu mọi chi phí.", "NEGATION_CHANGE", "HIGH"),
    ("Giá đã bao gồm thuế.", "Giá chưa bao gồm thuế.", "NEGATION_CHANGE", "HIGH"),
    ("Bên B có thể gia hạn.", "Bên B không thể gia hạn.", "NEGATION_CHANGE", "HIGH"),
    ("Bên B chẳng chịu mọi chi phí.", "Bên B chịu mọi chi phí.", "NEGATION_CHANGE", "HIGH"),
    ("Bên B chả chịu mọi chi phí.", "Bên B chịu mọi chi phí.", "NEGATION_CHANGE", "HIGH"),
    ("Bồi thường tối thiểu là 8%.", "Bồi thường tối đa là 8%.", "ANTONYM_CHANGE", "CRITICAL"),
    ("Phạt không quá 8%.", "Phạt không dưới 8%.", "ANTONYM_CHANGE", "CRITICAL"),
    ("Thanh toán trước khi giao hàng.", "Thanh toán sau khi giao hàng.", "ANTONYM_CHANGE", "HIGH"),
    ("Theo điều khoản bảo hiểm công trình, việc mua bảo hiểm là bắt buộc.",
     "Theo điều khoản bảo hiểm công trình, việc mua bảo hiểm là tùy chọn.", "ANTONYM_CHANGE", "HIGH"),
    ("Bên A phải thanh toán tiền phạt cho Bên B.",
     "Bên B phải thanh toán tiền phạt cho Bên A.", "PARTY_SWAP", "HIGH"),
])
def test_material_prose_edits_have_exact_priority(before, after, warning, priority):
    row = compare_clause(before, after)
    assert row["review_priority"] == priority
    assert warning in row["warnings"]


@pytest.mark.parametrize(("before", "after"), [
    ("Giá 5 triệu.", "Giá 50 triệu."),
    ("Phí là USD 5,000.", "Phí là USD 50,000."),
    ("Phí là VND 5.000.000.", "Phí là VND 50.000.000."),
    ("Phí là $5,000.", "Phí là $50,000."),
    ("Phí là 5 tỷ.", "Phí là 50 tỷ."),
    ("Phí là 5 nghìn.", "Phí là 50 nghìn."),
    ("Phí là năm triệu đồng.", "Phí là năm mươi triệu đồng."),
])
def test_supported_amount_edits_are_critical(before, after):
    row = compare_clause(before, after)
    assert row["review_priority"] == "CRITICAL"
    assert row["semantic_signals"] == ["MONEY_CHANGE"]


def test_long_spelled_parenthetical_is_carried_by_numeric_money():
    before = "Phí 50.000.000 đồng (bằng chữ: năm mươi triệu đồng)."
    after = before.replace("năm mươi", "sáu mươi")
    entities = extract_entities({"own_text": before})
    assert len(entities) == 1
    assert "năm mươi triệu đồng" in entities[0]["money_spelled_raw"]
    row = compare_clause(before, after)
    assert row["review_priority"] == "CRITICAL"
    assert len(row["entity_deltas"]) == 1


def test_new_entity_classes_do_not_spend_budget_in_distant_unchanged_clauses():
    def contract(amount):
        return "Điều 1. Chung\n" + "\n".join(
            f"{index}. Nội dung công việc {index}: Bên A phải thanh toán {amount if index == 1 else '5'} triệu. "
            "Phí là USD 5,000 theo Mục 3."
            for index in range(1, 12)
        )

    result = compare_structured_texts(contract("5"), contract("50"))
    assert result["semantic_stage"]["status"] == "COMPLETE"
    nodes = {node["node_id"]: node for node in result["new_document"]["nodes"]}
    clauses = {nodes[row["new_node_id"]]["number_label"]: row for row in result["alignments"]
               if row["node_type"] == "CLAUSE" and row["new_node_id"]}
    changed = next(row for row in clauses.values() if row["category"] == "MODIFIED")
    assert [e["raw_text"] for e in changed["new_entities"]] == ["phải", "50 triệu", "USD 5,000", "Mục 3"]
    distant = list(clauses.values())[-1]
    assert distant["category"] == "UNCHANGED"
    assert [e["raw_text"] for e in distant["new_entities"]] == ["phải"]
