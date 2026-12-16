"""Add document-level and character-level metrics to frozen scorer v2 reports."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from experiments.independent.report import distance, norm


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else None


def present_value(text, literal):
    """Match entire values, retaining the sign, currency and rate marker."""
    literal = norm(literal)
    before = r"(?<![\w+−‐‑‒–—﹣－-])"
    after = r"(?!\w)"
    if literal[:1].isdigit():
        before += r"(?<!\d[.,/:])"
    if literal[-1:].isdigit():
        after += r"(?![.,/:]\d)"
    return bool(re.search(before + re.escape(literal) + after, text))


def measure_page_text(case, body):
    """CER uses normalized page text. It includes mistakes in table reading order."""
    groups = {}
    for side in ("old", "new"):
        document = body[f"{side}_document"]
        pages = {page["page_number"]: page for page in document["ocr_pages"]}
        for number, truth in enumerate(case[side]["pages"], 1):
            page = pages.get(number)
            counts = groups.setdefault(truth["style"], Counter())
            counts["scan_sides"] += 1
            actual = norm(" ".join(line["text"] for line in page["lines"])) if page else ""
            counts["failed_scan_sides"] += not page or page["status"] not in {"ok", "low_confidence"}
            expected = norm(truth["text"])
            counts["chars"] += len(expected)
            counts["errors"] += distance(expected, actual)
            for change in case["changes"]:
                if change["page"] == number:
                    literal = change[side]
                    other_literal = change["old" if side == "new" else "new"]
                    found = present_value(actual, literal)
                    # A shorter positive phrase inside its negated form is not a hit.
                    if literal in other_literal:
                        found = found and not present_value(actual, other_literal)
                    counts["exact"] += found
                    counts["fields"] += 1
                    label = change["label"]
                    counts[f"exact_{label}"] += found
                    counts[f"fields_{label}"] += 1
    return groups


def report(data, run):
    cases = {case["id"]: case for case in read(data / "answer.json")["cases"]}
    all_rows = read(run / "report.json")["rows"]
    output = {}
    for mode in ("auto", "corrected"):
        rows = [row for row in all_rows if row["mode"] == mode]
        if len(rows) != len(cases) or {row["id"] for row in rows} != set(cases):
            raise ValueError(f"Missing or duplicate {mode} case")
        groups = {}
        case_rows = {}
        for row in rows:
            if row.get("http") != 200 or row.get("scorer_version") != 2:
                raise ValueError(row)
            case_id = row["id"]
            case = cases[case_id]
            body = read(run / "bodies" / f"{mode}-{case_id}.json")
            page_counts = measure_page_text(case, body)
            counts = sum(page_counts.values(), Counter())
            # Record observed changes and broken coverage even on unchanged pairs.
            # A quiet result with an unreadable page cannot count as a correct equality.
            same = case["category"] == "unchanged"
            counts.update(
                pairs=1,
                page_pairs=max(len(case[side]["pages"]) for side in ("old", "new")),
                same_pairs=int(same),
                tp=row["tp"],
                fp=row["false_positives"],
                fn=row["missed"],
                unflagged_fp=row["false_positives"] - row["false_positives_flagged"],
                silent_fp=row["false_positives_silent"],
                uncompared_rows=row["uncompared_rows"],
                tp_ocr_variant=row["tp_ocr_variant"],
            )
            counts["same_identified"] = int(same and not any(
                counts[key] for key in ("fp", "uncompared_rows", "failed_scan_sides")
            ))
            counts["seconds"] = row["seconds"]
            counts["peak_child_mib"] = row["peak_rss_kib_children"] / 1024
            for group in ("all", case["category"], *page_counts):
                total = groups.setdefault(group, Counter())
                peak = max(total["peak_child_mib"], counts["peak_child_mib"])
                total.update(counts)
                total["peak_child_mib"] = peak
            case_rows[case_id] = summarize(counts)
        output[mode] = {name: summarize(totals) for name, totals in groups.items()}
        output[mode]["cases"] = case_rows
    return output


def summarize(counts):
    tp, fp, fn = [counts[key] for key in ("tp", "fp", "fn")]
    return {
        **counts,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "cer": ratio(counts["errors"], counts["chars"]),
        "fp_per_page_pair": ratio(fp, counts["page_pairs"]),
        "same_pair_rate": ratio(counts["same_identified"], counts["same_pairs"]),
        "unflagged_fp_rate": ratio(counts["unflagged_fp"], fp),
        "silent_fp_rate": ratio(counts["silent_fp"], fp),
        "exact_fields_rate": ratio(counts["exact"], counts["fields"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.data, args.run), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
