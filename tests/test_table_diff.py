"""M8 (P6-TABLES Rev 6 + I-M8-1 Parts 1 & 2 + N6-1..6) structure-aware table diff tests."""

from __future__ import annotations

from app.core import config
from app.core.jobs import compare_structured_texts
from app.engines.alignment_budget import AlignmentBudget
from app.engines.compact_alignment import build_result, source_locations
from app.engines.review_priority import PRIORITY_RANK
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from experiments.aedd.cases import get_cases


def _run_structured(old_text: str, new_text: str, *, budget: AlignmentBudget | None = None) -> dict:
    ot = parse_contract_pages([{"page_number": 1, "text": old_text}], "PLAIN_TEXT")
    nt = parse_contract_pages([{"page_number": 1, "text": new_text}], "PLAIN_TEXT")
    res = build_result(ot, nt, budget=budget)
    StructuredComparisonResponse.model_validate(res)
    serialize_structured_response(res)
    return res


def test_r5_m8_1_cases_a_b_c_d_whole_line_and_unchanged_crossref():
    """R5-M8-1 Cases A, B, C, D: Preserve cross-ref/ambiguity on unchanged lines & whole-line TAB entities."""
    # Case A: Unchanged table cell "theo Điều 2" when Article 2 is renumbered to Article 3
    old_a = (
        "Điều 1. Bảng dẫn chiếu\n"
        "Mã | Quy định áp dụng\n"
        "A1 | Áp dụng theo Điều 2\n"
        "A2 | Kiểm định tiêu chuẩn\n"
        "Điều 2. Quy định kỹ thuật\n"
        "1. Thiết bị phải đạt chuẩn chống nước."
    )
    new_a = (
        "Điều 1. Bảng dẫn chiếu\n"
        "Mã | Quy định áp dụng\n"
        "A1 | Áp dụng theo Điều 2\n"
        "A2 | Kiểm định tiêu chuẩn\n"
        "Điều 2. Điều khoản mới bổ sung\n"
        "1. Hai bên phối hợp khảo sát hiện trường.\n"
        "Điều 3. Quy định kỹ thuật\n"
        "1. Thiết bị phải đạt chuẩn chống nước."
    )
    res_a = _run_structured(old_a, new_a)
    art1_a = next(r for r in res_a["alignments"] if r["old_node_id"] == "n0001")
    assert art1_a["category"] == "UNCHANGED"
    assert art1_a["review_priority"] == "HIGH"
    assert art1_a["needs_review"] is True
    assert "INTERNAL_CROSS_REFERENCE_RISK" in art1_a["warnings"]

    # Case B: Unchanged table cell "theo khoản nêu trên" while another cell is edited
    old_b = (
        "Điều 1. Danh mục\n"
        "Mã | Mô tả\n"
        "B1 | Thanh toán theo khoản nêu trên\n"
        "B2 | Khay nhôm màu xám"
    )
    new_b = (
        "Điều 1. Danh mục\n"
        "Mã | Mô tả\n"
        "B1 | Thanh toán theo khoản nêu trên\n"
        "B2 | Khay nhôm màu xanh"
    )
    res_b = _run_structured(old_b, new_b)
    art1_b = res_b["alignments"][0]
    assert PRIORITY_RANK[art1_b["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert art1_b["needs_review"] is True
    assert "UNRESOLVED_CROSS_REFERENCE" in art1_b["warnings"]
    assert "AMBIGUOUS_ENTITY" in art1_b["warnings"]

    # Case C: TAB table (Đơn giá\tTiền tệ) editing 2.000.000\tđồng -> 2.500.000\tđồng
    old_c = (
        "Điều 1. Bảng giá\n"
        "Hạng mục\tĐơn giá\tTiền tệ\n"
        "Máy bơm\t2.000.000\tđồng\n"
        "Ống dẫn\t500.000\tđồng"
    )
    new_c = (
        "Điều 1. Bảng giá\n"
        "Hạng mục\tĐơn giá\tTiền tệ\n"
        "Máy bơm\t2.500.000\tđồng\n"
        "Ống dẫn\t500.000\tđồng"
    )
    res_c = _run_structured(old_c, new_c)
    art1_c = res_c["alignments"][0]
    assert art1_c["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in art1_c["warnings"]
    assert "MONEY_CHANGE" in art1_c["semantic_signals"]  # N6-1
    assert art1_c["needs_review"] is True

    # Case D: TAB table (Thời hạn\tĐơn vị) editing 30\tngày -> 90\tngày
    old_d = (
        "Điều 1. Tiến độ\n"
        "Hạng mục\tThời hạn\tĐơn vị\n"
        "Bàn giao\t30\tngày\n"
        "Bảo hành\t12\ttháng"
    )
    new_d = (
        "Điều 1. Tiến độ\n"
        "Hạng mục\tThời hạn\tĐơn vị\n"
        "Bàn giao\t90\tngày\n"
        "Bảo hành\t12\ttháng"
    )
    res_d = _run_structured(old_d, new_d)
    art1_d = res_d["alignments"][0]
    assert PRIORITY_RANK[art1_d["review_priority"]] >= PRIORITY_RANK["HIGH"]
    assert "DATE_OR_DURATION_CHANGE" in art1_d["warnings"]
    assert "DATE_DURATION_CHANGE" in art1_d["semantic_signals"]  # N6-1
    assert art1_d["needs_review"] is True


def test_mandatory_i_m8_1_part1_case_e_deleted_currency_tab_column_stays_critical():
    """MANDATORY CONDITION I-M8-1 Part 1 (Case E): Deleting TAB column 'Tiền tệ' where aligned cells
    are unchanged MUST still run whole-line safety floor and keep owning row CRITICAL."""
    old_e = (
        "Điều 1. Bảng giá\n"
        "Hạng mục\tĐơn giá\tTiền tệ\n"
        "Máy bơm\t2.000.000\tđồng\n"
        "Ống dẫn\t500.000\tđồng"
    )
    new_e = (
        "Điều 1. Bảng giá\n"
        "Hạng mục\tĐơn giá\n"
        "Máy bơm\t2.000.000\n"
        "Ống dẫn\t500.000"
    )
    res_e = _run_structured(old_e, new_e)
    row = res_e["alignments"][0]
    assert row["table_diffs"][0]["table_status"] == "COMPLETE"
    assert row["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in row["warnings"]
    assert "MONEY_CHANGE" in row["semantic_signals"]
    assert row["needs_review"] is True


def test_mandatory_i_m8_1_part2_17_money_columns_overflow_isolated_from_prose():
    """MANDATORY CONDITION I-M8-1 Part 2: 17-money-column row triggers 256 pair-candidate limit inside
    table_diff -> INCOMPLETE_BUDGET CRITICAL without HTTP error or blanking unrelated 30->90 ngày clause."""
    hdr = " | ".join(["Mã"] + [f"Kỳ {k}" for k in range(1, 18)])
    row1_old = " | ".join(["M1"] + [f"{k} triệu đồng" for k in range(1, 18)])
    row1_new = " | ".join(["M1"] + [f"{k + 1} triệu đồng" for k in range(1, 18)])
    row2 = " | ".join(["M2"] + [f"{k} cái" for k in range(1, 18)])
    old_text = (
        f"Điều 1. Lịch thanh toán\n{hdr}\n{row1_old}\n{row2}\n"
        "Điều 2. Thời hạn giao hàng\n1. Bên B giao hàng trong vòng 30 ngày kể từ ngày ký."
    )
    new_text = (
        f"Điều 1. Lịch thanh toán\n{hdr}\n{row1_new}\n{row2}\n"
        "Điều 2. Thời hạn giao hàng\n1. Bên B giao hàng trong vòng 90 ngày kể từ ngày ký."
    )
    res = _run_structured(old_text, new_text)
    assert res["semantic_stage"]["status"] == "COMPLETE"
    assert res["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "TABLE_BUDGET_EXCEEDED" in res["routing_metadata"]["limitations"]

    tbl_row = next(r for r in res["alignments"] if r.get("table_diffs"))
    td = tbl_row["table_diffs"][0]
    assert td["table_status"] == "INCOMPLETE_BUDGET"
    assert td["review_priority"] == "CRITICAL"
    assert tbl_row["review_priority"] == "CRITICAL"
    assert {"CRITICAL_PRIORITY_CHANGE", "TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"} <= set(tbl_row["warnings"])
    assert tbl_row["needs_review"] is True

    # Unrelated prose clause 30 -> 90 ngày stays COMPLETE HIGH!
    prose_row = next(
        r for r in res["alignments"]
        if r["node_type"] == "CLAUSE" and r["category"] == "MODIFIED"
    )
    assert prose_row["review_priority"] == "HIGH"
    assert "DATE_OR_DURATION_CHANGE" in prose_row["warnings"]


def test_r4_m8_1_and_r4_m8_2_header_percent_deleted_price_col_and_modality_cell():
    """R4-M8-1 & R4-M8-2: Deleted price column, header % edit, and modality-only cell all return CRITICAL + valid schema."""
    # 1. Deleting column Đơn giá
    old_del_col = (
        "Điều 1. Báo giá\n"
        "Mã | Hạng mục | Đơn giá\n"
        "A1 | Cảm biến | 5.000.000 đồng\n"
        "A2 | Bộ nguồn | 7.000.000 đồng"
    )
    new_del_col = (
        "Điều 1. Báo giá\n"
        "Mã | Hạng mục\n"
        "A1 | Cảm biến\n"
        "A2 | Bộ nguồn"
    )
    res_del = _run_structured(old_del_col, new_del_col)
    assert res_del["alignments"][0]["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in res_del["alignments"][0]["warnings"]
    assert res_del["alignments"][0]["needs_review"] is True

    # 2. Editing header Giá sau giảm 5% -> Giá sau giảm 15%
    old_hdr = (
        "Điều 1. Chiết khấu\n"
        "Mã | Giá sau giảm 5%\n"
        "A1 | 100 hộp\n"
        "A2 | 200 hộp"
    )
    new_hdr = (
        "Điều 1. Chiết khấu\n"
        "Mã | Giá sau giảm 15%\n"
        "A1 | 100 hộp\n"
        "A2 | 200 hộp"
    )
    res_hdr = _run_structured(old_hdr, new_hdr)
    assert res_hdr["alignments"][0]["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in res_hdr["alignments"][0]["warnings"]
    assert res_hdr["alignments"][0]["needs_review"] is True

    # 3. Modality-only cell edit (được từ chối -> phải từ chối) returns valid HTTP 200 payload with CRITICAL + needs_review
    old_mod = (
        "Điều 1. Ma trận quyền hạn\n"
        "Mã | Quyền xử lý\n"
        "Q1 | Bên B được phép từ chối yêu cầu\n"
        "Q2 | Bên A xác nhận biên bản"
    )
    new_mod = (
        "Điều 1. Ma trận quyền hạn\n"
        "Mã | Quyền xử lý\n"
        "Q1 | Bên B phải từ chối yêu cầu\n"
        "Q2 | Bên A xác nhận biên bản"
    )
    res_mod = _run_structured(old_mod, new_mod)
    assert res_mod["alignments"][0]["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in res_mod["alignments"][0]["warnings"]
    assert res_mod["alignments"][0]["needs_review"] is True


def test_r4_m8_3_whitespace_safe_validate_edits_across_delimiters():
    """R4-M8-3: No-space PIPE, spaced PIPE, and TAB tables all pass validate_edits() and model_validate()."""
    cases = [
        # No-space PIPE
        (
            "Điều 1. Hàng hóa\nMã|Đơn giá|ĐVT\nM1|1.000.000 đồng|kg\nM2|2.000.000 đồng|kg",
            "Điều 1. Hàng hóa\nMã|Đơn giá|ĐVT\nM1|1.000.000 đồng|kg\nM2|2.500.000 đồng|kg",
        ),
        # Spaced PIPE with reorder + edit
        (
            "Điều 1. Hàng hóa\nMã | Đơn giá | ĐVT\nM1 | 1.000.000 đồng | kg\nM2 | 2.000.000 đồng | kg",
            "Điều 1. Hàng hóa\nMã | Đơn giá | ĐVT\nM2 | 2.500.000 đồng | kg\nM1 | 1.000.000 đồng | kg",
        ),
        # TAB
        (
            "Điều 1. Hàng hóa\nMã\tĐơn giá\tĐVT\nM1\t1.000.000 đồng\tkg\nM2\t2.000.000 đồng\tkg",
            "Điều 1. Hàng hóa\nMã\tĐơn giá\tĐVT\nM1\t1.000.000 đồng\tkg\nM2\t2.500.000 đồng\tkg",
        ),
    ]
    for old_t, new_t in cases:
        res = _run_structured(old_t, new_t)
        assert res["alignments"][0]["table_diffs"][0]["table_status"] == "COMPLETE"
        assert res["alignments"][0]["review_priority"] == "CRITICAL"


def test_scale_30_row_300_row_single_edit_300_row_entity_overflow_and_450_row_cell_overflow():
    """M8-1, R4-M8-4, N6-3: Consistent 30-row, 300-row single edit, 300-row entity overflow, and 450-row cell overflow."""
    # 1. 30-row x 3-money-col (1 edited price row) + 30 -> 90 ngày (N6-3: assert <= 2048)
    hdr30 = "Mã | Giá 1 | Giá 2 | Giá 3"
    rows30_old = [f"M{i:02d} | {i} triệu đồng | {i+1} triệu đồng | {i+2} triệu đồng" for i in range(1, 31)]
    rows30_new = list(rows30_old)
    rows30_new[15] = "M16 | 99 triệu đồng | 17 triệu đồng | 18 triệu đồng"
    b30 = AlignmentBudget()
    res30 = _run_structured(
        "Điều 1. Biểu giá\n" + hdr30 + "\n" + "\n".join(rows30_old) + "\nĐiều 2. Hạn\n1. Giao trong 30 ngày.",
        "Điều 1. Biểu giá\n" + hdr30 + "\n" + "\n".join(rows30_new) + "\nĐiều 2. Hạn\n1. Giao trong 90 ngày.",
        budget=b30,
    )
    assert res30["semantic_stage"]["status"] == "COMPLETE"
    assert res30["routing_metadata"]["processing_status"] == "COMPLETE"
    assert b30.used.get("table_entities", 0) <= config.MAX_TABLE_ENTITIES_TOTAL
    assert res30["alignments"][0]["table_diffs"][0]["table_status"] == "COMPLETE"
    assert res30["alignments"][0]["review_priority"] == "CRITICAL"
    prose30 = next(r for r in res30["alignments"] if r["node_type"] == "CLAUSE")
    assert prose30["review_priority"] == "HIGH"

    # 2. 300-row x 5-col single edit at row 299 + 30 -> 90 ngày (does NOT hit MAX_DIFF_PAIR_WORK!)
    hdr300 = "Mã | Tên | Quy cách | Đơn giá | Ghi chú"
    rows300_old = [f"SP{i:03d} | Vật tư {i} | Loại A | {i + 10} triệu đồng | Chuẩn" for i in range(1, 300)]
    rows300_new = list(rows300_old)
    rows300_new[-1] = "SP299 | Vật tư 299 | Loại A | 999 triệu đồng | Chuẩn"
    res300 = _run_structured(
        "Điều 1. Danh mục 300 dòng\n" + hdr300 + "\n" + "\n".join(rows300_old) + "\nĐiều 2. Hạn\n1. Giao trong 30 ngày.",
        "Điều 1. Danh mục 300 dòng\n" + hdr300 + "\n" + "\n".join(rows300_new) + "\nĐiều 2. Hạn\n1. Giao trong 90 ngày.",
    )
    assert res300["semantic_stage"]["status"] == "COMPLETE"
    assert res300["alignments"][0]["table_diffs"][0]["table_status"] == "COMPLETE"
    assert res300["alignments"][0]["review_priority"] == "CRITICAL"
    prose300 = next(r for r in res300["alignments"] if r["node_type"] == "CLAUSE")
    assert prose300["review_priority"] == "HIGH"

    # 3. R4-M8-4 Counterexample: 300-row x 4-modified-date-col + 1-added-money-row entity-budget overflow
    hdr_ov = "Mã | Ngày 1 | Ngày 2 | Ngày 3 | Ngày 4"
    ov_old = [f"L{i:03d} | 01/01/2025 | 02/01/2025 | 03/01/2025 | 04/01/2025" for i in range(1, 300)]
    ov_new = [f"L{i:03d} | 05/01/2025 | 06/01/2025 | 07/01/2025 | 08/01/2025" for i in range(1, 300)]
    ov_new.append("L999 | 5.000.000 đồng | 06/01/2025 | 07/01/2025 | 08/01/2025")
    res_ov = _run_structured(
        "Điều 1. Lịch trình\n" + hdr_ov + "\n" + "\n".join(ov_old) + "\nĐiều 2. Hạn\n1. Giao trong 30 ngày.",
        "Điều 1. Lịch trình\n" + hdr_ov + "\n" + "\n".join(ov_new) + "\nĐiều 2. Hạn\n1. Giao trong 90 ngày.",
    )
    assert res_ov["semantic_stage"]["status"] == "COMPLETE"
    assert res_ov["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "TABLE_BUDGET_EXCEEDED" in res_ov["routing_metadata"]["limitations"]
    td_ov = res_ov["alignments"][0]["table_diffs"][0]
    assert td_ov["table_status"] == "INCOMPLETE_BUDGET"
    assert td_ov["review_priority"] == "CRITICAL"
    assert res_ov["alignments"][0]["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in res_ov["alignments"][0]["warnings"]
    prose_ov = next(r for r in res_ov["alignments"] if r["node_type"] == "CLAUSE")
    assert prose_ov["review_priority"] == "HIGH"
    assert "DATE_OR_DURATION_CHANGE" in prose_ov["warnings"]

    # 4. 450-row x 5-col cell-budget overflow (4500 > 4000 table_cells) + 30 -> 90 ngày
    rows450_old = [f"SP{i:03d} | Vật tư {i} | Loại A | {i + 10} triệu đồng | Chuẩn" for i in range(1, 450)]
    rows450_new = list(rows450_old)
    rows450_new[200] = "SP201 | Vật tư 201 | Loại A | 888 triệu đồng | Chuẩn"
    res450 = _run_structured(
        "Điều 1. Danh mục 450 dòng\n" + hdr300 + "\n" + "\n".join(rows450_old) + "\nĐiều 2. Hạn\n1. Giao trong 30 ngày.",
        "Điều 1. Danh mục 450 dòng\n" + hdr300 + "\n" + "\n".join(rows450_new) + "\nĐiều 2. Hạn\n1. Giao trong 90 ngày.",
    )
    assert res450["semantic_stage"]["status"] == "COMPLETE"
    assert res450["routing_metadata"]["processing_status"] == "PARTIAL"
    assert "TABLE_BUDGET_EXCEEDED" in res450["routing_metadata"]["limitations"]
    assert res450["alignments"][0]["table_diffs"][0]["table_status"] == "INCOMPLETE_BUDGET"
    assert res450["alignments"][0]["review_priority"] == "CRITICAL"
    assert "CRITICAL_PRIORITY_CHANGE" in res450["alignments"][0]["warnings"]
    prose450 = next(r for r in res450["alignments"] if r["node_type"] == "CLAUSE")
    assert prose450["review_priority"] == "HIGH"


def test_refused_irregular_numeric_key_swap_added_row_h3a8_cell_guard_and_dev_table_reorder():
    """R3-M8-1, M8-2, M8-3, dev_table_reorder: Refused irregular price stays CRITICAL, swapped prices stay CRITICAL,
    in-article added money row CRITICAL, H3a8 cell guard, and dev_table_reorder MOVE 1/1."""
    # 1. REFUSED_IRREGULAR (>40% empty cells in interior row) MUST NOT exclude grid -> price edit stays CRITICAL!
    old_irr = (
        "Điều 1. Bảng gộp\n"
        "Cột 1 | Cột 2 | Cột 3 | Cột 4\n"
        "Mục A |  |  | 5.000.000 đồng\n"
        "Mục B | Chi tiết | Cái | 1.000.000 đồng"
    )
    new_irr = (
        "Điều 1. Bảng gộp\n"
        "Cột 1 | Cột 2 | Cột 3 | Cột 4\n"
        "Mục A |  |  | 9.000.000 đồng\n"
        "Mục B | Chi tiết | Cái | 1.000.000 đồng"
    )
    res_irr = _run_structured(old_irr, new_irr)
    assert res_irr["alignments"][0]["table_diffs"][0]["table_status"] == "REFUSED_IRREGULAR"
    assert "IRREGULAR_TABLE_STRUCTURE" in res_irr["alignments"][0]["warnings"]
    assert res_irr["alignments"][0]["review_priority"] == "CRITICAL"

    # 2. M8-2 Swapped prices on both "Đơn giá | Hạng mục" and "Hạng mục | Đơn giá" -> CRITICAL MONEY_CHANGE!
    for old_sw, new_sw in (
        (
            "Điều 1. Giá\nĐơn giá | Hạng mục\n10 triệu đồng | Máy A\n20 triệu đồng | Máy B",
            "Điều 1. Giá\nĐơn giá | Hạng mục\n20 triệu đồng | Máy A\n10 triệu đồng | Máy B",
        ),
        (
            "Điều 1. Giá\nHạng mục | Đơn giá\nMáy A | 10 triệu đồng\nMáy B | 20 triệu đồng",
            "Điều 1. Giá\nHạng mục | Đơn giá\nMáy A | 20 triệu đồng\nMáy B | 10 triệu đồng",
        ),
    ):
        res_sw = _run_structured(old_sw, new_sw)
        assert res_sw["alignments"][0]["review_priority"] == "CRITICAL"
        assert "MONEY_CHANGE" in res_sw["alignments"][0]["semantic_signals"]

    # 3. M8-3 / N6-2 Added money row in in-article table -> TABLE_REQUIRES_MANUAL_REVIEW + CRITICAL + needs_review
    old_add = (
        "Điều 1. Phụ phí\n"
        "Mã | Nội dung | Phí\n"
        "P1 | Giao nhanh | 1 triệu đồng\n"
        "P2 | Đóng gói | 2 triệu đồng"
    )
    new_add = (
        "Điều 1. Phụ phí\n"
        "Mã | Nội dung | Phí\n"
        "P1 | Giao nhanh | 1 triệu đồng\n"
        "P2 | Đóng gói | 2 triệu đồng\n"
        "P3 | Lưu kho | 5 triệu đồng"
    )
    res_add = _run_structured(old_add, new_add)
    assert res_add["alignments"][0]["review_priority"] == "CRITICAL"
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in res_add["alignments"][0]["warnings"]
    assert res_add["alignments"][0]["needs_review"] is True

    # 4. H3a8 cell guard: 'giao năm triệu tập hồ sơ' -> 'giao bảy triệu tập hồ sơ' & '(25 000)' & 'hàng không'
    old_guard = (
        "Điều 1. Điều kiện\n"
        "Mã | Ghi chú\n"
        "G1 | Giao năm triệu tập hồ sơ\n"
        "G2 | Số dư (25 000) điểm\n"
        "G3 | Bảo đảm trên đường hàng không bị hư hỏng"
    )
    new_guard = (
        "Điều 1. Điều kiện\n"
        "Mã | Ghi chú\n"
        "G1 | Giao bảy triệu tập hồ sơ\n"
        "G2 | Số dư 25 000 điểm\n"
        "G3 | Bảo đảm trên đường hàng không bị hư hỏng"
    )
    res_guard = _run_structured(old_guard, new_guard)
    assert "UNEXPLAINED_NUMBER_CHANGE" in res_guard["alignments"][0]["warnings"]
    assert "UNEXPLAINED_NEGATION_CHANGE" not in res_guard["alignments"][0]["warnings"]

    # 5. dev_table_reorder exact MOVE 1/1 raw span check
    case = next(c for c in get_cases() if c["id"] == "dev_table_reorder")
    res_re = compare_structured_texts(case["old_text"], case["new_text"])
    StructuredComparisonResponse.model_validate(res_re)
    rels = [r for r in res_re["relations"] if r["relation_type"] == "TABLE_ROW_MOVE"]
    assert len(rels) == 1
    gold_m = case["gold"][0]
    ev_o = next(e for e in rels[0]["evidence"] if e["side"] == "old")
    ev_n = next(e for e in rels[0]["evidence"] if e["side"] == "new")
    o_node = res_re["old_document"]["nodes"][0]
    n_node = res_re["new_document"]["nodes"][0]
    lo = source_locations(o_node["source_segments"], ev_o["span"])
    ln = source_locations(n_node["source_segments"], ev_n["span"])
    assert (lo[0]["raw_start"], lo[-1]["raw_end"]) == (gold_m["old_span"]["start"], gold_m["old_span"]["end"])
    assert (ln[0]["raw_start"], ln[-1]["raw_end"]) == (gold_m["new_span"]["start"], gold_m["new_span"]["end"])
