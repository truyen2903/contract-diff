"""Generate a blinded extra set outside the checkout. Uses PyMuPDF (bench environment)."""
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import urlopen

import pymupdf as pdf


PUBLIC = [
    ("52", "2025/7/52-vbhn-vpqh.pdf", 6,
     "de2d4bbd405cb4838f5ade50370e47dc08501f49bfc6fe14e047fb552eab3121"),
    ("19", "2023/7/luat19_2023.pdf", 3,
     "d9d8d76b585eaf81c5e59f51f2c309a7c1e3797ee2b165d4c2fd38d83ad50a19"),
]
FONTS = Path("/usr/share/fonts/truetype/liberation")


def raster(dest, page, dpi):
    px = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY)
    target = dest.new_page(width=page.rect.width, height=page.rect.height)
    target.insert_image(target.rect, stream=px.tobytes("jpeg", jpg_quality=76))


def write(root, case, side, doc, pages):
    name = f"{case['id']}-{side}.pdf"
    doc.save(root / name, no_new_id=True, deflate=True)
    case[side] = {"file": name, "pages": pages}


def public(root, name, path, number, sha):
    src = root / (name + ".pdf")
    if not src.exists():
        with urlopen("https://datafiles.chinhphu.vn/cpp/files/vbpq/" + path, timeout=40) as response:
            src.write_bytes(response.read())
    if hashlib.sha256(src.read_bytes()).hexdigest() != sha:
        raise ValueError(path)
    case = {"id": "public-" + name, "category": "public", "changes": []}
    with pdf.open(src) as doc:
        page = doc[number - 1]
        for side, dpi in [("old", 250), ("new", 170)]:
            with pdf.open() as out:
                raster(out, page, dpi)
                write(root, case, side, out, [{"text": page.get_text(), "scan": True}])
    return case


def synthetic(root, idx, count=1):
    name = "hybrid" if count > 1 else "scan"
    case = {"id": f"{name}-{idx}", "category": name, "changes": []}
    changes = [
        ("amount", f"{idx+2}.480.300", f"{idx+2}.480.800"),
        ("sign", f"-{idx+1}.200", f"{idx+1}.200"),
        ("currency", "₫", "$"),
        ("date", f"1{idx}/09/2029", f"1{idx}/08/2029"),
        ("rate", f"{idx},65%", f"{idx},85%"),
        ("negation", "chưa được", "được"),
    ]
    case["changes"] = [dict(label=label, old=a, new=b) for label, a, b in changes]
    family = "Serif" if idx % 2 else "Sans"
    font = str(FONTS / f"Liberation{family}-Regular.ttf")
    for side, dpi in [("old", 240), ("new", (175, 195, 150, 220, 180)[idx-1])]:
        values = [c[side] for c in case["changes"]]
        amount, sign, currency, date, rate, negation = values
        pages = []
        with pdf.open() as out:
            for n in range(1, count + 1):
                scan = n == count or n == 1
                lines = [f"Điều {n}. Nghiệm thu hạng mục số {n + 100 * idx}"]
                if n == count:
                    lines += [
                        f"Tổng chi phí lắp đặt là {amount} đồng.",
                        f"Số dư sau khi bù trừ là {sign} đơn vị.",
                        f"Mỗi thiết bị có giá trị quy đổi bằng 850 {currency}.",
                        f"Phiếu kiểm định hết hiệu lực ngày {date}.",
                        f"Mức chiết khấu dự kiến đạt {rate} mỗi quý.",
                        f"Đơn vị thi công {negation} chuyển giao thiết kế.",
                    ]
                lines += [
                    "Hội đồng giám sát ký xác nhận tại hiện trường.",
                    "Nhà cung cấp chịu trách nhiệm về chất lượng vật liệu.",
                    "Bản vẽ kỹ thuật đính kèm là một phần của hồ sơ.",
                    "Đại diện các bên cùng kiểm tra đường dây dẫn điện.",
                    "Biên bản lập tại trụ sở chi nhánh và lưu trong kho.",
                ]
                pages.append({"text": "\n".join(lines), "scan": scan,
                              "values": values if n == count else []})
                with pdf.open() as tmp:
                    page = tmp.new_page()
                    for i, line in enumerate(lines):
                        page.insert_text((54, 85 + i * 34), line, fontname="vn", fontfile=font,
                                         fontsize=14 if idx % 2 else 12)
                    if scan:
                        raster(out, page, dpi)
                    else:
                        out.insert_pdf(tmp)
            write(root, case, side, out, pages)
    return case


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir(parents=True, exist_ok=True)
    cases = [public(root, *args) for args in PUBLIC]
    cases += [synthetic(root, idx) for idx in range(1, 5)] + [synthetic(root, 5, 32)]
    (root / "answer.json").write_text(json.dumps({"cases": cases}, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
