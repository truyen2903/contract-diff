"""The ensemble must not harmonize real contract edits."""
import pytest
from PIL import Image

from app.extractors.ocr_lite.consensus import reconcile
from app.extractors.ocr_lite.preprocess import normalize_scan
from app.extractors.ocr_lite.service import review_flags, strip_specks


def reading(word):
    return [{"text": word, "bbox": [10, 20, 100, 50], "confidence": 0.99}]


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
