"""Regressions for PDF table anchors and evidence-based table and row matching."""

from collections import Counter

import pytest

from app.engines.alignment_budget import AlignmentBudget
from app.engines.table_diff import _business_key_pairs, _cell_text, _cell_token_similarity, _pair_grids
from test_table_diff_blitz import _compare, _text
from test_table_diff_t10 import HEADER, _document, _grids


@pytest.mark.parametrize("label,x,joined", [
    ("II Phụ kiện giao kèm", 50, True),
    ("12a Phụ kiện giao kèm", 50, True),
    ("II Phụ kiện giao kèm", 70, False),
    ("Bảng số 2 Phụ kiện", 50, False),
])
def test_repeated_header_after_row_residue_and_note(label, x, joined):
    doc = _document([
        (100, HEADER),
        (120, [(50, "1"), (150, "Khay"), (300, "100")]),
        (140, [(50, "2"), (150, "Cốc"), (300, "200")]),
        (160, [(x, label)]),
        (180, [(50, "Ghi chú: Giao hàng theo đợt.")]),
        (200, HEADER),
        (220, [(50, "3"), (150, "Hộp"), (300, "300")]),
        (240, [(50, "4"), (150, "Bình"), (300, "400")]),
    ])
    assert [len(grid["rows"]) for grid in _grids(doc)] == ([5] if joined else [3, 3])


@pytest.mark.parametrize("old,new", [
    ("Bộ phận nguồn áp 220", "Bộ phận nguồn áp 110"),
    ("Động cơ đi kèm", "Dong co di kem"),
])
def test_single_content_cell_matches_an_edit(old, new):
    def document(value):
        return _text(f"Điều 1. Yêu cầu\nSTT | Mô tả\n1 | {value}\n2 | Hộp gốm")

    diff, = _compare(document(old), document(new))
    assert [row["status"] for row in diff["rows"]] == ["MODIFIED", "UNCHANGED"]
    cell, = diff["rows"][0]["cell_diffs"]
    assert (cell["col_index_old"], cell["col_index_new"]) == (1, 1)
    assert cell["word_changes"]


def test_accent_folding_does_not_equate_different_amounts():
    assert _cell_token_similarity("1.200", "1.500") == 0.0
    assert _cell_token_similarity("điện 220", "dien 110") == 0.0


def test_mieu_ta_is_a_business_key_label():
    def document(unit):
        return _document([
            (100, [(50, "STT"), (150, "Miêu tả"), (300, "Đơn vị"), (420, "Đơn giá")]),
            (120, [(50, "1"), (150, "Chuyến bay"), (300, unit)]),
            (140, [(50, "2"), (150, "Khách sạn"), (300, "đêm"), (420, "200")]),
        ])

    diff, = _compare(document("vé"), document("lượt"))
    assert [row["status"] for row in diff["rows"]] == ["MODIFIED", "UNCHANGED"]


def test_mieu_ta_can_anchor_a_two_column_geometry_header():
    def document(key):
        return _document([
            (100, [(50, "STT"), (150, "Miêu tả")]),
            (120, [(50, key), (150, "Chuyến bay")]),
            (140, [(50, "2"), (150, "Khách sạn")]),
        ])

    diff, = _compare(document("1"), document("1a"))
    assert diff["has_header"]
    assert [row["status"] for row in diff["rows"]] == ["MODIFIED", "UNCHANGED"]


@pytest.mark.parametrize("decoy_ordinal,expected", [("3b", [(0, 0)]), ("3", [])])
def test_duplicate_key_uses_only_a_unique_equal_ordinal(decoy_ordinal, expected):
    old = [("3", "liên lạc", "")]
    new = [("3.", "liên lạc", "200"), (decoy_ordinal, "liên lạc", "500")]
    assert _business_key_pairs(
        old, new, (1,), [2], [Counter(values) for values in zip(*old)],
        [Counter(values) for values in zip(*new)], label_key=True, ordinal_cols={0},
    ) == expected


@pytest.mark.parametrize("last_label,gap,expected_width", [
    ("Đơn giá", 6, 4), ("Đơn giá", 4, 4), ("Đơn giá", 3, 3), ("khuyến mại", 6, 3),
])
def test_fused_header_splits_only_into_recognized_labels(last_label, gap, expected_width):
    # "Số lượng" ends at x=238. The rightmost header alone establishes the extra column.
    body = [(120, "Cốc"), (200, "2")]
    doc = _document([
        (100, [(50, "STT"), (120, "Mô tả"), (200, "Số lượng"), (238 + gap, last_label)]),
        (120, [(50, "1"), *body]),
        (140, [(50, "2"), *body]),
    ])
    node = next(node for node in doc["nodes"] if node["table_grids"])
    grid, = node["table_grids"]
    assert grid["col_count"] == expected_width
    expected = ["Số lượng", last_label] if expected_width == 4 else [f"Số lượng {last_label}"]
    assert [_cell_text(node["own_text"], cell) for cell in grid["rows"][0]["cells"]] == ["STT", "Mô tả", *expected]


def test_numbered_captions_disambiguate_reordered_grids():
    def node(captions):
        doc = _text("Điều 1. Chi phí\n" + "\n\n".join(
            f"{caption}\nMô tả | Đơn giá\nCốc | 100\nBình | 200" for caption in captions
        ))
        return next(node for node in doc["nodes"] if len(node["table_grids"]) == 2)

    old = node(["BẢNG 1. Vật tư", "BẢNG SỐ 2. Vật tư"])
    new = node(["BẢNG 2. Vật tư", "BẢNG SỐ 1. Vật tư"])
    assert _pair_grids(old, new, AlignmentBudget()) == [(0, 1), (1, 0)]


def test_numbered_caption_does_not_pair_unrelated_grids():
    def node(text):
        return next(n for n in _text("Điều 1. Chi phí\n" + text)["nodes"] if n["table_grids"])

    old = node("Bảng 1. Vật tư\nMô tả | Đơn giá\nCốc | 100\nBình | 200")
    new = node("Bảng 1. Lịch\nNgày | Tiến độ\nThứ hai | Lắp đặt\nThứ ba | Bàn giao\n\n"
               "Bảng 2. Phụ kiện\nMô tả | Đơn giá\nCốc | 100\nBình | 200")
    assert _pair_grids(old, new, AlignmentBudget()) == [(0, 1)]


@pytest.mark.parametrize("numbered", [True, False])
def test_grouped_header_anchors_sparse_form_rows_and_excludes_prose(numbered):
    def document(price):
        return _document([
            (100, [(50, "STT"), (110, "Mô tả"), (260, "Chi phí")]),
            (120, [(240, "Số lượng"), (320, "Đơn giá"), (420, "Thành tiền")]),
            *([(140, [(50, "(1)"), (110, "(2)"), (240, "(3)"), (320, "(4)"), (420, "(5)")])]
              if numbered else []),
            (160, [(50, "1"), (110, "Cốc"), *([(320, price)] if price else [])]),
            (180, [(50, "2")]),
            (200, [(50, "3")]),
            (220, [(110, "Hộp"), (420, "Chờ duyệt")]),
            (240, [(50, "Hồ sơ này được lập để phục vụ công tác xét duyệt")]),
        ])

    old, new = document(""), document("240")
    for doc in (old, new):
        grid, = _grids(doc)
        assert grid["col_count"] == 5
        assert len(grid["rows"]) == (7 if numbered else 6)
    diff, = _compare(old, new)
    assert [row["status"] for row in diff["rows"]] == ["MODIFIED", "UNCHANGED", "UNCHANGED", "UNCHANGED"]
    cell, = diff["rows"][0]["cell_diffs"]
    assert (cell["col_index_old"], cell["col_index_new"]) == (3, 3)


def test_numbered_template_pairs_described_slots_but_leaves_unlabelled_placeholder_unpaired():
    header = [
        (100, [(50, "STT"), (115, "Mô tả"), (255, "Chi phí")]),
        (120, [(220, "Số lượng"), (300, "Đơn giá"), (390, "Thành tiền")]),
        (140, [(50, "(1)"), (115, "(2)"), (220, "(3)"), (300, "(4)"), (390, "(5)")]),
    ]
    old = _document([
        (80, [(50, "Biểu báo giá linh kiện")]), *header,
        (160, [(50, "1"), (115, "Linh kiện A")]),
        (180, [(50, "2"), (115, "Linh kiện B")]),
        (200, [(50, "n"), (115, "...")]),
    ])
    new = _document([
        (80, [(50, "Biểu báo giá linh kiện")]), *header,
        (160, [(50, "1"), (115, "Hộp điều khiển"), (220, "1"), (300, "220"), (390, "220")]),
        (169, [(115, "tự động"), (390, "đồng")]),
        (180, [(50, "2"), (115, "Máy quạt"), (220, "2"), (300, "150"), (390, "300")]),
        (200, [(50, "3"), (115, "Tấm lọc"), (220, "2"), (300, "100"), (390, "200")]),
        (220, [(115, "Ghi chú: xem báo giá"), (390, "2026")]),
    ])
    diff, = _compare(old, new)
    assert [(r["old_row_index"], r["new_row_index"], r["status"]) for r in diff["rows"]] == [
        (0, 0, "MODIFIED"), (1, 1, "MODIFIED"), (2, None, "DELETED"), (None, 2, "ADDED"),
    ]
    assert {c["col_index_new"] for c in diff["rows"][0]["cell_diffs"]} == {1, 2, 3, 4}
    grid, = _grids(new)
    assert all(grid["rows"][3]["cells"][col].get("continuation_spans") for col in (1, 4))
