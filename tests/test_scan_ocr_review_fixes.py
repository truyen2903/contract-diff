"""P4 independent-review regressions (Codex round 1)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.services import scan_ocr_review as review_core
from test_scan_ocr_lifecycle import clock, create, recognize, runtime  # noqa: F401
from test_scan_ocr_preview import preview, preview_worker  # noqa: F401
from test_scan_ocr_review import _install_custom_worker, _make_worker_payload, get_page, put_review
from test_scan_ocr_storage import expect


def test_nfc_expansion_cannot_exceed_the_combining_run_cap():
    with pytest.raises(review_core.ReviewError) as excinfo:
        review_core.normalize_review_text("a" + "̈́" * 16)
    assert excinfo.value.error_code == "INVALID_TEXT_COMBINING_RUN"
    assert review_core.normalize_review_text("a" + "́" * 16)


@pytest.mark.parametrize("target", ["CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK"])
def test_excluded_page_must_be_restored_before_a_positive_confirmation(runtime, preview_worker, monkeypatch, target):
    def recognizer(descriptor, **kwargs):
        return _make_worker_payload(descriptor.page, [("Khoản 1", [])], warnings=["OCR_CONTENT_UNVERIFIED"])

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec_rev = recognize(path, str(uuid4()), token).json()["recognition_revision"]
    excluded = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "EXCLUDED", "text": "", "excluded_line_ids": [],
    })
    assert excluded.status_code == 200
    ex_rev = excluded.json()["review"]["review_revision"]
    text = "" if target == "CONFIRMED_BLANK" else "Khoản 1"
    expect(put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": ex_rev,
        "disposition": target, "text": text, "excluded_line_ids": [],
    }), 422, "OCR_INVALID_REQUEST")
    assert get_page(path, token).json()["review"]["review_revision"] == ex_rev
    restored = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": ex_rev,
        "disposition": "UNREVIEWED", "text": "", "excluded_line_ids": [],
    })
    assert restored.status_code == 200
    assert put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": restored.json()["review"]["review_revision"],
        "disposition": target, "text": text, "excluded_line_ids": [],
    }).status_code == 200


def test_failed_retry_keeps_all_attempt_warning_codes_beside_its_error_code(runtime, preview_worker, monkeypatch):
    attempt = {"n": 0}

    def recognizer(descriptor, **kwargs):
        attempt["n"] += 1
        if attempt["n"] == 1:
            return _make_worker_payload(
                descriptor.page, [("Khoản 1", [("Khoản", None), ("1", "number")])],
                warnings=["OCR_UNVERIFIED bbox=[1,25,60,40] ink_without_recognized_text"],
            )
        return _make_worker_payload(
            descriptor.page, [], warnings=["OCR_PAGE_TIMEOUT_DEGRADED", "OCR_RENDER_FAILED_DEGRADED"],
        )

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec = recognize(path, str(uuid4()), token)
    assert rec.status_code == 200 and rec.json()["status"] == "PARTIAL"
    rec_rev = rec.json()["recognition_revision"]
    expect(recognize(path, str(uuid4()), token), 500, "OCR_RENDER_FAILED")
    expected = ["OCR_PAGE_TIMEOUT_DEGRADED", "OCR_RENDER_FAILED", "OCR_RENDER_FAILED_DEGRADED", "OCR_UNRECOGNIZED_INK"]
    detail = get_page(path, token).json()
    assert detail["state"]["recognition_revision"] == rec_rev
    assert detail["state"]["failed_attempt_warning_codes"] == expected
    saved = put_review(path, token, {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    })
    assert saved.status_code == 200
    assert saved.json()["review"]["failed_attempt_warning_codes"] == expected


def test_review_does_not_publish_after_the_client_disconnected(runtime, preview_worker, monkeypatch):
    from app.core.scan_ocr_config import ScanOCRCancelledError
    from app.core.scan_ocr_worker import ScanCancelToken

    def recognizer(descriptor, **kwargs):
        return _make_worker_payload(descriptor.page, [("Khoản 1", [])], warnings=["OCR_CONTENT_UNVERIFIED"])

    _install_custom_worker(monkeypatch, preview_worker, recognizer)
    path, token = create()
    assert preview(path, token).status_code == 200
    rec_rev = recognize(path, str(uuid4()), token).json()["recognition_revision"]
    ident = path.rsplit("/", 1)[1]
    before = get_page(path, token).json()
    cancelled = ScanCancelToken()
    cancelled.cancel()
    data = {
        "recognition_revision": rec_rev, "expected_review_revision": None,
        "disposition": "CHECKED_AGAINST_IMAGE", "text": "Khoản 1", "excluded_line_ids": [],
    }
    with pytest.raises(ScanOCRCancelledError):
        runtime.registry.review(ident, token.encode(), 1, data, cancelled)
    after = get_page(path, token).json()
    assert after["review"] is None and after["state"]["review_status"] == "UNREVIEWED"
    assert after["state"] == before["state"]
    # a live token still publishes and an exact replay wins even if a later disconnect is observed
    live = ScanCancelToken()
    first = runtime.registry.review(ident, token.encode(), 1, data, live)
    live.cancel()
    again = runtime.registry.review(ident, token.encode(), 1, data, live)
    assert again.review.review_revision == first.review.review_revision


# --- edit excerpts: spans must identify exactly the returned substrings ---------------

def _recognition(lines_text, line_ids=None):
    from app.schemas.scan_ocr import Line, Recognition

    text = "\n".join(lines_text)
    lines, offset = [], 0
    for index, value in enumerate(lines_text):
        lines.append(Line(
            line_id=(line_ids or [str(i + 1) for i in range(len(lines_text))])[index],
            span=(offset, offset + len(value)), source="OCR", box=None, words=[],
        ))
        offset += len(value) + 1
    return Recognition(
        page=1, recognition_revision="r", status="COMPLETE", requested_language="vie", effective_language="vie",
        source="OCR", text=text, lines=lines, tables=[], warnings=[], blank_suggested=False, wall_ms=1,
    )


def test_excerpt_recognition_span_never_covers_an_excluded_line():
    rec = _recognition(["old A", "EXCLUDED", "old B"])
    text = "new A\nnew B"
    excerpts, _, _ = review_core.build_edit_excerpts(text, rec, ["2"])
    assert excerpts
    for excerpt in excerpts:
        span = excerpt["recognition_span"]
        if span is not None:
            assert "EXCLUDED" not in rec.text[span[0]:span[1]]
            assert rec.text[span[0]:span[1]] == excerpt["before"]


def test_excerpt_spans_are_clipped_to_the_returned_truncated_text():
    old = "x" * 600
    rec = _recognition([old])
    excerpts, truncated, _ = review_core.build_edit_excerpts("y" * 600, rec, [], max_text_chars=100)
    assert truncated and len(excerpts) == 1
    excerpt = excerpts[0]
    assert excerpt["recognition_span"] == (0, len(excerpt["before"]))
    assert excerpt["transcript_span"] == (0, len(excerpt["after"]))


# --- critical spans ----------------------------------------------------------------

def _spans(text):
    return [(text[s.span[0]:s.span[1]], s.kind) for s in review_core.extract_critical_spans(text)]


def test_adjacent_pipe_rows_are_cells_not_single_numbers():
    spans = _spans("42|43\n44|45")
    assert ("42|43", "number") not in spans and ("44|45", "number") not in spans
    assert {("42", "number"), ("43", "number"), ("44", "number"), ("45", "number")} <= set(spans)
    # a lone ambiguous pipe stays a single token (OCR confusion), as before
    assert ("42|43", "number") in _spans("42|43")


def test_grouped_amounts_percentages_and_parenthesized_dates_keep_their_whole_value():
    assert ("1", "money") in _spans("Giá 1 234,56 đồng")
    assert ("234,56", "money") in _spans("Giá 1 234,56 đồng")
    assert ("10", "percent") in _spans("Lãi 10 000 %")
    dates = _spans("Ngày (31/12/2026) hết hạn")
    assert ("31/12/2026", "date") in dates and not any(kind == "number" and "31" in text for text, kind in dates)


def test_critical_classification_is_linear_on_legal_length_input():
    import time

    text = " ".join(["123"] * 4900) + " đ"
    assert len(text) <= review_core.REVIEW_TEXT_MAX_CHARS
    started = time.perf_counter()
    review_core.extract_critical_spans(text)
    assert time.perf_counter() - started < 0.5


def test_importing_the_review_core_does_not_load_the_native_image_stack():
    import subprocess
    import sys

    code = (
        "import sys, app.services.scan_ocr_review, app.extractors.ocr.critical\n"
        "bad=[m for m in ('numpy','PIL','cv2') if m in sys.modules]\n"
        "assert not bad, bad\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=".")
    assert result.returncode == 0, result.stderr


# --- Codex round 2 -------------------------------------------------------------------

def test_scale_word_runs_are_linear_without_money_context():
    import time

    text = "123 " * 2400 + "nghìn " * 1700
    assert len(text) <= review_core.REVIEW_TEXT_MAX_CHARS
    started = time.perf_counter()
    review_core.extract_critical_spans(text)
    assert time.perf_counter() - started < 0.25


@pytest.mark.parametrize("text, head", [
    ("Lãi 10 000%", "10"),
    ("Lãi -10 000 %", "-10"),
    ("Giá 1 234,56₫", "1"),
])
def test_signed_heads_and_attached_units_join_the_grouped_value(text, head):
    spans = {(text[s.span[0]:s.span[1]], s.kind) for s in review_core.extract_critical_spans(text)}
    assert any(value == head and kind in {"percent", "money"} for value, kind in spans), spans


def test_parenthesized_item_numbers_are_boundaries_and_dates_beat_money_context():
    spans = _spans("Mục (1) 234,56 đồng")
    assert ("1", "money") not in spans and ("(1)", "money") not in spans
    dates = _spans("Ngày (31/12/2026) đồng thời là ngày nghiệm thu")
    assert ("31/12/2026", "date") in dates
    assert not any(kind == "money" and "31/12/2026" in text for text, kind in dates)


def test_prose_rows_with_confusable_pipe_percentages_are_not_table_cells():
    text = "Lãi 1|5%\nPhạt 2|5%"
    spans = _spans(text)
    assert ("1", "number") not in spans and ("2", "number") not in spans
    assert _spans("42|43\n44|45") and ("42", "number") in _spans("42|43\n44|45")


def test_lazy_ocr_package_dir_has_no_duplicates():
    import app.extractors.ocr as ocr_pkg

    _ = ocr_pkg.OCRLimits
    names = dir(ocr_pkg)
    assert len(names) == len(set(names))


# --- Codex round 3 (P4) --------------------------------------------------------------

@pytest.mark.parametrize("text", ["Mục (1) 234 đồng", "Mục (1) 234 567 đồng"])
def test_closed_item_markers_never_join_a_following_money_run(text):
    spans = _spans(text)
    assert not any(value in {"1", "(1)"} and kind == "money" for value, kind in spans)
    assert ("(1)", "number") in spans


@pytest.mark.parametrize("text, head, kind", [
    ("Giá (1 234,56 đồng)", "1", "money"),
    ("Lãi −10 000%;", "10", "percent"),
    ("Lãi –10 000%", "10", "percent"),
])
def test_grouped_heads_match_punctuation_trimmed_views(text, head, kind):
    assert any(value.lstrip("-+\u2212\u2013\u2014") == head and k == kind for value, k in _spans(text))


@pytest.mark.parametrize("text", ["Lãi 1|5%,", "Lãi 1|5% và phạt 2|5‰"])
def test_inline_percentages_keep_their_pipe_through_outer_punctuation(text):
    assert not any(value in {"1", "2"} and kind == "number" for value, kind in _spans(text))


def test_pipes_in_mixed_tables_are_decided_per_segment():
    spans = _spans("42|43\t98\n44|45\t99")
    assert {("42", "number"), ("43", "number"), ("44", "number"), ("45", "number")} <= set(spans)
    mixed = _spans("A | 1|5%\tB")
    assert not any(value in {"1", "5"} and kind == "number" for value, kind in mixed)


# --- Codex round 4 (P4) --------------------------------------------------------------

@pytest.mark.parametrize("text", ['Mục "(1)" 234,56 đồng', "Mục ‘(1)’ 234 đồng", "Mục (1): 234 đồng"])
def test_item_markers_are_recognised_through_wrapping_punctuation(text):
    spans = _spans(text)
    assert not any(value == "1" and kind == "money" for value, kind in spans)
    assert any(value.strip("\"‘’:") in {"(1)"} and kind == "number" for value, kind in spans)


def test_grouped_heads_do_not_cross_separating_punctuation():
    assert not any(value == "1" and kind == "money" for value, kind in _spans("Giá 1; 234,56 đồng"))
    assert ("1", "money") in _spans("Giá (1 234,56 đồng)")


@pytest.mark.parametrize("text", ["Lãi –1|5%", "Lãi 1|234.567.890,5%"])
def test_inline_percentage_protection_uses_the_classifier_grammar(text):
    spans = _spans(text)
    assert not any(kind == "number" for _, kind in spans)
    assert any(kind == "percent" and "|" in value for value, kind in spans)


def test_a_leading_cell_delimiter_is_not_part_of_a_percentage_span():
    spans = _spans("A |1|5%\tB")
    assert not any(value.startswith("|") for value, _ in spans)
    assert any(kind == "percent" and value.endswith("5%") for value, kind in spans)


def test_table_evidence_overrides_percentage_protection_but_prose_pairs_stay_whole():
    table = _spans("Mã|Tỷ lệ\tĐiểm\n42|5%\t98\n44|6%\t99")
    assert {("42", "number"), ("44", "number")} <= set(table)
    prose = _spans("Điều 1|5 và điều 2|5")
    assert not any(value in {"1", "2", "5"} and kind == "number" for value, kind in prose)


# --- Codex round 5 (P4) --------------------------------------------------------------

def test_semicolon_separates_grouped_amounts_and_opening_wrappers_do_not():
    assert not any(v == "1" and k == "money" for v, k in _spans("Giá 1; 234 đồng"))
    assert not any(v == "1" and k == "percent" for v, k in _spans("Giá 1 ;234%"))
    assert any(v.lstrip("-") == "1" and k == "money" for v, k in _spans("Giá “-1 234,56 đồng”"))


@pytest.mark.parametrize("text, unit", [("Lãi (1)%", "%"), ("Lãi (1)‰", "‰")])
def test_item_marker_pattern_does_not_consume_attached_units(text, unit):
    spans = _spans(text)
    assert not any(v.startswith("1)") for v, _ in spans)
    assert any(k == "percent" for _, k in spans)


def test_strict_percentage_grammar_decides_which_pipes_belong_to_the_value():
    assert {("5%", "percent"), ("10%", "percent")} <= set(_spans("5%|10%\tA"))
    assert any(k == "percent" and "|5%" in v for v, k in _spans("Lãi (|5%)"))
    quoted = _spans("A “|1|5%”\tB")
    assert not any(v.startswith("|") for v, _ in quoted)
    assert any(k == "percent" and v.endswith("5%") for v, k in quoted)


def test_independent_delimiters_in_multiword_headers_are_table_evidence():
    spans = _spans("Mã hàng|Đơn giá|Số lượng\tGhi chú\n12|15|20\tA")
    assert {("12", "number"), ("15", "number"), ("20", "number")} <= set(spans)
    chain = _spans("Mã|Tỷ lệ\tĐiểm\n42|5%\t98\n44|6%\t99")
    assert {("42", "number"), ("44", "number")} <= set(chain)


def test_matching_pipe_counts_alone_never_split_inline_percentages():
    spans = _spans("Lãi suất\t1|5%\nPhạt chậm trả\t2|5%")
    assert not any(v in {"1", "2"} and k == "number" for v, k in spans)
    assert any(v == "1|5%" and k == "percent" for v, k in spans)


# --- Codex round 6 (P4) --------------------------------------------------------------

@pytest.mark.parametrize("text", ["Khoản 1. 234 đồng", "Giá “1;” 234 đồng", "Giá 1! 234 đồng", "Giá 1? 234 đồng"])
def test_hard_boundaries_stop_contextual_money(text):
    assert not any(v.strip("“”") in {"1", "1;"} and k == "money" for v, k in _spans(text))
    assert any(v == "234" or v.startswith("234") for v, _ in _spans(text))


@pytest.mark.parametrize("text", ["Mục [(1)] 234 đồng", "Mục “(1)!” 234 đồng", "Mục «(1)», 234 đồng"])
def test_item_markers_are_recognised_inside_brackets_and_sentence_punctuation(text):
    spans = _spans(text)
    assert not any(v == "1" and k == "money" for v, k in spans)
    assert any("(1)" in v and k == "number" for v, k in spans)


@pytest.mark.parametrize("text", ["Lãi “1|O%”", "Lãi 1|5%|", "Lãi |1|5%|"])
def test_percent_pipes_accept_ocr_glyphs_and_keep_edge_delimiters_out(text):
    spans = _spans(text)
    assert not any(k == "number" for _, k in spans)
    percents = [v for v, k in spans if k == "percent"]
    assert len(percents) == 1 and not percents[0].startswith("|") and not percents[0].endswith("|")


def test_long_numeric_tokens_are_not_table_anchors():
    spans = _spans("Điều 123456|123456\n1|5%")
    assert not any(v in {"1"} and k == "number" for v, k in spans)


def test_grouped_price_cells_are_still_table_cells():
    spans = _spans("Mã|Giá\tĐiểm\n42|1 234₫\t98")
    assert ("42", "number") in spans
    assert not any(v == "42|1" for v, _ in spans)
