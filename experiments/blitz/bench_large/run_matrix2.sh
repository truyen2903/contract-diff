#!/bin/bash
# Stage 2: very high alignment budgets (x1000; PDF stream limits x20) to measure the true algorithmic cost.
PY=/home/truien/contract-diff/.venv/bin/python
cd "$(dirname "$0")"
$PY bench_large.py synth_50,synth_100,real_50,real_100,real_200 raised1000 --timeout 900
$PY bench_large.py synth_500 raised1000 --timeout 2400
$PY bench_large.py synth_200,synth_500 raised1000 --self --timeout 2400
$PY bench_large.py real_500 raised1000 --timeout 2400
$PY bench_large.py synth_200 raised1000 --profile --timeout 1800
$PY bench_large.py synth_500 raised1000 --profile --timeout 3000
echo DONE
