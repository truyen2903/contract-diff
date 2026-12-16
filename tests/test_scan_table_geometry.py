from copy import deepcopy
from io import BytesIO
from time import monotonic

import pytest
from PIL import Image, ImageDraw

from app.engines.alignment_budget import AlignmentBudget
from app.engines.table_diff import _pair_grids, _registered_ocr_axes
from app.extractors.ocr_lite import cells
from app.extractors.ocr_lite.cells import _has_ink_outside, table_grid
from app.parsers.contract_parser import _detect_table_grids


def test_dashed_and_solid_panels_survive_resampling_and_skew():
    image = Image.new("L", (960, 880), 255)
    draw = ImageDraw.Draw(image)

    def dashed(a, b, ink):
        (x, y), (end_x, end_y) = a, b
        dx, dy = int(x != end_x), int(y != end_y)
        for step in range(0, max(end_x-x, end_y-y), 36):
            stop = min(step+23, max(end_x-x, end_y-y))
            draw.line((x+dx*step, y+dy*step, x+dx*stop, y+dy*stop), fill=ink, width=3)

    for top, ink in ((40, 188), (484, 25)):
        for y in (top, top+82, top+166, top+261):
            if top < 100:
                dashed((85, y), (855, y), ink)
            else:
                draw.line((85, y, 855, y), fill=ink, width=8)
        for x in (85, 250, 561, 855):
            start = top+82 if x == 250 and top < 100 else top
            if top < 100:
                dashed((x, start), (x, top+261), ink)
            else:
                draw.line((x, start, x, top+261), fill=ink, width=8)

    small = image.resize((541, 496), Image.Resampling.LANCZOS)
    small = small.rotate(.61, Image.Resampling.BICUBIC, fillcolor=255)
    jpeg = BytesIO()
    small.save(jpeg, format="JPEG", quality=65)
    perturbed = Image.open(jpeg).resize(image.size, Image.Resampling.BICUBIC)
    for raster in (image, perturbed):
        _, rows, _, _ = table_grid(raster, 300)
        assert [len(row) for row in rows] == [2, 3, 3, 3, 3, 3]
        assert abs(rows[0][0][1]-40) < 12
        assert abs(rows[3][0][1]-484) < 12


def _grids(panels, *, rectangular=False):
    texts, lines = [], []
    offset = 0
    starts = []
    for top, x_delta in panels:
        rows = (
            ("Điều 5 | Lô hàng", [10, 190]),
            ("Mã\tHạng mục chung\tGiá trị", [10, 42, 145, 190]),
            ("K32\tKho lạnh\t3,5%\t-6.420", [10, 42, 102, 145, 190]),
            ("K33\tCổng phụ\tĐược giao\t€ 6.420", [10, 42, 102, 145, 190]),
        )
        if rectangular:
            rows = (
                ("Mã\tHạng mục\tGiá trị", [10, 42, 145, 190]),
                ("K32\tKho lạnh\t-6.420", [10, 42, 145, 190]),
                (f"K33\tCổng phụ\t€ {6400 + top}", [10, 42, 145, 190]),
            )
        for i, (text, cuts) in enumerate(rows):
            boxes = [[x_delta+a+1, top+i*20+1, x_delta+b-1, top+(i+1)*20-1]
                     for a, b in zip(cuts, cuts[1:])]
            lines.append({"_ocr_cell_row": boxes, "text": text, "page_number": 1})
            texts.append(text)
            starts.append(offset)
            offset += len(text)+1
    text = "\n".join(texts)
    grids, warnings = _detect_table_grids({"node_type": "ARTICLE"}, lines, starts, text, "PDF_DIGITAL", None)
    assert not warnings
    return {"own_text": text, "table_grids": grids}


def test_scan_grid_keeps_full_and_partial_merges_as_one_table():
    node = _grids([(100, 0)])
    grid, = node["table_grids"]
    assert grid["col_count"] == 4
    values = [[node["own_text"][cell["span"]["start"]:cell["span"]["end"]]
               for cell in row["cells"]] for row in grid["rows"]]
    assert values == [
        ["Điều 5 | Lô hàng", "", "", ""],
        ["Mã", "Hạng mục chung", "", "Giá trị"],
        ["K32", "Kho lạnh", "3,5%", "-6.420"],
        ["K33", "Cổng phụ", "Được giao", "€ 6.420"],
    ]


def test_registers_grid_axes_and_pairs_ambiguous_panels_using_geometry():
    old = _grids([(100, 0), (270, 0)])
    new = _grids([(274, 2), (104, 2)])
    assert _pair_grids(old, new, AlignmentBudget()) == [(0, 1), (1, 0)]
    a, b = old["table_grids"][0], new["table_grids"][1]
    positions = [(i, i) for i in range(4)]
    assert _registered_ocr_axes(a, b) == (positions, positions)
    moved = deepcopy(b)
    moved["ocr_geometry"]["page"] = 2
    assert _registered_ocr_axes(a, moved) == ((), ())


def test_pairs_nearly_identical_rectangular_tables_side_by_side():
    old = _grids([(100, 0), (101, 210)], rectangular=True)
    new = _grids([(103, 212), (102, 2)], rectangular=True)
    assert _pair_grids(old, new, AlignmentBudget()) == [(0, 1), (1, 0)]
    left, right = old["table_grids"]
    assert left["ocr_geometry"]["bounds"][2] < right["ocr_geometry"]["bounds"][0]
    positions = [(0, 0), (1, 1), (2, 2)]
    assert _registered_ocr_axes(left, new["table_grids"][1]) == (positions, positions)


def test_boundary_guard_preserves_visible_ink_outside_table_crop():
    image = Image.new("L", (200, 175), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 68, 75, 82), fill=0)
    table = (20, 60, 180, 165)
    expanded_word = (38, 34, 80, 84)
    assert not _has_ink_outside(image, expanded_word, table, 5)
    draw.rectangle((42, 38, 59, 47), fill=0)
    assert _has_ink_outside(image, expanded_word, table, 5)


def test_recovery_rejects_a_rule_inside_a_cell():
    image = Image.new("L", (360, 320), 255)
    rows = [[(25, y, 125, y+35), (135, y, 290, y+35)] for y in (20, 65, 170, 215)]
    ImageDraw.Draw(image).line((140, 38, 285, 38), fill=0, width=2)
    regions = [region for _, region in cells._candidate_regions(image, rows, 300)]
    assert regions == [rows[2:]]


def test_recovery_keeps_legacy_amount_where_candidate_loses_minus_sign(monkeypatch):
    image = Image.new("L", (360, 320), 255)
    rows = [[(25, y, 125, y+35), (135, y, 290, y+35)] for y in (20, 65, 170, 215)]

    def line(text, bbox):
        return {"text": text, "bbox": bbox, "confidence": .98,
                "_word_boxes": [bbox], "word_confidences": [.98]}

    amount = line("-100", (30, 25, 90, 45))
    anchor = line("-100\t", (25, 20, 290, 55))
    anchor["cell_boxes"] = rows[0]
    other = line("250", (30, 175, 90, 195))

    def grid(source, dpi):
        return source, rows, tuple, tuple

    def readings(image, boxes, dpi, engine, value_engine, cutoff, *, retry):
        value = "100" if boxes[0][0][1] < 100 else "250"
        by_cell = {(0, 0): [line(value, boxes[0][0])], (1, 0): [line("Tổng", boxes[1][0])]}
        return dict.fromkeys(by_cell, image), by_cell

    monkeypatch.setattr(cells, "table_grid", grid)
    monkeypatch.setattr(cells, "_read_cells", readings)
    result = cells._read_recovery(image, 300, [amount, other], [anchor, other], None, None, monotonic()+30)
    assert result[0] is anchor
    assert [item["text"] for item in result] == ["-100\t", "250\t", "Tổng\t"]


@pytest.mark.parametrize("confidence", [.89, .90])
@pytest.mark.parametrize(("page", "crop"), [
    ("-424.790", "424.790"), ("424.790-", "424.790"),
    ("(424.790)", "424.790"), ("424.790", "424.799"),
    ("€", "$"), ("3,5%", "3,5"), ("đ", "d"),
    ("Không chịu", "chịu"), ("chịu", "Không chịu"), ("thuế", "thuê"),
])
def test_grid_agreement_protects_meaning_independent_of_confidence(page, crop, confidence):
    words = {(0, 0): [{"text": word, "word_confidences": [confidence]} for word in page.split()]}
    assert not cells._grid_agrees(words, {(0, 0): [{"text": crop}]})
    assert cells._grid_agrees(words, {(0, 0): [{"text": page}]})


@pytest.mark.parametrize("confidence", [.89, .90])
@pytest.mark.parametrize(("before", "after"), [("-424.790", "424.790"), ("Không", "Có"), ("thuế", "thuê")])
@pytest.mark.parametrize("assigned", [True, False])
def test_recovery_keeps_page_reading_when_cell_disagrees(monkeypatch, before, after, confidence, assigned):
    image = Image.new("L", (360, 220), 255)
    rows = [[(25, y, 145, y+35), (155, y, 290, y+35)] for y in (20, 65)]
    bbox = (35, 26, 135, 48) if assigned else (100, 26, 200, 48)
    page = [{"text": before, "bbox": bbox, "_word_boxes": [bbox], "word_confidences": [confidence]}]
    readings = {(0, 0): [{"text": after, "bbox": rows[0][0], "word_confidences": [.99]}]}
    monkeypatch.setattr(cells, "table_grid", lambda source, dpi: (source, rows, tuple, tuple))
    monkeypatch.setattr(cells, "_read_cells", lambda *args, **kwargs: (readings, readings))
    assert cells._read_recovery(image, 300, page, page, None, None, monotonic()+30) == page
