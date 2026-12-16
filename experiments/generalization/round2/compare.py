"""Print comparable metrics for completed holdout runs."""

import argparse
import json
from pathlib import Path

FIELDS = [
    "tp", "fp", "fn", "precision", "recall", "f1", "cer", "fp_per_page_pair",
    "unflagged_fp_rate", "silent_fp_rate", "same_pair_rate", "exact_fields_rate",
    "failed_scan_sides", "uncompared_rows", "seconds", "peak_child_mib",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    result = {}
    for path in args.runs:
        run = json.loads((path / "metrics.json").read_text(encoding="utf-8"))
        result[path.name] = {
            "sha": (path / "SHA.txt").read_text(encoding="utf-8").strip(),
            **{
                mode: {
                    group: {field: counts.get(field, 0) for field in FIELDS}
                    for group, counts in run[mode].items() if group in ("all", "unchanged", "changed")
                }
                for mode in ("auto", "corrected")
            },
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
