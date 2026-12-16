"""Sinh trang hợp đồng tổng hợp, ảnh quét và đáp án từ seed cố định."""

import argparse
from dataclasses import asdict, dataclass
from io import BytesIO
import json
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from experiments.ocr.generate import (
    DEFAULT_FONT, DEFAULT_VIE_FONT, HEIGHT, WIDTH, Layout, skewed_box, write_scan_pdf,
)
from experiments.ocr.metrics import critical_spans, critical_value, union

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FONTS = (DEFAULT_FONT, DEFAULT_VIE_FONT, DEFAULT_FONT.with_name("DejaVuSans.ttf"))
LABELS = ("money", "date", "percent", "negation")
SEEDS = {"dev": 81239, "holdout": 622307}
DEV_TEMPLATES = (
    ("PHỤ LỤC BẢO TRÌ THIẾT BỊ",
     "Đơn vị vận hành bàn giao hồ sơ trước ngày {date}.",
     "Phí hiệu chuẩn của đợt đầu là {money}.",
     "Mức khấu trừ cho vật tư lỗi là {percent}.",
     "Bên nhận không được tự ý tháo niêm phong."),
    ("BIÊN BẢN ĐIỀU CHỈNH PHÍ LƯU KHO",
     "Lịch kiểm kê lại được ấn định vào {date}.",
     "Khoản tạm ứng chiếm {percent} giá trị lô hàng.",
     "Phí bốc xếp được ấn định là {money}.",
     "Bên gửi chưa được chuyển quyền lưu giữ."),
    ("THỎA THUẬN VẬN CHUYỂN NỘI ĐỊA",
     "Bên thuê không chịu phí chờ ngoài khung giờ.",
     "Kế toán ghi nhận khoản bảo lãnh {money}.",
     "Tỷ lệ phụ thu ngày nghỉ là {percent}.",
     "Lệnh điều xe có hiệu lực từ {date}."),
    ("ĐIỀU KHOẢN CHUYỂN GIAO HỒ SƠ",
     "Biên nhận điện tử hết hạn vào ngày {date}.",
     "Cấm chuyển giao bản gốc cho đơn vị khác.",
     "Chi phí sao lục được chốt ở mức {money}.",
     "Mức giữ lại để đối soát là {percent}."),
)
HOLDOUT_TEMPLATES = (
    ("PHIẾU XÁC NHẬN NGHIỆM THU ĐỊNH KỲ",
     "Đối chiếu chỉ số đồng hồ vào buổi sáng {date}.",
     "Kinh phí thay bộ lọc còn dư {money}.",
     "Sai lệch cho phép ở đầu đo là {percent}.",
     "Đội thi công chưa được rút cọc bảo đảm."),
    ("PHỤ TRƯƠNG QUYỀN TRUY CẬP KHO SỐ",
     "Cấm tiết lộ mã khóa cho khách thuê lại.",
     "Mức chia sẻ doanh thu đề nghị là {percent}.",
     "Biểu phí mới bắt đầu áp dụng từ {date}.",
     "Giá phục hồi mỗi bản sao là {money}."),
    ("GIẤY CAM KẾT HOÀN TRẢ VẬT TƯ",
     "Chi phí tiêu hủy bao bì là {money}.",
     "Bên xử lý không được gia hạn qua điện thoại.",
     "Tổ giám sát họp lần cuối vào {date}.",
     "Tỷ suất thu hồi tối thiểu đạt {percent}."),
)
CONTINUATIONS = {
    "dev": (
        "Hai bên đối chiếu biên nhận tại địa điểm bàn giao.",
        "Đại diện ký nhận sau khi kiểm tra đầy đủ dấu niêm.",
        "Hồ sơ kèm theo được lưu tại phòng điều phối.",
    ),
    "holdout": (
        "Mọi điều chỉnh phải được ghi vào sổ theo dõi riêng.",
        "Mỗi bên giữ một bản sao có chữ ký xác nhận.",
        "Người giám sát lập danh mục chứng từ đính kèm.",
    ),
}


@dataclass(frozen=True)
class Scan:
    dpi: int
    skew: float = 0
    blur: float = 0
    noise: float = 0
    ink: int = 24
    paper: int = 250
    jpeg: int | None = None


DEV = (
    Scan(300), Scan(200), Scan(150), Scan(150, jpeg=22),
    Scan(200, skew=1), Scan(300, skew=-2), Scan(150, skew=3, jpeg=28),
    Scan(200, noise=16), Scan(300, blur=1.3),
    Scan(200, ink=143, paper=202), Scan(150, -2, .7, 11, 95, 218, 22),
    Scan(300, 2.5, 1.1, 10, 110, 220, 35),
)
HOLDOUT = (
    Scan(300, 0, .6, 0, 60, 225),
    Scan(200, -1.5, .6, 9, 118, 216, 24),
    Scan(150, 2.8, .85, 14, 76, 233, 19),
    Scan(200, 1.75, 1.0, 0, 135, 208),
    Scan(300, -2.7, .9, 20, 147, 221, 27),
)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def placements(lines, table=()):
    for i, line in enumerate(lines):
        yield line, 38, 69 + i * 29, 16 if i == 0 else 12
    for row, cells in enumerate(table):
        for column, line in enumerate(cells):
            yield line, (45, 153, 259, 386)[column], 337 + row * 34, 12


def render(lines, spec, font_path, seed, table=()):
    scale = spec.dpi / 72
    image = Image.new("L", (round(WIDTH * scale), round(HEIGHT * scale)), spec.paper)
    draw = ImageDraw.Draw(image)
    fonts = {size: ImageFont.truetype(str(font_path), round(size * scale),
                                      layout_engine=ImageFont.Layout.BASIC) for size in (12, 16)}
    layout = Layout()
    line_truth = []

    def draw_word(word, x, y, size):
        font = fonts[size]
        px, py = round(x * scale), round(y * scale)
        draw.text((px, py), word, font=font, anchor="ls", fill=spec.ink)
        box = font.getbbox(word, anchor="ls")
        points = [(px + box[0]) / scale, (py + box[1]) / scale,
                  (px + box[2]) / scale, (py + box[3]) / scale]
        if points[2] > WIDTH - 12:
            raise ValueError(f"Dòng vượt lề phải: {word!r} trong {lines[0]!r}")
        return x + font.getlength(word + " ") / scale, points

    for text, x, y, size in placements(lines, table):
        first = len(layout.words)
        layout.add_line(text, x, y, size, draw_word)
        boxes = [word["bbox"] for word in layout.words[first:]]
        line_truth.append({"text": text, "bbox": union(boxes)})

    if table:
        xs = (38, 146, 252, 379, 466)
        for x in xs:
            draw.line((x * scale, 314 * scale, x * scale, (314 + len(table) * 34) * scale),
                      fill=spec.ink, width=max(1, round(scale * .6)))
        for row in range(len(table) + 1):
            y = (314 + row * 34) * scale
            draw.line((xs[0] * scale, y, xs[-1] * scale, y),
                      fill=spec.ink, width=max(1, round(scale * .6)))

    if spec.skew:
        image = image.rotate(spec.skew, resample=Image.Resampling.BICUBIC, fillcolor=spec.paper)
    if spec.blur:
        image = image.filter(ImageFilter.GaussianBlur(spec.blur))
    if spec.noise:
        pixels = np.asarray(image, dtype=np.int16)
        rng = np.random.Generator(np.random.PCG64(seed))
        noise = np.rint(rng.normal(0, spec.noise, size=pixels.shape)).astype(np.int16)
        image = Image.fromarray(np.clip(pixels + noise, 0, 255).astype(np.uint8))
    if spec.jpeg:
        buf = BytesIO()
        image.save(buf, format="JPEG", quality=spec.jpeg)
        buf.seek(0)
        with Image.open(buf) as decoded:
            image = decoded.copy()

    for entry in layout.words + line_truth:
        entry["bbox"] = [round(v, 4) for v in skewed_box(entry["bbox"], spec.skew)]
    words = [entry["text"] for entry in layout.words]
    spans = []
    for span in critical_spans(words):
        if span["kind"] not in LABELS:
            continue
        start, end = span["start"], span["end"]
        if span["kind"] == "negation" and end < len(words) and words[end] in {"được", "chịu"}:
            end += 1
        spans.append({**span, "end": end, "text": critical_value(" ".join(words[start:end])),
                      "bbox": union([entry["bbox"] for entry in layout.words[start:end]])})
    return image, {
        "width": WIDTH, "height": HEIGHT, "rotation": 0, "units": "PDF pt, top-left",
        "font": font_path.name, "condition": asdict(spec), "noise_seed": seed,
        "text": "\n".join(layout.lines), "lines": line_truth, "words": layout.words, "critical": spans,
    }


def values(rng, index):
    money = f"{rng.randrange(1_001_001, 99_999_999):,}".replace(",", ".")
    currency = ("đ", "VND", "₫")[index % 3]
    return {"money": f"{money} {currency}",
            "date": f"{rng.randrange(1, 29):02}/{rng.randrange(1, 13):02}/{rng.randrange(2027, 2030)}",
            "percent": f"{rng.randrange(0, 8)},{rng.randrange(0, 100):02}%"}


def generate(group, root=DATA, seed=None):
    seed = SEEDS[group] if seed is None else seed
    rng = random.Random(seed)
    specs, templates = (DEV, DEV_TEMPLATES) if group == "dev" else (HOLDOUT, HOLDOUT_TEMPLATES)
    folder = root / group
    folder.mkdir(parents=True, exist_ok=True)
    pages = []
    for i, spec in enumerate(specs * 2):
        literals = values(rng, i)
        template = templates[(i + i // len(specs)) % len(templates)]
        lines = [line.format(**literals) for line in template] + list(CONTINUATIONS[group])
        table = ()
        if i in {0, len(specs) + 1}:
            extra = values(rng, i + 1)
            table = (("Hạng mục", "Mốc đối chiếu", "Định mức", "Khấu trừ"),
                     ("Đợt thử", extra["date"], extra["money"], extra["percent"]))
        name = f"{group}-{i + 1:02}"
        image, truth = render(lines, spec, FONTS[i % len(FONTS)], rng.getrandbits(64), table)
        image.save(folder / f"{name}.png", dpi=(spec.dpi, spec.dpi), optimize=True)
        write_scan_pdf(folder / f"{name}.pdf", image, truth)
        pages.append({"id": name, "image": f"{name}.png", "pdf": f"{name}.pdf", **truth})
    write_json(folder / "truth.json", {"group": group, "seed": seed, "pages": pages})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=(*SEEDS, "all"), default="dev")
    parser.add_argument("--seed", type=int, help="Ghi đè seed mặc định khi sinh một nhóm.")
    parser.add_argument("--root", type=Path, default=DATA)
    args = parser.parse_args()
    if args.group == "all" and args.seed is not None:
        parser.error("--seed yêu cầu chọn một nhóm")
    for group in SEEDS if args.group == "all" else (args.group,):
        generate(group, args.root, args.seed)


if __name__ == "__main__":
    main()
