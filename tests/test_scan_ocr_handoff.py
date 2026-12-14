"""P5a: scoped scan handoff parsing (physical-page barriers, orphan blocks, page-local tables).

The scope is passed separately from the placeholder text: excluded or unselected physical
pages are empty non-evidence placeholders listed in ``gap_pages``; an included confirmed
blank page is NOT a gap.
"""

from app.parsers.contract_parser import parse_contract_pages


def _scope(*gap_pages):
    return {"gap_pages": frozenset(gap_pages), "scoped": True}


def _parse(pages, scope=None):
    kwargs = {"scope": scope} if scope is not None else {}
    return parse_contract_pages(pages, "PLAIN_TEXT", enable_layout_cleaning=False, **kwargs)


def _page(number, text):
    return {"page_number": number, "text": text}


def _by_label(result, label, node_type=None):
    found = [
        node for node in result["nodes"]
        if node["number_label"] == label and (node_type is None or node["node_type"] == node_type)
    ]
    assert found, (label, [(n["node_type"], n["number_label"]) for n in result["nodes"]])
    return found[0]


ARTICLE_PAGES = [
    _page(1, "Điều 1. Phạm vi\n1. Bên A giao hàng.\n2. Bên B thanh toán."),
    _page(2, ""),
    _page(3, "3. Tiếp tục khoản ba.\nĐiều 2. Giá\n1. Giá 100 đồng."),
]


def test_legacy_parse_is_unchanged_without_scope():
    result = _parse(ARTICLE_PAGES)
    clause = _by_label(result, "3", "CLAUSE")
    assert clause["parent_id"] == _by_label(result, "Điều 1")["node_id"]
    assert not any("OCR_SCOPE" in w for node in result["nodes"] for w in node["warnings"])


def test_included_blank_page_is_not_a_gap():
    result = _parse(ARTICLE_PAGES, _scope())
    clause = _by_label(result, "3", "CLAUSE")
    assert clause["parent_id"] == _by_label(result, "Điều 1")["node_id"]
    assert not any("OCR_SCOPE" in w for node in result["nodes"] for w in node["warnings"])


def test_excluded_page_resets_clause_ownership_and_opens_continuation_paragraph():
    result = _parse(ARTICLE_PAGES, _scope(2))
    continuation = _by_label(result, "3")
    assert continuation["node_type"] == "PARAGRAPH"
    assert continuation["parent_id"] is None
    assert "OCR_SCOPE_GAP_CONTINUATION" in continuation["warnings"]
    assert continuation["own_text"].startswith("3. Tiếp tục khoản ba.")
    # A recognized heading after the barrier opens a fresh node normally.
    article = _by_label(result, "Điều 2", "ARTICLE")
    assert "OCR_SCOPE_GAP_CONTINUATION" not in article["warnings"]
    assert _by_label(result, "1", "CLAUSE") is not None
    assert not any(n["node_type"] == "CLAUSE" and n["number_label"] == "3" for n in result["nodes"])


def test_unselected_pages_also_form_a_barrier_for_plain_prose():
    pages = [
        _page(1, "Điều 1. Giá\nGiá là 100 đồng và thanh toán"),
        _page(2, ""),
        _page(3, "trong 30 ngày kể từ ngày ký."),
    ]
    adjacent = _parse(pages, _scope())
    gapped = _parse(pages, _scope(2))
    article_adjacent = _by_label(adjacent, "Điều 1", "ARTICLE")
    assert "trong 30 ngày" in article_adjacent["own_text"]
    article_gapped = _by_label(gapped, "Điều 1", "ARTICLE")
    assert "trong 30 ngày" not in article_gapped["own_text"]
    tails = [n for n in gapped["nodes"] if "OCR_SCOPE_GAP_CONTINUATION" in n["warnings"]]
    assert len(tails) == 1
    assert tails[0]["node_type"] == "PARAGRAPH" and tails[0]["parent_id"] is None
    assert "trong 30 ngày" in tails[0]["own_text"]


def test_continuation_heading_does_not_merge_across_barrier():
    pages = [
        _page(1, "Điều 1. Giá\n"),
        _page(2, ""),
        _page(3, "Điều 1. Giá (tiếp theo)\nNội dung tiếp."),
    ]
    merged = _parse([pages[0], {"page_number": 2, "text": ""}, pages[2]], _scope())
    split = _parse(pages, _scope(2))
    assert sum(1 for n in merged["nodes"] if n["node_type"] == "ARTICLE") == 1
    assert sum(1 for n in split["nodes"] if n["node_type"] == "ARTICLE") == 2


def test_all_orphan_range_keeps_each_numbered_start_as_labeled_paragraph():
    pages = [_page(5, "2. Khoản hai về giá.\n3. Khoản ba về thanh toán.\n   a) tiểu mục a")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    assert "NO_STRUCTURE_DETECTED" not in result["warnings"]
    assert not any(n["node_type"] in ("ARTICLE", "CLAUSE") for n in result["nodes"])
    labels = [n["number_label"] for n in result["nodes"]]
    assert labels == ["2", "3"]
    for node in result["nodes"]:
        assert node["node_type"] == "PARAGRAPH" and node["parent_id"] is None
        assert "OCR_SCOPE_PARENT_UNAVAILABLE" in node["warnings"]
    assert "tiểu mục a" in result["nodes"][1]["own_text"]
    assert result["nodes"][0]["own_text"].startswith("2. Khoản hai")


def test_orphans_continue_until_the_next_article():
    pages = [_page(5, "2. Khoản hai.\n3. Khoản ba.\nĐiều 6. Giá\n1. Giá 100 đồng.")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    orphans = [n for n in result["nodes"] if "OCR_SCOPE_PARENT_UNAVAILABLE" in n["warnings"]]
    assert [n["number_label"] for n in orphans] == ["2", "3"]
    article = _by_label(result, "Điều 6", "ARTICLE")
    clause = _by_label(result, "1", "CLAUSE")
    assert clause["parent_id"] == article["node_id"]
    assert "OCR_SCOPE_PARENT_UNAVAILABLE" not in article["warnings"]


def test_ambiguous_scoped_text_keeps_text_with_partial_scope_notice():
    pages = [_page(5, "Các bên đồng ý như sau và ký tên.\nKhông có đánh số rõ ràng.")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    assert "NO_STRUCTURE_DETECTED" in result["warnings"]
    assert "OCR_SCOPE_PARTIAL" in result["warnings"]
    assert "Không có đánh số rõ ràng" in result["nodes"][0]["own_text"]


def test_orphan_mode_is_not_used_for_unscoped_parsing():
    pages = [_page(5, "2. Khoản hai về giá.\n3. Khoản ba về thanh toán.")]
    result = _parse(pages)
    assert "NO_STRUCTURE_DETECTED" in result["warnings"]
    assert "OCR_SCOPE_PARTIAL" not in result["warnings"]


def test_ordinary_adjacent_cross_page_clause_keeps_ownership():
    pages = [
        _page(4, "Điều 3. Giao hàng\n1. Bên A giao hàng đúng hạn và"),
        _page(5, "đầy đủ theo hợp đồng.\n2. Bên B nhận hàng."),
    ]
    result = _parse(pages, _scope(1, 2, 3))
    clause = _by_label(result, "1", "CLAUSE")
    assert "đầy đủ theo hợp đồng." in clause["own_text"]
    assert not any("OCR_SCOPE" in w for n in result["nodes"] for w in n["warnings"])


def _scan_scope(*gap_pages):
    return {"gap_pages": frozenset(gap_pages), "scoped": True, "page_local_tables": True}


def _grids(result):
    return [grid for node in result["nodes"] for grid in node["table_grids"]]


TAB_PAGES = [
    _page(1, "Điều 1. Bảng giá\nMặt hàng\tĐơn giá\nGạo\t100\nĐường\t200"),
    _page(2, "Muối\t300\nTiêu\t400\nHết bảng giá."),
]


def test_legacy_tab_rows_across_pages_stay_one_grid_without_scope():
    grids = _grids(_parse(TAB_PAGES))
    assert len(grids) == 1 and len(grids[0]["rows"]) == 5


def test_scan_tab_rows_are_page_local_with_boundary_warning():
    result = _parse(TAB_PAGES, _scan_scope())
    grids = _grids(result)
    assert [len(grid["rows"]) for grid in grids] == [3, 2]
    article = _by_label(result, "Điều 1", "ARTICLE")
    assert "OCR_TABLE_PAGE_BOUNDARY" in article["warnings"]


def test_scan_pipe_rows_are_page_local_and_isolated_grid_has_no_boundary_warning():
    pages = [
        _page(1, "Điều 1. Bảng\n| Mặt hàng | Giá |\n| Gạo | 100 |\n| Đường | 200 |"),
        _page(2, "Hết bảng giá và các điều khoản khác."),
    ]
    result = _parse(pages, _scan_scope())
    grids = _grids(result)
    assert len(grids) == 1 and len(grids[0]["rows"]) == 3
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])


def test_page_local_tables_do_not_join_across_an_excluded_page():
    pages = [
        _page(1, "Điều 1. Bảng giá\nMặt hàng\tĐơn giá\nGạo\t100\nĐường\t200"),
        _page(2, ""),
        _page(3, "Muối\t300\nTiêu\t400\nHết."),
    ]
    result = _parse(pages, _scan_scope(2))
    assert [len(grid["rows"]) for grid in _grids(result)] == [3, 2]
    # Rows after the barrier belong to a top-level continuation block, not to Điều 1.
    tail = [n for n in result["nodes"] if "OCR_SCOPE_GAP_CONTINUATION" in n["warnings"]]
    assert len(tail) == 1 and tail[0]["parent_id"] is None
    assert "Muối" in tail[0]["own_text"]


def test_edited_blank_cell_and_one_broken_tab_row_stay_unclaimed_not_guessed():
    pages = [_page(1, "Điều 1. Bảng\nMặt hàng\tĐơn giá\tGhi chú\nGạo\t100\t\nĐường\t200")]
    result = _parse(pages, _scan_scope())
    # One row lost a tab: the run is not provably rectangular, so no partial grid is claimed.
    assert _grids(result) == []


# --- scan job helper -----------------------------------------------------------------

import pytest  # noqa: E402

from app.core.scan_ocr_handoff import (  # noqa: E402
    EXCLUDED, INCLUDED, UNSELECTED, ScanHandoffError, parse_scan_side,
)


def _record(number, state, text=""):
    return {"physical_page": number, "state": state, "text": text}


def test_scan_side_physical_4_to_7_with_5_excluded_keeps_physical_numbers_and_barrier():
    records = [
        _record(1, UNSELECTED), _record(2, UNSELECTED), _record(3, UNSELECTED),
        _record(4, INCLUDED, "Điều 4. Giá\n1. Giá 100 đồng."),
        _record(5, EXCLUDED, "văn bản không được vào so sánh"),
        _record(6, INCLUDED, "2. Tiếp theo khoản hai.\nĐiều 5. Phạt"),
        _record(7, INCLUDED, "1. Phạt 10 đồng."),
    ]
    result = parse_scan_side(records)
    assert result["scan_scope"] == {
        "physical_count": 7, "included_pages": [4, 6, 7], "excluded_pages": [1, 2, 3, 5],
    }
    assert result["page_count"] == 7
    assert "không được vào so sánh" not in result["normalized_text"]
    continuation = _by_label(result, "2")
    assert continuation["node_type"] == "PARAGRAPH" and "OCR_SCOPE_GAP_CONTINUATION" in continuation["warnings"]
    assert continuation["page_numbers"] == [6]
    assert _by_label(result, "Điều 5", "ARTICLE")["page_numbers"] == [6, 7]


def test_scan_side_included_blank_page_is_not_a_barrier():
    records = [
        _record(1, INCLUDED, "Điều 1. Giá\n1. Bên A giao hàng và"),
        _record(2, INCLUDED, ""),
        _record(3, INCLUDED, "thanh toán đầy đủ."),
    ]
    result = parse_scan_side(records)
    assert not any("OCR_SCOPE" in w for n in result["nodes"] for w in n["warnings"])
    assert "thanh toán đầy đủ." in _by_label(result, "1", "CLAUSE")["own_text"]


@pytest.mark.parametrize("records", [
    [],
    [_record(2, INCLUDED, "x")],
    [_record(1, INCLUDED, "x"), _record(3, INCLUDED, "y")],
    [_record(1, EXCLUDED), _record(2, UNSELECTED)],
    [_record(1, "MAYBE", "x")],
    [{"physical_page": 1, "state": INCLUDED, "text": 5}],
    [_record(n, INCLUDED, "x") for n in range(1, 102)],
])
def test_scan_side_rejects_invalid_physical_records(records):
    with pytest.raises(ScanHandoffError):
        parse_scan_side(records)


# --- independent review (Codex) regressions ------------------------------------------

def test_ambiguous_prose_is_not_joined_across_excluded_pages():
    pages = [_page(1, "Các bên đồng ý như sau."), _page(2, ""), _page(3, "Và ký tên bên dưới.")]
    result = _parse(pages, _scope(2))
    assert "NO_STRUCTURE_DETECTED" in result["warnings"] and "OCR_SCOPE_PARTIAL" in result["warnings"]
    assert [n["page_numbers"] for n in result["nodes"]] == [[1], [3]]
    assert "OCR_SCOPE_GAP_CONTINUATION" not in result["nodes"][0]["warnings"]
    assert "OCR_SCOPE_GAP_CONTINUATION" in result["nodes"][1]["warnings"]


def test_explicit_khoan_starts_keep_labels_as_orphan_blocks():
    pages = [_page(5, "Khoản 2. Giao hàng đúng hạn.\nKhoản 3. Thanh toán trong 30 ngày.")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in result["nodes"]] == ["Khoản 2", "Khoản 3"]
    assert all("OCR_SCOPE_PARENT_UNAVAILABLE" in n["warnings"] for n in result["nodes"])
    assert "NO_STRUCTURE_DETECTED" not in result["warnings"]


def test_numbered_start_after_unpunctuated_subitem_is_not_absorbed():
    pages = [_page(5, "2. Giao hàng.\na) tiểu mục một\n3. Thanh toán.")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in result["nodes"]] == ["2", "3"]
    assert "tiểu mục một" in result["nodes"][0]["own_text"]


def test_lettered_starts_at_range_start_keep_labels_but_stay_subitems_under_a_number():
    result = _parse([_page(5, "a) mục thứ nhất của bên A\nb) mục thứ hai của bên B")], _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in result["nodes"]] == ["a)", "b)"]
    nested = _parse([_page(5, "2. Giao hàng.\na) tiểu mục\nb) tiểu mục khác")], _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in nested["nodes"]] == ["2"]


def test_signature_lookbehind_does_not_survive_an_excluded_page():
    pages = [
        _page(1, "Điều 1. Giá\n1. Giá 100 đồng.\nĐẠI DIỆN BÊN A"),
        _page(2, ""),
        _page(3, "PHẦN II GIÁ MỚI\nĐiều 2. Giá\n1. Giá 200 đồng."),
    ]
    result = _parse(pages, _scope(2))
    assert _by_label(result, "Điều 2", "ARTICLE")["parent_id"] is None
    assert any(n["node_type"] == "PARAGRAPH" and "PHẦN II" in (n["title"] or "") for n in result["nodes"])
    assert not any("STRUCTURE_AFTER_SIGNATURE" in n["warnings"] for n in result["nodes"])


def test_cross_page_singleton_table_rows_do_not_open_headings_or_clauses():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá"),
        _page(2, "Gạo\t100\nĐiều 2. Thanh toán\n1. Trả tiền."),
    ]
    result = _parse(pages, _scan_scope())
    # the prepass must not treat a page-1 row plus a page-2 row as a grid that ends before Điều 2
    assert _grids(result) == []
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100\nĐường\t200"),
        _page(2, "2. Vật tư\t300\nTiêu\t400\nHết bảng."),
    ]
    result = _parse(pages, _scan_scope())
    assert not any(n["node_type"] == "CLAUSE" and n["number_label"] == "2" for n in result["nodes"])


def test_table_boundary_warning_uses_physical_adjacency_not_node_ownership():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"),
        _page(2, "2. Vật tư\t300\nTiêu\t400"),
    ]
    result = _parse(pages, _scan_scope())
    assert any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])
    blank_between = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"),
        _page(2, ""),
        _page(3, "Muối\t300\nTiêu\t400"),
    ]
    result = _parse(blank_between, _scan_scope())
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])


def test_separator_only_tab_row_is_kept_as_an_explicit_empty_row():
    pages = [_page(1, "Điều 1. Bảng\nMã\tGiá\n\t\nGạo\t100")]
    result = _parse(pages, _scan_scope())
    grids = _grids(result)
    assert len(grids) == 1 and len(grids[0]["rows"]) == 3
    empty_row = grids[0]["rows"][1]
    assert [cell["span"]["end"] - cell["span"]["start"] for cell in empty_row["cells"]] == [0, 0]


@pytest.mark.parametrize("records", [
    [{"physical_page": 1, "state": ["INCLUDED"], "text": "x"}],
    [{"physical_page": True, "state": INCLUDED, "text": "x"}],
    [{"physical_page": 1.0, "state": INCLUDED, "text": "x"}],
    ["not a dict"],
])
def test_scan_side_validation_rejects_wrong_types_consistently(records):
    with pytest.raises(ScanHandoffError):
        parse_scan_side(records)


# --- second independent review regressions --------------------------------------------

def test_numbered_rows_of_a_page_local_grid_are_not_clauses():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100."),
        _page(2, "2. Vật tư\t300\n3. Dịch vụ\t400"),
    ]
    result = _parse(pages, _scan_scope())
    assert not any(n["node_type"] == "CLAUSE" and n["number_label"] in {"2", "3"} for n in result["nodes"])
    assert len(_grids(result)) == 2


def test_tab_indented_heading_after_a_grid_still_opens_its_article():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"),
        _page(2, "\tĐiều 2. Thanh toán\n1. Chuyển khoản."),
    ]
    result = _parse(pages, _scan_scope())
    assert _by_label(result, "Điều 2", "ARTICLE")["page_numbers"] == [2]
    bom = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100\n﻿"),
        _page(2, "Điều 2. Thanh toán\n1. Chuyển khoản."),
    ]
    assert _by_label(_parse(bom, _scan_scope()), "Điều 2", "ARTICLE")


def test_signature_block_subitems_stay_in_the_signature_and_sections_reset_orphan_numbering():
    pages = [_page(5, "ĐẠI DIỆN BÊN A\nThông tin:\na) Họ tên\nb) Chức danh")]
    result = _parse([_page(1, "Điều 1. Giá\n1. Giá.\nĐẠI DIỆN BÊN A\nThông tin:\na) Họ tên\nb) Chức danh")], _scan_scope())
    assert not any(n["node_type"] == "PARAGRAPH" and n["number_label"] in {"a)", "b)"} for n in result["nodes"])
    result = _parse([_page(5, "2. Xong.\nPHẦN II GIÁ MỚI\na) mục một\nb) mục hai")], _scope(1, 2, 3, 4))
    labels = [n["number_label"] for n in result["nodes"]]
    assert "a)" in labels and "b)" in labels


def test_year_after_unpunctuated_subitem_is_not_promoted_to_a_clause():
    pages = [_page(5, "2. Bên A báo cáo.\na) Báo cáo cho năm\n2025. Nội dung kết thúc.")]
    result = _parse(pages, _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in result["nodes"]] == ["2"]
    split = _parse([_page(5, "2. Giao hàng.\na) tiểu mục một\n3. Thanh toán.")], _scope(1, 2, 3, 4))
    assert [n["number_label"] for n in split["nodes"]] == ["2", "3"]


def test_prose_pipe_characters_on_page_edges_are_not_a_table_boundary():
    pages = [_page(1, "Điều 1. Văn bản\nGõ dấu |"), _page(2, "| để phân cách các lựa chọn.")]
    result = _parse(pages, _scan_scope())
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])
    bom_between = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100\n﻿"),
        _page(2, "Muối\t300\nTiêu\t400"),
    ]
    result = _parse(bom_between, _scan_scope())
    assert any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])


# --- third independent review regressions --------------------------------------------

def test_tab_indented_heading_before_a_new_grid_is_still_a_heading():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"),
        _page(2, "\tĐiều 2. Thanh toán\nMã\tGiá\nGạo\t300"),
    ]
    result = _parse(pages, _scan_scope())
    assert _by_label(result, "Điều 2", "ARTICLE")["page_numbers"] == [2]
    assert len(_grids(result)) == 2


def test_grid_rows_do_not_corroborate_clause_numbering_in_lookahead():
    pages = [_page(1, "Điều 1. Bảng\n2.1. Mã\tGiá\nGạo\t100\n2.2. Hết bảng.")]
    result = _parse(pages, _scan_scope())
    assert not any(n["node_type"] == "CLAUSE" and n["number_label"] == "2.2" for n in result["nodes"])


def test_bom_only_line_inside_a_grid_is_handled_identically_in_both_passes():
    pages = [_page(1, "Điều 1. Bảng\n2. Vật tư\t300\n﻿\n3. Dịch vụ\t400")]
    result = _parse(pages, _scan_scope())
    clauses = [n["number_label"] for n in result["nodes"] if n["node_type"] == "CLAUSE"]
    grids = _grids(result)
    # either both rows are one accepted grid or both stay clauses; never "suppressed but no grid"
    assert (len(grids) == 1 and not clauses) or (not grids and clauses == ["2", "3"])
    cross = [_page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"), _page(2, "2. Vật tư\t300\n﻿\n3. Dịch vụ\t400")]
    result = _parse(cross, _scan_scope())
    flagged = any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])
    assert not flagged or len(_grids(result)) >= 2


def test_boundary_uses_the_delimiter_of_the_edge_rows():
    pages = [
        _page(1, "Điều 1. Bảng\nA | B\nC | D\nMã\tGiá\nGạo\t100"),
        _page(2, "Muối\t300\nTiêu\t400"),
    ]
    assert any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in _parse(pages, _scan_scope())["nodes"])


def test_scan_grid_layout_is_near_linear_on_many_grids():
    import time

    rows = []
    for i in range(8000):
        rows.append(("a\tb" if i % 4 < 2 else "a | b"))
        if i % 2 == 1:
            rows.append("prose line " + str(i))
    result_pages = [_page(1, "Điều 1. Bảng\n" + "\n".join(rows))]
    started = time.perf_counter()
    _parse(result_pages, _scan_scope())
    assert time.perf_counter() - started < 3.0


# --- fourth independent review regressions -------------------------------------------

def test_recovered_heading_is_not_a_row_of_the_following_grid_in_final_emission():
    pages = [
        _page(1, "Điều 1. Bảng\nMã\tGiá\nGạo\t100"),
        _page(2, "\tĐiều 2. Thanh toán\nMã\tGiá\tGhi chú\nGạo\t300\tX"),
    ]
    result = _parse(pages, _scan_scope())
    assert _by_label(result, "Điều 2", "ARTICLE")["page_numbers"] == [2]
    grids = _grids(result)
    assert len(grids) == 2 and sorted(len(g["rows"]) for g in grids) == [2, 2]
    for grid in grids:
        assert all("Điều 2" not in r["cells"][0].get("text", "") for r in grid["rows"] if r["cells"])


def test_article_shaped_interior_cell_stays_inside_one_grid():
    pages = [_page(1, "Điều 1. Bảng\nA\tB\nC\tD\n\tĐiều 2. Ghi chú\nE\tF\nG\tH")]
    result = _parse(pages, _scan_scope())
    grids = _grids(result)
    assert len(grids) == 1 and len(grids[0]["rows"]) == 5
    assert not any(n["node_type"] == "ARTICLE" and n["number_label"] == "Điều 2" for n in result["nodes"])


def test_clause_between_two_grids_keeps_its_table_end_boundary():
    pages = [_page(1, "Điều 1. Bảng\nA\tB\nC\tD\n1. Nội dung |\nE\tF\nG\tH")]
    result = _parse(pages, _scan_scope())
    assert any(n["node_type"] == "CLAUSE" and n["number_label"] == "1" for n in result["nodes"])
    assert len(_grids(result)) == 2


def test_boundary_delimiter_kind_comes_from_the_grid_not_raw_text():
    pages = [
        _page(1, "Điều 1. Bảng\nA | B\nC | D"),
        _page(2, "X\tY\nZ\tW"),
    ]
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in _parse(pages, _scan_scope())["nodes"])


# --- fifth independent review regressions --------------------------------------------

def test_indented_heading_between_incompatible_grids_is_a_heading():
    page = "Điều 1. Bảng\nA\tB\nC\tD\n\tĐiều 2. Giá\nI | J\nK | L"
    assert _by_label(_parse([_page(1, page)], _scan_scope()), "Điều 2", "ARTICLE")
    page3 = "Điều 1. Bảng\nA\tB\nC\tD\n\tĐiều 2. Giá\nI\tJ\tK\nL\tM\tN"
    assert _by_label(_parse([_page(1, page3)], _scan_scope()), "Điều 2", "ARTICLE")


def test_separator_only_tab_rows_keep_titles_from_crossing_a_grid():
    result = _parse([_page(1, "Điều 1\n\t\n\t\nTHANH TOÁN")], _scan_scope())
    assert _by_label(result, "Điều 1", "ARTICLE").get("title") != "THANH TOÁN"


def test_boundary_warning_requires_emitting_node_types():
    pages = [_page(1, "Gạo\t1\nMuối\t2"), _page(2, "Tiêu\t3\nĐường\t4\nĐiều 1. Giá\n1. Giá 100 đồng.")]
    result = _parse(pages, _scan_scope())
    preamble = [n for n in result["nodes"] if n["node_type"] == "PREAMBLE"]
    assert preamble, "fixture must put the grids in a PREAMBLE node"
    assert not _grids(result)
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])


def test_markdown_separator_at_a_page_edge_does_not_hide_the_boundary():
    pages = [
        _page(1, "Điều 1. Bảng\n| A | B |\n| C | D |\n| --- | --- |"),
        _page(2, "| --- | --- |\n| E | F |\n| G | H |"),
    ]
    assert any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in _parse(pages, _scan_scope())["nodes"])


def test_scoped_parse_does_not_mutate_the_input_layout():
    from app.parsers.contract_parser import parse_contract

    from app.parsers.contract_parser import clean_layout

    layout = clean_layout([_page(1, "Điều 1. Bảng\nA\tB\nC\tD")], "PLAIN_TEXT", False, 0.1)
    before = [dict(line) for line in layout["lines"]]
    parse_contract(layout, scope=_scan_scope())
    assert layout["lines"] == before


# --- sixth independent review regressions ---------------------------------------------

def test_tab_inside_a_pipe_cell_does_not_hide_an_article_heading():
    page = "Điều 1. Bảng\nA\tB\nC\tD\n\tĐiều 2. Giá\nI\t | J\nK | L"
    result = _parse([_page(1, page)], _scan_scope())
    assert _by_label(result, "Điều 2", "ARTICLE")


def test_tab_separator_row_between_tab_and_pipe_grids_keeps_both_grids():
    result = _parse([_page(1, "Điều 1. Bảng\nA\tB\n-\t-\nC | D\nE | F")], _scan_scope())
    assert sorted(len(g["rows"]) for g in _grids(result)) == [2, 2] or len(_grids(result)) == 2


def test_lone_tab_separator_after_page_end_pipe_rows_gives_no_false_boundary():
    pages = [_page(1, "Điều 1. Bảng\n| A | B |\n| C | D |\n-\t-"), _page(2, "| E | F |\n| G | H |")]
    result = _parse(pages, _scan_scope())
    assert not any("OCR_TABLE_PAGE_BOUNDARY" in n["warnings"] for n in result["nodes"])


def test_many_leading_markdown_separators_scale_linearly():
    import time

    def run(count):
        page = "Điều 1. Bảng\n" + "\n".join(["| --- | --- |"] * count) + "\n| A | B |\n| C | D |"
        start = time.perf_counter()
        _parse([_page(1, page)], _scan_scope())
        return time.perf_counter() - start

    small, large = run(2000), run(16000)
    assert large < max(small * 20, 1.5)


def test_overlapping_scoped_parses_of_one_layout_do_not_interfere():
    from app.parsers.contract_parser import clean_layout, parse_contract

    layout = clean_layout([_page(1, "Điều 1. Bảng\nA\tB\nC\tD")], "PLAIN_TEXT", False, 0.1)
    first = parse_contract(layout, scope=_scan_scope())
    assert not any(key in line for line in layout["lines"] for key in ("_scan_grid", "_scan_delim"))
    assert not any(key in line for line in first["lines"] for key in ("_scan_grid", "_scan_delim"))
    second = parse_contract(layout, scope=_scan_scope())
    assert [len(g["rows"]) for n in second["nodes"] for g in n["table_grids"]] == [2]


def test_scoped_parse_never_annotates_the_shared_layout_during_the_call(monkeypatch):
    import app.parsers.contract_parser as cp

    layout = cp.clean_layout([_page(1, "Điều 1. Bảng\nA\tB\nC\tD")], "PLAIN_TEXT", False, 0.1)
    original = cp._detect_table_grids

    def watch(node, lines, *args, **kwargs):
        assert not any(key in line for line in layout["lines"] for key in ("_scan_grid", "_scan_delim"))
        return original(node, lines, *args, **kwargs)

    monkeypatch.setattr(cp, "_detect_table_grids", watch)
    assert [len(g["rows"]) for n in cp.parse_contract(layout, scope=_scan_scope())["nodes"] for g in n["table_grids"]] == [2]


def test_grid_split_by_demoted_indented_heading_is_flagged_for_manual_review():
    rows = "Điều 1. Bảng\nMã\tGiá\nGạo\t100\n\tĐiều 2. Ô ghi chú\nĐường\t200\nMuối\t300\n\t\tĐiều 3. Giá\nTiêu\t400"
    result = _parse([_page(1, rows)], _scan_scope())
    warned = [n for n in result["nodes"] if n["table_grids"] and "TABLE_REQUIRES_MANUAL_REVIEW" in n["warnings"]]
    assert warned, "a grid whose boundary depended on a demoted heading must not stay silently STRUCTURED"
    assert "Đường" in "".join(n["own_text"] for n in result["nodes"])  # content kept


def test_clean_grid_is_not_flagged():
    result = _parse(TAB_PAGES, _scan_scope())
    assert not any("TABLE_REQUIRES_MANUAL_REVIEW" in n["warnings"] for n in result["nodes"])
