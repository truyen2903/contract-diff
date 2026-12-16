"""Run the frozen scorer on an immutable, source-separated holdout checkout."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FROZEN_SCORER = "bf5302e"
GENERATION_CHECKSUM = "09508d198afeae6d50a46c8f48b0e51a0167c0b4c27c158228abc49a903c33e6"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve(revision):
    return subprocess.check_output(["git", "rev-parse", "--verify", f"{revision}^{{commit}}"],
                                   cwd=ROOT, text=True).strip()


def archive(revision, file, destination):
    contents = subprocess.check_output(["git", "archive", revision, file], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(contents)) as files:
        files.extractall(destination, filter="data")


def validate_data(data):
    manifest = data / "SHA256SUMS"
    if sha256(manifest) != GENERATION_CHECKSUM:
        raise ValueError("Holdout generation checksum differs from the frozen manifest")
    for entry in manifest.read_text(encoding="utf-8").splitlines():
        checksum, filename = entry.split("  ", 1)
        if sha256(data / filename) != checksum:
            raise ValueError(f"Holdout bytes differ for {filename}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="Committed candidate SHA")
    parser.add_argument("data", type=lambda path: Path(path).resolve())
    parser.add_argument("output", type=lambda path: Path(path).resolve())
    args = parser.parse_args()
    validate_data(args.data)
    revision = resolve(args.revision)
    args.output.mkdir(parents=True, exist_ok=False)
    args.output.joinpath("SHA.txt").write_text(revision + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="contractdiff-holdout-") as checkout:
        archive(revision, "app", checkout)
        archive(FROZEN_SCORER, "experiments/ocr_bench/run_app_pairs.py", checkout)
        env = os.environ.copy()
        for variable in list(env):
            if variable.startswith("CONTRACTDIFF_"):
                del env[variable]
        env["CONTRACTDIFF_OCR_CACHE"] = str(Path(checkout) / "cache")
        cmd = [
            sys.executable, "-m", "experiments.ocr_bench.run_app_pairs",
            "--data", str(args.data),
            "--bodies", str(args.output / "bodies"),
            "--out", str(args.output / "report.json"),
        ]
        with (args.output / "run.log").open("w", encoding="utf-8") as log:
            subprocess.run(cmd, cwd=checkout, env=env, stdout=log, stderr=log, check=True)
    from experiments.generalization.holdout_report import report

    result = json.dumps(report(args.data, args.output), ensure_ascii=False, indent=2)
    args.output.joinpath("metrics.json").write_text(result + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
