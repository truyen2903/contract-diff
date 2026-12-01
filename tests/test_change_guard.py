import unicodedata

import pytest

from app.core.jobs import compare_structured_texts
from app.engines import compact_alignment
from app.engines.change_guard import unexplained_changes
from app.engines.text_diff import diff_words
from app.schemas.alignment import StructuredComparisonResponse


NUMBER = "UNEXPLAINED_NUMBER_CHANGE"
NEGATION = "UNEXPLAINED_NEGATION_CHANGE"
GUARD_CODES = {NUMBER, NEGATION}
TEMPLATE = "Điều 1: Thực hiện hợp đồng\n1. Các bên thống nhất {} theo nội dung hợp đồng này."


def compare(old, new):
    result = compare_structured_texts(TEMPLATE.format(old), TEMPLATE.format(new))
    StructuredComparisonResponse.model_validate(result)
    return result, next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")


def guard(old, new, deltas=(), old_offset=0, new_offset=0, changes=None):
    if changes is None:
        changes = diff_words(old[old_offset:], new[new_offset:])
        for change in changes:
            for side, offset in (("old_span", old_offset), ("new_span", new_offset)):
                if change[side]:
                    change[side] = {key: value + offset for key, value in change[side].items()}
    return unexplained_changes(old, old_offset, new, new_offset, changes, deltas)


def delta(old=None, new=None, changed=True):
    return dict(old_entity=old, new_entity=new, is_value_changed=changed, pairing_status="PAIRED")


@pytest.mark.parametrize("old,new,code", [
    ("cam kết giao hàng", "không cam kết giao hàng", NEGATION),
    ("không cam kết giao hàng", "cam kết giao hàng", NEGATION),
    ("giao hàng tháng 3/2026", "giao hàng tháng 4/2026", NUMBER),
    ("thanh toán một trăm hai mươi ba triệu bốn trăm nghìn đồng",
     "thanh toán một trăm hai mươi ba triệu năm trăm nghìn đồng", NUMBER),
    ("thanh toán 123400000 USD (một trăm hai mươi ba triệu bốn trăm nghìn đô la)",
     "thanh toán 123400000 USD (một trăm hai mươi ba triệu năm trăm nghìn đô la)", NUMBER),
    ("mã lô 17 và mã kiện 29", "mã lô 29 và mã kiện 17", NUMBER),
    ("cam kết giao hàng", unicodedata.normalize("NFD", "không cam kết giao hàng"), NEGATION),
    ("A không được bán, B được thuê", "A được bán, B không được thuê", NEGATION),
    ("A không được bán, A được thuê", "A được bán, A không được thuê", NEGATION),
    ("hai liên", "bốn liên", NUMBER),
    ("một nửa", "toàn bộ", NUMBER),
] + [(f"giao {word} liên", "giao đủ liên", NUMBER) for word in
     "hai ba bốn sáu bảy tám chín mười mươi mốt lăm rưỡi nửa".split()])
def test_unexplained_body_change_requires_review_without_raising_priority(monkeypatch, old, new, code):
    result, row = compare(old, new)
    assert row["category"] in {"MODIFIED", "MOVED_AND_MODIFIED"}
    assert code in row["warnings"]
    assert code in row["review_reasons"]
    assert row["needs_review"] is True
    assert row["needs_review"] == bool(row["warnings"])
    if "3/2026" in old:
        assert not any(d["signal_type"] == "DATE_DURATION_CHANGE" for d in row["entity_deltas"])
    monkeypatch.setattr(compact_alignment, "unexplained_changes", lambda *args: [])
    _, without_guard = compare(old, new)
    assert row["review_priority"] == without_guard["review_priority"]
    assert row["semantic_signals"] == without_guard["semantic_signals"]
    assert result["priority_rules_version"] == "b3-priority-v2"


@pytest.mark.parametrize("old,new", [
    ("giao hàng tại kho", "giao hàng tại cảng"),
    ("cung cấp dịch vụ", "cung cấp dịch vụ tư vấn"),
    ("cung cấp dịch vụ", "cung cấp dịch vụ đầu tư"),
    ("cung cấp dịch vụ", "cung cấp dịch vụ theo tỷ lệ"),
    ("cung cấp dịch vụ", "cung cấp dịch vụ triệu tập"),
    ("thanh toán 100 USD", "thanh toán 200 USD"),
    ("thanh toán 100.000.000 đồng", "thanh toán 100.000.000 VND"),
    ("thanh toán 100 USD (một trăm đô la)", "thanh toán 200 USD (hai trăm đô la)"),
    ("không giao, nhận", "không giao; nhận"),
    ("không giao hàng tại kho chính vào buổi sáng", "không giao hàng tại kho chính vào buổi chiều"),
    ("gửi một thông báo", "gửi thông báo"),
    ("không giao 100 USD tại kho", "không giao 200 USD tại kho"),
    ("A không được bán", "A được quyền bán"),
])
def test_explained_or_plain_wording_change_has_no_guard_codes(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])


def test_renumbering_has_no_guard_codes():
    old = TEMPLATE.format("giao hàng tại kho")
    result = compare_structured_texts(old, old.replace("1.", "2."))
    assert any(row["category"] == "RENUMBERED" for row in result["alignments"])
    assert all(not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])
               for row in result["alignments"])


@pytest.mark.parametrize("reverse", [False, True])
def test_unpaired_rows_have_no_guard_codes(reverse):
    texts = ["Điều 1: Thực hiện hợp đồng", TEMPLATE.format("không giao mã lô 17")]
    result = compare_structured_texts(*reversed(texts)) if reverse else compare_structured_texts(*texts)
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert row["category"] == ("DELETED" if reverse else "ADDED")
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])


@pytest.mark.parametrize("old,new", [
    ("giao hàng trong 30 ngày", "giao hàng trong 90 ngày"),
    ("giao hàng đúng hạn", "giao hàng trong 90 ngày đúng hạn"),
    ("giao hàng trong 30 ngày đúng hạn", "giao hàng đúng hạn"),
    ("giao hàng ngày 15/03/2026", "giao hàng ngày 16/03/2026"),
])
def test_date_or_duration_value_change_requires_review(old, new):
    _, row = compare(old, new)
    assert row["review_priority"] == "HIGH"
    assert row["needs_review"] is True
    assert "DATE_OR_DURATION_CHANGE" in row["warnings"]
    assert "DATE_OR_DURATION_CHANGE" in row["review_reasons"]
    assert not GUARD_CODES.intersection(row["warnings"])


def test_priority_rules_schema_default():
    result, _ = compare("giao hàng tại kho", "giao hàng tại cảng")
    result.pop("priority_rules_version")
    assert StructuredComparisonResponse.model_validate(result).priority_rules_version == "b3-priority-v2"


@pytest.mark.parametrize("old,new,expected", [
    ("một bản", "hai bản", [NUMBER]),
    ("mốt ngày", "lăm ngày", [NUMBER]),
    ("ba mươi", "bốn mươi", [NUMBER]),
    ("một, hai", "ba, bốn", [NUMBER]),
    ("không", "chưa", [NEGATION]),
    ("không 17", "17 không", [NUMBER]),
    ("17 rồi không 29", "29 rồi chưa 17", [NUMBER, NEGATION]),
    ("đầu tư, tỷ lệ, triệu tập", "tư vấn", []),
    ("mã A17", "mã A29", [NUMBER]),
])
def test_ordered_sequences_and_number_word_boundaries(old, new, expected):
    assert guard(old, new) == expected


def test_masking_uses_original_offsets_skips_inherited_and_only_masks_following_spelled_text():
    old = "1. 100 USD (một trăm đô la) mã 17"
    new = "2. 200 USD (hai trăm đô la) mã 17"
    entities = [dict(signal_type="MONEY", char_start=3, char_end=10,
                     money_spelled_raw=spelled, evidence_scope="EXPLICIT")
                for spelled in (" (một trăm đô la)", " (hai trăm đô la)")]
    assert guard(old, new, [delta(*entities)], 3, 3) == []
    inherited = {**entities[0], "char_end": len(old), "evidence_scope": "INHERITED"}
    assert guard(old, old.replace("17", "29"), [delta(inherited)], 3, 3) == [NUMBER]
    # Equal words before the money entity must remain visible to the guard.
    before = "một trăm; 100 USD"
    entity = dict(signal_type="MONEY", char_start=10, char_end=len(before),
                  money_spelled_raw="một trăm", evidence_scope="EXPLICIT")
    assert guard(before, "100 USD", [delta(entity, {**entity, "char_start": 0, "char_end": 7})]) == [NUMBER]


def test_overlapping_delta_spans_and_nfd_are_masked_before_normalization():
    prefix = "1. 😀 " + unicodedata.normalize("NFD", "điều kiện ")
    old = prefix + unicodedata.normalize("NFD", "không 17") + " mã 29"
    new = prefix + "mã 31"
    start = len(prefix)
    end = old.index(" mã 29")
    entity = dict(signal_type="MODALITY", char_start=start, char_end=end)
    # A partial mask after an astral/NFD prefix leaves the trailing number visible.
    assert guard(old, new, [delta(entity), delta(entity)], 3, 3) == [NUMBER]
    assert guard(old, new, (), 3, 3) == [NUMBER, NEGATION]
    assert guard(old, old.replace("17", "19"), (), start, start) == [NUMBER]


@pytest.mark.parametrize("old,new,code", [
    # Finding 1: moving or attaching negations must not lose their evidence.
    ("Đợt 1 không thanh toán, Đợt 2 thanh toán", "Đợt 1 thanh toán, Đợt 2 không thanh toán", NEGATION),
    ("100 USD không được hoàn lại, 200 USD được hoàn lại", "100 USD được hoàn lại, 200 USD không được hoàn lại", NEGATION),
    ("Lô A1 không được giao, Lô B1 được giao", "Lô A1 được giao, Lô B1 không được giao", NEGATION),
    ("bên A không_được bán", "bên A được bán", NEGATION),
    ("bên A không10 lần giao hàng", "bên A 10 lần giao hàng", NEGATION),
    ("không 17", "17 không", NUMBER),
    # Finding 2: formatting cancellation must not hide swaps or modality words.
    ("Bên A giao trong 05 ngày, Bên B giao trong 30 ngày", "Bên A giao trong 30 ngày, Bên B giao trong 5 ngày", NUMBER),
    ("Bên A nộp 100.000.000 đồng, Bên B nộp 500.000.000 đồng", "Bên A nộp 500.000.000 VND, Bên B nộp 100.000.000 VND", NUMBER),
    ("Đợt 1 giao ngày 15/03/2026, Đợt 2 giao ngày 20/06/2026", "Đợt 1 giao ngày 20 tháng 6 năm 2026, Đợt 2 giao ngày 15 tháng 3 năm 2026", NUMBER),
    ("Phạt Bên A 0,5% và phạt Bên B 5,0%", "Phạt Bên A 5% và phạt Bên B 0.5%", NUMBER),
    ("Bên A không được chuyển nhượng hợp đồng", "Bên A được miễn chuyển nhượng hợp đồng", NEGATION),
    ("Bên A chưa phải thanh toán đợt cuối", "Bên A không phải thanh toán đợt cuối", NEGATION),
    ("Bên A không có quyền chấm dứt hợp đồng", "Bên A không có nghĩa vụ chấm dứt hợp đồng", NEGATION),
    ("Bên A không được tiết lộ thông tin", "Bên A không cần phải tiết lộ thông tin", NEGATION),
    # Finding 3: syntax and full-text number-word context.
    ("hệ số .5 của lô hàng", "hệ số 5 của lô hàng", NUMBER),
    ("hệ số ,5 của lô hàng", "hệ số 5 của lô hàng", NUMBER),
    ("biên độ chênh lệch +5 điểm", "biên độ chênh lệch -5 điểm", NUMBER),
    ("áp dụng mức -10 độ C", "áp dụng mức 10 độ C", NUMBER),
    ("giao hàng trong một đến mười ngày", "giao hàng trong năm đến mười ngày", NUMBER),
    ("giao hàng trong một hoặc hai đợt", "giao hàng trong năm hoặc hai đợt", NUMBER),
    ("giao hàng trong một hoặc hai đợt", "giao hàng trong hai đợt", NUMBER),
    ("thanh toán vào tháng thứ nhất của hợp đồng", "thanh toán vào tháng thứ năm của hợp đồng", NUMBER),
    ("thanh toán vào tháng thứ nhất của hợp đồng", "thanh toán vào tháng thứ tư của hợp đồng", NUMBER),
    ("giao hàng ở lần thứ nhất của dự án", "giao hàng ở lần thứ năm của dự án", NUMBER),
    ("mức phạt hàng triệu USD cho mỗi vi phạm", "mức phạt hàng tỷ USD cho mỗi vi phạm", NUMBER),
    ("phí dịch vụ là một USD cho mỗi lượt", "phí dịch vụ là năm USD cho mỗi lượt", NUMBER),
    ("mức chiết khấu một % tổng giá trị", "mức chiết khấu năm % tổng giá trị", NUMBER),
    ("cung cấp một bộ hồ sơ", "cung cấp năm bộ hồ sơ", NUMBER),
    ("lập thành một liên hóa đơn", "lập thành năm liên hóa đơn", NUMBER),
    ("chiết khấu ½ giá trị lô hàng", "chiết khấu ¼ giá trị lô hàng", NUMBER),
    ("diện tích kho là 50 m²", "diện tích kho là 50 m³", NUMBER),
    ("thanh toán trong quý I của hợp đồng", "thanh toán trong quý IV của hợp đồng", NUMBER),
    ("thời hạn một-ngày kể từ khi ký", "thời hạn năm-ngày kể từ khi ký", NUMBER),
    ("giao một_trăm kiện hàng", "giao hai_trăm kiện hàng", NUMBER),
    # Finding 5: identical clause context cannot cancel distinct opcodes.
    ("nếu Bên A vi phạm thì không bồi thường; nếu Bên B vi phạm thì bồi thường", "nếu Bên A vi phạm thì bồi thường; nếu Bên B vi phạm thì không bồi thường", NEGATION),
    ("Bên A xác nhận không được bán, Bên B xác nhận được bán", "Bên A xác nhận được bán, Bên B xác nhận không được bán", NEGATION),
    # Finding 6: these are numbers under the architect's explicit rules.
    ("hai bên cam kết bảo mật", "các bên cam kết bảo mật", NUMBER),
    ("chuyển nhượng cho bên thứ ba", "chuyển nhượng cho tổ chức khác", NUMBER),
    ("cuối năm đồng thời đối chiếu công nợ", "cuối kỳ đồng thời đối chiếu công nợ", NUMBER),
    ("bàn giao một phần mềm quản lý", "bàn giao phần mềm quản lý", NUMBER),
])
def test_review_regressions_end_to_end(old, new, code):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert code in row["warnings"]
    assert code in row["review_reasons"]
    assert row["needs_review"] is True


@pytest.mark.parametrize("old,new", [
    # Finding 4: spelled money remains explained across intervening punctuation.
    ("thanh toán 100 USD (bằng chữ: một trăm đô la)", "thanh toán 200 USD (bằng chữ: hai trăm đô la)"),
    ("không trả 100 USD, (một trăm đô) cho Bên B", "không trả 200 USD, (hai trăm đô) cho Bên B"),
    ("thanh toán 100 USD: bằng chữ một trăm", "thanh toán 200 USD: bằng chữ hai trăm"),
    ("thanh toán 100 USD - (một trăm đô)", "thanh toán 200 USD - (hai trăm đô)"),
    ("thanh toán 100 USD (VAT) (một trăm đô)", "thanh toán 200 USD (VAT) (hai trăm đô)"),
    ("giao trong 05 ngày", "giao trong 5 ngày"),
    # Finding 6: compounds are classified before selecting opcode tokens.
    ("kế hoạch đầu tư năm 2026", "kế hoạch kinh doanh năm 2026"),
    ("đầu tư phần mềm quản lý", "phát triển phần mềm quản lý"),
    ("đầu tư bản quyền sử dụng", "mua bản quyền sử dụng"),
    ("đầu tư đồng bộ hạ tầng", "xây dựng đồng bộ hạ tầng"),
    ("cung cấp vật tư phần cứng", "cung cấp thiết bị phần cứng"),
    ("doanh thu bán lẻ năm 2026", "doanh thu bán buôn năm 2026"),
    ("nguồn vốn tư bản trong nước", "nguồn vốn đầu tư trong nước"),
    ("thực hiện chín chắn", "thực hiện cẩn trọng"),
    ("đơn giá không bao gồm thuế VAT", "phí dịch vụ không bao gồm thuế VAT"),
    ("báo giá chưa bao gồm thuế VAT", "mức phí chưa bao gồm thuế VAT"),
    ("không tiết lộ tài liệu dự án", "không chia sẻ tài liệu dự án"),
    ("không được bán", "không được thuê"),
])
def test_review_quiet_cases_end_to_end(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])


def test_moved_and_modified_row_uses_local_changes():
    body = "1. Các bên thống nhất giao mã lô 17 theo nội dung hợp đồng này."
    old = "Điều 1: Thanh toán\n" + body + "\nĐiều 2: Vận chuyển"
    new = "Điều 1: Thanh toán\nĐiều 2: Vận chuyển\n" + body.replace("17", "29")
    result = compare_structured_texts(old, new)
    StructuredComparisonResponse.model_validate(result)
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert row["category"] == "MOVED_AND_MODIFIED"
    assert NUMBER in row["warnings"]
    assert NUMBER in row["review_reasons"]
    assert row["needs_review"] is True


@pytest.mark.parametrize("old,new,expected", [
    ("không_được", "được", [NEGATION]),
    ("không10", "10", [NEGATION]),
    ("chưa10", "không10", [NEGATION]),
    ("mã ①", "mã ②", [NUMBER]),
    ("m一", "m二", [NUMBER]),
    ("mức (−.5 điểm)", "mức (.5 điểm)", [NUMBER]),
    ("mức −5 điểm", "mức +5 điểm", [NUMBER]),
    ("lô A-5", "lô A5", []),
    ("quý i", "quý iv", []),
    ("mã I", "mã IV", []),
    ("tư vấn", "tư bản", []),
    ("năm đến sáu", "một đến sáu", [NUMBER]),
    ("một-hoặc-hai", "năm-hoặc-hai", [NUMBER]),
])
def test_direct_token_boundaries(old, new, expected):
    assert guard(old, new) == expected


@pytest.mark.parametrize("prefix", "quý đợt kỳ đoạn mức cấp hạng nhóm loại khu chương lục".split())
def test_uppercase_roman_context_is_classified_outside_changed_span(prefix):
    assert guard(f"{prefix} I", f"{prefix} IV") == [NUMBER]


@pytest.mark.parametrize("unit", "ngày tháng năm tuần giờ phút đồng lần bản phần quý đợt kỳ USD VND VNĐ EUR % bộ liên tấn kiện".split())
def test_number_word_unit_context_outside_changed_span(unit):
    assert guard(f"một {unit}", f"năm {unit}") == [NUMBER]


def test_nfd_tokens_preserve_own_text_offsets_and_normalize_individually():
    prefix = "9. 😀 " + unicodedata.normalize("NFD", "điều kiện ")
    old = prefix + unicodedata.normalize("NFD", "không_được giao một_ngày")
    new = prefix + "không_được giao một_ngày"
    assert guard(old, new, old_offset=len(prefix), new_offset=len(prefix)) == []
    new = prefix + "được giao năm_ngày"
    assert guard(old, new, old_offset=len(prefix), new_offset=len(prefix)) == [NUMBER, NEGATION]


@pytest.mark.parametrize("start,end", [(-1, 4), (4, 2), (0, 100), (2, 2), (100, 101)])
def test_invalid_entity_spans_are_ignored(start, end):
    entity = dict(signal_type="MONEY", char_start=start, char_end=end, money_spelled_raw="17")
    assert guard("mã 17", "mã 29", [delta(entity, entity)]) == [NUMBER]


def test_opcode_comparisons_do_not_cancel_and_ignore_unchanged_numbers():
    old, new = "17 giữ 29", "29 giữ 17"
    changes = [dict(old_span=dict(start=0, end=2), new_span=dict(start=0, end=2)),
               dict(old_span=dict(start=6, end=8), new_span=dict(start=6, end=8))]
    assert guard(old, new, changes=changes) == [NUMBER]
    # No opcode evidence means no warning, even if complete bodies differ.
    assert guard(old, new, changes=[]) == []


def test_negation_signature_uses_following_word_without_left_or_second_word_context():
    changes = [dict(old_span=dict(start=0, end=5), new_span=dict(start=0, end=5))]
    assert guard("không giao hàng", "không giao xe", changes=changes) == []
    assert guard("không giao hàng", "không nhận hàng", changes=changes) == [NEGATION]


@pytest.mark.parametrize("tail", [
    "được", "phải", "cần", "cần phải", "có quyền", "có nghĩa vụ",
    "được phép", "được quyền", "chịu trách nhiệm", "bắt buộc",
])
def test_modal_phrase_includes_every_tail_token_and_excludes_predicate(tail):
    text = f"không {tail} bán"
    start = 0
    for word in f"không {tail}".split():
        changes = [dict(old_span=dict(start=start, end=start + len(word)), new_span=None)]
        assert guard(text, text, changes=changes) == [NEGATION]
        start += len(word) + 1
    assert guard(text, text.replace("bán", "thuê")) == []


@pytest.mark.parametrize("old,new,expected", [
    ("không có quyền", "không có nghĩa vụ", [NEGATION]),
    ("không được", "không cần phải", [NEGATION]),
    ("không cần", "không cần phải", [NEGATION]),
    ("không được", "không được phép", [NEGATION]),
    ("không được phép", "không được quyền", [NEGATION]),
    ("không được bán", "không được thuê", []),
    ("đơn giá không bao gồm", "phí dịch vụ không bao gồm", []),
    ("không tiết lộ", "không chia sẻ", []),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_modal_phrase_changes_and_quiet_predicate_edits(old, new, expected, reverse):
    if reverse:
        old, new = new, old
    assert guard(old, new) == expected


def test_modal_phrase_is_counted_once_per_opcode_and_keeps_repeated_occurrences():
    old, new = "không có quyền bán; không có quyền thuê", "không có quyền bán"
    changes = [dict(old_span=dict(start=0, end=len(old)), new_span=dict(start=0, end=len(new)))]
    assert guard(old, new, changes=changes) == [NEGATION]
    assert guard(new, new, changes=[dict(old_span=dict(start=0, end=len(new)),
                                       new_span=dict(start=0, end=len(new)))]) == []


def test_modal_phrase_tail_uses_original_nfd_offsets_and_entity_masking():
    prefix = "9. 😀 " + unicodedata.normalize("NFD", "điều kiện ")
    old = prefix + unicodedata.normalize("NFD", "KHÔNG CÓ QUYỀN bán")
    new = prefix + "không có nghĩa vụ bán"
    assert guard(old, new, old_offset=len(prefix), new_offset=len(prefix)) == [NEGATION]
    entities = [dict(signal_type="MODALITY", char_start=len(prefix), char_end=len(text))
                for text in (old, new)]
    assert guard(old, new, [delta(*entities)], len(prefix), len(prefix)) == []


def test_formatting_pairs_only_mask_entities_intersecting_the_same_opcode():
    old, new = "05 ngày giữ 30 ngày", "30 ngày giữ 5 ngày"
    old_entity = dict(signal_type="DURATION", char_start=0, char_end=7)
    new_entity = dict(signal_type="DURATION", char_start=12, char_end=len(new))
    assert guard(old, new, [delta(old_entity, new_entity, changed=False)]) == [NUMBER]
    assert guard("05 ngày", "5 ngày", [delta(old_entity, {**new_entity, "char_start": 0, "char_end": 6}, changed=False)]) == []
    modality = dict(signal_type="MODALITY", char_start=0, char_end=5)
    assert guard("không", "chưa", [delta(modality, {**modality, "char_end": 4}, changed=False)]) == [NEGATION]
    assert guard("không", "chưa", [delta(modality, {**modality, "char_end": 4})]) == []


def test_money_spelled_search_is_bounded_and_does_not_mask_distant_text():
    class BoundedText(str):
        def find(self, sub, start=0, end=None):
            assert end - start <= 48
            return super().find(sub, start, end)

    old = BoundedText("100 USD" + " " * 25 + "một trăm")
    new = BoundedText("200 USD" + " " * 25 + "hai trăm")
    entity = dict(signal_type="MONEY", char_start=0, char_end=7)
    assert guard(old, new, [delta({**entity, "money_spelled_raw": "một trăm"},
                                 {**entity, "money_spelled_raw": "hai trăm"})]) == [NUMBER]
    oversized = {**entity, "money_spelled_raw": " " * 100_000 + "một trăm"}
    assert guard(old, new, [delta(oversized, entity)] * 1000) == [NUMBER]


def test_formatting_entity_lookup_does_not_rescan_opcodes_per_entity():
    class CountedChanges(list):
        visits = 0

        def __iter__(self):
            for change in super().__iter__():
                self.visits += 1
                yield change

    count = 500
    old, new = "05 ngày giữ " * count, "5 ngày giữ " * count
    changes = CountedChanges()
    deltas = []
    for index in range(count):
        left, right = index * 12, index * 11
        changes.append(dict(old_span=dict(start=left, end=left + 2),
                            new_span=dict(start=right, end=right + 1)))
        deltas.append(delta(dict(signal_type="DURATION", char_start=left, char_end=left + 7),
                            dict(signal_type="DURATION", char_start=right, char_end=right + 6), changed=False))
    assert guard(old, new, deltas, changes=changes) == []
    assert changes.visits == 4 * count


@pytest.mark.parametrize("old,new", [
    ("Bên A trả lời không. Cần báo cáo kết quả", "Bên A trả lời không cần báo cáo kết quả"),
    ("Bên A trả lời không. Bắt buộc báo cáo kết quả", "Bên A trả lời không bắt buộc báo cáo kết quả"),
    ("Bên A nói không, cần báo cáo kết quả", "Bên A nói không cần báo cáo kết quả"),
    ("Bên A trả lời không. Giao hàng tại kho", "Bên A trả lời không giao hàng tại kho"),
    ("Nếu không, Bên A giao hàng", "Nếu không Bên A giao hàng"),
    ("Bên A không thể bán", "Bên A không nên bán"),
])
def test_negation_across_punctuation_and_modal_boundaries_flags(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NEGATION in row["warnings"]
    assert NEGATION in row["review_reasons"]
    assert row["needs_review"] is True


@pytest.mark.parametrize("old,new", [
    ("Bên A trả lời không. Cần kiểm tra hồ sơ", "Bên A trả lời không. Xem kiểm tra hồ sơ"),
    ("Bên A nói không, được tặng quà", "Bên A nói không, nhận tặng quà"),
    ("Bên A không thể bán", "Bên A không thể thuê"),
    ("Bên A không nên bán", "Bên A không nên thuê"),
])
def test_punctuation_breaks_modal_phrase_and_avoids_false_alarm(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])


@pytest.mark.parametrize("old,new", [
    ("Hiệu lực ngày 05/03/2026.5 tại kho", "Hiệu lực ngày 5/3/2026.9 tại kho"),
    ("Hiệu lực ngày 05/03/2026,5 tại kho", "Hiệu lực ngày 5/3/2026,9 tại kho"),
    ("Mức +05/03/2026 tại kho", "Mức -5/3/2026 tại kho"),
    ("Mức phạt:-5 điểm", "Mức phạt:+5 điểm"),
    ("Hệ số=-5", "Hệ số=+5"),
    ("Giá một VNÐ", "Giá năm VNÐ"),
])
def test_partial_entity_overlap_and_unary_delimiters_flag_end_to_end(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NUMBER in row["warnings"]
    assert NUMBER in row["review_reasons"]
    assert row["needs_review"] is True


def test_partial_entity_masking_never_hides_unmasked_token_characters():
    changes = [dict(old_span=dict(start=0, end=5), new_span=dict(start=0, end=5))]
    partial = dict(signal_type="MONEY", char_start=1, char_end=4, evidence_scope="EXPLICIT")
    assert guard("+1005", "-1009", [delta(partial, partial, changed=False)], changes=changes) == [NUMBER]
    assert guard("100.5", "200.9", [delta(partial, partial, changed=True)], changes=changes) == [NUMBER]
    full = dict(signal_type="MONEY", char_start=0, char_end=5, evidence_scope="EXPLICIT")
    assert guard("100.5", "200.9", [delta(full, full, changed=True)], changes=changes) == []


def test_partial_opcode_intersection_and_out_of_bounds_opcode_spans():
    assert guard("-5", "+5", changes=[dict(old_span=dict(start=0, end=1), new_span=dict(start=0, end=1))]) == [NUMBER]
    assert guard("100.50", "100.90", changes=[dict(old_span=dict(start=4, end=6), new_span=dict(start=4, end=6))]) == [NUMBER]
    assert guard("không", "chưa", changes=[dict(old_span=dict(start=0, end=3), new_span=dict(start=0, end=2))]) == [NEGATION]
    assert guard("100.50", "200.90", changes=[
        dict(old_span=dict(start=0, end=3), new_span=dict(start=0, end=3)),
        dict(old_span=dict(start=4, end=6), new_span=dict(start=4, end=6)),
    ]) == [NUMBER]
    assert guard("mã 17", "mã 29", changes=[dict(old_span=dict(start=-5, end=99), new_span=dict(start=-5, end=99))]) == [NUMBER]
    assert guard("mã 17", "mã 29", changes=[dict(old_span=dict(start=4, end=2), new_span=dict(start=4, end=2))]) == []


@pytest.mark.parametrize("old,new", [
    # A-B1: real negations adjacent to compound-like syllables must never be erased.
    ("khách hàng không được hủy đơn", "khách hàng không phải hủy đơn"),
    ("khách hàng không thanh toán phí", "khách hàng thanh toán phí"),
    ("ngân hàng không bảo lãnh", "ngân hàng bảo lãnh"),
    ("bên mua nhận hàng không đúng chất lượng", "bên mua nhận hàng đúng chất lượng"),
    ("bên bán giao hàng không chậm trễ", "bên bán giao hàng chậm trễ"),
    ("bên mua trả lại hàng không đạt", "bên mua trả lại hàng đạt"),
    ("vận chuyển hàng không bảo hiểm", "vận chuyển hàng bảo hiểm"),
    ("vận chuyển hàng không được bảo hiểm", "vận chuyển hàng không phải bảo hiểm"),
    ("cảng hàng không được phép mở rộng", "cảng hàng không phải mở rộng"),
    ("bên B không gian lận khi giao nhận", "bên B gian lận khi giao nhận"),
    ("bên B không gian dối trong hồ sơ", "bên B gian dối trong hồ sơ"),
    ("bên B không gian trá khi kê khai", "bên B gian trá khi kê khai"),
    ("nhân viên rửa chân không sạch", "nhân viên rửa chân sạch"),
    (unicodedata.normalize("NFD", "khách hàng không thanh toán phí"), "khách hàng thanh toán phí"),
    # A-N4: inserted/deleted scope modifier right after negation or modal tail.
    ("không bán cổ phần", "không chỉ bán cổ phần"),
    ("không bán cổ phần", "không nhất thiết bán cổ phần"),
    ("không bán cổ phần", "không bao giờ bán cổ phần"),
    ("không có quyền chấm dứt hợp đồng", "không có quyền đơn phương chấm dứt hợp đồng"),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_h3a6_negation_compound_boundaries_and_scope_modifiers_flag(old, new, reverse):
    if reverse:
        old, new = new, old
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NEGATION in row["warnings"]
    assert NEGATION in row["review_reasons"]
    assert row["needs_review"] is True


@pytest.mark.parametrize("old,new", [
    ("vận chuyển bằng đường hàng không tại kho", "vận chuyển bằng đường hàng không tại cảng"),
    ("bên A không bán tại kho chính", "bên A không bán hàng tại kho chính"),
    ("một bên có thể thông báo", "mỗi bên có thể thông báo"),
    ("có một tỷ lệ nhỏ", "có tỷ lệ nhỏ"),
    ("áp dụng theo tỷ lệ", "áp dụng theo triệu tập"),
    ("triệu tập cuộc họp", "tổ chức cuộc họp"),
    ("mục A – 5 ngày làm việc", "mục A: 5 ngày làm việc"),
    # H6-4: spaced range/list ASCII hyphen behaves symmetrically with en-dash.
    ("từ 5 - 10 bộ", "từ 5 – 10 bộ"),
    ("hạng mục - 5 bộ", "hạng mục – 5 bộ"),
    ("hạng mục - 5 bộ", "hạng mục: 5 bộ"),
])
def test_h3a6_quiet_contextual_compounds_and_non_numeric_homonyms(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])


@pytest.mark.parametrize("old,new", [
    # DEC-SAFE-20261201: the 6 explicitly authorized nominal-compound edits now conservatively
    # flag UNEXPLAINED_NEGATION_CHANGE (needs_review=True) without raising review_priority.
    ("vận chuyển bằng đường hàng không", "vận chuyển bằng đường biển"),
    ("bàn giao không gian làm việc", "bàn giao mặt bằng làm việc"),
    ("bảo trì hệ thống điều hòa không khí", "bảo trì hệ thống làm mát văn phòng"),
    ("đóng gói chân không toàn bộ lô hàng", "đóng gói tiêu chuẩn toàn bộ lô hàng"),
    ("gửi bằng hãng hàng không quốc gia", "gửi bằng tàu biển quốc gia"),
    ("sử dụng túi chân không để bảo quản", "sử dụng túi nhựa để bảo quản"),
])
def test_dec_safe_20261201_ambiguous_khong_compounds_conservatively_require_review(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NEGATION in row["warnings"]
    assert NEGATION in row["review_reasons"]
    assert row["needs_review"] is True
    assert row["review_priority"] == "MEDIUM"
    assert row["semantic_signals"] == ["TEXT_EDIT"]


@pytest.mark.parametrize("old,new,code", [
    # H6-1: previously bypassed Vietnamese negation flips must ALL flag in both directions.
    ("bên vận tải bảo đảm trên đường hàng không bị hư hỏng", "bên vận tải bảo đảm trên đường hàng bị hư hỏng", NEGATION),
    ("khi về đến cảng hàng không hư hỏng", "khi về đến cảng hàng hư hỏng", NEGATION),
    ("đối với ngành hàng không áp dụng chiết khấu", "đối với ngành hàng áp dụng chiết khấu", NEGATION),
    ("bên B không gian làm giả hồ sơ", "bên B gian làm giả hồ sơ", NEGATION),
    ("cước hàng không bao gồm phí bốc xếp", "cước hàng bao gồm phí bốc xếp", NEGATION),
    (unicodedata.normalize("NFD", "ngành hàng không áp dụng chiết khấu"), "ngành hàng áp dụng chiết khấu", NEGATION),
    # H6-2: numeric scale words preceded by digits or standalone numbers must NEVER be silenced.
    ("giao hai triệu tập tài liệu", "giao hai tập tài liệu", NUMBER),
    ("nộp hai tỷ lệ phí", "nộp hai lệ phí", NUMBER),
    ("giao 5 triệu tập tài liệu", "giao 5 tập tài liệu", NUMBER),
    ("nộp 5 tỷ lệ phí", "nộp 5 lệ phí", NUMBER),
    # H6-3: NBSP after sign, extra delimiters, unicode numeric sign, accounting negatives.
    ("hệ số -\u00a05 điểm", "hệ số +\u00a05 điểm", NUMBER),
    ("mức ~-5 điểm", "mức ~+5 điểm", NUMBER),
    ("giá trị |-5| điểm", "giá trị |+5| điểm", NUMBER),
    ("hệ số -½ đơn vị", "hệ số +½ đơn vị", NUMBER),
    ("chênh lệch ( 5.000 ) điểm", "chênh lệch 5.000 điểm", NUMBER),
    ("biên độ (5%) tổng giá trị", "biên độ 5% tổng giá trị", NUMBER),
    ("Số dư (5 triệu đồng)", "Số dư 5 triệu VND", NUMBER),
    ("mức là - 5 điểm", "mức là + 5 điểm", NUMBER),
    # H6-5: scope modifiers in replace opcodes and immediately before negation.
    ("không bán cổ phần", "không chỉ chuyển nhượng cổ phần", NEGATION),
    ("không bán cổ phần", "không chỉ cầm cố phần", NEGATION),
    ("không được bán cổ phần", "chỉ không được bán cổ phần", NEGATION),
    # H6-9 / Invariant S7: order-invariant safety warning on reordered numeric phrase.
    ("bên mua trả phí 5 lần", "bên mua trả 5 phí lần", NUMBER),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_h3a7_root_cause_redesign_counterexamples(old, new, code, reverse):
    if reverse:
        old, new = new, old
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert code in row["warnings"]
    assert code in row["review_reasons"]
    assert row["needs_review"] is True


@pytest.mark.parametrize("old,new", [
    # A-N1: Unicode minus variants, spaced signs, extended delimiters, accounting negatives.
    ("hệ số –5 điểm", "hệ số 5 điểm"),
    ("hệ số −5 điểm", "hệ số 5 điểm"),
    ("hệ số - 5 điểm", "hệ số + 5 điểm"),
    ("mức ≥-5 điểm", "mức ≥+5 điểm"),
    ("mức “-5” điểm", "mức “+5” điểm"),
    ("tỷ lệ 1/-5 đơn vị", "tỷ lệ 1/+5 đơn vị"),
    ("sai số ±5 điểm", "sai số 5 điểm"),
    ("chênh lệch (5.000) điểm", "chênh lệch 5.000 điểm"),
    # A-N2: contrasting ambiguous number words in same opcode.
    ("giao năm hồ sơ", "giao một hồ sơ"),
    ("giao một hồ sơ", "giao năm hồ sơ"),
    ("nộp thứ tư bản gốc", "nộp thứ năm bản gốc"),
])
def test_h3a6_sign_variants_and_contrasting_number_words_flag(old, new):
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NUMBER in row["warnings"]
    assert NUMBER in row["review_reasons"]
    assert row["needs_review"] is True


def test_h3a6_blank_line_with_spaces_breaks_modal_phrase():
    assert guard("không\n \nđược bán", "không\n \nnhận bán") == []
    assert guard("không\nđược bán", "không\nnhận bán") == [NEGATION]
    assert guard(
        "không\n \ncần bán",
        "không cần bán",
        changes=[dict(old_span=dict(start=0, end=11), new_span=dict(start=0, end=9))],
    ) == [NEGATION]


def test_h3a6_aviation_modal_and_mirrored_opcode_symmetry():
    assert guard("vận chuyển hàng không được bảo hiểm", "vận chuyển hàng được bảo hiểm") == [NEGATION]
    _, row = compare("vận chuyển hàng không được bảo hiểm", "vận chuyển hàng được bảo hiểm")
    assert row["needs_review"] is True
    assert row["warnings"]
    old, new = "giao năm hồ sơ và không chỉ bán (5.000)", "giao một hồ sơ và không bán 5.000"
    forward = diff_words(old, new)
    mirrored = [dict(old_span=change["new_span"], new_span=change["old_span"]) for change in forward]
    assert unexplained_changes(old, 0, new, 0, forward, ()) == unexplained_changes(new, 0, old, 0, mirrored, ())


@pytest.mark.parametrize("old,new", [
    # H7-B1: contextual numeric compounds must never silence quantity/scale deletion.
    ("giao năm triệu tập hồ sơ", "giao năm tập hồ sơ"),
    ("giao một triệu tập hồ sơ", "giao một tập hồ sơ"),
    ("giao một trăm tư bản sao", "giao một trăm bản sao"),
    ("giao một nghìn tư bản sao", "giao một nghìn bản sao"),
    ("nộp năm tỷ lệ phí", "nộp năm lệ phí"),
    ("nộp một tỷ lệ phí", "nộp một lệ phí"),
    ("giao một trăm chín chắn cửa", "giao một trăm chắn cửa"),
    ("giao một trăm tư vấn đề", "giao một trăm vấn đề"),
    # H7-B2: ordinary accounting-negative forms (space/NBSP grouping, multi-word scale/currency).
    ("số dư (25 000) điểm", "số dư 25 000 điểm"),
    ("số dư (25\u00a0000) điểm", "số dư 25\u00a0000 điểm"),
    ("số dư (5 nghìn tỷ đồng)", "số dư 5 nghìn tỷ đồng"),
    ("số dư (5 triệu đô la)", "số dư 5 triệu đô la"),
    ("số dư ($5,000)", "số dư $5,000"),
    ("số dư (USD 5.000)", "số dư USD 5.000"),
    ("số dư (7 triệu đồng)", "số dư 7 triệu VND"),
])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("variant", ["nfc", "nfd", "astral_nfd"])
def test_h3a8_numeric_compounds_and_accounting_negatives_flag(monkeypatch, old, new, reverse, variant):
    if reverse:
        old, new = new, old
    if variant == "nfd":
        old = unicodedata.normalize("NFD", old)
        new = unicodedata.normalize("NFD", new)
    elif variant == "astral_nfd":
        old = "📄 " + unicodedata.normalize("NFD", old)
        new = "📄 " + unicodedata.normalize("NFD", new)
    assert NUMBER in guard(old, new)
    res, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert NUMBER in row["warnings"]
    assert NUMBER in row["review_reasons"]
    assert row["needs_review"] is True
    assert res["priority_rules_version"] == "b3-priority-v2"
    monkeypatch.setattr(compact_alignment, "unexplained_changes", lambda *args: [])
    _, without_guard = compare(old, new)
    assert row["review_priority"] == without_guard["review_priority"]
    assert row["semantic_signals"] == without_guard["semantic_signals"]


@pytest.mark.parametrize("old,new,inner_old,inner_new", [
    ("số dư (25 000) điểm", "số dư 25 000 điểm", "25 000", "25 000"),
    ("số dư (25\u00a0000) điểm", "số dư 25\u00a0000 điểm", "25\u00a0000", "25\u00a0000"),
    ("số dư (5 nghìn tỷ đồng)", "số dư 5 nghìn tỷ đồng", "5 nghìn tỷ đồng", "5 nghìn tỷ đồng"),
    ("số dư (5 triệu đô la)", "số dư 5 triệu đô la", "5 triệu đô la", "5 triệu đô la"),
    ("số dư (7 triệu đồng)", "số dư 7 triệu VND", "7 triệu đồng", "7 triệu VND"),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_h3a8_accounting_parens_cannot_be_masked_by_interior_formatting_entity(old, new, inner_old, inner_new, reverse):
    if reverse:
        old, new = new, old
        inner_old, inner_new = inner_new, inner_old
    old_start = old.index(inner_old)
    new_start = new.index(inner_new)
    e_old = dict(signal_type="MONEY", char_start=old_start, char_end=old_start + len(inner_old), evidence_scope="EXPLICIT")
    e_new = dict(signal_type="MONEY", char_start=new_start, char_end=new_start + len(inner_new), evidence_scope="EXPLICIT")
    # Even under a single coarse opcode with a FORMATTING_ONLY entity covering the full interior,
    # the unmasked '(' and ')' accounting markers MUST still fire UNEXPLAINED_NUMBER_CHANGE.
    coarse = [dict(old_span=dict(start=0, end=len(old)), new_span=dict(start=0, end=len(new)))]
    assert guard(old, new, [delta(e_old, e_new, changed=False)], changes=coarse) == [NUMBER]
    assert guard(old, new, [delta(e_old, e_new, changed=False)]) == [NUMBER]


@pytest.mark.parametrize("old,new", [
    # H7-N1: currency alias inside UNCHANGED accounting parentheses stays quiet.
    ("số dư là (7 triệu đồng)", "số dư là (7 triệu VND)"),
    ("số dư là (7 triệu đồng)", "số dư là (7.000.000 đồng)"),
    ("số dư là ( 7 triệu đồng )", "số dư là ( 7 triệu VND )"),
    # Preserved benign controls for H7-B1 & H7-B2.
    ("quy trình ghi nhận một tỷ lệ nhỏ", "quy trình ghi nhận một phần nhỏ"),
    ("triệu tập cuộc họp ban đầu", "tổ chức cuộc họp ban đầu"),
    ("kế hoạch đầu tư năm 2026", "kế hoạch xây dựng năm 2026"),
    ("cung cấp vật tư dự án", "cung cấp thiết bị dự án"),
    ("dịch vụ tư vấn pháp lý", "dịch vụ quản trị pháp lý"),
    ("thực hiện chín chắn công việc", "thực hiện cẩn trọng công việc"),
    ("áp dụng (xem Điều 5) tại kho", "áp dụng xem Điều 5 tại kho"),
    ("gửi (bản chính) tại kho", "gửi bản chính tại kho"),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_h3a8_quiet_accounting_alias_and_benign_controls(old, new, reverse):
    if reverse:
        old, new = new, old
    _, row = compare(old, new)
    assert row["category"] == "MODIFIED"
    assert not GUARD_CODES.intersection(row["warnings"] + row["review_reasons"])
    assert row["needs_review"] is False
