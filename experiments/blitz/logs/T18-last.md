F1–F3 are complete. Full T16 evaluation parity remains blocked by table and entity differences reproduced with the original alignment code.

- **F1 fixed.** Both pruning paths now use the true second-best score when an anchor has exactly two witnesses. Reviewer seed 202 retains `n-11` at `0.409615`, matching the reference. [clause_aligner.py](/home/truien/contract-diff-table-diff/app/engines/clause_aligner.py:150)
- **F2 fixed.** The bound pass uses a capped `prune_work` diagnostic and preserves the reference pair and posting charges. Seed 209 completes at `4,830,265` score-work units versus `4,902,722` in the reference. [clause_aligner.py](/home/truien/contract-diff-table-diff/app/engines/clause_aligner.py:503) · [BLOCKERS.md](/home/truien/contract-diff-table-diff/BLOCKERS.md)
- **F3 verified.** All 48 targeted tests passed, including 30 sparse seeds, the two-seed regression, the title fallback, and the 249×247 production case. Reviewer fuzz found zero differences across 330 default and 300 exhaustive comparisons. All 173 reference-successful documents in the 300-document production run matched, with zero optimized-only errors or counter overages. [test_perf_alignment.py](/home/truien/contract-diff-table-diff/tests/test_perf_alignment.py:123)

**Alignment time in `raised1000`**, measured sequentially with the 12 GiB address-space cap and at least 13.7 GiB available RAM.

| Synthetic pair | Before | After |
|---|---:|---:|
| 100 pages | 11.83 s | 12.11 s |
| 200 pages | 32.83 s | 28.94 s |

Scorer v2 matched T16 on all 40 pairs. Full deterministic records matched on 37 of 40. The control reproduced the table-output differences on pairs 19 and 21 and the `table_entities` differences on 19, 21, and 40. [Candidate report](/home/truien/contract-diff-table-diff/experiments/blitz/results/candidate-t18.json) · [BLOCKERS-T18.md](/home/truien/contract-diff-table-diff/BLOCKERS-T18.md)