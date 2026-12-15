"""OCR review rules: strict variant labelling (item 2a), heading keyword repair (item 6), ocr_source
(CONTRACT §4). No Tesseract needed."""

import pytest

from app.extractors.ocr_lite import service


# ── looks_like_misreading ────────────────────────────────────────────────

MEANING_CHANGES = [
    ("1,5%", "15%"), ("10,5", "105"), ("3/4", "34"), ("lãi suất 1,5%/năm", "lãi suất 15%/năm"),
    ("12:30", "1230"), ("10.000", "10,000"),
    ("thuê", "thuế"), ("cấm", "cầm"), ("trừ", "từ"), ("lãi", "lại"), ("không", "khống"),
    ("được", "đươc"), ("phải", "phai"), ("chưa", "chua"), ("phạt", "phát"), ("tăng", "tầng"),
    ("bán", "bàn"), ("năm", "nằm"), ("giảm", "giam"), ("trước", "trược"),
    ("tiền thuê nhà", "tiền thuế nhà"), ("Bên B bị cấm", "Bên B bị cầm"), ("Phí phạt", "Phí phát"),
    ("không được", "được"), ("phải trả", "trả"),
]


@pytest.mark.parametrize("removed, added", MEANING_CHANGES)
@pytest.mark.parametrize("uncertain", [False, True])
def test_meaning_changing_differences_are_never_variants(removed, added, uncertain):
    assert service.looks_like_misreading(removed, added, uncertain) is False
    assert service.looks_like_misreading(added, removed, uncertain) is False


@pytest.mark.parametrize("removed, added", [
    ("1,75%.", "1,75%,"), ("Điều 5.", "Điều 5,"), ("HỢP ĐỒNG", "hợp đồng"), ("", "|"), ("_", "—"),
    ("15.000.000 đồng.", "15.000.000 đồng"),
])
def test_case_and_punctuation_only_differences_are_variants(removed, added):
    assert service.looks_like_misreading(removed, added) is True


@pytest.mark.parametrize("removed, added", [("giãy", "giấy"), ("hợp", "họp"), ("phận", "ph tận"), ("nhận", "nhập")])
def test_accent_or_one_letter_differences_need_an_uncertain_line(removed, added):
    assert service.looks_like_misreading(removed, added, uncertain=False) is False
    assert service.looks_like_misreading(removed, added, uncertain=True) is True


def test_deny_list_documents_every_owner_pair():
    for pair in (("thuê", "thuế"), ("cấm", "cầm"), ("trừ", "từ"), ("lãi", "lại"), ("không", "khống"),
                 ("phạt", "phát"), ("tăng", "tầng"), ("bán", "bàn"), ("năm", "nằm")):
        assert set(pair) <= service.DENY_WORDS
    assert {"được", "phải", "chưa"} <= service.DENY_WORDS


# ── heading keyword repair ───────────────────────────────────────────────

@pytest.mark.parametrize("raw, fixed", [
    ("ĐIỀỂU 1. PHẠM VI", "ĐIỀU 1. PHẠM VI"), ("ĐIỂU 2.", "ĐIỀU 2."), ("Điêu 3. Giá", "Điều 3. Giá"),
    ("KHOẢNN 4", "KHOẢN 4"), ("Chươngg II", "Chương II"), ("ĐIỀU 1.", "ĐIỀU 1."),
    ("Mua 2 sản phẩm", "Mua 2 sản phẩm"), ("Kiều 1 người", "Kiều 1 người"), ("ĐIỀỂU khoản", "ĐIỀỂU khoản"),
    ("theo ĐIỀỂU 1", "theo ĐIỀỂU 1"),
])
def test_normalize_heading_repairs_one_letter_keyword_misreadings_only(raw, fixed):
    assert service.normalize_heading(raw) == fixed


# ── ocr_review classification ────────────────────────────────────────────

def _node(node_id, text, page):
    return {"node_id": node_id, "own_text": text,
            "source_segments": [{"page": page, "own_start": 0, "own_end": len(text)}]}


def _result(old_text, new_text, start, end_old, end_new):
    return {
        "old_document": {"nodes": [_node("o1", old_text, 1)]},
        "new_document": {"nodes": [_node("n1", new_text, 1)]},
        "alignments": [{"old_node_id": "o1", "new_node_id": "n1", "word_changes": [
            {"old_span": {"start": start, "end": end_old}, "new_span": {"start": start, "end": end_new}}]}],
    }


def _ocr(text, confidence=0.97, needs_review=False, corrected=False):
    return {"new": [{"page_number": 1, "status": "ok", "lines": [
        {"id": "p1-l1", "text": text, "confidence": confidence, "needs_review": needs_review,
         "corrected": corrected}]}], "old": []}


@pytest.mark.parametrize("old, new, conf, flagged, reason", [
    ("Giá thuê là", "Giá thuế là", 0.97, False, "ocr_source"),
    ("Giá thuê là", "Giá thuế là", 0.60, True, "ocr_low_confidence"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.97, False, "ocr_source"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.80, False, "ocr_variant"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.60, True, "ocr_variant"),
    ("Lãi 1,5% năm", "Lãi 15% năm", 0.60, True, "ocr_low_confidence"),
])
def test_every_change_on_ocr_text_gets_exactly_one_reason(old, new, conf, flagged, reason):
    start = 4
    result = _result(old, new, start, len(old) - 3 if "năm" in old else len(old) - 2,
                     len(new) - 3 if "năm" in new else len(new) - 2)
    review = service.classify_ocr_changes(result, _ocr(new, conf, flagged))
    assert review == [{"row": 0, "change": 0, "reason": reason}]


def test_changes_on_corrected_or_digital_lines_are_not_listed():
    result = _result("Giá thuê là", "Giá thuế là", 4, 8, 8)
    assert service.classify_ocr_changes(result, _ocr("Giá thuế là", corrected=True)) == []
    # The change lies on page 1 but OCR read only page 2: digital text, nothing to check.
    ocr = _ocr("Giá thuế là")
    ocr["new"][0]["page_number"] = 2
    assert service.classify_ocr_changes(result, ocr) == []


def test_change_spanning_two_ocr_lines_is_still_listed():
    text = "Giá thuế\nlà 10 triệu"
    result = {
        "old_document": {"nodes": [_node("o1", "Giá thuê là 9 triệu", 1)]},
        "new_document": {"nodes": [{"node_id": "n1", "own_text": text, "source_segments": [
            {"page": 1, "own_start": 0, "own_end": 8}, {"page": 1, "own_start": 9, "own_end": len(text)}]}]},
        "alignments": [{"old_node_id": "o1", "new_node_id": "n1", "word_changes": [
            {"old_span": {"start": 4, "end": 13}, "new_span": {"start": 4, "end": 14}}]}],
    }
    ocr = {"old": [], "new": [{"page_number": 1, "status": "ok", "lines": [
        {"id": "p1-l1", "text": "Giá thuế", "confidence": 0.97, "needs_review": False, "corrected": False},
        {"id": "p1-l2", "text": "là 10 triệu", "confidence": 0.97, "needs_review": False, "corrected": False}]}]}
    assert service.classify_ocr_changes(result, ocr) == [{"row": 0, "change": 0, "reason": "ocr_source"}]
