"""Build source-disjoint OCR holdout data. Use PyMuPDF 2.2 and Liberation fonts 2.1.5."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen

import pymupdf as pdf

HERE = Path(__file__).resolve().parent
SOURCES = json.loads((HERE / "holdout_sources.json").read_text(encoding="utf-8"))
TRANSCRIPTS = json.loads((HERE / "holdout_transcripts.json").read_text(encoding="utf-8"))
FONT = Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf")
FONT_NAME = "reference-serif"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_pdf(cache, key, source):
    path = cache / f"{key}.pdf"
    if not path.exists():
        request = Request(source["url"], headers={"User-Agent": "ContractDiff public benchmark/1"})
        with urlopen(request, timeout=45) as response:
            document = response.read(20_000_001)
        if len(document) > 20_000_000 or hashlib.sha256(document).hexdigest() != source["sha256"]:
            raise ValueError(f"Source bytes differ from manifest for {key}")
        path.write_bytes(document)
    if digest(path) != source["sha256"]:
        raise ValueError(f"Source checksum mismatch for {key}")
    return path


def replace_unique_text(page, reference, before, after):
    """Overwrite only the intended visible token and leave its surrounding layout intact."""
    hits = page.search_for(before)
    if len(hits) != 1 or reference.count(before) != 1:
        raise ValueError((page.number, before, hits))
    hit, = hits
    source_text = page.get_text("dict", flags=pdf.TEXTFLAGS_TEXT)
    span = next(span for block in source_text["blocks"] for line in block["lines"]
                for span in line["spans"] if span["text"] and pdf.Rect(span["bbox"]).intersects(hit))
    font_size = span["size"]
    baseline = span["origin"][1]
    page.add_redact_annot(hit, fill=(1, 1, 1), cross_out=False)
    page.apply_redactions(images=0, graphics=0)
    if after:
        page.insert_text((hit.x0, baseline), after, fontsize=font_size,
                         fontname=FONT_NAME, fontfile=str(FONT))
    return reference.replace(before, after)


def replace_scan_rate(page, reference, value):
    """The paper scan has no text layer. The rectangle covers its printed 2% token."""
    page.draw_rect(pdf.Rect(527, 143, 549, 160), color=None, fill=(1, 1, 1))
    page.insert_text((527, 157.3), value, fontsize=13,
                     fontname=FONT_NAME, fontfile=str(FONT))
    return reference.replace("khoản tiền 2%", f"khoản tiền {value}")


def add_tender_values(page, reference, values):
    # Filled sample values are visibly separated from the original publication.
    # Both sides have the same printed labels. Never treat them as real prices.
    lines = [
        f"Ngày hiệu lực mẫu: {values['date']}.",
        f"Giá trị bảo lãnh mẫu: 47.215 {values['currency']}.",
        f"Điều chỉnh bảo lãnh mẫu: {values['sign']} VND.",
    ]
    for index, line in enumerate(lines):
        page.insert_text((99, 774 + index * 12), line, fontsize=10,
                         fontname=FONT_NAME, fontfile=str(FONT))
    rows = reference.splitlines()
    return "\n".join([*rows[:-1], *lines, rows[-1]])


# Anchored expected edits. Labels, page selection and raster settings are chosen once,
# before any candidate OCR results are read.
CHANGED = {
    "rental-kodak": ([22], [(22, "rate", "2%", "3%")]),
    "tender-scan": ([42], [
        (42, "date", "16/03/2027", "16/08/2027"),
        (42, "currency", "₫", "$"),
        (42, "sign", "-1.045", "1.045"),
    ]),
    "public-housing": ([41, 42], [
        (41, "duration", "30 ngày", "20 ngày"),
        (41, "negation", "không tính vào", "tính vào"),
    ]),
    "price-camau": ([1, 3], [
        (1, "date", "10/01/2026", "10/02/2026"),
        (1, "amount", "179.539", "179.589"),
        (3, "amount", "259.831", "257.831"),
    ]),
    "price-laichau": ([2, 6], [
        (6, "amount", "244.319", "244.911"),
        (6, "amount", "487.816", "487.861"),
    ]),
}
SCAN_PROFILES = (
    ((240, 83), (171, 68)),
    ((226, 86), (204, 73)),
    ((278, 75), (186, 80)),
)


def write_case(root, source_key, source, unchanged):
    source_info = SOURCES[source_key]
    page_numbers = source_info["unchanged_pages"]
    edits = []
    category = "unchanged" if unchanged else "changed"
    case_id = f"{source_key}-{category}"
    if not unchanged:
        page_numbers, edits = CHANGED[source_key]
    case = {"id": case_id, "category": category, "source_id": source_key, "changes": [
        {"page": page_numbers.index(number) + 1, "label": label, "old": before, "new": after}
        for number, label, before, after in edits
    ]}
    for side_index, side in enumerate(("old", "new")):
        pages = []
        with pdf.open() as output:
            for index, page_number in enumerate(page_numbers):
                with pdf.open() as scratch:
                    scratch.insert_pdf(source, from_page=page_number - 1, to_page=page_number - 1)
                    page = scratch[0]
                    transcript = TRANSCRIPTS.get(source_key, {}).get(str(page_number))
                    reference = ("\n".join(transcript) if transcript
                                 else page.get_text(sort=True))
                    page_edits = [edit for edit in edits if edit[0] == page_number]
                    if page_edits:
                        if source_key == "tender-scan":
                            reference = add_tender_values(page, reference, {
                                edit[1]: edit[2 + side_index] for edit in page_edits
                            })
                        elif source_key == "rental-kodak":
                            reference = replace_scan_rate(page, reference, page_edits[0][2 + side_index])
                        elif side == "new":
                            for _, _, before, after in page_edits:
                                reference = replace_unique_text(page, reference, before, after)
                    dpi, quality = SCAN_PROFILES[index % len(SCAN_PROFILES)][side_index]
                    # Real paper scans are unmodified on the old side of unchanged cases.
                    # New sides are lower quality re-encodes of exactly the same page.
                    native_scan = bool(transcript and unchanged and side == "old")
                    if native_scan:
                        output.insert_pdf(scratch)
                    else:
                        pixels = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY)
                        target = output.new_page(width=page.rect.width, height=page.rect.height)
                        target.insert_image(target.rect, stream=pixels.tobytes("jpeg", jpg_quality=quality))
                if not reference.strip():
                    raise ValueError(f"Page {page_number} of {source_key} has no reference")
                pages.append({"text": reference, "scan": True, "style": source_info["page_style"],
                              "source_page": page_number, "dpi": None if native_scan else dpi})
            name = f"{case_id}-{side}.pdf"
            output.save(root / name, no_new_id=True, deflate=True)
        case[side] = {"file": name, "pages": pages}
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source-cache", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    args.source_cache.mkdir(parents=True, exist_ok=True)
    cases = []
    for key, info in SOURCES.items():
        with pdf.open(source_pdf(args.source_cache, key, info)) as document:
            cases += [write_case(args.output, key, document, unchanged) for unchanged in (True, False)]
    answer = args.output / "answer.json"
    answer.write_bytes((json.dumps({"cases": cases}, ensure_ascii=False, indent=2) + "\n").encode())
    paths = sorted([answer, *(args.output / case[side]["file"] for case in cases for side in ("old", "new"))])
    checksum = args.output / "SHA256SUMS"
    checksum.write_bytes("".join(f"{digest(path)}  {path.name}\n" for path in paths).encode())


if __name__ == "__main__":
    main()
