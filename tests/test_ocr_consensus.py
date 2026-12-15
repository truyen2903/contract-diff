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
