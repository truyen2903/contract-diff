"""OCR stage of the structured PDF comparison (scanned and hybrid PDFs, corrections)."""

import io
import json
import os
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from fastapi.testclient import TestClient

from app.extractors.ocr_lite import service
from app.main import app
from app.extractors.ocr_lite.engines import TesseractEngine, tsv_lines
from app.extractors.ocr_lite.runner import _to_unrotated

FIXTURES = Path(__file__).parent / "fixtures"
URL = "/api/v1/comparisons/structured/pdf"


def scan_pdf(source: Path, dpi: int = 200) -> bytes:
    """Rasterize a digital fixture into an image-only PDF (no text layer)."""
    pdf = pdfium.PdfDocument(str(source))
    images = [pdf[i].render(scale=dpi / 72, grayscale=True).to_pil().convert("L") for i in range(len(pdf))]
    pdf.close()
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=dpi)
    return out.getvalue()


def hybrid_pdf(digital: Path, scanned: bytes, scanned_pages: set[int]) -> bytes:
    """Page i comes from the scan when i is in scanned_pages, else from the digital file."""
    dig = pdfium.PdfDocument(str(digital))
    scan = pdfium.PdfDocument(scanned)
    out = pdfium.PdfDocument.new()
    for index in range(len(dig)):
        source = scan if index + 1 in scanned_pages else dig
        out.import_pages(source, [index])
    buffer = io.BytesIO()
    out.save(buffer)
    return buffer.getvalue()


needs_tesseract = pytest.mark.skipif(not TesseractEngine().available(), reason="tesseract with vie not installed")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def ocr_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path / "ocr-cache"))
    monkeypatch.setenv("CONTRACTDIFF_OCR", "1")


def test_tsv_lines_groups_words_and_confidence():
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t10\t20\t30\t10\t96\tGiá",
        "5\t1\t1\t1\t1\t2\t45\t21\t60\t11\t80\t15.000.000",
        "5\t1\t1\t1\t2\t1\t10\t40\t30\t10\t90\tđồng",
        "5\t1\t1\t1\t2\t2\t50\t40\t5\t10\t-1\t",
    ])
    lines = tsv_lines(tsv)
    assert [line["text"] for line in lines] == ["Giá 15.000.000", "đồng"]
    assert lines[0]["bbox"] == [10.0, 20.0, 105.0, 32.0]
    assert lines[0]["confidence"] == pytest.approx(0.88)
    assert lines[0]["word_confidences"] == [0.96, 0.8]


def test_review_flags_critical_tokens_and_low_lines():
    sure = {"text": "Giá trị là 15.000.000 đồng", "confidence": 0.97, "word_confidences": [0.97] * 5}
    assert not service.review_flags(sure)
    shaky_amount = dict(sure, word_confidences=[0.97, 0.97, 0.97, 0.80, 0.97])
    assert service.review_flags(shaky_amount)
    shaky_plain = {"text": "Bên B cung cấp thông tin", "confidence": 0.85, "word_confidences": [0.97, 0.97, 0.6, 0.97, 0.97, 0.9]}
    assert not service.review_flags(shaky_plain)
    assert service.review_flags({"text": "Điều khoản", "confidence": 0.5, "word_confidences": [0.5, 0.5]})
    negation = {"text": "Bên B không được", "confidence": 0.9, "word_confidences": [0.99, 0.99, 0.85, 0.99]}
    assert service.review_flags(negation)


def test_parse_corrections_validates_ids_and_normalizes():
    parsed = service.parse_corrections(json.dumps({"new": {"p2-l7": "  Gia\u0301  trị "}}))
    assert parsed == {"old": {}, "new": {"p2-l7": "Giá trị"}}
    for bad in ('[]', '{"other": {}}', '{"old": {"x": "a"}}', '{"old": {"p1-l1": 3}}', '{"old": []}'):
        with pytest.raises(ValueError):
            service.parse_corrections(bad)


def test_public_pages_apply_corrections_and_status():
    ocr = {"pages": [{
        "page_number": 1, "status": "ok", "engine": "e", "mean_confidence": 0.9, "width": 100, "height": 200,
        "lines": [
            {"id": "p1-l1", "text": "Phí 30 ngày", "bbox": [1, 2, 3, 4], "confidence": 0.9, "word_confidences": [0.9, 0.7, 0.95]},
            {"id": "p1-l2", "text": "Điều 2", "bbox": [1, 5, 3, 7], "confidence": 0.99, "word_confidences": [0.99, 0.99]},
        ],
    }, {"page_number": 2, "status": "timeout", "engine": "e", "mean_confidence": None, "width": 100,
        "height": 200, "lines": [], "message": "OCR quá 60 giây"}]}
    pages = service.public_ocr_pages(ocr, {})
    assert pages[0]["status"] == "low_confidence" and pages[0]["lines"][0]["needs_review"]
    assert pages[1]["status"] == "timeout" and pages[1]["message"]
    assert service.ocr_warnings({"old": pages}) == ["OCR_PAGES:old=1,2", "OCR_FAILED_PAGES:old=2", "OCR_LOW_CONFIDENCE:old=1"]
    assert service.ocr_warnings({"old": pages, "new": pages[:1]})[0] == "OCR_PAGES:old=1,2;new=1"
    fixed = service.public_ocr_pages(ocr, {"p1-l1": "Phí 45 ngày"})
    line = fixed[0]["lines"][0]
    assert line == {"id": "p1-l1", "text": "Phí 45 ngày", "bbox": [1, 2, 3, 4], "confidence": 0.9,
                    "needs_review": False, "corrected": True, "ocr_text": "Phí 30 ngày"}
    assert fixed[0]["status"] == "ok"


def test_apply_ocr_uses_extractor_frame_and_skips_empty_lines():
    pages = [{"page_number": 1, "text": "", "x0": 5.0, "top": 7.0, "line_boxes": [], "warnings": ["LINE_GEOMETRY_UNAVAILABLE"]},
             {"page_number": 2, "text": "chữ số", "line_boxes": None, "warnings": []}]
    ocr_pages = [{"page_number": 1, "lines": [
        {"text": "Điều 1", "bbox": [10, 20, 50, 30]}, {"text": " ", "bbox": [0, 0, 1, 1]},
        {"text": "Nội dung", "bbox": [10, 40, 80, 50]}]}]
    service.apply_ocr(pages, ocr_pages)
    assert pages[0]["text"] == "Điều 1\nNội dung"
    assert pages[0]["line_boxes"][1] == {"x0": 15.0, "top": 47.0, "x1": 85.0, "bottom": 57.0}
    assert pages[0]["warnings"] == []
    assert pages[1]["text"] == "chữ số"


@pytest.mark.parametrize("rotation,expected", [
    (0, [10, 20, 30, 25]), (90, [20, 170, 25, 190]), (180, [70, 175, 90, 180]), (270, [75, 10, 80, 30]),
])
def test_rotation_maps_back_to_unrotated_frame(rotation, expected):
    # Unrotated page 100 x 200 points; the displayed box comes from the rotated render.
    assert _to_unrotated((10, 20, 30, 25), rotation, 100, 200) == expected


@needs_tesseract
def test_scanned_pair_compares_with_ocr_and_reports_pages(client):
    old_scan = scan_pdf(FIXTURES / "contract_old.pdf")
    new_scan = scan_pdf(FIXTURES / "contract_new.pdf")
    resp = client.post(URL, files={"old_file": ("old.pdf", old_scan, "application/pdf"),
                                   "new_file": ("new.pdf", new_scan, "application/pdf")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    for side in ("old_document", "new_document"):
        pages = body[side]["ocr_pages"]
        assert [p["page_number"] for p in pages] == [1, 2]
        assert all(p["status"] in ("ok", "low_confidence") and p["lines"] for p in pages)
    assert "OCR_PAGES:old=1,2;new=1,2" in body["warnings"]
    assert "OCR_PAGES:old=1,2" in body["old_document"]["warnings"]
    assert "OCR_PAGES:new=1,2" in body["new_document"]["warnings"]
    changed = [row for row in body["alignments"] if row["category"] != "UNCHANGED"]
    texts = json.dumps(body["new_document"], ensure_ascii=False)
    assert "15.000.000" in texts
    assert len(changed) >= 4


@needs_tesseract
def test_hybrid_pdf_only_ocrs_scanned_pages_and_correction_recompares(client):
    new_scan = scan_pdf(FIXTURES / "contract_new.pdf")
    hybrid = hybrid_pdf(FIXTURES / "contract_new.pdf", new_scan, {2})
    old = (FIXTURES / "contract_old.pdf").read_bytes()
    files = {"old_file": ("old.pdf", old, "application/pdf"), "new_file": ("new.pdf", hybrid, "application/pdf")}
    first = client.post(URL, files=files)
    assert first.status_code == 200, first.text
    doc = first.json()["new_document"]
    assert [p["page_number"] for p in doc["ocr_pages"]] == [2]
    assert "ocr_pages" not in first.json()["old_document"]
    line = next(l for l in doc["ocr_pages"][0]["lines"] if "nghiệm thu bằng văn bản" in l["text"])
    corrected = {"new": {line["id"]: "Hai bên xác nhận nghiệm thu bằng văn bản điện tử."}}
    second = client.post(URL, files=files, data={"ocr_corrections": json.dumps(corrected, ensure_ascii=False)})
    assert second.status_code == 200, second.text
    page = second.json()["new_document"]["ocr_pages"][0]
    fixed = next(l for l in page["lines"] if l["id"] == line["id"])
    assert fixed["corrected"] and fixed["ocr_text"] == line["text"]
    assert "điện tử" in json.dumps(second.json()["new_document"]["nodes"], ensure_ascii=False)


def test_invalid_corrections_are_rejected(client):
    pdf = (FIXTURES / "contract_old.pdf").read_bytes()
    resp = client.post(URL, files={"old_file": ("a.pdf", pdf, "application/pdf"),
                                   "new_file": ("b.pdf", pdf, "application/pdf")},
                       data={"ocr_corrections": '{"old": {"../x": "a"}}'})
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_OCR_CORRECTIONS"


def test_digital_pair_has_no_ocr_pages(client):
    old = (FIXTURES / "contract_old.pdf").read_bytes()
    new = (FIXTURES / "contract_new.pdf").read_bytes()
    body = client.post(URL, files={"old_file": ("a.pdf", old, "application/pdf"),
                                   "new_file": ("b.pdf", new, "application/pdf")}).json()
    assert "ocr_pages" not in body["old_document"] and "ocr_pages" not in body["new_document"]
    assert not any(w.startswith("OCR_") for w in body["warnings"])


def test_ocr_can_be_switched_off(client, monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR", "0")
    scan = scan_pdf(FIXTURES / "contract_new.pdf")
    body = client.post(URL, files={"old_file": ("a.pdf", scan, "application/pdf"),
                                   "new_file": ("b.pdf", scan, "application/pdf")}).json()
    assert "ocr_pages" not in body.get("new_document", {})


def _noisy_page(tmp_path):
    from PIL import Image, ImageDraw, ImageFilter
    image = Image.new("L", (1200, 400), 200)
    draw = ImageDraw.Draw(image)
    draw.text((60, 80), "DIEU 1. Gia tri hop dong 45.000.000 dong", fill=90)
    path = tmp_path / "page.png"
    image.rotate(2, fillcolor=200).filter(ImageFilter.GaussianBlur(1)).save(path)
    return path


@pytest.mark.parametrize("name", ["tesseract-otsu", "tesseract-adaptive"])
def test_engines_never_modify_their_input_image(tmp_path, name):
    from app.extractors.ocr_lite.engines import get_engine
    engine = get_engine(name)
    if not engine.available():
        pytest.skip("tesseract không có trên máy này")
    path = _noisy_page(tmp_path)
    before = path.read_bytes()
    engine.recognize(str(path), 300, 60)
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.png"]


def test_clean_page_maps_boxes_back_to_source():
    from PIL import Image
    from app.extractors.ocr_lite.preprocess import clean_page
    image = Image.new("L", (600, 300), 255)
    _, map_box, angle = clean_page(image, 150)
    assert angle == 0.0
    assert map_box((0, 0, 600, 300)) == pytest.approx((0, 0, 300, 150), abs=1)


@pytest.mark.parametrize("removed, added, expected", [
    ("giãy", "giấy", True), ("phận", "ph tận", True), ("", "|", True),
    ("lưu", "1ưu", False),  # a digit appeared: never a variant (strict number rule)
    ("bộ.", "bệ.", False), ("45", "43", False), ("bên A", "bên B", False), ("Điều 5", "Điều 6", False),
    ("không được", "được", False), ("15.000.000", "18.500.000", False), ("giấy", "giấy tờ", False),
])
def test_looks_like_misreading_never_covers_digit_or_short_word_edits(removed, added, expected):
    # On an uncertain line (the only case where accent/one-letter differences may be variants).
    assert service.looks_like_misreading(removed, added, uncertain=True) is expected


def test_apply_ocr_skips_lines_without_letters_or_digits():
    pages = [{"page_number": 1, "text": "", "x0": 0.0, "top": 0.0, "warnings": []}]
    ocr = [{"page_number": 1, "lines": [
        {"text": "|", "bbox": [0, 0, 2, 10]},
        {"text": "ĐIỀU 1. PHẠM VI", "bbox": [10, 20, 100, 30]},
        {"text": "- _", "bbox": [0, 40, 5, 50]},
    ]}]
    service.apply_ocr(pages, ocr)
    assert pages[0]["text"] == "ĐIỀU 1. PHẠM VI"
    assert len(pages[0]["line_boxes"]) == 1


@pytest.mark.parametrize("raw, clean", [
    ("ĐIỀU 1. PHẠM VI _", "ĐIỀU 1. PHẠM VI"), ("đặt hàng. -", "đặt hàng."), ("| Bên A", "Bên A"),
    ("- Đợt bàn giao", "- Đợt bàn giao"), ("từ 5 - 10 ngày", "từ 5 - 10 ngày"),
])
def test_strip_specks_only_touches_edge_tokens(raw, clean):
    assert service.strip_specks(raw) == clean


def test_classify_ocr_changes_uses_exact_interval_provenance_without_substring_leakage():
    # Line 1 is clean & user-corrected ("Mục 1 thanh toán"); line 2 is low-confidence and also contains "1".
    # A change on "1" inside line 1 must map ONLY to line 1 (corrected -> omitted from ocr_review),
    # and must NOT inherit needs_review from unrelated line 2.
    old_lines = [
        {"id": "p1-l1", "text": "Mục 1 thanh toán", "bbox": [0, 0, 100, 10],
         "confidence": 0.98, "needs_review": False, "corrected": True},
        {"id": "p1-l2", "text": "Ghi chú 1 mơ hồ", "bbox": [0, 20, 100, 30],
         "confidence": 0.45, "needs_review": True, "corrected": False},
    ]
    new_lines = [
        {"id": "p1-l1", "text": "Mục 2 thanh toán", "bbox": [0, 0, 100, 10],
         "confidence": 0.98, "needs_review": False, "corrected": True},
        {"id": "p1-l2", "text": "Ghi chú 1 mơ hồ", "bbox": [0, 20, 100, 30],
         "confidence": 0.45, "needs_review": True, "corrected": False},
    ]
    result = {
        "old_document": {"nodes": [{
            "node_id": "n1", "own_text": "Mục 1 thanh toán",
            "source_segments": [{"page": 1, "own_start": 0, "own_end": 16,
                                 "raw_start": 0, "raw_end": 16, "raw_exact": True}],
        }]},
        "new_document": {"nodes": [{
            "node_id": "n1", "own_text": "Mục 2 thanh toán",
            "source_segments": [{"page": 1, "own_start": 0, "own_end": 16,
                                 "raw_start": 0, "raw_end": 16, "raw_exact": True}],
        }]},
        "alignments": [{
            "old_node_id": "n1", "new_node_id": "n1",
            "word_changes": [{"type": "replace", "old_span": {"start": 4, "end": 5}, "new_span": {"start": 4, "end": 5}}],
        }],
    }
    ocr = {
        "old": [{"page_number": 1, "lines": old_lines}],
        "new": [{"page_number": 1, "lines": new_lines}],
    }
    # Both sides' owning line (p1-l1) are corrected -> no false ocr_review leaked from p1-l2.
    assert service.classify_ocr_changes(result, ocr) == []
    # When line 1 is uncorrected & clean (conf 0.98, needs_review=False), reason must be ocr_source,
    # NOT ocr_low_confidence leaked from p1-l2.
    old_lines[0]["corrected"] = False
    new_lines[0]["corrected"] = False
    assert service.classify_ocr_changes(result, ocr) == [{"row": 0, "change": 0, "reason": "ocr_source"}]


def test_cache_key_changes_when_eng_traineddata_changes(tmp_path, monkeypatch):
    (tmp_path / "vie.traineddata").write_bytes(b"vie-v1")
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path))
    monkeypatch.delenv("CONTRACTDIFF_TESSDATA_BEST", raising=False)
    k0 = service.cache_key("abc", "tesseract-adaptive", 300, 30)
    (tmp_path / "eng.traineddata").write_bytes(b"eng-v1")
    k1 = service.cache_key("abc", "tesseract-adaptive", 300, 30)
    (tmp_path / "eng.traineddata").write_bytes(b"eng-v2")
    k2 = service.cache_key("abc", "tesseract-adaptive", 300, 30)
    assert len({k0, k1, k2}) == 3


def test_default_tessdata_discovery_retries_after_timeout(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    service._DEFAULT_TESSDATA_CACHE.clear()
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    monkeypatch.delenv("CONTRACTDIFF_TESSDATA_BEST", raising=False)
    monkeypatch.setattr(service, "_tesseract_version", lambda: "T")
    monkeypatch.setattr(service.os, "stat", lambda *a: SimpleNamespace(st_mtime_ns=1234))
    monkeypatch.setattr(service.shutil, "which", lambda *a: "/usr/bin/tesseract")
    calls = []

    def fake_run(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired("tesseract", 10)
        return subprocess.CompletedProcess([], 0, b'Languages in "/models":\neng\n', b"")

    monkeypatch.setattr(service.subprocess, "run", fake_run)
    k1 = service.cache_key("pdf", "tesseract", 300, 10)
    k2 = service.cache_key("pdf", "tesseract", 300, 10)
    assert k1 != k2 and len(calls) == 2
    service._DEFAULT_TESSDATA_CACHE.clear()
