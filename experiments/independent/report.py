"""Summarize the untouched v2 scorer, adding OCR CER and exact critical fields."""
from collections import Counter
import json
from pathlib import Path
import sys
import unicodedata


def norm(s):
    return ' '.join(unicodedata.normalize('NFC', s).split())


def distance(a, b):
    # Levenshtein, Myers' bit-vector recurrence using arbitrary-width integers.
    if not a:
        return len(b)
    masks = {}
    for i, char in enumerate(a):
        masks[char] = masks.get(char, 0) | (1 << i)
    high, score = 1 << (len(a) - 1), len(a)
    pos, neg = -1, 0
    for char in b:
        equal = masks.get(char, 0)
        vertical = equal | neg
        horizontal = (((equal & pos) + pos) ^ pos) | equal
        plus = neg | ~(horizontal | pos)
        minus = pos & horizontal
        score += bool(plus & high) - bool(minus & high)
        plus = (plus << 1) | 1
        minus <<= 1
        pos = minus | ~(vertical | plus)
        neg = plus & vertical
    return score


def page_metrics(case, body):
    counts = Counter()
    for side in ("old", "new"):
        pages = {p["page_number"]: p for p in body[side + "_document"]["ocr_pages"]}
        for number, expected in enumerate(case[side]["pages"], 1):
            if not expected["scan"]:
                continue
            truth = norm(expected["text"])
            page = pages.get(number, {})
            actual = norm(' '.join(line["text"] for line in page.get("lines", [])))
            counts["missing_or_failed"] += page.get("status") not in ("ok", "low_confidence")
            counts["chars"] += len(truth)
            counts["edits"] += distance(truth, actual)
            tokens = [t.rstrip(".") for t in actual.split()]
            for change, value in zip(case["changes"], expected.get("values", [])):
                label = change["label"]
                if label == "negation":
                    ok = f"thi công {value} chuyển" in actual
                else:
                    ok = value in tokens
                counts["exact_" + label] += ok
                counts["exact"] += ok
                counts["fields"] += 1
    return counts


def percent(a, b):
    return round(100 * a / b, 3) if b else None


def summarize(root, name):
    data = json.loads((root / (name + ".json")).read_text(encoding="utf8"))
    cases = json.loads((root / "answer.json").read_text(encoding="utf8"))["cases"]
    rows = {(row["mode"], row["id"]): row for row in data["rows"]}
    output = {}
    for mode in ("auto", "corrected"):
        totals = Counter()
        details = {}
        rss = 0
        for case in cases:
            row = rows[mode, case["id"]]
            if row["http"] != 200 or row["scorer_version"] != 2:
                raise ValueError(row)
            path = root / name / f"{mode}-{case['id']}.json"
            counts = page_metrics(case, json.loads(path.read_text(encoding="utf8")))
            counts.update(tp=row["tp"], fp=row["false_positives"], fn=row["missed"],
                          seconds=row["seconds"], corrected_lines=row["corrected_lines"],
                          tp_ocr_variant=row["tp_ocr_variant"], uncompared=row["uncompared_rows"])
            peak = round(row["peak_rss_kib_children"] / 1024, 1)
            rss = max(rss, peak)
            totals.update(counts)
            details[case["id"]] = dict(counts, peak_child_mib=peak, missed=row["missed_labels"],
                                        cer=percent(counts["edits"], counts["chars"]))
        tp, fp, fn = (totals[k] for k in ("tp", "fp", "fn"))
        totals["seconds"] = round(totals["seconds"], 3)
        output[mode] = dict(totals, precision=percent(tp, tp+fp), recall=percent(tp, tp+fn),
                            f1=percent(2*tp, 2*tp+fp+fn), cer=percent(totals["edits"], totals["chars"]),
                            critical=percent(totals["exact"], totals["fields"]),
                            peak_child_mib=rss, cases=details)
    return output


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1]), sys.argv[2]), indent=2))
