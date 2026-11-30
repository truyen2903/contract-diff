"""Compare 14 observable Phase A status/body pairs in fresh processes against a git revision."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def snapshot():
    from fastapi.testclient import TestClient
    from app.main import app

    result = {}
    with TestClient(app) as client:
        def record(name, response):
            result[name] = [response.status_code, hashlib.sha256(response.content).hexdigest()]

        record("health", client.get("/api/v1/health"))
        for name, body in (
            ("unchanged", {"old_text": "old", "new_text": "old"}),
            ("whitespace", {"old_text": "a\nb", "new_text": "a b"}),
            ("replace", {"old_text": "Một ba", "new_text": "Một hai"}),
            ("blank", {"old_text": " ", "new_text": "ok"}),
            ("missing", {"old_text": "ok"}),
            ("invalid_type", {"old_text": 2, "new_text": "ok"}),
            ("too_long", {"old_text": "a" * 500001, "new_text": "ok"}),
        ):
            record(name, client.post("/api/v1/comparisons/text", json=body))
        pdf = {key: (key + ".pdf", (ROOT / "tests/fixtures" / f"contract_{key}.pdf").read_bytes(),
                     "application/pdf") for key in ("old", "new")}
        record("extract", client.post("/api/v1/documents/extract", files={"file": pdf["old"]}))
        record("invalid_header", client.post("/api/v1/documents/extract", files={"file": ("bad.pdf", b"x")}))
        record("corrupt", client.post("/api/v1/documents/extract", files={"file": ("bad.pdf", b"%PDF-broken")}))
        for name, files in (("compare_pdf", {"old_file": pdf["old"], "new_file": pdf["new"]}),
                            ("same_pdf", {"old_file": pdf["old"], "new_file": pdf["old"]}),
                            ("missing_pdf", {"old_file": pdf["old"]})):
            record(name, client.post("/api/v1/comparisons/pdf", files=files))
    return result


def compare(revision):
    def observe(folder):
        env = dict(os.environ, PYTHONPATH=str(folder), PYTHONDONTWRITEBYTECODE="1")
        raw = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--snapshot"],
                                      env=env, cwd=folder, timeout=60)
        return json.loads(raw)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".b2-api-") as directory:
        archive = subprocess.check_output(["git", "archive", "--format=zip", revision, "app"], cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            for entry in files.namelist():
                if entry.endswith(".py"):
                    files.extract(entry, directory)
        before = observe(directory)
    after = observe(ROOT)
    if before != after:
        raise ValueError(f"Phase A mismatch: {[key for key in before if before[key] != after.get(key)]}")
    return {"revision": revision, "matched": len(after), "status_and_body_sha256": after}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    print(json.dumps(snapshot() if args.snapshot else compare(args.revision), indent=2))
