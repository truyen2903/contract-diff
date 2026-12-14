from app.engines.text_mapping import build_document_text, span_to_page_locations


def make_pages(*texts, first_page=1):
    return [
        {"page_number": first_page + index, "text": text, "warnings": []}
        for index, text in enumerate(texts)
    ]


def test_pages_are_joined_with_separator():
    data = build_document_text(make_pages("abc", "def"))

    assert data["fulltext"] == "abc\n\ndef"
    assert data["page_ranges"] == [
        {"page_number": 1, "start": 0, "end": 3},
        {"page_number": 2, "start": 5, "end": 8},
    ]


def test_empty_page_list():
    assert build_document_text([]) == {"fulltext": "", "page_ranges": []}


def test_separator_depends_on_position_not_page_number():
    # Danh sách trang con bắt đầu từ trang 2 không được có separator thừa ở đầu.
    data = build_document_text(make_pages("abc", "def", first_page=2))

    assert data["fulltext"] == "abc\n\ndef"
    assert data["page_ranges"][0] == {"page_number": 2, "start": 0, "end": 3}


def test_duplicate_page_numbers_still_get_separator():
    pages = make_pages("abc", "def")
    pages[1]["page_number"] = 1

    assert build_document_text(pages)["fulltext"] == "abc\n\ndef"


def test_empty_middle_page_keeps_empty_range():
    data = build_document_text(make_pages("A", "", "B"))

    assert data["fulltext"] == "A\n\n\n\nB"
    assert data["page_ranges"][1] == {"page_number": 2, "start": 3, "end": 3}


def test_span_none_has_no_locations():
    assert span_to_page_locations(None, []) == []


def test_span_across_pages_is_split_per_page():
    data = build_document_text(make_pages("one two three", "four five"))
    start = data["fulltext"].index("three")
    end = data["fulltext"].index("four") + len("four")

    locations = span_to_page_locations({"start": start, "end": end}, data["page_ranges"])

    assert locations == [
        {"page_number": 1, "start": 8, "end": 13},
        {"page_number": 2, "start": 0, "end": 4},
    ]


def test_span_across_empty_page_skips_it():
    data = build_document_text(make_pages("A", "", "B"))

    locations = span_to_page_locations({"start": 0, "end": 7}, data["page_ranges"])

    assert [location["page_number"] for location in locations] == [1, 3]


def test_span_inside_separator_has_no_locations():
    data = build_document_text(make_pages("A", "B"))

    assert span_to_page_locations({"start": 1, "end": 3}, data["page_ranges"]) == []


def test_non_bmp_and_nfc_reviewed_spans_align_with_page_locations():
    import unicodedata
    from app.schemas.scan_ocr import Line, Recognition, ReviewWrite
    from app.services.scan_ocr_review import build_review

    rec_text = "Điều 1 😀 100\nKhông được miễn"
    rec = Recognition(
        page=1,
        recognition_revision="r1",
        status="COMPLETE",
        requested_language="vie+eng",
        effective_language="vie+eng",
        source="OCR",
        text=rec_text,
        lines=[
            Line(line_id="1", span=(0, 12), source="OCR", box=None, words=[]),
            Line(line_id="2", span=(13, len(rec_text)), source="OCR", box=None, words=[]),
        ],
        tables=[],
        warnings=[],
        blank_suggested=False,
        wall_ms=1,
    )
    # Submit NFD + CRLF on page 1 so normalization produces exact code-point offsets matching NFC baseline.
    nfd_input = unicodedata.normalize("NFD", rec_text).replace("\n", "\r\n")
    review, _ = build_review(
        ReviewWrite(
            recognition_revision="r1",
            expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE",
            text=nfd_input,
            excluded_line_ids=[],
        ),
        review_revision="v1",
        recognition=rec,
        retained_warning_codes=("OCR_CONTENT_UNVERIFIED",),
        failed_attempt_warning_codes=[],
    )
    assert review.text == rec_text
    # Page 2 is an excluded placeholder (""); page 3 starts with non-BMP emoji + bare number.
    doc = build_document_text(make_pages(review.text, "", "𠀀 42"))
    p1_range = doc["page_ranges"][0]
    for run in review.provenance_runs:
        s, e = run.span
        locs = span_to_page_locations(
            {"start": p1_range["start"] + s, "end": p1_range["start"] + e},
            doc["page_ranges"],
        )
        assert locs == [{"page_number": 1, "start": s, "end": e}]
        assert doc["fulltext"][p1_range["start"] + s:p1_range["start"] + e] == review.text[s:e]
        assert run.kind == "OCR" and run.recognition_span == (s, e)
    for cspan in review.critical_spans:
        s, e = cspan.span
        locs = span_to_page_locations(
            {"start": p1_range["start"] + s, "end": p1_range["start"] + e},
            doc["page_ranges"],
        )
        assert locs == [{"page_number": 1, "start": s, "end": e}]
        assert doc["fulltext"][p1_range["start"] + s:p1_range["start"] + e] == review.text[s:e]
    # Non-BMP page 3 uses Unicode code-point offsets (not UTF-16 code units).
    p3_range = doc["page_ranges"][2]
    assert doc["fulltext"][p3_range["start"]:p3_range["end"]] == "𠀀 42"
    num_start = p3_range["start"] + 2
    assert span_to_page_locations({"start": num_start, "end": num_start + 2}, doc["page_ranges"]) == [
        {"page_number": 3, "start": 2, "end": 4},
    ]
