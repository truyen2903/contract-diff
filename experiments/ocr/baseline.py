"""Fixed Tesseract comparison adapter, with direct PDF text passthrough."""

import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import resource
import subprocess
from tempfile import TemporaryDirectory
import time
import xml.etree.ElementTree as ET

from PIL import Image

from experiments.ocr.metrics import critical_spans, union


DPI = 200
LANGUAGE = "eng+vie"
PSM = 3
CONFIG = f"tesseract dpi={DPI} lang={LANGUAGE} psm={PSM}"


def pdf_layout(path):
    env = {**os.environ, "LC_ALL": "C"}
    initial = subprocess.check_output(["pdfinfo", str(path)], text=True, env=env)
    count = int(re.search(r"^Pages:\s+(\d+)", initial, re.M)[1])
    boxes = subprocess.check_output(
        ["pdfinfo", "-box", "-f", "1", "-l", str(count), str(path)], text=True, env=env)
    rotations = {int(page): int(angle) % 360 for page, angle in
                 re.findall(r"^Page\s+(\d+)\s+rot:\s+(\d+)", boxes, re.M)}
    crop_boxes = {int(page): tuple(map(float, bounds.split())) for page, bounds in
                  re.findall(r"^Page\s+(\d+)\s+CropBox:\s+(.*)$", boxes, re.M)}
    xml = subprocess.check_output(
        ["pdftotext", "-cropbox", "-bbox-layout", "-enc", "UTF-8", str(path), "-"])
    pages = ET.fromstring(xml).findall(".//{*}page")
    if len(pages) != count:
        raise ValueError(f"Poppler returned {len(pages)} page layouts for a {count}-page PDF")
    for index, page in enumerate(pages, 1):
        left, bottom, right, top = crop_boxes[index]
        yield index, right - left, top - bottom, rotations[index], page


def unrotate(box, width, height, rotation):
    x0, top, x1, bottom = box
    if rotation == 90:
        return [top, height - x1, bottom, height - x0]
    if rotation == 180:
        return [width - x1, height - bottom, width - x0, height - top]
    if rotation == 270:
        return [width - bottom, x0, width - top, x1]
    return list(box)


def make_word(text, box, source, confidence=None):
    return {"text": text, "bbox": box, "source": source, "conf": confidence,
            "critical": None, "verified": False,
            "readings": [{"text": text, "conf": confidence, "config": CONFIG}]
            if source == "OCR" else []}


def make_line(words):
    for span in critical_spans([word["text"] for word in words]):
        for word in words[span["start"]:span["end"]]:
            word["critical"] = span["kind"]
    return {"text": " ".join(word["text"] for word in words),
            "bbox": union(word["bbox"] for word in words), "words": words}


def digital_lines(layout, width, height, rotation):
    result = []
    for line in layout.findall(".//{*}line"):
        words = []
        for word in line.findall("{*}word"):
            text = "".join(word.itertext())
            if text.strip():
                box = [float(word.attrib[key]) for key in ("xMin", "yMin", "xMax", "yMax")]
                words.append(make_word(text, unrotate(box, width, height, rotation), "PDF_TEXT"))
        if words:
            result.append(make_line(words))
    return result


def scan_lines(path, index, width, height, rotation, work):
    prefix = work / f"page-{index}"
    subprocess.run(["pdftoppm", "-f", str(index), "-l", str(index), "-r", str(DPI),
                    "-cropbox", "-gray", "-png", "-singlefile", str(path), str(prefix)],
                   check=True, capture_output=True)
    image_path = prefix.with_suffix(".png")
    with Image.open(image_path) as image:
        pixel_width, pixel_height = image.size
    display_width, display_height = (height, width) if rotation % 180 else (width, height)
    sx, sy = display_width / pixel_width, display_height / pixel_height
    output = subprocess.check_output(
        ["tesseract", str(image_path), "stdout", "-l", LANGUAGE, "--psm", str(PSM),
         "--dpi", str(DPI), "tsv"], encoding="utf-8", stderr=subprocess.PIPE,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    lines = {}
    for row in csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] != "5" or not row["text"].strip():
            continue
        key = tuple(row[name] for name in ("block_num", "par_num", "line_num"))
        x, y, w, h = (int(row[name]) for name in ("left", "top", "width", "height"))
        # Tesseract emits a handful of zero-area artifacts on severely degraded scans.
        if w <= 0 or h <= 0:
            continue
        displayed_box = [x * sx, y * sy, (x + w) * sx, (y + h) * sy]
        box = unrotate(displayed_box, width, height, rotation)
        lines.setdefault(key, []).append(make_word(row["text"], box, "OCR", float(row["conf"])))
    return [make_line(words) for words in lines.values()]


def run(path, work):
    start = time.perf_counter()
    pages = []
    with TemporaryDirectory(dir=work) as directory:
        for index, width, height, rotation, layout in pdf_layout(path):
            lines = digital_lines(layout, width, height, rotation)
            source = "PDF_TEXT" if lines else "OCR"
            if not lines:
                lines = scan_lines(path, index, width, height, rotation, Path(directory))
            pages.append({
                "page": index, "width": width, "height": height, "rotation": rotation,
                "source": source, "text": "\n".join(line["text"] for line in lines),
                "lines": lines, "warnings": [],
            })
    # On Linux ru_maxrss is KiB. RUSAGE_CHILDREN is the largest waited-for child.
    peak_rss = max(resource.getrusage(who).ru_maxrss
                   for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
    return {"pages": pages, "timing_s": time.perf_counter() - start,
            "peak_rss_mb": peak_rss / 1024}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(json.dumps(run(args.pdf.resolve(), args.out.parent),
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
