"""Tests for Part B: safe column pairing + deterministic COLUMN_ALIGNMENT_AMBIGUOUS warning."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from app.core.jobs import compare_structured_pdf_files
from app.engines.compact_alignment import build_result
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response


REPO_ROOT = Path(__file__).resolve().parents[1]
PAIR_57_DIR = REPO_ROOT / "experiments" / "blitz" / "pairs" / "57-xoa-cot-them-cot-cung-tieu-de"


def _parse_text(text: str) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


def _compare_full(old_text: str, new_text: str) -> dict:
    res = build_result(_parse_text(old_text), _parse_text(new_text))
    StructuredComparisonResponse.model_validate(res)
    serialize_structured_response(res)
    return res


def _single_table_diff(old_text: str, new_text: str) -> tuple[dict, dict]:
    res = _compare_full(old_text, new_text)
    diffs = [d for row in res["alignments"] for d in row.get("table_diffs", ())]
    assert len(diffs) == 1
    return res, diffs[0]


def _cell_pair_texts(res: dict, diff: dict) -> list[tuple[int | None, int | None, str, str]]:
    old_own = next(n["own_text"] for n in res["old_document"]["nodes"] if n.get("table_grids"))
    new_own = next(n["own_text"] for n in res["new_document"]["nodes"] if n.get("table_grids"))
    out = []
    for row in diff["rows"]:
        for cell in row["cell_diffs"]:
            o_txt = old_own[cell["old_span"]["start"]:cell["old_span"]["end"]] if cell["old_span"] else ""
            n_txt = new_own[cell["new_span"]["start"]:cell["new_span"]["end"]] if cell["new_span"] else ""
            out.append((cell["col_index_old"], cell["col_index_new"], o_txt, n_txt))
    return out


def test_ce1_neighbor_swap_with_in_place_rewritten_ghi_chu_keeps_edits_visible():
    """(1) Neighboring Mã and ĐVT swap while middle 'Ghi chú' stays at col 1 and both cells are rewritten:
    edits stay visible as cell changes (no UNCHANGED rows, no lost diffs) and COLUMN_ALIGNMENT_AMBIGUOUS fires."""
    old_doc = (
        "Điều 1. Danh mục vật tư\n"
        "Mã | Ghi chú | ĐVT\n"
        "VT01 | Nhập khẩu nguyên chiếc | bộ\n"
        "VT02 | Bảo hành tại công trường | cái"
    )
    new_doc = (
        "Điều 1. Danh mục vật tư\n"
        "ĐVT | Ghi chú | Mã\n"
        "bộ | Kiểm định độc lập trước giao | VT01\n"
        "cái | Chứng chỉ xuất xưởng đầy đủ | VT02"
    )
    res, diff = _single_table_diff(old_doc, new_doc)

    col_pairs = {(c["old_col"], c["new_col"]) for c in diff["columns"]}
    assert col_pairs == {(0, 2), (1, 1), (2, 0)}
    assert len(diff["rows"]) == 2
    assert all(r["status"] == "MODIFIED" for r in diff["rows"])
    assert "UNCHANGED" not in {r["status"] for r in diff["rows"]}

    edits = _cell_pair_texts(res, diff)
    assert edits == [
        (1, 1, "Nhập khẩu nguyên chiếc", "Kiểm định độc lập trước giao"),
        (1, 1, "Bảo hành tại công trường", "Chứng chỉ xuất xưởng đầy đủ"),
    ]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in diff["warnings"]
    assert diff["needs_review"] is True


def test_ce2_two_fully_rewritten_text_columns_swapped_keep_edits_visible():
    """(2) Two fully rewritten text columns swap positions: neither column is dropped, all cell edits stay visible,
    and COLUMN_ALIGNMENT_AMBIGUOUS warns that the header-only pairing lacks body overlap."""
    old_doc = (
        "Điều 1. Đặc tính kỹ thuật\n"
        "Mã | ĐVT | Quy cách | Ghi chú\n"
        "M01 | bộ | Thép mạ kẽm nhúng nóng | Giao đợt một tại trạm\n"
        "M02 | cái | Đồng đỏ nguyên chất mềm | Giao đợt hai tại kho"
    )
    new_doc = (
        "Điều 1. Đặc tính kỹ thuật\n"
        "Mã | ĐVT | Ghi chú | Quy cách\n"
        "M01 | bộ | Thanh toán sau nghiệm thu | Nhôm hợp kim đúc áp lực\n"
        "M02 | cái | Giữ lại năm phần trăm | Nhựa tổng hợp chịu nhiệt"
    )
    res, diff = _single_table_diff(old_doc, new_doc)

    col_pairs = {(c["old_col"], c["new_col"]) for c in diff["columns"]}
    assert col_pairs == {(0, 0), (1, 1), (2, 3), (3, 2)}
    assert len(diff["rows"]) == 2
    assert all(r["status"] == "MODIFIED" for r in diff["rows"])

    edits = set(_cell_pair_texts(res, diff))
    assert edits == {
        (2, 3, "Thép mạ kẽm nhúng nóng", "Nhôm hợp kim đúc áp lực"),
        (3, 2, "Giao đợt một tại trạm", "Thanh toán sau nghiệm thu"),
        (2, 3, "Đồng đỏ nguyên chất mềm", "Nhựa tổng hợp chịu nhiệt"),
        (3, 2, "Giao đợt hai tại kho", "Giữ lại năm phần trăm"),
    }
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in diff["warnings"]


def test_ce3_shared_na_placeholder_does_not_rescue_unrelated_notes_column():
    """(3) A shared 'N/A' value must not count as body evidence for an unrelated 'Notes' column."""
    old_doc = (
        "Điều 1. Schedule\n"
        "Code | Qty | Notes\n"
        "C01 | 10 | N/A\n"
        "C02 | 20 | TCVN 5935-1\n"
        "C03 | 30 | IEC 60502-4"
    )
    new_doc = (
        "Điều 1. Schedule\n"
        "Code | Notes | Qty\n"
        "C01 | N/A | 10\n"
        "C02 | Net 30 days wire transfer | 20\n"
        "C03 | Milestone acceptance holdback | 30"
    )
    res, diff = _single_table_diff(old_doc, new_doc)

    assert {(c["old_col"], c["new_col"]) for c in diff["columns"]} == {(0, 0), (1, 2), (2, 1)}
    assert len(_cell_pair_texts(res, diff)) == 2
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in diff["warnings"]

    # Control: sharing a real non-placeholder note value suppresses COLUMN_ALIGNMENT_AMBIGUOUS.
    new_supported = (
        "Điều 1. Schedule\n"
        "Code | Notes | Qty\n"
        "C01 | TCVN 5935-1 | 10\n"
        "C02 | IEC 60840 | 20\n"
        "C03 | IEEE 404 | 30"
    )
    _, supported_diff = _single_table_diff(old_doc, new_supported)
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" not in supported_diff["warnings"]


def test_ce4_merged_header_giao_hang_ghi_chu_does_not_bypass_generic_header_treatment():
    """(4) Merged header 'Giao hàng / Ghi chú' (both 2-row grouped header and explicit slash header)
    must not bypass generic-header treatment in either row-key selection or ambiguity detection."""
    # 4a: 2-row grouped header producing 'Giao hàng / Ghi chú' and 'Thanh toán / Ghi chú'
    old_grouped = (
        "Điều 1. Tiến độ cung ứng\n"
        "| Mã | Giao hàng |  | Thanh toán |  |\n"
        "|  | ĐVT | Ghi chú | Đơn giá | Ghi chú |\n"
        "| A1 | bộ | TCVN 5935-1 | 100 | Tạm ứng đợt 1 |\n"
        "| A2 | cái | IEC 60502-4 | 200 | Tạm ứng đợt 2 |"
    )
    new_grouped = (
        "Điều 1. Tiến độ cung ứng\n"
        "| Mã | Giao hàng |  | Thanh toán |  |\n"
        "|  | ĐVT | Ghi chú | Đơn giá | Ghi chú |\n"
        "| A1 | bộ | Bàn giao tại chân công trình | 100 | Tạm ứng đợt 1 |\n"
        "| A2 | cái | Vận chuyển bằng xe cẩu chuyên dụng | 200 | Tạm ứng đợt 2 |"
    )
    _, grouped_diff = _single_table_diff(old_grouped, new_grouped)
    headers = {c["old_header"] for c in grouped_diff["columns"]}
    assert "Giao hàng / Ghi chú" in headers
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in grouped_diff["warnings"]

    # 4b: Explicit 'Giao hàng / Ghi chú' with unrelated numeric codes AND duplicate Vị trí values:
    # must NOT be chosen as identifying row key (rows stay paired as MODIFIED) and MUST emit COLUMN_ALIGNMENT_AMBIGUOUS.
    old_slash = (
        "Điều 1. Bảng phân bổ\n"
        "Vị trí | ĐVT | Giao hàng / Ghi chú | Đơn giá\n"
        "Khu A | bộ | 101 | 500\n"
        "Khu A | cái | 202 | 600"
    )
    new_slash = (
        "Điều 1. Bảng phân bổ\n"
        "Vị trí | ĐVT | Giao hàng / Ghi chú | Đơn giá\n"
        "Khu A | bộ | 808 | 500\n"
        "Khu A | cái | 909 | 600"
    )
    _, slash_diff = _single_table_diff(old_slash, new_slash)
    assert [r["status"] for r in slash_diff["rows"]] == ["MODIFIED", "MODIFIED"]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in slash_diff["warnings"]


def test_ce5_blank_template_column_next_to_rewritten_column_does_not_cause_split():
    """(5) A blank template column next to a rewritten column across a column reorder does not cause a split."""
    old_doc = (
        "Điều 1. Biểu mẫu vật tư\n"
        "| Mã | ĐVT | Quy cách | Ghi chú |\n"
        "| K01 | bộ | Ống thép mạ kẽm |  |\n"
        "| K02 | cái | Van gang mặt bích |  |"
    )
    new_doc = (
        "Điều 1. Biểu mẫu vật tư\n"
        "| Mã | ĐVT | Ghi chú | Quy cách |\n"
        "| K01 | bộ |  | Cáp đồng bọc nhựa |\n"
        "| K02 | cái |  | Đầu cốt ép thủy lực |"
    )
    res, diff = _single_table_diff(old_doc, new_doc)

    assert {(c["old_col"], c["new_col"]) for c in diff["columns"]} == {(0, 0), (1, 1), (2, 3), (3, 2)}
    assert all(c["status"] not in {"ADDED", "DELETED"} for c in diff["columns"])
    assert [r["status"] for r in diff["rows"]] == ["MODIFIED", "MODIFIED"]
    edits = _cell_pair_texts(res, diff)
    assert edits == [
        (2, 3, "Ống thép mạ kẽm", "Cáp đồng bọc nhựa"),
        (2, 3, "Van gang mặt bích", "Đầu cốt ép thủy lực"),
    ]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in diff["warnings"]

    # Control: moving a blank template column next to an unchanged column does NOT emit COLUMN_ALIGNMENT_AMBIGUOUS.
    unchanged_new = (
        "Điều 1. Biểu mẫu vật tư\n"
        "| Mã | ĐVT | Ghi chú | Quy cách |\n"
        "| K01 | bộ |  | Ống thép mạ kẽm |\n"
        "| K02 | cái |  | Van gang mặt bích |"
    )
    _, unchanged_diff = _single_table_diff(old_doc, unchanged_new)
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" not in unchanged_diff["warnings"]


def test_ce6_determinism_across_pythonhashseed_with_64_distinct_values():
    """(6) Subprocess test with PYTHONHASHSEED=1,2,3 and >32 (64) distinct cell values produces identical output."""
    script = r"""
import json
from app.engines.compact_alignment import build_result
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response

def run_case(match_index):
    old_rows = ["Mã | Hạng mục | ĐVT | Đơn giá | Ghi chú"]
    new_rows = ["Mã | Hạng mục | Ghi chú | ĐVT | Đơn giá"]
    for i in range(64):
        old_note = f"Tiêu chuẩn thử nghiệm mẫu số {i:03d}"
        if match_index == i:
            new_note = f"Tiêu chuẩn thử nghiệm lô số {i:03d}"
        else:
            new_note = f"Thanh toán chuyển khoản đợt riêng {i:03d}"
        old_rows.append(f"M{i:03d} | Thiết bị đóng cắt trạm biến áp {i:03d} | bộ | 150.000 | {old_note}")
        new_rows.append(f"M{i:03d} | Thiết bị đóng cắt trạm biến áp {i:03d} | {new_note} | bộ | 150.000")
    ot = parse_contract_pages([{"page_number": 1, "text": "Điều 1. Bảng\n" + "\n".join(old_rows)}], "PLAIN_TEXT")
    nt = parse_contract_pages([{"page_number": 1, "text": "Điều 1. Bảng\n" + "\n".join(new_rows)}], "PLAIN_TEXT")
    res = build_result(ot, nt)
    raw = serialize_structured_response(StructuredComparisonResponse.model_validate(res)).decode("utf-8")
    diff = res["alignments"][0]["table_diffs"][0]
    return {"raw": raw, "warnings": diff["warnings"]}

print(json.dumps({
    "none": run_case(-1),
    "in_sample": run_case(5),
    "past_sample": run_case(50),
}, ensure_ascii=False))
"""
    outputs = []
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONHASHSEED": seed, "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        outputs.append(proc.stdout)

    assert outputs[0] == outputs[1] == outputs[2], "Output differed across PYTHONHASHSEED=1,2,3"
    parsed = json.loads(outputs[0])
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in parsed["none"]["warnings"]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" not in parsed["in_sample"]["warnings"]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in parsed["past_sample"]["warnings"]


def test_ce7_dev5_pair_57_ghi_chu_carries_column_alignment_ambiguous():
    """(7) Pair 57 (dev5 PDF pair): paired Ghi chú columns stay paired (cell edits visible) and carry COLUMN_ALIGNMENT_AMBIGUOUS."""
    res = compare_structured_pdf_files(PAIR_57_DIR / "old.pdf", PAIR_57_DIR / "new.pdf")
    StructuredComparisonResponse.model_validate(res)
    serialize_structured_response(res)

    table_rows = [row for row in res["alignments"] if row.get("table_diffs")]
    assert len(table_rows) == 1
    owner = table_rows[0]
    diff, = owner["table_diffs"]

    ghi_chu = next(
        c for c in diff["columns"]
        if c["old_header"] == "Ghi chú" and c["new_header"] == "Ghi chú"
    )
    assert (ghi_chu["old_col"], ghi_chu["new_col"], ghi_chu["status"]) == (2, 5, "MOVED")
    assert len(diff["rows"]) == 5
    assert all(r["status"] == "MODIFIED" and len(r["cell_diffs"]) == 1 for r in diff["rows"])

    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in diff["warnings"]
    assert diff["needs_review"] is True
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in owner["warnings"]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in owner["review_reasons"]
    assert "COLUMN_ALIGNMENT_AMBIGUOUS" in res["warnings"]


def test_schema_validates_column_alignment_ambiguous_invariants():
    """Schema allows COLUMN_ALIGNMENT_AMBIGUOUS and enforces needs_review and owning-row propagation."""
    import copy
    import pytest
    from pydantic import ValidationError

    res, _ = _single_table_diff(
        "Điều 1. Bảng\nMã | ĐVT | Ghi chú\nA1 | bộ | TCVN 5935-1\nA2 | cái | IEC 60502-4",
        "Điều 1. Bảng\nMã | Ghi chú | ĐVT\nA1 | Thanh toán đợt 1 | bộ\nA2 | Thanh toán đợt 2 | cái",
    )
    StructuredComparisonResponse.model_validate(res)

    bad_table_flag = copy.deepcopy(res)
    bad_table_flag["alignments"][0]["table_diffs"][0]["needs_review"] = False
    with pytest.raises(ValidationError, match="needs_review"):
        StructuredComparisonResponse.model_validate(bad_table_flag)

    bad_prop = copy.deepcopy(res)
    bad_prop["alignments"][0]["review_reasons"] = [
        r for r in bad_prop["alignments"][0]["review_reasons"] if r != "COLUMN_ALIGNMENT_AMBIGUOUS"
    ]
    with pytest.raises(ValidationError, match="COLUMN_ALIGNMENT_AMBIGUOUS"):
        StructuredComparisonResponse.model_validate(bad_prop)

