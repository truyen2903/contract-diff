"""The ensemble must not harmonize real contract edits."""
import pytest
from PIL import Image

from app.extractors.ocr_lite.consensus import reconcile
from app.extractors.ocr_lite.preprocess import normalize_scan
from app.extractors.ocr_lite.service import review_flags, strip_specks


def reading(word):
    return [{"text": word, "bbox": [10, 20, 100, 50], "confidence": 0.99, "word_confidences": [0.99] * len(word.split())}]


@pytest.mark.parametrize("first,alternative", [
    ("-30", "30"), ("7,5%", "75%"), ("02/06", "02/07"), ("₫", "đ"),
    ("“thuê”", "“thuế”"), ("(bán)", "(bàn)"),
    ("không", "khống"), ("miễn", "miến"), ("thuê", "thuế"), ("giá.", "giá,"),
    ("ABC", "ABD"), ("được", "đươc"), ("10 USD", "10 EUR"),
])
def test_disagreement_is_visible_even_with_strong_majority(first, alternative):
    lines = reading(first)
    reconcile(lines, reading(alternative), reading(alternative))
    assert lines[0]["text"] == first
    assert review_flags(lines[0])


def test_consensus_requires_same_location_and_two_votes():
    lines = reading("tàì liệu")
    alternate = reading("tài liệu")
    reconcile(lines, alternate, reading("tải liệu"))
    assert lines[0]["text"] == "tàì liệu"
    reconcile(lines, alternate, [dict(alternate[0], bbox=[10, 120, 100, 150])])
    assert lines[0]["text"] == "tàì liệu"
    reconcile(lines, alternate, alternate)
    assert lines[0]["text"] == "tài liệu"
    assert review_flags(lines[0])


def test_scan_mapping_and_sign_preservation():
    for image, mapping, dpi in normalize_scan(Image.new("L", (900, 600), 255), 300):
        assert mapping((0, 0, *image.size)) == pytest.approx([0, 0, 900, 600])
        assert dpi <= 300
    for raw in ("— 400", "10.000 -", "= 15%", "- 12"):
        assert strip_specks(raw) == raw


@pytest.mark.parametrize("ink,width,dpi,angle,expected", [
    (0, 10, 300, 0, [200, 225, 225]),       # crisp, sparse
    (100, 10, 300, 0, [270, 225, 225]),     # soft edges, sparse
    (100, 10, 240, 0, [240, 225, 225]),     # never upscale a soft scan
    (100, 10, 300, 0.5, [180, 225, 225]),   # deskew takes priority
    (0, 80, 300, 0, [180, 200, 225]),       # dense print
    (0, 80, 200, 0, [200]),                 # single reading at low DPI
])
def test_tonal_resampling_preserves_page_coordinates(monkeypatch, ink, width, dpi, angle, expected):
    from app.extractors.ocr_lite import preprocess

    monkeypatch.setattr(preprocess, "skew_angle", lambda *args, **kwargs: angle)
    page = Image.new("L", (900, 600), 255)
    page.paste(0, (10, 10, 14, 590))  # black reference for autocontrast
    page.paste(ink, (300, 10, 300 + width, 590))
    readings = list(normalize_scan(page, dpi))
    assert [d for _, _, d in readings] == expected
    for image, mapping, resolution in readings:
        assert image.width == round(page.width * resolution / dpi)
        assert mapping((0, 0, *image.size)) == pytest.approx([0, 0, 900, 600])


def test_dense_print_has_linear_cross_check(monkeypatch):
    from app.extractors.ocr_lite import preprocess

    monkeypatch.setattr(preprocess, "skew_angle", lambda *args, **kwargs: 0)
    page = Image.new("L", (900, 600), 255)
    page.paste(0, (10, 10, 90, 590))
    page.paste(128, (400, 200, 500, 400))
    readings = list(normalize_scan(page, 300))
    centers = [im.getpixel((im.width // 2, im.height // 2)) for im, _, _ in readings]
    assert centers == [91, 128, 91]


def test_displaced_and_split_lines_do_not_block_other_regions():
    lines = reading("tàì liệu")
    alternative = reading("tài liệu")
    extra = dict(alternative[0], bbox=[10, 60, 100, 100])
    reconcile(lines, [extra] + alternative, alternative + [extra])
    assert lines[0]["text"] == "tài liệu"
    assert lines[0]["raw_text"] == "tàì liệu"
    assert review_flags(lines[0])


def test_duplicate_regions_cannot_supply_votes():
    lines = reading("tàì liệu")
    alternative = reading("tài liệu")
    reconcile(lines, alternative + alternative, alternative)
    assert lines[0]["text"] == "tàì liệu"


def test_weak_votes_do_not_override_original_word():
    lines = reading("tàì liệu")
    alternative = reading("tài liệu")
    weak = [dict(alternative[0], word_confidences=[0.80, 0.99])]
    reconcile(lines, alternative, weak)
    assert lines[0]["text"] == "tàì liệu"
    assert review_flags(lines[0])


@pytest.mark.parametrize("ocr,separator,last,shifted,label_count", [
    (True, ";", 3, False, 3),
    (True, ",", 3, False, 3),
    (False, ";", 3, False, 2),
    (True, ";", 4, False, 2),
    (True, ";", 3, True, 2),
    (True, "/", 3, False, 2),
])
def test_ocr_clause_separator_preserves_source_text(ocr, separator, last, shifted, label_count):
    from app.extractors.layout_cleaner import clean_layout
    from app.parsers.contract_parser import parse_contract

    middle = f"2{separator} Bên B chưa nhận tiền."
    lines = ["Điều 1. Thanh toán", "1. Bên A đã gửi hồ sơ.", middle, f"{last}. Các bên ký xác nhận."]
    page = {"page_number": 1, "text": "\n".join(lines), "warnings": [],
            "width": 600, "height": 800,
            "_ocr_text_layer": ocr,
            "line_boxes": [
                {"x0": 100 if i == 2 and shifted else 30, "x1": 400, "top": 20*i, "bottom": 20*i+16}
                for i in range(len(lines))
            ]}
    layout = clean_layout([page], "PDF_DIGITAL", enable_layout_cleaning=False)
    parsed = parse_contract(layout)
    clauses = [node for node in parsed["nodes"] if node["node_type"] == "CLAUSE"]
    assert len(clauses) == label_count
    if label_count == 3:
        assert clauses[1]["own_text"] == middle
        assert "OCR_CLAUSE_SEPARATOR_UNCERTAIN" in clauses[1]["warnings"]
    assert all("_ocr_text_layer" not in line for line in parsed["lines"])


def test_oversubscribed_overlap_cannot_lend_a_vote_to_neighbor():
    from app.extractors.ocr_lite.consensus import matching_lines

    outer = {"text": "tàì liệu", "bbox": [10, 0, 300, 100]}
    inner = dict(outer, bbox=[10, 10, 300, 100])
    vote = dict(inner, text="tài liệu")
    fragments = [
        {"text": "x", "bbox": [400 + i * 15, 0, 412 + i * 15, 10]}
        for i in range(16)
    ]
    assert matching_lines([outer, inner], [vote, *fragments]) == [None, None]


def test_consensus_never_strips_single_vietnamese_tone_but_restores_dropped_tone():
    # Single valid tone mark must never be stripped to an unaccented word by secondary passes.
    kept = reading("bồi thường khẩn cấp")
    dropped = reading("bôi thường khân cấp")
    reconcile(kept, dropped, dropped)
    assert kept[0]["text"] == "bồi thường khẩn cấp"
    assert kept[0]["disputed"]

    # Restoring a dropped tone mark on a 2-letter non-deny word (tô -> tổ) is allowed when corroborated.
    missing_tone = [{"text": "tô chức", "bbox": [10, 20, 100, 50], "confidence": 0.85, "word_confidences": [0.80, 0.90]}]
    restored = [{"text": "tổ chức", "bbox": [10, 20, 100, 50], "confidence": 0.95, "word_confidences": [0.95, 0.95]}]
    reconcile(missing_tone, restored, restored)
    assert missing_tone[0]["text"] == "tổ chức"
    assert missing_tone[0]["raw_text"] == "tô chức"
    assert missing_tone[0]["disputed"]

    # Deny-list words (câm -> cấm, thuê -> thuế) remain untouched by consensus.
    deny_word = [{"text": "bị câm", "bbox": [10, 20, 100, 50], "confidence": 0.85, "word_confidences": [0.90, 0.80]}]
    deny_alt = [{"text": "bị cấm", "bbox": [10, 20, 100, 50], "confidence": 0.95, "word_confidences": [0.95, 0.95]}]
    reconcile(deny_word, deny_alt, deny_alt)
    assert deny_word[0]["text"] == "bị câm"
