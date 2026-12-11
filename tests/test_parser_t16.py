from pathlib import Path

import pytest

from app.core.jobs import compare_pdf_files_with_meta, compare_structured_texts
from app.engines.text_mapping import build_document_text
from app.extractors import pdf_extractor
from app.parsers.contract_parser import parse_contract_pages, parse_contract_text


@pytest.mark.parametrize(("lead", "reference"), [
    ("tại", "Phụ lục 2."),
    ("theo", "Phụ lục 2."),
    ("như trong", "Phụ lục 2."),
    ("tại", "Chương II."),
    ("xem", "Phần 2."),
    ("xem", "Điều 7."),
    ("tại các", "Điều 7."),
    ("phù hợp", "Điều 7."),
    ("trừ", "Điều 7."),
])
def test_wrapped_heading_reference_keeps_following_clauses(lead, reference):
    text = (
        f"Điều 5. Tiến độ\n1. Bên B hoàn thành công việc {lead}\n{reference}\n"
        "2. Bên A thanh toán 20% giá hợp đồng.\n"
        "3. Phạt chậm tiến độ 0,1% mỗi ngày.\nĐiều 6. Bảo hành\n1. Bảo hành 24 tháng."
    )
    nodes = parse_contract_text(text)["nodes"]
    assert [node["number_label"] for node in nodes] == ["Điều 5", "1", "2", "3", "Điều 6", "1"]
    assert nodes[1]["own_text"].endswith(f"{lead}\n{reference}")


def test_wrapped_reference_preserves_numeric_word_change():
    old = "Điều 5. Tiến độ\n1. Xem tại Phụ lục 2.\n2. Bên A thanh toán 30% giá hợp đồng."
    new = old.replace("tại Phụ", "tại\nPhụ").replace("30%", "20%")
    result = compare_structured_texts(old, new)
    assert [row["category"] for row in result["alignments"]].count("MODIFIED") == 1
    assert all(row["category"] in ("MODIFIED", "UNCHANGED") for row in result["alignments"])
    edited = next(row for row in result["alignments"] if row["category"] == "MODIFIED")
    change, = edited["word_changes"]
    for side, expected in (("old", "30%"), ("new", "20%")):
        node = next(
            node for node in result[f"{side}_document"]["nodes"]
            if node["node_id"] == edited[f"{side}_node_id"]
        )
        span = change[f"{side}_span"]
        assert node["own_text"][span["start"]:span["end"]] == expected


def geometry_page(lines, tops, words=None, page_number=1):
    return {
        "page_number": page_number,
        "text": "\n".join(lines),
        "width": 600.0,
        "height": 800.0,
        "line_boxes": [
            {"x0": 50.0, "x1": 450.0, "top": top, "bottom": top + 10.0} for top in tops
        ],
        "line_words": words,
    }


def test_heading_requires_block_geometry_after_terminal_punctuation():
    page = geometry_page(
        ["Điều 1. Phạm vi", "1. Xem hồ sơ số 2.", "Phụ lục 2.",
         "2. Bên B giao hàng.", "Phụ lục 1", "CHƯƠNG II", "Điều 5. Thanh toán"],
        [100, 130, 143, 170, 210, 240, 270],
    )
    nodes = parse_contract_pages([page], "PDF_DIGITAL")["nodes"]
    assert [node["number_label"] for node in nodes] == ["Điều 1", "1", "2", None, None, "Điều 5"]
    assert nodes[1]["own_text"].endswith("\nPhụ lục 2.")
    assert [node["title"] for node in nodes[3:]] == ["Phụ lục 1", "CHƯƠNG II", "Thanh toán"]


def test_wrapped_reference_does_not_end_stale_prefix_count():
    result = parse_contract_text(
        "Điều 5. Tiến độ\n4.1. Bên B thực hiện theo\nĐiều 7.\n4.2. Bên A duyệt tiến độ."
    )
    assert [node["number_label"] for node in result["nodes"]] == ["Điều 5", "4.1", "4.2"]


@pytest.mark.parametrize(("delimiter", "cross_page"), [
    ("PIPE", False), ("TAB", False), ("PDF_GEOMETRY", False), ("PDF_GEOMETRY", True),
])
def test_numbered_clause_after_table_is_a_separate_node(delimiter, cross_page):
    cells = [
        ("Mã", "Tên", "Đơn giá"), ("K1", "Khay", "100.000"),
        ("K2", "Hộp", "200.000"), ("K3", "Bàn", "300.000"),
    ]
    separator = {"PIPE": " | ", "TAB": "\t", "PDF_GEOMETRY": " "}[delimiter]
    lines = ["Điều 1. Thanh toán", "1. Bên A thanh toán theo bảng sau."]
    lines += [separator.join(row) for row in cells]
    lines += ["2. Bên B nộp bảo lãnh trị giá 5% giá hợp đồng."]
    if delimiter == "PDF_GEOMETRY":
        words = [
            [(word, x, x + 20) for word, x in zip(row, (50, 180, 350))]
            for row in cells
        ]
        line_words = [None, None, *words, None]
        if cross_page:
            pages = [
                geometry_page(lines[:-2], [690, 720, 738, 755, 772], line_words[:-2]),
                geometry_page(lines[-2:], [70, 97], line_words[-2:], page_number=2),
            ]
        else:
            pages = [geometry_page(lines, [100, 130, 150, 165, 180, 195, 222], line_words)]
        result = parse_contract_pages(pages, "PDF_DIGITAL")
    else:
        result = parse_contract_text("\n".join(lines))

    article, first, second = result["nodes"]
    assert article["children"] == [first["node_id"], second["node_id"]]
    assert first["table_grids"][0]["delimiter"] == delimiter
    assert "AMBIGUOUS_CLAUSE_CANDIDATE" not in first["warnings"]
    assert lines[-2] in first["own_text"]
    assert second["number_label"] == "2"
    assert second["own_text"] == lines[-1]


def test_annex_after_wrapped_table_cell_starts_a_new_node(monkeypatch):
    from app.core import config

    lines = [
        "Điều 1. Tiến độ", "1. Bên A thực hiện theo bảng sau.",
        "Mã Tên Ghi chú", "K1 Khay Giao hàng", "K2 Hộp Giao hàng",
        "theo kế hoạch", "PHỤ LỤC 2. Điều kiện giao hàng", "Bên B giao trong vòng 30 ngày.",
    ]
    words = [
        None, None,
        [("Mã", 50, 63), ("Tên", 180, 196), ("Ghi", 350, 366), ("chú", 370, 387)],
        [("K1", 50, 64), ("Khay", 180, 202), ("Giao", 350, 369), ("hàng", 373, 399)],
        [("K2", 50, 64), ("Hộp", 180, 200), ("Giao", 350, 369), ("hàng", 373, 399)],
        None, None, None,
    ]
    page = geometry_page(lines, [100, 130, 150, 178, 206, 217, 249, 272], words)
    page["line_boxes"][5].update(x0=350, x1=416)

    for budget, expected_grids in ((4_000, 1), (0, 0)):
        monkeypatch.setattr(config, "MAX_PARSE_TABLE_CELLS", budget)
        article, clause, annex = parse_contract_pages([page], "PDF_DIGITAL")["nodes"]
        assert len(clause["table_grids"]) == expected_grids
        assert clause["own_text"].endswith("Giao hàng\ntheo kế hoạch")
        assert annex["title"] == lines[-2]
        assert annex["own_text"] == "\n".join(lines[-2:])


@pytest.mark.parametrize("case", ["reflow", "header_edit", "cross_page_edit"])
def test_pdf_text_diff_ignores_reflow_and_keeps_raw_evidence(tmp_path, make_pdf, monkeypatch, case):
    def pages(chunks, header):
        return [
            geometry_page([header, *body, f"Trang {n}"], [20, *range(130, 130 + 20 * len(body), 20), 775],
                          page_number=n)
            for n, body in enumerate(chunks, 1)
        ]

    old_body = [["alpha", "beta"], ["gamma"], ["delta 30%"]]
    new_body = [["alpha"], ["beta", "gamma"], ["delta 20%"]]
    if case == "cross_page_edit":
        old_body[1:] = [["gamma 30%"], ["deposit delta"]]
        new_body[1:] = [["beta gamma 20%"], ["bond delta"]]
    source = {
        "old.pdf": pages(old_body, "Internal copy"),
        "new.pdf": pages(new_body, "External copy" if case == "header_edit" else "Internal copy"),
    }

    def extract_page(page, *, need_layout, need_words=False):
        original = source[Path(page.pdf.stream.name).name][page.page_number - 1]
        lines = [
            {"text": part, **box}
            for part, box in zip(original["text"].splitlines(), original["line_boxes"])
        ]
        return original["text"], lines if need_layout else None, None, []

    monkeypatch.setattr(pdf_extractor, "_extract_page_fast", extract_page)
    paths = [tmp_path / name for name in source]
    for path in paths:
        path.write_bytes(make_pdf(["seed"] * 3))

    old, new, changes, approximated = compare_pdf_files_with_meta(*paths, 10, 10_000)
    assert not approximated
    edits = [(c["old_text"], c["new_text"]) for c in changes]
    if case == "header_edit":
        assert edits == [("Internal", "External"), ("30%", "20%")]
    elif case == "cross_page_edit":
        assert edits == [("30%\nTrang 2\n\nInternal copy\ndeposit", "20%\nTrang 2\n\nInternal copy\nbond")]
    else:
        assert edits == [("30%", "20%")]
    for side, extracted in (("old", old), ("new", new)):
        assert [p["text"] for p in extracted] == [p["text"] for p in source[f"{side}.pdf"]]
        fulltext = build_document_text(extracted)["fulltext"]
        by_number = {p["page_number"]: p["text"] for p in extracted}
        for change in changes:
            span = change[f"{side}_span"]
            if span:
                fragment = change[f"{side}_text"]
                assert fulltext[span["start"]:span["end"]] == fragment
                assert "\n\n".join(
                    by_number[loc["page_number"]][loc["start"]:loc["end"]]
                    for loc in change[f"{side}_locations"]
                ) == fragment
