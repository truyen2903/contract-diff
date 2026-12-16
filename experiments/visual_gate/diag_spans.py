"""Dump every cross-check disagreement span (with its ink test) for the pairs of a dev data set.

Usage: CONTRACTDIFF_OCR_CACHE=<cache> python -m experiments.visual_gate.diag_spans DATA OUT.json [ids...]
Uses the OCR cache of an earlier run; never reads the answers.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["CONTRACTDIFF_XCHECK_DEBUG"] = "1"

from app.extractors.ocr_lite import crosscheck, service  # noqa: E402
from app.extractors.ocr_lite.engines import TesseractEngine  # noqa: E402


def main():
    data, out = Path(sys.argv[1]), Path(sys.argv[2])
    ids = sys.argv[3:] or sorted({p.name[:-8] for p in data.glob("*-old.pdf")})
    result = {}
    for case in ids:
        old, new = data / f"{case}-old.pdf", data / f"{case}-new.pdf"
        ocr = {"old": service.ocr_pdf(str(old)), "new": service.ocr_pdf(str(new))}
        res = crosscheck.run(str(old), str(new), ocr["old"], ocr["new"], TesseractEngine().binary, "vie", 300)
        result[case] = [page["stats"] for page in res["pages"]]
        n = sum(len(p.get("evidence", [])) for p in result[case])
        print(case, n, "spans", flush=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
