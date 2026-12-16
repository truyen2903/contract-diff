"""A table whose cells one side failed to split must not bury real edits."""

from app.services.structured_comparison_service import compare_structured_text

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


def test_amount_edit_stays_visible_when_old_table_is_split_into_grids():
    old = list(_HEADER)
    for r in _ROWS:
        if r[0] in (5, 8, 12):  # rows the old scan could not split into cells
            old += [f"{r[0]} {r[1]}", r[4], str(r[2]), str(r[3])]
        else:
            old.append(_row(r))
    new = _HEADER + [_row(r) for r in _ROWS]
    new[2 + 8] = new[2 + 8].replace("79.199", "79.799")
    changes = _changes(compare_structured_text("\n".join(old), "\n".join(new)))
    assert ("79.199", "79.799") in changes
    assert all(len(o.split()) + len(n.split()) < 20 for o, n in changes)


def test_well_split_tables_keep_their_cell_level_changes():
    old = _HEADER + [_row(r) for r in _ROWS]
    new = list(old)
    new[2 + 3] = new[2 + 3].replace("74.144", "-74.144")
    assert _changes(compare_structured_text("\n".join(old), "\n".join(new))) == [("74.144", "-74.144")]


def test_only_a_block_of_rows_counts_as_buried():
    from app.engines.compact_alignment import _largest_op

    long_cell = "911.650 đồng cho phí lưu kho thiết bị theo phụ lục hợp đồng đã ký kèm theo"
    one_line = f"1\tLưu kho\t{long_cell}"
    rows = "\n".join(f"{i}\tPhí\tlần\t{i}" for i in range(6))
    whole = lambda text: [{"type": "delete", "old_span": {"start": 0, "end": len(text)}, "new_span": None}]
    assert _largest_op(one_line, "", whole(one_line)) == 0
    assert _largest_op(rows, "", whole(rows)) == 24
