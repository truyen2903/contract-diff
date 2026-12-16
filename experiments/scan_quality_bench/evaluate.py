"""Location-aware scorer for scan_quality_bench comparison bodies.

Unlike ``experiments.ocr_bench.run_app_pairs`` (which matches planted edits by token fragments alone),
this scorer additionally requires that every table-cell edit carrying a ``row_anchor`` be matched on
an alignment row whose old/new node text actually contains that row's anchor. This prevents an edit
reported on an unrelated row (e.g. row 99) from receiving false TP credit for a cell move or table edit.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import unicodedata

from experiments.ocr_bench.run_app_pairs import detected_changes, matches


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _row_has_anchor(body: dict, row_index: int, anchor: str) -> bool:
    needle = _fold(anchor)
    if not needle:
        return True
    alignments = body.get("alignments") or ()
    if not (0 <= row_index < len(alignments)):
        return False
    row = alignments[row_index]
    nodes = {
        side: {n["node_id"]: n.get("own_text") or "" for n in (body.get(side + "_document") or {}).get("nodes") or ()}
        for side in ("old", "new")
    }
    old_txt = _fold(nodes["old"].get(row.get("old_node_id"), ""))
    new_txt = _fold(nodes["new"].get(row.get("new_node_id"), ""))
    return needle in old_txt or needle in new_txt


def matches_anchored(expected: dict, found: dict, body: dict) -> bool:
    if not matches(expected, found):
        return False
    anchor = expected.get("row_anchor") or ""
    if not anchor:
        return True
    return _row_has_anchor(body, found["row"], anchor)


def score_case(body: dict, changes: list[dict], found: list[dict] | None = None) -> dict:
    """Score one comparison body with row-anchor enforcement for table edits."""
    found = detected_changes(body) if found is None else found
    compared = [f for f in found if f.get("kind") != "uncompared"]
    hits, misses = [], []
    for exp in changes:
        if any(matches_anchored(exp, f, body) for f in compared):
            hits.append(exp["label"])
        else:
            misses.append(exp["label"])
    fps = [f for f in compared if not any(matches_anchored(exp, f, body) for exp in changes)]
    return {"tp": len(hits), "missed": len(misses), "fp": len(fps), "hits": hits, "misses": misses}


def score_directory(data_dir: Path, bodies_dir: Path, mode: str = "auto") -> dict:
    answer = json.loads((data_dir / "answer.json").read_text(encoding="utf-8"))
    total_tp = total_missed = total_fp = 0
    per_case = {}
    for case in answer["cases"]:
        cid = case["id"]
        body_path = bodies_dir / f"{mode}-{cid}.json"
        if not body_path.exists():
            body_path = bodies_dir / f"{cid}.json"
        body = json.loads(body_path.read_text(encoding="utf-8"))
        res = score_case(body, case.get("changes") or [])
        per_case[cid] = res
        total_tp += res["tp"]
        total_missed += res["missed"]
        total_fp += res["fp"]
    return {
        "split": answer.get("split"),
        "tp": total_tp,
        "missed": total_missed,
        "fp": total_fp,
        "cases": per_case,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Benchmark split directory containing answer.json")
    parser.add_argument("bodies_dir", type=Path, help="Directory of comparison JSON bodies from run_app_pairs")
    parser.add_argument("--mode", default="auto")
    args = parser.parse_args()
    summary = score_directory(args.data_dir, args.bodies_dir, args.mode)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
