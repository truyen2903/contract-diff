#!/bin/bash
# Sequential, one heavy run at a time.
PY=/home/truien/contract-diff/.venv/bin/python
cd "$(dirname "$0")"
ALL=synth_50,synth_100,synth_200,synth_500,real_50,real_100,real_200,real_500
$PY bench_large.py $ALL prod_worker,prod_direct --timeout 300
$PY bench_large.py synth_50,synth_100,synth_200,real_50,real_100,real_200 raised
$PY bench_large.py synth_50,synth_100,synth_200,synth_500,real_50,real_100,real_200,real_500 raised --self --timeout 1800
$PY bench_large.py synth_500,real_500 raised --timeout 1800
$PY bench_large.py synth_200 raised --profile --timeout 1800
$PY bench_large.py synth_500 raised --profile --timeout 2400
echo DONE
