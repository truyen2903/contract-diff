"""Generate second sealed evaluation from public fee tables and genuine paper scans."""

import argparse
import json
from pathlib import Path

import pymupdf as pdf

from experiments.generalization.holdout_generate import (
    FONT, FONT_NAME, digest, replace_unique_text, source_pdf,
)


HERE = Path(__file__).resolve().parent
SOURCES = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
TRANSCRIPTS = json.loads((HERE / "transcript.json").read_text(encoding="utf-8"))
# Transcribed pixel boxes in 115-DPI transport and 105-DPI mining previews.
# Replace inside the cell, preserving the printed ruling and row position.
CHANGES = {
    "transport": [
        (5, "amount", "60.000", "65.000", (772, 324, 839, 347, 115)),
        (5, "amount", "350.000", "358.000", (770, 444, 848, 470, 115)),
        (5, "amount", "140.000", "146.000", (773, 674, 853, 699, 115)),
    ],
    "mining": [
        (5, "rate", "0,5%", "0,7%", (684, 432, 731, 456, 105)),
        (5, "rate", "0,3%", "0,8%", (684, 490, 731, 513, 105)),
        (5, "amount", "4.000.000", "4.600.000", (702, 704, 796, 728, 105)),
    ],
    "hanoi": [
        (4, "amount", "50,600", "52,600", None),
        (4, "amount", "200,000", "260,000", None),
        (4, "sign", "450,000", "-450,000", None),
    ],
}


def replace_scan_cell(page, reference, before, after, position):
    if reference.count(before) != 1:
        raise ValueError(before)
    x0, y0, x1, y1, dpi = position
    scale = 72 / dpi
    patch = pdf.Rect(x0 * scale, y0 * scale, x1 * scale, y1 * scale)
    page.draw_rect(patch, color=None, fill=(1, 1, 1))
    page.insert_text((patch.x0 + 1, patch.y1 - 3), after, fontsize=13,
                     fontname=FONT_NAME, fontfile=str(FONT))
    return reference.replace(before, after)


def write_case(output_dir, source, key, unchanged):
    pages = SOURCES[key]["pages"]
    edits = [] if unchanged else CHANGES[key]
    mode = "unchanged" if unchanged else "changed"
    case_id = f"{key}-{mode}"
    case = dict(id=case_id, source_id=key, category=mode, changes=[
        dict(page=pages.index(number) + 1, label=label, old=old, new=new)
        for number, label, old, new, _ in edits
    ])
    for side in ("old", "new"):
        answers = []
        with pdf.open() as out:
            for number in pages:
                with pdf.open() as scratch:
                    scratch.insert_pdf(source, from_page=number - 1, to_page=number - 1)
                    page = scratch[0]
                    genuine = key in TRANSCRIPTS
                    text = "\n".join(TRANSCRIPTS[key]) if genuine else page.get_text(sort=True)
                    if side == "new":
                        for edited, _, before, after, box in edits:
                            if number == edited:
                                text = (replace_scan_cell(page, text, before, after, box)
                                        if box else replace_unique_text(page, text, before, after))
                    if genuine and side == "old":
                        out.insert_pdf(scratch)
                    else:
                        dpi = 244 if side == "old" else 183
                        quality = 83 if side == "old" else 72
                        image = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY)
                        target = out.new_page(width=page.rect.width, height=page.rect.height)
                        target.insert_image(target.rect, stream=image.tobytes("jpeg", jpg_quality=quality))
                    answers.append(dict(text=text, scan=True, style="table", source_page=number))
            filename = f"{case_id}-{side}.pdf"
            out.save(output_dir / filename, no_new_id=True, deflate=True)
            case[side] = dict(file=filename, pages=answers)
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source-cache", type=Path, default=HERE / "source")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    args.source_cache.mkdir(parents=True, exist_ok=True)
    cases = []
    for key, source in SOURCES.items():
        with pdf.open(source_pdf(args.source_cache, key, source)) as document:
            cases.extend(write_case(args.output, document, key, unchanged) for unchanged in (True, False))
    answer = args.output / "answer.json"
    answer.write_bytes((json.dumps({"cases": cases}, ensure_ascii=False, indent=2) + "\n").encode())
    paths = sorted([answer, *(args.output / c[side]["file"] for c in cases for side in ("old", "new"))])
    (args.output / "SHA256SUMS").write_bytes("".join(f"{digest(path)}  {path.name}\n" for path in paths).encode())


if __name__ == "__main__":
    main()
