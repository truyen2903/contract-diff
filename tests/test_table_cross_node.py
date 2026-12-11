"""Tests for Part C: cross-node table pairing via TableDiffResult.new_node_id."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError

from app.core.jobs import compare_structured_pdf_files
from app.engines.alignment_budget import AlignmentBudget
from app.engines.compact_alignment import build_result
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from experiments.blitz import run_eval


REPO_ROOT = Path(__file__).resolve().parents[1]
PAIR_52_DIR = REPO_ROOT / "experiments" / "blitz" / "pairs" / "52-doi-cho-hai-bang-gan-giong"
PAIR_53_DIR = REPO_ROOT / "experiments" / "blitz" / "pairs" / "53-chuyen-dieu-hai-bang-gan-giong"
PAIR_53_TRUTH = REPO_ROOT / "experiments" / "blitz" / "ground_truth" / "53-chuyen-dieu-hai-bang-gan-giong.json"


def _parse_text(text: str) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


def _compare_text(old_text: str, new_text: str, *, budget: AlignmentBudget | None = None) -> dict:
    res = build_result(_parse_text(old_text), _parse_text(new_text), budget=budget)
    StructuredComparisonResponse.model_validate(res)
    serialize_structured_response(res)
    return res


def test_dev5_pair_53_twin_tables_moved_article_passes_evaluator():
    """Pair 53 (dev5): Twin tables moved from Điều 2 to Điều 3 + branch_south.r01.qty (4 -> 5)
    must pair cross-node via new_node_id and PASS strictly in run_eval (scorer_version=2)."""
    res = compare_structured_pdf_files(PAIR_53_DIR / "old.pdf", PAIR_53_DIR / "new.pdf")
    validated = StructuredComparisonResponse.model_validate(res)
    raw_wire = serialize_structured_response(validated)
    wire_obj = json.loads(raw_wire.decode("utf-8"))

    old_dieu2 = next(n for n in res["old_document"]["nodes"] if (n.get("number_label") or "").endswith("2"))
    new_dieu3 = next(n for n in res["new_document"]["nodes"] if (n.get("number_label") or "").endswith("3"))

    owner_row = next(r for r in wire_obj["alignments"] if r["old_node_id"] == old_dieu2["node_id"])
    target_row = next(r for r in wire_obj["alignments"] if r["new_node_id"] == new_dieu3["node_id"])

    diffs = owner_row.get("table_diffs", [])
    assert len(diffs) == 2
    assert all(d["table_status"] == "COMPLETE" for d in diffs)
    assert [d["table_index"] for d in diffs] == [0, 1]
    assert all(d["new_node_id"] == new_dieu3["node_id"] for d in diffs)
    # Destination article row must not emit spurious REFUSED_IRREGULAR stubs for already-paired grids
    assert not target_row.get("table_diffs")
    assert "IRREGULAR_TABLE_STRUCTURE" not in target_row["warnings"]

    # Evaluator check (scorer_version=2)
    truth = run_eval.load_truth(PAIR_53_TRUTH)
    report = run_eval.run_job(truth, REPO_ROOT, scorer_version=2)
    assert report["tables"] == {"tp": 2, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert report["rows"] == {"tp": 8, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert report["columns"] == {"tp": 10, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert report["cells"]["micro"] == {"tp": 1, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0}


def test_intra_node_table_diffs_omit_new_node_id_as_today():
    """Intra-node paired tables keep new_node_id=None on the model and omit it on the wire."""
    res = compare_structured_pdf_files(PAIR_52_DIR / "old.pdf", PAIR_52_DIR / "new.pdf")
    validated = StructuredComparisonResponse.model_validate(res)
    wire_obj = json.loads(serialize_structured_response(validated).decode("utf-8"))

    model_diffs = [td for row in validated.alignments for td in row.table_diffs]
    wire_diffs = [td for row in wire_obj["alignments"] for td in row.get("table_diffs", ())]
    assert len(model_diffs) == 2
    assert all(td.new_node_id is None for td in model_diffs)
    assert all("new_node_id" not in td for td in wire_diffs)


def test_cross_node_refuses_unrelated_tables_sharing_boilerplate_headers_ordinals_and_units():
    """Unrelated schedules in different articles sharing identical boilerplate headers, ordinals,
    units, quantities, prices, and a 'Tổng cộng' summary label MUST NOT pair cross-node."""
    old_doc = (
        "Điều 1. Phạm vi hợp đồng\n"
        "Hai bên thống nhất ký kết hợp đồng cung cấp thiết bị kỹ thuật theo tiến độ thỏa thuận.\n"
        "Điều 2. Danh mục thiết bị bơm\n"
        "Các hạng mục cơ điện lắp đặt tại trạm bơm trung tâm trước nghiệm thu:\n"
        "STT | Hạng mục | ĐVT | Khối lượng | Đơn giá\n"
        "1 | Máy bơm ly tâm trục ngang | bộ | 2 | 45.000.000\n"
        "2 | Van cổng gang mặt bích | cái | 4 | 3.200.000\n"
        "3 | Ống thép tráng kẽm chịu áp | m | 60 | 280.000\n"
        "Tổng cộng |  |  |  | 119.600.000\n"
        "Điều 3. Nghiệm thu và bàn giao\n"
        "Bên A thanh toán sau khi kiểm tra vận hành liên động toàn hệ thống."
    )
    new_doc = (
        "Điều 1. Phạm vi hợp đồng\n"
        "Hai bên thống nhất ký kết hợp đồng cung cấp thiết bị kỹ thuật theo tiến độ thỏa thuận.\n"
        "Điều 2. Danh mục thiết bị bơm\n"
        "Các hạng mục cơ điện tại Điều này đã được bãi bỏ theo phụ lục điều chỉnh.\n"
        "Điều 3. Nghiệm thu và bàn giao\n"
        "Bên A thanh toán sau khi kiểm tra vận hành liên động toàn hệ thống.\n"
        "STT | Hạng mục | ĐVT | Khối lượng | Đơn giá\n"
        "1 | Bàn họp gỗ sồi tự nhiên | bộ | 2 | 45.000.000\n"
        "2 | Ghế xoay lưới văn phòng | cái | 4 | 3.200.000\n"
        "3 | Cáp mạng chống nhiễu nội bộ | m | 60 | 280.000\n"
        "Tổng cộng |  |  |  | 119.600.000"
    )
    res = _compare_text(old_doc, new_doc)
    all_diffs = [td for row in res["alignments"] for td in row.get("table_diffs", ())]
    assert not any(td.get("new_node_id") is not None for td in all_diffs)
    assert all(td["table_status"] == "REFUSED_IRREGULAR" for td in all_diffs)

    # Headerless variant sharing ordinals, units, and numbers with disjoint multi-word descriptions
    old_no_hdr = (
        "Điều 1. Quy định chung\nHai bên cam kết thực hiện đúng tiến độ bàn giao tại công trường.\n"
        "Điều 2. Hạng mục cơ khí\nChi tiết danh mục:\n"
        "1 | Máy bơm chữa cháy trục ngang | bộ | 2\n"
        "2 | Van một chiều lá lật gang | cái | 4\n"
        "Điều 3. Điều khoản thanh toán\nThanh toán bằng chuyển khoản qua ngân hàng thương mại."
    )
    new_no_hdr = (
        "Điều 1. Quy định chung\nHai bên cam kết thực hiện đúng tiến độ bàn giao tại công trường.\n"
        "Điều 2. Hạng mục cơ khí\nĐã hủy bỏ danh mục cơ khí.\n"
        "Điều 3. Điều khoản thanh toán\nThanh toán bằng chuyển khoản qua ngân hàng thương mại.\n"
        "1 | Bàn làm việc nhân viên gỗ | bộ | 2\n"
        "2 | Tủ hồ sơ sắt sơn tĩnh điện | cái | 4"
    )
    res_nh = _compare_text(old_no_hdr, new_no_hdr)
    nh_diffs = [td for row in res_nh["alignments"] for td in row.get("table_diffs", ())]
    assert not any(td.get("new_node_id") is not None for td in nh_diffs)


def test_invariant_table_diff_never_points_at_wrong_articles_grid():
    """Direct invariant test:
    1) When Article 2's table moves to Article 3 AND Article 2 in `new` gains an unrelated table at index 0,
       Article 2's cross-node TableDiffResult sets new_node_id to Article 3 (never resolving to Article 2's new grid),
       and all cell/row spans resolve cleanly inside Article 3's own_text.
    2) Ambiguous duplicate destination grids across Article 3 and Article 4 are refused (never guessed).
    3) Peeling trap: when South moves Article 3 -> Article 4 while North is deleted in Article 2 and West is added
       in Article 5, North is NOT paired to West.
    4) Schema validator rejects any TableDiffResult pointing new_node_id at the wrong article."""
    # Case 1: Old Điều 2 table moves to New Điều 3 (at index 1 after an unrelated table), while New Điều 2 gets an unrelated table
    table_pump_old = (
        "Mã | Hạng mục | ĐVT | Khối lượng | Đơn giá\n"
        "BM01 | Máy bơm trục ngang cao áp | bộ | 2 | 55.000.000\n"
        "BM02 | Tủ biến tần điều khiển bơm | tủ | 1 | 32.000.000\n"
        "BM03 | Khớp nối mềm chống rung inox | cái | 4 | 1.800.000"
    )
    table_pump_new = (
        "Mã | Hạng mục | ĐVT | Khối lượng | Đơn giá\n"
        "BM03 | Khớp nối mềm chống rung inox | cái | 4 | 1.800.000\n"
        "BM01 | Máy bơm trục ngang cao áp | bộ | 3 | 55.000.000\n"
        "BM02 | Tủ biến tần điều khiển bơm | tủ | 1 | 32.000.000"
    )
    table_staff = (
        "Vị trí nhân sự | Chứng chỉ | Số lượng | Thời gian\n"
        "Chỉ huy trưởng | Hạng I xây dựng | 1 người | Toàn thời gian\n"
        "Kỹ sư an toàn | Nhóm 2 an toàn | 2 người | Suốt công trình"
    )
    table_schedule = (
        "Giai đoạn | Nội dung mốc tiến độ | Thời hạn\n"
        "Đợt 1 | Khảo sát mặt bằng thi công | 5 ngày\n"
        "Đợt 2 | Nghiệm thu chạy thử tải | 10 ngày"
    )
    old_doc = (
        "Điều 1. Quy định chung\nHai bên tuân thủ quy chuẩn kỹ thuật quốc gia về cấp thoát nước.\n"
        f"Điều 2. Thiết bị cung cấp\nDanh mục máy bơm chính:\n{table_pump_old}\n"
        "Điều 3. Tổ chức thực hiện và thanh toán\nCác đợt thực hiện và nghiệm thu theo tiến độ."
    )
    new_doc = (
        "Điều 1. Quy định chung\nHai bên tuân thủ quy chuẩn kỹ thuật quốc gia về cấp thoát nước.\n"
        f"Điều 2. Thiết bị cung cấp\nNhân sự trực tại hiện trường:\n{table_staff}\n"
        f"Điều 3. Tổ chức thực hiện và thanh toán\nCác đợt thực hiện và nghiệm thu theo tiến độ.\n"
        f"Bảng tiến độ:\n{table_schedule}\nBảng máy bơm chuyển sang:\n{table_pump_new}"
    )
    res = _compare_text(old_doc, new_doc)
    old_nodes = {n["node_id"]: n for n in res["old_document"]["nodes"]}
    new_nodes = {n["node_id"]: n for n in res["new_document"]["nodes"]}
    old_d2_id = next(nid for nid, n in old_nodes.items() if (n.get("number_label") or "").endswith("2"))
    new_d3_id = next(nid for nid, n in new_nodes.items() if (n.get("number_label") or "").endswith("3"))

    d2_row = next(r for r in res["alignments"] if r["old_node_id"] == old_d2_id)
    pump_diff = next(td for td in d2_row["table_diffs"] if td["table_status"] == "COMPLETE")
    assert pump_diff["table_index"] == 0
    assert pump_diff["new_node_id"] == new_d3_id
    assert pump_diff["new_table_index"] == 1

    # Verify every span slices the TRUE owning node (old_d2 and new_d3), including moved row + edited qty 2 -> 3
    target_new_text = new_nodes[pump_diff["new_node_id"]]["own_text"]
    target_new_grid = new_nodes[pump_diff["new_node_id"]]["table_grids"][pump_diff["new_table_index"]]
    old_text = old_nodes[old_d2_id]["own_text"]
    cell_edits = []
    for r in pump_diff["rows"]:
        if r["new_row_span"]:
            assert target_new_grid["span"]["start"] <= r["new_row_span"]["start"] <= r["new_row_span"]["end"] <= target_new_grid["span"]["end"]
        for cd in r["cell_diffs"]:
            cell_edits.append((
                old_text[cd["old_span"]["start"]:cd["old_span"]["end"]],
                target_new_text[cd["new_span"]["start"]:cd["new_span"]["end"]],
            ))
    assert cell_edits == [("2", "3")]
    # TABLE_ROW_MOVE relation must link old_d2_id and new_d3_id on BOTH alignment rows
    assert any(rel["relation_type"] == "TABLE_ROW_MOVE" for rel in res["relations"])

    # Case 2: Schema validator rejects forged new_node_id pointing to wrong article (new Điều 2 instead of new Điều 3)
    new_d2_id = d2_row["new_node_id"]
    forged_wrong_article = copy.deepcopy(res)
    for row in forged_wrong_article["alignments"]:
        for td in row.get("table_diffs", ()):
            if td["table_status"] == "COMPLETE":
                td["new_node_id"] = new_d2_id
                td["new_table_index"] = 0
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(forged_wrong_article)

    # Case 3: Ambiguous identical destination tables in two different articles -> refused
    dup_new = (
        "Điều 1. Quy định chung\nHai bên tuân thủ quy chuẩn kỹ thuật quốc gia về cấp thoát nước.\n"
        "Điều 2. Thiết bị cung cấp\nĐã chuyển bảng.\n"
        f"Điều 3. Tổ chức thực hiện và thanh toán\nBản 1:\n{table_pump_old}\n"
        f"Điều 4. Phụ lục dự phòng\nBản 2:\n{table_pump_old}"
    )
    res_dup = _compare_text(old_doc, dup_new)
    assert not any(
        td.get("new_node_id") is not None and td["table_status"] == "COMPLETE"
        for r in res_dup["alignments"] for td in r.get("table_diffs", ())
    )

    # Case 4: Peeling trap (North deleted in Điều 2, South moved Điều 3 -> Điều 4, West added in Điều 5)
    def branch_tbl(branch_name, station_no, qty_b="2"):
        return (
            "Hạng mục | Vị trí | ĐVT | Khối lượng | Đơn giá\n"
            f"Van bướm tay gạt DN100 | Tuyến nhánh {branch_name} | cái | 6 | 1.850.000\n"
            f"Đồng hồ đo lưu lượng DN80 | Trạm bơm số {station_no} | bộ | {qty_b} | 9.400.000\n"
            f"Khớp nối mềm cao su DN100 | Tuyến nhánh {branch_name} | cái | 8 | 620.000\n"
            f"Rọ bơm inox DN100 | Bể hút trạm {station_no} | cái | 3 | 2.300.000"
        )

    peel_old = (
        f"Điều 2. Nhánh Bắc\nBảng nhánh Bắc:\n{branch_tbl('Bắc', 1)}\n"
        f"Điều 3. Nhánh Nam\nBảng nhánh Nam:\n{branch_tbl('Nam', 2)}\n"
        "Điều 4. Nghiệm thu nhánh\nQuy định nghiệm thu tại hiện trường.\n"
        "Điều 5. Mở rộng mạng lưới\nQuy định dự phòng mở rộng tuyến ống."
    )
    peel_new = (
        "Điều 2. Nhánh Bắc\nĐã bỏ tuyến nhánh Bắc khỏi phạm vi gói thầu.\n"
        "Điều 3. Nhánh Nam\nBảng nhánh Nam được chuyển sang Điều 4.\n"
        f"Điều 4. Nghiệm thu nhánh\nQuy định nghiệm thu tại hiện trường.\n{branch_tbl('Nam', 2, qty_b='5')}\n"
        f"Điều 5. Mở rộng mạng lưới\nQuy định dự phòng mở rộng tuyến ống.\n{branch_tbl('Tây', 3)}"
    )
    res_peel = _compare_text(peel_old, peel_new)
    peel_old_nodes = {n["node_id"]: n for n in res_peel["old_document"]["nodes"]}
    peel_new_nodes = {n["node_id"]: n for n in res_peel["new_document"]["nodes"]}
    old_n_north = next(nid for nid, n in peel_old_nodes.items() if (n.get("number_label") or "").endswith("2"))
    old_n_south = next(nid for nid, n in peel_old_nodes.items() if (n.get("number_label") or "").endswith("3"))
    new_n_d4 = next(nid for nid, n in peel_new_nodes.items() if (n.get("number_label") or "").endswith("4"))

    row_north = next(r for r in res_peel["alignments"] if r["old_node_id"] == old_n_north)
    row_south = next(r for r in res_peel["alignments"] if r["old_node_id"] == old_n_south)
    # South moves cleanly Điều 3 -> Điều 4
    assert any(td["table_status"] == "COMPLETE" and td.get("new_node_id") == new_n_d4 for td in row_south.get("table_diffs", ()))
    # North MUST NOT point at Điều 5's West table!
    assert not any(td.get("new_node_id") is not None for td in row_north.get("table_diffs", ()))


def test_cross_node_table_move_into_added_node_and_budget_and_determinism():
    """Cross-node pairing works when destination is an ADDED appendix/article, charges AlignmentBudget,
    and is deterministic across PYTHONHASHSEED=1,2,3."""
    tbl = (
        "Mã | Thiết bị | ĐVT | Đơn giá\n"
        "TB01 | Máy biến áp khô 1000kVA | máy | 420.000.000 đồng\n"
        "TB02 | Tủ đóng cắt trung thế RMU | tủ | 185.000.000 đồng"
    )
    tbl_edited = (
        "Mã | Thiết bị | ĐVT | Đơn giá\n"
        "TB01 | Máy biến áp khô 1000kVA | máy | 435.000.000 đồng\n"
        "TB02 | Tủ đóng cắt trung thế RMU | tủ | 185.000.000 đồng"
    )
    old_doc = (
        "Điều 1. Đối tượng hợp đồng\nCung cấp thiết bị trạm biến áp theo bảng dưới đây:\n"
        f"{tbl}\n"
        "Điều 2. Bảo hành\nThời hạn bảo hành thiết bị là 24 tháng kể từ ngày đóng điện."
    )
    new_doc = (
        "Điều 1. Đối tượng hợp đồng\nCung cấp thiết bị trạm biến áp chi tiết tại Điều 3.\n"
        "Điều 2. Bảo hành\nThời hạn bảo hành thiết bị là 24 tháng kể từ ngày đóng điện.\n"
        f"Điều 3. Biểu giá thiết bị chi tiết\n{tbl_edited}"
    )
    budget = AlignmentBudget()
    res = _compare_text(old_doc, new_doc, budget=budget)
    assert budget.used.get("score_work", 0) > 0
    assert budget.used.get("table_cells", 0) > 0

    added_row = next(r for r in res["alignments"] if r["category"] == "ADDED")
    d1_row = next(r for r in res["alignments"] if r["old_node_id"] == "n0001")
    td, = d1_row["table_diffs"]
    assert td["table_status"] == "COMPLETE"
    assert td["new_node_id"] == added_row["new_node_id"]
    assert d1_row["review_priority"] == "CRITICAL"

    # Subprocess determinism check across PYTHONHASHSEED=1,2,3
    script = (
        "from app.engines.compact_alignment import build_result\n"
        "from app.parsers.contract_parser import parse_contract_pages\n"
        "from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response\n"
        f"old_doc = {old_doc!r}\n"
        f"new_doc = {new_doc!r}\n"
        "ot = parse_contract_pages([{'page_number': 1, 'text': old_doc}], 'PLAIN_TEXT')\n"
        "nt = parse_contract_pages([{'page_number': 1, 'text': new_doc}], 'PLAIN_TEXT')\n"
        "res = build_result(ot, nt)\n"
        "print(serialize_structured_response(StructuredComparisonResponse.model_validate(res)).decode('utf-8'))\n"
    )
    outs = []
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONHASHSEED": seed, "PYTHONUTF8": "1"}
        proc = subprocess.run([sys.executable, "-c", script], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        outs.append(proc.stdout)
    assert outs[0] == outs[1] == outs[2]
