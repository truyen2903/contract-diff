"""Generate an independent Vietnamese scanned-document benchmark with disjoint dev and test splits.

Each split uses distinct document templates, fonts, wording, numbers, scan degradation
profiles, and random seeds. Output format matches ``experiments.ocr_bench.run_app_pairs``
and ``experiments.cell_ocr.run.report`` (PDF pairs + ``answer.json`` + ``SHA256SUMS``).
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


EPOCH = "D:19700101000000Z"
RENDER_DPI = 300

FONT_CANDIDATES = {
    "dev_serif": [
        "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    ],
    "dev_sans": [
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ],
    "test_serif": [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/gentium/GentiumAlt-R.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ],
    "test_sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
}


def _resolve_font_path(family: str) -> str:
    for path in FONT_CANDIDATES[family]:
        candidate = Path(path)
        if candidate.exists():
            return str(candidate.resolve())
    raise FileNotFoundError(
        f"No Vietnamese-capable TTF font found for {family} in {FONT_CANDIDATES[family]}"
    )


def validate_disjoint_fonts(splits: tuple[str, ...] = ("dev", "test")) -> None:
    """Verify requested split fonts exist and share zero canonical files with the other split."""
    requested = set(splits)
    resolved: dict[str, set[Path]] = {"dev": set(), "test": set()}
    for split, fams in (("dev", ("dev_serif", "dev_sans")), ("test", ("test_serif", "test_sans"))):
        for fam in fams:
            if split in requested:
                resolved[split].add(Path(_resolve_font_path(fam)).resolve())
            else:
                try:
                    resolved[split].add(Path(_resolve_font_path(fam)).resolve())
                except FileNotFoundError:
                    pass
    overlap = resolved["dev"] & resolved["test"]
    if overlap:
        raise RuntimeError(f"dev and test font families must be strictly disjoint, got overlap: {sorted(map(str, overlap))}")


def _load_font(family: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_resolve_font_path(family), size)


def _degrade(
    image: Image.Image,
    *,
    seed: int,
    target_dpi: int = 240,
    jpeg_quality: int = 80,
    blur: float = 0.0,
    skew: float = 0.0,
    noise_std: float = 0.0,
    contrast_lift: int = 0,
) -> Image.Image:
    """Apply deterministic, realistic scan degradation independently per side."""
    rng = np.random.default_rng(seed)
    img = image.convert("L")
    w0, h0 = img.size
    if target_dpi != RENDER_DPI:
        scale = target_dpi / RENDER_DPI
        img = img.resize((max(1, round(w0 * scale)), max(1, round(h0 * scale))), Image.Resampling.LANCZOS)
        img = img.resize((w0, h0), Image.Resampling.BICUBIC)
    if blur > 0:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur))
    if skew:
        img = img.rotate(skew, resample=Image.Resampling.BICUBIC, fillcolor=255)
    arr = np.asarray(img, dtype=np.float32)
    if contrast_lift:
        arr = np.clip(arr + contrast_lift * (1.0 - arr / 255.0), 0, 255)
    if noise_std > 0:
        arr = np.clip(arr + rng.normal(0.0, noise_std, size=arr.shape), 0, 255)
    img = Image.fromarray(arr.astype(np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=jpeg_quality)
    buf.seek(0)
    return Image.open(buf).convert("L").copy()


def _write_pdf(image: Image.Image, path: Path, dpi: int = RENDER_DPI) -> None:
    image.save(path, "PDF", resolution=dpi, quality=92, creationDate=EPOCH, modDate=EPOCH)


def _draw_table(
    rows: list[list[str]],
    col_widths: list[int],
    *,
    font_family: str,
    font_size: int = 28,
    title_lines: list[str] | None = None,
    page_size: tuple[int, int] = (2480, 3508),
    margin_x: int = 120,
    top_y: int = 140,
    row_height: int = 76,
    rule_gray: int = 35,
    rule_width: int = 3,
    right_gap_rows: dict[int, int] | None = None,
    footer_lines: list[str] | None = None,
) -> tuple[Image.Image, list[list[list[float]]], str]:
    """Render a ruled Vietnamese table at 300 DPI and return (image, cell_boxes_pt, plain_text)."""
    img = Image.new("L", page_size, 255)
    draw = ImageDraw.Draw(img)
    font = _load_font(font_family, font_size)
    title_font = _load_font(font_family, font_size + 4)

    y = top_y
    text_parts: list[str] = []
    for line in title_lines or []:
        draw.text((margin_x, y), line, fill=15, font=title_font)
        text_parts.append(line)
        y += int(font_size * 1.7)
    if title_lines:
        y += 24

    xs = [margin_x]
    for w in col_widths:
        xs.append(xs[-1] + w)
    table_top = y
    ys = [table_top + i * row_height for i in range(len(rows) + 1)]
    right_gap_rows = right_gap_rows or {}

    # Draw horizontal rules (optionally with a slight right-end fade/shortfall to test _band_columns).
    for ri, y_line in enumerate(ys):
        gap = right_gap_rows.get(ri, 0)
        draw.line([(xs[0], y_line), (xs[-1] - gap, y_line)], fill=rule_gray, width=rule_width)
    # Draw vertical rules.
    for x_line in xs:
        draw.line([(x_line, ys[0]), (x_line, ys[-1])], fill=rule_gray, width=rule_width)

    cell_boxes_pt: list[list[list[float]]] = []
    pt_scale = 72.0 / RENDER_DPI
    for ri, row in enumerate(rows):
        row_boxes = []
        row_cells = []
        for ci, cell in enumerate(row):
            x0, x1 = xs[ci], xs[ci + 1]
            y0, y1 = ys[ri], ys[ri + 1]
            row_boxes.append([round(x0 * pt_scale, 2), round(y0 * pt_scale, 2),
                              round(x1 * pt_scale, 2), round(y1 * pt_scale, 2)])
            row_cells.append(cell)
            if not cell:
                continue
            bbox = draw.textbbox((0, 0), cell, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            tx = x0 + max(10, (x1 - x0 - tw) // 2) if tw < (x1 - x0) * 0.55 else x0 + 12
            ty = y0 + max(6, (y1 - y0 - th) // 2) - bbox[1]
            draw.text((tx, ty), cell, fill=15, font=font)
        cell_boxes_pt.append(row_boxes)
        text_parts.append(" ".join(c for c in row_cells if c))

    y_after = ys[-1] + 40
    for line in footer_lines or []:
        draw.text((margin_x, y_after), line, fill=15, font=font)
        text_parts.append(line)
        y_after += int(font_size * 1.65)

    return img, cell_boxes_pt, "\n".join(text_parts)


def _draw_prose(
    paragraphs: list[str],
    *,
    font_family: str,
    font_size: int = 34,
    page_size: tuple[int, int] = (2480, 3508),
    margin_x: int = 180,
    top_y: int = 180,
    line_spacing: float = 1.55,
) -> tuple[Image.Image, str]:
    img = Image.new("L", page_size, 255)
    draw = ImageDraw.Draw(img)
    font = _load_font(font_family, font_size)
    max_w = page_size[0] - 2 * margin_x
    y = top_y
    rendered_lines: list[str] = []
    for para in paragraphs:
        words = para.split()
        cur: list[str] = []
        for word in words:
            trial = " ".join([*cur, word])
            if cur and draw.textbbox((0, 0), trial, font=font)[2] > max_w:
                line = " ".join(cur)
                draw.text((margin_x, y), line, fill=15, font=font)
                rendered_lines.append(line)
                y += int(font_size * line_spacing)
                cur = [word]
            else:
                cur.append(word)
        if cur:
            line = " ".join(cur)
            draw.text((margin_x, y), line, fill=15, font=font)
            rendered_lines.append(line)
            y += int(font_size * line_spacing)
        y += int(font_size * 0.55)
    return img, "\n".join(rendered_lines)


def _apply_cell_edits(rows: list[list[str]], edits: list[tuple[int, int, str, str]]) -> list[list[str]]:
    out = [list(r) for r in rows]
    for r, c, old_v, new_v in edits:
        assert out[r][c] == old_v, f"Expected {old_v!r} at ({r},{c}), got {out[r][c]!r}"
        out[r][c] = new_v
    return out


def _build_dev_cases(out_dir: Path) -> list[dict]:
    cases: list[dict] = []

    # 1 & 2: Dense labor/price table (unchanged control + adversarial edited pair)
    dev_table_rows = [
        ["STT", "Nội dung công việc", "Nhóm", "Bậc thợ", "Hệ số", "Đơn giá vùng I", "Đơn giá vùng II", "Ghi chú"],
        ["[1]", "[2]", "[3]", "[4]", "[5]", "[6]", "[7]", "[8]"],
        ["I", "Nhân công xây dựng phổ thông bậc 1", "I", "1,5/7", "1,12", "157.237", "142.810", "5%"],
        ["II", "Nhân công lắp đặt kết cấu thép bậc 2", "I", "2,0/7", "1,35", "179.539", "163.420", "10%"],
        ["III", "Nhân công hoàn thiện nội thất bậc 3", "II", "3,5/7", "1,68", "214.650", "195.200", "12%"],
        ["1", "Thợ vận hành máy trộn bê tông", "II", "4,0/7", "1,94", "238.900", "217.150", "-42.500"],
        ["2", "Thợ vận hành cần trục tháp chuyên dụng", "III", "4,5/7", "2,18", "265.400", "241.300", "8%"],
        ["3", "Thợ hàn kết cấu áp lực cao bậc 5", "III", "5,0/7", "2,45", "289.750", "263.400", "6%"],
        ["4", "Thợ điện công nghiệp hệ thống tủ phân phối", "III", "5,5/7", "2,71", "312.600", "284.100", "15%"],
        ["5", "Kỹ thuật viên đo đạc trắc địa công trình", "II", "6,0/7", "3,05", "341.200", "310.500", "4%"],
        ["6", "Tổ trưởng thi công phần ngầm và móng cọc", "I", "6,5/7", "3,38", "368.900", "335.000", "9%"],
        ["7", "Giám sát an toàn lao động tại hiện trường", "I", "7,0/7", "3,72", "394.100", "358.200", "3%"],
    ]
    dev_cols = [110, 690, 120, 175, 155, 290, 290, 210]
    dev_titles = [
        "PHỤ LỤC 01: BẢNG ĐƠN GIÁ NHÂN CÔNG XÂY DỰNG NĂM 2026",
        "Đơn vị tính: đồng/ngày công (ban hành kèm hợp đồng khung)",
    ]

    # Case 1: unchanged degraded
    img_o, _, txt_o = _draw_table(dev_table_rows, dev_cols, font_family="dev_serif", title_lines=dev_titles)
    old_d = _degrade(img_o, seed=101, target_dpi=250, jpeg_quality=86, blur=0.35, skew=0.15, noise_std=2.5)
    new_d = _degrade(img_o, seed=102, target_dpi=205, jpeg_quality=64, blur=0.65, skew=-0.25, noise_std=4.5, contrast_lift=14)
    cid = "indep-dev-dense-table-unchanged"
    _write_pdf(old_d, out_dir / f"{cid}-old.pdf")
    _write_pdf(new_d, out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_o}]},
    })

    # Case 2: adversarial cell edits (digit, fraction->decimal, bracket, Roman->1, negative sign, %->‰)
    edits_2 = [
        (3, 5, "179.539", "179.589", "digit_single"),
        (4, 3, "3,5/7", "3,57", "fraction_slash_drop"),
        (1, 1, "[2]", "2I", "bracket_vs_2I"),
        (2, 0, "I", "1", "roman_I_vs_1"),
        (5, 7, "-42.500", "42.500", "negative_sign"),
        (4, 7, "12%", "12‰", "percent_vs_permille"),
    ]
    rows_2_new = _apply_cell_edits(dev_table_rows, [(r, c, o, n) for r, c, o, n, _ in edits_2])
    img_2o, boxes_2, txt_2o = _draw_table(dev_table_rows, dev_cols, font_family="dev_serif", title_lines=dev_titles)
    img_2n, _, txt_2n = _draw_table(rows_2_new, dev_cols, font_family="dev_serif", title_lines=dev_titles)
    cid = "indep-dev-dense-table-edited"
    _write_pdf(_degrade(img_2o, seed=103, target_dpi=250, jpeg_quality=86, blur=0.3, skew=0.12), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_2n, seed=104, target_dpi=215, jpeg_quality=68, blur=0.55, skew=-0.2), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-edited",
        "changes": [{
            "page": 1, "label": lbl, "old": o, "new": n, "row": r, "col": c,
            "row_anchor": dev_table_rows[r][1] if c != 1 else dev_table_rows[r][0],
            "bbox": boxes_2[r][c],
        } for r, c, o, n, lbl in edits_2],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_2o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_2n}]},
    })

    # Case 3: Wide 2-row table with right-end horizontal rule shortfall (tests _band_columns & small-decimal precision)
    rows_3_old = [
        ["1", "Công trình hạ tầng kỹ thuật và giao thông", "0,00336", "0,00182", "0,00101", "0,00068", "0,00038", "0,00025"],
        ["2", "Công trình năng lượng và hóa chất công nghiệp", "0,00664", "0,00359", "0,00200", "0,00133", "0,00074", "0,00050"],
    ]
    edits_3 = [
        (0, 2, "0,00336", "0,00412", "rate_r1_c1"),
        (0, 3, "0,00182", "0,00195", "rate_r1_c2"),
        (0, 5, "0,00068", "0,00075", "rate_r1_c4"),
        (1, 4, "0,00200", "0,00250", "rate_r2_c3"),
    ]
    rows_3_new = _apply_cell_edits(rows_3_old, [(r, c, o, n) for r, c, o, n, _ in edits_3])
    cols_3 = [120, 1080, 290, 290, 290, 290, 290, 290]
    img_3o, boxes_3, txt_3o = _draw_table(
        rows_3_old, cols_3, font_family="dev_serif", font_size=34, page_size=(3160, 420),
        margin_x=80, top_y=60, row_height=135, rule_gray=40, rule_width=4,
    )
    img_3n, _, txt_3n = _draw_table(
        rows_3_new, cols_3, font_family="dev_serif", font_size=34, page_size=(3160, 420),
        margin_x=80, top_y=60, row_height=135, rule_gray=85, rule_width=4,
        right_gap_rows={0: 92, 2: 104},
    )
    cid = "indep-dev-wide-2row-edited"
    _write_pdf(_degrade(img_3o, seed=105, target_dpi=280, jpeg_quality=90, blur=0.2), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_3n, seed=106, target_dpi=250, jpeg_quality=76, blur=0.4, skew=-0.15), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "wide-2row-edited",
        "changes": [{
            "page": 1, "label": lbl, "old": o, "new": n, "row": r, "col": c,
            "row_anchor": rows_3_old[r][1],
            "bbox": boxes_3[r][c],
        } for r, c, o, n, lbl in edits_3],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_3o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_3n}]},
    })

    # Case 4: Tall 24-row slightly tilted land/asset table (unchanged) -> tests _projected_rows tilted support!
    rows_4 = [["STT", "Tên tuyến đường", "Điểm đầu", "Điểm cuối", "Vị trí 1", "Vị trí 2"]]
    streets = [
        ("Đường Nguyễn Trãi", "Ngã tư Sở", "Cầu Trắng", "4.200", "2.100"),
        ("Phố Trần Phú", "Cổng Bắc", "Quảng trường", "3.800", "1.950"),
        ("Đường Lê Duẩn", "Ga trung tâm", "Công viên", "5.100", "2.600"),
        ("Phố Hoàng Diệu", "Đường 30-4", "Đại lộ Hòa Bình", "3.450", "1.720"),
        ("Đường Võ Nguyên Giáp", "Cầu vượt Nam", "Khu công nghiệp", "6.300", "3.150"),
        ("Phố Phan Đình Phùng", "Trường nội trú", "Chợ đầu mối", "2.950", "1.480"),
        ("Đường Lý Thường Kiệt", "UBND phường", "Bến xe mới", "4.750", "2.350"),
        ("Phố Nguyễn Du", "Bệnh viện tỉnh", "Hồ điều hòa", "3.600", "1.800"),
    ]
    for i in range(23):
        st, fr, to, p1, p2 = streets[i % len(streets)]
        rows_4.append([str(i + 1), f"{st} đoạn {i + 1}", f"Tiếp giáp {fr}", f"Tiếp giáp {to}", p1, p2])
    cols_4 = [110, 560, 480, 480, 260, 260]
    img_4, _, txt_4 = _draw_table(
        rows_4, cols_4, font_family="dev_sans", font_size=26, row_height=105,
        title_lines=["BẢNG GIÁ ĐẤT Ở ĐÔ THỊ (Đơn vị: 1.000 đồng/m2)"],
    )
    cid = "indep-dev-tilted-table-unchanged"
    _write_pdf(_degrade(img_4, seed=107, target_dpi=260, jpeg_quality=86, skew=0.35, blur=0.3), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_4, seed=108, target_dpi=210, jpeg_quality=65, skew=-0.45, blur=0.6, contrast_lift=12), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_4}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_4}]},
    })

    # Case 5 & 6: Dense Vietnamese legal prose with heavy diacritics (unchanged + 6 minimal adversarial edits)
    prose_base = [
        "ĐIỀU 4. QUYỀN VÀ NGHĨA VỤ CƠ BẢN CỦA CÁC BÊN TRONG THỰC HIỆN HỢP ĐỒNG",
        "1. Bên nhận thầu có nghĩa vụ tổ chức thi công đúng tiến độ, bảo đảm chất lượng kỹ thuật, an toàn lao động và vệ sinh môi trường theo quy định hiện hành của pháp luật về xây dựng và thương mại.",
        "2. Mọi hành vi chuyển nhượng phần việc chính cho tổ chức khác mà chưa có văn bản chấp thuận trước của chủ đầu tư đều bị cấm. Trong trường hợp khẩn cấp nhằm ngăn chặn thiệt hại thực tế, nhà thầu phải thông báo ngay và lập biên bản xác nhận khối lượng phát sinh.",
        "3. Bên thuê có quyền kiểm tra định kỳ hồ sơ quyết toán, đối chiếu chứng từ bồi thường và yêu cầu khắc phục tối thiểu các sai sót kỹ thuật trong thời hạn 15 ngày kể từ ngày nhận được văn bản thông báo.",
        "4. Hai bên cam kết không được đơn phương chấm dứt hợp đồng trước thời hạn nếu bên kia vẫn thực hiện đầy đủ nghĩa vụ thanh toán. Tổng chi phí quản lý hồ sơ được ấn định là 500.000 đ cho mỗi đợt nghiệm thu và khoản khấu trừ tạm ứng là (15.000) đồng mỗi lần chậm bàn giao.",
        "5. Đẩy mạnh phối hợp kiểm tra nội bộ, chia sẻ đầy đủ hồ sơ kỹ thuật và lưu trữ bằng chứng đối chiếu để giải quyết tranh chấp một cách công bằng, minh bạch và đúng quy định của Nhà nước.",
        "6. Hồ sơ thanh toán chỉ có giá trị khi có đầy đủ chữ ký của đại diện có thẩm quyền, bảng tổng hợp khối lượng thực tế và xác nhận của đơn vị tư vấn giám sát độc lập.",
    ]
    img_5, txt_5 = _draw_prose(prose_base, font_family="dev_serif")
    cid = "indep-dev-prose-diacritics-unchanged"
    _write_pdf(_degrade(img_5, seed=109, target_dpi=280, jpeg_quality=90, blur=0.25), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_5, seed=110, target_dpi=205, jpeg_quality=60, blur=0.7, skew=0.2, noise_std=4.0), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "prose-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_5}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_5}]},
    })

    prose_edited = list(prose_base)
    prose_edited[1] = prose_edited[1].replace("tổ chức", "tô chức", 1)
    prose_edited[2] = prose_edited[2].replace("bị cấm.", "bị câm.", 1)
    prose_edited[3] = prose_edited[3].replace("Bên thuê", "Bên thuế", 1)
    prose_edited[4] = (
        prose_edited[4]
        .replace("không được đơn phương", "được đơn phương", 1)
        .replace("500.000 đ", "500.000 ₫", 1)
        .replace("(15.000)", "15.000", 1)
    )
    img_6n, txt_6n = _draw_prose(prose_edited, font_family="dev_serif")
    cid = "indep-dev-prose-diacritics-edited"
    _write_pdf(_degrade(img_5, seed=111, target_dpi=270, jpeg_quality=88, blur=0.25), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_6n, seed=112, target_dpi=215, jpeg_quality=65, blur=0.55, skew=-0.2), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "prose-edited",
        "changes": [
            {"page": 1, "label": "diacritic_to", "old": "tổ", "new": "tô"},
            {"page": 1, "label": "diacritic_cam", "old": "cấm", "new": "câm"},
            {"page": 1, "label": "diacritic_thue", "old": "thuê", "new": "thuế"},
            {"page": 1, "label": "negation_khong", "old": "không", "new": ""},
            {"page": 1, "label": "currency_d_dong", "old": "đ", "new": "₫"},
            {"page": 1, "label": "accounting_paren", "old": "(15.000)", "new": "15.000"},
        ],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_5}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_6n}]},
    })

    # Case 7: Faint-rule table with sign, deny-word, and currency edits
    rows_7_old = [
        ["Mã mục", "Hạng mục dịch vụ", "Ngày hiệu lực", "Đơn giá", "Điều kiện áp dụng"],
        ["M1", "Tư vấn thẩm định hồ sơ pháp lý", "10/01/2026", "$1.250", "Trừ ngày lễ và tăng ca"],
        ["M2", "Kiểm toán báo cáo tài chính quý", "15/02/2026", "284.710", "Tính lãi suất 30 ngày"],
        ["M3", "Lưu trữ hồ sơ điện tử định kỳ", "01/03/2026", "95.000", "Áp dụng toàn quốc"],
        ["M4", "Đào tạo quy trình kiểm soát nội bộ", "20/03/2026", "140.500", "Cung cấp tài liệu gốc"],
        ["M5", "Hỗ trợ kỹ thuật trực tuyến 24/7", "01/04/2026", "68.200", "Bảo hành 12 tháng"],
    ]
    edits_7 = [
        (1, 2, "10/01/2026", "10/02/2026", "date_month"),
        (1, 3, "$1.250", "€1.250", "currency_usd_eur"),
        (2, 3, "284.710", "-284.710", "sign_minus"),
    ]
    rows_7_new = _apply_cell_edits(rows_7_old, [(r, c, o, n) for r, c, o, n, _ in edits_7])
    rows_7_new[1][4] = "Từ ngày lễ và tầng ca"
    rows_7_new[2][4] = "Tính lại suất 45 ngày"
    cols_7 = [150, 680, 290, 280, 740]
    img_7o, boxes_7, txt_7o = _draw_table(
        rows_7_old, cols_7, font_family="dev_sans", font_size=28, row_height=92,
        rule_gray=178, rule_width=2, title_lines=["BIỂU PHÍ DỊCH VỤ TƯ VẤN KÈM HỢP ĐỒNG"],
    )
    img_7n, _, txt_7n = _draw_table(
        rows_7_new, cols_7, font_family="dev_sans", font_size=28, row_height=92,
        rule_gray=182, rule_width=2, title_lines=["BIỂU PHÍ DỊCH VỤ TƯ VẤN KÈM HỢP ĐỒNG"],
    )
    cid = "indep-dev-faint-table-edited"
    _write_pdf(_degrade(img_7o, seed=113, target_dpi=250, jpeg_quality=85, blur=0.3), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_7n, seed=114, target_dpi=220, jpeg_quality=70, blur=0.5, skew=0.25), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "faint-table-edited",
        "changes": [
            {"page": 1, "label": "date_month", "old": "10/01/2026", "new": "10/02/2026", "row": 1, "col": 2, "row_anchor": "M1", "bbox": boxes_7[1][2]},
            {"page": 1, "label": "currency_usd_eur", "old": "$1.250", "new": "€1.250", "row": 1, "col": 3, "row_anchor": "M1", "bbox": boxes_7[1][3]},
            {"page": 1, "label": "sign_minus", "old": "284.710", "new": "-284.710", "row": 2, "col": 3, "row_anchor": "M2", "bbox": boxes_7[2][3]},
            {"page": 1, "label": "deny_tru_tu", "old": "Trừ", "new": "Từ", "row": 1, "col": 4, "row_anchor": "M1"},
            {"page": 1, "label": "deny_tang_tang", "old": "tăng", "new": "tầng", "row": 1, "col": 4, "row_anchor": "M1"},
            {"page": 1, "label": "deny_lai_lai", "old": "lãi", "new": "lại", "row": 2, "col": 4, "row_anchor": "M2"},
            {"page": 1, "label": "days_30_45", "old": "30", "new": "45", "row": 2, "col": 4, "row_anchor": "M2"},
        ],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_7o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_7n}]},
    })

    # Case 8: Faint-rule unchanged table control
    cid = "indep-dev-faint-table-unchanged"
    _write_pdf(_degrade(img_7o, seed=115, target_dpi=260, jpeg_quality=88, blur=0.25), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_7o, seed=116, target_dpi=205, jpeg_quality=64, blur=0.55, skew=-0.3, noise_std=3.5), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "faint-table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_7o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_7o}]},
    })

    return cases


def _build_test_cases(out_dir: Path) -> list[dict]:
    """Strictly disjoint templates, fonts (test_serif/test_sans), wording, numbers, and seeds."""
    cases: list[dict] = []

    # 1 & 2: Equipment unit-price schedule (unchanged + 6 adversarial edits)
    test_table_rows = [
        ["Mã", "Danh mục thiết bị cơ điện", "Cấp", "Tỷ lệ", "Hệ số", "Giá gốc", "Giá ưu đãi", "Thuế suất"],
        ["[1]", "[2]", "[3]", "[4]", "[5]", "[6]", "[7]", "[8]"],
        ["I", "Máy bơm nước ly tâm trục ngang 15kW", "I", "1,2/5", "1,08", "248.610", "225.400", "7,5%"],
        ["II", "Tủ điều khiển biến tần ba pha tự động", "II", "2,5/7", "1,42", "315.800", "289.100", "10%"],
        ["III", "Máy phát điện dự phòng cách âm 100kVA", "II", "3,2/5", "1,75", "462.350", "418.900", "-18.900"],
        ["IV", "Hệ thống thông gió thu hồi nhiệt trung tâm", "III", "4,5/7", "2,04", "529.700", "482.000", "8%"],
        ["1", "Cảm biến báo khói quang học địa chỉ", "I", "1,5/5", "1,15", "118.450", "106.800", "5%"],
        ["2", "Van giảm áp gang dẻo mặt bích DN100", "II", "2,8/5", "1,56", "174.900", "158.200", "12%"],
        ["3", "Cáp đồng chống cháy bốn lõi bọc giáp", "III", "3,5/5", "1,89", "205.300", "187.500", "9%"],
        ["4", "Đèn chiếu sáng sự cố pin dự phòng 3 giờ", "I", "4,0/5", "2,12", "136.250", "124.000", "6%"],
        ["5", "Bình tích áp màng cao su chịu áp 16 bar", "II", "4,8/5", "2,48", "291.600", "264.800", "11%"],
        ["6", "Bộ lưu điện trực tuyến công suất 20kVA", "III", "5,2/7", "2,85", "384.500", "349.000", "4%"],
        ["7", "Đồng hồ đo lưu lượng nước điện từ DN80", "II", "5,5/7", "3,14", "256.800", "233.400", "7%"],
        ["8", "Khớp nối mềm inox chống rung áp lực cao", "I", "6,0/7", "3,46", "149.700", "136.100", "5%"],
    ]
    test_cols = [110, 710, 115, 165, 150, 285, 285, 220]
    test_titles = [
        "BIỂU GIÁ THIẾT BỊ CƠ ĐIỆN PHỤC VỤ NGHIỆM THU GÓI THẦU SỐ 08",
        "Đơn vị tính: nghìn đồng (chưa bao gồm chi phí vận chuyển ngoài tỉnh)",
    ]

    img_1o, boxes_1, txt_1o = _draw_table(test_table_rows, test_cols, font_family="test_serif", title_lines=test_titles)
    cid = "indep-test-price-table-unchanged"
    _write_pdf(_degrade(img_1o, seed=501, target_dpi=245, jpeg_quality=84, blur=0.35, skew=-0.18, noise_std=3.0), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_1o, seed=502, target_dpi=195, jpeg_quality=60, blur=0.70, skew=0.28, noise_std=5.0, contrast_lift=16), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_1o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_1o}]},
    })

    edits_t2 = [
        (2, 5, "248.610", "248.690", "digit_single"),
        (3, 3, "2,5/7", "2,57", "fraction_slash_drop"),
        (1, 3, "[4]", "[4I", "bracket_corrupt_real"),
        (3, 0, "II", "11", "roman_II_vs_11"),
        (4, 7, "-18.900", "18.900", "negative_sign"),
        (2, 7, "7,5%", "7,5‰", "percent_vs_permille"),
    ]
    rows_t2_new = _apply_cell_edits(test_table_rows, [(r, c, o, n) for r, c, o, n, _ in edits_t2])
    img_t2n, _, txt_t2n = _draw_table(rows_t2_new, test_cols, font_family="test_serif", title_lines=test_titles)
    cid = "indep-test-price-table-edited"
    _write_pdf(_degrade(img_1o, seed=503, target_dpi=255, jpeg_quality=85, blur=0.3, skew=-0.15), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t2n, seed=504, target_dpi=210, jpeg_quality=66, blur=0.55, skew=0.22), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-edited",
        "changes": [{
            "page": 1, "label": lbl, "old": o, "new": n, "row": r, "col": c,
            "row_anchor": test_table_rows[r][1] if c != 1 else test_table_rows[r][0],
            "bbox": boxes_1[r][c],
        } for r, c, o, n, lbl in edits_t2],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_1o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t2n}]},
    })

    # 3: Wide 2-row table with skew and faint right edge shortfall
    rows_t3_old = [
        ["A", "Công trình kho bãi hậu cần và cảng thủy nội địa", "0,00415", "0,00210", "0,00095", "0,00052", "0,00031"],
        ["B", "Công trình xử lý nước thải và nhà máy chế biến", "0,00720", "0,00385", "0,00125", "0,00084", "0,00046"],
    ]
    edits_t3 = [
        (0, 2, "0,00415", "0,00485", "fee_a1"),
        (0, 3, "0,00210", "0,00290", "fee_a2"),
        (0, 4, "0,00095", "0,00059", "fee_a3"),
        (1, 4, "0,00125", "0,00175", "fee_b3"),
    ]
    rows_t3_new = _apply_cell_edits(rows_t3_old, [(r, c, o, n) for r, c, o, n, _ in edits_t3])
    cols_t3 = [120, 1200, 340, 340, 340, 340, 340]
    img_t3o, boxes_t3, txt_t3o = _draw_table(
        rows_t3_old, cols_t3, font_family="test_serif", font_size=34, page_size=(3200, 420),
        margin_x=80, top_y=60, row_height=135, rule_gray=35, rule_width=4,
    )
    img_t3n, _, txt_t3n = _draw_table(
        rows_t3_new, cols_t3, font_family="test_serif", font_size=34, page_size=(3200, 420),
        margin_x=80, top_y=60, row_height=135, rule_gray=90, rule_width=4,
        right_gap_rows={0: 96, 2: 110},
    )
    cid = "indep-test-short-2row-edited"
    _write_pdf(_degrade(img_t3o, seed=505, target_dpi=275, jpeg_quality=88, blur=0.25), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t3n, seed=506, target_dpi=240, jpeg_quality=72, blur=0.45, skew=-0.22), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "wide-2row-edited",
        "changes": [{
            "page": 1, "label": lbl, "old": o, "new": n, "row": r, "col": c,
            "row_anchor": rows_t3_old[r][1],
            "bbox": boxes_t3[r][c],
        } for r, c, o, n, lbl in edits_t3],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t3o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t3n}]},
    })

    # 4: Tall 26-row tilted schedule (unchanged)
    rows_t4 = [["STT", "Khu vực kho vận", "Tuyến kết nối", "Điểm giao nhận", "Cước loại A", "Cước loại B"]]
    routes = [
        ("Cụm cảng Cái Mép", "Quốc lộ 51", "Kho ngoại quan số 1", "7.400", "3.850"),
        ("Khu công nghệ cao", "Xa lộ Hà Nội", "Trung tâm phân phối", "5.900", "2.950"),
        ("Cửa khẩu Hữu Nghị", "Cao tốc Bắc Giang", "Bãi tập kết biên giới", "8.250", "4.120"),
        ("Cảng Đình Vũ", "Đường ven biển", "Kho lạnh thủy sản", "6.150", "3.080"),
        ("Khu kinh tế Chu Lai", "Quốc lộ 1A", "Trạm trung chuyển", "4.850", "2.420"),
        ("Cảng Quy Nhơn", "Đường Tây Sơn", "Kho nông sản xuất khẩu", "5.320", "2.660"),
    ]
    for i in range(25):
        a, b, c_, p1, p2 = routes[i % len(routes)]
        rows_t4.append([str(i + 1), f"{a} lô {i + 1}", b, c_, p1, p2])
    cols_t4 = [105, 530, 440, 560, 260, 260]
    img_t4, _, txt_t4 = _draw_table(
        rows_t4, cols_t4, font_family="test_sans", font_size=24, row_height=98,
        title_lines=["BIỂU CƯỚC VẬN TẢI HÀNG HÓA ĐƯỜNG BỘ (Đơn vị: 1.000 đồng/chuyến)"],
    )
    cid = "indep-test-long-table-unchanged"
    _write_pdf(_degrade(img_t4, seed=507, target_dpi=255, jpeg_quality=84, skew=-0.4, blur=0.35), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t4, seed=508, target_dpi=205, jpeg_quality=62, skew=0.55, blur=0.65, contrast_lift=15), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t4}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t4}]},
    })

    # 5 & 6: Disjoint Vietnamese commercial contract prose (unchanged + 6 adversarial edits)
    prose_t_base = [
        "ĐIỀU 9. PHẠT VI PHẠM, BẢO HÀNH VÀ GIỚI HẠN TRÁCH NHIỆM PHÁP LÝ",
        "1. Nếu bên cung cấp chậm giao thiết bị quá bảy ngày làm việc so với lịch trình đã duyệt, mức phạt vi phạm được tính theo tỷ lệ phần trăm giá trị lô hàng giao chậm và được khấu trừ trực tiếp vào kỳ thanh toán kế tiếp.",
        "2. Bên mua có quyền đề nghị giảm đơn giá dịch vụ khi sản lượng tiêu thụ thực tế vượt ngưỡng cam kết hàng quý. Mọi thỏa thuận điều chỉnh phải được lập thành phụ lục song phương trước khi áp dụng.",
        "3. Trong thời hạn bảo hành mười tám tháng, bên bán có trách nhiệm thay thế miễn phí toàn bộ linh kiện hư hỏng do lỗi chế tạo, không tính thêm chi phí nhân công sửa chữa tại công trường.",
        "4. Hai bên thỏa thuận không chịu trách nhiệm đối với thiệt hại gián tiếp phát sinh từ sự kiện bất khả kháng. Mức bảo lãnh thực hiện hợp đồng tối thiểu là 800.000 VNĐ và khoản giữ lại bảo hành là (24.500) đồng mỗi đơn hàng.",
        "5. Tổ công tác liên ngành sẽ tổng hợp biên bản kiểm định, đánh giá độ tin cậy của từng hạng mục và báo cáo ban lãnh đạo để phê duyệt phương án nghiệm thu cuối cùng.",
        "6. Mọi thông báo chính thức liên quan đến quyền khiếu nại, bổ sung chứng từ hoặc gia hạn tiến độ đều phải được gửi bằng văn bản có đóng dấu hợp lệ của người đại diện theo pháp luật.",
    ]
    img_t5, txt_t5 = _draw_prose(prose_t_base, font_family="test_serif")
    cid = "indep-test-prose-diacritics-unchanged"
    _write_pdf(_degrade(img_t5, seed=509, target_dpi=270, jpeg_quality=88, blur=0.3), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t5, seed=510, target_dpi=200, jpeg_quality=58, blur=0.72, skew=-0.25, noise_std=4.5), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "prose-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t5}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t5}]},
    })

    prose_t_ed = list(prose_t_base)
    prose_t_ed[1] = prose_t_ed[1].replace("mức phạt", "mức phát", 1)
    prose_t_ed[2] = prose_t_ed[2].replace("đề nghị giảm", "đề nghị giam", 1)
    prose_t_ed[3] = prose_t_ed[3].replace("bên bán", "bên bàn", 1)
    prose_t_ed[4] = (
        prose_t_ed[4]
        .replace("không chịu trách nhiệm", "chịu trách nhiệm", 1)
        .replace("800.000 VNĐ", "800.000 USD", 1)
        .replace("(24.500)", "24.500", 1)
    )
    img_t6n, txt_t6n = _draw_prose(prose_t_ed, font_family="test_serif")
    cid = "indep-test-prose-diacritics-edited"
    _write_pdf(_degrade(img_t5, seed=511, target_dpi=265, jpeg_quality=86, blur=0.25), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t6n, seed=512, target_dpi=210, jpeg_quality=64, blur=0.58, skew=0.22), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "prose-edited",
        "changes": [
            {"page": 1, "label": "deny_phat", "old": "phạt", "new": "phát"},
            {"page": 1, "label": "deny_giam", "old": "giảm", "new": "giam"},
            {"page": 1, "label": "deny_ban", "old": "bán", "new": "bàn"},
            {"page": 1, "label": "negation_khong", "old": "không", "new": ""},
            {"page": 1, "label": "currency_vnd_usd", "old": "VNĐ", "new": "USD"},
            {"page": 1, "label": "accounting_paren", "old": "(24.500)", "new": "24.500"},
        ],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t5}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t6n}]},
    })

    # 7: Cell-move + amount + currency schedule
    rows_t7_old = [
        ["Mã", "Khoản mục thanh toán", "Kỳ hạn", "Số tiền", "Tiền tệ"],
        ["K1", "Đặt cọc ký kết hợp đồng", "05/05/2026", "79.199", "USD"],
        ["K2", "Thanh toán đợt nghiệm thu một", "15/06/2026", "145.000", "USD"],
        ["K3", "Thanh toán đợt nghiệm thu hai", "20/07/2026", "0", "USD"],
        ["K4", "Quyết toán bàn giao vận hành", "30/08/2026", "52.400", "EUR"],
        ["K5", "Giải tỏa bảo hành chất lượng", "30/08/2027", "18.750", "EUR"],
    ]
    rows_t7_new = [list(r) for r in rows_t7_old]
    rows_t7_new[1][3] = "79.799"
    rows_t7_new[2][3] = "0"
    rows_t7_new[3][3] = "145.000"
    rows_t7_new[4][4] = "USD"
    cols_t7 = [120, 760, 310, 320, 260]
    img_t7o, boxes_t7, txt_t7o = _draw_table(
        rows_t7_old, cols_t7, font_family="test_sans", font_size=28, row_height=94,
        title_lines=["TIẾN ĐỘ THANH TOÁN HỢP ĐỒNG CUNG CẤP THIẾT BỊ"],
    )
    img_t7n, _, txt_t7n = _draw_table(
        rows_t7_new, cols_t7, font_family="test_sans", font_size=28, row_height=94,
        title_lines=["TIẾN ĐỘ THANH TOÁN HỢP ĐỒNG CUNG CẤP THIẾT BỊ"],
    )
    cid = "indep-test-cell-move-and-edit"
    _write_pdf(_degrade(img_t7o, seed=513, target_dpi=255, jpeg_quality=86, blur=0.3), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t7n, seed=514, target_dpi=215, jpeg_quality=68, blur=0.5, skew=-0.2), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "table-edited",
        "changes": [
            {"page": 1, "label": "amount_79199_79799", "old": "79.199", "new": "79.799", "row": 1, "col": 3, "row_anchor": "K1", "bbox": boxes_t7[1][3]},
            {"page": 1, "label": "moved_from_k2", "old": "145.000", "new": "0", "row": 2, "col": 3, "row_anchor": "K2", "bbox": boxes_t7[2][3]},
            {"page": 1, "label": "moved_to_k3", "old": "0", "new": "145.000", "row": 3, "col": 3, "row_anchor": "K3", "bbox": boxes_t7[3][3]},
            {"page": 1, "label": "currency_eur_usd", "old": "EUR", "new": "USD", "row": 4, "col": 4, "row_anchor": "K4", "bbox": boxes_t7[4][4]},
        ],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t7o}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t7n}]},
    })

    # 8: Faint-rule unchanged table control (different template & font)
    rows_t8 = [
        ["STT", "Hạng mục kiểm định", "Tần suất", "Đơn vị", "Định mức", "Ghi chú"],
        ["1", "Kiểm tra cách điện cáp lực trung thế", "6 tháng", "Lần", "12.500", "Bắt buộc"],
        ["2", "Đo điện trở nối đất hệ thống chống sét", "12 tháng", "Điểm", "4.800", "Trước mùa mưa"],
        ["3", "Thử tải máy phát điện dự phòng", "3 tháng", "Giờ", "8.200", "Ghi nhật ký"],
        ["4", "Hiệu chuẩn áp kế bình chịu áp lực", "12 tháng", "Cái", "3.600", "Có tem kiểm định"],
        ["5", "Bảo dưỡng hệ thống báo cháy tự động", "6 tháng", "Khu vực", "15.400", "Thử đầu báo khói"],
        ["6", "Vệ sinh trạm biến áp phân phối", "12 tháng", "Trạm", "22.000", "Cắt điện an toàn"],
        ["7", "Kiểm định van an toàn đường ống hơi", "12 tháng", "Cái", "5.900", "Theo quy chuẩn"],
        ["8", "Thử kín hệ thống cấp khí nén trung tâm", "6 tháng", "Tuyến", "9.100", "Áp suất thử 1,5 lần"],
    ]
    cols_t8 = [100, 740, 240, 210, 260, 480]
    img_t8, _, txt_t8 = _draw_table(
        rows_t8, cols_t8, font_family="test_sans", font_size=26, row_height=88,
        rule_gray=180, rule_width=2, title_lines=["KẾ HOẠCH BẢO TRÌ ĐỊNH KỲ HỆ THỐNG KỸ THUẬT"],
    )
    cid = "indep-test-faint-grid-unchanged"
    _write_pdf(_degrade(img_t8, seed=515, target_dpi=255, jpeg_quality=85, blur=0.3), out_dir / f"{cid}-old.pdf")
    _write_pdf(_degrade(img_t8, seed=516, target_dpi=200, jpeg_quality=62, blur=0.58, skew=0.32, noise_std=4.0), out_dir / f"{cid}-new.pdf")
    cases.append({
        "id": cid, "category": "faint-table-unchanged", "changes": [],
        "old": {"file": f"{cid}-old.pdf", "pages": [{"text": txt_t8}]},
        "new": {"file": f"{cid}-new.pdf", "pages": [{"text": txt_t8}]},
    })

    return cases


def materialize(split: str, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    families = ("dev_serif", "dev_sans") if split == "dev" else ("test_serif", "test_sans")
    resolved_fonts = {fam: _resolve_font_path(fam) for fam in families}
    cases = _build_dev_cases(out_dir) if split == "dev" else _build_test_cases(out_dir)
    (out_dir / "answer.json").write_text(
        json.dumps(
            {"schema": "scan-quality-bench-v1", "split": split, "fonts": resolved_fonts, "cases": cases},
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    checksums = [
        f"{sha256(path.read_bytes()).hexdigest()}  {path.name}"
        for path in sorted(out_dir.iterdir())
        if path.is_file() and path.name != "SHA256SUMS"
    ]
    (out_dir / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="output root directory (will create dev/ and test/)")
    parser.add_argument("--split", choices=("dev", "test", "both"), default="both")
    args = parser.parse_args()
    splits = ("dev", "test") if args.split == "both" else (args.split,)
    validate_disjoint_fonts(splits)
    for split in splits:
        materialize(split, args.out / split)
        ans = json.loads((args.out / split / "answer.json").read_text(encoding="utf-8"))
        edits = sum(len(c["changes"]) for c in ans["cases"])
        print(f"Materialized {split}: {len(ans['cases'])} pairs, {edits} planted edits -> {args.out / split}")


if __name__ == "__main__":
    main()
