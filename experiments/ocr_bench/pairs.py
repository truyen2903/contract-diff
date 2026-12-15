"""Sinh các cặp PDF so sánh và đáp án có tọa độ thay đổi theo trang."""

import argparse
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pymupdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .corpus import DATA, FONTS, HEIGHT, WIDTH, Scan, placements, render, write_json, write_scan_pdf

SUBJECTS = (
    "thẩm định giá", "bàn giao tủ điện", "kiểm toán kho", "cho thuê mặt bằng",
    "vệ sinh công nghiệp", "hiệu chuẩn cân", "bảo trì máy bơm", "kiểm tra rò rỉ",
    "kiểm định hệ thống", "thu hồi vật tư", "thay bộ lọc", "lưu trữ hồ sơ",
    "đối chiếu công nợ", "điều phối xe", "sửa chữa đường ống",
)
CATEGORIES = ("same", "chg", "hyb", "dig")
SCAN_VARIANTS = (
    Scan(150, 2.5, .65, 11, 49, 226, 24),
    Scan(200, -1.75, .85, 10, 94, 218, 30),
    Scan(150, -2.9, .5, 15, 57, 241, 23),
    Scan(200, 1.25, 1.0, 12, 111, 220, 25),
)
# Nhóm cặp kiểm tra cuối (--holdout): số liệu, chủ đề, seed nhiễu và chất lượng quét khác nhóm dev;
# cả hai bên đều là ảnh quét, bên mới dùng các điều kiện khó của corpus HOLDOUT.
HOLDOUT_VARIANTS = (
    Scan(200, -1.5, .6, 9, 118, 216, 24),
    Scan(150, 2.8, .85, 14, 76, 233, 19),
    Scan(200, 1.75, 1.0, 0, 135, 208),
    Scan(300, -2.7, .9, 20, 147, 221, 27),
)
PROFILE = {"offset": 0, "seed": 713229, "old": Scan(300), "new": SCAN_VARIANTS}
ADD = "Hai bên phải lập danh mục thiết bị dự phòng."
DELETE = "Bộ phận vận hành gửi thêm một bản sao giấy."


@dataclass(frozen=True)
class Edit:
    page: int
    label: str
    old: str
    new: str


def make_text(index):
    shift = PROFILE["offset"]
    subject = SUBJECTS[(index + shift) % len(SUBJECTS)]
    amount = f"{15 + index + 3 * shift}.000.000 đồng"
    date = f"{index + 8:02}/{7 + shift % 5:02}/2028"
    rate = f"{(index + 1 + shift) % 5},75%"
    pages = [
        ["ĐIỀU 1. PHẠM VI DỊCH VỤ", f"Hợp đồng quy định việc {subject}.",
         f"Giá trọn gói theo biên nhận là {amount}.",
         f"Đợt bàn giao đầu tiên diễn ra vào ngày {date}.",
         "Tổ phụ trách đối chiếu đầy đủ chứng từ nhập kho.",
         "Địa chỉ giao nhận được ghi trong phiếu đặt hàng."],
        ["ĐIỀU 2. TRÁCH NHIỆM VÀ HỒ SƠ",
         f"Khoản phí kiểm đếm bổ sung ở mức {rate}.",
         "Bên nhận không được chuyển chứng từ cho bên thứ ba.",
         "Bên giao phải phản hồi trong vòng 30 ngày.",
         DELETE, "Biên bản xác nhận được lưu theo quy định nội bộ."],
    ]
    edits = (
        Edit(1, "money", amount, f"{18 + index + 3 * PROFILE['offset']}.500.000 đồng"),
        Edit(1, "date", date, f"{index + 9:02}/{8 + PROFILE['offset'] % 5:02}/2028"),
        Edit(2, "percent", rate, f"{(index + 2) % 5},25%"),
        Edit(2, "negation", "không được", "được"),
        Edit(2, "text", "30 ngày", "45 ngày"),
        Edit(2, "text", DELETE, ""),
        Edit(2, "text", "", ADD),
    )
    return pages, edits


def edited_pages(pages, edits):
    out = [list(page) for page in pages]
    for edit in edits:
        lines = out[edit.page - 1]
        if not edit.old:
            lines.append(edit.new)
        elif not edit.new:
            lines.remove(edit.old)
        else:
            hits = [i for i, line in enumerate(lines) if edit.old in line]
            if len(hits) != 1:
                raise ValueError(edit)
            lines[hits[0]] = lines[hits[0]].replace(edit.old, edit.new, 1)
    return out


def anchor(lines, literal):
    if not literal:
        return None
    text = "\n".join(lines)
    # Khớp theo từ để “được” không trỏ nhầm vào giữa một từ dài.
    hit = list(re.finditer(r"(?<!\w)" + re.escape(literal) + r"(?!\w)", text))
    if len(hit) != 1:
        # Câu chứa cụm phủ định/cho phép trong mẫu hiện tại.
        hit = [match for match in hit if text[:match.start()].rsplit("\n", 1)[-1].startswith("Bên nhận ")]
    if len(hit) != 1:
        raise ValueError((literal, lines))
    return list(hit[0].span())


def digital_bytes(lines, font):
    name = font.stem
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(font)))
    buf = BytesIO()
    canvas = Canvas(buf, pagesize=(WIDTH, HEIGHT), invariant=1, pageCompression=1)
    for line, x, y, size in placements(lines):
        canvas.setFont(name, size)
        canvas.drawString(x, HEIGHT - y, line)
    canvas.showPage()
    canvas.save()
    return buf.getvalue()


def document(path, pages, is_digital, side, index):
    info = []
    with pymupdf.open() as pdf, TemporaryDirectory() as directory:
        scan_path = Path(directory) / "scan.pdf"
        for i, (lines, digital) in enumerate(zip(pages, is_digital, strict=True)):
            font = FONTS[(index + i) % len(FONTS)]
            variants = PROFILE["new"]
            spec = PROFILE["old"] if side == "old" else variants[(index + i) % len(variants)]
            if digital:
                data = digital_bytes(lines, font)
            else:
                image, truth = render(lines, spec, font, PROFILE["seed"] + index * 4 + i * 2 + (side == "new"))
                write_scan_pdf(scan_path, image, truth)
                data = scan_path.read_bytes()
            with pymupdf.open(stream=data, filetype="pdf") as page_pdf:
                pdf.insert_pdf(page_pdf)
            info.append({"page": i + 1, "source": "digital" if digital else "scan",
                         "dpi": None if digital else spec.dpi, "text": "\n".join(lines)})
        pdf.save(path, garbage=4, deflate=True, no_new_id=True)
    return info


def generate(root=DATA):
    path = root / "pairs"
    path.mkdir(parents=True, exist_ok=True)
    cases = []
    index = 0
    for category, count in zip(CATEGORIES, (4, 6, 3, 2), strict=True):
        for number in range(1, count + 1):
            case_id = f"{category}-{number:02}"
            old_pages, candidates = make_text(index)
            if category == "same":
                edits = ()
            elif category == "chg":
                choices = ((0, 2), (1, 3), (0, 4), (1, 5), (2, 6), (0, 1, 3, 6))
                edits = tuple(candidates[i] for i in choices[number - 1])
            else:
                edits = (candidates[(number - 1) % 2], candidates[number + 1])
            new_pages = edited_pages(old_pages, edits)
            digital = {"same": (False, False), "chg": (False, False),
                       "hyb": (number % 2 == 1, number % 2 == 0), "dig": (True, True)}[category]
            entry = {"id": case_id, "category": category, "changes": [
                {"page": edit.page, "label": edit.label, "old": edit.old, "new": edit.new,
                 "old_span": anchor(old_pages[edit.page - 1], edit.old),
                 "new_span": anchor(new_pages[edit.page - 1], edit.new)}
                for edit in edits
            ]}
            for side, lines in (("old", old_pages), ("new", new_pages)):
                filename = f"{case_id}-{side}.pdf"
                entry[side] = {"file": filename, "pages": document(path / filename, lines, digital, side, index)}
            cases.append(entry)
            index += 1
    write_json(path / "answer.json", {
        "source": "Văn bản hợp đồng tiếng Việt tự viết, trang chữ ReportLab và trang quét Pillow.",
        "limits": "Hai trang mỗi tài liệu, một cột, phông địa phương. Span là offset ký tự trong trang đáp án.",
        "documents": len(cases) * 2, "pages": sum(len(case[side]["pages"]) for case in cases for side in ("old", "new")),
        "cases": cases,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--holdout", action="store_true",
                        help="Sinh nhóm cặp kiểm tra cuối (số liệu, seed và chất lượng quét khác dev).")
    args = parser.parse_args()
    if args.holdout:
        PROFILE.update(offset=7, seed=905531, old=Scan(200, .8, .4, 6, 40, 240, 40), new=HOLDOUT_VARIANTS)
    generate(args.root)
