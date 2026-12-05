"""Regression tests for the independent OCR evaluation harness."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from experiments.ocr import baseline, evaluate, generate
from experiments.ocr.metrics import aggregate, critical_spans, distance, iou, score_page


def observed(text, *, verified=False, confidence=99, bbox=None, location=(1, 1)):
    return {"text": text, "bbox": bbox, "verified": verified, "conf": confidence,
            "location": location, "readings": [
                {"text": text, "conf": confidence, "config": "primary"},
            ]}


def score(expected, actual, *, evidence=None, warnings=(), **gold):
    if evidence is None:
        evidence = [observed(token, location=(1, i))
                    for i, token in enumerate(actual.split(), 1)]
    return score_page({"text": expected, **gold}, actual, evidence, list(warnings))


def test_cer_wer_are_edit_rates_with_nfc_and_whitespace_normalization():
    result = aggregate([score("Cafe\u0301\n19", "\tCafé  18"),
                        score("one two three", "one three")])
    assert distance("kitten", "sitting") == 3
    assert result["cer"] == {"numerator": 5, "denominator": 20, "value": 0.25}
    assert result["wer"] == {"numerator": 2, "denominator": 5, "value": 0.4}
    assert aggregate([])["cer"]["value"] is None


def test_critical_spans_recognize_exact_literals_in_both_languages():
    tokens = "No. 17 Không not USD 10,001.08 1.080 ₫ 01/06/2026 0,50%; -$7.00 0010".split()
    assert [(span["kind"], span["text"]) for span in critical_spans(tokens)] == [
        ("number", "17"), ("negation", "Không"), ("negation", "not"),
        ("money", "USD 10,001.08"), ("money", "1.080 ₫"), ("date", "01/06/2026"),
        ("percent", "0,50%"), ("money", "-$7.00"), ("number", "0010"),
    ]
    phrases = "1 June 2026; June 1, 2026; 1 tháng 6 năm 2026; 5 per cent".split()
    assert [span["kind"] for span in critical_spans(phrases)] == ["date", "date", "date", "percent"]


def test_critical_accuracy_is_exact_and_categories_are_reported():
    reference = "Không giữ USD 010.00 ngày 01/06/2026 với mức 0,05% và 001."
    recognized = "Không giữ USD 10.00 ngày 01/06/2026 với mức 0,50% và 1."
    summary = aggregate([score(reference, recognized)])
    assert {kind: score["value"] for kind, score in summary["critical"].items()} == {
        "number": 0, "money": 0, "date": 1, "percent": 0, "negation": 1,
    }
    assert summary["silent_errors"] == 3


def test_missing_critical_and_inserted_negation_are_silent_without_warning():
    reference = "Release not before 2026-06-01. Retain $123.00."
    errors = score(reference, "Release before. Retain.")["critical_errors"]
    assert {(e["kind"], e["error"]) for e in errors} == {
        ("negation", "missing"), ("date", "missing"), ("money", "missing"),
    }
    assert all(error["silent"] for error in errors)
    with_insertion = score(reference, "Release before. Never retain.")["critical_errors"]
    [insertion] = [error for error in with_insertion if error["error"] == "unexpected"]
    assert insertion["kind"] == "negation" and insertion["silent"]


def test_negation_accuracy_ignores_case_but_requires_the_same_marker():
    assert score("Không", "không")["critical"]["negation"]["correct"] == 1
    assert score("không", "chưa")["critical"]["negation"]["correct"] == 0


@pytest.mark.parametrize("verified, warning, silent", [
    (False, None, True),
    (False, "low confidence on page", True),
    (False, "OCR_UNVERIFIED line=1 word=1", True),
    (False, "OCR_UNVERIFIED line=1 word=2 model readings differ", False),
    (True, "OCR_UNVERIFIED line=1 word=2 model readings differ", True),
])
def test_silent_error_policy_checks_verification_and_scoped_warnings(verified, warning, silent):
    evidence = [observed("Pay"), observed("$101", verified=verified, location=(1, 2))]
    result = score("Pay $100", "Pay $101", evidence=evidence, warnings=[warning] if warning else [])
    [error] = result["critical_errors"]
    assert error["silent"] is silent
    assert error["verified"] is verified
    assert error["evidence"][0]["conf"] == 99


def test_missing_boxed_token_matches_only_a_scoped_warning():
    words = [{"text": "not", "bbox": [50, 50, 68, 61]},
             {"text": "allowed", "bbox": [72, 50, 112, 61]}]
    evidence = [observed("allowed", bbox=[72, 50, 112, 61])]
    warning = "OCR_UNVERIFIED bbox=[50,49,68,62] text was illegible"
    [error] = score("not allowed", "allowed", words=words, evidence=evidence,
                    warnings=[warning])["critical_errors"]
    assert error["warning"] == warning and not error["silent"]
    [error] = score("not allowed", "allowed", words=words, evidence=evidence,
                    warnings=["OCR_UNVERIFIED bbox=[0,0,500,600]"])["critical_errors"]
    assert error["silent"]


def test_transcript_only_named_warning_must_identify_unique_missing_token():
    [error] = score("Pay $123", "Pay", warnings=["OCR_UNVERIFIED token=$123"])["critical_errors"]
    assert not error["silent"]
    result = score("Pay $123 twice $123", "Pay twice", warnings=["OCR_UNVERIFIED token=$123"])
    assert len(result["critical_errors"]) == 2
    assert all(error["silent"] for error in result["critical_errors"])


@pytest.mark.parametrize("page_text, word_text", [("$18", "$19"), ("$19", "$18")])
def test_wrong_export_cannot_be_hidden_by_another_correct_export(page_text, word_text):
    result = score("$19", page_text, evidence=[observed(word_text, verified=True)])
    assert result["critical"]["money"]["correct"] == 0
    [error] = result["critical_errors"]
    assert error["page_text"] == page_text
    assert error["evidence"][0]["text"] == word_text
    assert error["silent"]


def test_same_unexpected_literal_from_two_surfaces_counts_once():
    result = score("deliver boxes", "deliver 10 boxes")
    assert result["critical"]["number"]["unexpected"] == 1
    [error] = result["critical_errors"]
    assert error["error"] == "unexpected"
    assert error["page_text"] == error["evidence"][0]["text"] == "10"


def test_identical_repeated_tokens_use_geometry_to_pick_the_missing_occurrence():
    words = [{"text": "101", "bbox": box} for box in ([10, 10, 20, 20], [30, 10, 40, 20])]
    result = score("101 101", "101", words=words,
                   evidence=[observed("101", bbox=[30, 10, 40, 20])])
    [error] = result["critical_errors"]
    assert error["span"] == [0, 1]
    assert result["coordinate_iou"] == [1.0, 2]


def test_iou_and_table_membership_are_independent_of_text_or_reading_order():
    assert iou([0, 0, 2, 2], [1, 0, 3, 2]) == pytest.approx(1 / 3)
    assert iou([0, 0, 0, 2], [0, 0, 3, 2]) == 0
    assert iou([0, 0, float("nan"), 2], [0, 0, 3, 2]) == 0
    words = [{"text": "101", "bbox": [2, 2, 7, 7]}, {"text": "102", "bbox": [12, 2, 17, 7]}]
    cells = [
        {"table": 1, "row": 0, "column": 0, "text": "101", "bbox": [0, 0, 10, 10],
         "start": 0, "end": 1},
        {"table": 1, "row": 0, "column": 1, "text": "102", "bbox": [10, 0, 20, 10],
         "start": 1, "end": 2},
    ]
    evidence = [observed("102", bbox=words[1]["bbox"]), observed("101", bbox=words[0]["bbox"])]
    result = score("101 102", "102 101", evidence=evidence, words=words, cells=cells)
    assert result["words"] == [2, 2]
    assert result["coordinate_iou"] == [2.0, 2]
    assert result["tables"] == {"cell": [2, 2], "row_structure": [1, 1], "column_structure": [2, 2]}
    evidence[1]["text"] = "108"
    result = score("101 102", "102 108", evidence=evidence, words=words, cells=cells)
    assert result["tables"]["cell"] == [1, 2]
    assert result["tables"]["row_structure"] == [1, 1]
    result = score("101 102", "102", evidence=evidence[:1], words=words, cells=cells)
    assert result["tables"]["row_structure"] == [0, 1]
    assert result["coordinate_iou"] == [1.0, 2]


def test_missing_page_is_scored_and_fails_the_schema():
    references = [{"page": 1, "text": "Pay $19"}, {"page": 2, "text": "Do not release 8"}]
    pages, issues, _ = evaluate.score_output({"timing_s": 0, "peak_rss_mb": 0, "pages": []}, references)
    assert issues == ["missing page 1", "missing page 2"]
    assert aggregate(pages)["silent_errors"] == 3


def test_schema_flags_verification_without_independent_configs():
    word = baseline.make_word("$19", [0, 0, 9, 9], "OCR", 99)
    word["verified"] = True
    page = {"text": "$19", "source": "OCR", "lines": [baseline.make_line([word])],
            "width": 100, "height": 100, "rotation": 0, "warnings": []}
    *_, issues = evaluate.validate_page(page, {})
    assert any("two agreeing configurations" in issue for issue in issues)
    word["readings"].append({"text": "$19", "conf": 98, "config": "second configuration"})
    assert evaluate.validate_page(page, {})[-1] == []


def test_rotation_transform_round_trips_raw_pdf_boxes():
    for rotation in (0, 90, 180, 270):
        raw = [10, 20, 100, 200]
        width, height = 648, 504
        display = generate.rotated_box(raw, width, height, -rotation)
        assert baseline.unrotate(display, width, height, rotation) == raw


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory):
    for command in ("pdfunite", "pdftotext", "pdfinfo", "fc-query"):
        if not shutil.which(command):
            pytest.skip(f"missing local {command}")
    pytest.importorskip("cairo")
    if not generate.DEFAULT_FONT.is_file() or not generate.DEFAULT_VIE_FONT.is_file():
        pytest.skip("missing local fixture fonts")
    path = tmp_path_factory.mktemp("ocr-fixtures")
    generate.generate(path)
    return path


def test_generated_byte_determinism_and_scan_pages_have_no_text(fixtures, tmp_path):
    assert generate.generate(tmp_path) == generate.generate(fixtures)
    for reference in fixtures.glob("*.truth.json"):
        assert reference.read_bytes() == (tmp_path / reference.name).read_bytes()
    for doc in evaluate.documents(fixtures, "synthetic"):
        for page in doc.pages:
            index = str(page["page"])
            raw = subprocess.check_output(["pdftotext", "-f", index, "-l", index, str(doc.pdf), "-"])
            assert bool(raw.strip()) == (page["source"] == "PDF_TEXT")


def test_real_sidecar_form_feed_and_report_redaction(fixtures, tmp_path):
    pdf = tmp_path / "sensitive-name.pdf"
    shutil.copyfile(fixtures / "mixed.pdf", pdf)
    reference = pdf.with_suffix(".txt")
    reference.write_text("secret first page 412\fsecret second page not 890", encoding="utf-8")
    [doc] = evaluate.documents(tmp_path, "real")
    assert doc.label == "real-001" and len(doc.pages) == 2
    pages, _, _ = evaluate.score_output({}, doc.pages)
    encoded = json.dumps(evaluate.redact_pages(pages))
    for sensitive in ("secret", "412", "890", "sensitive-name"):
        assert sensitive not in encoded
    reference.write_text("only one section", encoding="utf-8")
    with pytest.raises(ValueError, match="expected 2 transcript pages"):
        list(evaluate.documents(tmp_path, "real"))


def test_impl_root_invokes_contract_and_fail_on_silent(fixtures, tmp_path, monkeypatch, capsys):
    implementation = tmp_path / "impl"
    extractors = implementation / "app" / "extractors"
    extractors.mkdir(parents=True)
    (extractors / "ocr.py").write_text(
        "import argparse, json\nfrom pathlib import Path\n"
        "p = argparse.ArgumentParser()\np.add_argument('--pdf')\np.add_argument('--out')\n"
        "a = p.parse_args()\nassert Path(a.pdf).is_file()\n"
        "out = {'pages': [{'page': 1, 'source': 'OCR', 'rotation': 0, 'width': 504,"
        " 'height': 648, 'text': '', 'warnings': [], 'lines': []}],"
        " 'timing_s': 0, 'peak_rss_mb': 0}\nPath(a.out).write_text(json.dumps(out))\n",
        encoding="utf-8",
    )
    corpus = tmp_path / "test-corpus"
    corpus.mkdir()
    for extension in (".pdf", ".truth.json"):
        shutil.copyfile(fixtures / f"english-clean{extension}", corpus / f"sample{extension}")
    report = tmp_path / "score.json"
    monkeypatch.setattr(evaluate, "HERE", tmp_path)
    args = ["--impl-root", str(implementation), "--fixtures", str(corpus), "--python", sys.executable,
            "--report", str(report)]
    assert evaluate.main(args) == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    summary = data["corpora"]["synthetic"]["summary"]
    assert summary["cli_failures"] == summary["schema_issues"] == 0
    assert summary["silent_errors"] > 0 and summary["max_measured_rss_mib"] > 0
    assert evaluate.main([*args, "--fail-on-silent"]) == 1
    assert "SILENT ERRORS" in capsys.readouterr().out
