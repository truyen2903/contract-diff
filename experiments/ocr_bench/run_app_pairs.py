"""Đo luồng so sánh THẬT của ContractDiff (API /api/v1/comparisons/structured/pdf) trên các cặp PDF có đáp án.

Khác với ``run_pairs.py`` (lớp OCR tạm của benchmark engine), script này gọi đúng endpoint của ứng dụng,
gồm giai đoạn OCR tích hợp (app/extractors/ocr_lite), cache, cờ cần đối chiếu và sửa chữ.

Mỗi cặp chạy trong một tiến trình con riêng để đo thời gian và RAM đỉnh (RUSAGE_CHILDREN gồm runner OCR
và worker so sánh). Hai chế độ:
- ``auto``: kết quả tự động.
- ``corrected``: mô phỏng người dùng sửa MỌI dòng OCR bị đánh ``needs_review`` thành đúng dòng đáp án
  (dòng đáp án giống nhất theo khoảng cách ký tự), gửi ``ocr_corrections`` rồi so sánh lại.
  Đây là cận trên của hiệu quả sửa tay, không phải đo người dùng thật.

Chấm điểm (kỹ thuật, dữ liệu tổng hợp):
- Mỗi thay đổi đáp án có token khác nhau giữa cũ và mới. Một thay đổi phát hiện được (một word_change,
  hoặc toàn bộ nội dung hàng ADDED/DELETED) KHỚP nếu phần bị bỏ chứa token cũ khác biệt và phần được thêm
  chứa token mới khác biệt (thay đổi một phía chỉ xét phía đó).
- TP = thay đổi đáp án có ít nhất một phát hiện khớp; bỏ sót = phần còn lại.
- Báo thừa = phát hiện không khớp thay đổi đáp án nào. Tách riêng báo thừa nằm trên dòng OCR
  ``needs_review`` (giao diện gắn "cần đối chiếu") và báo thừa "im lặng".

Chạy: ``.venv/bin/python -m experiments.ocr_bench.run_app_pairs --data DIR --out results/app-pairs.json``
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
    nodes = {side: {n["node_id"]: n for n in body[side + "_document"]["nodes"]} for side in ("old", "new")}
    out = []
    review = {(item["row"], item["change"]): item["reason"] for item in body.get("ocr_review", [])}
    for row_index, row in enumerate(body["alignments"]):
        if row["category"] == "UNCHANGED":
            continue
        old = nodes["old"].get(row.get("old_node_id"))
        new = nodes["new"].get(row.get("new_node_id"))
        if row["category"] in ("ADDED", "DELETED") or not row.get("word_changes"):
            if row["category"] in ("ADDED", "DELETED"):
                out.append({"removed": old["own_text"] if old else "", "added": new["own_text"] if new else "",
                            "category": row["category"], "review": None})
            continue
        for change_index, change in enumerate(row["word_changes"]):
            span_o, span_n = change.get("old_span"), change.get("new_span")
            out.append({
                "removed": old["own_text"][span_o["start"]:span_o["end"]] if span_o and old else "",
                "added": new["own_text"][span_n["start"]:span_n["end"]] if span_n and new else "",
                "category": row["category"], "review": review.get((row_index, change_index)),
            })
    return out


def matches(expected: dict, found: dict) -> bool:
    removed, added = diff_tokens(expected["old"], expected["new"])
    got_removed, got_added = norm(found["removed"]), norm(found["added"])
    if removed and not all(tok in got_removed for tok in removed):
        return False
    if added and not all(tok in got_added for tok in added):
        return False
    return bool(removed or added)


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
        if found["review"]:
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


def run_case(data: Path, case: dict, mode: str) -> dict:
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
    found = detected_changes(body)
    flagged = review_lines(body)
    expected = case["changes"]
    hit = [any(matches(exp, f) for f in found) for exp in expected]
    false_pos = [f for f in found if not any(matches(exp, f) for exp in expected)]
    pages = {side: body[side + "_document"].get("ocr_pages", []) for side in ("old", "new")}
    result.update({
        "expected": len(expected), "tp": sum(hit), "missed": len(expected) - sum(hit),
        "missed_labels": [exp["label"] for exp, ok in zip(expected, hit) if not ok],
        "tp_labels": [exp["label"] for exp, ok in zip(expected, hit) if ok],
        "false_positives": len(false_pos),
        "false_positives_flagged": sum(bool(f["review"]) or on_review_line(f, flagged) for f in false_pos),
        "tp_flagged": sum(bool(f["review"]) for f in found if any(matches(exp, f) for exp in expected)),
        "false_positive_examples": [{k: f[k] for k in ("removed", "added", "review")} for f in false_pos[:8]],
        "ocr_pages": sum(len(v) for v in pages.values()),
        "ocr_failed_pages": sum(p["status"] in ("failed", "timeout") for v in pages.values() for p in v),
        "needs_review_lines": sum(len(v) for v in flagged.values()),
        "ocr_seconds_total": None,
    })
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--modes", default="auto,corrected")
    parser.add_argument("--case", default=None, help="internal: run one case in this process")
    parser.add_argument("--mode", default=None)
    args = parser.parse_args(argv)
    answer = json.loads((args.data / "answer.json").read_text(encoding="utf-8"))
    if args.case:
        import logging
        logging.basicConfig(level=logging.WARNING)
        case = next(c for c in answer["cases"] if c["id"] == args.case)
        print(json.dumps(run_case(args.data, case, args.mode), ensure_ascii=False))
        return 0
    rows = []
    for mode in args.modes.split(","):
        for case in answer["cases"]:
            proc = subprocess.run([sys.executable, "-m", "experiments.ocr_bench.run_app_pairs", "--data", str(args.data),
                                   "--out", "-", "--case", case["id"], "--mode", mode],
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
                                                              "false_positives_flagged", "seconds")}, flush=True)
    summary = {}
    for mode in args.modes.split(","):
        for cat in sorted({r.get("category") for r in rows if r.get("category")}):
            sel = [r for r in rows if r["mode"] == mode and r.get("category") == cat and r.get("http") == 200]
            summary[f"{mode}/{cat}"] = {
                "cases": len(sel), "expected": sum(r["expected"] for r in sel), "tp": sum(r["tp"] for r in sel),
                "missed": sum(r["missed"] for r in sel), "false_positives": sum(r["false_positives"] for r in sel),
                "false_positives_flagged": sum(r["false_positives_flagged"] for r in sel),
                "tp_flagged": sum(r["tp_flagged"] for r in sel),
                "corrected_lines": sum(r["corrected_lines"] for r in sel),
                "ocr_pages": sum(r["ocr_pages"] for r in sel),
                "ocr_failed_pages": sum(r["ocr_failed_pages"] for r in sel),
                "needs_review_lines": sum(r["needs_review_lines"] for r in sel),
                "seconds_per_case_mean": round(sum(r["seconds"] for r in sel) / len(sel), 3) if sel else None,
                "peak_rss_mib_max": round(max((r["peak_rss_kib_children"] for r in sel), default=0) / 1024, 1),
                "errors": sum(1 for r in rows if r["mode"] == mode and r.get("category") == cat and r.get("http") != 200),
            }
    out = {"engine": os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract"), "platform": sys.platform,
           "summary": summary, "rows": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
