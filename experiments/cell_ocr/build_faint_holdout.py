"""Build the faint-grid holdout without running OCR."""

import argparse
import io
import json
from pathlib import Path
from random import Random

from PIL import Image
import pymupdf as pdf

from experiments.cell_ocr.build_holdout import digest, source_path


SOURCES = (
    ("tuyen-quang", (3, 5),
     "https://kinhtexaydung.gov.vn/wp-content/uploads/2025/12/2024-DGNC-Tuyen-Quang.pdf",
     "ce4d2f47efb29a8d9b7b6785e01cc9f61516caaf0cf9c93bc3e051c6dc92134b"),
    ("consular-fees", (8, 12),
     "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/11/163-btc.signed.pdf",
     "f6d9582d8f90d4c4c4fda3229f8170d5bd5a959973558708f5127057c44e0a30"),
    ("internet-fees", (7, 9),
     "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/10/51-vbhn-btc.signed.pdf",
     "656211b489beaa0f2aaa3e55364c8c525765d48722d18d95e7418c20fd6e086a"),
)
FONT = Path("/usr/share/fonts/truetype/liberation")
EDITS = (
    ("sign", "-92.625", "92.625"),
    ("currency", "$ 8.250", "€ 8.250"),
    ("amount", "42.135", "42.185"),
    ("rate", "6,25%", "6,75%"),
)
SCANS = (("old", 241, 87), ("new", 173, 72))


def scan(root, filename, page, dpi, quality, angle=0.0):
    pixmap = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
    raster = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    if angle:
        raster = raster.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
    payload = io.BytesIO()
    raster.save(payload, format="JPEG", quality=quality)
    with pdf.open() as target:
        dest = target.new_page(width=page.rect.width, height=page.rect.height)
        dest.insert_image(dest.rect, stream=payload.getvalue())
        target.save(root / filename, no_new_id=True, deflate=True)


def public(root, key, document, number):
    name = f"{key}-p{number}"
    case = {"id": name, "category": "unchanged", "source_id": key, "changes": []}
    page = document[number-1]
    for side, dpi, quality in SCANS:
        # These two downloads are image-only scans. The public document's text
        # layer is only a reference for the Tuyên Quang scans.
        reference = page.get_text(sort=True) if key == "tuyen-quang" else ""
        file = f"{name}-{side}.pdf"
        scan(root, file, page, dpi, quality)
        case[side] = {"file": file, "pages": [{"text": reference, "scan": True, "style": "table",
                                             "source_page": number}]}
    return case


def control(root, seed, gray, skew, font_family):
    rng = Random(seed)
    width, height = 612, 760
    xs = [44, 83, 292 + rng.randrange(-12, 13), 372, 469, 568]
    ys = [132 + (22 + seed % 3)*row for row in range(21)]
    name = f"faint-ledger-{seed}"
    by_row = dict(zip(rng.sample(range(2, 20), len(EDITS)), EDITS, strict=True))
    descriptions = rng.choices(("Chi phí vận chuyển", "Thuê máy kiểm định", "Vật tư sửa chữa",
                                "Phí lưu kho theo tháng", "Chi phí vận hành"), k=20)
    case = {"id": name, "category": "changed", "source_id": name,
            "changes": [{"page": 1, "label": label, "old": old, "new": new,
                         "bbox": [xs[4], ys[row], xs[5], ys[row+1]]}
                        for row, (label, old, new) in by_row.items()]}
    for index, (side, dpi, quality) in enumerate(SCANS):
        with pdf.open() as doc:
            page = doc.new_page(width=width, height=height)
            for x in xs:
                page.draw_line((x, ys[0]), (x, ys[-1]), width=.55, color=(gray,)*3)
            for row, y in enumerate(ys):
                tone = gray + (row % 4)*.025
                page.draw_line((xs[0], y), (xs[-1], y), width=.6, color=(tone,)*3)
            font = str(FONT / f"Liberation{font_family}-Regular.ttf")
            title = "BẢNG THEO DÕI CHI PHÍ VÀ ĐIỀU CHỈNH"
            page.insert_text((44, 102), title, fontsize=14, fontname="vn", fontfile=font)
            reference = [title]
            for row, y in enumerate(ys[:-1]):
                values = ["STT", "Nội dung chi", "Đơn vị", "Số lượng", "Điều chỉnh"] if not row else [
                    str(row), descriptions[row], "lượt", str(row*3+2), f"{82+row}.{300+row*11:03d}",
                ]
                if row in by_row:
                    values[-1] = by_row[row][index+1]
                for x, value in zip(xs[:-1], values, strict=True):
                    page.insert_text((x+6, y+15), value, fontsize=10.5, fontname="vn", fontfile=font)
                reference.append("\t".join(values))
            file = f"{name}-{side}.pdf"
            scan(root, file, page, dpi, quality, skew[index])
        case[side] = {"file": file, "pages": [{"text": "\n".join(reference), "scan": True, "style": "table"}]}
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--sources", type=Path, required=True)
    args = parser.parse_args()
    args.sources.mkdir(parents=True, exist_ok=True)
    args.data.mkdir(parents=True)
    cases = []
    for key, numbers, url, checksum in SOURCES:
        with pdf.open(source_path(args.sources, key, url, checksum)) as doc:
            cases.extend(public(args.data, key, doc, number) for number in numbers)
    cases.extend(control(args.data, *spec) for spec in (
        (8121, .66, (0, .40), "Serif"), (9342, .58, (-.55, .30), "Sans"), (10607, .73, (0, -.35), "Serif"),
    ))
    answer = json.dumps({"cases": cases}, ensure_ascii=False, indent=2)
    (args.data / "answer.json").write_text(answer + "\n", encoding="utf-8")
    files = sorted(args.data.iterdir())
    manifest = "".join(f"{digest(path)}  {path.name}\n" for path in files)
    (args.data / "SHA256SUMS").write_bytes(manifest.encode("utf-8"))
    print(f"{len(cases)} pairs. Manifest SHA-256 {digest(args.data / 'SHA256SUMS')}")


if __name__ == "__main__":
    main()
