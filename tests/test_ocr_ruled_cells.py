import json
import shutil
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from fastapi.testclient import TestClient

from app.extractors.ocr_lite.cells import (
    _paired_row_indices, _refines_cells, _supported_dividers, ruled_rows, table_grid,
)
from app.extractors.ocr_lite.engines import _map_quarter_turn
from app.extractors.ocr_lite.engines import TesseractEngine
from app.extractors.ocr_lite.service import parse_corrections, public_ocr_pages
from app.services.structured_comparison_service import compare_structured_document


def grid_image(rows=6, columns=4, merged=False, ink=0):
    image = Image.new("L", (900, 840), 255)
    draw = ImageDraw.Draw(image)
    for row in range(rows + 1):
        draw.line((60, 110 + 84 * row, 860, 110 + 84 * row), fill=ink, width=3)
    for col in range(columns + 1):
        y = 194 if merged and col == 2 else 110
        draw.line((60 + 200 * col, y, 60 + 200 * col, 110 + rows * 84), fill=ink, width=3)
    return image


def test_grid_needs_ruling_in_both_axes_and_preserves_merged_cells():
    plain = Image.new("L", (900, 840), 255)
    for y in range(110, 700, 84):
        ImageDraw.Draw(plain).line((60, y, 860, y), fill=0, width=3)
    assert ruled_rows(plain, 300) == []
    assert table_grid(plain.point(lambda v: max(v, 190)), 300)[1] == []
    assert [len(row) for row in ruled_rows(grid_image(merged=True), 300)] == [3, 4, 4, 4, 4, 4]


def test_faint_deskewed_grid_maps_cells_to_the_source():
    image = grid_image(merged=True, ink=190).rotate(.7, Image.Resampling.BICUBIC, fillcolor=255)
    assert not ruled_rows(image, 300)
    _, rows, to_source, from_source = table_grid(image, 300)
    assert [len(row) for row in rows] == [3, 4, 4, 4, 4, 4]
    original = rows[2][1]
    mapped = to_source(original)
    assert not mapped == original
    x0, y0, x1, y1 = from_source(mapped)
    assert x0 <= original[0] <= original[2] <= x1
    assert y0 <= original[1] <= original[3] <= y1


def test_pairing_a_grid_missing_its_last_row_preserves_the_earlier_slots():
    new = [[(10, top, 50, top + 36), (54, top, 100, top + 36)] for top in range(100, 500, 40)]
    old = new[:-1]
    old_bounds, new_bounds = (10, 100, 100, old[-1][0][3]), (10, 100, 100, new[-1][0][3])
    old_centers, new_centers = [row[0][1] + 18 for row in old], [row[0][1] + 18 for row in new]
    assert list(_paired_row_indices([(old, old_bounds, old_centers), (new, new_bounds, new_centers)])) == [
        (i, i) for i in range(len(old))
    ]


def test_pairing_uses_a_faint_divider_and_preserves_a_genuinely_merged_cell():
    target = [(20, 40, 220, 100)]
    peer = [(20, 40, 118, 100), (122, 40, 220, 100)]
    adjacent = [(20, 104, 118, 164), (122, 104, 220, 164)]
    image = Image.new("L", (240, 180), 255)
    assert _supported_dividers(image, target, peer, [peer, adjacent], 300) == target
    pen = ImageDraw.Draw(image)
    for y in (40, 60, 80):
        pen.line((120, y, 120, y + 10), fill=205, width=2)
    assert len(_supported_dividers(image, target, peer, [peer, adjacent], 300)) == 2
    assert _supported_dividers(image, target, peer, [peer], 300) == target


def test_refining_a_merged_cell_preserves_the_text_in_each_original_cell():
    original = [(0, 10, 100, 50), (104, 10, 200, 50)]
    refined = [(0, 10, 48, 50), (52, 10, 100, 50), (104, 10, 200, 50)]
    assert _refines_cells(refined, original, "Không thuế\t-4.800 €", "Không\tthuế\t-4.800 €", 4)
    assert not _refines_cells(refined, original, "Không thuế\t-4.800 €", "Không\tthuế -4.800\t€", 4)
    assert not _refines_cells(refined, original, "Không thuế\t-4.800 €", "Không\tthuê\t4.800 €", 4)


def test_paired_scan_recovers_dashed_table_and_preserves_real_edits(monkeypatch):
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not TesseractEngine().available() or not font_path.is_file():
        pytest.skip("Requires Tesseract vie and DejaVu Sans")
    monkeypatch.setenv("CONTRACTDIFF_OCR_ENGINE", "tesseract-adaptive")
    monkeypatch.setenv("CONTRACTDIFF_OCR_DPI", "300")
    monkeypatch.setenv("CONTRACTDIFF_OCR_CROSSCHECK", "0")
    font = ImageFont.truetype(str(font_path), 25)
    old_values = ("-284.710", "5,25%", "thuế", "Có giao")
    new_values = ("284.710", "5,75%", "thuê", "Không giao")

    def document(values, shift):
        image = Image.new("L", (940, 840), 255)
        draw = ImageDraw.Draw(image)
        for y in range(110, 615, 84):
            for x in range(60, 860, 15):
                draw.line((x + shift, y, x + shift + 12, y), fill=0, width=4)
        for x in range(60, 861, 200):
            for y in range(110, 614, 15):
                draw.line((x + shift, y, x + shift, y + 12), fill=0, width=4)
        rows = [("Mã số", "Khu vực", "Trạng thái", "Giá trị")]
        rows += [(f"M{i}", "Kho lạnh", "", value) for i, value in enumerate(values[:3], 1)]
        rows += [("M4", "Kho lạnh", values[3], "15.100"), ("M5", "Bến nhận", "Đã bàn giao", "82.150")]
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                draw.text((75 + j * 200 + shift, 135 + i * 84), value, font=font, fill=0)
        output = BytesIO()
        image.save(output, format="PDF", resolution=300)
        output.seek(0)
        return output

    def first_read(path):
        shift = 8 if Path(path).stem == "new" else 0
        lines = [{"id": "p1-l1", "text": "PHỤ LỤC", "bbox": [14, 10, 69, 16],
                  "confidence": .98, "word_confidences": [.98, .98]}]
        for n, x in enumerate(range(70 + shift, 850 + shift, 44), 2):
            lines.append({"id": f"p1-l{n}", "text": "Ï Ï Ï Ï Ï Ï",
                          "bbox": [x * .24, 110 * .24, (x + 5) * .24, 614 * .24],
                          "confidence": .34, "word_confidences": [.34] * 6})
        return {"page_count": 1, "pages": [{"page_number": 1, "lines": lines, "status": "ok",
                                            "engine": "test", "width": 225.6, "height": 201.6}]}

    monkeypatch.setattr("app.services.structured_comparison_service.ocr_pdf", first_read)

    def compare(corrections=None):
        return compare_structured_document("old.pdf", document(old_values, 0), "new.pdf", document(new_values, 8),
                                           ocr_corrections=corrections)

    body = compare()
    old, new = [body[side + "_document"]["ocr_pages"][0]["lines"] for side in ("old", "new")]
    for lines, values in ((old, old_values), (new, new_values)):
        assert lines[0]["id"] == "p1-l1"
        assert [len(line["cell_boxes"]) for line in lines[1:]] == [4] * 6
        assert [line["text"].split("\t")[-1] for line in lines[2:5]] == list(values[:3])
        assert lines[5]["text"].split("\t")[2].rstrip(".") == values[3]
    nodes = [{node["node_id"]: node["own_text"] for node in body[side + "_document"]["nodes"]}
             for side in ("old", "new")]
    changes = set()
    for alignment in body["alignments"]:
        for table in alignment.get("table_diffs", []):
            if table["table_status"] != "COMPLETE":
                continue
            for row in table["rows"]:
                for cell in row["cell_diffs"]:
                    values = []
                    for side, texts in zip(("old", "new"), nodes, strict=True):
                        text = texts[alignment[side + "_node_id"]]
                        span = cell[side + "_span"]
                        values.append(text[span["start"]:span["end"]].rstrip("."))
                    changes.add(tuple(values))
    assert set(zip(old_values, new_values, strict=True)) <= changes

    corrected = compare(json.dumps({"new": {new[2]["id"]: "M1\tKho lạnh\t\t314.710"}}))
    edited = corrected["new_document"]["ocr_pages"][0]["lines"][2]
    assert edited["id"] == new[2]["id"] and edited["corrected"]
    assert edited["text"].endswith("\t314.710")


@pytest.mark.parametrize(("angle", "expected"), [
    (90, [60, 20, 70, 60]),
    (270, [30, 140, 40, 180]),
])
def test_quarter_turn_maps_cell_boxes(angle, expected):
    upright = [{"bbox": [20, 30, 60, 40], "cell_boxes": [[20, 30, 60, 40]]}]
    result = _map_quarter_turn(upright, (100, 200), angle)
    assert result[0]["bbox"] == expected
    assert result[0]["cell_boxes"] == [expected]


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


@pytest.mark.parametrize("ink", [0, 185])
def test_pdf_scan_compares_money_cells_end_to_end(monkeypatch, tmp_path, ink):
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
        image = grid_image(ink=ink)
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


@pytest.mark.parametrize(("old_label", "new_label"), [("Chi phí", "Chi phí"), ("Chi phí đ", "Chi phí d")])
def test_scan_reports_amount_moving_between_buyer_and_seller(monkeypatch, tmp_path, old_label, new_label):
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not TesseractEngine().available() or not font_path.is_file():
        pytest.skip("Requires Tesseract vie and DejaVu Sans")
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path))
    font = ImageFont.truetype(str(font_path), 34)

    def document(label, amount_x):
        image = Image.new("L", (1200, 650), 255)
        pen = ImageDraw.Draw(image)
        for y, text in enumerate(("Biên bản xác nhận giao dịch", "Phạm vi áp dụng và trách nhiệm",
                                  "Quy trình nghiệm thu theo phụ lục", "Nội dung được lập thành hai bản")):
            pen.text((70, 30+75*y), text, fill=0, font=font)
        for x in (77, 365, 660, 955):
            pen.line((x, 390, x, 570), fill=0, width=2)
        for y in (390, 448, 509, 570):
            pen.line((77, y, 955, y), fill=0, width=2)
        for x, y, text in [
            (96, 401, "Hạng mục"), (395, 401, "Bên mua"), (690, 401, "Bên bán"),
            (96, 454, label), (amount_x, 454, "910.650 đồng"), (96, 516, "Kỳ hạn"), (395, 516, "03/02/2027"),
        ]:
            pen.text((x, y), text, fill=0, font=font)
        output = BytesIO()
        image.save(output, format="PDF", resolution=300)
        output.seek(0)
        return output

    result = compare_structured_document("old.pdf", document(old_label, 395), "new.pdf", document(new_label, 690))
    buyer_and_seller = {}
    for alignment in result["alignments"]:
        for table in alignment.get("table_diffs", []):
            assert table["table_status"] == "COMPLETE"
            for row in table["rows"]:
                if row["status"] != "MODIFIED":
                    continue
                for cell in row["cell_diffs"]:
                    name = cell["column_header"]
                    if name in ("Bên mua", "Bên bán"):
                        buyer_and_seller[name] = [(op["type"], op["old_span"], op["new_span"])
                                                  for op in cell["word_changes"]]
    [buyer] = buyer_and_seller["Bên mua"]
    [seller] = buyer_and_seller["Bên bán"]
    assert buyer[0] == "delete" and buyer[1] is not None and buyer[2] is None
    assert seller[0] == "insert" and seller[1] is None and seller[2] is not None


def test_cell_reading_never_drops_a_protected_mark_the_page_had():
    from app.extractors.ocr_lite.cells import _keeps_protected_marks

    assert not _keeps_protected_marks(["-284.710"], ["M1\tKho lạnh\t\t284.710"])
    assert not _keeps_protected_marks(["6,25%"], ["6,25"])
    assert not _keeps_protected_marks(["không áp dụng"], ["áp dụng"])
    assert not _keeps_protected_marks(["$ 8.250"], ["8.250"])
    assert not _keeps_protected_marks(["1284.710"], ["284.710"])
    assert not _keeps_protected_marks(["284.710"], ["M1\tKho lạnh\t\t-284.710"])  # a new sign is a new value


def test_currency_amounts_keep_their_accounting_signs():
    from app.extractors.ocr_lite.cells import _attested_edits, _keeps_protected_marks

    for negative, positive in (
        ("($284.710)", "$284.710"),
        ("(284.710USD)", "284.710 USD"),
        ("( USD 284.710 )", "USD284.710"),
        ("$(284.710)", "$284.710"),
        ("-USD284.710", "USD284.710"),
        ("-$284.710", "$284.710"),
    ):
        assert not _keeps_protected_marks([negative], [positive]), (negative, positive)
        assert _attested_edits(_lines(f"M1 {negative}"), _lines(f"M1 {positive}")), (negative, positive)
    assert _keeps_protected_marks(["(284.710USD)"], ["( 284.710 USD )"])


def _page(*lines):
    return {"lines": [{"id": f"p1-l{i}", "text": t, "confidence": c, "bbox": [0, i, 1, i + 1]}
                      for i, (t, c) in enumerate(lines)]}


def test_repair_keeps_a_trusted_sign_but_ignores_stray_glyphs():
    from app.extractors.ocr_lite.cells import _apply_repairs

    cell = {"id": "p1-l9", "text": "M1\tKho lạnh\t284.710", "confidence": .9, "bbox": [0, 0, 1, 1]}
    trusted = _page(("-284.710", .84))
    _apply_repairs(trusted, [({"p1-l0"}, [cell])])
    assert [line["text"] for line in trusted["lines"]] == ["-284.710"]

    stray = _page(("—T—-—T==| lãi -8", .34))
    _apply_repairs(stray, [({"p1-l0"}, [cell])])
    assert [line["text"] for line in stray["lines"]] == [cell["text"]]


def test_repair_keeps_trusted_digits_and_tone_marks():
    from app.extractors.ocr_lite.cells import _apply_repairs

    for page_text, cell_text in (("1284.710", "M1\tKho lạnh\t\t284.710"), ("thuế", "M1\tTiền\t\tthuê")):
        page = _page((page_text, .84))
        _apply_repairs(page, [({"p1-l0"}, [{"id": "p1-l9", "text": cell_text, "confidence": .9,
                                            "bbox": [0, 0, 1, 1]}])])
        assert [line["text"] for line in page["lines"]] == [page_text]
    noisy = _page(("E ¡ Ö ¡ Dị", .8))
    _apply_repairs(noisy, [({"p1-l0"}, [{"id": "p1-l9", "text": "K33\tSân\t76.141", "confidence": .9,
                                         "bbox": [0, 0, 1, 1]}])])
    assert [line["text"] for line in noisy["lines"]] == ["K33\tSân\t76.141"]


def _lines(*texts):
    return [{"id": f"l{i}", "text": t, "confidence": .84} for i, t in enumerate(texts)]


def test_attested_edits_follow_positions_not_totals():
    from app.extractors.ocr_lite.cells import _attested_edits

    def owners(old, new):
        return [(o, n) for _, o, n in _attested_edits(old, new)]

    # Signs swapped between two rows: the totals agree, the positions do not.
    old = _lines("M1\tKho\t-284.710", "M2\tKho\t284.710", "M3\tKho\t-284.710")
    new = _lines("M1\tKho\t284.710", "M2\tKho\t-284.710", "M3\tKho\t-284.710")
    assert owners(old, new) == [(["l0"], ["l0"]), (["l1"], ["l1"])]
    assert owners(_lines("giao"), _lines("không giao")) == [(["l0"], ["l0"])]
    assert owners(_lines("M1 5"), _lines("M1 5‰")) == [(["l0"], ["l0"])]
    assert owners(_lines("M1 284.710"), _lines("M1 (284.710)")) == [(["l0"], ["l0"])]
    old = _lines("Điều khoản chung", "giao hàng")
    new = _lines("Điều khoản chung", "không giao hàng")
    assert owners(old, new) == [(["l1"], ["l1"])]
    assert owners(new, old) == [(["l1"], ["l1"])]
    # A row read on one page only, and garbled glyphs, attest nothing.
    assert owners(_lines("K37\tBến\t3,45%", "K38\tKho lạnh\tĐược giao\t45.992"),
                  _lines("K37\tBến\t3,45%", "Ï Ï")) == []
    assert owners(_lines("Ì œ"), _lines("v v v")) == []


def test_an_erased_attested_difference_is_added_back_on_both_versions(monkeypatch):
    from app.extractors.ocr_lite import cells

    rows = {"old": ("M1\tKho\t-284.710", "M2\tKho\t284.710"), "new": ("M1\tKho\t284.710", "M2\tKho\t-284.710")}
    pages = [{"page_number": 1, "lines": [dict(line, id=f"p1-l{i}") for i, line in enumerate(_lines(*rows[side]))]}
             for side in ("old", "new")]
    # Cell readings that put the sign on M2 on both versions keep each version's totals.
    misread = [{"id": "p1-l5", "text": "M1\tKho\t284.710", "confidence": .9, "bbox": [0, 0, 1, 1]},
               {"id": "p1-l6", "text": "M2\tKho\t-284.710", "confidence": .9, "bbox": [0, 1, 1, 2]}]
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(cells, "_repair_band", lambda *args: [({"p1-l0", "p1-l1"}, [dict(c) for c in misread])])
    cells._repair_pair([None, None], pages, [set(), set()], 300, None, None, 0)
    texts = [[line["text"] for line in page["lines"]] for page in pages]
    assert texts[0] == [c["text"] for c in misread] + list(rows["old"])
    assert texts[1] == [c["text"] for c in misread] + list(rows["new"])
    assert all(line["disputed"] for line in pages[0]["lines"][2:])
    assert [line["id"] for line in pages[0]["lines"][2:]] == ["p1-l7", "p1-l8"]


def test_a_surviving_edit_does_not_mask_an_erased_edit_on_another_row(monkeypatch):
    from app.extractors.ocr_lite import cells

    old = _page(("M1\tKho\tgiao", .84), ("M2\tKho\tgiao", .84))
    new = _page(("M1\tKho\tkhông giao", .84), ("M2\tKho\tkhông giao", .84))
    for page in (old, new):
        page["page_number"] = 1
    # Reassign M1 on both sides without changing its text. Only M2 needs recovery.
    old_repairs = [
        ({"p1-l0"}, [dict(old["lines"][0], id="p1-l2")]),
        ({"p1-l1"}, [dict(old["lines"][1], id="p1-l3", text=new["lines"][1]["text"])]),
    ]
    new_repairs = [({"p1-l0"}, [dict(new["lines"][0], id="p1-l2")])]
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(
        cells, "_repair_band", lambda *args: old_repairs if args[4] is old else new_repairs,
    )

    cells._repair_pair([None, None], [old, new], [set(), set()], 300, None, None, 0)

    assert [line["text"] for line in old["lines"] if line.get("disputed")] == ["M2\tKho\tgiao"]
    assert [line["text"] for line in new["lines"] if line.get("disputed")] == ["M2\tKho\tkhông giao"]


def test_a_new_edit_on_another_row_cannot_stand_in_for_an_erased_edit(monkeypatch):
    from app.extractors.ocr_lite import cells

    old = _page(("M1\tKho\tgiao", .84), ("M2\tKho\tgiao", .84))
    new = _page(("M1\tKho\tkhông giao", .84), ("M2\tKho\tgiao", .84))
    for page in (old, new):
        page["page_number"] = 1
    old_repair = [({"p1-l0"}, [dict(old["lines"][0], id="p1-l2", text="M1\tKho\tkhông giao")])]
    new_repair = [({"p1-l1"}, [dict(new["lines"][1], id="p1-l2", text="M2\tKho\tkhông giao")])]
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(cells, "_repair_band", lambda *args: old_repair if args[4] is old else new_repair)

    cells._repair_pair([None, None], [old, new], [set(), set()], 300, None, None, 0)

    assert [line["text"] for line in old["lines"] if line.get("disputed")] == ["M1\tKho\tgiao"]
    assert [line["text"] for line in new["lines"] if line.get("disputed")] == ["M1\tKho\tkhông giao"]


def test_paired_table_repair_accepts_an_empty_page(monkeypatch):
    from app.extractors.ocr_lite import cells

    old = dict(_page(("M1\tKho\tgiao", .84)), page_number=1)
    new = {"page_number": 1, "lines": []}
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [])

    cells._repair_pair([None, None], [old, new], [set(), set()], 300, None, None, 0)

    assert len(old["lines"]) == 1
    assert new["lines"] == []


def test_exact_horizontal_cell_fragments_do_not_duplicate_a_real_row_edit(monkeypatch):
    from app.extractors.ocr_lite import cells

    old = dict(_page(("M1 Kho lạnh Hẹn xác nhận 3,45%", .84)), page_number=1)
    new = dict(_page(*[(word, .84) for word in ("3,95%", "Hẹn xác nhận", "Kho lạnh", "M1")]), page_number=1)
    for line, x in zip(new["lines"], (6, 4, 2, 0), strict=True):
        line["bbox"] = [x, 0, x + 1, 1]
    row = dict(new["lines"][0], id="p1-l4", text="M1\tKho lạnh\tHẹn xác nhận\t3,95%",
               bbox=[0, 0, 8, 1], cell_boxes=[[x, 0, x + 2, 1] for x in (0, 2, 4, 6)])
    ids = {line["id"] for line in new["lines"]}
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(cells, "_repair_band", lambda *args: [(ids, [row])] if args[4] is new else [])

    assert not cells._same_row_fragments(new["lines"], dict(row, text=row["text"].replace("3,95%", "3,45%")))
    shifted = [dict(new["lines"][0], bbox=[6, 1, 7, 2]), *new["lines"][1:]]
    assert not cells._same_row_fragments(shifted, dict(
        row, bbox=[0, 0, 8, 2], cell_boxes=[[x, 0, x + 2, 2] for x in (0, 2, 4, 6)],
    ))
    moved = [dict(new["lines"][0], bbox=[5, 0, 6, 1]), *new["lines"][1:]]
    assert not cells._same_row_fragments(moved, row)
    cells._repair_pair([None, None], [old, new], [set(), set()], 300, None, None, 0)

    assert [line["text"] for line in old["lines"]] == ["M1 Kho lạnh Hẹn xác nhận 3,45%"]
    assert new["lines"] == [row]
    assert len(cells._attested_edits(old["lines"], new["lines"])) == 1


def test_short_trusted_amounts_are_kept_without_a_shared_anchor(monkeypatch):
    from app.extractors.ocr_lite import cells

    pages = [dict(_page((amount, .84)), page_number=1) for amount in ("-284.710", "284.710")]
    reread = _page(("M1 Kho -284.710", .90), ("M2 Kho 284.710", .90))
    replacements = [dict(line, id=f"p1-l{i}") for i, line in enumerate(reread["lines"], 1)]
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(cells, "_repair_band", lambda *args: [({"p1-l0"}, replacements)])

    cells._repair_pair([None, None], pages, [set(), set()], 300, None, None, 0)

    assert [[line["text"] for line in page["lines"] if line.get("disputed")] for page in pages] == [
        ["-284.710"], ["284.710"],
    ]


def test_a_reread_cannot_erase_a_row_with_multiple_changed_amounts(monkeypatch):
    from app.extractors.ocr_lite import cells

    before, after = "M1 Kho lạnh 10 20 30 40 50", "M1 Kho lạnh 11 21 31 41 51"
    pages = [dict(_page((text, .84)), page_number=1) for text in (before, after)]
    combined = dict(pages[0]["lines"][0], id="p1-l1", text=f"{before} 11 21 31 41 51")
    monkeypatch.setattr(cells, "_projected_grid", lambda image, dpi: (None, [[1]], None, None))
    monkeypatch.setattr(cells, "_paired_bands", lambda grids, dpi: [None])
    monkeypatch.setattr(cells, "_project_pair", lambda grids, bands, dpi: [([[1]], [0], True)] * 2)
    monkeypatch.setattr(cells, "_repair_band", lambda *args: [({"p1-l0"}, [combined])])

    cells._repair_pair([None, None], pages, [set(), set()], 300, None, None, 0)

    assert [[line["text"] for line in page["lines"] if line.get("disputed")] for page in pages] == [
        [before], [after],
    ]


def test_band_columns_accepts_wide_rule_endpoint_shortfall_and_rejects_misaligned():
    import numpy as np
    from app.extractors.ocr_lite.cells import _band_columns

    vertical = np.zeros((160, 3200), dtype=bool)
    for x in (65, 210, 1275, 1550, 1825, 2115, 2430, 2725, 3130):
        vertical[20:140, x:x + 6] = True
    # Right-end shortfall of 84 px on a 3100 px wide rule (~2.7%) is accepted.
    cols = _band_columns(vertical, (15, 20, 56, 3164), (140, 146, 56, 3080), 1.0)
    assert len(cols) == 9
    # Genuine gross misalignment (400 px > cap 180 px) is still rejected.
    assert _band_columns(vertical, (15, 20, 56, 3164), (140, 146, 56, 2764), 1.0) == []


def test_border_corrupted_grid_protects_signs_currency_deny_words_and_trusted_tones():
    from app.extractors.ocr_lite.cells import _border_corrupted_grid

    rows = [[(0, 0, 10, 10)] * 3, [(0, 10, 10, 20)] * 3]
    occupied = {(r, c): True for r in range(2) for c in range(3)}
    hits = [({"text": "| 1 | -284.710 | cấm |", "confidence": 0.65}, [0, 0, 30, 20], [])]
    page_words = {
        (0, 1): [{"text": "-284.710", "word_confidences": [0.85]}],
        (0, 2): [{"text": "cấm", "word_confidences": [0.85]}],
    }
    good_cells = {
        (0, 0): [{"text": "1", "word_confidences": [0.95]}],
        (0, 1): [{"text": "-284.710", "word_confidences": [0.95]}],
        (0, 2): [{"text": "cấm", "word_confidences": [0.95]}],
        (1, 0): [{"text": "2", "word_confidences": [0.95]}],
        (1, 1): [{"text": "0,00182", "word_confidences": [0.95]}],
        (1, 2): [{"text": "tầng", "word_confidences": [0.95]}],
    }
    assert _border_corrupted_grid(hits, page_words, ["|", "|"], occupied, good_cells, rows)
    # Dropping a trusted minus sign is blocked.
    dropped_sign = {**good_cells, (0, 1): [{"text": "284.710", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, page_words, ["|", "|"], occupied, dropped_sign, rows)
    # Dropping a trusted tone / deny word is blocked.
    dropped_tone = {**good_cells, (0, 2): [{"text": "câm", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, page_words, ["|", "|"], occupied, dropped_tone, rows)
    # Restoring a dropped tone mark (tâng -> tầng) on an unaccented garble is allowed.
    pw_dropped = {**page_words, (1, 2): [{"text": "tâng", "word_confidences": [0.85]}]}
    assert _border_corrupted_grid(hits, pw_dropped, ["|", "|"], occupied, good_cells, rows)


def test_symbolic_cell_router_and_serif_roman_verifier_zero_fn_invariants():
    from pathlib import Path
    from app.extractors.ocr_lite.cells import _accept_symbolic, _confirm_serif_roman

    def tok(text, conf):
        return [{"text": text, "confidence": conf, "word_confidences": [conf] * len(text.split())}]

    # Never overwrite Vietnamese words, đ/₫, or permille.
    assert not _accept_symbolic(tok("500đ", 0.90), tok("500", 0.95))
    assert not _accept_symbolic(tok("12%o", 0.90), tok("12%", 0.95))
    assert not _accept_symbolic(tok("cấm", 0.90), tok("I", 0.95))
    assert not _accept_symbolic(tok("tổ", 0.80), tok("to", 0.95))
    assert not _accept_symbolic(tok("-42.500", 0.85), tok("42.500", 0.95))
    # Accept clean symbolic readings when vie broke brackets or misread fractions/bars.
    assert _accept_symbolic(tok("Ứ]", 0.25), tok("[7]", 0.72))
    assert _accept_symbolic(tok("1,57", 0.50), tok("1,5/7", 0.92))
    assert _accept_symbolic(tok("|", 0.84), tok("1", 0.97))

    serif_path = Path("/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf")
    sans_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if serif_path.is_file() and sans_path.is_file():
        serif = ImageFont.truetype(str(serif_path), 32)
        sans = ImageFont.truetype(str(sans_path), 32)

        def draw_crop(font, value):
            im = Image.new("L", (120, 60), 255)
            ImageDraw.Draw(im).text((15, 10), value, fill=0, font=font)
            return im

        assert _confirm_serif_roman(draw_crop(serif, "II"), "Il") == "II"
        assert _confirm_serif_roman(draw_crop(serif, "III"), "Ill") == "III"
        assert _confirm_serif_roman(draw_crop(serif, "Il"), "Il") is None
        assert _confirm_serif_roman(draw_crop(serif, "Ill"), "Ill") is None
        assert _confirm_serif_roman(draw_crop(serif, "11"), "Il") is None
        assert _confirm_serif_roman(draw_crop(serif, "111"), "Ill") is None
        assert _confirm_serif_roman(draw_crop(sans, "II"), "Il") is None
        assert _confirm_serif_roman(draw_crop(sans, "III"), "Ill") is None


def test_symbolic_router_rejects_confident_contract_value_overwrites():
    from app.extractors.ocr_lite.cells import _accept_symbolic

    def tok(text, conf, **extra):
        return [{"text": text, "confidence": conf, "word_confidences": [conf] * len(text.split()), **extra}]

    # Every protected sign, accounting paren, currency, deny-word, and confident literal stays intact.
    assert not _accept_symbolic(tok("-500%", 0.98), tok("500%", 0.92))
    assert not _accept_symbolic(tok("(500)", 0.95), tok("500", 0.96))
    assert not _accept_symbolic(tok("$500", 0.95), tok("€500", 0.96))
    assert not _accept_symbolic(tok("1.57", 0.95), tok("1,57", 0.96))
    assert not _accept_symbolic(tok("1,57", 0.95), tok("1,5/7", 0.96))
    assert not _accept_symbolic(tok("179.539", 0.95), tok("179.589", 0.96))
    assert not _accept_symbolic(tok("2I", 0.95), tok("[2]", 0.96))
    assert not _accept_symbolic(tok("II", 0.95), tok("11", 0.96))
    assert not _accept_symbolic(tok("không", 0.82), tok("1", 0.96))
    assert not _accept_symbolic(tok("USD 500", 0.82), tok("500", 0.96))
    # Visually verified serif Roman cannot override digits or >=0.92 confident vie readings.
    assert not _accept_symbolic(tok("11", 0.80), tok("II", 0.70, _serif_roman=True))
    assert not _accept_symbolic(tok("II", 0.95), tok("III", 0.70, _serif_roman=True))


def test_serif_roman_verifier_rejects_oblique_and_italic_rasters():
    from pathlib import Path
    from app.extractors.ocr_lite.cells import _confirm_serif_roman

    def draw_crop(font_path, value):
        im = Image.new("L", (150, 65), 255)
        ImageDraw.Draw(im).text((15, 10), value, fill=0, font=ImageFont.truetype(str(font_path), 32))
        return im

    oblique = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Oblique.ttf")
    italic = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf")
    if oblique.is_file():
        assert _confirm_serif_roman(draw_crop(oblique, "Il"), "Il") is None
        assert _confirm_serif_roman(draw_crop(oblique, "Ill"), "Ill") is None
        assert _confirm_serif_roman(draw_crop(oblique, "11"), "Il") is None
    if italic.is_file():
        assert _confirm_serif_roman(draw_crop(italic, "11"), "ll") is None
        assert _confirm_serif_roman(draw_crop(italic, "11"), "Il") is None


def test_border_corrupted_grid_enforces_strict_per_cell_protection():
    from app.extractors.ocr_lite.cells import _border_corrupted_grid

    rows = [[(0, 0, 10, 10)] * 3, [(0, 10, 10, 20)] * 3]
    occupied = {(r, c): True for r in range(2) for c in range(3)}
    hits = [({"text": "| 1 | 248.690 | tổ |", "confidence": 0.95}, [0, 0, 30, 20], [])]
    base_pw = {
        (0, 0): [{"text": "1", "word_confidences": [0.95]}],
        (0, 1): [{"text": "248.690", "word_confidences": [0.95]}],
        (0, 2): [{"text": "tổ", "word_confidences": [0.95]}],
        (1, 0): [{"text": "|-500%", "word_confidences": [0.95]}],
        (1, 1): [{"text": "-100", "word_confidences": [0.95]}],
        (1, 2): [{"text": "0,00182", "word_confidences": [0.95]}],
    }
    base_cells = {
        (0, 0): [{"text": "1", "word_confidences": [0.95]}],
        (0, 1): [{"text": "248.690", "word_confidences": [0.95]}],
        (0, 2): [{"text": "tổ", "word_confidences": [0.95]}],
        (1, 0): [{"text": "-500%", "word_confidences": [0.95]}],
        (1, 1): [{"text": "-100", "word_confidences": [0.95]}],
        (1, 2): [{"text": "0,00182", "word_confidences": [0.95]}],
    }
    assert _border_corrupted_grid(hits, base_pw, ["|", "|"], occupied, base_cells, rows)
    # Clean high-confidence cell cannot silently change 248.690 -> 248.610.
    bad_digit = {**base_cells, (0, 1): [{"text": "248.610", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, base_pw, ["|", "|"], occupied, bad_digit, rows)
    # Pipe-touched token '|-500%' must still protect its sign and percent mark.
    bad_pipe_sign = {**base_cells, (1, 0): [{"text": "500", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, base_pw, ["|", "|"], occupied, bad_pipe_sign, rows)
    # Trusted Vietnamese word 'tổ' cannot be replaced by unrelated word 'toan'.
    bad_word = {**base_cells, (0, 2): [{"text": "toan", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, base_pw, ["|", "|"], occupied, bad_word, rows)
    # Another cell's minus sign (-100) cannot mask dropping minus in cell (1, 0).
    cross_cell_mask = {**base_cells, (1, 0): [{"text": "500%", "word_confidences": [0.95]}]}
    assert not _border_corrupted_grid(hits, base_pw, ["|", "|"], occupied, cross_cell_mask, rows)


def test_paired_reread_and_apply_repairs_protect_piped_permille():
    from app.extractors.ocr_lite import cells

    # Page line '| 500‰' at 0.98 must never be overwritten by crop reread '500%' at 0.97.
    row = [(10, 100, 200, 150), (200, 100, 400, 150)]
    rows = [row, [(10, 150, 200, 200), (200, 150, 400, 200)], [(10, 200, 200, 250), (200, 200, 400, 250)]]
    scale = 72 / 300
    line_pt = {
        "id": "p1-l0",
        "text": "| 500‰",
        "confidence": 0.98,
        "word_confidences": [0.98, 0.98],
        "bbox": [20 * scale, 110 * scale, 180 * scale, 140 * scale],
        "word_boxes": [[20 * scale, 110 * scale, 30 * scale, 140 * scale],
                       [40 * scale, 110 * scale, 180 * scale, 140 * scale]],
    }
    page = {"page_number": 1, "lines": [line_pt]}
    grid = (None, rows, list, list)
    reread_line = {
        "id": "p1-l1",
        "text": "500%\t",
        "confidence": 0.97,
        "word_confidences": [0.97],
        "bbox": [10 * scale, 100 * scale, 400 * scale, 150 * scale],
        "cell_boxes": [[v * scale for v in box] for box in row],
    }
    changes = cells._repair_band(
        grid, rows, [0], False, page, set(), 300,
        lambda cands: {0: (reread_line, {})},
        lambda r: "p1-l1",
    )
    assert changes == []
    # Even if supplied directly to _apply_repairs, '| 500‰' is treated as protected evidence.
    page_copy = {"page_number": 1, "lines": [dict(line_pt)]}
    cells._apply_repairs(page_copy, [({"p1-l0"}, [reread_line])])
    assert page_copy["lines"][0]["text"] == "| 500‰"


def test_projected_row_never_swallows_overhanging_minus_or_standalone_dash(monkeypatch):
    from app.extractors.ocr_lite import cells

    # Row covers y=20..100 at 300 DPI; page OCR has '−500' overhanging at y=2..52 and standalone '-' at y=10..12.
    row = [(10, 20, 120, 100), (120, 20, 240, 100)]
    grid = (Image.new("L", (300, 150), 255), [row], list, list)
    original = [
        {"text": "−500", "bbox": [25.0, 2.0, 65.0, 52.0], "_word_boxes": [[25.0, 2.0, 65.0, 52.0]],
         "confidence": 0.96, "word_confidences": [0.96]},
        {"text": "-", "bbox": [30.0, 10.0, 44.0, 12.0], "_word_boxes": [[30.0, 10.0, 44.0, 12.0]],
         "confidence": 0.98, "word_confidences": [0.98]},
    ]
    fake_cells = {
        (0, 0): [{"text": "500", "bbox": [0, 0, 40, 20], "word_confidences": [0.95]}],
        (0, 1): [{"text": "VNĐ", "bbox": [0, 0, 40, 20], "word_confidences": [0.95]}],
    }
    monkeypatch.setattr(cells, "_read_cells", lambda *a, **kw: ({(0, 0): True, (0, 1): True}, fake_cells))
    out = cells._read_projected(grid, 300, original, None, None, 1e12)
    texts = [line["text"] for line in out]
    assert "−500" in texts
    assert "-" in texts
    # Standalone '-' must also survive thin-line cleanup when another row is accepted.
    row2 = [(10, 100, 120, 180), (120, 100, 240, 180)]
    grid2 = (Image.new("L", (300, 220), 255), [row, row2], list, list)
    orig2 = [
        {"text": "-", "bbox": [30.0, 22.0, 44.0, 24.0], "_word_boxes": [[30.0, 22.0, 44.0, 24.0]],
         "confidence": 0.98, "word_confidences": [0.98]},
        {"text": "ok", "bbox": [30.0, 120.0, 80.0, 160.0], "_word_boxes": [[30.0, 120.0, 80.0, 160.0]],
         "confidence": 0.98, "word_confidences": [0.98]},
    ]
    assert not cells._is_rule_noise_line(orig2[0], orig2[0]["bbox"], 10.0)


def test_grid_detectors_reject_stacked_form_gaps_and_disjoint_scanline_strokes():
    import numpy as np
    from app.extractors.ocr_lite.cells import _grid_rows, _projected_rows

    # 1. Two stacked forms (x=100..3100 and x=200..3100) separated by a 108px gap with 3x21px vertical dashes.
    h_mask = np.zeros((700, 3200), dtype=bool)
    v_mask = np.zeros((700, 3200), dtype=bool)
    for y in (50, 130, 210):
        h_mask[y:y + 3, 100:3100] = True
    for x in (100, 1100, 2100, 3100):
        v_mask[50:213, x:x + 3] = True
    for y in (321, 401, 481):
        h_mask[y:y + 3, 200:3100] = True
    for x in (200, 1100, 2100, 3100):
        v_mask[321:484, x:x + 3] = True
    # Add three 21px vertical dash runs across the 108px gap (y=213..321).
    for x in (200, 1100, 2100, 3100):
        for dy in (10, 44, 78):
            v_mask[213 + dy:213 + dy + 21, x:x + 3] = True
    rows = _grid_rows(h_mask, v_mask, 300)
    assert len(rows) == 4  # Only the 4 legitimate rows; no 5th row across the gap.

    # 2. Five projected boundaries built from two scanlines with disjoint 230px strokes on a 600px page.
    h2 = np.zeros((400, 600), dtype=bool)
    v2 = np.zeros((400, 600), dtype=bool)
    for y in (40, 100, 160, 220, 280):
        h2[y, 20:250] = True
        h2[y + 1, 350:580] = True
    for x in (20, 160, 300, 440, 580):
        v2[40:282, x:x + 2] = True
    assert _projected_rows(h2, v2, 300, faint=False) == []


def test_refine_symbolic_skips_probe_when_ineligible_and_bounds_probe_timeout(monkeypatch):
    import time
    from app.extractors.ocr_lite import cells

    calls = []
    monkeypatch.setattr(cells, "_eng_available", lambda b, d, timeout=5.0: calls.append(timeout) or False)

    class DummyEngine:
        binary = "tesseract"
        tessdata_dir = None

    # Ineligible (wide tall Vietnamese prose crop): must NEVER probe _eng_available.
    big = Image.new("L", (450, 90), 255)
    cells._refine_symbolic_cells(
        {(0, 0): [{"text": "Điều khoản thanh toán hợp đồng", "confidence": 0.96, "word_confidences": [0.96]}]},
        {(0, 0): big},
        Image.new("L", (500, 120), 255),
        [[(0, 0, 450, 90)]],
        Path("/tmp"),
        DummyEngine(),
        300,
        time.monotonic() + 5.0,
        False,
    )
    assert calls == []

    # Tight deadline (1.1s remaining): must skip probe rather than overrun deadline.
    small = Image.new("L", (40, 28), 255)
    cells._refine_symbolic_cells(
        {(0, 0): [{"text": "|", "confidence": 0.4, "word_confidences": [0.4]}]},
        {(0, 0): small},
        Image.new("L", (100, 60), 255),
        [[(0, 0, 40, 28)]],
        Path("/tmp"),
        DummyEngine(),
        300,
        time.monotonic() + 1.1,
        False,
    )
    assert calls == []

    # Adequate deadline (3.0s remaining): probe timeout is strictly bounded <= 2.5s (never 20s).
    cells._refine_symbolic_cells(
        {(0, 0): [{"text": "|", "confidence": 0.4, "word_confidences": [0.4]}]},
        {(0, 0): small},
        Image.new("L", (100, 60), 255),
        [[(0, 0, 40, 28)]],
        Path("/tmp"),
        DummyEngine(),
        300,
        time.monotonic() + 3.0,
        False,
    )
    assert len(calls) == 1 and 0.5 <= calls[0] <= 2.6


def test_scan_quality_bench_disjoint_fonts_and_row_anchored_scorer():
    from experiments.scan_quality_bench import evaluate, generate

    dev_pool = set(generate.FONT_CANDIDATES["dev_serif"] + generate.FONT_CANDIDATES["dev_sans"])
    test_pool = set(generate.FONT_CANDIDATES["test_serif"] + generate.FONT_CANDIDATES["test_sans"])
    assert not (dev_pool & test_pool)

    # A detection of '145.000 -> 0' on unrelated row 99 must NOT be credited for K2.
    body = {
        "old_document": {"nodes": [{"node_id": "o0", "own_text": "K99 Khoản mục khác 145.000 USD"}]},
        "new_document": {"nodes": [{"node_id": "n0", "own_text": "K99 Khoản mục khác 0 USD"}]},
        "alignments": [{
            "category": "MODIFIED",
            "old_node_id": "o0",
            "new_node_id": "n0",
            "word_changes": [{
                "old_span": {"start": 19, "end": 26},
                "new_span": {"start": 19, "end": 20},
            }],
        }],
        "ocr_review": [],
    }
    changes = [{"page": 1, "label": "moved_from_k2", "old": "145.000", "new": "0", "row_anchor": "K2"}]
    res = evaluate.score_case(body, changes)
    assert res["tp"] == 0 and res["missed"] == 1 and res["fp"] == 1


def test_codex_round2_invariants_hardened(monkeypatch):
    import sys
    from types import SimpleNamespace
    import numpy as np
    from app.extractors.ocr_lite import cells as c
    from experiments.scan_quality_bench import evaluate, generate as g

    def line(text, p=.96, **kw):
        return dict(text=text, confidence=p, word_confidences=[p] * len(text.split()), **kw)

    # High #1: edge pipe on clean symbolic value cannot mutate value or swap accounting parens.
    assert not c._accept_symbolic([line("1/2|")], [line("1/3", .98)])
    assert not c._accept_symbolic([line("(500) 600|")], [line("500 (600)", .98)])
    assert c._accept_symbolic([line("1/2|")], [line("1/2", .98)])

    # High #2: NotoSerif-ExtraBoldItalic '11' never certifies as Roman II, and serif Roman never overrides digits.
    eb_italic = Path("/usr/share/fonts/truetype/noto/NotoSerif-ExtraBoldItalic.ttf")
    if eb_italic.is_file():
        im = Image.new("L", (140, 60), 255)
        ImageDraw.Draw(im).text((15, 5), "11", fill=0, font=ImageFont.truetype(str(eb_italic), 40))
        crop = c._symbolic_crop(im, (0, 0, 140, 60), im)
        eng = c._normalize_eng_reading(crop, [line("Il", .93)])
        assert not eng[0].get("_serif_roman")
    assert not c._accept_symbolic([line("11", .75)], [line("II", .93, _serif_roman=True)])

    # High #3: edge pipes in _border_corrupted_grid still protect exact tokens & words; unassigned cannot borrow.
    rows = [[(x, y, x + 100, y + 60) for x in (10, 110, 210)] for y in (40, 100)]
    hits = [(line("| |"), [10, 40, 310, 100], [])]
    for old, new in [("|500‰", "600‰"), ("|tổ", "toan")]:
        reads = {(0, 0): [line(new)]}
        assert not c._border_corrupted_grid(hits, {(0, 0): [line(old)]}, [], reads, reads, rows)
    reads = {(0, 1): [line("−500")]}
    assert not c._border_corrupted_grid(hits, {}, ["|−500"], reads, reads, rows)

    # High #4: paired repair cannot swap protected values across cells or drop protected tokens from noisy lines.
    grid = (Image.new("L", (320, 180), 255), rows, list, list)
    pt = lambda box: [v * 72 / 300 for v in box]
    src = line("500‰ | 700", id="p1-l0", bbox=pt([15, 45, 240, 70]),
               word_boxes=[pt([x, 50, x + 40, 65]) for x in (20, 80, 140)])
    dst = line("700\t500‰\t", id="p1-l1", bbox=pt([10, 40, 310, 100]),
               cell_boxes=list(map(pt, rows[0])))
    assert c._repair_band(grid, rows, [0], False, {"lines": [src]}, set(), 300,
                          lambda _: {0: (dst, {})}, lambda _: dst["id"]) == []
    page_move = {"lines": [dict(src)]}
    c._apply_repairs(page_move, [({src["id"]}, [dict(dst)])])
    assert page_move["lines"][0]["text"] == src["text"]
    page = {"lines": [dict(src, text="| 500‰ lI lI lI")]}
    c._apply_repairs(page, [({src["id"]}, [dict(dst, text="500%")])])
    assert page["lines"][0]["text"] == "| 500‰ lI lI lI"

    # High #5: projected rows protect 5px-overhanging minus, interior standalone '-', and per-cell minus.
    for text, bbox, second_cell in [
        ("−500", [25, 35, 55, 65], None),
        ("-", [25, 50, 45, 52], None),
        ("−500", [25, 22, 55, 65], "−500"),
    ]:
        reads = {(0, 0): [line("500", bbox=[0, 0, 40, 20])]}
        if second_cell:
            reads[0, 1] = [line(second_cell, bbox=[0, 0, 40, 20])]
        original = [line(text, bbox=bbox, _word_boxes=[bbox])]
        monkeypatch.setattr(c, "_read_cells", lambda *a, _r=reads, **kw: (_r, _r))
        out = c._read_projected(grid, 300, original, None, None, 1e12)
        assert any(item["text"] == text for item in out)

    # Medium #6: dark projection rejects disconnected fragments on a single scanline.
    h = np.zeros((700, 600), bool)
    v = h.copy()
    for y in (40, 100, 160, 220, 280, 340):
        h[y, 20:260] = h[y, 310:470] = True
    for x in (20, 160, 300, 440, 580):
        v[40:342, x:x + 2] = True
    assert c._projected_rows(h, v, 300) == []

    # Medium #8: probe never launches when deadline expires during eligibility scan.
    times = iter([0.0, 2.0])
    calls = []
    monkeypatch.setattr(c.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(c, "_symbolic_candidate", lambda *a: True)
    monkeypatch.setattr(c, "_eng_available", lambda *a, **kw: calls.append(1) or False)
    c._refine_symbolic_cells({}, {(0, 0): None}, None, [], Path("."), SimpleNamespace(binary="fake"), 300, 1.6, False)
    assert calls == []

    # Medium #9: word-boundary and change-line anchor matching reject K20 and K2-on-another-line.
    for prefix in ("K20 ", "K2 900\nK99 "):
        n = len(prefix)
        body = {
            f"{side}_document": {"nodes": [{"node_id": side, "own_text": prefix + val}]}
            for side, val in [("old", "125"), ("new", "130")]
        }
        body["alignments"] = [{
            "category": "MODIFIED", "old_node_id": "old", "new_node_id": "new",
            "word_changes": [{f"{side}_span": {"start": n, "end": n + 3} for side in ("old", "new")}],
        }]
        expected = {"label": "K2 edit", "old": "125", "new": "130", "row_anchor": "K2", "page": 1}
        assert evaluate.score_case(body, [expected])["tp"] == 0

    # Low #10: canonical path resolution catches aliased font overlap across splits.
    p = Path(g._resolve_font_path("dev_serif"))
    alias = f"{p.parent}/../{p.parent.name}/{p.name}"
    monkeypatch.setitem(g.FONT_CANDIDATES, "test_serif", [alias])
    with pytest.raises(RuntimeError):
        g.validate_disjoint_fonts(("dev", "test"))
    # Dev-only invocation must NOT abort when test fonts are absent on the host.
    monkeypatch.setitem(g.FONT_CANDIDATES, "test_serif", ["/nonexistent/missing.ttf"])
    g.validate_disjoint_fonts(("dev",))


def test_codex_round3_edge_cases_sealed(monkeypatch):
    import numpy as np
    from app.extractors.ocr_lite import cells as c, service as s
    from experiments.scan_quality_bench import evaluate

    def line(text, p=.96, **kw):
        return dict(text=text, confidence=p, word_confidences=[p] * len(text.split()), **kw)

    # Stale cache version bumped past ocr-lite-21.
    assert s.OCR_VERSION != "ocr-lite-21"

    # High #3: separate low-conf '|' debris token in same cell cannot disable exact-token check.
    rows = [[(x, y, x + 100, y + 60) for x in (10, 110, 210)] for y in (40, 100)]
    hits = [(line("| |"), [10, 40, 310, 100], [])]
    pw = {(0, 0): [line("|", .20), line("|500‰", .96)]}
    reads = {(0, 0): [line("600‰", .96)]}
    assert not c._border_corrupted_grid(hits, pw, [], reads, reads, rows)

    # High #4: line-box-only (no word_boxes) '500‰ | 700' -> '700\t500‰' is blocked by order preservation.
    pt = lambda box: [v * 72 / 300 for v in box]
    grid = (Image.new("L", (320, 180), 255), rows, list, list)
    src_no_wb = line("500‰ | 700", id="p1-l0", bbox=pt([15, 45, 240, 70]))
    dst = line("700\t500‰\t", id="p1-l1", bbox=pt([10, 40, 310, 100]),
               cell_boxes=list(map(pt, rows[0])))
    assert c._repair_band(grid, rows, [0], False, {"lines": [src_no_wb]}, set(), 300,
                          lambda _: {0: (dst, {})}, lambda _: dst["id"]) == []
    pg = {"lines": [dict(src_no_wb)]}
    c._apply_repairs(pg, [({src_no_wb["id"]}, [dict(dst)])])
    assert pg["lines"][0]["text"] == "500‰ | 700"

    # High #5a: standalone '-' cannot be satisfied by substring inside '-500'.
    reads_neg = {(0, 0): [line("-500", bbox=[0, 0, 40, 20])]}
    orig_dash = [line("-", .96, bbox=[25, 50, 45, 52], _word_boxes=[[25, 50, 45, 52]])]
    monkeypatch.setattr(c, "_read_cells", lambda *a, **kw: (reads_neg, reads_neg))
    out_dash = c._read_projected(grid, 300, orig_dash, None, None, 1e12)
    assert any(item["text"] == "-" for item in out_dash)

    # High #5b: 18px overhanging '−500' at 0.59 confidence must NOT become '500'.
    reads_500 = {(0, 0): [line("500", bbox=[0, 0, 40, 20])]}
    orig_low = [line("−500", .59, bbox=[25, 22, 55, 65], _word_boxes=[[25, 22, 55, 65]])]
    monkeypatch.setattr(c, "_read_cells", lambda *a, **kw: (reads_500, reads_500))
    out_low = c._read_projected(grid, 300, orig_low, None, None, 1e12)
    assert any(item["text"] == "−500" for item in out_low)

    # Medium #6: 360px + disconnected 160px across 562px span must yield 0 dark projected rows.
    h = np.zeros((700, 600), bool)
    v = h.copy()
    for y in (40, 100, 160, 220, 280, 340):
        h[y, 20:380] = h[y, 422:582] = True
    for x in (20, 160, 300, 440, 580):
        v[40:342, x:x + 2] = True
    assert c._projected_rows(h, v, 300) == []

    # Medium #9: page-1 K99 -> page-2 K2 and K99 insertion borrowing peer K2 must NOT score TP.
    body_cross_page = {
        "old_document": {"nodes": [{
            "node_id": "o", "own_text": "K99 125",
            "source_segments": [{"page": 1, "own_start": 0, "own_end": 7}],
        }]},
        "new_document": {"nodes": [{
            "node_id": "n", "own_text": "K2 130",
            "source_segments": [{"page": 2, "own_start": 0, "own_end": 6}],
        }]},
        "alignments": [{
            "category": "MODIFIED", "old_node_id": "o", "new_node_id": "n",
            "word_changes": [{"old_span": {"start": 4, "end": 7}, "new_span": {"start": 3, "end": 6}}],
        }],
        "ocr_review": [],
    }
    assert evaluate.score_case(body_cross_page, [
        {"label": "K2 edit", "old": "125", "new": "130", "row_anchor": "K2", "page": 1}
    ])["tp"] == 0

    body_insert = {
        "old_document": {"nodes": [{"node_id": "o", "own_text": "K2 900\nK99 "}]},
        "new_document": {"nodes": [{"node_id": "n", "own_text": "K2 900\nK99 130"}]},
        "alignments": [{
            "category": "MODIFIED", "old_node_id": "o", "new_node_id": "n",
            "word_changes": [{"old_span": None, "new_span": {"start": 11, "end": 14}}],
        }],
        "ocr_review": [],
    }
    assert evaluate.score_case(body_insert, [
        {"label": "K2 add", "old": "", "new": "130", "row_anchor": "K2", "page": 1}
    ])["tp"] == 0
