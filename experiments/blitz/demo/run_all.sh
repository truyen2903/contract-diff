#!/bin/bash
cd "$(dirname "$0")"
for p in 01-text-semantic 02-structured-moves 03-table-heavy-noise 04-mixed-annex-moved 05-long-contract 06-table-borderless-multipage 07-table-wide-14col 08-table-grouped-header; do
  /home/truien/contract-diff/.venv/bin/python ui_demo.py $p cand base
done
