"""Synthetic word pairs for calibrating the cross-version ink test (no OCR, no project data).

Each page carries words in a ruled table and in running text. The old and the new PDF differ only
where a pair is marked as changed; both are rasterised the way scans differ (resolution, JPEG
quality, skew, lightness). Run with the bench environment (PyMuPDF).
"""
import argparse, io, json
from pathlib import Path
from random import Random

from PIL import Image, ImageEnhance
import pymupdf as pdf

FONT = Path("/usr/share/fonts/truetype/liberation")
WORDS = ("hợp đồng thuê nhà bên cho thuê bên thuê thanh toán tiền đặt cọc trong thời hạn ngày kể từ "
         "khi ký kết phí dịch vụ được miễn giảm theo quy định của pháp luật hiện hành người lao động "
         "mức lương cơ sở phụ cấp trách nhiệm bồi thường thiệt hại vi phạm nghĩa vụ chấm dứt gia hạn "
         "đơn giá nhân công xây dựng tỉnh huyện xã tổng cộng thành tiền số lượng đơn vị tính hồ sơ "
         "giấy tờ lệ phí cấp đổi gấp tổ chức cá nhân thuế suất lãi suất điều khoản phụ lục").split()
NUMBERS = ("12.500.000", "1,5%", "-92,6", "60", "42.135", "6,25%", "$ 8.250", "2024", "0,75", "15.000")
CHANGES = (
    ("tone", "thuê", "thuế"), ("tone", "lãi", "lại"), ("tone", "cấm", "cầm"), ("tone", "gấp", "gắp"),
    ("tone", "hồ", "hô"), ("tone", "tổ", "tô"), ("mark", "đơn", "dơn"), ("tone", "giảm", "giám"),
    ("digits", "12.500.000", "125.000.000"), ("digits", "60", "90"), ("digits", "42.135", "42.185"),
    ("digits", "2024", "2025"), ("percent", "1,5%", "15%"), ("percent", "6,25%", "6,75%"),
    ("sign", "-92,6", "92,6"), ("sign", "-15.000", "15.000"), ("currency", "$ 8.250", "€ 8.250"),
    ("separator", "0,75", "0.75"), ("separator", "6,25", "6.25"), ("negation", "được", "không được"),
    ("negation", "miễn", "không miễn"), ("digits", "15.000", "16.000"), ("digits", "1,5", "1,6"),
    ("tone", "giá", "giả"),
)
SCANS = {
    "base": (("old", 241, 87, 0.0, 1.0), ("new", 173, 72, 0.0, 1.0)),
    "skew": (("old", 300, 90, 0.0, 1.0), ("new", 200, 75, 0.35, 1.0)),
    "faint": (("old", 220, 85, -0.2, 1.0), ("new", 180, 65, 0.2, 0.55)),
    "low": (("old", 200, 80, 0.0, 1.0), ("new", 150, 60, -0.3, 1.0)),
}


def raster(page, dpi, quality, angle, contrast):
    pix = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast)
        img = ImageEnhance.Brightness(img).enhance(1.25)
    if angle:
        img = img.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, dpi=(dpi, dpi))
    return buf.getvalue()


def build(root: Path, seed: int):
    rng = Random(seed)
    root.mkdir(parents=True, exist_ok=True)
    cases = []
    for profile, scans in SCANS.items():
        for page_no in range(3):
            font = rng.choice(("LiberationSerif-Regular.ttf", "LiberationSans-Regular.ttf",
                               "LiberationSerif-Bold.ttf"))
            size = rng.choice((9, 10, 11, 12))
            items = []
            for _ in range(36):
                if rng.random() < 0.35:
                    kind, a, b = rng.choice(CHANGES)
                    items.append((kind, a, b))
                else:
                    word = rng.choice(WORDS + list(NUMBERS))
                    items.append(("same", word, word))
            docs = {}
            for side in ("old", "new"):
                doc = pdf.open()
                page = doc.new_page(width=595, height=842)
                page.insert_font(fontname="F", fontfile=str(FONT / font))
                boxes = []
                for i, (kind, a, b) in enumerate(items):
                    text = a if side == "old" else b
                    col, row = i % 3, i // 3
                    x, y = 60 + col * 170, 80 + row * 52
                    if page_no == 1:  # ruled table cells
                        page.draw_rect(pdf.Rect(x - 6, y - size - 6, x + 160, y + 12), color=(0, 0, 0),
                                       width=rng.choice((0.4, 1.2, 2.0)))
                    page.insert_text((x, y), text, fontname="F", fontsize=size)
                    width = pdf.get_text_length(text, fontname="helv", fontsize=size)
                    boxes.append([x, y - size, x + max(width, size) * 1.15, y + size * 0.35])
                docs[side] = (doc, boxes)
            name = f"{profile}-{page_no}"
            for side, dpi, quality, angle, contrast in scans:
                doc, _ = docs[side]
                data = raster(doc[0], dpi, quality, angle, contrast)
                out = pdf.open()
                p = out.new_page(width=595, height=842)
                p.insert_image(p.rect, stream=data)
                out.save(root / f"{name}-{side}.pdf", garbage=4, deflate=True)
            old_boxes, new_boxes = docs["old"][1], docs["new"][1]
            cases.append({"id": name, "profile": profile, "size": size, "font": font,
                          "items": [{"kind": k, "old": a, "new": b,
                                     "box": [min(o[0], n[0]), min(o[1], n[1]), max(o[2], n[2]), max(o[3], n[3])]}
                                    for (k, a, b), o, n in zip(items, old_boxes, new_boxes)]})
    (root / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--seed", type=int, default=20261216)
    args = ap.parse_args()
    build(args.root, args.seed)
