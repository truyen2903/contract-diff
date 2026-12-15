"""Number safety of the CURRENT OCR flow (ocr_lite inside /structured/pdf).

Replaces, for the current flow, the two tests that commit a276c56 removed from tests/test_number_safety.py
together with OCR First-Class Lite (``app.services.scan_ocr_review``):

- ``test_review_critical_spans_bare_numbers_negation_tables_and_unicode``: critical values (bare numbers,
  money, percent, dates, negation) in OCR text are recognised, and a person's correction cannot erase the
  trace that the text came from OCR.
- ``test_review_critical_spans_coalesce_beyond_4096_cap``: oversized input with thousands of numbers stays
  bounded.

The current flow has no critical-span list; its equivalent is ``service.CRITICAL`` (via ``review_flags``:
a critical token read with confidence < CRITICAL_CONF flags the line), ``corrected``/``ocr_text`` on
corrected lines, ``ocr_review`` reasons and the correction limits.
"""

import io
import json
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.extractors.ocr_lite import service
from app.main import app

URL = "/api/v1/comparisons/structured/pdf"
WIDTH, HEIGHT = 300, 200  # PDF points of the synthetic image-only page


def line(text, conf=0.97, shaky=None, shaky_conf=0.85):
    """An OCR line whose words all read at ``conf`` except word index ``shaky``."""
    words = text.split()
    confidences = [shaky_conf if i == shaky else conf for i in range(len(words))]
    return {"text": text, "confidence": min(confidences), "word_confidences": confidences}


# --- 1. Critical values in OCR text -------------------------------------------------------------------

CRITICAL_WORDS = [
    "42", "(500)", "0", "1.500.000", "VNĐ", "VND", "250.000đ", "10%", "01/02/2025", "2026", "15",
    "không", "chưa", "chẳng", "cấm", "trừ", "đồng", "ngày", "tháng", "năm", "USD",
]


@pytest.mark.parametrize("word", CRITICAL_WORDS)
def test_critical_token_read_unsurely_flags_the_line(word):
    text = f"Mục kê {word} theo bảng"
    index = text.split().index(word)
    assert service.CRITICAL.search(word)
    assert service.review_flags(line(text, shaky=index))  # 0.85 < CRITICAL_CONF 0.90
    assert not service.review_flags(line(text))           # read surely: no flag


@pytest.mark.parametrize("word", ["miễn", "not", "without", "void"])
def test_negation_words_require_review(word):
    text = f"Bên B {word} trách nhiệm"
    assert service.review_flags(line(text, shaky=2))


def test_plain_word_read_unsurely_does_not_flag_but_low_line_does():
    assert not service.review_flags(line("Bên B cung cấp thông tin", shaky=2))
    assert service.review_flags(line("Bên B cung cấp thông tin", shaky=2, shaky_conf=0.5))


def test_tab_table_and_unicode_lines_are_handled():
    # Tabs (OCR of table rows) and astral characters must not shift words against their confidences.
    text = "😀 Item\t1.500.000 VNĐ\t10%\t01/02/2025"
    words = text.split()
    assert words[2] == "1.500.000"
    assert service.review_flags(line(text, shaky=2))
    assert not service.review_flags(line(text, shaky=0))


def test_word_confidence_mismatch_falls_back_to_line_confidence_for_critical_text():
    assert service.review_flags({"text": "Giá 500.000 VNĐ", "confidence": 0.85, "word_confidences": [0.9]})
    assert not service.review_flags({"text": "Giá trị", "confidence": 0.85, "word_confidences": [0.9]})


# --- 2. Number edits are never "probably an OCR misreading" ---------------------------------------------

@pytest.mark.parametrize("removed,added", [
    ("12.500.000 đồng", "125.000.000 đồng"), ("12.500.000", "125.000.000"), ("60 ngày", "90 ngày"),
    ("01/02/2025", "01/02/2026"), ("10%", "11%"), ("(500)", "(600)"), ("42", "24"),
    ("không được", "được"), ("không", ""),
])
def test_number_and_negation_edits_are_not_ocr_variants(removed, added):
    assert service.looks_like_misreading(removed, added) is False


@pytest.mark.parametrize("removed,added", [("1,5%", "15%"), ("1.500", "1500 "), ("10%", "1,0%")])
def test_moved_decimal_separator_is_a_real_edit(removed, added):
    assert service.looks_like_misreading(removed, added) is False


# --- 3. Corrections keep the OCR trace -------------------------------------------------------------------

def _ocr_page(lines, page=1):
    return {"page_number": page, "status": "ok", "engine": "fake", "mean_confidence": 0.95,
            "width": WIDTH, "height": HEIGHT,
            "lines": [{"id": f"p{page}-l{i + 1}", "bbox": [10, 20 + 30 * i, 280, 40 + 30 * i], **entry}
                      for i, entry in enumerate(lines)]}


def test_correction_that_removes_every_value_keeps_the_original_reading():
    ocr = {"pages": [_ocr_page([line("Giá 500.000 VNĐ", shaky=1)])]}
    before = service.public_ocr_pages(ocr, {})[0]["lines"][0]
    assert before["needs_review"] and not before["corrected"]
    after = service.public_ocr_pages(ocr, {"p1-l1": "Không còn số liệu"})[0]["lines"][0]
    assert after["corrected"] and after["text"] == "Không còn số liệu"
    assert after["ocr_text"] == "Giá 500.000 VNĐ"  # the OCR reading is never lost


def _image_pdf(pages=1) -> bytes:
    images = [Image.new("L", (WIDTH, HEIGHT), 255) for _ in range(pages)]
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=72)
    return out.getvalue()


@pytest.fixture
def fake_ocr(monkeypatch, tmp_path):
    """OCR without Tesseract: each side's text lines come from ``readings[side]``."""
    from app.services import structured_comparison_service as scs

    readings = {}

    def fake(path):
        side = "old" if path.endswith("old.pdf") else "new"
        return {"page_count": 1, "pages": [_ocr_page(readings[side])], "cached": False}

    monkeypatch.setenv("CONTRACTDIFF_OCR", "1")
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(scs, "ocr_pdf", fake)
    return readings


def _post(client, corrections=None):
    files = {side + "_file": (side + ".pdf", _image_pdf(), "application/pdf") for side in ("old", "new")}
    data = {"ocr_corrections": json.dumps(corrections, ensure_ascii=False)} if corrections else None
    resp = client.post(URL, files=files, data=data)
    assert resp.status_code == 200, resp.text
    return resp.json()


BODY = ["ĐIỀU 1. GIÁ THUÊ", "Giá thuê mỗi tháng là {} đồng.", "Bên B thanh toán trước ngày 05."]


def _changed_text(body):
    nodes = {side: {n["node_id"]: n for n in body[side + "_document"]["nodes"]} for side in ("old", "new")}
    out = []
    for index, row in enumerate(body["alignments"]):
        old, new = nodes["old"].get(row.get("old_node_id")), nodes["new"].get(row.get("new_node_id"))
        for change_index, change in enumerate(row.get("word_changes") or []):
            o, n = change.get("old_span"), change.get("new_span")
            out.append((index, change_index, old["own_text"][o["start"]:o["end"]] if o and old else "",
                        new["own_text"][n["start"]:n["end"]] if n and new else ""))
    return out


def test_money_change_on_ocr_lines_stays_visible_and_is_not_called_a_misreading(fake_ocr):
    fake_ocr["old"] = [line(t.format("12.500.000")) for t in BODY]
    fake_ocr["new"] = [line(t.format("125.000.000")) for t in BODY]
    with TestClient(app) as client:
        body = _post(client)
    changes = _changed_text(body)
    hit = [c for c in changes if "12.500.000" in c[2] and "125.000.000" in c[3]]
    assert hit, changes
    reasons = {(r["row"], r["change"]): r["reason"] for r in body.get("ocr_review", [])}
    assert all(reasons.get(c[:2]) != "ocr_variant" for c in hit)
    assert body["needs_review"] and any(w.startswith("OCR_PAGES:") for w in body["warnings"])


def test_correction_removing_a_value_is_compared_and_keeps_the_result_under_review(fake_ocr):
    fake_ocr["old"] = [line(t.format("12.500.000")) for t in BODY]
    fake_ocr["new"] = [line(t.format("12.500.000")) for t in BODY]
    with TestClient(app) as client:
        assert not _changed_text(_post(client))
        body = _post(client, {"new": {"p1-l2": "Giá thuê mỗi tháng là đồng."}})
    assert any("12.500.000" in removed for _, _, removed, _ in _changed_text(body))
    fixed = body["new_document"]["ocr_pages"][0]["lines"][1]
    assert fixed["corrected"] and fixed["ocr_text"] == BODY[1].format("12.500.000")
    # Every line corrected or not, the result still says it rests on OCR.
    # Sided ("OCR_PAGES:new=1") or combined ("OCR_PAGES:old=1;new=1", CONTRACT §2) top-level code.
    assert body["needs_review"] and any(w.startswith("OCR_PAGES:") and "new=1" in w for w in body["warnings"])


# --- 4. Bounded input with thousands of numbers ----------------------------------------------------------

def test_correction_limits_reject_oversized_input():
    many_numbers = " ".join("1" for _ in range(4_500))  # 8,999 chars, 4,500 critical tokens
    with pytest.raises(ValueError):
        service.parse_corrections(json.dumps({"new": {"p1-l1": many_numbers}}))
    ok = " ".join("1" for _ in range(2_000))  # 3,999 chars: within MAX_CORRECTION_CHARS
    assert service.parse_corrections(json.dumps({"new": {"p1-l1": ok}}))["new"]["p1-l1"] == ok
    too_many = {"old": {f"p1-l{i}": "1" for i in range(1, service.MAX_CORRECTIONS + 2)}}
    with pytest.raises(ValueError):
        service.parse_corrections(json.dumps(too_many))


def test_oversized_correction_is_a_400_not_a_crash(fake_ocr):
    fake_ocr["old"] = fake_ocr["new"] = [line("Giá 1 đồng")]
    with TestClient(app) as client:
        files = {side + "_file": (side + ".pdf", _image_pdf(), "application/pdf") for side in ("old", "new")}
        resp = client.post(URL, files=files,
                           data={"ocr_corrections": json.dumps({"new": {"p1-l1": "1 " * 4_500}})})
    assert resp.status_code == 400 and resp.json()["error_code"] == "INVALID_OCR_CORRECTIONS"


def test_review_and_variant_checks_stay_linear_on_number_heavy_lines():
    text = " ".join(str(i % 10) for i in range(20_000))
    started = time.perf_counter()
    assert service.review_flags(line(text, shaky=7))
    assert service.looks_like_misreading(text, text + " 1") is False
    assert time.perf_counter() - started < 2.0


# --- 5. Code-point offsets with non-BMP and NFD OCR text (replaces test_text_mapping's removed OCR test) ----

def test_number_spans_on_ocr_lines_with_astral_and_nfd_text(fake_ocr):
    import unicodedata

    nfd = lambda text: unicodedata.normalize("NFD", text)
    fake_ocr["old"] = [line("ĐIỀU 1. PHÍ"), line(nfd("Phí 😀 là 100 đồng, không được miễn.")),
                       line("𠀀 mã số 42 ghi trên phiếu")]
    fake_ocr["new"] = [line("ĐIỀU 1. PHÍ"), line(nfd("Phí 😀 là 200 đồng, không được miễn.")),
                       line("𠀀 mã số 43 ghi trên phiếu")]
    with TestClient(app) as client:
        body = _post(client)
    pairs = {(removed.strip(" ,."), added.strip(" ,.")) for _, _, removed, added in _changed_text(body)}
    assert ("100", "200") in pairs and ("42", "43") in pairs, pairs
    page_text = [l["text"] for l in body["old_document"]["ocr_pages"][0]["lines"]]
    assert all(unicodedata.is_normalized("NFC", text) for text in page_text)


@pytest.mark.parametrize("old,new", [
    ("15Jan2026", "15Jun2026"), ("Jan15", "Jun15"),
    ("Jan", "Jun"), ("May 2026", "Mar 2026"), ("neither", "either"),
    ("none", "one"), ("nor", "or"), ("isn't", "is"), ("cannot", "can"),
    ("—₫500", "₫500"), ("—$500", "$500"), ("10—", "10"), ("‒80", "80"),
    ("₱500", "500"), ("₿ 500", "500"), ("— 10.000", "10.000"), ("＄20", "20"),
    ("-10.000", "10.000"), ("−50", "+50"), ("(500)", "500"), ("20₫", "20$"),
    ("25 €", "25 £"), ("50%", "50‰"), ("10/12/2026", "10/11/2026"),
    ("miễn", "miến"), ("without", "with"), ("not", "now"), ("void", "valid"),
])
def test_critical_edits_preserved_through_pdf_api(fake_ocr, old, new):
    from app.extractors.ocr_lite.critical import critical_tokens

    assert critical_tokens(old) != critical_tokens(new)
    assert not service.looks_like_misreading(old, new, uncertain=True)
    for side, value in (("old", old), ("new", new)):
        fake_ocr[side] = [line(t.format(value)) for t in BODY]
    with TestClient(app) as client:
        result = _post(client)
    assert _changed_text(result)
    assert result["ocr_review"]
    assert all(change["reason"] != "ocr_variant" for change in result["ocr_review"])
