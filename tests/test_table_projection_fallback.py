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
def test_a_cell_moved_to_another_known_row_keeps_its_evidence(monkeypatch, reverse):
    from app.core.jobs import compare_structured_texts

    _enable_scan_cell_projection(monkeypatch)
    old, new = _fragmented_table()
    value = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    for rows in (old, new):
        index = next(i for i, line in enumerate(rows) if line.startswith("10\t"))
        slots = rows[index].split("\t")[:3]
        rows[index] = "\t".join([*slots, value if rows is old else "", ""])
    index = next(i for i, line in enumerate(new) if line.startswith("11\t"))
    new[index] = "\t".join([*new[index].split("\t")[:-1], value])
    texts = "\n".join(old), "\n".join(new + _ADDED_ROWS)
    changes = _changes(compare_structured_texts(*(texts[::-1] if reverse else texts)))
    assert any(value in left for left, _ in changes)
    assert any(value in right for _, right in changes)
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
