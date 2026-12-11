import copy
import json
from pathlib import Path

from app.core import config, jobs
from app.engines.alignment_budget import AlignmentResultTooLargeError
from app.engines.compact_alignment import build_result
from app.extractors.pdf_extractor import extract_pdf_lines
from app.parsers.contract_parser import parse_contract_pages
from app.schemas.alignment import serialize_structured_response


def test_pdf_overlay_dimensions_and_additive_wire_result():
    paths = [Path(f"tests/fixtures/contract_{side}.pdf") for side in ("old", "new")]
    trees = []
    for path in paths:
        with path.open("rb") as stream:
            pages = extract_pdf_lines(stream, config.MAX_PDF_PAGES)
        trees.append(parse_contract_pages(pages, "PDF_DIGITAL"))

    baseline = json.loads(serialize_structured_response(build_result(*trees)))
    result = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(*paths)))
    for side, tree in zip(("old_document", "new_document"), trees):
        dimensions = result[side].pop("page_dimensions")
        assert len(dimensions) == result[side]["page_count"]
        assert all(page["page_number"] == i and page["width"] > 0 and page["height"] > 0
                   and page["rotation"] == 0 for i, page in enumerate(dimensions, 1))
        for node, parsed in zip(result[side]["nodes"], tree["nodes"]):
            assert node.get("layout_bbox") == parsed["layout_bbox"]
            boxes = node.pop("layout_boxes", None)
            if boxes:
                assert boxes == [span["bbox"] for span in parsed["source_spans"]]
    assert result == baseline
    assert "page_dimensions" not in json.loads(serialize_structured_response(
        jobs.compare_structured_texts("Điều 1: A", "Điều 1: B")
    ))["old_document"]


def test_pdf_drops_optional_overlay_evidence_if_it_would_exceed_existing_cap(monkeypatch):
    paths = [Path(f"tests/fixtures/contract_{side}.pdf") for side in ("old", "new")]
    original = jobs.check_compact_size
    attempts = []

    def check(payload):
        attempts.append(copy.deepcopy(payload))
        if "page_dimensions" in payload["old_document"]:
            raise AlignmentResultTooLargeError("compact JSON exceeds 8 MiB")
        original(payload)

    monkeypatch.setattr(jobs, "check_compact_size", check)
    result = jobs.compare_structured_pdf_files(*paths)
    assert len(attempts) == 2
    assert "page_dimensions" in attempts[0]["new_document"]
    assert result == attempts[1]
    for doc in (result["old_document"], result["new_document"]):
        assert "page_dimensions" not in doc
        assert all("layout_boxes" not in node for node in doc["nodes"])


def test_rotated_dimensions_and_source_run_boxes(tmp_path, make_pdf):
    rotated = tmp_path / "rotated.pdf"
    rotated.write_bytes(make_pdf(["A delivery term lasts ten days."], b"/Rotate 90"))
    result = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(rotated, rotated)))
    document = result["old_document"]
    assert document["page_dimensions"] == [
        {"page_number": 1, "width": 792, "height": 612, "rotation": 90, "x0": 0, "top": 0},
    ]
    bounds = document["nodes"][0]["layout_bbox"]
    assert 0 < bounds["x0"] < bounds["x1"] < 792
    assert 0 < bounds["top"] < bounds["bottom"] < 612

    multipage = tmp_path / "multipage.pdf"
    multipage.write_bytes(make_pdf(["A delivery term lasts ten days.", "The deadline binds both parties."]))
    result = json.loads(serialize_structured_response(jobs.compare_structured_pdf_files(multipage, multipage)))
    node = result["old_document"]["nodes"][0]
    assert [bounds["page"] for bounds in node["layout_boxes"]] == [1, 2]
    assert node["layout_boxes"][0] == node["layout_bbox"]
