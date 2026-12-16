from pathlib import Path
import sys

import pytest

from PIL import Image, ImageDraw

from app.extractors.ocr_lite import table_ocr


def test_ruled_table_requires_both_axes_and_multiple_lines():
    image = Image.new("L", (800, 1000), 255)
    draw = ImageDraw.Draw(image)
    for y in (130, 290, 510, 680, 850):
        draw.line((85, y, 740, y), fill=0, width=2)
    assert not table_ocr.has_ruled_table(image)
    for x in (85, 205, 400, 530, 740):
        draw.line((x, 130, x, 850), fill=0, width=2)
    # A real horizontal dash is untouched by the grid detector.
    draw.line((270, 500, 286, 500), fill=0, width=2)
    assert table_ocr.has_ruled_table(image)
    assert image.getpixel((276, 500)) == 0


def test_row_order_preserves_literals_and_geometry():
    def item(text, x, y):
        return {"text": text, "bbox": [x, y, x + 100, y + 25], "conf": 0.92}

    right = item("-1.045 ₫", 500, 10)
    left = item("không", 20, 12)
    next_row = item("17,8%", 20, 42)
    output = table_ocr.sorted_rows([right, next_row, left], 640, 300)
    assert [line["text"] for line in output] == ["không", "-1.045 ₫", "17,8%"]
    assert output[1]["bbox"] == right["bbox"]


def test_missing_optional_models_do_not_start_a_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_RAPID_PYTHON", sys.executable)
    monkeypatch.setenv("CONTRACTDIFF_OCR_RAPID_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(table_ocr.subprocess, "run", lambda *a, **kw: pytest.fail("Worker should not start"))
    assert table_ocr.read_table(Image.new("L", (100, 100)), 300, 60) == []


def test_model_configuration_is_in_cache_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_RAPID_PYTHON", str(Path(sys.executable)))
    monkeypatch.setenv("CONTRACTDIFF_OCR_RAPID_MODEL_DIR", str(tmp_path))
    before = table_ocr.cache_identity()
    (tmp_path / table_ocr.MODEL_NAMES[0]).write_bytes(b"example")
    assert table_ocr.cache_identity() != before


def test_malformed_optional_output_falls_back():
    assert table_ocr.sorted_rows([{"text": None}], 100, 100) == []
    assert table_ocr.sorted_rows([{"text": "100", "bbox": [None, 1, 2, 3]}], 100, 100) == []


def test_verifier_flags_negation_missing_from_optional_reading(tmp_path):
    from app.extractors.ocr_lite.verify import verify_lines

    class SecondReader:
        def recognize(self, image, dpi, timeout):
            return [{"text": "Bên B chưa trả"}]

    image = Image.new("L", (200, 100), 255)
    line = {"text": "Bên B chua trã", "bbox": [10, 10, 160, 40], "engine": table_ocr.ENGINE_LABEL}
    assert verify_lines(image, [line], SecondReader(), 2, str(tmp_path)) == [
        {"verified": False, "second": "Bên B chưa trả"},
    ]
    assert verify_lines(image, [line], SecondReader(), -1, str(tmp_path)) == [
        {"verified": False, "second": None},
    ]
