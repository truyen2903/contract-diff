import json
import shutil
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFont
from fastapi.testclient import TestClient

from app.extractors.ocr_lite.cells import ruled_rows
from app.extractors.ocr_lite.service import parse_corrections, public_ocr_pages


def grid_image(rows=6, columns=4, merged=False):
    image = Image.new("L", (900, 840), 255)
    draw = ImageDraw.Draw(image)
    for row in range(rows + 1):
        draw.line((60, 110 + 84 * row, 860, 110 + 84 * row), fill=0, width=3)
    for col in range(columns + 1):
        y = 194 if merged and col == 2 else 110
        draw.line((60 + 200 * col, y, 60 + 200 * col, 110 + rows * 84), fill=0, width=3)
    return image


def test_grid_needs_ruling_in_both_axes_and_preserves_merged_cells():
    plain = Image.new("L", (900, 840), 255)
    for y in range(110, 700, 84):
        ImageDraw.Draw(plain).line((60, y, 860, y), fill=0, width=3)
    assert ruled_rows(plain, 300) == []
    assert [len(row) for row in ruled_rows(grid_image(merged=True), 300)] == [3, 4, 4, 4, 4, 4]


def test_ocr_correction_keeps_tab_boundaries_only_when_grid_shape_matches():
    boxes = [[0.0, 0.0, 10.0, 10.0], [10.0, 0.0, 20.0, 10.0], [20.0, 0.0, 40.0, 10.0]]
    line = {"id": "p1-l1", "bbox": [0.0, 0.0, 40.0, 10.0], "text": "A\t\t-4.800 €",
            "confidence": .92, "cell_boxes": boxes}
    page = {"page_number": 1, "width": 100., "height": 120., "status": "ok", "engine": "test", "lines": [line]}
    corrected = parse_corrections(json.dumps({"old": {"p1-l1": "A  \t\t  -4.801 €"}}))
    result = public_ocr_pages({"pages": [page]}, corrected["old"])[0]["lines"][0]
    assert result["text"] == "A\t\t-4.801 €"
    assert result["cell_boxes"] == boxes
    assert result["ocr_text"] == line["text"]
    result = public_ocr_pages({"pages": [page]}, {"p1-l1": "A\t -4.801 €"})[0]["lines"][0]
    assert result["text"] == "A -4.801 €"
    assert "cell_boxes" not in result


def test_pdf_scan_compares_money_cells_end_to_end(monkeypatch, tmp_path):
    from pathlib import Path
    import subprocess
    from app.main import app

    binary = shutil.which("tesseract")
    font_path = Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
    if not binary or "vie" not in subprocess.check_output([binary, "--list-langs"], text=True).split() or not font_path.is_file():
        pytest.skip("Requires Tesseract vie and Liberation Sans")
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path))
    font = ImageFont.truetype(str(font_path), 27)

    def document(amount, currency):
        image = grid_image()
        pen = ImageDraw.Draw(image)
        rows = [("Mục", "Thiết bị", "Đơn vị", "Giá trị"),
                ("1", "Van", "cái", amount), ("2", "Ống", "mét", currency),
                ("3", "Bơm", "cái", "43.600"), ("4", "Lọc", "bộ", "90.250"),
                ("5", "Cút", "cái", "18.630")]
        for y, row in enumerate(rows):
            for x, value in enumerate(row):
                pen.text((78 + 200*x, 132 + 84*y), value, font=font, fill=0)
        output = BytesIO()
        image.save(output, format="PDF", resolution=150)
        return output.getvalue()

    old, new = document("-25.610", "€ 4.800"), document("25.610", "$ 4.800")
    with TestClient(app) as client:
        r = client.post("/api/v1/comparisons/structured/pdf", files={
            "old_file": ("a.pdf", old, "application/pdf"),
            "new_file": ("b.pdf", new, "application/pdf"),
        })
    assert r.status_code == 200, r.text[:600]
    result = r.json()
    old_lines = result["old_document"]["ocr_pages"][0]["lines"]
    new_lines = result["new_document"]["ocr_pages"][0]["lines"]
    if not all(any(line.get("cell_boxes") for line in lines) for lines in (old_lines, new_lines)):
        pytest.fail("Did not exercise cell recognition")
    assert any(line["text"].split("\t")[-1] == "-25.610" for line in old_lines)
    assert any(line["text"].split("\t")[-1] == "25.610" for line in new_lines)
    assert any(line["text"].split("\t")[-1] == "€ 4.800" for line in old_lines)
    assert any(line["text"].split("\t")[-1] == "$ 4.800" for line in new_lines)
    table_rows = [tr for alignment in result["alignments"] for table in alignment.get("table_diffs", [])
                  if table["table_status"] == "COMPLETE" for tr in table["rows"]]
    assert sum(bool(row["cell_diffs"]) for row in table_rows) >= 2
