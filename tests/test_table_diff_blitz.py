"""Regression cases for the BLITZ table-diff failure modes."""

from app.engines.compact_alignment import build_result
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response


def _pdf_page(number, lines):
    text, boxes, words = [], [], []
    for y, cells in lines:
        parts = []
        for x, cell in cells:
            for token in cell.split():
                end = x + 5 * len(token)
                parts.append((token, x, end))
                x = end + 3
        text.append(" ".join(token for token, _, _ in parts))
        boxes.append({"x0": parts[0][1], "x1": parts[-1][2], "top": y, "bottom": y + 10})
        words.append(parts if len(cells) > 1 else None)
    return {"page_number": number, "text": "\n".join(text), "width": 600, "height": 800,
            "line_boxes": boxes, "line_words": words}


def _compare(old, new):
    result = build_result(old, new)
    serialize_structured_response(StructuredComparisonResponse.model_validate(result))
    return [diff for pair in result["alignments"] for diff in pair.get("table_diffs", ())]


def _text(text):
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


def test_geometry_preserves_columns_through_blanks_and_wrapping():
    def document(wrapped, price):
        lines = [(100, [(50, "Điều 1. Bảng giá")]),
                 (120, [(50, "Mã"), (150, "Mô tả"), (300, "Đơn giá")]),
                 (140, [(50, "A1"), (150, "Khay tre"), (300, "100")]),
                 (160, [(50, "A2"), (300, "200")]),
                 (180, [(50, "A3"), (150, "Khay" if wrapped else "Khay gốm"), (300, price)])]
        if wrapped:
            lines.append((190, [(150, "gốm")]))
        lines.append((210, [(50, "A4"), (150, "Hộp mây"), (300, "400")]))
        return parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")

    old, new = document(False, "300"), document(True, "350")
    for document_tree in (old, new):
        grid, = document_tree["nodes"][0]["table_grids"]
        assert len(grid["rows"]) == 5
        blank = grid["rows"][2]["cells"][1]["span"]
        assert blank["start"] == blank["end"]
    diff, = _compare(old, new)
    changed = [cell for row in diff["rows"] for cell in row["cell_diffs"]]
    assert [(cell["col_index_old"], cell["col_index_new"]) for cell in changed] == [(2, 2)]


def test_grouped_header_aligns_reordered_columns_by_leaf_label():
    old = _text("Điều 1. Bảng giá\n| 2025 |  |  |\nMã | Đơn giá | Số lượng\nA1 | 100 | 2\nA2 | 120 | 4")
    new = _text("Điều 1. Bảng giá\n| 2025 |  |  |\nMã | Số lượng | Đơn giá\nA1 | 3 | 110\nA2 | 5 | 130")

    diff, = _compare(old, new)
    assert diff["has_header"]
    assert [(col["old_col"], col["new_col"]) for col in diff["columns"]] == [(0, 0), (1, 2), (2, 1)]
    assert len(diff["rows"]) == 2
    assert all(len(row["cell_diffs"]) == 2 for row in diff["rows"])


def test_repeated_page_header_keeps_a_row_moved_across_the_break():
    def document(first, second):
        header = [(50, "Mã"), (150, "Mô tả"), (300, "Đơn giá")]
        data = {"A1": ("Khay", "100"), "A2": ("Cốc", "200"),
                "A3": ("Hộp", "300"), "A4": ("Bình", "400")}

        def rows(keys):
            return [(140 + 20 * i, [(50, key), (150, data[key][0]), (300, data[key][1])])
                    for i, key in enumerate(keys)]

        return parse_contract_pages([
            _pdf_page(1, [(100, [(50, "Điều 1. Bảng giá")]), (120, header), *rows(first)]),
            _pdf_page(2, [(100, [(50, "Tiếp theo bảng giá.")]), (120, header), *rows(second)]),
        ], "PDF_DIGITAL")

    old = document(("A1", "A2"), ("A3", "A4"))
    new = document(("A1",), ("A2", "A3", "A4"))
    for doc in (old, new):
        grid, = doc["nodes"][0]["table_grids"]
        assert len(grid["panel_spans"]) == 2
        assert len(grid["rows"]) == 5
    diff, = _compare(old, new)
    assert [(row["row_key"], row["status"]) for row in diff["rows"]] == [
        (key, "UNCHANGED") for key in ("A1", "A2", "A3", "A4")
    ]


def test_swapped_schedules_pair_by_evidence_and_identical_candidates_are_refused():
    def schedule(zone, price):
        return f"Tiến độ thanh toán\nÁp dụng cho {zone}.\nMã | Mô tả | Thành tiền\nA | Thi công | {price}\nB | Bàn giao | 200"

    heading = "Điều 1. Thanh toán\n"
    east, west = schedule("khu Đông", "110"), schedule("khu Tây", "150")
    old = _text(heading + east + "\n" + west)
    new = _text(heading + west + "\n" + schedule("khu Đông", "120"))
    diffs = _compare(old, new)
    assert [(diff["table_index"], diff["new_table_index"]) for diff in diffs] == [(0, 1), (1, 0)]
    assert [sum(len(row["cell_diffs"]) for row in diff["rows"]) for diff in diffs] == [1, 0]

    ambiguous = _text(heading + east + "\n" + east)
    assert [diff["table_status"] for diff in _compare(ambiguous, ambiguous)] == ["REFUSED_IRREGULAR"] * 2


def test_duplicate_business_keys_use_other_cells_and_keep_ambiguous_rows_unpaired():
    heading = "Điều 1. Bảng điều chỉnh\n| Mã | Mô tả | Đơn giá |\n"
    old = _text(heading + "| A | Khay | 100 |\n| A | Khay | -200 |\n|  | Bình | 300 |\n| B | Hộp | 400 |")
    new = _text(heading + "| A | Khay | -250 |\n|  | Bình | 300 |\n| A | Khay | 100 |\n| B | Hộp | 400 |")
    diff, = _compare(old, new)
    debit = next(row for row in diff["rows"] if row["old_row_index"] == 1)
    assert debit["new_row_index"] == 0
    assert debit["row_key"] == "A"
    assert [(cell["col_index_old"], cell["col_index_new"]) for cell in debit["cell_diffs"]] == [(2, 2)]

    old = _text(heading + "| A | Khay | 100 |\n| A | Khay | 200 |\n| B | Bình | 300 |")
    new = _text(heading + "| A | Khay | 150 |\n| A | Khay | 250 |\n| B | Bình | 300 |")
    diff, = _compare(old, new)
    assert [row["status"] for row in diff["rows"]].count("DELETED") == 2
    assert [row["status"] for row in diff["rows"]].count("ADDED") == 2
