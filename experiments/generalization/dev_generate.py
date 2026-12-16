"""Make unchanged, two-resolution scans from public development PDFs."""
import argparse
import json
from pathlib import Path

from experiments.independent.generate import public

SOURCES = (
    ("lang-son", "https://sonnmt.langson.gov.vn/upload/105376/20240319/HOP_DONG_471da.pdf",
     "8b99acf49cc9f329921cb5cd10c5941578dfedbc592027d6bab86a0fce21ed53", (3, 18)),
    ("hai-phong", "https://cdn.haiphong.gov.vn/gov-hpg/upload/hpgov/old/2020/06/H%C4%90MSmau-2018651705.pdf",
     "3ff3075bf4916ba9b4a6922763cbfd6c174e294bf03b1ee94383a652fafb14a0", (2, 5)),
)


def main():
    from urllib.request import urlopen

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.output
    root.mkdir(parents=True, exist_ok=True)
    cases = []
    for name, url, checksum, pages in SOURCES:
        source = root / (name + ".pdf")
        if not source.exists():
            with urlopen(url, timeout=30) as response:
                content = response.read(50_000_001)
            if len(content) > 50_000_000:
                raise ValueError("Development source exceeds 50 MB")
            source.write_bytes(content)
        for page in pages:
            case_name = f"{name}-{page}"
            (root / (case_name + ".pdf")).write_bytes(source.read_bytes())
            cases.append(public(root, case_name, "", page, checksum))
    (root / "answer.json").write_text(json.dumps({"cases": cases}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
