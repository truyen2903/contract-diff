"""Generate deterministic local PDF fixtures and their word/cell annotations."""

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import random
import re
import subprocess
from tempfile import TemporaryDirectory
import zlib

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from experiments.ocr.metrics import critical_spans


WIDTH, HEIGHT = 504, 648
DEFAULT_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
DEFAULT_VIE_FONT = Path("/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf")
DIGITAL_FAMILY = "DejaVu Sans"

ENGLISH = (
    "PAYMENT AND PERFORMANCE SCHEDULE",
    "The buyer shall not release the deposit before 01/06/2026.",
    "Retain USD 10,001.08 until the final delivery is accepted.",
    "The service credit is 0.50%; the annual cap is 5.05%.",
    "No payment of $1,001.00 is due without written approval.",
    "Deliver 1001 units, with no more than 101 rejected units.",
    "The supplier must never charge $1,007.80 after 11/06/2026.",
    "The reference values are 0, 1, 7, 8, 11 and 00101.",
)
VIETNAMESE = (
    "PHỤ LỤC THANH TOÁN VÀ BÀN GIAO",
    "Bên mua không thanh toán trước ngày 01/06/2026.",
    "Giữ lại 10.001.080 ₫ đến khi nghiệm thu đợt cuối.",
    "Mức giảm là 0,50%; mức tối đa là 5,05%.",
    "Không chuyển 1.001.000 VND nếu thiếu biên bản.",
    "Giao 1001 sản phẩm và không loại quá 101 sản phẩm.",
    "Bên bán chưa được thu 1.007.800 ₫ sau ngày 11/06/2026.",
    "Cấm sửa các giá trị 0, 1, 7, 8, 11 và 00101.",
)
ENGLISH_TABLE = (
    ("Item", "Due date", "Amount", "Rate"),
    ("Deposit", "01/06/2026", "$1,001.08", "0.50%"),
    ("Retention", "11/06/2026", "$1,007.80", "5.05%"),
    ("Balance", "18/06/2026", "$1,011.01", ""),
)
VIETNAMESE_TABLE = (
    ("Hạng mục", "Hạn thanh toán", "Số tiền", "Tỷ lệ"),
    ("Đặt cọc", "01/06/2026", "1.001.080 ₫", "0,50%"),
    ("Giữ lại", "11/06/2026", "1.007.800 ₫", "5,05%"),
    ("Còn lại", "18/06/2026", "1.011.010 ₫", ""),
)
ADVERSARIAL = (
    "AMENDMENT TO THE PAYMENT SCHEDULE",
    "No charge applies to row O0. Not even $10.01.",
    "Notify the broker on 08/01/2026, never on 08/10/2026.",
    "Rate A is 0.01%; rate B is 0.10%; rate C is 1.00%.",
    "Count 0010 cartons, 0100 labels and 1000 envelopes.",
    "The rate shall not be negative. The adjustment is -1001.",
    "Item I1 is excluded. Item l1 is included without a fee.",
)


@dataclass(frozen=True)
class Scan:
    name: str
    lang: str
    dpi: int = 200
    skew: float = 0
    blur: float = 0
    noise: int = 0
    contrast: tuple = (24, 250)
    quarter_turn: int = 0
    rotation: int = 0
    table: str = ""
    adversarial: bool = False


@dataclass
class Layout:
    words: list = field(default_factory=list)
    cells: list = field(default_factory=list)
    lines: list = field(default_factory=list)

    def add_line(self, text, x, y, size, draw_word):
        if text:
            self.lines.append(text)
        for word in text.split():
            x, box = draw_word(word, x, y, size)
            self.words.append({"text": word, "bbox": box})

    def truth(self, source, name, lang, width, height, rotation, condition):
        return {
            "source": source, "name": name, "language": lang, "condition": condition,
            "width": width, "height": height, "rotation": rotation,
            "text": "\n".join(self.lines), "words": self.words, "cells": self.cells,
            "critical": critical_spans([word["text"] for word in self.words]),
        }


def rotated_box(box, width, height, ccw):
    x0, top, x1, bottom = box
    if ccw % 360 == 90:
        return [top, width - x1, bottom, width - x0]
    if ccw % 360 == 180:
        return [width - x1, height - bottom, width - x0, height - top]
    if ccw % 360 == 270:
        return [height - bottom, x0, height - top, x1]
    return list(box)


def skewed_box(box, degrees):
    angle = math.radians(degrees)
    sine, cosine = math.sin(angle), math.cos(angle)
    pts = []
    for box_x in (box[0], box[2]):
        for box_y in (box[1], box[3]):
            x, y = box_x - WIDTH / 2, box_y - HEIGHT / 2
            pts.append((x * cosine + y * sine + WIDTH / 2,
                        -x * sine + y * cosine + HEIGHT / 2))
    xs, ys = zip(*pts)
    return [min(xs), min(ys), max(xs), max(ys)]


def scan_page(spec, font_path):
    scale = spec.dpi / 72
    ink, paper = spec.contrast
    img = Image.new("L", (round(WIDTH * scale), round(HEIGHT * scale)), paper)
    draw = ImageDraw.Draw(img)
    fonts = {
        size: ImageFont.truetype(str(font_path), round(size * scale),
                                layout_engine=ImageFont.Layout.BASIC)
        for size in (12, 13, 17)
    }

    def draw_word(word, x, y, size):
        font = fonts[size]
        px, py = round(x * scale), round(y * scale)
        bounds = font.getbbox(word, anchor="ls")
        mask = Image.new("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]))
        ImageDraw.Draw(mask).text((-bounds[0], -bounds[1]), word, font=font,
                                 anchor="ls", fill=255)
        coverage = mask.getbbox()
        left, top = px + bounds[0], py + bounds[1]
        img.paste(ink, (left, top, left + mask.width, top + mask.height), mask)
        box = [(coverage[0] + left) / scale, (coverage[1] + top) / scale,
               (coverage[2] + left) / scale, (coverage[3] + top) / scale]
        return x + font.getlength(word + " ") / scale, box

    lines = ADVERSARIAL if spec.adversarial else ENGLISH if spec.lang == "eng" else VIETNAMESE
    layout = Layout()
    for index, text in enumerate(lines):
        layout.add_line(text, 38, 76 + index * 30, 17 if index == 0 else 13, draw_word)
    if spec.table:
        table = ENGLISH_TABLE if spec.lang == "eng" else VIETNAMESE_TABLE
        xs = (38, 151, 278, 404, 466)
        for row, values in enumerate(table):
            top = 351 + row * 40
            for column, text in enumerate(values):
                left, right = xs[column:column + 2]
                box = [left, top, right, top + 40]
                if spec.table == "bordered":
                    draw.rectangle([round(v * scale) for v in box], outline=ink,
                                   width=max(1, round(scale * 0.65)))
                start = len(layout.words)
                layout.add_line(text, left + 7, top + 25, 12, draw_word)
                layout.cells.append({"table": 1, "row": row, "column": column,
                                     "text": text, "bbox": box,
                                     "start": start, "end": len(layout.words)})

    if spec.skew:
        img = img.rotate(spec.skew, resample=Image.Resampling.BICUBIC, fillcolor=paper)
    if spec.blur:
        img = img.filter(ImageFilter.GaussianBlur(spec.blur))
    if spec.noise:
        rng = random.Random(f"contract-diff-ocr-v1/{spec.name}")
        pixels = img.tobytes()
        noise = [rng.randint(-spec.noise, spec.noise) for _ in range(8192)]
        noisy = bytearray(len(pixels))
        for i in range(0, len(pixels), len(noise)):
            rng.shuffle(noise)
            chunk = pixels[i:i + len(noise)]
            noisy[i:i + len(chunk)] = bytes(max(0, min(255, p + n)) for p, n in zip(chunk, noise))
        img = Image.frombytes("L", img.size, bytes(noisy))
    ccw = spec.quarter_turn + spec.rotation
    if ccw:
        img = img.rotate(ccw, expand=True)
    width, height = (HEIGHT, WIDTH) if ccw % 180 else (WIDTH, HEIGHT)
    for item in layout.words + layout.cells:
        box = skewed_box(item["bbox"], spec.skew)
        item["bbox"] = [round(v, 4) for v in rotated_box(box, WIDTH, HEIGHT, ccw)]
        if not (0 <= item["bbox"][0] < item["bbox"][2] <= width
                and 0 <= item["bbox"][1] < item["bbox"][3] <= height):
            raise ValueError(f"Fixture annotation outside {spec.name}: {item}")
    condition = {key: value for key, value in vars(spec).items() if key not in {"name", "lang"}}
    return img, layout.truth("OCR", spec.name, spec.lang, width, height, spec.rotation, condition)


def write_scan_pdf(path, img, gold):
    # An image XObject and a paint operation are the only page content.
    def stream(dictionary, data):
        return dictionary + f" /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"

    width, height, rotation = (gold[key] for key in ("width", "height", "rotation"))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Rotate {rotation} "
         "/Resources << /XObject << /Raster 4 0 R >> >> /Contents 5 0 R >>").encode(),
        stream((f"<< /Type /XObject /Subtype /Image /Width {img.width} /Height {img.height} "
                "/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode").encode(),
               zlib.compress(img.tobytes())),
        stream(b"<<", f"q {width} 0 0 {height} 0 0 cm /Raster Do Q".encode()),
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
               f"startxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(pdf)


def digital_page(path):
    import cairo

    layout = Layout()
    with cairo.PDFSurface(str(path), WIDTH, HEIGHT) as surface:
        for prop in (cairo.PDF_METADATA_CREATE_DATE, cairo.PDF_METADATA_MOD_DATE):
            surface.set_metadata(prop, "2026-01-01T00:00:00Z")
        ctx = cairo.Context(surface)
        ctx.select_font_face(DIGITAL_FAMILY)
        ctx.set_font_options(cairo.FontOptions(hint_metrics=cairo.HINT_METRICS_OFF))

        def draw_word(word, x, y, size):
            ctx.set_font_size(size)
            ctx.move_to(x, y)
            ctx.show_text(word)
            ext = ctx.text_extents(word)
            left, top = x + ext.x_bearing, y + ext.y_bearing
            return x + ctx.text_extents(word + " ").x_advance, [
                round(v, 4) for v in (left, top, left + ext.width, top + ext.height)
            ]

        for index, text in enumerate(ENGLISH):
            layout.add_line(text, 38, 76 + index * 30, 17 if index == 0 else 13, draw_word)
        ctx.show_page()
    return layout.truth("PDF_TEXT", "english-digital", "eng", WIDTH, HEIGHT, 0, {})


SCANS = (
    Scan("english-clean", "eng"),
    Scan("vietnamese-clean", "vie"),
    Scan("english-skew", "eng", skew=4),
    Scan("vietnamese-blur", "vie", blur=1.45),
    Scan("english-low-contrast-noise", "eng", noise=24, contrast=(169, 208)),
    Scan("vietnamese-low-dpi", "vie", dpi=85),
    Scan("english-sideways-raster", "eng", quarter_turn=90),
    Scan("vietnamese-pdf-rotation", "vie", rotation=90),
    Scan("english-bordered-table", "eng", table="bordered"),
    Scan("vietnamese-borderless-table", "vie", table="borderless", skew=-1.3),
    Scan("english-adversarial", "eng", dpi=105, blur=0.7, skew=1.1, adversarial=True),
    Scan("vietnamese-mixed-scan", "vie", dpi=120, noise=13, contrast=(91, 228)),
)


def require_glyphs(font_path, samples):
    charset = subprocess.check_output(["fc-query", "--format=%{charset}", str(font_path)], text=True)
    ranges = [tuple(int(code, 16) for code in entry.split("-")) for entry in charset.split()]
    needed = set("".join(samples)) - {" "}
    missing = sorted(ch for ch in needed if not any(a[0] <= ord(ch) <= a[-1] for a in ranges))
    if missing:
        raise ValueError(f"{font_path} lacks required glyphs: {''.join(missing)}")


def generate(out, font_path=DEFAULT_FONT, vie_font_path=DEFAULT_VIE_FONT):
    require_glyphs(font_path, (*ENGLISH, *ADVERSARIAL, *(cell for row in ENGLISH_TABLE for cell in row)))
    require_glyphs(vie_font_path, (*VIETNAMESE, *(cell for row in VIETNAMESE_TABLE for cell in row)))
    out.mkdir(parents=True, exist_ok=True)
    def emit(name, pages):
        for number, page in enumerate(pages, 1):
            page["page"] = number
        (out / f"{name}.truth.json").write_text(
            json.dumps({"pages": pages}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for spec in SCANS[:-1]:
        img, gold = scan_page(spec, font_path if spec.lang == "eng" else vie_font_path)
        write_scan_pdf(out / f"{spec.name}.pdf", img, gold)
        emit(spec.name, [gold])
    with TemporaryDirectory(dir=out) as work:
        digital, scanned = Path(work) / "digital.pdf", Path(work) / "scanned.pdf"
        digital_gold = digital_page(digital)
        img, scan_gold = scan_page(SCANS[-1], vie_font_path)
        write_scan_pdf(scanned, img, scan_gold)
        mixed = out / "mixed.pdf"
        joined = Path(work) / "joined.pdf"
        subprocess.run(["pdfunite", str(digital), str(scanned), str(joined)], check=True)
        # pdfunite chooses a fresh trailer ID on each run. Rewrite the trailer
        # only, so all cross-reference offsets still point at the same bytes.
        body, marker, trailer = joined.read_bytes().rpartition(b"\ntrailer")
        if marker and not trailer.startswith((b"\r\n", b"\n")):
            raise ValueError("invalid PDF trailer delimiter")
        if not marker:
            raise ValueError("pdfunite output has no classic PDF trailer")
        identifier = hashlib.sha256(body).hexdigest()[:32].encode()
        stable_id = b"/ID [<" + identifier + b"><" + identifier + b">]"
        trailer, replaced = re.subn(rb"/ID \[.*\](?=\s*/Root)", stable_id, trailer,
                                   count=1, flags=re.DOTALL)
        if replaced != 1:
            raise ValueError("pdfunite output has an unexpected PDF trailer")
        mixed.write_bytes(body + marker + trailer)
        emit("mixed", [digital_gold, scan_gold])
    return [(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
            for path in sorted(out.glob("*.pdf"))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("experiments/ocr/fixtures"))
    parser.add_argument("--font", type=Path, default=DEFAULT_FONT)
    parser.add_argument("--vie-font", type=Path, default=DEFAULT_VIE_FONT)
    args = parser.parse_args()
    for name, digest in generate(args.out, args.font, args.vie_font):
        print(f"{digest}  {name}")


if __name__ == "__main__":
    main()
