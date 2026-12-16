"""Prepare sealed table pairs from four source documents, without running OCR."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import urlopen

import pymupdf as pdf

SOURCE_ROWS = (
    ("bac-ninh", 3, "https://kinhtexaydung.gov.vn/wp-content/uploads/2025/12/203-QD-SXD-Cong-bo-don-gia-nhan-cong-xay-dung-tren-dia-ban-tinh-Bac-Ninh-2025.pdf", "4f7a518e177893a511d9a4698d239080eca5f95449d7074c95ccf04639d50645"),
    ("quang-ninh", 2, "https://pbgdpl.quangninh.gov.vn/wp-content/uploads/2025/12/NQ100.2025-phu-luc-3-4.pdf", "cf7315d987c6009c522aa5c74935cb9c25b44202be1695444fb734fe651d05db"),
    ("road-fees", 15, "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/364-ndcp.signed.pdf", "165bfca004faf31f022288445ea358212f748e701f1ebb222fa5ff221c6cef33"),
    ("fee-154", 5, "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/154-btc.signed.pdf", "7e4dcd8f5ec8eaf521096b1b642063d432f7e63797d4958bf60ed5341e1738c5"),
)
LITERALS = (("sign", "-8.461", "8.461"), ("currency", "€ 3.276", "$ 3.276"),
            ("amount", "6.127", "6.177"))
VALUE = re.compile(r"(?:[1-9][0-9]{0,2}(?:[.,][0-9]{3}){1,4}|[0-9]{4,9})")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source_path(root, key, url, checksum):
    path = root / f"{key}.pdf"
    if not path.exists():
        with urlopen(url, timeout=30) as response:
            payload = response.read(50_000_001)
        if len(payload) > 50_000_000:
            raise ValueError("Source exceeds 50 MB")
        path.write_bytes(payload)
    if digest(path) != checksum:
        raise ValueError(f"Source differs from checksum: {key}")
    return path


def select_numeric_cells(page):
    # Use the source PDF's existing text and surrounding room, before OCR.
    words = page.get_text("words")
    eligible = [pdf.Rect(word[:4]) for word in words if VALUE.fullmatch(word[4])]
    selected = []
    for rect in sorted(eligible, key=lambda box: (box.y0, -box.x0)):
        if rect.width < 20 or any(abs(rect.y0 - region.y0) < 15 for region in selected):
            continue
        if any(pdf.Rect(word[:4]).intersects(rect + (-7, 0, 7, 0))
               and pdf.Rect(word[:4]) != rect for word in words):
            continue
        selected.append(rect)
        if len(selected) == len(LITERALS):
            break
    return selected


def emit(root, source, number, key, altered, regions):
    name = key + ("-changed" if altered else "-unchanged")
    changes = [{"page": 1, "label": label, "old": old, "new": new,
                "bbox": list(box)} for (label, old, new), box in zip(LITERALS, regions)] if altered else []
    case = {"id": name, "category": "changed" if altered else "unchanged",
            "source_id": key, "changes": changes}
    for side, dpi, quality in (("old", 256, 85), ("new", 176, 73)):
        with pdf.open() as scratch, pdf.open() as output:
            scratch.insert_pdf(source, from_page=number-1, to_page=number-1)
            page = scratch[0]
            if changes:
                for change in changes:
                    page.add_redact_annot(pdf.Rect(change["bbox"]), fill=(1, 1, 1))
                page.apply_redactions(images=0, graphics=0)
                for change in changes:
                    rect = pdf.Rect(change["bbox"])
                    font_size = min(rect.height * .68, 10.5)
                    page.insert_text((rect.x0, rect.y1-rect.height*.23), change[side], fontsize=font_size,
                                     fontname="vn", fontfile="/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
            reference = page.get_text(sort=True)
            pixels = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
            target = output.new_page(width=page.rect.width, height=page.rect.height)
            target.insert_image(target.rect, stream=pixels.tobytes("jpeg", jpg_quality=quality))
            filename = name + "-" + side + ".pdf"
            output.save(root / filename, no_new_id=True, deflate=True)
        case[side] = {"file": filename, "pages": [{"text": reference, "scan": True,
                      "style": "table", "source_page": number}]}
    return case


def add_controls(root, seed):
    """Synthetic edits in fixed cells of a previously reserved layout."""
    from random import Random

    rng = Random(seed)
    columns = [38, 72, 334, 440, 558]
    width, height = 596, 722
    if seed % 2:
        columns = [35, 76, 322, 443, 557]
    controls = [
        ("sign", "-86.410", "86.410"),
        ("currency", "€ 4.800", "$ 4.800"),
        ("amount", "64.301", "64.801"),
        ("rate", "3,75%", "3,15%"),
    ]
    shuffled = rng.sample(range(2, 17), len(controls))
    by_row = dict(zip(shuffled, controls))
    name = f"control-{seed}"
    case = {"id": name, "category": "changed", "source_id": name,
            "changes": [{"page": 1, "label": label, "old": old, "new": new,
                         "row": row, "col": 3} for row, (label, old, new) in by_row.items()]}
    for side, dpi, quality in (("old", 257, 87), ("new", 172, 69)):
        with pdf.open() as source, pdf.open() as target:
            page = source.new_page(width=width, height=height)
            rows = [134 + 23*i for i in range(22)]
            for x in columns:
                page.draw_line((x, rows[0]), (x, rows[-1]), width=.6, color=(0, 0, 0))
            for y in rows:
                page.draw_line((columns[0], y), (columns[-1], y), width=.6, color=(0, 0, 0))
            font = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"
            page.insert_text((42, 97), "PHỤ LỤC CHI PHÍ VẬN HÀNH", fontsize=14, fontname="vn", fontfile=font)
            reference = ["PHỤ LỤC CHI PHÍ VẬN HÀNH"]
            descriptions = ("Vận hành trạm bơm", "Phụ tùng bộ điều áp", "Kiểm định lần đầu", "Bảo dưỡng theo quý")
            for row, y in enumerate(rows[:-1]):
                values = ["STT", "Hạng mục", "Đơn vị", "Giá trị"] if not row else [
                    str(row), rng.choice(descriptions), "lượt", f"{12+row}.{600+row*9:03d}",
                ]
                if row in by_row:
                    values[3] = by_row[row][1 if side == "old" else 2]
                    change = next(c for c in case["changes"] if c["row"] == row)
                    change["bbox"] = [columns[3], y, columns[4], rows[row+1]]
                for i, v in enumerate(values):
                    page.insert_text((columns[i]+5, y+15), v, fontsize=11, fontname="vn", fontfile=font)
                reference.append("\t".join(values))
            pixels = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
            out_page = target.new_page(width=width, height=height)
            out_page.insert_image(out_page.rect, stream=pixels.tobytes("jpeg", jpg_quality=quality))
            file = name + "-" + side + ".pdf"
            target.save(root / file, no_new_id=True, deflate=True)
        case[side] = {"file": file, "pages": [{"text": "\n".join(reference), "scan": True, "style": "table"}]}
        rng = Random(seed)
        rng.sample(range(2, 17), len(controls))
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--sources", type=Path, required=True)
    args = parser.parse_args()
    args.sources.mkdir(parents=True, exist_ok=True)
    args.data.mkdir(parents=True, exist_ok=False)
    cases = []
    for key, page, url, checksum in SOURCE_ROWS:
        path = source_path(args.sources, key, url, checksum)
        with pdf.open(path) as doc:
            regions = select_numeric_cells(doc[page-1])
            cases.append(emit(args.data, doc, page, key, False, ()))
            if regions:
                cases.append(emit(args.data, doc, page, key, True, regions))
    cases.extend(add_controls(args.data, seed) for seed in (423, 917, 1568))
    (args.data / "answer.json").write_text(json.dumps({"cases": cases}, ensure_ascii=False, indent=2), encoding="utf-8")
    files = sorted(args.data.iterdir())
    (args.data / "SHA256SUMS").write_text("".join(f"{digest(path)}  {path.name}\n" for path in files), encoding="utf-8")
    print("Frozen", len(cases), "pairs,", sum(len(c["changes"]) for c in cases), "edits")
    print(digest(args.data / "SHA256SUMS"))


if __name__ == "__main__":
    main()
