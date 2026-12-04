#!/bin/bash
# FINAL matrix: sequential, one heavy run at a time. Old=/tmp/.../wtOld (cfee62a), New=/tmp/.../wtNew (07c8015).
PY=/home/truien/contract-diff/.venv/bin/python
cd "$(dirname "$0")"
S="synth_10 synth_25 synth_50 synth_75 synth_100"; S=${S// /,}
$PY bench_final.py $S,real_50,real_100 prod_worker,prod_direct --timeout 300
$PY bench_final.py synth_150,synth_500,real_200 prod_worker --timeout 300
$PY bench_final.py $S --self prod_direct --timeout 300
$PY bench_final.py synth_10,synth_25,synth_50,synth_75,synth_100,synth_150,synth_200,synth_300,real_50,real_100,real_200 raised --timeout 3000
$PY bench_final.py synth_500 raised --timeout 3000
$PY bench_final.py synth_10,synth_25,synth_50,synth_75,synth_100,synth_150,synth_200,synth_300,real_50,real_100,real_200 raised --self --timeout 3000
$PY bench_final.py synth_500 raised --self --timeout 3000
echo DONE
