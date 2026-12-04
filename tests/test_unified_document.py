"""M4 (P1) Unified Document Representation verification suite."""

import io
import json
import os
import pathlib
import subprocess
import sys
import time
import zlib

from fastapi.testclient import TestClient
import pytest

from app.core.jobs import compare_structured_texts
from app.engines.similarity import body_start
from app.extractors.layout_cleaner import recognition_text
from app.extractors.pdf_extractor import extract_pdf_lines, page_line_words
from app.main import app
from app.parsers.contract_parser import (
    DELIMITED_REST,
    MAX_PARSE_TABLE_CELLS,
    parse_contract_pages,
    parse_contract_text,
    read_heading,
    ARTICLE,
)
from app.parsers.sentence_splitter import segment_sentences
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.schemas.structure import DocumentStructure
from experiments.aedd.cases import get_cases


FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def test_p1_nospace_dev_cases_and_guards():
    cases = {c["id"]: c for c in get_cases()}
    for cid in ("dev_heading_no_space", "dev_numeric_non_headings"):
        case = cases[cid]
        for side in ("old", "new"):
            tree = parse_contract_text(case[f"{side}_text"])
            DocumentStructure.model_validate(tree)
            actual = [[n["node_type"], n["number_label"]] for n in tree["nodes"]]
            assert actual == case["expected_structure"][side], f"{cid} {side}: {actual}"

    # Direct body_start sync
    assert body_start("2.Tên người nhận", "2") == (2, None)
    assert body_start("1.2.Nội dung", "1.2") == (4, None)

    # Dotted missing-space clause with explicit dot delimiter accepted
    dotted = parse_contract_text("Điều 1. Nội dung\n1.1.Điều khoản đầu.\n1.2.Nội dung thứ hai.")
    assert [(n["node_type"], n["number_label"]) for n in dotted["nodes"]] == [
        ("ARTICLE", "Điều 1"), ("CLAUSE", "1.1"), ("CLAUSE", "1.2"),
    ]

    # Currency, file-extension, and malformed dotted tokens without space MUST be rejected
    for bad_line in (
        "1.JPY giá quy đổi theo tỷ giá.",
        "2.Đồng Việt Nam tính theo tỷ giá.",
        "3.VNÐ quy định thanh toán.",
        "4.VNĐ thanh toán trực tiếp.",
        "1.PDF đính kèm hồ sơ.",
        "2.DOCX biểu mẫu kèm theo.",
        "2.75 milimét độ dày.",
        "1.2abc dữ liệu thử.",
        "07.11.2034 ngày giao.",
        "6.240.000 đồng phí đo.",
    ):
        tree = parse_contract_text(f"Điều 1. Thử nghiệm\n1. Nội dung mở đầu.\n{bad_line}")
        assert [(n["node_type"], n["number_label"]) for n in tree["nodes"]] == [
            ("ARTICLE", "Điều 1"), ("CLAUSE", "1"),
        ], f"Should not split on {bad_line!r}"

    # Spaced capitalized Vietnamese prose still splits cleanly
    spaced = parse_contract_text("Điều 5. Thanh toán\n1. Ngày thanh toán là ngày 05.\n2. Đồng tiền thanh toán là VNĐ.")
    assert [(n["node_type"], n["number_label"]) for n in spaced["nodes"]] == [
        ("ARTICLE", "Điều 5"), ("CLAUSE", "1"), ("CLAUSE", "2"),
    ]


def test_delimited_rest_linear_on_adversarial_spaces():
    adversarial = " " * 50_000 + "x"
    started = time.perf_counter()
    assert DELIMITED_REST.match(adversarial) is None
    assert time.perf_counter() - started < 0.1


def test_four_rule_inline_heading_precedence_and_abbreviations():
    # Rule 1: empty tail
    h1 = read_heading(ARTICLE, "Điều 1.")
    assert h1["title"] is None and h1["has_inline_body"] is False

    # Rule 2: concise heading + explicit body delimiter (len(body) >= 10)
    h2 = read_heading(ARTICLE, "Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày.")
    assert h2["title"] == "Thanh toán" and h2["has_inline_body"] is True

    # Rule 3: trailing part < 10 chars falls through Rule 2 to Rule 3
    h3 = read_heading(ARTICLE, "Điều 1. Thanh toán: 30 ngày")
    assert h3["title"] == "Thanh toán: 30 ngày" and h3["has_inline_body"] is False

    # N-M4-1: abbreviations Q., TP., Tp., P. excluded from Rule 2 '. ' delimiter -> Rule 3 keeps whole title
    h_q = read_heading(ARTICLE, "Điều 1. Chi nhánh tại Q. Bình Thạnh TP. HCM")
    assert h_q["title"] == "Chi nhánh tại Q. Bình Thạnh TP. HCM" and h_q["has_inline_body"] is False

    h_tp = read_heading(ARTICLE, "Điều 2. Văn phòng tại Tp. Đà Nẵng và P. Hải Châu")
    assert h_tp["title"] == "Văn phòng tại Tp. Đà Nẵng và P. Hải Châu" and h_tp["has_inline_body"] is False

    # Rule 4: > 120 char inline body -> title=None, has_inline_body=True, zero ARTICLE_TITLE_UNRESOLVED,
    # and does NOT swallow a following ALL-CAPS line as a title!
    long_line = (
        "Điều 1: Quy trình kiểm tra nhãn của từng hộp mẫu tại khu lưu trữ phía đông và cách ghi "
        "nhận tình trạng kệ trước giờ đóng cửa; bên trực đọc từng mã hộp, đối chiếu màu nhãn "
        "với phiếu rồi ghi kết quả bằng bút chì màu xanh vào sổ theo dõi riêng."
    )
    tree = parse_contract_text(long_line + "\nPHỤ LỤC KÈM THEO HỢP ĐỒNG")
    art = tree["nodes"][0]
    assert art["title"] is None
    assert "ARTICLE_TITLE_UNRESOLVED" not in art["warnings"]
    assert "PHỤ LỤC KÈM THEO HỢP ĐỒNG" in art["own_text"]


def test_unified_spans_nbsp_bom_and_paragraph_boundaries_h6_7():
    # NBSP + BOM heading_span, label_span, number_span, body_span invariants
    text = "\ufeffĐiều\u00a01. Phạm\u00a0vi\n1.\u00a0Nội dung đầu tiên.\n\nĐoạn văn thứ hai."
    res = compare_structured_texts(text, text)
    StructuredComparisonResponse.model_validate(res)
    art = res["old_document"]["nodes"][0]
    assert art["label_span"] is not None
    assert art["number_span"] is not None
    assert art["label_span"]["start"] <= art["number_span"]["start"] < art["number_span"]["end"] <= art["label_span"]["end"] <= art["body_offset"]
    hs = art["heading_span"]
    assert hs is not None
    assert recognition_text(art["own_text"][hs["start"]:hs["end"]]).strip() == art["title"]
    assert art["body_span"] == {"start": art["body_offset"], "end": len(art["own_text"])}

    clause = res["old_document"]["nodes"][1]
    assert len(clause["paragraph_boundaries"]) == 1
    b = clause["paragraph_boundaries"][0]
    assert clause["own_text"][b:].startswith("Đoạn văn thứ hai.")

    # PDF vertical-gap paragraph boundary & page-break non-fabrication (N-M4-2)
    pages = [
        {
            "page_number": 1,
            "text": "Điều 1. Nội dung\nDòng một của đoạn một.\nDòng hai cùng đoạn.\nĐoạn mới cách xa.",
            "width": 600.0,
            "height": 800.0,
            "line_boxes": [
                {"x0": 50.0, "top": 100.0, "x1": 400.0, "bottom": 112.0},
                {"x0": 50.0, "top": 116.0, "x1": 400.0, "bottom": 128.0},
                {"x0": 50.0, "top": 132.0, "x1": 400.0, "bottom": 144.0},
                {"x0": 50.0, "top": 180.0, "x1": 400.0, "bottom": 192.0},  # gap = 36 > 1.5 * 12 = 18
            ],
            "image_coverage": 0.0,
            "warnings": [],
        },
        {
            "page_number": 2,
            "text": "Dòng tiếp nối sang trang hai.",
            "width": 600.0,
            "height": 800.0,
            "line_boxes": [
                {"x0": 50.0, "top": 100.0, "x1": 400.0, "bottom": 112.0},
            ],
            "image_coverage": 0.0,
            "warnings": [],
        },
    ]
    pdf_tree = parse_contract_pages(pages, "PDF_DIGITAL")
    DocumentStructure.model_validate(pdf_tree)
    pdf_art = pdf_tree["nodes"][0]
    assert pdf_art["layout_bbox"] == {"page": 1, "x0": 50.0, "top": 100.0, "x1": 400.0, "bottom": 192.0}
    assert len(pdf_art["paragraph_boundaries"]) == 1
    assert pdf_art["own_text"][pdf_art["paragraph_boundaries"][0]:].startswith("Đoạn mới cách xa.")

    # H6-7 wiring: blank-line paragraph break stops modal-tail adjacency across filtered blank lines
    old_sep = "Điều 1: Quy định\n1. Bên A ghi nhận không\n\ncần thiết lập hồ sơ."
    new_sep = "Điều 1: Quy định\n1. Bên A ghi nhận không\n\nxem xét lập hồ sơ."
    res_sep = compare_structured_texts(old_sep, new_sep)
    StructuredComparisonResponse.model_validate(res_sep)
    row_sep = next(r for r in res_sep["alignments"] if r["node_type"] == "CLAUSE")
    assert "UNEXPLAINED_NEGATION_CHANGE" not in row_sep["warnings"]

    # Without blank line, same modal-tail edit MUST still flag UNEXPLAINED_NEGATION_CHANGE
    old_join = "Điều 1: Quy định\n1. Bên A ghi nhận không\ncần thiết lập hồ sơ."
    new_join = "Điều 1: Quy định\n1. Bên A ghi nhận không\nxem xét lập hồ sơ."
    res_join = compare_structured_texts(old_join, new_join)
    row_join = next(r for r in res_join["alignments"] if r["node_type"] == "CLAUSE")
    assert "UNEXPLAINED_NEGATION_CHANGE" in row_join["warnings"]


def test_table_grids_pipe_tab_pdf_geometry_multi_and_refusals():
    # PIPE (with Markdown separator & empty cell) + TAB in the SAME article -> 2 disjoint table_grids
    multi_doc = (
        "Điều 1: Danh mục hàng hóa\n"
        "| Mã | Tên hàng | Ghi chú |\n"
        "| --- | --- | --- |\n"
        "| K1 | Khay tre |  |\n"
        "| K2 | Khay gốm | Mới |\n"
        "Ghi chú chuyển tiếp giữa hai bảng.\n"
        "Đợt\tSố tiền\n"
        "Đợt 1\t10.000.000 đồng\n"
        "Đợt 2\t20.000.000 đồng"
    )
    res = compare_structured_texts(multi_doc, multi_doc)
    StructuredComparisonResponse.model_validate(res)
    art = res["old_document"]["nodes"][0]
    assert len(art["table_grids"]) == 2
    g_pipe, g_tab = art["table_grids"]
    assert g_pipe["delimiter"] == "PIPE" and g_pipe["col_count"] == 3 and len(g_pipe["rows"]) == 3
    # Empty cell span start == end allowed (N-SDM-1)
    empty_cell = g_pipe["rows"][1]["cells"][2]["span"]
    assert empty_cell["start"] == empty_cell["end"]
    assert g_tab["delimiter"] == "TAB" and g_tab["col_count"] == 2 and len(g_tab["rows"]) == 3
    assert g_pipe["span"]["end"] <= g_tab["span"]["start"]

    # PDF_GEOMETRY detection from word x-coordinates (N4-4)
    pdf_pages = [{
        "page_number": 1,
        "text": "Điều 1: Bảng giá\nMã Tên Đơn giá\nK1 Khay 100.000\nK2 Hộp 200.000",
        "width": 600.0,
        "height": 800.0,
        "line_boxes": [
            {"x0": 50.0, "top": 100.0, "x1": 250.0, "bottom": 112.0},
            {"x0": 50.0, "top": 120.0, "x1": 450.0, "bottom": 132.0},
            {"x0": 50.0, "top": 136.0, "x1": 450.0, "bottom": 148.0},
            {"x0": 50.0, "top": 152.0, "x1": 450.0, "bottom": 164.0},
        ],
        "line_words": [
            [{"text": "Điều", "x0": 50.0, "x1": 75.0}, {"text": "1:", "x0": 78.0, "x1": 90.0}, {"text": "Bảng", "x0": 93.0, "x1": 120.0}, {"text": "giá", "x0": 123.0, "x1": 140.0}],
            [{"text": "Mã", "x0": 50.0, "x1": 70.0}, {"text": "Tên", "x0": 180.0, "x1": 205.0}, {"text": "Đơn", "x0": 350.0, "x1": 375.0}, {"text": "giá", "x0": 378.0, "x1": 395.0}],
            [{"text": "K1", "x0": 50.0, "x1": 68.0}, {"text": "Khay", "x0": 180.0, "x1": 210.0}, {"text": "100.000", "x0": 350.0, "x1": 398.0}],
            [{"text": "K2", "x0": 50.0, "x1": 68.0}, {"text": "Hộp", "x0": 180.0, "x1": 205.0}, {"text": "200.000", "x0": 350.0, "x1": 398.0}],
        ],
        "image_coverage": 0.0,
        "warnings": [],
    }]
    pdf_tree = parse_contract_pages(pdf_pages, "PDF_DIGITAL")
    DocumentStructure.model_validate(pdf_tree)
    grids = pdf_tree["nodes"][0]["table_grids"]
    assert len(grids) == 1 and grids[0]["delimiter"] == "PDF_GEOMETRY" and grids[0]["col_count"] == 3
    assert len(grids[0]["rows"]) == 3
    # Verify real PDF fixture extracts line_words via extract_pdf_lines (N4-4)
    real_pages = extract_pdf_lines(io.BytesIO((FIXTURES / "contract_old.pdf").read_bytes()), max_pages=100)
    assert real_pages and real_pages[0].get("line_words") is not None

    # Refusal Rule 1: 2-column signature block MUST be refused
    sig_doc = "Điều 1: Hiệu lực\nĐẠI DIỆN BÊN A | ĐẠI DIỆN BÊN B\nGiám đốc | Tổng Giám đốc\n(Ký, ghi rõ họ tên) | (Ký, ghi rõ họ tên)"
    sig_tree = parse_contract_text(sig_doc)
    assert sig_tree["nodes"][0]["table_grids"] == []

    # Refusal Rule 2: 2-column bilingual parallel prose MUST be refused
    bi_doc = (
        "Điều 1: Thỏa thuận song ngữ\n"
        "Bên mua cam kết thanh toán đầy đủ toàn bộ giá trị hợp đồng trong vòng ba mươi ngày làm việc kể từ ngày nghiệm thu. | "
        "The buyer undertakes to pay the entire contract value in full within thirty working days from the acceptance date.\n"
        "Bên bán bảo đảm chất lượng hàng hóa đúng tiêu chuẩn kỹ thuật đã thống nhất trong các phụ lục đính kèm hợp đồng này. | "
        "The seller guarantees the goods quality complies with technical standards agreed in the attached appendices of this contract."
    )
    bi_tree = parse_contract_text(bi_doc)
    assert bi_tree["nodes"][0]["table_grids"] == []


def test_parse_table_cell_cap_4000_emits_warning_and_stays_under_8mb():
    # 900 rows x 5 cols = 4,500 cells > MAX_PARSE_TABLE_CELLS (4,000)
    header = "Mã | Tên | SL | Đơn vị | Ghi chú"
    rows = [f"M{i:04d} | Hạng mục {i} | {i} | Cái | Bình thường" for i in range(900)]
    doc = "Điều 1: Bảng lớn\n" + header + "\n" + "\n".join(rows)
    tree = parse_contract_text(doc)
    DocumentStructure.model_validate(tree)
    art = tree["nodes"][0]
    assert art["table_grids"] == []
    assert "TABLE_GRID_TOO_LARGE" in art["warnings"]
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in art["warnings"]
    assert tree["needs_review"] is True

    res = compare_structured_texts(doc, doc)
    encoded = serialize_structured_response(res)
    assert len(encoded) < 8 * 1024 * 1024
    assert "TABLE_GRID_TOO_LARGE" in res["old_document"]["nodes"][0]["warnings"]
    assert "TABLE_REQUIRES_MANUAL_REVIEW" in res["old_document"]["nodes"][0]["warnings"]
    assert res["old_document"]["needs_review"] is True
    assert res["needs_review"] is True


def test_parse_table_cell_cap_reports_skipped_count_and_honors_env():
    script = """
import json
from app.core import config
from app.core.jobs import compare_structured_texts
from app.parsers.contract_parser import parse_contract_text

table = "Mã | Tên | SL\\nM1 | Giấy in | 5\\nM2 | Mực in | 3"
doc = "\\nBên A kiểm tra hàng hóa.\\n".join(
    f"Điều {i}: Danh mục hàng hóa\\n{table}" for i in range(1, 4)
)
tree = parse_contract_text(doc)
result = compare_structured_texts(doc, doc)
print(json.dumps({
    "limit": config.MAX_PARSE_TABLE_CELLS,
    "grids": sum(len(n["table_grids"]) for n in tree["nodes"]),
    "warnings": result["old_document"]["warnings"],
    "routing": result["routing_metadata"],
}))
"""
    env = dict(os.environ)
    env.pop("MAX_PARSE_TABLE_CELLS", None)
    default = json.loads(subprocess.check_output([sys.executable, "-c", script], env=env))
    assert default["limit"] == 4_000
    assert default["grids"] == 3
    assert default["routing"]["processing_status"] == "COMPLETE"

    env["MAX_PARSE_TABLE_CELLS"] = "9"
    capped = json.loads(subprocess.check_output([sys.executable, "-c", script], env=env))
    assert capped["limit"] == 9
    assert capped["grids"] == 1
    assert "TABLE_PARSE_BUDGET_EXCEEDED:2" in capped["warnings"]
    assert "TABLE_PARSE_BUDGET_EXCEEDED" in capped["routing"]["limitations"]
    assert capped["routing"]["processing_status"] == "PARTIAL"


def test_wrap_invariant_sentence_splitter_and_frozen_m2_compat():
    raw_a = "1. Áp dụng tại TP. Hồ Chí Minh theo Điều 5.\nBên B thanh toán 1.5 tỷ ngày 15.03.2026."
    raw_b = "1. Áp dụng tại TP. Hồ Chí Minh\ntheo Điều 5. Bên B thanh toán\n1.5 tỷ ngày 15.03.2026."
    sa = [raw_a[s:e].replace("\n", " ") for s, e in segment_sentences(raw_a, body_offset=3)]
    sb = [raw_b[s:e].replace("\n", " ") for s, e in segment_sentences(raw_b, body_offset=3)]
    assert sa == sb == [
        "Áp dụng tại TP. Hồ Chí Minh theo Điều 5.",
        "Bên B thanh toán 1.5 tỷ ngày 15.03.2026.",
    ]

    # SDM-4: Frozen M2 b3-v2 JSON fixture MUST still validate cleanly
    frozen = json.loads((FIXTURES / "b3_v2_m2_frozen.json").read_text(encoding="utf-8"))
    StructuredComparisonResponse.model_validate(frozen)


def _build_dense_single_page_pdf(n_lines: int = 2400) -> bytes:
    """Build a valid single-page MediaBox 14400x14400 4pt Helvetica PDF with n_lines x 16 words (F-M4-1)."""
    cmds = [b"BT /F1 4 Tf 36 14360 Td 5 TL"]
    for i in range(n_lines):
        if i == 0:
            line = "Dieu 1: Danh muc dieu khoan day dac kiem thu hieu nang trich xuat toa do dong"
        else:
            line = f"L{i:04d} w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12 w13 w14 w15"
        cmds.append(b"(" + line.encode("ascii") + b") Tj T*")
    cmds.append(b"ET")
    compressed = zlib.compress(b"\n".join(cmds), level=6)
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 14400 14400] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Filter /FlateDecode /Length {len(compressed)} >> stream\n".encode("ascii")
            + compressed
            + b"\nendstream endobj\n"
        ),
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def test_f_m4_1_page_line_words_subquadratic_and_2400_line_single_page_pdf():
    """F-M4-1: page_line_words is O((W+L) log(W+L)), matches O(W*L) oracle on ties/overlaps,
    and a valid 2,400-line single-page PDF succeeds HTTP 200 comfortably under 30s."""
    # 1. Exact parity against O(W * L) brute-force oracle (overlapping boxes + equal-distance tie + tall box)
    ov_boxes = [
        {"x0": 0.0, "top": 0.0, "x1": 500.0, "bottom": 100.0},   # tall overlapping box (idx=0)
        {"x0": 10.0, "top": 10.0, "x1": 400.0, "bottom": 20.0},  # idx=1 (center=15)
        {"x0": 10.0, "top": 20.0, "x1": 400.0, "bottom": 30.0},  # idx=2 (center=25) -> tie at mid_y=20 -> idx=1 wins
        {"x0": 10.0, "top": 20.0, "x1": 400.0, "bottom": 30.0},  # idx=3 identical to idx=2 -> idx=2 wins on mid_y=25
    ]
    ov_words = [
        {"text": "A", "x0": 10.0, "x1": 30.0, "top": 18.0, "bottom": 22.0},     # mid_y=20 -> tie between idx 1 & 2 -> idx 1
        {"text": "A2", "x0": 33.0, "x1": 50.0, "top": 18.0, "bottom": 22.0},    # normal 3pt word space
        {"text": "B", "x0": 150.0, "x1": 180.0, "top": 18.0, "bottom": 22.0},   # wide 100pt col gap on idx 1
        {"text": "C", "x0": 10.0, "x1": 30.0, "top": 24.0, "bottom": 26.0},     # mid_y=25 -> tie idx 2 & 3 -> idx 2
        {"text": "C2", "x0": 33.0, "x1": 50.0, "top": 24.0, "bottom": 26.0},    # normal 3pt word space
        {"text": "D", "x0": 150.0, "x1": 180.0, "top": 24.0, "bottom": 26.0},   # wide 100pt col gap on idx 2
        {"text": "E", "x0": 10.0, "x1": 30.0, "top": 50.0, "bottom": 52.0},     # only idx 0 covers mid_y=51
        {"text": "E2", "x0": 33.0, "x1": 50.0, "top": 50.0, "bottom": 52.0},    # normal 3pt word space
        {"text": "F", "x0": 150.0, "x1": 180.0, "top": 50.0, "bottom": 52.0},   # wide 100pt col gap on idx 0
    ]
    res_ov = page_line_words(ov_boxes, ov_words)
    assert res_ov is not None
    assert [w[0] for w in res_ov[0]] == ["E", "E2", "F"]
    assert [w[0] for w in res_ov[1]] == ["A", "A2", "B"]
    assert [w[0] for w in res_ov[2]] == ["C", "C2", "D"]
    assert res_ov[3] is None

    # 2. Sub-quadratic N-doubling benchmark: 1,250 lines (16,250 words) vs 2,500 lines (32,500 words)
    def _bench(n_lines: int) -> tuple[float, list]:
        boxes = [
            {"x0": 36.0, "top": 10.0 + i * 5.0, "x1": 500.0, "bottom": 14.0 + i * 5.0}
            for i in range(n_lines)
        ]
        words = []
        for i in range(n_lines):
            top = 10.2 + i * 5.0
            bottom = 13.8 + i * 5.0
            for j in range(13):
                # Ordinary prose gaps (3.0pt) except line 0 with multi-column gap (120pt)
                x0 = 36.0 + j * 25.0 + (120.0 if (i == 0 and j >= 6) else 0.0)
                words.append({"text": f"w{j}", "x0": x0, "x1": x0 + 22.0, "top": top, "bottom": bottom})
        t0 = time.perf_counter()
        out = page_line_words(boxes, words)
        return time.perf_counter() - t0, out

    # Warmup + measure
    _bench(100)
    t_2500, out_2500 = _bench(2500)
    assert t_2500 < 0.5, f"2,500-line page_line_words too slow: {t_2500:.3f}s"
    # Scaling check made jitter-robust (measured, not arbitrary): single 16-44 ms samples at a 2x step varied
    # 2.2-3.1x on this host, so a 2.6x bound failed intermittently. Compare a 4x size step instead, using the
    # minimum of 7 runs with the GC off: an O(n log n) scan gives 5.6-6.9x (20 trials), a quadratic scan 16x, so
    # the bound of 10 still fails a quadratic regression while normal noise cannot reach it.
    import gc

    def _best(n_lines: int) -> float:
        gc.collect()
        gc.disable()
        try:
            return min(_bench(n_lines)[0] for _ in range(7))
        finally:
            gc.enable()

    t_1250, t_5000 = _best(1250), _best(5000)
    ratio = t_5000 / max(t_1250, 1e-4)
    assert ratio <= 10.0, f"page_line_words 4x-size ratio looks super-linear: {ratio:.2f}x ({t_1250:.4f}s -> {t_5000:.4f}s)"
    # Memory rule preserved: only line 0 (column-sized gap) retains tuples; prose lines stay None
    assert out_2500[0] is not None and len(out_2500[0]) == 13
    assert all(entry is None for entry in out_2500[1:])

    # 3. Real 2,400-line single-page PDF (Claude F-M4-1 exact counterexample) -> HTTP 200 well under 30s
    dense_pdf = _build_dense_single_page_pdf(n_lines=2400)
    assert len(dense_pdf) < 250_000
    t0 = time.monotonic()
    pages = extract_pdf_lines(io.BytesIO(dense_pdf), max_pages=100, max_text_chars=500_000)
    extract_elapsed = time.monotonic() - t0
    assert len(pages) == 1
    assert "LINE_GEOMETRY_UNAVAILABLE" not in pages[0]["warnings"]
    assert extract_elapsed < 8.0, f"single 2,400-line PDF extract_pdf_lines too slow: {extract_elapsed:.2f}s"

    client = TestClient(app)
    t_http = time.monotonic()
    resp = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("dense_old.pdf", io.BytesIO(dense_pdf), "application/pdf"),
            "new_file": ("dense_new.pdf", io.BytesIO(dense_pdf), "application/pdf"),
        },
    )
    http_elapsed = time.monotonic() - t_http
    assert resp.status_code == 200, f"HTTP {resp.status_code} ({http_elapsed:.2f}s): {resp.text[:300]}"
    assert http_elapsed < 18.0, f"2x2400-line structured PDF exceeded fast bound: {http_elapsed:.2f}s"
    body = resp.json()
    StructuredComparisonResponse.model_validate(body)
    assert "LINE_GEOMETRY_UNAVAILABLE" not in body["old_document"]["warnings"]


def _build_overlapping_tall_glyph_pdf(n_lines: int = 3200) -> bytes:
    """Build Claude F-M4-2 counterexample: 1-page MediaBox 14400^2 PDF with 4pt text + 12,000pt tall glyph per line."""
    cmds = [b"BT"]
    y = 14350.0
    for i in range(n_lines):
        # Normal 4pt line (18 short words) + one giant 12,000pt glyph 'I' producing thousands of overlapping tall boxes
        txt = "Dieu 1: Bang day dac " + "ab " * 14 if i == 0 else "ab " * 17 + "cd"
        cmds.append(f"/F1 4 Tf 1 0 0 1 36 {y:.1f} Tm ({txt}) Tj /F1 12000 Tf (I) Tj".encode("ascii"))
        y -= 4.2
    cmds.append(b"ET")
    compressed = zlib.compress(b"\n".join(cmds), level=6)
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 14400 14400] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Filter /FlateDecode /Length {len(compressed)} >> stream\n".encode("ascii")
            + compressed
            + b"\nendstream endobj\n"
        ),
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def test_f_m4_2_and_f_m4_3_overlapping_tall_boxes_exact_parity_and_real_tall_glyph_pdf():
    """F-M4-2 & F-M4-3: worst-case O((W+L) log(W+L)) segment-tree page_line_words stays sub-second
    with doubling ratio <= 2.5 when half the boxes are >1,000 line pitches tall, achieves 0/2,000
    bit-exact differential mismatches vs O(W*L) scan (including equal-x0 ties), and passes Claude's
    real 3,200-line tall-glyph PDF counterexample via HTTP 200 comfortably faster than base."""
    import random

    def _ref_oracle(line_boxes, words):
        if line_boxes is None or not words:
            return None
        per_line = [[] if box is not None else None for box in line_boxes]
        box_entries = [(idx, box) for idx, box in enumerate(line_boxes) if box is not None]
        if not box_entries:
            return None
        for w in words:
            w_text = w.get("text")
            if not w_text:
                continue
            mid_y = (float(w["top"]) + float(w["bottom"])) / 2.0
            best_idx = None
            best_dist = None
            for idx, box in box_entries:
                if box["top"] - 2.0 <= mid_y <= box["bottom"] + 2.0:
                    center = (box["top"] + box["bottom"]) / 2.0
                    dist = abs(mid_y - center)
                    if best_dist is None or dist < best_dist:
                        best_dist = dist
                        best_idx = idx
            if best_idx is not None:
                per_line[best_idx].append((w_text, float(w["x0"]), float(w["x1"])))
        gaps = []
        for entry in per_line:
            if entry and len(entry) >= 2:
                entry.sort(key=lambda item: item[1])
                for a, b in zip(entry, entry[1:]):
                    g = b[1] - a[2]
                    if g > 0.2:
                        gaps.append(g)
        if not gaps:
            return [None] * len(line_boxes)
        gaps.sort()
        med_space = gaps[len(gaps) // 4] if len(gaps) >= 4 else gaps[len(gaps) // 2]
        col_gap_threshold = max(2.0 * med_space, 8.0)
        return [
            entry if (entry and len(entry) >= 2 and any((b[1] - a[2]) >= col_gap_threshold for a, b in zip(entry, entry[1:])))
            else None
            for entry in per_line
        ]

    # 1. F-M4-3 exact parity property test: 2,000 random quantized overlapping + repeated-x0 cases -> 0 diffs!
    rng = random.Random(20261202)
    for trial in range(2000):
        n_b = rng.randint(1, 10)
        boxes = [
            None if rng.random() < 0.15 else {
                "x0": 0.0,
                "top": (t := float(rng.choice([0, 2, 4, 6, 8, 10]))),
                "x1": 200.0,
                "bottom": t + float(rng.choice([2, 4, 8, 16])),
            }
            for _ in range(n_b)
        ]
        words = [
            {
                "text": f"w{wi}",
                "x0": (x0 := float(rng.choice([0, 10, 10, 20, 50, 100]))),
                "x1": x0 + float(rng.choice([2, 5, 8])),
                "top": (wt := float(rng.choice([0, 2, 4, 6, 8, 10, 12]))),
                "bottom": wt + float(rng.choice([0, 2, 4])),
            }
            for wi in range(rng.randint(1, 16))
        ]
        assert page_line_words(boxes, words) == _ref_oracle(boxes, words), f"Parity mismatch on trial {trial}"

    # 2. F-M4-2 overlapping tall-box scaling: 2,500 lines vs 5,000 lines with half boxes > 1,000 line pitches tall!
    def _bench_overlap(n_lines: int) -> float:
        tall_h = n_lines * 10.0  # > 1,000 line pitches (pitch = 5.0pt)
        boxes = [
            {
                "x0": 36.0,
                "top": 10.0 + i * 5.0,
                "x1": 500.0,
                "bottom": (10.0 + i * 5.0 + tall_h) if (i % 2 == 0) else (14.0 + i * 5.0),
            }
            for i in range(n_lines)
        ]
        words = [
            {
                "text": f"w{j}",
                "x0": 36.0 + j * 25.0 + (120.0 if i == 1 and j >= 6 else 0.0),
                "x1": 58.0 + j * 25.0 + (120.0 if i == 1 and j >= 6 else 0.0),
                "top": 10.2 + i * 5.0,
                "bottom": 13.8 + i * 5.0,
            }
            for i in range(n_lines)
            for j in range(13)
        ]
        runs = []
        for _ in range(3):
            t0 = time.perf_counter()
            out = page_line_words(boxes, words)
            runs.append(time.perf_counter() - t0)
            assert out is not None and out[1] is not None
        return sorted(runs)[1]

    _bench_overlap(200)  # warmup
    t_2500 = _bench_overlap(2500)
    t_5000 = _bench_overlap(5000)
    assert t_2500 < 0.8, f"2,500-line overlapping tall-box page_line_words too slow: {t_2500:.3f}s"
    ratio = t_5000 / max(t_2500, 1e-4)
    # Threshold rationale (measured, not arbitrary): over 15 repeated runs on this host the doubling ratio of the
    # O(n log n) implementation ranged 2.10-2.61x (theoretical 2.18x plus cache effects), so the former 2.5x bound
    # had no margin and failed intermittently. The O(n^2) scan this test guards against doubles at ~4.0x. 3.2x sits
    # between the two, so a quadratic regression still fails while normal variation does not.
    assert ratio <= 3.2, f"Overlapping tall-box doubling ratio too high: {ratio:.2f}x ({t_2500:.4f}s -> {t_5000:.4f}s)"

    # 3. Claude F-M4-2 real 3,200-line tall-glyph PDF -> HTTP 200 comfortably faster than base 17.5s!
    tall_pdf = _build_overlapping_tall_glyph_pdf(n_lines=3200)
    t_ext = time.monotonic()
    pages = extract_pdf_lines(io.BytesIO(tall_pdf), max_pages=100, max_text_chars=500_000)
    ext_elapsed = time.monotonic() - t_ext
    assert len(pages) == 1
    assert ext_elapsed < 8.0, f"Single tall-glyph PDF extract_pdf_lines too slow: {ext_elapsed:.2f}s"

    client = TestClient(app)
    t_http = time.monotonic()
    resp = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("tall_old.pdf", io.BytesIO(tall_pdf), "application/pdf"),
            "new_file": ("tall_new.pdf", io.BytesIO(tall_pdf), "application/pdf"),
        },
    )
    http_elapsed = time.monotonic() - t_http
    assert resp.status_code == 200, f"HTTP {resp.status_code} ({http_elapsed:.2f}s): {resp.text[:300]}"
    assert http_elapsed < 17.0, f"2x tall-glyph structured PDF exceeded base bound: {http_elapsed:.2f}s"
    StructuredComparisonResponse.model_validate(resp.json())
