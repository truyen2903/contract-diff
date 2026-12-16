"""OCR cross-check between two scans: decision rules, registration, ink tests and one rendered page pair."""
import shutil
import tempfile
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr_lite import crosscheck as cc
from app.extractors.ocr_lite import visual
from app.extractors.ocr_lite.engines import TesseractEngine

needs_tesseract = pytest.mark.skipif(not TesseractEngine().available(), reason="tesseract with vie not installed")


# ---------------------------------------------------------------- decision rules

@pytest.mark.parametrize("old,new", [
    ("179.539", "179.589"), ("-1.478", "1.478"), ("10%", "15%"), ("$", "€"),
    ("đồng", "dồng"), ("có", "không"), ("1,5", "1.5"), ("thuê", "thuế"),
])
def test_critical_spans(old, new):
    assert cc._critical(old, new)


@pytest.mark.parametrize("old,new", [("gấp", "gắp"), ("tô", "tổ"), ("hồ", "hô"), ("Vùng", "vùng")])
def test_letters_only_changes_are_not_critical(old, new):
    assert not cc._critical(old, new)


def test_orphan_ink_always_keeps_the_change():
    assert not cc.misreading(["giá"] * 3, ["giá"] * 3, orphan=True, critical=False, old_text="giá", new_text="giả")


def test_agreeing_rereads_mark_a_misreading():
    assert cc.misreading(["gấp"] * 3, ["gấp"] * 3, orphan=False, critical=False, old_text="gấp", new_text="gắp")


def test_rereads_that_follow_the_first_readings_keep_the_change():
    # Each side re-reads as its own first reading: the images differ.
    assert not cc.misreading(["thuê"] * 3, ["thuế"] * 3, orphan=False, critical=False,
                             old_text="thuê", new_text="thuế")


def test_numbers_need_unanimous_agreement():
    old, new = ["179.539", "179.539", "179.589"], ["179.539", "179.539", "179.539"]
    assert not cc.misreading(old, new, orphan=False, critical=True, old_text="179.539", new_text="179.589")
    assert cc.misreading(["179.539"] * 3, ["179.539"] * 3, orphan=False, critical=True,
                         old_text="179.539", new_text="179.589")


def test_two_of_three_is_enough_for_letters():
    assert cc.misreading(["tổ", "tổ", "tô"], ["tổ", "tổ", "to"], orphan=False, critical=False,
                         old_text="tô", new_text="tổ")


def test_empty_rereads_never_decide():
    assert not cc.misreading(["", "", ""], ["", "", ""], orphan=False, critical=False, old_text="a", new_text="á")


@pytest.mark.parametrize("text,expected", [
    ("[] D] B] [4l B5]", True), ("¬ ¬¬", True), ("|", True), ("", True),
    ("Nhân công", False), ("179.539", False), ("TỈNH", False), ("không", False),
])
def test_junk(text, expected):
    assert cc.junk(text) is expected


# ---------------------------------------------------------------- registration

def _line(i, words, x0, y0, dx=0.0, dy=0.0, scale=1.0):
    boxes, x = [], x0
    for w in words:
        width = 6 * len(w)
        boxes.append([(x * scale + dx), (y0 * scale + dy), ((x + width) * scale + dx), ((y0 + 10) * scale + dy)])
        x += width + 5
    return {"id": f"l{i}", "text": " ".join(words), "bbox": [boxes[0][0], boxes[0][1], boxes[-1][2], boxes[-1][3]],
            "word_boxes": boxes, "confidence": 90}


def test_register_recovers_shift_and_scale():
    rows = [["Điều", f"khoản{i}", f"mục{i}", "thanh", f"toán{i}"] for i in range(12)]
    old = [_line(i, r, 40 + 3 * i, 60 + 25 * i) for i, r in enumerate(rows)]
    new = [_line(i, r, 40 + 3 * i, 60 + 25 * i, dx=7, dy=-4, scale=1.02) for i, r in enumerate(rows)]
    t = cc.register(old, new)
    assert t is not None
    x, y = cc._apply(t, 200, 300)
    assert abs(x - (200 * 1.02 + 7)) < 1 and abs(y - (300 * 1.02 - 4)) < 1


def test_register_refuses_too_few_anchors():
    old = [_line(0, ["một", "hai"], 40, 60)]
    assert cc.register(old, old) is None


# ---------------------------------------------------------------- ink

def _glyphs(text, size=40, shift=(0, 0)):
    font = ImageFont.truetype("DejaVuSans.ttf", size) if _has_font() else ImageFont.load_default()
    img = Image.new("L", (12 + size * len(text), size * 2), 255)
    ImageDraw.Draw(img).text((6 + shift[0], size // 3 + shift[1]), text, fill=0, font=font)
    return np.asarray(img)


def _has_font():
    try:
        ImageFont.truetype("DejaVuSans.ttf", 10)
        return True
    except OSError:
        return False


def test_orphan_ink_finds_a_lost_minus_sign():
    a, b = _glyphs("-1.478"), _glyphs(" 1.478")
    assert cc.orphan_ink(a, b, 40)


def test_orphan_ink_ignores_a_small_shift():
    a, b = _glyphs("1.478"), _glyphs("1.478", shift=(2, 1))
    assert not cc.orphan_ink(a, b, 40)


def test_same_region_matches_identical_ink_and_rejects_other_text():
    a = _glyphs("[]  B]")
    assert visual.same_region(a, _glyphs("[]  B]", shift=(1, 0)), 40).same
    assert not visual.same_region(a, _glyphs("Hợp đồng"[:6]), 40).same


# ---------------------------------------------------------------- rendered page pair

def _page(words_per_line, noise_seed):
    rng = np.random.default_rng(noise_seed)
    font = ImageFont.truetype("DejaVuSans.ttf", 34) if _has_font() else ImageFont.load_default()
    img = Image.new("L", (1800, 120 + 70 * len(words_per_line)), 255)
    draw = ImageDraw.Draw(img)
    for i, words in enumerate(words_per_line):
        draw.text((80, 60 + 70 * i), " ".join(words), fill=0, font=font)
    arr = np.asarray(img).astype(np.int16) + rng.normal(0, 6, (img.height, img.width)).astype(np.int16)
    return np.clip(arr, 0, 255).astype(np.uint8)


def _ocr_lines(arr):
    """Line dicts in PDF points (72 dpi) from a 300 dpi image, as the OCR runner produces them."""
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        path = f"{tmp}/p.png"
        Image.fromarray(arr).save(path)
        tsv = subprocess.run(["tesseract", path, "-", "-l", "vie", "--psm", "6", "tsv"],
                             capture_output=True, text=True, check=True).stdout
    lines = {}
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        key = (f[2], f[3], f[4])
        x, y, w, h = (int(v) / cc.SCALE for v in f[6:10])
        lines.setdefault(key, []).append((f[11], [x, y, x + w, y + h], float(f[10])))
    out = []
    for i, words in enumerate(lines.values()):
        boxes = [w[1] for w in words]
        out.append({"id": f"p1-l{i}", "text": " ".join(w[0] for w in words),
                    "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                             max(b[2] for b in boxes), max(b[3] for b in boxes)],
                    "word_boxes": boxes, "confidence": sum(w[2] for w in words) / len(words)})
    return out


@needs_tesseract
def test_check_pair_keeps_a_real_amount_change():
    text = [["Điều", "1.", "Giá", "thuê", "hằng", "tháng", "là"], ["số", "tiền", "179.539", "đồng", "chưa", "thuế"],
            ["Bên", "thuê", "thanh", "toán", "trước", "ngày", "10/01/2026"],
            ["Phạt", "chậm", "trả", "0,05%", "mỗi", "ngày", "trên", "số", "tiền"],
            ["Hợp", "đồng", "có", "hiệu", "lực", "kể", "từ", "ngày", "ký"],
            ["Các", "bên", "cam", "kết", "thực", "hiện", "đúng", "điều", "khoản"]]
    changed = [list(line) for line in text]
    changed[1][2] = "179.589"
    a, b = _page(text, 1), _page(changed, 2)
    old_lines, new_lines = _ocr_lines(a), _ocr_lines(b)
    old_page = {"page_number": 1, "lines": old_lines}
    new_page = {"page_number": 1, "lines": new_lines}
    with tempfile.TemporaryDirectory() as tmp:
        old_out, new_out, stats = cc.check_pair(old_page, new_page, a, b, shutil.which("tesseract"), "vie", tmp,
                                                time.monotonic() + 60)
    old_text = " ".join(line["text"] for line in old_out)
    new_text = " ".join(line["text"] for line in new_out)
    assert "179.539" in old_text and "179.589" in new_text


def test_dates_and_numbers_are_never_judged_on_ink_alone():
    assert cc._critical_words("15Jan2026 15Jun2026")
    assert cc.re.search(r"\d\D?\d", "15Jan2026")


def test_copied_lines_get_valid_unique_ids():
    lines = [{"id": "p2-l3"}, {"id": "p2-l3x1"}, {"id": "p2-l4"}]
    assert [l["id"] for l in cc._renumber(lines, 2)] == ["p2-l1", "p2-l2", "p2-l3"]
    kept = [{"id": "p2-l7"}, {"id": "p2-l9"}]
    assert [l["id"] for l in cc._renumber(kept, 2)] == ["p2-l7", "p2-l9"]


# ---------------------------------------------------------------- independent review regressions (PDF API)

_ANCHORS = ["Biên bản xác nhận giao dịch", "Phạm vi áp dụng và trách nhiệm", "Quy trình nghiệm thu theo phụ lục",
            "Nội dung được lập thành hai bản"]


def _review_page(body="", thin_minus=None, table=None):
    font = ImageFont.truetype("DejaVuSans.ttf", 38)
    img = Image.new("L", (1200, 650), 255)
    draw = ImageDraw.Draw(img)
    for k, text in enumerate(_ANCHORS):
        draw.text((67 + 35 * (k % 2), 30 + 75 * k), text, font=font, fill=0)
    draw.text((90, 440), body, font=font, fill=0)
    if thin_minus:
        x = 90 + round(draw.textlength(thin_minus, font=font))
        draw.line((x + 1, 463, x + 16, 463), fill=85, width=1)
    if table is not None:
        cell = ImageFont.truetype("DejaVuSans.ttf", 34)
        for x in (77, 365, 660, 955):
            draw.line((x, 390, x, 570), fill=0, width=2)
        for y in (390, 448, 509, 570):
            draw.line((77, y, 955, y), fill=0, width=2)
        for x, y, text in [(96, 401, "Hạng mục"), (395, 401, "Bên mua"), (690, 401, "Bên bán"),
                           (96, 454, "Chi phí"), (690 if table else 395, 454, "910.650"),
                           (96, 516, "Kỳ hạn"), (395, 516, "03/02/2027")]:
            draw.text((x, y), text, font=cell, fill=0)
    return img


def _compare_images(tmp_path, old_img, new_img):
    from app.services.structured_comparison_service import compare_structured_document

    paths = []
    for side, img in (("old", old_img), ("new", new_img)):
        path = tmp_path / f"{side}.pdf"
        img.convert("RGB").save(path, resolution=300)
        paths.append(path)
    with paths[0].open("rb") as old, paths[1].open("rb") as new:
        return compare_structured_document("old.pdf", old, "new.pdf", new)


@needs_tesseract
@pytest.mark.skipif(not _has_font(), reason="DejaVuSans not installed")
@pytest.mark.parametrize("old,new", [
    (dict(body="Phải trả 710 đ mỗi tháng"), dict(body="Phải trả 710 d mỗi tháng")),
    (dict(body="Ma  424.790 đồng", thin_minus="Ma "), dict(body="Ma  424.790 đồng")),
    (dict(table=False), dict(table=True)),
], ids=["d-bar", "thin-minus", "amount-moves-column"])
def test_cross_check_keeps_real_changes_through_the_pdf_api(tmp_path, monkeypatch, old, new):
    """Whatever the comparison finds without the cross-check, it still finds with it."""
    from experiments.ocr_bench.run_app_pairs import detected_changes

    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path / "cache"))
    found = {}
    for enabled in ("0", "1"):
        monkeypatch.setenv("CONTRACTDIFF_OCR_CROSSCHECK", enabled)
        result = _compare_images(tmp_path, _review_page(**old), _review_page(**new))
        found[enabled] = ([row["category"] for row in result["alignments"]],
                          [(c["removed"], c["added"]) for c in detected_changes(result)],
                          [len(row.get("table_diffs") or []) for row in result["alignments"]])
    assert found["1"] == found["0"]
    if "body" in old:
        assert found["1"][1], "the text change must be reported"


# ---------------------------------------------------------------- review round 2

def test_a_third_reading_never_unifies():
    # Page OCR read xứ / xử; both crops re-read as "xI": that supports neither page reading.
    assert not cc.misreading(["xI", "xI", "XI"], ["xI", "xI", "XI"], orphan=False, critical=False,
                             old_text="xứ", new_text="xử")
    assert not cc.misreading(["K"] * 3, ["K"] * 3, orphan=False, critical=False, old_text="z", new_text="D")


def test_a_missing_vote_keeps_the_change():
    assert not cc.misreading(["", "hàng", "hàng"], ["", "hàng", "hàng"], orphan=False, critical=False,
                             old_text="hàng", new_text="hang")


def test_numbers_need_six_identical_rereads():
    assert not cc.misreading(["110", "110 44", "110"], ["110", "110 44", "110"], orphan=False, critical=True,
                             old_text="110", new_text="111")


@pytest.mark.parametrize("old,new", [("100 VND", "100 USD"), ("5¢", "5฿"), ("không!", "!"), ("without", "with"),
                                     ("-424.790", "424.790"), ("(424.790)", "424.790"), ("710 đ", "710 d")])
def test_meaning_changes_are_never_overruled(old, new):
    assert cc._hard(old, new)


def test_cross_check_skips_documents_with_different_page_counts():
    page = {"page_number": 1, "status": "ok", "lines": [{"id": "p1-l1", "text": "a", "bbox": [0, 0, 1, 1]}]}
    result = cc.run("old.pdf", "new.pdf", {"pages": [page]}, {"pages": [page, dict(page, page_number=2)]},
                    "tesseract", "vie", 10)
    assert result["pages"] == []


def test_single_letter_misreadings_are_not_judged_on_ink():
    # 'z' / 'D' read for ký / kỳ: letters, not stamp or rule noise; only re-reads may decide.
    assert cc.junk("z") and cc.junk("D")
    assert not all(any(not c.isalnum() and not c.isspace() for c in t) for t in ("z", "D"))


# ---------------------------------------------------------------- review round 2 (AGY)

@pytest.mark.parametrize("old,new", [('"thuế"', '"thuê"'), ("“thuế”", "“thuê”"), ("thuế/phí", "thuê/phí"),
                                     ("—424.790", "424.790"), ("≤ 10", "≥ 10"), ("5‰", "5"), ("never", "ever")])
def test_quoted_and_joined_meaning_words_are_hard(old, new):
    assert cc._hard(old, new)


def test_brackets_survive_reread_normalisation():
    assert cc._norm("(424.790)") == "(424.790)"


def test_shifted_never_breaks_on_narrow_crops():
    mask = np.ones((80, 9), dtype=bool)
    assert not visual._shifted(mask, 0, 12).any()
    visual.same_region(np.zeros((80, 9), np.uint8), np.zeros((80, 9), np.uint8), 56)
    visual.same_region(np.full((60, 245), 255, np.uint8), np.full((60, 245), 255, np.uint8), 40)


def test_repeated_values_in_one_cell_keep_an_amount_change():
    old = ["Đợt 1: 500, Đợt 2: 500, Đợt 3: 600"] * 3
    new = ["Đợt 1: 500, Đợt 2: 600, Đợt 3: 600"] * 3
    assert not cc.misreading(old, new, orphan=False, critical=True, old_text="500,", new_text="600,")


def test_table_recovery_keeps_deny_words():
    from app.extractors.ocr_lite import cells
    word = lambda t: {"text": t, "word_confidences": [0.99]}
    for page, cell in (("phạt", "mua"), ("bán", ""), ("tăng", "giảm")):
        assert not cells._grid_agrees({0: [word(page)]}, {0: [{"text": cell}]})


# ---------------------------------------------------------------- ink scale and decidability


def _cell(text, size=34, box=150, shift=(0, 0)):
    """A digit string inside a bordered table cell much taller than the glyphs."""
    font = ImageFont.truetype("DejaVuSans.ttf", size) if _has_font() else ImageFont.load_default()
    img = Image.new("L", (40 + size * len(text), box), 255)
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, img.width - 5, box - 5], outline=0, width=3)
    draw.text((20 + shift[0], box // 2 - size // 2 + shift[1]), text, fill=0, font=font)
    return np.asarray(img)


@pytest.mark.parametrize("old,new", [("64.301", "64.801"), ("3,75%", "3,15%"), ("4.800 €", "4.800 $")])
def test_ink_limits_follow_the_glyphs_not_the_cell(old, new):
    # The cell box is ~4x the glyph height; limits scaled by the box let these changes pass as same ink.
    assert not visual.same_region(_cell(old), _cell(new), 150).same
    assert visual.same_region(_cell(old), _cell(old, shift=(1, 1)), 150).same


@pytest.mark.parametrize("old,new,expected", [
    ("1", "I", True), ("[1] [2] [5]", "[HI] [2l] I5]", False), ("|", "l", True), ("1,5", "1,5/7", False), ("[5] [4]", "I5] [4", False),
    ("88.000", "188.000", False), ("188.000", "ö8.000", False), ("838.000", "188.000", False), ("8.800.000", "18.800.000", False), ("S0", "G0", False), ("50", "S0", False), ("1,5", "1.5", False),
    ("tô", "tổ", False), ("Trân", "Trần", False), ("đo", "do", False), ("xuât, phân", "xuất, phần", False),
    ("2.1", "21", False), ("0,75", "0.75", False), ("64.301", "64.801", False), ("50", "60", False),
])
def test_identical_ink_only_settles_differences_ink_can_see(old, new, expected):
    assert cc._ink_decidable(old, new) is expected


@pytest.mark.parametrize("old,new,differs", [
    ("88.000", "188.000", True), ("4.800", "14.800", True), ("0,015", "10,015", True),
    ("1", "I", False), ("l0", "10", False), ("Điều 1", "Điều l", False),
    ("chi 88.000", "chị 188.000", True), ("chi 88.000", "chị 88.000", False),
    ("i 88.000", "188.000", True), ("ABl24", "AB24", True),
])
def test_digit_content_reads_bars_as_one(old, new, differs):
    from app.extractors.ocr_lite.crosscheck import _digit_content

    assert (_digit_content(old) != _digit_content(new)) is differs


def test_a_letter_before_a_number_cannot_account_for_an_added_digit_in_another_reading():
    assert cc._different_digit_readings("chi88.000", "chị188.000")
    assert not cc._different_digit_readings("ABl24", "AB124")
