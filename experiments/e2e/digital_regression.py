"""Hồi quy PDF số: hai phiên bản backend phải trả JSON giống hệt nhau cho các cặp PDF có lớp chữ.

Mỗi cặp được gửi tới ``/api/v1/comparisons/structured/pdf`` bằng TestClient trong một tiến trình con chạy
từ thư mục gốc của từng phiên bản (``app`` được import từ đó). Hai phản hồi được so sánh sau khi bỏ
``ocr_pages`` và ``ocr_review`` (ở mọi mức), vì các trường OCR được phép khác nhau giữa hai phiên bản.

Cặp được dùng (đường dẫn tính từ ``--data-root``, mặc định là repo chứa script này):
- ``tests/fixtures/contract_old.pdf`` / ``contract_new.pdf``;
- ``experiments/ocr_bench/data/pairs/dig-01``, ``dig-02`` (sinh bằng ``experiments.ocr_bench.pairs``;
  bỏ qua kèm ghi chú nếu chưa sinh);
- 41 cặp ``experiments/blitz/**/{old,new}.pdf``.

Chạy:
    # hai thư mục gốc có sẵn (worktree hoặc bản checkout)
    .venv/bin/python experiments/e2e/digital_regression.py --base ~/cdfix-main --head ~/cdfix-c
    # hoặc hai git ref: script tạo worktree tạm (detached) rồi xoá
    .venv/bin/python experiments/e2e/digital_regression.py --base-ref 242acd6 --head-ref HEAD --out /tmp/reg.json

``--python`` chọn trình thông dịch cho tiến trình con (mặc định: trình đang chạy script; venv phải có các
gói của cả hai phiên bản). Mã thoát 1 nếu có cặp khác nhau hoặc lỗi.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

URL = "/api/v1/comparisons/structured/pdf"
IGNORED_KEYS = {"ocr_pages", "ocr_review"}
REPO = Path(__file__).resolve().parents[2]


def pairs(data_root: Path) -> tuple[list[dict], list[str]]:
    found, notes = [], []
    fixtures = data_root / "tests" / "fixtures"
    found.append({"id": "fixtures/contract", "old": fixtures / "contract_old.pdf", "new": fixtures / "contract_new.pdf"})
    for name in ("dig-01", "dig-02"):
        folder = data_root / "experiments" / "ocr_bench" / "data" / "pairs"
        old, new = folder / f"{name}-old.pdf", folder / f"{name}-new.pdf"
        if old.exists() and new.exists():
            found.append({"id": f"ocr_bench/{name}", "old": old, "new": new})
        else:
            notes.append(f"bỏ qua ocr_bench/{name}: chưa sinh (experiments.ocr_bench.pairs)")
    for old in sorted((data_root / "experiments" / "blitz").rglob("old.pdf")):
        new = old.with_name("new.pdf")
        if new.exists():
            found.append({"id": "blitz/" + str(old.parent.relative_to(data_root / "experiments" / "blitz")),
                          "old": old, "new": new})
    missing = [p["id"] for p in found if not (Path(p["old"]).exists() and Path(p["new"]).exists())]
    if missing:
        notes.append("thiếu tệp: " + ", ".join(missing))
    return [p for p in found if p["id"] not in missing], notes


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in IGNORED_KEYS}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def first_difference(a, b, where="$"):
    if type(a) is not type(b):
        return f"{where}: kiểu {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{where}.{key}: chỉ có ở {'base' if key in a else 'head'}"
            diff = first_difference(a[key], b[key], f"{where}.{key}")
            if diff:
                return diff
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{where}: độ dài {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            diff = first_difference(x, y, f"{where}[{i}]")
            if diff:
                return diff
        return None
    return None if a == b else f"{where}: {json.dumps(a, ensure_ascii=False)[:80]} != {json.dumps(b, ensure_ascii=False)[:80]}"


def worker(root: Path, pairs_file: Path, out: Path) -> None:
    """Runs inside ``root``: post every pair, write {id: {"http": code, "body": stripped json}}."""
    sys.path.insert(0, str(root))
    from fastapi.testclient import TestClient

    from app.main import app

    results = {}
    with TestClient(app) as client:
        for pair in json.loads(pairs_file.read_text(encoding="utf-8")):
            files = {side + "_file": (side + ".pdf", Path(pair[side]).read_bytes(), "application/pdf")
                     for side in ("old", "new")}
            resp = client.post(URL, files=files)
            try:
                body = resp.json()
            except ValueError:
                body = {"raw": resp.text[:2000]}
            results[pair["id"]] = {"http": resp.status_code, "body": strip(body)}
    out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")


def run_root(python: str, root: Path, pairs_file: Path, tmp: Path, label: str) -> dict:
    out = tmp / f"{label}.json"
    env = dict(os.environ, PYTHONPATH=str(root), CONTRACTDIFF_OCR_CACHE=str(tmp / f"ocr-cache-{label}"))
    proc = subprocess.run([python, str(Path(__file__).resolve()), "--worker", str(root), "--pairs-file",
                           str(pairs_file), "--worker-out", str(out)], cwd=root, env=env,
                          capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        raise SystemExit(f"{label} ({root}) lỗi:\n{proc.stderr[-3000:]}")
    return json.loads(out.read_text(encoding="utf-8"))


def add_worktree(ref: str, tmp: Path, label: str) -> Path:
    path = tmp / f"wt-{label}"
    subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(path), ref],
                   check=True, capture_output=True, text=True)
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--head", type=Path)
    parser.add_argument("--base-ref")
    parser.add_argument("--head-ref")
    parser.add_argument("--data-root", type=Path, default=REPO)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--pairs-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--worker-out", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        worker(args.worker, args.pairs_file, args.worker_out)
        return 0
    if bool(args.base) == bool(args.base_ref) or bool(args.head) == bool(args.head_ref):
        parser.error("cần đúng một trong --base/--base-ref và một trong --head/--head-ref")

    selected, notes = pairs(args.data_root.resolve())
    worktrees = []
    with tempfile.TemporaryDirectory(prefix="cd-digital-reg-") as directory:
        tmp = Path(directory)
        try:
            roots = {}
            for label, root, ref in (("base", args.base, args.base_ref), ("head", args.head, args.head_ref)):
                if ref:
                    root = add_worktree(ref, tmp, label)
                    worktrees.append(root)
                roots[label] = Path(root).resolve()
            pairs_file = tmp / "pairs.json"
            pairs_file.write_text(json.dumps([{**p, "old": str(p["old"]), "new": str(p["new"])} for p in selected],
                                             ensure_ascii=False), encoding="utf-8")
            results = {label: run_root(args.python, root, pairs_file, tmp, label) for label, root in roots.items()}
        finally:
            for path in worktrees:
                subprocess.run(["git", "-C", str(REPO), "worktree", "remove", "--force", str(path)],
                               capture_output=True, text=True)

    rows = []
    for pair in selected:
        a, b = results["base"].get(pair["id"]), results["head"].get(pair["id"])
        if a is None or b is None:
            rows.append({"id": pair["id"], "status": "error", "detail": "thiếu kết quả"})
            continue
        diff = first_difference(a, b)
        status = "identical" if diff is None else "different"
        if a["http"] != 200 or b["http"] != 200:
            status = status if status == "different" else "identical-non200"
        rows.append({"id": pair["id"], "status": status, "http": [a["http"], b["http"]], "first_difference": diff})
    summary = {status: sum(r["status"] == status for r in rows)
               for status in ("identical", "identical-non200", "different", "error")}
    report = {"base": str(args.base_ref or args.base), "head": str(args.head_ref or args.head),
              "ignored_keys": sorted(IGNORED_KEYS), "pairs": len(rows), "summary": summary, "notes": notes,
              "rows": rows}
    for row in rows:
        if row["status"] != "identical":
            print(row["status"], row["id"], row.get("http"), row.get("first_difference") or row.get("detail"))
    print(json.dumps({k: report[k] for k in ("base", "head", "pairs", "summary", "notes")}, ensure_ascii=False, indent=1))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if summary["different"] == 0 and summary["error"] == 0 and summary["identical-non200"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
