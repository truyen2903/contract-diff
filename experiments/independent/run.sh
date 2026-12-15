#!/usr/bin/env bash
# Linux, launch from repository root. Re-use the exact same PDFs between commits.
set -euo pipefail
data="$(realpath "${1:?generated data directory required}")"
ref="$(git rev-parse --verify "${2:?revision required}^{commit}")"
python="$PWD/.venv/bin/python"
suite="$PWD/experiments/independent"
(cd "$data" && sha256sum -c "$suite/SHA256SUMS") >&2
temp="$(mktemp -d)"
trap 'rm -rf "$temp"' EXIT
# The scorer and simulated corrections are frozen to the baseline.
git archive "$ref" app | tar -xf - -C "$temp"
git archive bf5302e experiments/ocr_bench/run_app_pairs.py | tar -xf - -C "$temp"
cd "$temp"
export CONTRACTDIFF_OCR_CACHE="$temp/cache"
"$python" -m experiments.ocr_bench.run_app_pairs --data "$data" --out "$temp/results.json" \
  --bodies "$temp/results" >&2
cp "$data/answer.json" .
"$python" "$suite/report.py" "$temp" results
