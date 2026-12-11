"""Reproduction tests for independent review findings A-F on commit 4a6b83d."""

from app.engines.compact_alignment import build_result
from app.engines.table_diff import _PURE_NUM_RE
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response


def _pdf_page(number, lines, *, width=600, height=800):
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
    return {
        "page_number": number,
        "text": "\n".join(text),
        "width": width,
        "height": height,
        "line_boxes": boxes,
        "line_words": words,
    }


def _compare_full(old, new):
    result = build_result(old, new)
    serialize_structured_response(StructuredComparisonResponse.model_validate(result))
    return result


def _compare(old, new):
    result = _compare_full(old, new)
    return [diff for pair in result["alignments"] for diff in pair.get("table_diffs", ())]


def _text(text):
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


# --- Finding A ---
def test_finding_a_singleton_non_identifier_key_requires_row_evidence():
    """Singleton key groups must not pair unrelated rows without non-key evidence."""
    old = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "A | kg | 10\n"
        "B | m | 20"
    )
    new = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "A | kg | 10\n"
        "C | m | 30"
    )
    diff, = _compare(old, new)
    statuses = [row["status"] for row in diff["rows"]]
    assert statuses.count("UNCHANGED") == 1
    assert statuses.count("DELETED") == 1
    assert statuses.count("ADDED") == 1
    assert "MODIFIED" not in statuses


# --- Finding B ---
def test_finding_b_pure_num_regex_does_not_match_letters():
    """_PURE_NUM_RE must not treat [+-−–] as a char range matching letters like A12 or x 5."""
    assert _PURE_NUM_RE.match("A12") is None
    assert _PURE_NUM_RE.match("x 5") is None
    assert _PURE_NUM_RE.match("M1") is None
    assert _PURE_NUM_RE.match("123") is not None
    assert _PURE_NUM_RE.match("+123") is not None
    assert _PURE_NUM_RE.match("-200") is not None
    assert _PURE_NUM_RE.match("−200") is not None
    assert _PURE_NUM_RE.match("–200") is not None
    assert _PURE_NUM_RE.match("1.000,50%") is not None


# --- Finding C ---
def test_finding_c_wrap_cell_does_not_fold_group_heading_or_lone_amount():
    """wrap_cell must not fold a lone group heading or lone surcharge amount into the previous row."""
    # Case 1: Lone group heading "B. Hardware" under col 0
    lines_heading = [
        (100, [(50, "Điều 1. Bảng giá")]),
        (120, [(50, "Mã"), (180, "Mô tả"), (340, "Đơn giá")]),
        (132, [(50, "A1"), (180, "Khay tre"), (340, "100")]),
        (144, [(50, "A2"), (180, "Cốc sứ"), (340, "200")]),
        (155, [(50, "B. Hardware")]),
        (167, [(50, "B1"), (180, "Ốc vít"), (340, "300")]),
    ]
    doc_h = parse_contract_pages([_pdf_page(1, lines_heading)], "PDF_DIGITAL")
    own_h = doc_h["nodes"][0]["own_text"]
    for grid in doc_h["nodes"][0]["table_grids"]:
        for row in grid["rows"]:
            for cell in row["cells"]:
                spans = [cell["span"], *cell.get("continuation_spans", ())]
                val = " ".join(own_h[s["start"]:s["end"]] for s in spans)
                assert "Hardware" not in val, f"Group heading folded into cell: {val!r}"

    # Case 2: Lone surcharge amount "50" aligned under last numeric column
    lines_amount = [
        (100, [(50, "Điều 1. Bảng giá")]),
        (120, [(50, "Mã"), (180, "Mô tả"), (340, "Đơn giá")]),
        (140, [(50, "A1"), (180, "Khay tre"), (340, "100")]),
        (160, [(50, "A2"), (180, "Cốc sứ"), (340, "200")]),
        (171, [(340, "50")]),
    ]
    doc_a = parse_contract_pages([_pdf_page(1, lines_amount)], "PDF_DIGITAL")
    own_a = doc_a["nodes"][0]["own_text"]
    grid_a, = doc_a["nodes"][0]["table_grids"]
    last_price = grid_a["rows"][-1]["cells"][2]
    spans = [last_price["span"], *last_price.get("continuation_spans", ())]
    val = " ".join(own_a[s["start"]:s["end"]] for s in spans)
    assert val == "200", f"Lone surcharge amount folded into cell: {val!r}"


# --- Finding D ---
def test_finding_d_multiline_cell_wrapped_over_three_or_more_lines():
    """A cell wrapped across 3+ lines must stay in the row without ending the grid early."""
    lines = [
        (100, [(50, "Điều 1. Bảng giá")]),
        (120, [(50, "Mã"), (150, "Mô tả"), (300, "Đơn giá")]),
        (140, [(50, "A1"), (150, "Khay tre"), (300, "100")]),
        (160, [(50, "A2"), (150, "Khay gốm"), (300, "200")]),
        (170, [(150, "tráng men")]),
        (180, [(150, "cao cấp")]),
        (200, [(50, "A3"), (150, "Hộp mây"), (300, "300")]),
    ]
    doc = parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")
    own = doc["nodes"][0]["own_text"]
    grid, = doc["nodes"][0]["table_grids"]
    assert len(grid["rows"]) == 4
    a2_desc = grid["rows"][2]["cells"][1]
    spans = [a2_desc["span"], *a2_desc.get("continuation_spans", ())]
    assert " ".join(own[s["start"]:s["end"]] for s in spans) == "Khay gốm tráng men cao cấp"


# --- Finding E ---
def test_finding_e_negative_sign_alone_does_not_pair_unrelated_credits():
    """Uniquely negative values must not pair unrelated credits in a duplicate-key group."""
    heading = "Điều 1. Bảng điều chỉnh\n| Mã | Mô tả | Đơn giá |\n"
    old = _text(heading + "| A | Khay | 100 |\n| A | Chiết khấu Q1 | -200 |\n| B | Hộp | 400 |")
    new = _text(heading + "| A | Khay | 100 |\n| A | Bồi thường trễ | -500 |\n| B | Hộp | 400 |")
    diff, = _compare(old, new)
    statuses = [row["status"] for row in diff["rows"]]
    assert statuses.count("DELETED") == 1
    assert statuses.count("ADDED") == 1
    assert "MODIFIED" not in statuses


# --- Finding F ---
def test_finding_f_captionless_tables_and_page2_header_edits():
    """Two caption-less identical-header tables on consecutive pages must not blindly merge,
    and page-2 header case/whitespace edits must not be silently dropped from exclusion."""
    header = [(50, "Mã"), (150, "Mô tả"), (300, "Đơn giá")]

    # Sub-case F2: Two caption-less tables with identical headers on consecutive pages (no continuation marker)
    doc_two = parse_contract_pages([
        _pdf_page(1, [
            (100, [(50, "Điều 1. Bảng giá")]),
            (120, header),
            (140, [(50, "A1"), (150, "Khay"), (300, "100")]),
            (160, [(50, "A2"), (150, "Cốc"), (300, "200")]),
        ]),
        _pdf_page(2, [
            (120, header),
            (140, [(50, "B1"), (150, "Hộp"), (300, "300")]),
            (160, [(50, "B2"), (150, "Bình"), (300, "400")]),
        ]),
    ], "PDF_DIGITAL")
    assert len(doc_two["nodes"][0]["table_grids"]) == 2

    # Sub-case F1: Joined continuation panel with case-only header edit on page 2
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.table_diff import evaluate_table_diffs

    header_upper = [(50, "Mã"), (150, "Mô tả"), (300, "ĐƠN GIÁ")]
    old_doc = parse_contract_pages([
        _pdf_page(1, [
            (100, [(50, "Điều 1. Bảng giá")]),
            (120, header),
            (140, [(50, "A1"), (150, "Khay"), (300, "100")]),
            (160, [(50, "A2"), (150, "Cốc"), (300, "200")]),
        ]),
        _pdf_page(2, [
            (100, [(50, "Tiếp theo bảng giá.")]),
            (120, header),
            (140, [(50, "A3"), (150, "Hộp"), (300, "300")]),
            (160, [(50, "A4"), (150, "Bình"), (300, "400")]),
        ]),
    ], "PDF_DIGITAL")
    new_doc = parse_contract_pages([
        _pdf_page(1, [
            (100, [(50, "Điều 1. Bảng giá")]),
            (120, header),
            (140, [(50, "A1"), (150, "Khay"), (300, "100")]),
            (160, [(50, "A2"), (150, "Cốc"), (300, "200")]),
        ]),
        _pdf_page(2, [
            (100, [(50, "Tiếp theo bảng giá.")]),
            (120, header_upper),
            (140, [(50, "A3"), (150, "Hộp"), (300, "300")]),
            (160, [(50, "A4"), (150, "Bình"), (300, "400")]),
        ]),
    ], "PDF_DIGITAL")
    result = _compare_full(old_doc, new_doc)
    row = result["alignments"][0]
    assert row["category"] == "MODIFIED"
    assert row["word_changes"], "Page 2 case-only header edit must remain visible in word_changes"

    # Changed page-2 repeated header must NOT be masked out of B3 exclusion spans
    old_node = old_doc["nodes"][0]
    new_node = new_doc["nodes"][0]
    info, _, _, _ = evaluate_table_diffs(
        [{"old_node_id": old_node["node_id"], "new_node_id": new_node["node_id"]}],
        {old_node["node_id"]: old_node},
        {new_node["node_id"]: new_node},
        {},
        AlignmentBudget(),
    )
    p2_hdr_start = new_node["own_text"].index("ĐƠN GIÁ")
    assert not any(
        start <= p2_hdr_start < end for start, end in info[0]["exclude_new"]
    ), "Changed page-2 repeated header must not be excluded from B3"


# --- Finding H ---
def test_finding_h_duplicate_key_unique_subgroup_and_edited_description_row():
    """Rows sharing a duplicate price still pair via unique (key, subgroup) and token-overlapping text."""
    old = _text(
        "Điều 1. Bảng khối lượng\n"
        "Hạng mục | Vị trí | Khối lượng | Đơn giá | Thành tiền | Tỷ lệ | Tiền tệ | ĐVT\n"
        "Nghiệm thu giai đoạn | Khu A | 1 | 50.000.000 | 50.000.000 | 5% | VND | đợt\n"
        "Nghiệm thu giai đoạn | Khu B | 1 | 94.000.000 | 94.000.000 | 5% | VND | đợt\n"
        "Tạm ứng thi công | Khu B | 1 | 94.000.000 | 94.000.000 | 5% | VND | đợt\n"
        "Nghiệm thu giai đoạn | Khu C | 1 | 125.000.000 | 125.000.000 | 5% | VND | đợt"
    )
    new = _text(
        "Điều 1. Bảng khối lượng\n"
        "Hạng mục | Vị trí | Khối lượng | Đơn giá | Thành tiền | Tỷ lệ | Tiền tệ | ĐVT\n"
        "Nghiệm thu giai đoạn | Khu A | 1 | 50.000.000 | 50.000.000 | 5% | VND | đợt\n"
        "Tạm ứng thi công đã kiểm định | Khu B | 1 | 94.000.000 | 94.000.000 | 5% | VND | đợt\n"
        "Nghiệm thu giai đoạn | Khu B | 1 | 1.250 | 1.250 | 5% | USD | đợt"
    )
    diff, = _compare(old, new)
    by_old = {r["old_row_index"]: r for r in diff["rows"] if r["old_row_index"] is not None}
    assert by_old[1]["new_row_index"] == 2
    assert by_old[2]["new_row_index"] == 1
    assert by_old[3]["status"] == "DELETED"


# --- Finding I ---
def test_finding_i_merged_multiline_table_with_no_adjacent_equal_width_lines():
    """A table with grouped 2-level header, wrapped cell, and rowspan blank cell must be detected."""
    def doc(minutes):
        lines = [
            (31, [(41, "Điều 2. Điều kiện nghiệm thu tại chỗ")]),
            (57, [(48, "Hạng mục"), (200, "Vị trí"), (275, "Chi tiết khối lượng và giá trị")]),
            (75, [(275, "Khối lượng"), (351, "ĐVT"), (412, "Đơn giá"), (502, "Ghi chú")]),
            (93, [(48, "Chạy thử có tải"), (200, "Khu A"), (275, "2"), (351, "lần"), (412, "80.000"),
                  (502, f"Thời gian chạy thử tối thiểu là {minutes} phút")]),
            (104, [(502, "trước khi ghi nhận áp lực ổn định.")]),
            (121, [(48, "Chạy thử nguội"), (275, "2"), (351, "lần"), (412, "60.000"), (502, "Giữ van mở khi thử.")]),
            (139, [(48, "Đo áp lực"), (200, "Khu B"), (275, "4"), (351, "lần"), (412, "55.000"), (502, "Ghi đủ kết quả đo.")]),
        ]
        return parse_contract_pages([_pdf_page(1, lines, width=840, height=592)], "PDF_DIGITAL")

    old, new = doc("120"), doc("150")
    for tree in (old, new):
        grid, = tree["nodes"][0]["table_grids"]
        assert grid["col_count"] == 6
        assert len(grid["rows"]) == 5
    diff, = _compare(old, new)
    changed = [c for r in diff["rows"] for c in r["cell_diffs"]]
    assert [(c["col_index_old"], c["col_index_new"]) for c in changed] == [(5, 5)]


# --- Finding K: Generalization classes ---
def test_generalization_three_page_table_and_accounting_negatives():
    """Three-page PDF tables join into one logical grid, and accounting negatives are recognized."""
    from app.engines.table_diff import _negative_number

    assert _negative_number("(1.000)")
    assert _negative_number("(1,250.50)")
    assert not _negative_number("1.000")

    header = [(50, "Mã"), (150, "Mô tả"), (300, "Đơn giá")]
    pages = [
        _pdf_page(1, [
            (100, [(50, "Điều 1. Bảng giá")]),
            (120, header),
            (140, [(50, "A1"), (150, "Khay"), (300, "1.000,50")]),
            (160, [(50, "A2"), (150, "Cốc"), (300, "(2.000)")]),
        ]),
        _pdf_page(2, [
            (100, [(50, "Bảng giá (tiếp theo)")]),
            (120, header),
            (140, [(50, "A3"), (150, "Hộp"), (300, "3,000.25")]),
            (160, [(50, "A4"), (150, "Bình"), (300, "4.000")]),
        ]),
        _pdf_page(3, [
            (100, [(50, "Tiếp theo bảng giá.")]),
            (120, header),
            (140, [(50, "A5"), (150, "Nắp"), (300, "5.000")]),
            (160, [(50, "A6"), (150, "Ống"), (300, "6.000")]),
        ]),
    ]
    doc = parse_contract_pages(pages, "PDF_DIGITAL")
    grid, = doc["nodes"][0]["table_grids"]
    assert len(grid["panel_spans"]) == 3
    assert len(grid["rows"]) == 7  # 1 header + 6 data rows


def test_generalization_many_near_identical_tables_pair_by_distinctive_features():
    """Five near-identical tables sharing headers/items pair unambiguously even when reordered."""
    def make_table(idx, val):
        return (
            f"Bảng vật tư kho\nÁp dụng cho Kho {idx}.\n"
            "Mã | Mô tả | ĐVT | Đơn giá\n"
            f"M1 | Vật tư chuẩn | cái | {val}\n"
            "M2 | Phụ kiện chung | cái | 100\n"
            "M3 | Lắp đặt cơ bản | giờ | 200\n"
            "M4 | Kiểm tra định kỳ | lần | 300"
        )

    old_tables = [make_table(i, 500 + 10 * i) for i in range(1, 6)]
    # Reverse order and edit M1 price in table 3 (Kho 3: 530 -> 599)
    new_tables = [make_table(i, 599 if i == 3 else 500 + 10 * i) for i in range(5, 0, -1)]
    old = _text("Điều 1. Danh mục kho\n" + "\n".join(old_tables))
    new = _text("Điều 1. Danh mục kho\n" + "\n".join(new_tables))
    diffs = _compare(old, new)
    assert all(d["table_status"] == "COMPLETE" for d in diffs)
    assert [(d["table_index"], d.get("new_table_index", d["table_index"])) for d in diffs] == [
        (0, 4), (1, 3), (2, 2), (3, 1), (4, 0)
    ]
    assert [sum(len(r["cell_diffs"]) for r in d["rows"]) for d in diffs] == [0, 0, 1, 0, 0]


def test_generalization_appendix_paragraph_table_numbered_rows_and_repeated_grouped_leaves():
    """Tables inside Phụ lục (PARAGRAPH), PDF rows starting with '1.', and repeated 2-level leaves."""
    # 1. Table inside Phụ lục 1 (PARAGRAPH node) + numbered STT rows
    lines = [
        (80, [(50, "Phụ lục 1. Bảng khối lượng")]),
        (100, [(50, "STT"), (120, "Hạng mục"), (300, "Đơn giá")]),
        (120, [(50, "1."), (120, "Máy bơm."), (300, "100")]),
        (140, [(50, "2."), (120, "Van bi."), (300, "200")]),
    ]
    doc = parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")
    assert len(doc["nodes"]) == 1
    grid, = doc["nodes"][0]["table_grids"]
    assert len(grid["rows"]) == 3

    # 2. Repeated leaf labels under colspan 2-level grouped header
    old = _text(
        "Điều 1. So sánh giá\n"
        "| Hạng mục | Giai đoạn 1 |  | Giai đoạn 2 |  |\n"
        "|  | Khối lượng | Đơn giá | Khối lượng | Đơn giá |\n"
        "| A1 | 10 | 100 | 20 | 200 |\n"
        "| A2 | 30 | 300 | 40 | 400 |"
    )
    new = _text(
        "Điều 1. So sánh giá\n"
        "| Hạng mục | Giai đoạn 1 |  | Giai đoạn 2 |  |\n"
        "|  | Khối lượng | Đơn giá | Khối lượng | Đơn giá |\n"
        "| A1 | 10 | 150 | 20 | 250 |\n"
        "| A2 | 30 | 350 | 40 | 450 |"
    )
    diff, = _compare(old, new)
    assert [(c["old_col"], c["new_col"], c["status"]) for c in diff["columns"]] == [
        (0, 0, "MATCHED"), (1, 1, "MATCHED"), (2, 2, "MATCHED"), (3, 3, "MATCHED"), (4, 4, "MATCHED"),
    ]
    assert [len(r["cell_diffs"]) for r in diff["rows"]] == [2, 2]


def test_generalization_three_page_top_table_header_not_masked_by_layout_cleaner():
    """Repeated multi-column table headers near top of 3+ pages must not be masked as page headers."""
    header = [(50, "Hạng mục"), (200, "Vị trí"), (350, "Đơn giá")]
    pages = [
        _pdf_page(1, [
            (30, header),
            (50, [(50, "A1"), (200, "Kho 1"), (350, "100")]),
            (70, [(50, "A2"), (200, "Kho 2"), (350, "200")]),
        ], width=840, height=592.5),
        _pdf_page(2, [
            (30, header),
            (50, [(50, "A3"), (200, "Kho 3"), (350, "300")]),
            (70, [(50, "A4"), (200, "Kho 4"), (350, "400")]),
        ], width=840, height=592.5),
        _pdf_page(3, [
            (30, header),
            (50, [(50, "A5"), (200, "Kho 5"), (350, "500")]),
            (70, [(50, "A6"), (200, "Kho 6"), (350, "600")]),
        ], width=840, height=592.5),
    ]
    doc = parse_contract_pages(pages, "PDF_DIGITAL")
    assert not any(line["masked"] for line in doc["lines"])


# --- T6 Review Finding F2 ---
def test_t6_f2_replaced_item_not_paired_via_unit_key_or_step3b_and_numeric_edits_kept():
    """Replaced item (Sand -> Brick) sharing Unit and Price must stay DELETED+ADDED, while numeric edits pair."""
    # 1. Exact reviewer repro: Item | Unit | Price
    old = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "Cement | bag | 10\n"
        "Sand | m3 | 20\n"
        "Gravel | m3 | 30"
    )
    new = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "Cement | bag | 10\n"
        "Brick | m3 | 20\n"
        "Gravel | m3 | 30"
    )
    diff, = _compare(old, new)
    assert diff["key_columns"] == [0]
    assert diff["review_priority"] == "HIGH"
    assert diff["needs_review"] is True
    by_status = {(r["status"], r["row_key"]) for r in diff["rows"]}
    assert ("DELETED", "Sand") in by_status
    assert ("ADDED", "Brick") in by_status
    assert all(r["status"] != "MODIFIED" for r in diff["rows"])

    # 2. Step 3b & duplicate-category leftover: 4+ non-identifying columns agree while item label differs completely
    old_4col = _text(
        "Điều 1. Bảng vật tư\n"
        "Nhóm | Hạng mục | ĐVT | SL | Đơn giá\n"
        "Phần thô | Xi măng | bao | 1 | 10\n"
        "Phần thô | Cát xây | m3 | 1 | 20\n"
        "Hoàn thiện | Sơn lót | thùng | 2 | 50"
    )
    new_4col = _text(
        "Điều 1. Bảng vật tư\n"
        "Nhóm | Hạng mục | ĐVT | SL | Đơn giá\n"
        "Phần thô | Xi măng | bao | 1 | 10\n"
        "Phần thô | Gạch ống | m3 | 1 | 20\n"
        "Hoàn thiện | Sơn lót | thùng | 2 | 50"
    )
    diff4, = _compare(old_4col, new_4col)
    statuses4 = [r["status"] for r in diff4["rows"]]
    assert statuses4.count("DELETED") == 1
    assert statuses4.count("ADDED") == 1
    assert "MODIFIED" not in statuses4

    # 3. Numeric change detection preserved (both exact item and edited item with token overlap)
    old_num = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "Cement | bag | 10\n"
        "Sand grade A | m3 | 20\n"
        "Gravel | m3 | 30"
    )
    new_num = _text(
        "Điều 1. Bảng giá\n"
        "Item | Unit | Price\n"
        "Cement | bag | 10\n"
        "Sand grade B | m3 | 25\n"
        "Gravel | m3 | 35"
    )
    diff_num, = _compare(old_num, new_num)
    mod_rows = [r for r in diff_num["rows"] if r["status"] == "MODIFIED"]
    assert len(mod_rows) == 2
    changed_cols = [sorted(c["col_index_old"] for c in r["cell_diffs"]) for r in mod_rows]
    assert changed_cols == [[0, 2], [2]]


# --- T6 Review Finding F3 ---
def test_t6_f3_renamed_group_heading_between_rows_restores_high_priority_and_review():
    """Renaming an intra-table group heading ('B. Hardware' -> 'C. Software') restores HIGH/needs_review
    without fusing the group heading into any cell."""
    def make_pdf(heading):
        lines = [
            (100, [(50, "Điều 1. Bảng giá")]),
            (120, [(50, "Mã"), (180, "Mô tả"), (340, "Đơn giá")]),
            (132, [(50, "A1"), (180, "Khay tre"), (340, "100")]),
            (144, [(50, "A2"), (180, "Cốc sứ"), (340, "200")]),
            (155, [(50, heading)]),
            (167, [(50, "B1"), (180, "Ốc vít"), (340, "300")]),
            (179, [(50, "B2"), (180, "Đai ốc"), (340, "400")]),
        ]
        return parse_contract_pages([_pdf_page(1, lines)], "PDF_DIGITAL")

    old_doc = make_pdf("B. Hardware")
    new_doc = make_pdf("C. Software")
    for doc, banned in ((old_doc, "Hardware"), (new_doc, "Software")):
        own = doc["nodes"][0]["own_text"]
        for grid in doc["nodes"][0]["table_grids"]:
            for row in grid["rows"]:
                for cell in row["cells"]:
                    spans = [cell["span"], *cell.get("continuation_spans", ())]
                    assert banned not in " ".join(own[s["start"]:s["end"]] for s in spans)

    res = _compare_full(old_doc, new_doc)
    aln = res["alignments"][0]
    assert aln["review_priority"] == "HIGH"
    assert aln["needs_review"] is True
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in aln["warnings"]





