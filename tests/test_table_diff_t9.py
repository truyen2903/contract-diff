"""Regressions for paired PDF headers and row-local numeric review."""

from pathlib import Path

import pytest

from app.core.jobs import compare_structured_pdf_files
from app.engines.review_priority import PRIORITY_RANK
from app.parsers.contract_parser import parse_contract_pages
from test_table_diff_blitz import _compare, _pdf_page, _text


def _geometry_document(rows):
    lines = [(100 + 20 * i, list(zip((50, 200, 350), row))) for i, row in enumerate(rows)]
    return parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")


@pytest.mark.parametrize(("old_header", "new_header"), [
    (("Tên hàng", "Vật liệu", "Khối lượng"), ("Tên hàng", "Chất liệu", "Trọng lượng")),
    (("Tên hàng", "ĐVT", "Đơn giá"), ("Component", "Material", "Weight")),
])
def test_pdf_header_rename_keeps_column_mapping(old_header, new_header):
    body = [("Ống dẫn", "Thép", "100"), ("Vòng đệm", "Cao su", "200"), ("Khớp nối", "Nhôm", "300")]
    diff, = _compare(_geometry_document([old_header, *body]), _geometry_document([new_header, *body]))
    assert diff["has_header"]
    assert [(c["old_col"], c["new_col"], c["old_header"], c["new_header"]) for c in diff["columns"]] == [
        (i, i, old_label, new_label) for i, (old_label, new_label) in enumerate(zip(old_header, new_header))
    ]
    assert [(row["old_row_index"], row["new_row_index"], row["status"]) for row in diff["rows"]] == [
        (i, i, "UNCHANGED") for i in range(3)
    ]


def test_pdf_fragment_does_not_inherit_header_from_the_other_side():
    header = ("Hạng mục", "ĐVT", "Ghi chú")
    body = [("Ống dẫn", "Mét", "Thép"), ("Vòng đệm", "Bộ", "Cao su"), ("Khớp nối", "Cái", "Nhôm")]
    diff, = _compare(_geometry_document([header, *body]), _geometry_document(body))
    assert diff["has_header"]
    assert all(c["new_header"] is None for c in diff["columns"])
    assert [(r["old_row_index"], r["new_row_index"], r["status"]) for r in diff["rows"]] == [
        (i, i, "UNCHANGED") for i in range(3)
    ]


def test_delivery_pdf_attributes_numeric_warning_to_the_row_with_the_quantity_edit():
    folder = Path(__file__).resolve().parents[1] / "experiments/blitz/pairs/10-giao-nhan"
    result = compare_structured_pdf_files(folder / "old.pdf", folder / "new.pdf")
    rows = {row["row_key"]: row for alignment in result["alignments"]
            for table in alignment.get("table_diffs", ()) for row in table["rows"]}

    for key, status, priority in [("Gioăng cao su", "UNCHANGED", "LOW"),
                                  ("Bu lông neo", "MOVED", "MEDIUM"),
                                  ("Sơn chống gỉ", "MOVED", "MEDIUM")]:
        row = rows[key]
        assert (row["status"], row["cell_diffs"]) == (status, [])
        assert (row["review_priority"], "UNEXPLAINED_NUMBER_CHANGE" in row["warnings"]) == (priority, False)

    changed = rows["Vải địa kỹ thuật"]
    assert changed["status"] == "MODIFIED"
    assert changed["review_priority"] == "HIGH"
    assert "UNEXPLAINED_NUMBER_CHANGE" in changed["warnings"]
    cell, = changed["cell_diffs"]
    assert cell["column_header"] == "Khối lượng"


@pytest.mark.parametrize(("before", "after", "warning"), [
    ("-30", "-35", "UNEXPLAINED_NUMBER_CHANGE"),
    ("-30%", "-35%", "CRITICAL_PRIORITY_CHANGE"),
    ("30 triệu đồng", "35 triệu đồng", "CRITICAL_PRIORITY_CHANGE"),
])
def test_numeric_edit_in_moved_row_remains_high_priority(before, after, warning):
    old = _text(f"Điều 1. Bảng giá\nMã | Mô tả | Đơn giá\nA1 | Khay | 10\nB2 | Hộp | 20\nC3 | Cốc | {before}")
    new = _text(f"Điều 1. Bảng giá\nMã | Đơn giá | Mô tả\nC3 | {after} | Cốc\nA1 | 10 | Khay\nB2 | 20 | Hộp")
    diff, = _compare(old, new)
    moved = next(row for row in diff["rows"] if row["row_key"] == "C3")
    assert moved["status"] == "MOVED_AND_MODIFIED"
    assert PRIORITY_RANK[moved["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert warning in moved["warnings"]
