"""Regressions for PDF table continuation and wrapped cell text."""

import pytest

from app.parsers.contract_parser import parse_contract_pages
from test_table_diff_blitz import _compare, _pdf_page


HEADER = [(50, "STT"), (150, "Mô tả"), (300, "Đơn giá")]


def _document(lines):
    return parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")


def _grids(document):
    return [grid for node in document["nodes"] for grid in node["table_grids"]]


@pytest.mark.parametrize("caption,restart,joined", [
    ([], False, True),
    (["Ghi chú: Giao hàng theo đợt."], False, True),
    (["Tiến độ thanh toán", "Áp dụng cho giai đoạn kế tiếp."], False, False),
    (["Giai đoạn kế tiếp"], True, False),
])
def test_same_page_repeated_header_respects_caption_boundary(caption, restart, joined):
    document = _document([
        (100, HEADER),
        (120, [(50, "1"), (150, "Khay"), (300, "100")]),
        (140, [(50, "2"), (150, "Cốc"), (300, "200")]),
        *((160 + 20 * i, [(50, line)]) for i, line in enumerate(caption)),
        (200, HEADER),
        (220, [(50, "1" if restart else "3"), (150, "Hộp"), (300, "300")]),
        (240, [(50, "2" if restart else "4"), (150, "Bình"), (300, "400")]),
    ])
    grids = _grids(document)
    if joined:
        grid, = grids
        assert len(grid["panel_spans"]) == 2
        assert len(grid["rows"]) == 5
    else:
        assert [len(grid["rows"]) for grid in grids] == [3, 3]


def test_thirteen_point_wrap_keeps_header_and_body_continuations():
    document = _document([
        (100, HEADER),
        (113, [(300, "(1)")]),
        (130, [(50, "1"), (150, "Khay"), (300, "100")]),
        (143, [(150, "bằng tre")]),
        (160, [(50, "2"), (150, "Cốc"), (300, "200")]),
        (180, [(50, "3"), (150, "Hộp"), (300, "300")]),
    ])
    grid, = _grids(document)
    assert len(grid["rows"]) == 4
    header, first, second, _ = grid["rows"]
    assert len(header["cells"][2]["continuation_spans"]) == 1
    assert len(first["cells"][1]["continuation_spans"]) == 1
    assert "continuation_spans" not in second["cells"][1]


def test_sparse_page_continuation_keeps_full_width_and_pairs_numeric_edit():
    header = [*HEADER, (400, "Số lượng"), (500, "Thành tiền")]

    def document(price, quantity_on_second_page):
        return parse_contract_pages([
            _pdf_page(1, [
                (680, header),
                (700, [(50, "1"), (150, "Khay"), (300, "100"), (400, "2"), (500, "200")]),
                (720, [(50, "2"), (150, "Cốc"), (300, "200"), (400, "2"), (500, "400")]),
            ]),
            _pdf_page(2, [
                (100, [(50, "3"), (150, "Hộp"), (300, price), *quantity_on_second_page]),
                (120, [(50, "4"), (150, "Bình"), (300, "400"), *quantity_on_second_page]),
            ]),
        ], "PDF_DIGITAL")

    old = document("300", [(400, "2")])
    new = document("350", [])
    for parsed in (old, new):
        grid, = _grids(parsed)
        assert grid["col_count"] == 5
        assert len(grid["rows"]) == 5
    diff, = _compare(old, new)
    assert diff["table_status"] == "COMPLETE"
    assert len(diff["rows"]) == 4
    edits = [cell for row in diff["rows"] for cell in row["cell_diffs"]]
    assert [(c["col_index_old"], c["col_index_new"]) for c in edits] == [(2, 2), (3, 3), (3, 3)]


@pytest.mark.parametrize("prefix,suffix,changed_suffix", [
    ("AST/", "GOT", "GPT"),
    ("P-", "100", "110"),
])
def test_wrap_spacing_does_not_hide_cell_edits(prefix, suffix, changed_suffix):
    def document(value, wrapped):
        lines = [
            (100, HEADER),
            (120, [(50, "1"), (150, "Thuốc thử định lượng " + (prefix if wrapped else prefix + value)),
                   (300, "100")]),
        ]
        if wrapped:
            lines.append((130, [(150, value)]))
        lines.extend([
            (150, [(50, "2"), (150, "Cốc"), (300, "200")]),
            (170, [(50, "3"), (150, "Hộp"), (300, "300")]),
        ])
        return _document(lines)

    old = document(suffix, False)
    same, = _compare(old, document(suffix, True))
    changed, = _compare(old, document(changed_suffix, True))
    assert all(not row["cell_diffs"] for row in same["rows"])
    edits = [cell for row in changed["rows"] for cell in row["cell_diffs"]]
    assert [(c["col_index_old"], c["col_index_new"]) for c in edits] == [(1, 1)]


def test_staggered_baselines_keep_cells_in_physical_rows():
    header = [*HEADER, (400, "Số lượng")]
    document = _document([
        (100, [header[0], header[2]]),
        (103, [header[1], header[3]]),
        (130, [(50, "1"), (300, "100")]),
        (133, [(150, "Khay"), (400, "2")]),
        (160, [(150, "Cốc"), (400, "5")]),
        (163, [(50, "2"), (300, "200")]),
    ])
    grid, = _grids(document)
    node, = (node for node in document["nodes"] if node.get("table_grids"))
    assert [[node["own_text"][cell["span"]["start"]:cell["span"]["end"]]
             for cell in row["cells"]] for row in grid["rows"]] == [
        ["STT", "Mô tả", "Đơn giá", "Số lượng"],
        ["1", "Khay", "100", "2"],
        ["2", "Cốc", "200", "5"],
    ]


def test_header_anchors_split_tight_cell_gap_before_sparse_row_admission():
    document = _document([
        (100, HEADER),
        (125, [(50, "1"), (150, "Khay" * 7 + "x"), (300, "100")]),
        (150, [(50, "2"), (150, "Cốc")]),
        (175, [(50, "3"), (150, "Hộp"), (300, "300")]),
    ])
    grid, = _grids(document)
    assert len(grid["rows"]) == 4
    node, = (node for node in document["nodes"] if node.get("table_grids"))
    price = grid["rows"][1]["cells"][2]["span"]
    assert node["own_text"][price["start"]:price["end"]] == "100"
    blank = grid["rows"][2]["cells"][2]["span"]
    assert blank["start"] == blank["end"]
