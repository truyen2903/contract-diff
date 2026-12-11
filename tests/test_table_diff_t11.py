"""Regression coverage for PDF table boundaries and physical rows."""

import pytest

from test_table_diff_blitz import _compare, build_result
from test_table_diff_t10 import HEADER, _document, _grids


def _row(y, key, description, price):
    return y, [(50, key), (150, description), (300, price)]


@pytest.mark.parametrize("label,x,dy", [
    ("Trang 2/5", 500, 3),
    ("Cộng 600", 400, 0),
    ("Kiểm tra", 250, 2),
])
def test_overlapping_non_cell_preserves_last_row_and_high_priority_price_edit(label, x, dy):
    def document(price):
        return _document([
            (100, HEADER),
            _row(120, "1", "Khay", "100"),
            _row(140, "2", "Cốc", "200"),
            _row(160, "3", "Hộp", price),
            (160 + dy, [(x, label)]),
        ])

    old, new = document("300"), document("350")
    for parsed in (old, new):
        grid, = _grids(parsed)
        assert grid["col_count"] == 3
        assert len(grid["rows"]) == 4
    diff, = _compare(old, new)
    assert [row["status"] for row in diff["rows"]] == ["UNCHANGED", "UNCHANGED", "MODIFIED"]
    cell, = diff["rows"][-1]["cell_diffs"]
    assert (cell["col_index_old"], cell["col_index_new"]) == (2, 2)
    assert build_result(old, new)["alignments"][0]["review_priority"] == "HIGH"


def _closely_spaced_rows(dy, detail):
    y = 120 + (dy if detail else 0)
    return _document([
        (100, HEADER),
        _row(120, "1", "Khay", "100"),
        *([(y, detail)] if detail else []),
        _row(y + 20, "2", "Cốc", "200"),
        _row(y + 40, "3", "Hộp", "300"),
        _row(y + 60, "4", "Bình", "400"),
    ])


@pytest.mark.parametrize("dy", [13, 15])
@pytest.mark.parametrize("new_price,statuses", [
    (None, ["DELETED"]),
    ("260", ["DELETED", "ADDED"]),
    ("-250", ["DELETED", "ADDED"]),
])
def test_tight_detail_row_is_independent_of_preceding_row(dy, new_price, statuses):
    old = _closely_spaced_rows(dy, [(50, "1a"), (300, "250")])
    new = _closely_spaced_rows(dy, [(50, "1a"), (300, new_price)] if new_price else [])
    diff, = _compare(old, new)
    assert diff["rows"][0]["status"] == "UNCHANGED"
    assert [row["status"] for row in diff["rows"] if row["status"] != "UNCHANGED"] == statuses
    grid, = _grids(old)
    assert len(grid["rows"]) == 6


@pytest.mark.parametrize("detail", [
    [(50, "1a")],
    [(150, "Phụ kiện"), (300, "250")],
])
def test_tight_sparse_row_with_own_key_or_price_is_kept(detail):
    grid, = _grids(_closely_spaced_rows(14, detail))
    assert len(grid["rows"]) == 6
    assert all("continuation_spans" not in cell for cell in grid["rows"][1]["cells"])


def _panels(captions, keys, price="400"):
    header = [(50, "Mã"), *HEADER[1:]]
    return _document([
        (100, header),
        _row(120, "A1", "Khay", "100"),
        _row(140, "A2", "Cốc", "200"),
        *[(160 + i * 20, [(50, caption)]) for i, caption in enumerate(captions)],
        (200 if captions else 160, header),
        _row(220, keys[0], "Hộp", "300"),
        _row(240, keys[1], "Bình", price),
    ])


@pytest.mark.parametrize("captions,keys,joined", [
    (["Bảng B: phụ lục"], ("A1", "A2"), False),
    (["Phụ lục B"], ("A3", "A4"), False),
    (["B. Đợt giao hàng"], ("A3", "A4"), False),
    (["Danh Sách Phụ Kiện"], ("A3", "A4"), False),
    (["Bảng B", "Đợt giao hàng thứ hai"], ("A3", "A4"), False),
    ([], ("A1", "A2"), False),
    (["Ghi chú: Giao hàng theo đợt."], ("A3", "A4"), True),
    (["(tiếp theo)"], ("A3", "A4"), True),
    (["Bảng đơn giá (tiếp theo)"], ("A3", "A4"), True),
])
def test_same_page_repeated_header_respects_title_and_key_restart(captions, keys, joined):
    old, new = _panels(captions, keys), _panels(captions, keys, "450")
    assert [len(grid["rows"]) for grid in _grids(old)] == ([5] if joined else [3, 3])
    diffs = _compare(old, new)
    assert len(diffs) == (1 if joined else 2)
    assert [[row["status"] for row in diff["rows"]] for diff in diffs] == (
        [["UNCHANGED", "UNCHANGED", "UNCHANGED", "MODIFIED"]] if joined
        else [["UNCHANGED", "UNCHANGED"], ["UNCHANGED", "MODIFIED"]]
    )


def test_numbered_subsection_continues_after_a_prose_note_and_repeated_header():
    grid, = _grids(_document([
        (100, HEADER),
        _row(120, "1", "Khay", "100"),
        _row(140, "2", "Cốc", "200"),
        (160, [(50, "II"), (150, "Phụ kiện")]),
        (180, [(50, "Hàng hóa phải phù hợp với quy cách đã nêu.")]),
        (200, HEADER),
        _row(220, "1", "Hộp", "300"),
        _row(240, "2", "Bình", "400"),
    ]))
    assert len(grid["panel_spans"]) == 2
    assert len(grid["rows"]) == 6
