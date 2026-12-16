"""Location-aware scorer for scan_quality_bench comparison bodies.

Unlike ``experiments.ocr_bench.run_app_pairs`` (which matches planted edits by token fragments alone),
this scorer additionally requires that every table-cell edit carrying a ``row_anchor`` be matched on
the exact change-span line (with word-boundary anchor matching so 'K2' never matches 'K20' and a
change on line 'K99' inside a multi-line node cannot borrow 'K2' from another line) and on the
expected page when page provenance is present.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import unicodedata

from experiments.ocr_bench.run_app_pairs import detected_changes, matches


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _has_anchor_token(line_text: str, anchor: str) -> bool:
    needle = _fold(anchor)
    if not needle:
        return True
    folded = _fold(line_text)
    return bool(re.search(rf"(?<![^\W_]){re.escape(needle)}(?![^\W_])", folded))


def _line_for_span(own_text: str, span: dict | None) -> str:
    if not own_text:
        return ""
    if not span or "start" not in span:
        return own_text
    pos = max(0, min(int(span["start"]), len(own_text)))
    lo = own_text.rfind("\n", 0, pos)
    hi = own_text.find("\n", pos)
    return own_text[(0 if lo < 0 else lo + 1):(len(own_text) if hi < 0 else hi)]


def _span_pages(node: dict | None, span: dict | None) -> set[int]:
    if not node:
        return set()
    segs = node.get("source_segments") or []
    if not segs:
        return set()
    if span and "start" in span and "end" in span:
        s, e = int(span["start"]), int(span["end"])
        pages = {int(seg["page"]) for seg in segs if seg["own_start"] < e and s < seg["own_end"]}
        if pages:
            return pages
    return {int(seg["page"]) for seg in segs if "page" in seg}


def _detected_changes_with_spans(body: dict) -> list[dict]:
    """Attach exact old/new span and node metadata to run_app_pairs.detected_changes()."""
    nodes = {side: {n["node_id"]: n for n in (body.get(side + "_document") or {}).get("nodes") or ()}
             for side in ("old", "new")}
    base = detected_changes(body)
    # Reconstruct per-row word_change indices in lockstep with run_app_pairs.detected_changes.
    idx_by_row: dict[int, int] = {}
    enriched = []
    alignments = body.get("alignments") or ()
    for item in base:
        row_idx = item["row"]
        row = alignments[row_idx] if 0 <= row_idx < len(alignments) else {}
        old_node = nodes["old"].get(row.get("old_node_id"))
        new_node = nodes["new"].get(row.get("new_node_id"))
        span_o = span_n = None
        if item.get("kind") == "word":
            c_idx = idx_by_row.get(row_idx, 0)
            idx_by_row[row_idx] = c_idx + 1
            wcs = row.get("word_changes") or ()
            if c_idx < len(wcs):
                span_o = wcs[c_idx].get("old_span")
                span_n = wcs[c_idx].get("new_span")
        enriched.append({
            **item,
            "_old_node": old_node,
            "_new_node": new_node,
            "_old_span": span_o,
            "_new_span": span_n,
        })
    return enriched


def matches_anchored(expected: dict, found: dict, body: dict) -> bool:
    if not matches(expected, found):
        return False
    expected_page = expected.get("page")
    anchor = expected.get("row_anchor") or ""
    if expected_page is None and not anchor:
        return True

    def side_ok(node: dict | None, span: dict | None) -> bool:
        if not node:
            return False
        # For word-level changes, require an actual span on this side so a one-sided insertion
        # on line K99 cannot borrow K2 from an unrelated line of the unchanged peer node.
        if found.get("kind") == "word" and span is None:
            return False
        if expected_page is not None:
            pages = _span_pages(node, span)
            if pages and int(expected_page) not in pages:
                return False
        if anchor:
            line = _line_for_span(node.get("own_text", ""), span)
            if not _has_anchor_token(line, anchor):
                return False
        return True

    return side_ok(found.get("_old_node"), found.get("_old_span")) or side_ok(
        found.get("_new_node"), found.get("_new_span")
    )


def score_case(body: dict, changes: list[dict], found: list[dict] | None = None) -> dict:
    """Score one comparison body with word-boundary, change-line, and page-aware enforcement."""
    enriched = _detected_changes_with_spans(body) if found is None else found
    compared = [f for f in enriched if f.get("kind") != "uncompared"]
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
