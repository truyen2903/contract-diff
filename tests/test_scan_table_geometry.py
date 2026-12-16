from copy import deepcopy
from io import BytesIO

from PIL import Image, ImageDraw

from app.engines.alignment_budget import AlignmentBudget
from app.engines.table_diff import _pair_grids, _registered_ocr_axes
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


def _grids(panels):
    texts, lines = [], []
    offset = 0
    starts = []
    for top, x_delta in panels:
        for i, (text, cuts) in enumerate((
            ("Điều 5 | Lô hàng", [10, 190]),
            ("Mã\tHạng mục chung\tGiá trị", [10, 42, 145, 190]),
            ("K32\tKho lạnh\t3,5%\t-6.420", [10, 42, 102, 145, 190]),
            ("K33\tCổng phụ\tĐược giao\t€ 6.420", [10, 42, 102, 145, 190]),
        )):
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


def test_boundary_guard_preserves_visible_ink_outside_table_crop():
    image = Image.new("L", (200, 175), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 68, 75, 82), fill=0)
    table = (20, 60, 180, 165)
    expanded_word = (38, 34, 80, 84)
    assert not _has_ink_outside(image, expanded_word, table, 5)
    draw.rectangle((42, 38, 59, 47), fill=0)
    assert _has_ink_outside(image, expanded_word, table, 5)
