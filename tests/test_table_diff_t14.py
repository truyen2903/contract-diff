"""Regressions for content-based grid matching and sparse PDF tables."""

from itertools import permutations

import pytest

from app.engines import table_diff
from app.engines.alignment_budget import AlignmentBudget
from app.engines.clause_aligner import MatchingLevel, prepare
from test_table_diff_blitz import _compare, _text
from test_table_diff_t10 import HEADER, _document, _grids


def _table_node(tables, numbers=None):
    text = "Điều 1. Chi phí\n" + "\n\n".join(
        f"Bảng {number}\n{content}" for number, content in zip(numbers or range(1, len(tables) + 1), tables)
    )
    return next(node for node in _text(text)["nodes"] if node["table_grids"])


_X = "Mô tả | Đơn giá\nCốc | 100\nBình | 200\nHộp | 300\nKhay | 400"
_Y = "Mô tả | Đơn giá\nGhế | 10\nBàn | 20\nTủ | 30\nKệ | 40"
_Z = "Mô tả | Đơn giá\nCốc | 100\nBình | 250\nNắp | 900\nThìa | 55"


@pytest.mark.parametrize(("old", "new", "pairs"), [
    ((_X, _Y), (_Z, _X, _Y), [(0, 1), (1, 2)]),
    ((_X, _Y, _Z), (_Y, _Z), [(1, 0), (2, 1)]),
    ((_X, _Y), (_Y, _X), [(0, 1), (1, 0)]),
])
def test_grid_content_survives_table_renumbering(old, new, pairs):
    assert table_diff._pair_grids(_table_node(old), _table_node(new), AlignmentBudget()) == pairs


def test_equal_grid_content_follows_reordered_captions():
    old = _table_node((_X, _X))
    new = _table_node((_X, _X), (2, 1))
    assert table_diff._pair_grids(old, new, AlignmentBudget()) == [(0, 1), (1, 0)]


def test_numbered_caption_does_not_rescue_unrelated_grid():
    schedule = "Ngày | Tiến độ\nThứ hai | Lắp đặt\nThứ ba | Bàn giao"
    old, new = _table_node((_X,)), _table_node((schedule, _X))
    assert table_diff._pair_grids(old, new, AlignmentBudget()) == [(0, 1)]


def test_accent_fallback_folds_each_distinct_cell_once(monkeypatch):
    normalize = table_diff.unicodedata.normalize
    calls = []

    def record(form, value):
        if form == "NFD":
            calls.append(value)
        return normalize(form, value)

    monkeypatch.setattr(table_diff.unicodedata, "normalize", record)
    values = ["khay bạc", "tủ kính", "chậu gỗ", "tấm nhựa"]
    for _ in range(20):
        for left, right in permutations(values, 2):
            assert table_diff._cell_token_similarity(left, right) == 0.0
    assert sorted(calls) == sorted(values)


@pytest.mark.parametrize(("left", "right", "score"), [
    ("Chi phí khác", "Chi phi khac", 1.0),
    ("Chi phí khác", "Chi phi khác", 1.0),
    ("Động cơ điện", "Dong co dien", 1.0),
    ("động cơ điện", "dong co dien", 1.0),
    ("1.200", "1.500", 0.0),
    ("điện 220", "dien 110", 0.0),
])
def test_folded_cell_similarity(left, right, score):
    assert table_diff._cell_token_similarity(left, right) == score


def test_accent_only_unit_edit_is_visible():
    def document(unit):
        return _text(f"Điều 1. Yêu cầu\nSTT | Mô tả | Đơn vị\n1 | Cát | {unit}\n2 | Đá | kg")

    diff, = _compare(document("tấn"), document("tan"))
    modified, unchanged = diff["rows"]
    assert (modified["status"], unchanged["status"]) == ("MODIFIED", "UNCHANGED")
    cell, = modified["cell_diffs"]
    assert (cell["col_index_old"], cell["col_index_new"]) == (2, 2)
    assert cell["word_changes"]


def test_numbered_prose_preserves_boundary_between_same_header_tables():
    document = _document([
        (100, HEADER),
        (120, [(50, "1"), (150, "Khay"), (300, "100")]),
        (140, [(50, "2"), (150, "Cốc"), (300, "200")]),
        (160, [(50, "3. Bên B giao hàng đúng hạn")]),
        (180, [(50, "4. Bên A thanh toán đủ")]),
        (200, [(50, "5. Hai bên cam kết thi hành")]),
        (220, HEADER),
        (240, [(50, "3"), (150, "Hộp"), (300, "300")]),
        (260, [(50, "4"), (150, "Bình"), (300, "400")]),
    ])
    assert [len(grid["rows"]) for grid in _grids(document)] == [3, 3]


_FORM_HEADER = [
    (100, [(50, "STT"), (110, "Mô tả"), (260, "Chi phí")]),
    (120, [(240, "Số lượng"), (320, "Đơn giá"), (420, "Thành tiền")]),
    (140, [(50, "(1)"), (110, "(2)"), (240, "(3)"), (320, "(4)"), (420, "(5)")]),
]


def _form(items, *, caption="", tail=()):
    return _document([
        *([(80, [(50, caption)])] if caption else []),
        *_FORM_HEADER,
        *((160 + 20 * i, [(50, str(i + 1)), (110, name), *([(320, amount)] if amount else [])])
          for i, (name, amount) in enumerate(items)),
        *tail,
    ])


@pytest.mark.parametrize(("tail", "extra_rows"), [
    ([(50, "C")], 0),
    ([(50, "I")], 0),
    ([(50, "I.")], 1),
    ([(50, "II")], 1),
    ([(110, "Bên bán"), (420, "Bên mua")], 0),
    ([(110, "(Ký, ghi rõ họ tên)"), (420, "(Ký, ghi rõ họ tên)")], 0),
    ([(110, "Hà Nội"), (420, "2026")], 0),
    ([(110, "Tổng thanh toán"), (420, "300")], 1),
    ([(110, "Tổng Cộng"), (420, "2026")], 1),
])
def test_sparse_form_rejects_single_letters_and_footer_lines(tail, extra_rows):
    doc = _form([("Cốc", "100"), ("Bình", "200")], tail=[(200, tail)])
    grid, = _grids(doc)
    assert len(grid["rows"]) == 5 + extra_rows


@pytest.mark.parametrize(("caption", "old_items", "new_items"), [
    ("Bảng báo giá", [("Máy bơm", "100"), ("Ống thép", "200")], [("Tủ điện", "999"), ("Cáp điện", "888")]),
    ("Bảng báo giá", [("Máy bơm", ""), ("Ống thép", "")], [("Tủ điện", ""), ("Cáp điện", "")]),
    ("", [("Máy bơm", "100"), ("Ống thép", "200")], [("Máy bơm", "110"), ("Ống thép", "200")]),
])
def test_numbered_form_recovery_refuses_unrelated_or_uncaptioned_forms(caption, old_items, new_items):
    old, new = _form(old_items, caption=caption), _form(new_items, caption=caption)
    old_node, new_node = (
        next(node for node in doc["nodes"] if node["table_grids"]) for doc in (old, new)
    )
    budget = AlignmentBudget()
    for node in (old_node, new_node):
        assert table_diff.numbered_form_caption(node, budget) == caption.casefold()

    level = MatchingLevel(prepare(old["nodes"], "old"), prepare(new["nodes"], "new"), {}, budget)
    assert not level.matches

    level.score = lambda *args: pytest.fail("forms reached caption recovery scoring")
    level.recover_numbered_forms()
    assert not level.matches
    assert not level.recovery_gate_pairs
