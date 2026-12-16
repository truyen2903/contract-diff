"""Generate original Vietnamese scan controls without downloading any documents."""

import argparse
import hashlib
import io
import json
from pathlib import Path
from random import Random

from PIL import Image
import pymupdf as pdf

SCANS = ((263, 89, -.37), (157, 64, .71))
EDITS = (
    ("sign", "-36.420", "36.420"),
    ("currency", "€ 7.310", "$ 7.310"),
    ("amount", "57.830", "57.890"),
    ("rate", "3,45%", "3,95%"),
    ("diacritic", "Mở kho", "Mỡ kho"),
    ("negation", "Được giao", "Không được giao"),
)
SPECS = (
    ("bold", 47019, .08, 1.8, None, ()),
    ("bold-edit", 47051, .12, 1.6, None, EDITS[:3]),
    ("light", 47063, .73, .58, None, ()),
    ("light-edit", 47087, .66, .62, None, EDITS[3:]),
    ("broken", 47111, .40, .85, "[7 3] 0", ()),
    ("broken-edit", 47119, .48, .80, "[6 4] 0", (EDITS[0], EDITS[3], EDITS[5])),
    ("merged", 47123, .16, 1.15, None, ()),
    ("merged-edit", 47129, .67, .67, None, EDITS),
)


def draw_table(page, rng, y_start, rows, merged, ink, stroke, dashes, edits, side):
    xs = [53, 101, 236 + rng.randrange(-9, 10), 388, 536]
    ys = [y_start]
    for _ in range(rows):
        ys.append(ys[-1] + rng.randrange(27, 39))
    bounds = [xs[0], ys[0], xs[-1], ys[-1]]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=stroke, color=(ink,)*3, dashes=dashes)
    for index, x in enumerate(xs):
        top = ys[1] if merged and index == 2 else ys[0]
        page.draw_line((x, top), (x, ys[-1]), width=stroke, color=(ink,)*3, dashes=dashes)
    by_row = dict(zip(rng.sample(range(1, rows), len(edits)), edits, strict=True))
    cells, changes = [], []
    for row, y in enumerate(ys[:-1]):
        values = ["Mã số", "Khu vực", "Trạng thái", "Giá trị"] if row == 0 else [
            f"K{row + 32}", rng.choice(("Sân phía tây", "Kho lạnh", "Cổng phụ", "Bến nhận hàng")),
            rng.choice(("Chờ kiểm tra", "Đã bàn giao", "Cần đối soát", "Hẹn xác nhận")),
            f"{rng.randrange(12, 89)}.{rng.randrange(100, 999)}",
        ]
        if merged and row == 0:
            values[1:3] = ["Thông tin vận chuyển"]
        edit = by_row.get(row)
        edit_col = 2 if edit and edit[0] in ("diacritic", "negation") else 3
        if edit:
            values[edit_col] = edit[1 + side]
        # Include genuine blank cells, independently of the revision.
        if row == 2 and not (edit and edit_col == 2):
            values[2] = ""
        edges = xs[:2] + xs[3:] if merged and row == 0 else xs
        cell_row = []
        for col, value in enumerate(values):
            box = [edges[col], y, edges[col + 1], ys[row + 1]]
            page.insert_text((edges[col] + 6, y + 19), value, fontsize=11, fontname="devfont")
            cell_row.append({"bbox": box, "text": value})
            if side == 0 and edit and col == edit_col:
                label, old, new = edit
                changes.append(dict(page=1, label=label, old=old, new=new, bbox=box))
        cells.append(cell_row)
    return {"bbox": bounds, "shape": [rows, len(xs)-1], "cells": cells}, changes


def build_case(root, font, spec):
    name, seed, ink, stroke, dashes, edits = spec
    title = "PHỤ LỤC GIAO NHẬN HÀNG HÓA"
    case = dict(id=name, source_id=name, category="changed" if edits else "unchanged", changes=[])
    for side, (dpi, quality, angle) in enumerate(SCANS):
        rng = Random(seed)
        with pdf.open() as source:
            page = source.new_page(width=595, height=792)
            page.insert_font(fontname="devfont", fontfile=str(font))
            page.insert_text((53, 72), title, fontsize=15, fontname="devfont")
            tables = []
            first, changes = draw_table(page, rng, 112, 8, name.startswith("merged"),
                                        ink, stroke, dashes, edits, side)
            tables.append(first)
            if name.startswith("bold"):
                second, _ = draw_table(page, rng, 459, 5, False, ink, stroke, dashes, (), side)
                tables.append(second)
            if side == 0:
                case["changes"] = changes
            pix = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
            raster = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            raster = raster.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
            payload = io.BytesIO()
            raster.save(payload, format="JPEG", quality=quality)
            filename = f"{name}-{'new' if side else 'old'}.pdf"
            with pdf.open() as target:
                dest = target.new_page(width=page.rect.width, height=page.rect.height)
                dest.insert_image(dest.rect, stream=payload.getvalue())
                target.save(root / filename, no_new_id=True, deflate=True)
        lines = [title]
        for table in tables:
            lines.extend("\t".join(cell["text"] for cell in row) for row in table["cells"])
        case["new" if side else "old"] = dict(file=filename, pages=[
            dict(text="\n".join(lines), scan=True, style="table", tables=tables),
        ])
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--font", type=Path, required=True)
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    cases = [build_case(args.data, args.font, spec) for spec in SPECS]
    answer = json.dumps({"cases": cases}, ensure_ascii=False, indent=2)
    (args.data / "answer.json").write_bytes((answer + "\n").encode("utf-8"))
    names = sorted({"answer.json", *(case[side]["file"] for case in cases for side in ("old", "new"))})
    manifest = "".join(
        f"{hashlib.sha256((args.data / name).read_bytes()).hexdigest()}  {name}\n" for name in names
    )
    (args.data / "SHA256SUMS").write_bytes(manifest.encode("ascii"))


if __name__ == "__main__":
    main()
