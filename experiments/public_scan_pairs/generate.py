"""Materialize image-only benchmark pairs from hash-pinned official scans."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
from urllib.request import urlopen

from PIL import Image, ImageOps
import pypdfium2


MANIFEST = Path(__file__).with_name("manifest.json")


def render(source, pdf_bytes, reference_dpi, dpi):
    if sha256(pdf_bytes).hexdigest() != source["sha256"]:
        raise ValueError(f'Source digest differs for {source["document"]}')
    with closing(pypdfium2.PdfDocument(pdf_bytes)) as pdf:
        with closing(pdf[source["page"] - 1]) as page:
            with closing(page.render(scale=dpi / 72, grayscale=True)) as bitmap:
                image = bitmap.to_pil().copy()
    scale = dpi / reference_dpi
    return [
        ImageOps.expand(image.crop(tuple(round(value * scale) for value in box)), border=round(dpi / 8), fill=255)
        for box in source["bands"]
    ]


def write_pdf(image, path, dpi, quality):
    # Pin PDF metadata timestamps to keep generation repeatable on the same toolchain.
    epoch = "D:19700101000000Z"
    image.save(path, "PDF", resolution=dpi, quality=quality, creationDate=epoch, modDate=epoch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new or empty output folder")
    parser.add_argument("--sources", type=Path, help="offline folder with old.pdf and new.pdf")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("output folder must be empty")

    dpi = manifest["render_dpi"]
    scans = {}
    for side, source in manifest["sources"].items():
        if args.sources:
            pdf_bytes = (args.sources / f"{side}.pdf").read_bytes()
        else:
            with urlopen(source["pdf"], timeout=30) as response:
                pdf_bytes = response.read()
        scans[side] = render(source, pdf_bytes, manifest["reference_dpi"], dpi)

    args.out.mkdir(parents=True, exist_ok=True)
    cases = []
    for index, start in enumerate((0, 2)):
        name = f"public-pccc-published-{index + 1}"
        case = {"id": name, "category": "published-change", "changes": []}
        for side, bands in scans.items():
            path = args.out / f"{name}-{side}.pdf"
            write_pdf(bands[index], path, dpi, quality=95)
            case[side] = {"file": path.name}
        for row in manifest["rows"][start:start + 2]:
            for threshold, old, new in zip(manifest["columns_billion_vnd"], row["old"], row["new"], strict=True):
                case["changes"].append({"label": f'{row["category"]}, {threshold} tỷ đồng', "old": old, "new": new})
        cases.append(case)

    for mode in ("identical", "derived"):
        name = f"public-pccc-{mode}"
        old = args.out / f"{name}-old.pdf"
        new = args.out / f"{name}-new.pdf"
        copyfile(args.out / "public-pccc-published-1-old.pdf", old)
        if mode == "identical":
            copyfile(old, new)
        else:
            control = scans["old"][0].rotate(0.6, Image.Resampling.BICUBIC, expand=True, fillcolor=255)
            write_pdf(control, new, dpi, quality=50)
        cases.append({"id": name, "category": mode, "changes": [], "old": {"file": old.name}, "new": {"file": new.name}})

    (args.out / "answer.json").write_text(
        json.dumps({"schema": manifest["schema"], "cases": cases}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    checksums = [f"{sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in sorted(args.out.iterdir())]
    (args.out / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
