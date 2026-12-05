"""Regressions for real tender tables and the BLITZ scorer."""

from pathlib import Path

import pytest

from app.core.jobs import compare_structured_pdf_files
from app.parsers.contract_parser import parse_contract_pages
from experiments.blitz import run_eval
from test_table_diff_blitz import _compare, _pdf_page


def _truth(pair):
    # Fixtures derived from third-party public tender documents are not redistributed in this branch (licence not
    # established); the tests that need them skip with a reason. All assertions are unchanged.
    found = next((run_eval.ROOT / "ground_truth").glob(f"{pair}-*.json"), None)
    if found is None:
        pytest.skip(f"fixture for pair {pair} is not redistributed (derived from third-party public documents)")
    return run_eval.load_truth(found)


def _compare_fixture(pair):
    folder = run_eval.ROOT / "pairs" / _truth(pair)["pair"]
    result = compare_structured_pdf_files(folder / "old.pdf", folder / "new.pdf")
    diff, = (diff for alignment in result["alignments"] for diff in alignment.get("table_diffs", ()))
    return result, diff


def _cell_changes(result, diff):
    texts = []
    for side in ("old", "new"):
        node, = (node for node in result[f"{side}_document"]["nodes"] if node.get("table_grids"))
        texts.append(node["own_text"])
    return {
        tuple(text[cell[f"{side}_span"]["start"]:cell[f"{side}_span"]["end"]]
              for side, text in zip(("old", "new"), texts))
        for row in diff["rows"] for cell in row["cell_diffs"]
    }


def test_pdf_fragment_keeps_first_body_row_above_numeric_rows():
    def parsed(spec):
        return parse_contract_pages([_pdf_page(1, [
            (80, [(50, "Ống dẫn"), (200, spec)]),
            (100, [(50, "Vòng đệm"), (200, "10")]),
            (120, [(50, "Khớp nối"), (200, "15")]),
        ])], "PDF_DIGITAL")

    diff, = _compare(parsed("Thép mạ"), parsed("Thép phủ"))
    assert not diff["has_header"]
    first, *rest = diff["rows"]
    assert (first["old_row_index"], first["new_row_index"]) == (0, 0)
    assert [(c["col_index_old"], c["col_index_new"]) for c in first["cell_diffs"]] == [(1, 1)]
    assert all(row["status"] == "UNCHANGED" for row in rest)


def test_repeated_panel_header_can_omit_column_numbering():
    header = [(50, "STT"), (150, "Mô tả"), (300, "Đơn giá")]
    index = [(50, "1"), (150, "2"), (300, "3")]
    pages = [
        _pdf_page(1, [(100, header), (120, index),
                      (140, [(50, "1"), (150, "Khay"), (300, "100")]),
                      (160, [(50, "2"), (150, "Hộp"), (300, "200")])]),
        _pdf_page(2, [(100, header),
                      (120, [(50, "3"), (150, "Cốc"), (300, "300")]),
                      (140, [(50, "4"), (150, "Đĩa"), (300, "400")])]),
    ]
    parsed = parse_contract_pages(pages, "PDF_DIGITAL")
    grid, = (grid for node in parsed["nodes"] for grid in node["table_grids"])
    assert len(grid["panel_spans"]) == 2
    assert len(grid["rows"]) == 6


def test_specs_with_section_banners_keep_numeric_edits_on_the_same_row():
    result, diff = _compare_fixture("24")
    changes = _cell_changes(result, diff)
    assert {("10", "12"), ("12", "16"), ("8GB (2 x 4GB)", "16GB (2 x 8GB)")} <= changes
    assert ("HD (1366 x 768)", "FHD (1920 x 1080)") in changes
    old_node, = (node for node in result["old_document"]["nodes"] if node.get("table_grids"))
    banner = next(row for row in diff["rows"] if row["old_row_span"] and
                  old_node["own_text"][row["old_row_span"]["start"]:row["old_row_span"]["end"]] == "Màn hình")
    assert banner["new_row_span"] is not None
    assert banner["cell_diffs"] == []


def test_wrapped_rowspan_owns_its_text_and_steps_keep_their_group():
    result, diff = _compare_fixture("22")
    old_node, = (node for node in result["old_document"]["nodes"] if node.get("table_grids"))
    old_grid, = old_node["table_grids"]
    text = old_node["own_text"]
    deleted = [row for row in diff["rows"] if row["status"] == "DELETED"]
    step = "6. Công dân nộp hồ sơ thành công."
    assert sum(text[r["old_row_span"]["start"]:r["old_row_span"]["end"]] == step for r in deleted) == 1
    assert (step, "6. Công dân nhận mã theo dõi khi nộp hồ sơ thành công.") in _cell_changes(result, diff)
    owner = next(row for row in old_grid["rows"] if row["cells"][0]["span"]["start"] < row["cells"][0]["span"]["end"]
                 and text[row["cells"][0]["span"]["start"]:row["cells"][0]["span"]["end"]] == "13")
    next_row = old_grid["rows"][owner["row_index"] + 1]
    label, next_label = owner["cells"][1], next_row["cells"][1]
    assert next_label["span"]["start"] == next_label["span"]["end"]
    assert any(part["start"] > next_row["span"]["start"] for part in label["continuation_spans"])


def test_distinct_columns_and_unobservable_row_identity_keep_structural_changes():
    _, diff = _compare_fixture("23")
    assert [(col["old_header"], col["new_header"], col["status"]) for col in diff["columns"]
            if col["status"] in {"ADDED", "DELETED"}] == [
        ("Mã HS", None, "DELETED"), (None, "Tiền tệ", "ADDED"),
    ]
    assert any(col["status"] == "MOVED" for col in diff["columns"])
    assert sum(row["status"] == "DELETED" for row in diff["rows"]) == 3
    assert sum(row["status"] == "ADDED" for row in diff["rows"]) == 3
    assert all(row["needs_review"] for row in diff["rows"] if row["status"] in {"DELETED", "ADDED"})


@pytest.mark.parametrize("pair", ["12", "16", "17"])
def test_scorer_v2_grounds_changes_missed_by_legacy_scorer(pair):
    tree = Path(__file__).resolve().parents[1]
    truth = _truth(pair)
    legacy = run_eval.run_job(truth, tree, scorer_version=1)["cells"]["micro"]
    current = run_eval.run_job(truth, tree, scorer_version=2)["cells"]["micro"]
    assert legacy["fn"] > 0
    assert current["fp"] == current["fn"] == 0
    assert current["tp"] == legacy["tp"] + legacy["fn"]


def test_punctuation_only_ordinal_placeholder_stays_paired():
    result, diff = _compare_fixture("18")
    old_node, = (node for node in result["old_document"]["nodes"] if node.get("table_grids"))
    placeholder = next(row for row in diff["rows"] if row["old_row_span"] and
                       old_node["own_text"][row["old_row_span"]["start"]:row["old_row_span"]["end"]] == "..")
    assert placeholder["status"] == "UNCHANGED"
    assert placeholder["cell_diffs"] == []
