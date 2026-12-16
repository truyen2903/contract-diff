"""A table whose cells one side failed to split must not bury real edits."""

import pytest

from app.services.structured_comparison_service import compare_structured_text


def test_changed_value_in_a_different_column_is_unresolved():
    from app.engines.compact_alignment import _has_unresolved_table_positions

    old = "M1\tKho\t284.710\t"
    new = "M1\tKho\t\t286.710"
    old_span = {"start": 0, "end": len(old)}
    new_span = {"start": 0, "end": len(new)}
    assert _has_unresolved_table_positions(old, new, old_span, new_span)


def test_an_unchanged_occurrence_does_not_mask_a_moved_cell():
    from app.engines.compact_alignment import _has_unresolved_table_positions

    old = "A02\tThuê\t911.650\t\t\nX\t911.650"
    new = "B02\tThuê\t\t911.650\t\nX\t911.650"
    assert _has_unresolved_table_positions(
        old, new, {"start": 0, "end": len(old)}, {"start": 0, "end": len(new)},
    )

_NAMES = ["Phí dịch vụ", "Thuê thiết bị", "Vật tư"]
_ROWS = [(i, _NAMES[i % 3], "lần", 3 * i + 2, f"{70 + i}.{100 + 11 * i}") for i in range(1, 20)]
_HEADER = ["BẢNG PHÍ", "STT\tNội dung\tĐơn vị\tSố lượng\tThành tiền"]


def _row(r):
    return "\t".join(map(str, r))


def _changes(result):
    old = {n["node_id"]: n["own_text"] for n in result["old_document"]["nodes"]}
    new = {n["node_id"]: n["own_text"] for n in result["new_document"]["nodes"]}
    out = []
    for row in result["alignments"]:
        for c in row["word_changes"]:
            o, n = old.get(row["old_node_id"], ""), new.get(row["new_node_id"], "")
            os_, ns = c.get("old_span"), c.get("new_span")
            out.append((o[os_["start"]:os_["end"]] if os_ else "", n[ns["start"]:ns["end"]] if ns else ""))
    return out


def _fragmented_table():
    old = list(_HEADER)
    for r in _ROWS:
        if r[0] in (5, 8, 12):  # rows the old scan could not split into cells
            old += [f"{r[0]} {r[1]}", r[4], str(r[2]), str(r[3])]
        else:
            old.append(_row(r))
    new = _HEADER + [_row(r) for r in _ROWS]
    new[2 + 8] = new[2 + 8].replace("79.199", "79.799")
    return old, new


_ADDED_ROWS = [
        "20\tPhí bảo quản lạnh\tlần\t1\t50.000",
        "21\tPhí kiểm định kho\tlần\t2\t60.000",
        "22\tPhí vận chuyển nội bộ\tlần\t3\t70.000",
]


@pytest.mark.parametrize("extra", [None, "added", "deleted"])
def test_amount_edit_stays_visible_when_one_table_is_split_into_grids(extra):
    old, new = _fragmented_table()
    if extra:
        new += _ADDED_ROWS
    if extra == "deleted":
        old, new = new, old
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    if extra == "deleted":
        assert ("79.799", "79.199") in changes
        assert ("\n".join(_ADDED_ROWS), "") in changes
    else:
        assert ("79.199", "79.799") in changes
        if extra == "added":
            assert ("", "\n".join(_ADDED_ROWS)) in changes
        else:
            assert all(len(o.split()) + len(n.split()) < 20 for o, n in changes)


def test_well_split_tables_keep_their_cell_level_changes():
    old = _HEADER + [_row(r) for r in _ROWS]
    new = list(old)
    new[2 + 3] = new[2 + 3].replace("74.144", "-74.144")
    assert _changes(compare_structured_text("\n".join(old), "\n".join(new))) == [("74.144", "-74.144")]


@pytest.mark.parametrize("reverse", [False, True])
def test_a_missing_neighbor_divider_does_not_bury_an_amount_change(reverse):
    old, new = _fragmented_table()
    row = next(i for i, line in enumerate(old) if line.startswith("10\t"))
    old[row] = old[row].replace("thiết bị\tlần", "thiết bị lần")
    before = next(line for line in new if line.startswith("10\t"))
    after = old[row]
    texts = "\n".join(old), "\n".join(new)
    changes = _changes(compare_structured_text(*(texts[::-1] if reverse else texts)))
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes
    old_row, new_row = (before, after) if reverse else (after, before)
    assert (old_row, "") in changes
    assert ("", new_row) in changes


def test_partial_ocr_row_is_not_a_witness_for_moved_columns():
    old = [
        "BIỂU PHÍ", "Mã hàng\tTên khoản\tĐơn vị\tSố lượng\tĐơn giá",
        "A01\tKho\tbộ\t3\t101.100", "A02\tThiết bị\tbộ", "12\t202.114",
        "A03\tVận chuyển\tbộ\t15\t203.121", "A04\tVật tư\tbộ\t18\t777.777",
        "A05 Phụ phí kho", "205.135", "bộ", "21", "A06\tBảo quản\tbộ\t24\t206.142",
    ]
    new = [*old[:3], "A02\tThiết bị\tbộ\t12\t202.114", old[5],
           old[6].replace("777.777", "777.877"), "A05\tPhụ phí kho\tbộ\t21\t205.135", old[-1]]
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    assert ("777.777", "777.877") in changes


def test_unrelated_quantity_and_price_edits_do_not_look_like_a_column_move():
    old, new = _fragmented_table()
    for rows in (old, new):
        i = next(i for i, line in enumerate(rows) if line.startswith("7\t"))
        cells = rows[i].split("\t")
        cells[3] = "20" if rows is old else "23"
        rows[i] = "\t".join(cells)
    new = [line.replace("79.799", "20").replace("81.221", "81.921") for line in new]
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    assert ("20", "23") in changes
    assert ("79.199", "20") in changes
    assert ("81.221", "81.921") in changes


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("repeated_key", [False, True])
def test_a_cell_moved_to_another_known_row_keeps_its_evidence(monkeypatch, reverse, repeated_key):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    old, new = _fragmented_table()
    value = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    for rows in (old, new):
        index = next(i for i, line in enumerate(rows) if line.startswith("10\t"))
        slots = rows[index].split("\t")[:3]
        rows[index] = "\t".join([*slots, value if rows is old else "", ""])
        if repeated_key:
            second_value = "812.540 đồng dùng để thanh toán các khoản phí khác theo thỏa thuận của hai bên"
            for key, has_value in (("6", rows is old), ("7", rows is new)):
                at = next(i for i, line in enumerate(rows) if line.startswith(f"{key}\t"))
                columns = rows[at].split("\t")
                rows[at] = "\t".join(["6", *columns[1:4], second_value if has_value else ""])
    index = next(i for i, line in enumerate(new) if line.startswith("11\t"))
    new[index] = "\t".join([*new[index].split("\t")[:-1], value])
    texts = "\n".join(old), "\n".join(new + _ADDED_ROWS)
    changes = _changes(compare_structured_texts(*(texts[::-1] if reverse else texts)))
    assert any(value in left for left, _ in changes)
    assert any(value in right for _, right in changes)
    if repeated_key:
        assert any(second_value in left for left, _ in changes)
        assert any(second_value in right for _, right in changes)
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes


@pytest.mark.parametrize("reverse", [False, True])
def test_fallback_keeps_a_single_inserted_or_deleted_amount_visible(reverse):
    old, new = _fragmented_table()
    row = next(i for i, line in enumerate(new) if line.startswith("5\t"))
    new[row] = new[row].removesuffix("75.155")
    new[10] = new[10].replace("79.799", "79.199")
    if reverse:
        old, new = new, old
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    assert (("", "75.155") if reverse else ("75.155", "")) in changes


def _enable_scan_cell_projection(monkeypatch):
    from app.engines import compact_alignment

    project = compact_alignment.build_table_aware_word_changes

    def project_scan_cells(old, new, projections, *args, **kwargs):
        # Tab text supplies the same cell spans as a scan here. Enable the
        # cell-aware projection used for OCR grids.
        for old_grid, new_grid, _, _ in projections:
            old_grid["ocr_cells"] = new_grid["ocr_cells"] = True
        return project(old, new, projections, *args, **kwargs)

    monkeypatch.setattr(compact_alignment, "build_table_aware_word_changes", project_scan_cells)


def test_fallback_preserves_a_long_cell_moved_in_another_grid(monkeypatch):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    long_cell = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    header = ["DANH MỤC THANH TOÁN", "STT\tLoại\tBên mua\tBên bán"]
    old_grid, new_grid = list(header), list(header)
    for i in range(1, 8):
        amount = long_cell if i == 2 else f"{900 + i}.650 đồng"
        old_grid.append(f"{i}\tMục khác\t{amount}\t")
        new_grid.append(f"{i}\tMục khác\t\t{amount}" if i == 2 else old_grid[-1])
    separator = ["Phần danh mục tiếp theo được áp dụng theo điều kiện đã nêu."]
    old, new = _fragmented_table()
    changes = _changes(compare_structured_texts(
        "\n".join(old_grid + separator + old),
        "\n".join(new_grid + separator + new + _ADDED_ROWS),
    ))
    assert (long_cell, "") in changes
    assert ("", long_cell) in changes
    assert ("79.199", "79.799") in changes
    assert ("", "\n".join(_ADDED_ROWS)) in changes


@pytest.mark.parametrize("rename_row,missing_divider", [(False, False), (True, False), (True, True)])
def test_fallback_keeps_evidence_of_a_move_inside_the_coarse_region(monkeypatch, rename_row, missing_divider):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    old, new = _fragmented_table()
    long_cell = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    for lines, destination in ((old, 3), (new, 4)):
        index = next(i for i, line in enumerate(lines) if line.startswith("10\t"))
        slots = lines[index].split("\t")[:3] + ["", ""]
        if rename_row and lines is new:
            slots[0] = "10A"
        slots[destination] = long_cell
        lines[index] = "\t".join(slots)
        if missing_divider and lines is old:
            lines[index] = lines[index].replace("thiết bị\tlần", "thiết bị lần")
    changes = _changes(compare_structured_texts("\n".join(old), "\n".join(new + _ADDED_ROWS)))

    assert any(long_cell in left for left, _ in changes)
    assert any(long_cell in right for _, right in changes)
    assert any("79.199" in left for left, _ in changes)
    assert any("79.799" in right for _, right in changes)
    assert any(_ADDED_ROWS[-1] in right for _, right in changes)
    if not rename_row:
        assert ("79.199", "79.799") in changes


def test_fallback_cannot_certify_reordered_rows_with_the_same_key():
    from app.engines.compact_alignment import _has_unresolved_table_positions

    left = "Mục\tKho lạnh\t2\nMục\tKho thường\t4"
    right = "\n".join(reversed(left.split("\n")))
    assert _has_unresolved_table_positions(
        left, right, {"start": 0, "end": len(left)}, {"start": 0, "end": len(right)},
    )


def test_anchor_cannot_split_a_reorder_into_false_amount_changes():
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.compact_alignment import _refine_table_projection

    old = "\n".join([
        "A01\tKho\tbộ\t1\t101.100", "A02\tPhí\tbộ\t4\t202.200",
        "A03\tThuê thiết bị\tlần\t3\t303.300", "A04\tPhí\tbộ\t4\t404.400",
        "A05\tKho\tbộ\t5\t505.500", "A06\tKho\tbộ\t6\t606.600",
    ])
    new = "\n".join([
        "A01\tKho\tbộ\t1\t101.100", "A04\tPhí\tbộ\t4\t404.400",
        "A03\tThuê thiết bị lần\t3\t303.300", "A02\tPhí\tbộ\t4\t202.201",
        "A05\tKho\tbộ\t5\t505.500", "A06\tKho\tbộ\t6\t606.600",
    ])
    whole = [{"type": "replace", "old_span": {"start": 0, "end": len(old)},
              "new_span": {"start": 0, "end": len(new)}}]
    assert _refine_table_projection({"own_text": old}, {"own_text": new}, whole, AlignmentBudget(), None) == whole


def _refine_pairs(old_text, new_text):
    from types import SimpleNamespace
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.compact_alignment import _refine_table_projection
    from app.schemas.alignment import validate_edits

    whole = [{"type": "replace", "old_span": {"start": 0, "end": len(old_text)},
              "new_span": {"start": 0, "end": len(new_text)}}]
    ops = _refine_table_projection(
        {"own_text": old_text}, {"own_text": new_text}, whole, AlignmentBudget(), None,
    )
    validate_edits(
        SimpleNamespace(own_text=old_text, body_offset=0),
        SimpleNamespace(own_text=new_text, body_offset=0),
        [SimpleNamespace(
            type=op["type"],
            old_span=SimpleNamespace(**op["old_span"]) if op.get("old_span") else None,
            new_span=SimpleNamespace(**op["new_span"]) if op.get("new_span") else None,
            old_anchor=op.get("old_anchor"),
            new_anchor=op.get("new_anchor"),
        ) for op in ops],
    )
    return [
        (old_text[op["old_span"]["start"]:op["old_span"]["end"]] if op.get("old_span") else "",
         new_text[op["new_span"]["start"]:op["new_span"]["end"]] if op.get("new_span") else "")
        for op in ops
    ]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("mode", ["no_empty_slot", "same_col_renamed", "empty_col0_swap"])
def test_transfers_and_swaps_keep_evidence_and_isolate_amount_edit(monkeypatch, reverse, mode):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    old, new = _fragmented_table()
    val = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    if mode == "no_empty_slot":
        i10o = next(i for i, line in enumerate(old) if line.startswith("10\t"))
        i10n = next(i for i, line in enumerate(new) if line.startswith("10\t"))
        i11n = next(i for i, line in enumerate(new) if line.startswith("11\t"))
        old[i10o] = "\t".join([*old[i10o].split("\t")[:3], val, "80.210"])
        new[i10n] = "\t".join([*new[i10n].split("\t")[:3], "200", "80.210"])
        new[i11n] = "\t".join([*new[i11n].split("\t")[:4], val])
    elif mode == "same_col_renamed":
        for rows, k10, k11, has_10 in ((old, "10", "11", True), (new, "10A", "11A", False)):
            i10 = next(i for i, line in enumerate(rows) if line.startswith("10\t"))
            i11 = next(i for i, line in enumerate(rows) if line.startswith("11\t"))
            rows[i10] = "\t".join([k10, *rows[i10].split("\t")[1:4], val if has_10 else ""])
            rows[i11] = "\t".join([k11, *rows[i11].split("\t")[1:4], "" if has_10 else val])
    else:
        for rows in (old, new):
            i6 = next(i for i, line in enumerate(rows) if line.startswith("6\t"))
            i7 = next(i for i, line in enumerate(rows) if line.startswith("7\t"))
            rows[i6] = f"\tPhí dịch vụ\tlần\t20\t{val if rows is old else ''}"
            rows[i7] = f"\tPhí dịch vụ\tlần\t20\t{val if rows is new else ''}"
    texts = "\n".join(old), "\n".join(new + _ADDED_ROWS)
    changes = _changes(compare_structured_texts(*(texts[::-1] if reverse else texts)))
    assert any(val in left for left, _ in changes)
    assert any(val in right for _, right in changes)
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes


@pytest.mark.parametrize("reverse", [False, True])
def test_renamed_moved_and_edited_cell_does_not_collapse_to_in_place_replace(monkeypatch, reverse):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    old, new = _fragmented_table()
    old[next(i for i, l in enumerate(old) if l.startswith("10\t"))] = "10\tThuê thiết bị\tlần\t911.650\t"
    new[next(i for i, l in enumerate(new) if l.startswith("10\t"))] = "10A\tThuê thiết bị\tlần\t\t911.750"
    texts = "\n".join(old), "\n".join(new + _ADDED_ROWS)
    changes = _changes(compare_structured_texts(*(texts[::-1] if reverse else texts)))
    collapsed = ("911.750", "911.650") if reverse else ("911.650", "911.750")
    assert collapsed not in changes
    assert any(("911.750" if reverse else "911.650") in left for left, _ in changes)
    assert any(("911.650" if reverse else "911.750") in right for _, right in changes)
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes


def test_noncontiguous_repeated_subtotals_and_swaps_behave_safely():
    old, new = _fragmented_table()
    old[next(i for i, l in enumerate(old) if l.startswith("6\t"))] = "Cộng\tNhóm I\tlần\t20\t76.166"
    new[next(i for i, l in enumerate(new) if l.startswith("6\t"))] = "Cộng\tNhóm I\tlần\t20\t76.166"
    old[next(i for i, l in enumerate(old) if l.startswith("14\t"))] = "Cộng\tNhóm II\tlần\t44\t129.199"
    new[next(i for i, l in enumerate(new) if l.startswith("14\t"))] = "Cộng\tNhóm II\tlần\t44\t129.799"
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    assert ("79.199", "79.799") in changes
    assert ("129.199", "129.799") in changes

    old_swap = "\n".join([
        "A01\tKho\tbộ\t1\t101.100", "6\tKho lạnh\tbộ\t4\t202.200",
        "A03\tThuê thiết bị\tlần\t3\t303.300", "6\tKho thường\tbộ\t4\t404.400",
        "A05\tKho\tbộ\t5\t505.500", "A06\tKho\tbộ\t6\t606.600",
    ])
    new_swap = "\n".join([
        "A01\tKho\tbộ\t1\t101.100", "6\tKho thường\tbộ\t4\t404.401",
        "A03\tThuê thiết bị\tlần\t3\t303.300", "6\tKho lạnh\tbộ\t4\t202.201",
        "A05\tKho\tbộ\t5\t505.500", "A06\tKho\tbộ\t6\t606.600",
    ])
    swap_pairs = _refine_pairs(old_swap, new_swap)
    assert ("202.200", "404.401") not in swap_pairs
    assert ("404.400", "202.201") not in swap_pairs


def test_localized_reorder_renumbering_and_unrelated_tables():
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.compact_alignment import _refine_table_projection

    old_r = [_row(r) for r in _ROWS]
    new_r = list(old_r)
    new_r[5], new_r[7] = new_r[7], new_r[5]
    new_r[14] = new_r[14].replace("85.265", "85.965")
    reorder_pairs = _refine_pairs("\n".join(old_r), "\n".join(new_r))
    assert ("76.166", "78.188") not in reorder_pairs
    assert ("85.265", "85.965") in reorder_pairs

    old_ren = "\n".join(f"{i}\tPhí loại {i}\tbộ\t{i}\t{100 * i}.000" for i in range(1, 7))
    new_ren = "\n".join(f"{i - 1}\tPhí loại {i}\tbộ\t{i}\t{100 * i}.000" for i in range(2, 7))
    ren_pairs = _refine_pairs(old_ren, new_ren)
    assert ("100.000", "200.000") not in ren_pairs
    assert ("200.000", "300.000") not in ren_pairs

    old_u = "\n".join(f"{i}\tKho lạnh loại {i}\tbộ\t{i}\t{100 + i}.000" for i in range(1, 11))
    new_u = "\n".join(f"{i}\tBảo hiểm gói {i}\ttháng\t{20 + i}\t{500 + i}.000" for i in range(1, 11))
    whole_u = [{"type": "replace", "old_span": {"start": 0, "end": len(old_u)},
                "new_span": {"start": 0, "end": len(new_u)}}]
    assert _refine_table_projection({"own_text": old_u}, {"own_text": new_u}, whole_u, AlignmentBudget(), None) == whole_u


def test_wrapped_row_edit_and_edge_empty_tabs_validate():
    old_w = [
        "BIỂU PHÍ", "Mã hàng\tTên khoản\tĐơn vị\tSố lượng\tĐơn giá",
        "A01\tKho\tbộ\t3\t101.100", "A02\tThiết bị\tbộ", "12\t202.114",
        "A03\tVận chuyển\tbộ\t15\t203.121", "A04\tVật tư\tbộ\t18\t777.777",
        "A05 Phụ phí kho", "205.135", "bộ", "21", "A06\tBảo quản\tbộ\t24\t206.142",
    ]
    new_w = [*old_w[:3], "A02\tThiết bị\tbộ\t12\t202.999", old_w[5],
             old_w[6].replace("777.777", "777.877"), "A05\tPhụ phí kho\tbộ\t21\t205.135", old_w[-1]]
    changes = _changes(compare_structured_text("\n".join(old_w), "\n".join(new_w)))
    assert ("202.114", "202.999") in changes
    assert ("777.777", "777.877") in changes

    old_edge = "\n".join([
        "\tKho\t911.650\t", "2\tVật tư\tlần\t8\t72.122", "3\tPhí\tlần\t11\t73.133",
        "4\tKho\tlần\t14\t74.144", "5\tKho\tlần\t17\t75.155", "\tCuối\t888.888\t",
    ])
    new_edge = "\n".join([
        "\tKho\t\t911.650", "2\tVật tư\tlần\t8\t72.122", "3\tPhí\tlần\t11\t73.933",
        "4\tKho\tlần\t14\t74.144", "5\tKho\tlần\t17\t75.155", "\tCuối\t\t888.888",
    ])
    edge_pairs = _refine_pairs(old_edge, new_edge)
    assert ("73.133", "73.933") in edge_pairs
    assert any("911.650" in left for left, _ in edge_pairs)
    assert any("911.650" in right for _, right in edge_pairs)
    assert any("888.888" in left for left, _ in edge_pairs)
    assert any("888.888" in right for _, right in edge_pairs)


@pytest.mark.parametrize("reverse", [False, True])
def test_codex_adversarial_reorder_wrap_repeat_and_trailing_divider(reverse):
    tail = "\nX\tFees\titem\t20\t79.199\nY\tFixed\titem\t19\t983.444"
    expected_amt = ("79.799", "79.199") if reverse else ("79.199", "79.799")

    def run_pair(old_prefix, new_prefix):
        left, right = old_prefix + tail, new_prefix + tail.replace("79.199", "79.799")
        return _refine_pairs(*( (right, left) if reverse else (left, right) ))

    # 1. Reordered and renumbered rows with edited amounts must not emit false replacements.
    reorder = run_pair(
        "1\tA\tunit\t70.700\n2\tB\tunit\t71.700",
        "1\tB\tunit\t71.701\n2\tA\tunit\t70.701",
    )
    assert ("70.700", "71.701") not in reorder and ("71.701", "70.700") not in reorder
    assert ("71.700", "70.701") not in reorder and ("70.701", "71.700") not in reorder
    assert expected_amt in reorder

    # 2. Wrap heuristic must not absorb a row whose key exists elsewhere on the opposite side.
    wrap = run_pair(
        "A\tDesc\tUnit\nK\t911.650\nZ\tParts\tunits\nK\tOther\nY\tFixed\titem\nK\tMore",
        "A\tDesc\tUnit\tK\t911.650\nZ\tParts\tunits\nK\tOther\nY\tFixed\titem\nK\tMore",
    )
    assert any("911.650" in left for left, _ in wrap)
    assert any("911.650" in right for _, right in wrap)
    assert expected_amt in wrap

    # 3. Ordinary in-place amount edit in adjacent repeated-key rows stays isolated.
    repeat = run_pair(
        "K\tA\tunit\t70.700\nK\tB\tunit\t71.700",
        "K\tA\tunit\t70.700\nK\tB\tunit\t71.701",
    )
    assert (("71.701", "71.700") if reverse else ("71.700", "71.701")) in repeat
    assert expected_amt in repeat

    # 4. Missing trailing divider keeps its row evidence.
    divider = run_pair("1\tA\tunit\t70.700\t", "1\tA\tunit\t70.700")
    assert ("1\tA\tunit\t70.700", "") in divider
    assert ("", "1\tA\tunit\t70.700") in divider
    assert expected_amt in divider


@pytest.mark.parametrize("reverse", [False, True])
def test_codex_r2_column_agnostic_reorder_repeat_and_outside_wrap_keys(reverse):
    from app.engines.alignment_budget import AlignmentBudget
    from app.engines.compact_alignment import _refine_table_projection

    tail = "\nX\tFees\titem\t20\t79.199\nY\tFixed\titem\t19\t983.444"
    expected_amt = ("79.799", "79.199") if reverse else ("79.199", "79.799")

    def run_pair(old_prefix, new_prefix):
        left, right = old_prefix + tail, new_prefix + tail.replace("79.199", "79.799")
        return _refine_pairs(*((right, left) if reverse else (left, right)))

    # 1a/1b/1c. Reordered+renumbered rows across numeric col 1, alnum col 2, or duplicate col 1.
    for old_p, new_p in (
        ("1\t100\tunit\t70.700\n2\t200\tunit\t71.700", "1\t200\tunit\t71.701\n2\t100\tunit\t70.701"),
        ("1\tunit\tSKU1\t70.700\n2\tunit\tSKU2\t71.700", "1\tunit\tSKU2\t71.701\n2\tunit\tSKU1\t70.701"),
        ("1\tA\tunit\t70.700\n2\tB\tunit\t71.700\n5\tA\tother\t99.999\n6\tB\tother\t88.888",
         "1\tB\tunit\t71.701\n2\tA\tunit\t70.701\n5\tA\tother\t99.999\n6\tB\tother\t88.888"),
    ):
        pairs = run_pair(old_p, new_p)
        assert not any("70.700" in l and "71.701" in r for l, r in pairs)
        assert not any("71.701" in l and "70.700" in r for l, r in pairs)
        assert expected_amt in pairs

    # 2. Repeated-key group with distinct stable labels in column 2 isolates both edits.
    rep = run_pair(
        "K\tFee\tAlpha\t70.700\nK\tFee\tBeta\t71.700",
        "K\tFee\tAlpha\t70.701\nK\tFee\tBeta\t71.701",
    )
    assert (("70.701", "70.700") if reverse else ("70.700", "70.701")) in rep
    assert (("71.701", "71.700") if reverse else ("71.700", "71.701")) in rep
    assert expected_amt in rep

    # 3. Wrap guard checks keys across the full node, even outside the projected slice.
    old3 = "A\tDesc\tUnit\nK\t911.650" + tail
    new3 = "A\tDesc\tUnit\tK\t911.750" + tail.replace("79.199", "79.799")
    suffix = "\nK\tOther\titem\t1\t10.000\nK\tMore\titem\t2\t20.000"
    a, b, la, lb = (new3 + suffix, old3 + suffix, len(new3), len(old3)) if reverse else (old3 + suffix, new3 + suffix, len(old3), len(new3))
    whole = [{"type": "replace", "old_span": {"start": 0, "end": la}, "new_span": {"start": 0, "end": lb}}]
    ops = _refine_table_projection({"own_text": a}, {"own_text": b}, whole, AlignmentBudget(), None)
    pairs3 = [
        (a[op["old_span"]["start"]:op["old_span"]["end"]] if op.get("old_span") else "",
         b[op["new_span"]["start"]:op["new_span"]["end"]] if op.get("new_span") else "")
        for op in ops
    ]
    assert ("911.650", "911.750") not in pairs3 and ("911.750", "911.650") not in pairs3
    assert any("K\t911.650" in (r if reverse else l) for l, r in pairs3)
    assert expected_amt in pairs3


@pytest.mark.parametrize("reverse", [False, True])
def test_codex_r3_numeric_renumber_composite_reorder_and_ocr_note_between_repeats(reverse):
    tail = "\nX\tFees\titem\t20\t79.199\nY\tFixed\titem\t19\t983.444"
    expected_amt = ("79.799", "79.199") if reverse else ("79.199", "79.799")

    def run_pair(old_prefix, new_prefix):
        left, right = old_prefix + tail, new_prefix + tail.replace("79.199", "79.799")
        return _refine_pairs(*((right, left) if reverse else (left, right)))

    # 1. Deleted + renumbered row with numeric ID in column 2 must not emit false 8000 <-> 8011.
    num = run_pair("1\tFee\t100\t8000\n2\tFee\t101\t8010", "1\tFee\t101\t8011")
    assert ("8000", "8011") not in num and ("8011", "8000") not in num
    assert expected_amt in num

    # 2. Composite (label, region) reorder must not emit false 8000 <-> 8021 or 8020 <-> 8001.
    comp = run_pair(
        "1\tA\tNorth\t8000\n2\tB\tNorth\t8010\n3\tA\tSouth\t8020\n4\tB\tSouth\t8030",
        "1\tA\tSouth\t8021\n2\tB\tNorth\t8011\n3\tA\tNorth\t8001\n4\tB\tSouth\t8031",
    )
    assert ("8000", "8021") not in comp and ("8021", "8000") not in comp
    assert ("8020", "8001") not in comp and ("8001", "8020") not in comp
    assert (("8031", "8030") if reverse else ("8030", "8031")) in comp
    assert expected_amt in comp

    # 3. Unchanged non-tab OCR line between repeated-key rows still isolates both edits.
    rep_old = "K\tFee\tAlpha\t70.700\nOCR note\nK\tFee\tBeta\t71.700"
    rep_new = rep_old.replace("70.700", "70.701").replace("71.700", "71.701")
    rep = run_pair(rep_old, rep_new)
    assert (("70.701", "70.700") if reverse else ("70.700", "70.701")) in rep
    assert (("71.701", "71.700") if reverse else ("71.700", "71.701")) in rep
    assert expected_amt in rep


@pytest.mark.parametrize("reverse", [False, True])
def test_codex_r4_tied_renumber_and_blank_cell_repeated_keys(reverse):
    tail = "\nX\tFees\titem\t20\t79.199\nY\tFixed\titem\t19\t983.444"
    expected_amt = ("79.799", "79.199") if reverse else ("79.199", "79.799")

    def run_pair(old_prefix, new_prefix):
        left, right = old_prefix + tail, new_prefix + tail.replace("79.199", "79.799")
        return _refine_pairs(*((right, left) if reverse else (left, right)))

    # 1. Tied distance when deleting + renumbering + editing quantity must not emit false 8000 <-> 8011.
    tied = run_pair("1\tFee\t100\t20\t8000\n2\tFee\t101\t30\t8010", "1\tFee\t101\t20\t8011")
    assert ("8000", "8011") not in tied and ("8011", "8000") not in tied
    assert expected_amt in tied

    # 2. Blank distinguishing cell in repeated-key rows still isolates both edits across an OCR note.
    blank_old = "K\tP\tM\t87000\nOCR note\nK\tP\t\t87010"
    blank_new = "K\tP\tM\t87001\nOCR note\nK\tP\t\t87011"
    blank = run_pair(blank_old, blank_new)
    assert (("87001", "87000") if reverse else ("87000", "87001")) in blank
    assert (("87011", "87010") if reverse else ("87010", "87011")) in blank
    assert expected_amt in blank

    # 3. Disturbed key-paired row sharing a changed cell with another disturbed row stays unsplit
    # even when the surviving row edited more columns than the reused ordinal key.
    disturbed = run_pair(
        "1\tSKU-A\t20\tUS\t8000\n2\tSKU-B\t30\tEU\t8010",
        "1\tSKU-B\t20\tUS\t8011",
    )
    assert ("8000", "8011") not in disturbed and ("8011", "8000") not in disturbed
    assert expected_amt in disturbed

    # 4. Composite (SKU-B, PACK) renumbering with unchanged duplicate SKU-B and PACK rows elsewhere.
    comp_old = "\n".join([
        "1\tSKU-A\tEACH\t20\tUS\t8000",
        "2\tSKU-B\tPACK\t30\tEU\t8010",
        "8\tSKU-B\tBOX\t1\tCA\t100",
        "9\tSKU-C\tPACK\t2\tUK\t200",
    ])
    comp_new = "\n".join([
        "1\tSKU-B\tPACK\t20\tUS\t8011",
        "8\tSKU-B\tBOX\t1\tCA\t100",
        "9\tSKU-C\tPACK\t2\tUK\t200",
    ])
    comp = run_pair(comp_old, comp_new)
    assert ("8000", "8011") not in comp and ("8011", "8000") not in comp
    assert expected_amt in comp


@pytest.mark.parametrize("reverse", [False, True])
def test_stable_key_rows_with_overlapping_quantity_edits_keep_amount_edits_isolated(reverse):
    old, new = _fragmented_table()
    for rows, q6, a6, q7, a7 in ((old, "10", "80.000", "20", "81.000"), (new, "20", "80.001", "30", "81.001")):
        i6 = next(i for i, line in enumerate(rows) if line.startswith("6\t"))
        i7 = next(i for i, line in enumerate(rows) if line.startswith("7\t"))
        rows[i6] = f"6\tSKU-6\tlần\t{q6}\t{a6}"
        rows[i7] = f"7\tSKU-7\tlần\t{q7}\t{a7}"
    texts = "\n".join(old), "\n".join(new)
    changes = _changes(compare_structured_text(*(texts[::-1] if reverse else texts)))
    assert (("80.001", "80.000") if reverse else ("80.000", "80.001")) in changes
    assert (("81.001", "81.000") if reverse else ("81.000", "81.001")) in changes
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes


@pytest.mark.parametrize("reverse", [False, True])
def test_edited_quantity_matching_ocr_fragmented_row_does_not_bury_amount_edit(reverse):
    old, new = _fragmented_table()
    # Row 12 is OCR-fragmented on old and has quantity 38; editing row 6 qty 38 -> 152 must not trigger a crossing.
    for rows, q1, q2, a1, a2 in (
        (old, 38, 152, "794.845", "117.849"),
        (new, 152, 155, "961.177", "929.162"),
    ):
        for k, cells in ((6, f"SKU-9294\tPACK\t{q1}\t{a1}"), (7, f"SKU-5677\tPACK\t{q2}\t{a2}")):
            i = next(idx for idx, row in enumerate(rows) if row.startswith(f"{k}\t"))
            rows[i] = f"{k}\t{cells}"
    texts = "\n".join(old), "\n".join(new)
    changes = _changes(compare_structured_text(*(texts[::-1] if reverse else texts)))
    assert (("79.799", "79.199") if reverse else ("79.199", "79.799")) in changes
    assert (("961.177", "794.845") if reverse else ("794.845", "961.177")) in changes
    assert (("929.162", "117.849") if reverse else ("117.849", "929.162")) in changes
