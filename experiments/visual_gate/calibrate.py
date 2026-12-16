"""Ink-test accuracy on the synthetic pairs: identical words must match, changed words must not."""
import argparse, json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

from app.extractors.ocr_lite import visual


def render(path, dpi=visual.DPI):
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[0]
        bitmap = page.render(scale=dpi / 72, grayscale=True)
        return np.asarray(bitmap.to_pil().convert("L")).copy()
    finally:
        doc.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    cases = json.loads((args.root / "cases.json").read_text())
    stats = defaultdict(lambda: [0, 0])
    worst_same = []
    for case in cases:
        old = render(args.root / f"{case['id']}-old.pdf")
        new = render(args.root / f"{case['id']}-new.pdf")
        k = visual.DPI / 72
        for item in case["items"]:
            box = [v * k for v in item["box"]]
            height = case["size"] * k
            a = visual.crop(old, box, 0.25 * height)
            b = visual.crop(new, box, 0.25 * height)
            m = visual.same_region(a, b, height)
            key = (case["profile"], item["kind"])
            stats[key][0] += m.same
            stats[key][1] += 1
            if item["kind"] == "same":
                worst_same.append((m.blob, m.residue, case["id"], item["old"]))
            elif m.same and args.show:
                print("MISSED CHANGE", case["id"], item, m)
    kinds = sorted({k for _, k in stats})
    for profile in sorted({p for p, _ in stats}):
        print(profile, " ".join(f"{k}:{stats[profile, k][0]}/{stats[profile, k][1]}" for k in kinds if (profile, k) in stats))
    worst_same.sort(reverse=True)
    print("worst same:", worst_same[:6])


if __name__ == "__main__":
    main()
