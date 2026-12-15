"""Aggregate the unmodified v2 reports and OCR CER (including failed scans).

Usage: python -m experiments.independent.aggregate REPORT BODIES ANSWER [REPORT BODIES ANSWER ...]
"""
from collections import Counter
import json
from pathlib import Path
import sys

from .report import distance, norm, percent


def aggregate(groups, mode):
    totals = Counter()
    peak = 0
    for report, bodies, answers in groups:
        data = json.loads(report.read_text(encoding="utf-8"))
        cases = json.loads(answers.read_text(encoding="utf-8"))["cases"]
        rows = {r["id"]: r for r in data["rows"] if r["mode"] == mode}
        if data["scorer_version"] != 2 or len(rows) != len(cases):
            raise ValueError(report)
        for case in cases:
            row = rows[case["id"]]
            if row["http"] != 200:
                raise ValueError(row)
            totals.update(tp=row["tp"], fp=row["false_positives"], fn=row["missed"],
                          seconds=row["seconds"], cases=1, tp_variant=row["tp_ocr_variant"],
                          review_lines=row["needs_review_lines"], corrected=row["corrected_lines"])
            peak = max(peak, row["peak_rss_kib_children"])
            body = json.loads((bodies / f"{mode}-{row['id']}.json").read_text(encoding="utf-8"))
            for side in ("old", "new"):
                pages = {p["page_number"]: p for p in body[side + "_document"].get("ocr_pages", [])}
                for page in case[side]["pages"]:
                    if page["source"] != "scan":
                        continue
                    lines = pages.get(page["page"], {}).get("lines", [])
                    actual = norm(" ".join(line["text"] for line in lines))
                    truth = norm(page["text"])
                    totals.update(chars=len(truth), errors=distance(truth, actual), scans=1)
    tp, fp, fn = (totals[k] for k in ("tp", "fp", "fn"))
    totals["seconds"] = round(totals["seconds"], 3)
    return dict(totals, precision=percent(tp, tp+fp), recall=percent(tp, tp+fn),
                f1=percent(2*tp, 2*tp+fp+fn), cer=percent(totals["errors"], totals["chars"]),
                mean_seconds=round(totals["seconds"]/totals["cases"], 3),
                peak_child_mib=round(peak/1024, 1))


if __name__ == "__main__":
    args = list(map(Path, sys.argv[1:]))
    if not args or len(args) % 3:
        raise SystemExit(__doc__)
    groups = list(zip(*[iter(args)]*3))
    print(json.dumps({mode: aggregate(groups, mode) for mode in ("auto", "corrected")}, indent=2))
