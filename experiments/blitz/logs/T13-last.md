Alignment ran 29–35% faster across the three synthetic sizes. The complete results matched the baseline byte for byte, and all 40 BLITZ v2 pairs matched `orch-t12-v2.json` on every field except elapsed time and peak RSS.

| Synthetic pages | Wall time (s) | Alignment (s) | Peak RSS (MiB) | Full-score pairs |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 32.94 → 30.46 | 11.70 → 8.29 | 283.25 → 272.54 | 93,254 → 76,189 |
| 200 | 77.18 → 67.69 | 43.12 → 29.61 | 586.68 → 538.22 | 355,012 → 272,710 |
| 500 | 331.96 → 255.86 | 246.29 → 161.19 | 2,122.20 → 1,607.97 | 2,312,991 → 1,771,469 |

The table shows one before and one after run per size in `raised1000` mode. Full SHA-256 digests and per-pair results are in the [benchmark report](/home/truien/contract-diff-perf/experiments/blitz/bench_large/logs/perf-t13/REPORT.md) and [BLITZ report](/home/truien/contract-diff-perf/experiments/blitz/bench_large/logs/perf-t13/perf-t13.json).

- **Candidate generation** uses a position band and selective title keys to seed scores. Rare-term postings and cosine bounds eliminate a pair only when it falls below the lexical floor or when it can neither enter the assignment nor affect either endpoint’s reported alternatives. [clause_aligner.py:510](/home/truien/contract-diff-perf/app/engines/clause_aligner.py:510)
- **Scoring** walks the smaller normalized sparse vector, preserves `math.fsum`, and reuses word cosine when a bound needs it before full scoring. Title scoring memoizes normalized pairs and uses exact bit-parallel edit distance on cache misses. [clause_aligner.py:429](/home/truien/contract-diff-perf/app/engines/clause_aligner.py:429), [similarity.py:271](/home/truien/contract-diff-perf/app/engines/similarity.py:271)
- **Verification** covered 204 targeted tests, including exact comparisons against the exhaustive scorer on randomized inputs, duplicate titles, repeated boilerplate, moved articles, and empty articles. The two TestClient cases were deselected. [test_perf_alignment.py](/home/truien/contract-diff-perf/tests/test_perf_alignment.py)

Production limits are unchanged. The bound pass adds index work, and the resource that trips first under tight limits can differ. The accounting is documented in [BLOCKERS.md](/home/truien/contract-diff-perf/BLOCKERS.md).

PDF extraction is now the largest measured stage at 100 and 200 pages. At 500 pages, alignment still dominates. Dense article sets can still require quadratic candidate enumeration and exact character cosine for pairs the bounds cannot eliminate.