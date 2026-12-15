"""Offline benchmark probe for Adaptive OCR Stage 1 (v2) across 12 realistic degradation & geometry regimes.

Measures separately:
  - CER, WER
  - Category accuracies: number, money, date, percent, negation, table cells
  - SILENT critical errors (wrong or dropped critical tokens not disclosed by OCR_UNVERIFIED warning / verified=false)
  - Critical Flag Rate (share of critical OCR tokens flagged with verified=false + OCR_UNVERIFIED)
  - Schema issues count (strict OUT.json & verified>=2 distinct configs validation)
  - Coordinate MAE (PDF points) & IoU in unrotated CropBox space
  - CPU, RAM, and wall time

Run via pytest:
  /home/truien/venvs/contractdiff-ocr/bin/python -m pytest -q -s experiments/ocr/probe.py
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import resource
import tempfile
import time
import unicodedata
import zlib

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.extractors.ocr import is_tesseract_available, process_pdf
from app.extractors.ocr.geometry import bbox_iou, rotate_image_cw
from app.extractors.ocr.limits import get_peak_rss_mb
from app.extractors.ocr.render import open_pdfium_document, render_pdfium_page_gray


def _levenshtein(seq_a, seq_b) -> int:
    n, m = len(seq_a), len(seq_b)
    if n == 0:
        return m
    if m == 0:
        return n
    prev = list(range(m + 1))
    cur = [0] * (m + 1)
    for i in range(1, n + 1):
        cur[0] = i
        ai = seq_a[i - 1]
        for j in range(1, m + 1):
            cost = 0 if ai == seq_b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev, cur = cur, prev
    return prev[m]


def compute_cer(ref: str, hyp: str) -> float:
    r = " ".join(unicodedata.normalize("NFC", ref).split())
    h = " ".join(unicodedata.normalize("NFC", hyp).split())
    if not r:
        return 0.0 if not h else 1.0
    return _levenshtein(r, h) / float(len(r))


def compute_wer(ref: str, hyp: str) -> float:
    rw = unicodedata.normalize("NFC", ref).split()
    hw = unicodedata.normalize("NFC", hyp).split()
    if not rw:
        return 0.0 if not hw else 1.0
    return _levenshtein(rw, hw) / float(len(rw))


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


def _gray_to_pdf(gray: np.ndarray, width_pt: float = 595.0, height_pt: float = 842.0, *, rotate: int = 0) -> bytes:
    h_px, w_px = gray.shape[:2]
    comp = zlib.compress(gray.tobytes(), level=6)
    img_obj = (
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(comp)} >>\nstream\n"
    ).encode("ascii") + comp + b"\nendstream"
    cmd = f"q {width_pt:.2f} 0 0 {height_pt:.2f} 0 0 cm /Im1 Do Q".encode("ascii")
    content_obj = f"<< /Length {len(cmd)} >>\nstream\n".encode("ascii") + cmd + b"\nendstream"
    rot_str = f" /Rotate {rotate}" if rotate else ""
    return _assemble_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.0f} {height_pt:.0f}]{rot_str} "
                f"/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
            ).encode("ascii"),
            img_obj,
            content_obj,
        ]
    )


def _load_font(size_px: int = 38):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if os.path.exists(p):
            return ImageFont.truetype(p, size=size_px)
    return ImageFont.load_default()


def validate_doc_schema(doc_dict: dict) -> int:
    """Count schema violations across pages, lines, words, readings, and verified>=2 distinct configs."""
    issues = 0
    if set(doc_dict.keys()) != {"pages", "timing_s", "peak_rss_mb"}:
        issues += 1
    for p in doc_dict.get("pages", []):
        if set(p.keys()) != {"page", "width", "height", "rotation", "source", "text", "lines", "warnings"}:
            issues += 1
        if p["rotation"] not in (0, 90, 180, 270):
            issues += 1
        for ln in p.get("lines", []):
            if set(ln.keys()) != {"text", "bbox", "words"}:
                issues += 1
            for w in ln.get("words", []):
                if set(w.keys()) != {"text", "bbox", "conf", "source", "critical", "verified", "readings"}:
                    issues += 1
                if w["source"] == "PDF_TEXT" and w["conf"] is not None:
                    issues += 1
                if w["source"] == "OCR" and (w["conf"] is None or not (0.0 <= w["conf"] <= 100.0)):
                    issues += 1
                if w["verified"] is True:
                    cfgs = {r["config"] for r in w["readings"] if r.get("config")}
                    txts = {" ".join(r["text"].strip().split()) for r in w["readings"]}
                    if len(w["readings"]) < 2 or len(cfgs) < 2 or len(txts) != 1 or "" in txts:
                        issues += 1
    return issues


def _parse_attributed_warnings(page_dict: dict) -> tuple[set[tuple[int, int]], list[list[float]]]:
    lw_re = re.compile(r"^OCR_UNVERIFIED line=(\d+) word=(\d+)\s+(.+)$")
    bb_re = re.compile(r"^OCR_UNVERIFIED bbox=\[([0-9.\-]+),([0-9.\-]+),([0-9.\-]+),([0-9.\-]+)\]\s+(.+)$")
    lw_set: set[tuple[int, int]] = set()
    bboxes: list[list[float]] = []
    for w_str in page_dict["warnings"]:
        m1 = lw_re.match(w_str)
        if m1:
            lw_set.add((int(m1.group(1)), int(m1.group(2))))
            continue
        m2 = bb_re.match(w_str)
        if m2:
            bboxes.append([float(m2.group(i)) for i in range(1, 5)])
    return lw_set, bboxes


def run_benchmark() -> dict:
    w_pt, h_pt = 595.0, 842.0
    dpi = 300
    w_px = int(round(w_pt * dpi / 72.0))
    h_px = int(round(h_pt * dpi / 72.0))
    font = _load_font(38)

    # Rich Vietnamese + English contract clauses with explicit & dong-sign money, dates, percents, negations, numbers
    prose_lines = [
        "HỢP ĐỒNG CUNG CẤP THIẾT BỊ SỐ 245/2026",
        "Điều 1. Tổng giá trị hợp đồng là 1.850.000.000 VNĐ và phí bảo trì 25.000.000₫.",
        "Điều 2. Thanh toán đợt 1 là $50,000 trước ngày 15/08/2026.",
        "Điều 3. Bên B không được chuyển nhượng và chưa được miễn bảo lãnh 5%.",
        "Điều 4. Phạt chậm bàn giao 0,05% mỗi ngày nhưng không vượt quá 8%.",
        "Điều 5. Thời hạn bảo hành là 24 tháng kể từ ngày 01/09/2026 (Khoản 11).",
    ]
    expected_by_cat = {
        "number": ["245/2026", "1", "2", "3", "4", "5", "24", "11"],
        "money_non_dong": ["1.850.000.000", "$50,000"],
        "money_vnd_code": ["VNĐ"],
        "money_dong_sign": ["25.000.000₫"],
        "date": ["15/08/2026", "01/09/2026"],
        "percent": ["5%", "0,05%", "8%"],
        "negation": ["không", "chưa", "miễn"],
    }

    base_img = Image.new("L", (w_px, h_px), color=255)
    draw = ImageDraw.Draw(base_img)
    gt_word_boxes: list[tuple[str, list[float], bool]] = []
    all_crit_targets = set(sum(expected_by_cat.values(), []))

    y = 180
    for ln in prose_lines:
        x = 140
        for tok in ln.split(" "):
            clean_tok = tok.strip(".,;:()")
            tb = draw.textbbox((x, y), tok, font=font)
            draw.text((x, y), tok, fill=14, font=font)
            pdf_box = [
                tb[0] * (w_pt / w_px),
                tb[1] * (h_pt / h_px),
                tb[2] * (w_pt / w_px),
                tb[3] * (h_pt / h_px),
            ]
            is_crit = clean_tok in all_crit_targets or clean_tok.casefold() in all_crit_targets
            gt_word_boxes.append((clean_tok, pdf_box, is_crit))
            sp = draw.textbbox((x, y), tok + " ", font=font)
            x = sp[2]
        y += 115

    clean_arr = np.array(base_img, dtype=np.uint8)
    ref_text = "\n".join(prose_lines)
    rng = np.random.default_rng(20261206)

    # Build 8 synthetic scan variants covering all failure modes
    sp_arr = clean_arr.copy()
    u = rng.random(sp_arr.shape)
    sp_arr[u < 0.03] = 0
    sp_arr[(u >= 0.03) & (u < 0.06)] = 255

    mat = cv2.getRotationMatrix2D((w_px / 2.0, h_px / 2.0), 5.5, 1.0)
    skew_arr = cv2.warpAffine(clean_arr, mat, (w_px, h_px), flags=cv2.INTER_CUBIC, borderValue=255)

    grad_x = np.linspace(155.0, 235.0, w_px, dtype=np.float32)[None, :]
    grad_y = np.linspace(0.88, 1.04, h_px, dtype=np.float32)[:, None]
    faded_arr = np.clip(grad_x * grad_y - (255.0 - clean_arr.astype(np.float32)) * 0.42, 0, 255).astype(np.uint8)

    grain_arr = np.clip(
        186.0 - (255.0 - clean_arr.astype(np.float32)) * 0.28 + rng.normal(0.0, 13.5, clean_arr.shape),
        0,
        255,
    ).astype(np.uint8)

    # Sideways 90 CW scan (fit onto portrait page)
    land_img = Image.new("L", (h_px, w_px), color=255)
    ldraw = ImageDraw.Draw(land_img)
    ly = 180
    for ln in prose_lines:
        ldraw.text((150, ly), ln, fill=14, font=font)
        ly += 115
    sideways_90_arr = rotate_image_cw(np.array(land_img, dtype=np.uint8), 90)

    # Low-DPI 130-DPI blurry scan
    low_dpi_small = cv2.resize(clean_arr, (int(w_px * 0.42), int(h_px * 0.42)), interpolation=cv2.INTER_AREA)
    low_dpi_arr = cv2.resize(low_dpi_small, (w_px, h_px), interpolation=cv2.INTER_LINEAR)

    # Ruled table scan
    tbl_img = Image.new("L", (w_px, h_px), color=255)
    tdraw = ImageDraw.Draw(tbl_img)
    xs = [150, 360, 1180, 1520, 1900, 2330]
    ys = [200, 310, 420, 530, 640]
    for ry in ys:
        tdraw.line([(xs[0], ry), (xs[-1], ry)], fill=0, width=4)
    for cx in xs:
        tdraw.line([(cx, ys[0]), (cx, ys[-1])], fill=0, width=4)
    tbl_rows = [
        ["STT", "Hạng mục", "ĐVT", "SL", "Thành tiền"],
        ["1", "Máy chủ lưu trữ", "Bộ", "02", "420.000.000"],
        ["2", "Thiết bị tường lửa", "Cái", "04", "180.000.000"],
        ["3", "Dịch vụ triển khai", "Gói", "01", "65.000.000"],
    ]
    for ri, row in enumerate(tbl_rows):
        for ci, cell in enumerate(row):
            tdraw.text((xs[ci] + 22, ys[ri] + 30), cell, fill=12, font=_load_font(34))
    tbl_arr = np.array(tbl_img, dtype=np.uint8)
    tbl_ref_text = "\n".join(" ".join(r) for r in tbl_rows)
    tbl_cells = [c for row in tbl_rows[1:] for c in row]

    # 120-DPI shifted-contrast noisy scan (reproducing Round-2 mixed scan degradation)
    low120 = cv2.resize(clean_arr, (int(w_px * 0.40), int(h_px * 0.40)), interpolation=cv2.INTER_AREA)
    shifted120 = 218.0 - (255.0 - low120.astype(np.float32)) * 0.44 + rng.normal(0.0, 8.5, low120.shape)
    speck120 = rng.random(low120.shape) < 0.05
    shifted120[speck120] = 158.0
    shifted120_arr = np.clip(shifted120, 75, 238).astype(np.uint8)

    cases = [
        ("clean_300dpi", clean_arr, ref_text, 0, gt_word_boxes, False),
        ("salt_pepper_6pct", sp_arr, ref_text, 0, gt_word_boxes, False),
        ("low_contrast_grain", grain_arr, ref_text, 0, gt_word_boxes, False),
        ("shifted_120dpi_noisy", shifted120_arr, ref_text, 0, gt_word_boxes, False),
        ("shadow_faded", faded_arr, ref_text, 0, gt_word_boxes, False),
        ("skewed_5.5deg", skew_arr, ref_text, 0, None, False),
        ("sideways_90deg", sideways_90_arr, ref_text, 0, None, False),
        ("rotated_meta_90", rotate_image_cw(clean_arr, 90), ref_text, 90, gt_word_boxes, False),
        ("low_dpi_130", low_dpi_arr, ref_text, 0, gt_word_boxes, False),
        ("ruled_table", tbl_arr, tbl_ref_text, 0, None, True),
    ]

    cat_keys = (
        "number",
        "money_non_dong",
        "money_vnd_code",
        "money_dong_sign",
        "date",
        "percent",
        "negation",
        "table",
    )
    cat_hits = {k: 0 for k in cat_keys}
    cat_totals = {k: 0 for k in cat_keys}
    overlap_violations = 0
    total_schema_issues = 0
    total_silent_critical_errors = 0
    total_crit_ocr_words = 0
    flagged_crit_ocr_words = 0
    clean_crit_words = 0
    clean_flagged_words = 0

    rows_out = []
    with tempfile.TemporaryDirectory(prefix="ocr_probe2_") as tmpd:
        for name, arr, r_txt, rot_meta, gt_boxes, is_table in cases:
            p_path = os.path.join(tmpd, f"{name}.pdf")
            pw = h_pt if rot_meta in (90, 270) and False else w_pt
            ph = w_pt if rot_meta in (90, 270) and False else h_pt
            # Note: for rotated_meta_90, keep MediaBox [0 0 595 842] /Rotate 90 with upright clean_arr!
            arr_use = clean_arr if name == "rotated_meta_90" else arr
            with open(p_path, "wb") as f:
                f.write(_gray_to_pdf(arr_use, pw, ph, rotate=rot_meta))

            ru0 = resource.getrusage(resource.RUSAGE_SELF)
            ch0 = resource.getrusage(resource.RUSAGE_CHILDREN)
            t0 = time.monotonic()
            doc = process_pdf(p_path)
            wall_s = time.monotonic() - t0
            ru1 = resource.getrusage(resource.RUSAGE_SELF)
            ch1 = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu_s = (
                (ru1.ru_utime - ru0.ru_utime)
                + (ru1.ru_stime - ru0.ru_stime)
                + (ch1.ru_utime - ch0.ru_utime)
                + (ch1.ru_stime - ch0.ru_stime)
            )

            doc_dict = doc.to_dict()
            total_schema_issues += validate_doc_schema(doc_dict)
            pg = doc_dict["pages"][0]
            lw_flagged, bb_flagged = _parse_attributed_warnings(pg)

            # Check global non-overlap word invariant (IoU < 0.30)
            flat_pg_words = [w for ln in pg["lines"] for w in ln["words"]]
            for idx_a in range(len(flat_pg_words)):
                for idx_b in range(idx_a + 1, len(flat_pg_words)):
                    if bbox_iou(flat_pg_words[idx_a]["bbox"], flat_pg_words[idx_b]["bbox"]) >= 0.30:
                        overlap_violations += 1

            cer = compute_cer(r_txt, pg["text"])
            wer = compute_wer(r_txt, pg["text"])

            # Count critical flag rate & check silent critical errors
            case_crit = 0
            case_flagged = 0
            for li, ln in enumerate(pg["lines"], start=1):
                for wi, w in enumerate(ln["words"], start=1):
                    if w["source"] == "OCR" and w["critical"] is not None:
                        case_crit += 1
                        total_crit_ocr_words += 1
                        if not w["verified"]:
                            case_flagged += 1
                            flagged_crit_ocr_words += 1
                            # Verify warning attribution exists!
                            if (li, wi) not in lw_flagged:
                                total_silent_critical_errors += 1
                        if name == "clean_300dpi":
                            clean_crit_words += 1
                            if not w["verified"]:
                                clean_flagged_words += 1

            # Check ground-truth critical accuracies & whether any wrong GT critical token was left verified=True!
            rec_tokens_clean = [
                w["text"].strip(".,;:()")
                for ln in pg["lines"]
                for w in ln["words"]
            ]
            if is_table:
                for cell_val in tbl_cells:
                    cat_totals["table"] += 1
                    if cell_val in pg["text"]:
                        cat_hits["table"] += 1
            else:
                for cat, targets in expected_by_cat.items():
                    for tgt in targets:
                        cat_totals[cat] += 1
                        if cat == "negation":
                            ok = any(t.casefold() == tgt.casefold() for t in rec_tokens_clean)
                        else:
                            ok = tgt in rec_tokens_clean or tgt in pg["text"]
                        if ok:
                            cat_hits[cat] += 1

                # If gt_boxes available, check if any misread GT critical box was marked verified=True without warning!
                if gt_boxes is not None:
                    for g_tok, g_box, g_is_crit in gt_boxes:
                        if not g_is_crit:
                            continue
                        overlapping = [
                            (li, wi, w)
                            for li, ln in enumerate(pg["lines"], start=1)
                            for wi, w in enumerate(ln["words"], start=1)
                            if bbox_iou(g_box, w["bbox"]) >= 0.25
                        ]
                        if not overlapping:
                            covered_by_bbox_warn = any(bbox_iou(g_box, bb) >= 0.15 for bb in bb_flagged)
                            if not covered_by_bbox_warn:
                                total_silent_critical_errors += 1
                        else:
                            exact_ok = any(w["text"].strip(".,;:()") == g_tok for _, _, w in overlapping)
                            if not exact_ok:
                                disclosed = any((not w["verified"]) and ((li, wi) in lw_flagged) for li, wi, w in overlapping)
                                if not disclosed:
                                    total_silent_critical_errors += 1

            coord_mae = None
            coord_iou = None
            if name == "clean_300dpi" and gt_boxes is not None:
                pred_words = [(w["text"].strip(".,;:()"), w["bbox"]) for ln in pg["lines"] for w in ln["words"]]
                errs = []
                ious = []
                for g_tok, g_box, _ in gt_boxes:
                    best = max(
                        (pw for pw in pred_words if pw[0] == g_tok),
                        key=lambda pw: bbox_iou(g_box, pw[1]),
                        default=None,
                    )
                    if best is not None:
                        ious.append(bbox_iou(g_box, best[1]))
                        errs.extend(abs(a - b) for a, b in zip(g_box, best[1]))
                if errs:
                    coord_mae = round(float(np.mean(errs)), 2)
                    coord_iou = round(float(np.mean(ious)), 3)

            rows_out.append(
                {
                    "case": name,
                    "cer_pct": round(cer * 100, 2),
                    "wer_pct": round(wer * 100, 2),
                    "crit_flagged": f"{case_flagged}/{case_crit}",
                    "flag_rate_pct": round(100.0 * case_flagged / max(1, case_crit), 1),
                    "coord_mae_pt": coord_mae,
                    "coord_iou": coord_iou,
                    "wall_s": round(wall_s, 3),
                    "cpu_s": round(cpu_s, 3),
                }
            )

        fixture_pdf = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "contract_old.pdf"
        fixture_info = None
        if fixture_pdf.exists():
            dig_doc = process_pdf(str(fixture_pdf)).to_dict()
            total_schema_issues += validate_doc_schema(dig_doc)
            fdoc = open_pdfium_document(str(fixture_pdf))
            try:
                frp = render_pdfium_page_gray(fdoc, 0, target_dpi=250)
            finally:
                fdoc.close()
            f_scan = os.path.join(tmpd, "fixture_scan.pdf")
            with open(f_scan, "wb") as f:
                f.write(_gray_to_pdf(frp.gray, frp.pdf_width, frp.pdf_height))
            scan_doc = process_pdf(f_scan).to_dict()
            total_schema_issues += validate_doc_schema(scan_doc)
            fixture_info = {
                "digital_timing_s": dig_doc["timing_s"],
                "scan_cer_pct": round(compute_cer(dig_doc["pages"][0]["text"], scan_doc["pages"][0]["text"]) * 100, 2),
                "scan_wer_pct": round(compute_wer(dig_doc["pages"][0]["text"], scan_doc["pages"][0]["text"]) * 100, 2),
                "scan_wall_s": scan_doc["timing_s"],
            }

    cat_acc_pct = {
        k: round(100.0 * cat_hits[k] / max(1, cat_totals[k]), 1)
        for k in cat_totals
    }
    return {
        "rows": rows_out,
        "category_accuracy_pct": cat_acc_pct,
        "mean_cer_pct": round(float(np.mean([r["cer_pct"] for r in rows_out])), 2),
        "mean_wer_pct": round(float(np.mean([r["wer_pct"] for r in rows_out])), 2),
        "overall_flag_rate_pct": round(100.0 * flagged_crit_ocr_words / max(1, total_crit_ocr_words), 1),
        "clean_flag_rate_pct": round(100.0 * clean_flagged_words / max(1, clean_crit_words), 1),
        "silent_critical_errors": total_silent_critical_errors,
        "schema_issues": total_schema_issues,
        "overlap_violations": overlap_violations,
        "fixture": fixture_info,
        "peak_rss_mb": round(get_peak_rss_mb(), 2),
    }


def test_stage1_probe_benchmark():
    if not is_tesseract_available():
        import pytest

        pytest.skip("tesseract binary not available")
    summary = run_benchmark()
    print("\n=== ADAPTIVE OCR OWN BENCHMARK SET (10 SYNTHETIC REGIMES + REPO FIXTURE) ===")
    for row in summary["rows"]:
        print(row)
    print("CATEGORY_ACCURACY_PCT:", summary["category_accuracy_pct"])
    print(
        f"MEAN_CER={summary['mean_cer_pct']}% MEAN_WER={summary['mean_wer_pct']}% "
        f"FLAG_RATE={summary['overall_flag_rate_pct']}% (clean={summary['clean_flag_rate_pct']}%) "
        f"SILENT_CRIT_ERRORS={summary['silent_critical_errors']} SCHEMA_ISSUES={summary['schema_issues']} "
        f"OVERLAP_VIOLATIONS={summary['overlap_violations']} PEAK_RSS_MB={summary['peak_rss_mb']}"
    )
    print("FIXTURE:", summary["fixture"])
    assert summary["schema_issues"] == 0
    assert summary["silent_critical_errors"] == 0
    assert summary["overlap_violations"] == 0


if __name__ == "__main__":
    test_stage1_probe_benchmark()
