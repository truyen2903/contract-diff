"""Tests for critical token classification, diverse verification, confusable/dong guards, and 1-based warning attribution."""

from __future__ import annotations

import re
import zlib
import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr import is_tesseract_available, process_pdf
from app.extractors.ocr.critical import classify_line_words
from app.extractors.ocr.models import OCRReading, OCRWord
from app.extractors.ocr.tesseract import TSVWord
from app.extractors.ocr.verify import audit_word_verification, evaluate_readings_agreement


REQUIRES_TESSERACT = pytest.mark.skipif(
    not is_tesseract_available(),
    reason="tesseract binary not available",
)


def _words(tokens: list[str]) -> list[OCRWord]:
    out = [
        OCRWord(
            text=t,
            bbox=[float(i * 40), 10.0, float(i * 40 + 30), 22.0],
            conf=94.0,
            source="OCR",
            readings=[OCRReading(text=t, conf=94.0, config="dpi=300,prep=clean,psm=6,lang=vie+eng")],
        )
        for i, t in enumerate(tokens)
    ]
    classify_line_words(out)
    return out


def _assemble_pdf(objects: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        if not body.endswith(b"\n"):
            out.extend(b"\n")
        out.extend(b"endobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _build_scan_pdf(gray: np.ndarray, width_pt: float = 595.0, height_pt: float = 842.0) -> bytes:
    h_px, w_px = gray.shape[:2]
    compressed = zlib.compress(gray.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    ).encode("ascii") + compressed + b"\nendstream"
    cmd = f"q {width_pt:.2f} 0 0 {height_pt:.2f} 0 0 cm /Im1 Do Q".encode("ascii")
    content_obj = f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"\nendstream"
    return _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.0f} {height_pt:.0f}] "
                f"/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
            ).encode("ascii"),
            img_obj,
            content_obj,
        ]
    )


def _load_font(size_px: int = 38):
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size_px)
        except OSError:
            continue
    return ImageFont.load_default()


def _assert_attributed_warnings_and_schema(page_dict: dict) -> set[tuple[int, int]]:
    """Verify strict schema invariants & return set of (1-based L, 1-based W) flagged in OCR_UNVERIFIED warnings."""
    flagged_lw: set[tuple[int, int]] = set()
    lw_re = re.compile(r"^OCR_UNVERIFIED line=(\d+) word=(\d+) (.+)$")
    for w_str in page_dict["warnings"]:
        m = lw_re.match(w_str)
        if m:
            li, wi = int(m.group(1)), int(m.group(2))
            assert 1 <= li <= len(page_dict["lines"]), f"Out-of-bounds line in {w_str}"
            assert 1 <= wi <= len(page_dict["lines"][li - 1]["words"]), f"Out-of-bounds word in {w_str}"
            flagged_lw.add((li, wi))

    for li, ln in enumerate(page_dict["lines"], start=1):
        for wi, w in enumerate(ln["words"], start=1):
            if w["verified"]:
                assert len(w["readings"]) >= 2
                assert len({r["config"] for r in w["readings"]}) >= 2
                assert len({r["text"].strip() for r in w["readings"]}) == 1
            if w["source"] == "OCR" and w["critical"] is not None and not w["verified"]:
                assert (li, wi) in flagged_lw, f"Silent unverified critical word at line={li} word={wi}: {w}"
    return flagged_lw


def test_critical_classification_and_confusable_currency_tone_guards():
    # 1. Money with explicit VNĐ vs ambiguous đ/d vs "Hợp đồng"
    w1 = _words(["Hợp", "đồng", "giá", "1.500.000", "VNĐ", "phụ", "phí", "250.000đ", "cọc", "50.000", "đ", "S10,000"])
    assert w1[0].critical is None
    assert w1[1].critical is None
    assert w1[3].critical == "money" and w1[3].doubt_reason is None
    assert w1[4].critical == "money"
    assert w1[7].critical == "money" and w1[7].doubt_reason == "ambiguous_currency_dong_sign"
    assert w1[9].critical == "money" and w1[9].doubt_reason == "ambiguous_currency_dong_sign"
    assert w1[10].critical == "money" and w1[10].doubt_reason == "ambiguous_currency_dong_sign"
    assert w1[11].critical == "money" and w1[11].doubt_reason == "confusable_currency_dollar_S"

    # 2. Tone-dropped negations ("khong", "chua duoc") & percent read as digits ("896" / "89")
    w2 = _words(["Bên", "B", "khong", "phải", "nộp,", "chua", "được", "miễn", "thuế", "quá", "89"])
    assert w2[2].critical == "negation" and w2[2].doubt_reason == "dropped_vietnamese_tone_on_negation"
    assert w2[5].critical == "negation" and w2[5].doubt_reason == "dropped_vietnamese_tone_on_negation"
    assert w2[7].critical == "negation"
    assert w2[10].critical == "percent" and w2[10].doubt_reason == "suspected_percent_read_as_digits"

    # 3. "11"/"I1" confusable & split-number missing separator ("1 850 000")
    w3 = _words(["Khoản", "I1", "mục", "11", "số", "tiền", "1", "850", "000", "VNĐ"])
    assert w3[1].critical == "number" and w3[1].doubt_reason == "confusable_glyph_1_I_l"
    assert w3[6].critical == "money" and w3[6].doubt_reason == "split_number_possible_dropped_separator"
    assert w3[7].critical == "money" and w3[7].doubt_reason == "split_number_possible_dropped_separator"
    assert w3[8].critical == "money" and w3[8].doubt_reason == "split_number_possible_dropped_separator"


def test_audit_word_verification_rejects_high_conf_confusables_and_dong_letter():
    """Finding 4 & 5: 'I1'/'11' with conf > 92 and '1.500.000đ' must NEVER be verified=True, and raw text stays untouched."""
    w_i1 = OCRWord(
        text="I1",
        bbox=[100.0, 50.0, 106.0, 62.0],
        conf=95.0,
        source="OCR",
        critical="number",
        readings=[
            OCRReading("I1", 95.0, "dpi=300,prep=clean,psm=6,lang=vie+eng"),
            OCRReading("I1", 94.0, "dpi=450,prep=bg_divide,bin=hard_otsu_sauvola,psm=7,lang=vie+eng"),
            OCRReading("I1", 93.0, "dpi=500,prep=bg_divide,bin=sauvola,psm=8,lang=eng"),
        ],
    )
    ok_i1, rsn_i1 = audit_word_verification(w_i1)
    assert ok_i1 is False and "confusable" in (rsn_i1 or "")

    # Narrow sans-serif "11" at conf 93 -> unverified due to 11/I1/II vertical-bar ambiguity
    w_11 = OCRWord(
        text="11",
        bbox=[100.0, 50.0, 105.0, 62.0],
        conf=93.5,
        source="OCR",
        critical="number",
        readings=[
            OCRReading("11", 93.5, "dpi=300,prep=clean,psm=6,lang=vie+eng"),
            OCRReading("11", 94.0, "dpi=450,prep=bg_divide,bin=hard_otsu_sauvola,psm=7,lang=vie+eng"),
            OCRReading("11", 93.0, "dpi=500,prep=bg_divide,bin=sauvola,psm=8,lang=eng"),
        ],
    )
    ok_11, rsn_11 = audit_word_verification(w_11)
    assert ok_11 is False and "confusable_11_I1" in (rsn_11 or "")

    # Dong sign read as letter 'đ' -> raw reading kept, verified=False!
    w_dong = OCRWord(
        text="1.500.000đ",
        bbox=[100.0, 50.0, 175.0, 62.0],
        conf=96.0,
        source="OCR",
        critical="money",
        readings=[
            OCRReading("1.500.000đ", 96.0, "dpi=300,prep=clean,psm=6,lang=vie+eng"),
            OCRReading("1.500.000đ", 95.0, "dpi=450,prep=bg_divide,bin=hard_otsu_sauvola,psm=7,lang=vie+eng"),
            OCRReading("1.500.000đ", 94.0, "dpi=500,prep=bg_divide,bin=sauvola,psm=8,lang=vie"),
        ],
    )
    ok_d, rsn_d = audit_word_verification(w_dong)
    assert ok_d is False and rsn_d == "ambiguous_currency_dong_sign"
    assert w_dong.text == "1.500.000đ"

    assert not evaluate_readings_agreement([OCRReading("500", 99.0, "cfg_a")])


@REQUIRES_TESSERACT
def test_dong_sign_and_disagreement_and_unrecognized_ink_bbox_attribution(tmp_path, monkeypatch):
    """Findings 3, 4, 5: Dong sign U+20AB read as đ is flagged with line=L word=W, and ink smudge gets bbox=[...] warning."""
    w_px, h_px = 2480, 1600
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(42)
    draw.text((180, 200), "Điều 2: Giá trị hợp đồng là 450.000.000 VNĐ và phí 15.000.000₫", fill=10, font=font)
    draw.text((180, 330), "Bên B không phải chịu phạt quá 8,5% trước ngày 15/09/2026", fill=10, font=font)

    img_arr = np.array(canvas, dtype=np.uint8)
    # Draw a faint non-character wavy ink mark near bottom (y=1180..1225, x=220..520, luma=195) that yields zero OCR words!
    pts = np.array([[220 + k * 15, 1200 + int(14 * np.sin(k * 0.9))] for k in range(20)], dtype=np.int32)
    cv2.polylines(img_arr, [pts], isClosed=False, color=190, thickness=4)
    cv2.polylines(img_arr, [pts + np.array([0, 18])], isClosed=False, color=190, thickness=3)

    pdf_path = tmp_path / "dong_and_ink.pdf"
    pdf_path.write_bytes(_build_scan_pdf(img_arr, 595.0, 384.0))

    res = process_pdf(str(pdf_path))
    p_dict = res.to_dict()["pages"][0]
    flagged_lw = _assert_attributed_warnings_and_schema(p_dict)

    # Requirement A: critical OCR tokens are NEVER verified=True; all 3 readings are preserved with located warning!
    words_flat = [(li, wi, w) for li, ln in enumerate(p_dict["lines"], start=1) for wi, w in enumerate(ln["words"], start=1)]
    amt_450 = [item for item in words_flat if item[2]["text"] == "450.000.000"]
    assert len(amt_450) == 1
    assert amt_450[0][2]["verified"] is False, (amt_450[0][2], p_dict["warnings"])
    assert (amt_450[0][0], amt_450[0][1]) in flagged_lw
    assert len({r["config"] for r in amt_450[0][2]["readings"]}) >= 3

    # Meanwhile the 15.000.000₫ token (read by Tesseract with đ/₫) MUST be flagged if read as đ, keeping raw text!
    dong_items = [item for item in words_flat if "15.000.000" in item[2]["text"]]
    assert len(dong_items) == 1
    li_d, wi_d, w_d = dong_items[0]
    if "đ" in w_d["text"].casefold() or "d" in w_d["text"].casefold():
        assert w_d["verified"] is False
        assert (li_d, wi_d) in flagged_lw

    # Check unrecognized scribble ink region at bottom got a bbox warning (or rescued with line/word warning)
    has_ink_warning = any(
        w_str.startswith("OCR_UNVERIFIED bbox=") or "rescued_sparse_ink_region" in w_str
        for w_str in p_dict["warnings"]
    )
    assert has_ink_warning, f"Expected unrecognized ink warning in {p_dict['warnings']}"

    # Simulate verification disagreement on 450.000.000 and verify exact line=L word=W attribution
    from app.extractors.ocr import verify as verify_mod

    orig_run = verify_mod.run_tesseract_tsv

    def _conflicting_run(gray_img, **kwargs):
        out = orig_run(gray_img, **kwargs)
        return [
            TSVWord(
                tw.block_num, tw.par_num, tw.line_num, tw.word_num,
                tw.left, tw.top, tw.width, tw.height, 89.0,
                tw.text.replace("450.000.000", "450.000.800"),
            )
            if "450.000.000" in tw.text
            else tw
            for tw in out
        ]

    monkeypatch.setattr(verify_mod, "run_tesseract_tsv", _conflicting_run)
    res_c = process_pdf(str(pdf_path)).to_dict()["pages"][0]
    flagged_c = _assert_attributed_warnings_and_schema(res_c)
    c_flat = [(li, wi, w) for li, ln in enumerate(res_c["lines"], start=1) for wi, w in enumerate(ln["words"], start=1)]
    c_450 = [it for it in c_flat if it[2]["text"] == "450.000.000"][0]
    assert c_450[2]["verified"] is False
    assert (c_450[0], c_450[1]) in flagged_c
    assert "450.000.800" in [r["text"] for r in c_450[2]["readings"]]


@REQUIRES_TESSERACT
def test_ruled_table_scan_detects_and_verifies_cells(tmp_path):
    w_px, h_px = 2480, 1400
    canvas = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(canvas)
    font = _load_font(38)

    xs = [180, 420, 1180, 1650, 2280]
    ys = [200, 320, 440, 560]
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill=0, width=4)
    for x in xs:
        draw.line([(x, ys[0]), (x, ys[-1])], fill=0, width=4)

    rows = [
        ["STT", "Hang muc", "So luong", "Thanh tien"],
        ["1", "May chu", "02", "120.000.000"],
        ["2", "Tu mang", "05", "-45.000.000"],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, cell_text in enumerate(row):
            draw.text((xs[c_idx] + 28, ys[r_idx] + 34), cell_text, fill=10, font=font)

    pdf_path = tmp_path / "ruled_table_scan.pdf"
    pdf_path.write_bytes(_build_scan_pdf(np.array(canvas, dtype=np.uint8), 595.0, 336.0))

    res = process_pdf(str(pdf_path))
    p_dict = res.to_dict()["pages"][0]
    _assert_attributed_warnings_and_schema(p_dict)
    by_text = {w["text"]: w for ln in p_dict["lines"] for w in ln["words"]}
    sx, sy = 595.0 / w_px, 336.0 / h_px

    def _in_cell(word: dict, col: int, row: int) -> bool:
        cx = 0.5 * (word["bbox"][0] + word["bbox"][2])
        cy = 0.5 * (word["bbox"][1] + word["bbox"][3])
        return xs[col] * sx < cx < xs[col + 1] * sx and ys[row] * sy < cy < ys[row + 1] * sy

    # Values are present WITH their sign and in the right cell (not merely somewhere on the page).
    assert "120.000.000" in by_text and _in_cell(by_text["120.000.000"], 3, 1)
    assert "-45.000.000" in by_text and _in_cell(by_text["-45.000.000"], 3, 2), sorted(by_text)
    assert "02" in by_text and _in_cell(by_text["02"], 2, 1)
    assert "05" in by_text and _in_cell(by_text["05"], 2, 2)
    # Every non-empty cell is represented by a word or a located warning.
    boxes = []
    for w in p_dict["warnings"]:
        m = re.search(r"bbox=\[([\d.]+),([\d.]+),([\d.]+),([\d.]+)\]", w)
        if m:
            boxes.append([float(v) for v in m.groups()])
    all_words = [w for ln in p_dict["lines"] for w in ln["words"]]
    for r_idx in range(3):
        for c_idx in range(4):
            has_word = any(_in_cell(w, c_idx, r_idx) for w in all_words)
            cell_pt = [xs[c_idx] * sx, ys[r_idx] * sy, xs[c_idx + 1] * sx, ys[r_idx + 1] * sy]
            has_warn = any(min(b[2], cell_pt[2]) > max(b[0], cell_pt[0]) and min(b[3], cell_pt[3]) > max(b[1], cell_pt[1]) for b in boxes)
            assert has_word or has_warn, (r_idx, c_idx)
