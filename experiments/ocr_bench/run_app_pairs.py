"""Đo luồng so sánh THẬT của ContractDiff (API /api/v1/comparisons/structured/pdf) trên các cặp PDF có đáp án.

Khác với ``run_pairs.py`` (lớp OCR tạm của benchmark engine), script này gọi đúng endpoint của ứng dụng,
gồm giai đoạn OCR tích hợp (app/extractors/ocr_lite), cache, cờ cần đối chiếu và sửa chữ.

Mỗi cặp chạy trong một tiến trình con riêng để đo thời gian và RAM đỉnh (RUSAGE_CHILDREN gồm runner OCR
và worker so sánh). Hai chế độ:
- ``auto``: kết quả tự động.
- ``corrected``: mô phỏng người dùng sửa MỌI dòng OCR bị đánh ``needs_review`` thành đúng dòng đáp án
  (dòng đáp án giống nhất theo khoảng cách ký tự), gửi ``ocr_corrections`` rồi so sánh lại.
  Đây là cận trên của hiệu quả sửa tay, không phải đo người dùng thật.

Chấm điểm (kỹ thuật, dữ liệu tổng hợp; ``SCORER_VERSION`` = 2):
- Mỗi thay đổi đáp án có token khác nhau giữa cũ và mới. Một word_change KHỚP nếu chuỗi token bị bỏ chứa
  liền mạch các token cũ khác biệt và chuỗi token được thêm chứa các token mới khác biệt (thay đổi một phía
  chỉ xét phía đó; so theo token đã bỏ dấu câu ở hai đầu, không theo chuỗi con, nên "30" không khớp "130"
  nhưng "1,75%." khớp "1,75%").
- Hàng ADDED/DELETED nguyên khối (``kind = "block"``) KHÔNG được tính là phát hiện mọi thay đổi nằm bên
  trong nó. Nó chỉ khớp một thay đổi đáp án một phía mà toàn bộ nội dung hàng CHÍNH LÀ phần được
  thêm/bỏ (thêm/xoá nguyên dòng). Mọi hàng khối khác là báo thừa.
- Hàng ``UNCOMPARED`` (CONTRACT §3: bên kia OCR lỗi) không phải phát hiện cũng không phải báo thừa; đếm
  riêng ở ``uncompared_rows``. Thay đổi đáp án chỉ "nằm trong" hàng đó vẫn là bỏ sót.
- TP = thay đổi đáp án có ít nhất một phát hiện khớp; bỏ sót = phần còn lại (``missed_expected_uncompared``
  đếm riêng bỏ sót trên trang mà đáp án ghi ``expect: "uncompared"``, xem ``cases_review.py``).
- Báo thừa = phát hiện không khớp thay đổi đáp án nào, tách theo ``ocr_review.reason`` (CONTRACT §4):
  ``false_positives_flagged`` (``ocr_variant``/``ocr_low_confidence`` hoặc nằm trên dòng ``needs_review``,
  giao diện hiện nổi bật "Cần đối chiếu bản gốc"), ``false_positives_ocr_source_only`` (chỉ có
  ``ocr_source``, hiện kín đáo) và ``false_positives_silent`` (không nhãn nào).
- "Thay đổi thật bị gắn nhãn OCR": ``tp_ocr_variant`` (phải = 0) và ``tp_ocr_low_confidence`` (báo riêng);
  ``tp_ocr_source`` chỉ để tham khảo.
- Chế độ ``corrected`` chỉ sửa các dòng mà giao diện hỏi nổi bật (``needs_review`` hoặc thay đổi có reason
  ``ocr_variant``/``ocr_low_confidence``), không sửa dòng chỉ có ``ocr_source``.

Chạy: ``.venv/bin/python -m experiments.ocr_bench.run_app_pairs --data DIR --out results/app-pairs.json``
(``--bodies DIR`` lưu phản hồi API; ``--rescore DIR`` chấm lại các phản hồi đã lưu mà không gọi app).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import resource
import subprocess
import sys
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

URL = "/api/v1/comparisons/structured/pdf"
SCORER_VERSION = 2
# Lý do ocr_review mà giao diện hiện nổi bật "Cần đối chiếu bản gốc" (CONTRACT §4).
LOUD_REASONS = ("ocr_variant", "ocr_low_confidence")


def norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def tokens(text: str) -> list[str]:
    return norm(text).split()


def diff_tokens(old: str, new: str) -> tuple[list[str], list[str]]:
    a, b = tokens(old), tokens(new)
    removed, added = [], []
    for op, i1, i2, j1, j2 in SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op in ("replace", "delete"):
            removed += a[i1:i2]
        if op in ("replace", "insert"):
            added += b[j1:j2]
    return removed, added


def detected_changes(body: dict) -> list[dict]:
    """Every change the UI shows. ``kind``: ``word`` (one word_change), ``block`` (whole ADDED/DELETED row)
    or ``uncompared`` (CONTRACT §3, the other side's OCR page failed)."""
    nodes = {side: {n["node_id"]: n for n in body[side + "_document"]["nodes"]} for side in ("old", "new")}
    out = []
    review = {(item["row"], item["change"]): item["reason"] for item in body.get("ocr_review", [])}
    for row_index, row in enumerate(body["alignments"]):
        if row["category"] == "UNCHANGED":
            continue
        old = nodes["old"].get(row.get("old_node_id"))
        new = nodes["new"].get(row.get("new_node_id"))
        base = {"row": row_index, "category": row["category"]}
        if row["category"] == "UNCOMPARED" or row.get("uncompared"):
            out.append({**base, "kind": "uncompared", "removed": old["own_text"] if old else "",
                        "added": new["own_text"] if new else "", "review": None,
                        "uncompared": row.get("uncompared")})
            continue
        if row["category"] in ("ADDED", "DELETED"):
            out.append({**base, "kind": "block", "removed": old["own_text"] if old else "",
                        "added": new["own_text"] if new else "", "review": None})
            continue
        for change_index, change in enumerate(row.get("word_changes") or []):
            span_o, span_n = change.get("old_span"), change.get("new_span")
            out.append({
                **base, "kind": "word",
                "removed": old["own_text"][span_o["start"]:span_o["end"]] if span_o and old else "",
                "added": new["own_text"][span_n["start"]:span_n["end"]] if span_n and new else "",
                "review": review.get((row_index, change_index)),
            })
    return out


EDGE_PUNCT = ".,;:!?\"'()[]“”‘’…"


def _match_tokens(text_or_tokens) -> list[str]:
    """Tokens with sentence punctuation stripped from both ends ("1,75%." -> "1,75%"), empty ones dropped."""
    toks = tokens(text_or_tokens) if isinstance(text_or_tokens, str) else text_or_tokens
    return [t for t in (tok.strip(EDGE_PUNCT) for tok in toks) if t]


def _contains(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return any(haystack[i:i + n] == needle for i in range(len(haystack) - n + 1))


def matches(expected: dict, found: dict) -> bool:
    if found.get("kind") == "uncompared":
        return False
    removed, added = (_match_tokens(t) for t in diff_tokens(expected["old"], expected["new"]))
    if not (removed or added):
        return False
    got_removed, got_added = _match_tokens(found["removed"]), _match_tokens(found["added"])
    if found.get("kind") == "block":
        # A whole ADDED/DELETED row only detects a one-sided change that is exactly that row.
        if removed and added:
            return False
        return (got_removed, got_added) == (removed, added)
    if removed and not _contains(got_removed, removed):
        return False
    if added and not _contains(got_added, added):
        return False
    return True


def review_lines(body: dict) -> dict[str, list[str]]:
    out = {}
    for side in ("old", "new"):
        out[side] = [line["text"] for page in body[side + "_document"].get("ocr_pages", [])
                     for line in page["lines"] if line["needs_review"]]
    return out


def on_review_line(found: dict, flagged: dict[str, list[str]]) -> bool:
    for side, key in (("old", "removed"), ("new", "added")):
        frag = norm(found[key])
        if frag and any(frag in norm(line) for line in flagged[side]):
            return True
    return False


def oracle_corrections(body: dict, case: dict) -> dict:
    """The user checks every line the UI asks about: lines flagged needs_review and lines that carry a change
    labelled "Cần đối chiếu OCR" (ocr_review). Each is replaced with the closest answer line."""
    reviewed = {"old": [], "new": []}
    for found in detected_changes(body):
        if found["review"] in LOUD_REASONS:
            reviewed["old"].append(norm(found["removed"]))
            reviewed["new"].append(norm(found["added"]))
    corrections = {"old": {}, "new": {}}
    for side in ("old", "new"):
        truth_lines = [line for page in case[side]["pages"] for line in page["text"].split("\n") if line.strip()]
        for page in body[side + "_document"].get("ocr_pages", []):
            for line in page["lines"]:
                text = norm(line["text"])
                asked = line["needs_review"] or any(frag and frag in text for frag in reviewed[side])
                if not asked:
                    continue
                best = max(truth_lines, key=lambda t: SequenceMatcher(a=norm(t), b=text).ratio())
                if norm(best) != text:
                    corrections[side][line["id"]] = best
    return corrections


def run_case(data: Path, case: dict, mode: str, bodies: Path | None = None) -> dict:
    from fastapi.testclient import TestClient

    from app.main import app

    files = lambda: {side + "_file": (case[side]["file"], (data / case[side]["file"]).read_bytes(), "application/pdf")
                     for side in ("old", "new")}
    started = time.monotonic()
    with TestClient(app) as client:
        resp = client.post(URL, files=files())
        body = resp.json()
        result = {"id": case["id"], "category": case["category"], "mode": mode, "http": resp.status_code}
        corrections = None
        if resp.status_code == 200 and mode == "corrected":
            corrections = oracle_corrections(body, case)
            if corrections["old"] or corrections["new"]:
                resp = client.post(URL, files=files(),
                                   data={"ocr_corrections": json.dumps(corrections, ensure_ascii=False)})
                body = resp.json()
                result["http"] = resp.status_code
        result["corrected_lines"] = sum(len(v) for v in (corrections or {}).values())
    result["seconds"] = round(time.monotonic() - started, 3)
    result["peak_rss_kib_children"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    if result["http"] != 200:
        result["error"] = body
        return result
    if bodies:
        bodies.mkdir(parents=True, exist_ok=True)
        (bodies / f"{mode}-{case['id']}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    result.update(score(body, case))
    return result


def score(body: dict, case: dict, found: list[dict] | None = None) -> dict:
    found = detected_changes(body) if found is None else found
    flagged = review_lines(body)
    expected = case["changes"]
    compared = [f for f in found if f["kind"] != "uncompared"]
    matched = [[f for f in compared if matches(exp, f)] for exp in expected]
    hit = [bool(m) for m in matched]
    false_pos = [f for f in compared if not any(matches(exp, f) for exp in expected)]
    loud = lambda f: f["review"] in LOUD_REASONS or on_review_line(f, flagged)
    with_reason = lambda reason: sum(any(f["review"] == reason for f in m) for m in matched)
    pages = {side: body[side + "_document"].get("ocr_pages", []) for side in ("old", "new")}
    return {
        "scorer_version": SCORER_VERSION,
        "expected": len(expected), "tp": sum(hit), "missed": len(expected) - sum(hit),
        "missed_labels": [exp["label"] for exp, ok in zip(expected, hit) if not ok],
        # cases_review.py: changes on an unreadable page are marked expect="uncompared" (cannot be detected).
        "missed_expected_uncompared": sum(not ok and exp.get("expect") == "uncompared"
                                          for exp, ok in zip(expected, hit)),
        "tp_labels": [exp["label"] for exp, ok in zip(expected, hit) if ok],
        "false_positives": len(false_pos),
        "false_positives_flagged": sum(loud(f) for f in false_pos),
        "false_positives_ocr_source_only": sum(f["review"] == "ocr_source" and not loud(f) for f in false_pos),
        "false_positives_silent": sum(not f["review"] and not loud(f) for f in false_pos),
        "false_positives_block": sum(f["kind"] == "block" for f in false_pos),
        "uncompared_rows": sum(f["kind"] == "uncompared" for f in found),
        "uncompared_examples": [{k: f[k] for k in ("removed", "added", "uncompared")}
                                for f in found if f["kind"] == "uncompared"][:8],
        # Expected changes whose detection carries a loud OCR label (tp_flagged kept for old readers).
        "tp_flagged": sum(any(f["review"] in LOUD_REASONS for f in m) for m in matched),
        "tp_ocr_variant": with_reason("ocr_variant"),
        "tp_ocr_variant_labels": [exp["label"] for exp, m in zip(expected, matched)
                                  if any(f["review"] == "ocr_variant" for f in m)],
        "tp_ocr_low_confidence": with_reason("ocr_low_confidence"),
        "tp_ocr_source": with_reason("ocr_source"),
        "false_positive_examples": [{k: f[k] for k in ("kind", "removed", "added", "review")} for f in false_pos[:8]],
        "ocr_pages": sum(len(v) for v in pages.values()),
        "ocr_failed_pages": sum(p["status"] in ("failed", "timeout") for v in pages.values() for p in v),
        "needs_review_lines": sum(len(v) for v in flagged.values()),
        "needs_review": body.get("needs_review"),
        "ocr_seconds_total": None,
    }


SUM_KEYS = ("expected", "tp", "missed", "missed_expected_uncompared", "false_positives", "false_positives_flagged",
            "false_positives_ocr_source_only", "false_positives_silent", "false_positives_block",
            "uncompared_rows", "tp_flagged", "tp_ocr_variant", "tp_ocr_low_confidence", "tp_ocr_source",
            "corrected_lines", "ocr_pages", "ocr_failed_pages", "needs_review_lines")


def _aggregate(sel: list[dict], all_rows: list[dict]) -> dict:
    out = {"cases": len(sel)}
    # .get: rows written by scorer v1 lack the v2 fields; they sum as 0.
    out.update({key: sum(r.get(key) or 0 for r in sel) for key in SUM_KEYS})
    out["seconds_per_case_mean"] = round(sum(r["seconds"] for r in sel) / len(sel), 3) if sel else None
    out["peak_rss_mib_max"] = round(max((r["peak_rss_kib_children"] for r in sel), default=0) / 1024, 1)
    out["errors"] = sum(1 for r in all_rows if r.get("http") != 200)
    return out


def summarize(rows: list[dict], modes: list[str]) -> dict:
    """``mode/category`` (same keys as scorer v1 plus the v2 split) and ``mode/all`` totals per mode."""
    summary = {}
    for mode in modes:
        for cat in sorted({r.get("category") for r in rows if r.get("category")}) + ["all"]:
            pick = [r for r in rows if r.get("mode") == mode and (cat == "all" or r.get("category") == cat)]
            summary[f"{mode}/{cat}"] = _aggregate([r for r in pick if r.get("http") == 200], pick)
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--modes", default="auto,corrected")
    parser.add_argument("--case", default=None, help="internal: run one case in this process")
    parser.add_argument("--mode", default=None)
    parser.add_argument("--bodies", type=Path, default=None,
                        help="save each final API response as BODIES/<mode>-<case>.json (for --rescore)")
    parser.add_argument("--rescore", type=Path, default=None,
                        help="score saved responses from this folder instead of calling the app")
    args = parser.parse_args(argv)
    answer = json.loads((args.data / "answer.json").read_text(encoding="utf-8"))
    if args.rescore:
        rows = []
        for mode in args.modes.split(","):
            for case in answer["cases"]:
                path = args.rescore / f"{mode}-{case['id']}.json"
                if not path.exists():
                    continue
                body = json.loads(path.read_text(encoding="utf-8"))
                rows.append({"id": case["id"], "category": case["category"], "mode": mode, "http": 200,
                             "corrected_lines": None, "seconds": 0.0, "peak_rss_kib_children": 0,
                             **score(body, case)})
        out = {"rescored_from": str(args.rescore), "scorer_version": SCORER_VERSION,
               "summary": summarize(rows, args.modes.split(",")), "rows": rows}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(out["summary"], ensure_ascii=False, indent=1))
        return 0
    if args.case:
        import logging
        logging.basicConfig(level=logging.WARNING)
        case = next(c for c in answer["cases"] if c["id"] == args.case)
        print(json.dumps(run_case(args.data, case, args.mode, args.bodies), ensure_ascii=False))
        return 0
    rows = []
    for mode in args.modes.split(","):
        for case in answer["cases"]:
            proc = subprocess.run([sys.executable, "-m", "experiments.ocr_bench.run_app_pairs", "--data", str(args.data),
                                   "--out", "-", "--case", case["id"], "--mode", mode,
                                   *(["--bodies", str(args.bodies)] if args.bodies else [])],
                                  capture_output=True, text=True, env=os.environ)
            line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                row = {"id": case["id"], "mode": mode, "http": None, "error": proc.stderr[-500:]}
            if row.get("http") != 200:
                row["stderr_tail"] = proc.stderr[-2000:]
            rows.append(row)
            print(mode, case["id"], {k: row.get(k) for k in ("http", "tp", "missed", "false_positives",
                                                              "false_positives_flagged", "uncompared_rows",
                                                              "tp_ocr_variant", "seconds")}, flush=True)
    summary = summarize(rows, args.modes.split(","))
    out = {"engine": os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract"), "platform": sys.platform,
           "scorer_version": SCORER_VERSION, "summary": summary, "rows": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
