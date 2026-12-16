"""OCR review rules: strict variant labelling (item 2a), heading keyword repair (item 6), ocr_source,
UNCOMPARED rows and OCR warning validators (CONTRACT §2-§4, §6). No Tesseract needed."""

import copy
import io
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from pydantic import ValidationError

from app.core import jobs
from app.extractors.ocr_lite import service
from app.extractors.ocr_lite.runner import wait_limit
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response

FIXTURES = Path(__file__).parent / "fixtures"


# ── looks_like_misreading ────────────────────────────────────────────────

MEANING_CHANGES = [
    ("1,5%", "15%"), ("10,5", "105"), ("3/4", "34"), ("lãi suất 1,5%/năm", "lãi suất 15%/năm"),
    ("12:30", "1230"), ("10.000", "10,000"),
    ("thuê", "thuế"), ("cấm", "cầm"), ("trừ", "từ"), ("lãi", "lại"), ("không", "khống"),
    ("được", "đươc"), ("phải", "phai"), ("chưa", "chua"), ("phạt", "phát"), ("tăng", "tầng"),
    ("bán", "bàn"), ("năm", "nằm"), ("giảm", "giam"), ("trước", "trược"),
    ("tiền thuê nhà", "tiền thuế nhà"), ("Bên B bị cấm", "Bên B bị cầm"), ("Phí phạt", "Phí phát"),
    ("không được", "được"), ("phải trả", "trả"),
]


@pytest.mark.parametrize("removed, added", MEANING_CHANGES)
@pytest.mark.parametrize("uncertain", [False, True])
def test_meaning_changing_differences_are_never_variants(removed, added, uncertain):
    assert service.looks_like_misreading(removed, added, uncertain) is False
    assert service.looks_like_misreading(added, removed, uncertain) is False


@pytest.mark.parametrize("removed, added", [
    ("1,75%.", "1,75%,"), ("Điều 5.", "Điều 5,"), ("HỢP ĐỒNG", "hợp đồng"), ("", "|"), ("_", "—"),
    ("15.000.000 đồng.", "15.000.000 đồng"),
])
def test_case_and_punctuation_only_differences_are_variants(removed, added):
    assert service.looks_like_misreading(removed, added) is True


@pytest.mark.parametrize("removed, added", [("giãy", "giấy"), ("hợp", "họp"), ("phận", "ph tận"), ("nhận", "nhập")])
def test_accent_or_one_letter_differences_need_an_uncertain_line(removed, added):
    assert service.looks_like_misreading(removed, added, uncertain=False) is False
    assert service.looks_like_misreading(removed, added, uncertain=True) is True


def test_deny_list_documents_every_owner_pair():
    for pair in (("thuê", "thuế"), ("cấm", "cầm"), ("trừ", "từ"), ("lãi", "lại"), ("không", "khống"),
                 ("phạt", "phát"), ("tăng", "tầng"), ("bán", "bàn"), ("năm", "nằm")):
        assert set(pair) <= service.DENY_WORDS
    assert {"được", "phải", "chưa"} <= service.DENY_WORDS


# ── heading keyword repair ───────────────────────────────────────────────

@pytest.mark.parametrize("raw, fixed", [
    ("ĐIỀỂU 1. PHẠM VI", "ĐIỀU 1. PHẠM VI"), ("ĐIỂU 2.", "ĐIỀU 2."), ("Điêu 3. Giá", "Điều 3. Giá"),
    ("KHOẢNN 4", "KHOẢN 4"), ("Chươngg II", "Chương II"), ("ĐIỀU 1.", "ĐIỀU 1."),
    ("Mua 2 sản phẩm", "Mua 2 sản phẩm"), ("Kiều 1 người", "Kiều 1 người"), ("ĐIỀỂU khoản", "ĐIỀỂU khoản"),
    ("theo ĐIỀỂU 1", "theo ĐIỀỂU 1"),
])
def test_normalize_heading_repairs_one_letter_keyword_misreadings_only(raw, fixed):
    assert service.normalize_heading(raw) == fixed


# ── ocr_review classification ────────────────────────────────────────────

def _node(node_id, text, page):
    return {"node_id": node_id, "own_text": text,
            "source_segments": [{"page": page, "own_start": 0, "own_end": len(text)}]}


def _result(old_text, new_text, start, end_old, end_new):
    return {
        "old_document": {"nodes": [_node("o1", old_text, 1)]},
        "new_document": {"nodes": [_node("n1", new_text, 1)]},
        "alignments": [{"old_node_id": "o1", "new_node_id": "n1", "word_changes": [
            {"old_span": {"start": start, "end": end_old}, "new_span": {"start": start, "end": end_new}}]}],
    }


def _ocr(text, confidence=0.97, needs_review=False, corrected=False):
    return {"new": [{"page_number": 1, "status": "ok", "lines": [
        {"id": "p1-l1", "text": text, "confidence": confidence, "needs_review": needs_review,
         "corrected": corrected}]}], "old": []}


@pytest.mark.parametrize("old, new, conf, flagged, reason", [
    ("Giá thuê là", "Giá thuế là", 0.97, False, "ocr_source"),
    ("Giá thuê là", "Giá thuế là", 0.60, True, "ocr_low_confidence"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.97, False, "ocr_source"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.80, False, "ocr_variant"),
    ("Mẫu giấy A", "Mẫu giãy A", 0.60, True, "ocr_variant"),
    ("Lãi 1,5% năm", "Lãi 15% năm", 0.60, True, "ocr_low_confidence"),
])
def test_every_change_on_ocr_text_gets_exactly_one_reason(old, new, conf, flagged, reason):
    start = 4
    result = _result(old, new, start, len(old) - 3 if "năm" in old else len(old) - 2,
                     len(new) - 3 if "năm" in new else len(new) - 2)
    review = service.classify_ocr_changes(result, _ocr(new, conf, flagged))
    assert review == [{"row": 0, "change": 0, "reason": reason}]


def test_changes_on_corrected_or_digital_lines_are_not_listed():
    result = _result("Giá thuê là", "Giá thuế là", 4, 8, 8)
    assert service.classify_ocr_changes(result, _ocr("Giá thuế là", corrected=True)) == []
    # The change lies on page 1 but OCR read only page 2: digital text, nothing to check.
    ocr = _ocr("Giá thuế là")
    ocr["new"][0]["page_number"] = 2
    assert service.classify_ocr_changes(result, ocr) == []


def test_change_spanning_two_ocr_lines_is_still_listed():
    text = "Giá thuế\nlà 10 triệu"
    result = {
        "old_document": {"nodes": [_node("o1", "Giá thuê là 9 triệu", 1)]},
        "new_document": {"nodes": [{"node_id": "n1", "own_text": text, "source_segments": [
            {"page": 1, "own_start": 0, "own_end": 8}, {"page": 1, "own_start": 9, "own_end": len(text)}]}]},
        "alignments": [{"old_node_id": "o1", "new_node_id": "n1", "word_changes": [
            {"old_span": {"start": 4, "end": 13}, "new_span": {"start": 4, "end": 14}}]}],
    }
    ocr = {"old": [], "new": [{"page_number": 1, "status": "ok", "lines": [
        {"id": "p1-l1", "text": "Giá thuế", "confidence": 0.97, "needs_review": False, "corrected": False},
        {"id": "p1-l2", "text": "là 10 triệu", "confidence": 0.97, "needs_review": False, "corrected": False}]}]}
    assert service.classify_ocr_changes(result, ocr) == [{"row": 0, "change": 0, "reason": "ocr_source"}]


# ── cache key (CONTRACT §6) and messages ─────────────────────────────────

def test_cache_key_covers_everything_that_changes_cached_data(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_tesseract_version", lambda: "tesseract 5.5.0")
    monkeypatch.delenv("CONTRACTDIFF_OCR_VERIFY", raising=False)
    monkeypatch.delenv("CONTRACTDIFF_TESSDATA_BEST", raising=False)
    base = service.cache_key("sha", "tesseract-adaptive", 300, 30)
    assert service.cache_key("sha", "tesseract-adaptive", 300, 30) == base
    variants = {service.cache_key("sha2", "tesseract-adaptive", 300, 30),
                service.cache_key("sha", "tesseract", 300, 30),
                service.cache_key("sha", "tesseract-adaptive", 200, 30),
                service.cache_key("sha", "tesseract-adaptive", 300, 5)}
    monkeypatch.setenv("CONTRACTDIFF_OCR_VERIFY", "0")
    variants.add(service.cache_key("sha", "tesseract-adaptive", 300, 30))
    monkeypatch.delenv("CONTRACTDIFF_OCR_VERIFY")
    best = tmp_path / "best"
    best.mkdir()
    (best / "vie.traineddata").write_bytes(b"model-a")
    monkeypatch.setenv("CONTRACTDIFF_TESSDATA_BEST", str(best))
    variants.add(with_a := service.cache_key("sha", "tesseract-adaptive", 300, 30))
    (best / "vie.traineddata").write_bytes(b"model-b")
    variants.add(service.cache_key("sha", "tesseract-adaptive", 300, 30))
    monkeypatch.delenv("CONTRACTDIFF_TESSDATA_BEST")
    monkeypatch.setattr(service, "_tesseract_version", lambda: "tesseract 5.6.0")
    variants.add(service.cache_key("sha", "tesseract-adaptive", 300, 30))
    assert with_a and base not in variants and len(variants) == 8


@pytest.mark.parametrize("seconds, text", [(0.5, "quá giới hạn thời gian"), (0.0, "quá giới hạn thời gian"),
                                           (1.2, "quá 2 giây"), (60, "quá 60 giây"), (600.0, "quá 600 giây")])
def test_wait_limit_never_says_zero_seconds(seconds, text):
    assert wait_limit(seconds) == text


# ── UNCOMPARED rows and OCR warning validators (no Tesseract: synthetic OCR data) ──

def _with_blank_page_two(source: Path, path: Path) -> str:
    src = pdfium.PdfDocument(str(source))
    out = pdfium.PdfDocument.new()
    out.import_pages(src, [0])
    width, height = src[0].get_size()
    out.new_page(width, height)
    buffer = io.BytesIO()
    out.save(buffer)
    path.write_bytes(buffer.getvalue())
    return str(path)


def _failed_page(number, status="failed", message="Không nhận dạng được chữ nào trên trang"):
    return {"page_number": number, "status": status, "engine": "e", "mean_confidence": None,
            "width": 504.0, "height": 648.0, "lines": [], "message": message}


@pytest.fixture
def uncompared_result(tmp_path):
    new = _with_blank_page_two(FIXTURES / "contract_new.pdf", tmp_path / "new.pdf")
    result = jobs.compare_structured_pdf_files(str(FIXTURES / "contract_old.pdf"), new,
                                               ocr={"old": [], "new": [_failed_page(2)]})
    StructuredComparisonResponse.model_validate(result)
    return result


def test_rows_facing_a_failed_page_are_uncompared(uncompared_result):
    rows = [row for row in uncompared_result["alignments"] if row["category"] == "UNCOMPARED"]
    assert rows
    assert not [row for row in uncompared_result["alignments"] if row["category"] == "DELETED"]
    for row in rows:
        assert row["uncompared"] == {"failed_side": "new", "pages": [2]}
        assert row["word_changes"] == [] and row["change_types"] == [] and row["needs_review"]
        assert "OCR_PAGE_UNCOMPARED" in row["warnings"] and "OCR_PAGE_UNCOMPARED" in row["review_reasons"]
    assert "OCR_FAILED_PAGES:new=2" in uncompared_result["warnings"]
    wire = serialize_structured_response(uncompared_result).decode()
    assert '"uncompared":{"failed_side":"new","pages":[2]}' in wire


def test_unavailable_marker_without_plan_uses_text_layer(tmp_path):
    # An image-only page 2 that OCR never read (runner crashed before its plan).
    from PIL import Image
    scan = io.BytesIO()
    Image.new("L", (700, 900), 255).save(scan, "PDF", resolution=100)
    src = pdfium.PdfDocument(str(FIXTURES / "contract_new.pdf"))
    out = pdfium.PdfDocument.new()
    out.import_pages(src, [0])
    out.import_pages(pdfium.PdfDocument(scan.getvalue()), [0])
    buffer = io.BytesIO()
    out.save(buffer)
    (tmp_path / "new.pdf").write_bytes(buffer.getvalue())
    marker = {"status": "failed", "message": "Bộ nhận dạng chữ dừng bất thường", "pages": None, "engine": "e"}
    result = jobs.compare_structured_pdf_files(str(FIXTURES / "contract_old.pdf"), str(tmp_path / "new.pdf"),
                                               ocr={"old": [], "new": [], "unavailable": {"new": marker}})
    StructuredComparisonResponse.model_validate(result)
    pages = result["new_document"]["ocr_pages"]
    assert [(p["page_number"], p["status"], p["message"]) for p in pages] == [
        (2, "failed", "Bộ nhận dạng chữ dừng bất thường")]
    assert "OCR_UNAVAILABLE:new" in result["warnings"] and result["needs_review"]
    assert any(row["category"] == "UNCOMPARED" for row in result["alignments"])


def _rejects(result, mutate):
    broken = copy.deepcopy(result)
    mutate(broken)
    with pytest.raises(ValidationError):
        StructuredComparisonResponse.model_validate(broken)


def test_validators_reject_inconsistent_ocr_data(uncompared_result):
    row_index = next(i for i, row in enumerate(uncompared_result["alignments"]) if row["category"] == "UNCOMPARED")

    def sided_top_level(r):
        # The documents' sided codes copied to the top level instead of the combined form.
        r["warnings"] = sorted(set(r["warnings"]) | {"OCR_PAGES:old=9"})

    def wrong_pages(r):
        r["alignments"][row_index]["uncompared"]["pages"] = [1]

    def no_detail(r):
        r["alignments"][row_index].pop("uncompared")

    def wrong_side(r):
        r["alignments"][row_index]["uncompared"]["failed_side"] = "old"

    def back_to_deleted(r):
        r["alignments"][row_index]["category"] = "DELETED"

    def missing_warning(r):
        r["new_document"]["warnings"] = [w for w in r["new_document"]["warnings"] if not w.startswith("OCR_FAILED")]

    def bad_review(r):
        r["ocr_review"] = [{"row": row_index, "change": 0, "reason": "ocr_source"}]

    for mutate in (sided_top_level, wrong_pages, no_detail, wrong_side, back_to_deleted, missing_warning, bad_review):
        _rejects(uncompared_result, mutate)


def test_top_level_ocr_warnings_are_combined_per_kind():
    pages = {"old": [_failed_page(1)], "new": [_failed_page(1), _failed_page(2, "timeout")]}
    assert service.ocr_warnings(pages) == ["OCR_PAGES:old=1;new=1,2", "OCR_FAILED_PAGES:old=1;new=1,2"]
