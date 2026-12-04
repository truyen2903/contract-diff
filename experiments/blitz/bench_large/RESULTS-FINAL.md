# ContractDiff FINAL large-document stress test (OLD cfee62a vs NEW 07c8015)

OLD = worktree of /home/truien/contract-diff-int @ cfee62a; NEW = frozen worktree of /home/truien/contract-diff-table-diff @ 07c8015 (both under the scratchpad, `wtOld`/`wtNew`). No app/, tests/, frontend/ edit, no commit. Each run = fresh child process, RLIMIT_AS 12 GiB, MemAvailable >= 8 GiB gate (never tripped; ~19-20 GiB free), one run at a time, 3000 s timeout (never reached; longest run 343 s).
Reproduce: `gen_final.py all` (data/final/, truth recorded in `*_truth.json` + sha256 in MANIFEST.json BEFORE any run), `run_final.sh`, `run_diag500.py`, `make_final_tables.py`. Raw: `results/final-*.json`; tables: `results/final-tables.md` (reproduced below).
Modes: production = default config (prod_worker = run_in_worker 30 s/768 MiB/1.5 GiB AS; prod_direct = same function, no OS caps); raised = child-only override: alignment/B3/table budgets x1000, PDF stream caps x20, pages 2000, timeout 7200 s (parameters set on app.core.config inside the child before other imports).

## Synthetic documents (gen_final.py)
10/25/50/75/100/150/200/300/500 pages (old/new pages: 11/11, 25/26, 51/51, 75/74, 100/100, 149/148, 198/197, 295/292, 497/497); clauses 139 ... 7217 (14/page); tables 6 ... 200 (7 columns incl. free-text note column; 70% in articles, 30% in annexes); 2-12 annexes (PHU LUC n); 12% verbatim boilerplate clauses (40-sentence pool) + 10% near-duplicates; running header + "... - Trang N / M" footer on every page. Injected truth per size (e.g. 500p): prose numeric 120 (money/percent/date/days/qty), prose negation 70, table numeric 160 (qty, price, note percent/date/months, note negation flips), simultaneous edits (negation+number in one clause; qty+price+negation in one table row), clause add 20 / delete 20 / move 10, row add 20 / delete 20 / reorder 10, 2 annex moves. Real pairs (50/100/200 pages from real_contracts, _h3, _h4 only; h5 unused): page deletes + duplicates + swapped pairs (page-level truth only).
Generator notes: (1) a first footer variant "Trang N / M - text" (page number mid-line) was NOT stripped by layout_cleaner (only trailing page numbers are) and corrupted clause parsing at page boundaries; I switched to the supported suffix form. This is a real limitation: footers with a mid-line page number leak into clauses. (2) Annexes are parsed as ONE PARAGRAPH blob each (annex clauses are not structured) in both trees; annex-internal edits are scored by word_change overlap, "annex moved" = blob row not UNCHANGED (weak criterion). (3) Tables are embedded in the preceding CLAUSE node's text (caption + grid).

## Headline findings
1. Production limits: NO dense synthetic document of >= 50 pages completes (score_work budget 5M trips at 50 pages, both trees, ~8 s); 10 and 25 pages complete only as PARTIAL (B3 entity budget 512 trips: 520/515 entities at 25p; at 10p too). Page cap (100) is never the first limit for these documents (synthetic 100p dies in the alignment budget after 13 s). Real PDFs: OLD trips score_work at 50 pages; NEW completes (PARTIAL, B3 entity limit) at 50 and 100 pages in 10 s / 17 s (inside the 30 s worker timeout; worker RSS ~62 MB parent + child <= 175 MB direct). 150+ pages: PDFPageLimitError for both trees (instant).
2. Isolated raised mode: both trees complete 10..500 pages (old COMPLETE everywhere; new COMPLETE to 300, PARTIAL at 500 synth and real_200) with <= 1.5 GiB RSS and <= 216 s. NEW is faster than OLD from 50 pages up (500p: 168 s vs 216 s; align_documents 100 s vs 146 s) with ~10% lower RSS. Neither the 12 GiB cap nor the 3000 s timeout was approached.
3. Accuracy: prose numeric and negation edits are found 100% in both trees up to 300 pages (500p NEW 113/120 and 62/70, see PARTIAL below). Table edits are where the trees differ: NEW finds all (16/16, 16/16, 32/32 at 10/25/100 pages, 46/47 at 150) vs OLD 24-56%; at 200p NEW 47/64 vs OLD 27/64; at 300/500 both degrade (cause below). Self-compare: 0 changes for every size, both trees, both modes.
4. 500-page table loss = parser-local hard-coded cap MAX_PARSE_TABLE_CELLS = 4000 (see section at the end).


## Cause of the 500-page table accuracy loss (evidence)
Reproduced exactly on the EARLIER 500-page dataset (data/synth_500_*): table numeric 17/50 and rows 16/50 in BOTH trees (earlier report: 16/50, 6+7+2/50). Root cause: **parser layer, a hard-coded module constant `MAX_PARSE_TABLE_CELLS = 4_000` in app/parsers/contract_parser.py (line 20 NEW, 19 OLD)**, a cumulative per-document grid-cell budget consumed in document order by `_detect_table_grids` (line ~1755). It is NOT in app/core/config.py, so the "raised" mode (which scales config MAX_* only) never raised it; once ~4000 cells (~60 tables of 9x7) are used, every later table is silently not parsed as a grid (node gets warnings TABLE_GRID_TOO_LARGE + TABLE_REQUIRES_MANUAL_REVIEW) and is compared as plain text, so no cell_diffs/row statuses are produced. Evidence:
- Raising only that constant to 4,000,000 inside the child (diagnostic, `PARSE_CELLS` env in bench_final_child.py; run_diag500.py, results/final-diag500-parse-cells.json) on the earlier dataset: table numeric 17/50 -> **50/50**, row ops 16/50 -> **50/50**, table-diffs 72 -> 200 (all 200 tables), clause-row false positives 43 -> 3; identical for OLD and NEW. Prose unchanged (100/100).
- Final dataset 500p NEW: table-diffs 60 of 200 tables at default (cell budget ends after ~60 tables), numeric 44/160 -> 130/160 and rows 16/50 -> 40/50 with the cap raised, FP clause rows 85 -> 20. Nodes with TABLE_GRID_TOO_LARGE: OLD 62, NEW 83 (old nodes).
- Not the cause: alignment table budgets (table_cells used 7.9k vs raised x1000 limit; routing limitations empty for OLD), extraction cap (all 200 tables' text present in nodes: item text never "absent_from_nodes"), grid refusal (REFUSED_IRREGULAR only 2-10 tables). The miss-cause classifier (analyze_final.py `why_missed`) attributes 83-94 of the misses to "node paired but no table_diff" = grid not parsed. Table-diff counts by size (NEW): 100p 40/40 tables, 150p 56/60, 200p 57/80, 300p 61/120, 500p 60/200 - the cap bites from ~65 tables on, i.e. at ~150-200 pages of this table density.
- Remaining NEW loss at 500p after raising the cap (30/160 table cells, 10/50 rows, 7/120 prose numeric, 8/70 negations): 25 table-bearing clause nodes (some merged blobs of 5-30 tables) were aligned DELETED (not paired), and processing_status is PARTIAL (SEMANTIC_ANALYSIS_INCOMPLETE: "B3 entity pairing limit exceeded", i.e. entity_delta.pair_entities max_candidates = config.MAX_B3_PAIR_CANDIDATES x1000 per node exceeded by the big merged nodes; DIFF_SEGMENT_APPROXIMATED: Myers step cap on 1 row). OLD does not lose these (no PARTIAL), so this is a NEW-tree regression at 500p for dense tables (also real_200 NEW is PARTIAL: Myers cap).
- Silent failure: processing_status stayed COMPLETE (OLD, and NEW at <= 300p) while 70% of table edits were missed; only per-node warnings flag it.
- Also observed at 300p NEW: table-diffs 61/120 and numeric 48/96 (same cap), OLD 41/96.

## Practical limits
| | OLD cfee62a | NEW 07c8015 |
|---|---|---|
| Production, dense synthetic (numeric-heavy, tables, 14 clauses/page) | PARTIAL at <= 25 pages (B3 entity budget 512); error at >= 50 (score_work 5M, ~8 s) | identical (<= 25 pages PARTIAL; >= 50 score_work error) |
| Production, real PDFs (quote letters/tables) | fails at 50 pages (score_work 5,000,049 > 5M) | completes (PARTIAL) at 50 and 100 pages (page cap), 10 s / 17 s |
| What trips first (production) | B3 entity total (512) for dense numeric text, then score_work (5M) at STAGE1_ARTICLE; page cap 100 and 30 s timeout come later (synthetic 100p reaches 13 s) | same, except real docs where alignment cost is lower |
| Isolated raised, completes within 3000 s / 12 GiB | 500 pages COMPLETE, 216 s, 1.5 GiB (tested max) | 500 pages PARTIAL (complete result but semantic stage incomplete + table loss), 168 s, 1.3 GiB; 300 pages COMPLETE 76 s |
| Extrapolation (not measured) | wall ~n^1.8-2 on align (500p 146 s align); ~1000 pages ~ 12-15 min, RSS ~3 GiB: expected to fit 3000 s/12 GiB | similar, ~25% faster |
Sizes above 500 pages were not tested (not requested). With raised limits, memory (<= 3 GiB at 500p) and time are not binding; correctness is: the 4,000-cell parse cap (silent), B3 pairing cap, MAX_STRUCTURE_NODES (3000) and MAX_COMPACT_BYTES (8 MiB; 500p results are 14+ MB) would all need raising together.

## Recommendations (evidence-based; production limits untouched)
1. Do not raise page counts before fixing the silent table cap: make MAX_PARSE_TABLE_CELLS config-driven and scale it with pages (observed need ~63 cells/table: 12.6k cells at 200 tables), and surface TABLE_GRID_TOO_LARGE in processing_status (currently COMPLETE).
2. NEW tree: investigate why table-bearing clause nodes in large merged blobs are DELETED at 500p and why `pair_entities` trips on nodes with many untabled entities (fixing the grid cap should also shrink these nodes).
3. Safe interim production envelope (measured): real-like documents up to 100 pages on NEW; dense numeric/tabular documents only up to ~25 pages (and then PARTIAL because of the 512 B3-entity budget). Raising MAX_B3_ENTITIES_TOTAL (512 -> ~4-8k) and MAX_SCORE_WORK (5M -> ~50M for <= 100 pages: synth_100 needs ~41-45M) would let 100-page dense documents complete in ~20 s raised-run wall, within the 30 s timeout, RSS < 250 MB; this is untested as a combined production setting.

## Caveats
- Synthetic text is template-generated and numeric-dense (every clause has a number), unusually hard for the B3 entity budgets; real PDFs here are mostly price-quote letters (few structured nodes: 45-50 nodes per 50-200 pages in NEW), so real-PDF accuracy (page-level truth, probe-line matching) is only a coarse signal: deleted-page lines found in DELETED nodes: 8/16 (NEW) vs 16/16 (OLD) at 50 pages, 0/32 vs 8/32 at 100, 8/59 vs 0/59 at 200; duplicated-page: 0-7/16..26; swapped 62/64.. found in changed rows; "changed rows not near affected pages" 2-7 (precision proxy). Neither tree is clearly better on real PDFs. The real PDFs (13-43 MB) exceed the 15 MiB upload limit, so the API upload cap would reject them before these limits matter.
- FP counts for clause rows (e.g. 17/31/85 at 150/300/500 NEW; OLD 17/33/75) are mostly rows the matcher could not explain (page-boundary shifts and table-bearing nodes), not verified one by one; precision at 100 pages NEW is 1.000, at 500 0.74-0.76 both trees.
- Annex move score is weak (blob rows); table "simultaneous" counts and kind-level recalls are in section C.
- Misc: raised mode for 500 pages differs from the earlier report's x20 mode; first synth_100 generation had 101 pages (over the page cap) and was regenerated to <= 100 before all reported synth_100 results; prod runs for synth_100 were re-run on the regenerated file. The earlier-dataset diagnostic reused data/synth_500_* from the previous benchmark (6-column tables).
- Concurrent edits: NEW tree was benchmarked from a frozen worktree of 07c8015; the working tree had unrelated uncommitted files (CHECKPOINT.md, real_contracts*) not under app/.

---
# Full tables (results/final-tables.md)
## A. Production limits (default config; prod_worker = run_in_worker 30 s / 768 MiB / 1.5 GiB AS; prod_direct = no OS caps)

| pair | tree | prod_worker result | wall s | prod_direct result | wall s | self (prod_direct) |
|---|---|---|---|---|---|---|
| synth_10 | old | PARTIAL | 2.0 | PARTIAL | 1.6 | COMPLETE (0 changes) |
| synth_10 | new | PARTIAL | 2.0 | PARTIAL | 1.7 | COMPLETE (0 changes) |
| synth_25 | old | PARTIAL | 4.3 | PARTIAL | 4.0 | PARTIAL (0 changes) |
| synth_25 | new | PARTIAL | 4.3 | PARTIAL | 3.9 | PARTIAL (0 changes) |
| synth_50 | old | AlignmentBudgetError score_work 5,000,841 > 5,000,000 | 7.9 | AlignmentBudgetError score_work 5,000,841 > 5,000,000 | 7.5 | PARTIAL (0 changes) |
| synth_50 | new | AlignmentBudgetError score_work 5,000,608 > 5,000,000 | 8.0 | AlignmentBudgetError score_work 5,000,608 > 5,000,000 | 7.5 | PARTIAL (0 changes) |
| synth_75 | old | AlignmentBudgetError score_work 5,000,320 > 5,000,000 | 11.0 | AlignmentBudgetError score_work 5,000,320 > 5,000,000 | 10.7 | PARTIAL (0 changes) |
| synth_75 | new | AlignmentBudgetError score_work 5,000,433 > 5,000,000 | 11.5 | AlignmentBudgetError score_work 5,000,433 > 5,000,000 | 11.1 | PARTIAL (0 changes) |
| synth_100 | old | AlignmentBudgetError score_work 5,000,766 > 5,000,000 | 13.3 | AlignmentBudgetError score_work 5,000,766 > 5,000,000 | 12.9 | PARTIAL (0 changes) |
| synth_100 | new | AlignmentBudgetError score_work 5,000,805 > 5,000,000 | 13.8 | AlignmentBudgetError score_work 5,000,805 > 5,000,000 | 13.3 | PARTIAL (0 changes) |
| synth_150 | old | PDFPageLimitError (page cap 100) | 0.4 | n/a | - |  |
| synth_150 | new | PDFPageLimitError (page cap 100) | 0.4 | n/a | - |  |
| synth_500 | old | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| synth_500 | new | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| real_50 | old | AlignmentBudgetError score_work 5,000,049 > 5,000,000 | 10.1 | AlignmentBudgetError score_work 5,000,049 > 5,000,000 | 9.6 |  |
| real_50 | new | PARTIAL | 10.0 | PARTIAL | 9.9 |  |
| real_100 | old | AlignmentBudgetError score_work 5,005,123 > 5,000,000 | 16.9 | AlignmentBudgetError score_work 5,005,123 > 5,000,000 | 15.7 |  |
| real_100 | new | PARTIAL | 16.8 | PARTIAL | 16.3 |  |
| real_200 | old | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| real_200 | new | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |

## B. Isolated raised-limit runs (budgets x1000, PDF caps x20, pages 2000, timeout 7200 s; child RLIMIT_AS 12 GiB)

| pair | tree | result | wall s | peak RSS MB | extract s | align_documents s | tables s | pairs | score_work | index_postings | prune_work | nodes old/new | table-diffs (status) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| synth_10 | old | COMPLETE | 1.8 | 68 | 1.363 | 0.188 | 0.008 | 1,544 | 1,002,562 | 37,349 | None | 140/141 | {'COMPLETE': 7, 'REFUSED_IRREGULAR': 3} |
| synth_10 | new | COMPLETE | 1.9 | 69 | 1.342 | 0.162 | 0.024 | 1,816 | 1,032,531 | 42,585 | 0 | 139/142 | {'COMPLETE': 6} |
| synth_25 | old | COMPLETE | 4.3 | 90 | 3.097 | 0.638 | 0.015 | 4,620 | 3,919,091 | 97,019 | None | 343/343 | {'COMPLETE': 17, 'REFUSED_IRREGULAR': 2} |
| synth_25 | new | COMPLETE | 4.3 | 94 | 3.126 | 0.545 | 0.035 | 4,972 | 3,857,153 | 101,751 | 0 | 344/345 | {'COMPLETE': 10} |
| synth_50 | old | COMPLETE | 13.6 | 133 | 9.853 | 2.242 | 0.021 | 14,287 | 14,601,757 | 166,608 | None | 749/750 | {'COMPLETE': 33, 'REFUSED_IRREGULAR': 4} |
| synth_50 | new | COMPLETE | 9.9 | 131 | 6.626 | 1.736 | 0.044 | 14,335 | 13,030,844 | 182,037 | 449221 | 742/744 | {'COMPLETE': 17, 'REFUSED_IRREGULAR': 3} |
| synth_75 | old | COMPLETE | 15.9 | 183 | 9.585 | 4.475 | 0.029 | 38,198 | 29,426,834 | 474,827 | None | 1073/1073 | {'COMPLETE': 46, 'REFUSED_IRREGULAR': 3} |
| synth_75 | new | COMPLETE | 15.0 | 178 | 9.348 | 3.346 | 0.059 | 37,934 | 26,746,652 | 495,767 | 773527 | 1066/1066 | {'COMPLETE': 24, 'REFUSED_IRREGULAR': 6} |
| synth_100 | old | COMPLETE | 20.3 | 230 | 11.222 | 6.692 | 0.044 | 59,304 | 44,936,384 | 677,093 | None | 1392/1394 | {'COMPLETE': 79, 'REFUSED_IRREGULAR': 2} |
| synth_100 | new | COMPLETE | 18.3 | 228 | 11.234 | 4.53 | 0.097 | 62,376 | 41,385,668 | 761,471 | 1114443 | 1389/1391 | {'COMPLETE': 40} |
| synth_150 | old | COMPLETE | 36.1 | 337 | 18.953 | 13.403 | 0.064 | 139,561 | 95,976,608 | 1,659,956 | None | 2048/2051 | {'COMPLETE': 109, 'REFUSED_IRREGULAR': 6} |
| synth_150 | new | COMPLETE | 30.3 | 327 | 17.663 | 8.701 | 0.128 | 146,342 | 89,025,502 | 1,899,666 | 2085432 | 2046/2049 | {'COMPLETE': 56, 'REFUSED_IRREGULAR': 4} |
| synth_200 | old | COMPLETE | 53.1 | 459 | 22.721 | 25.569 | 0.077 | 228,613 | 177,792,792 | 2,225,810 | None | 2811/2814 | {'COMPLETE': 131, 'REFUSED_IRREGULAR': 5} |
| synth_200 | new | COMPLETE | 44.6 | 435 | 23.215 | 16.212 | 0.136 | 228,986 | 164,888,995 | 2,333,204 | 3605198 | 2812/2815 | {'COMPLETE': 57, 'REFUSED_IRREGULAR': 7} |
| synth_300 | old | COMPLETE | 93.9 | 731 | 34.515 | 52.04 | 0.118 | 507,468 | 372,450,485 | 4,746,008 | None | 4116/4122 | {'COMPLETE': 191, 'REFUSED_IRREGULAR': 15} |
| synth_300 | new | COMPLETE | 76.4 | 660 | 33.993 | 34.82 | 0.134 | 524,177 | 349,527,138 | 5,367,451 | 6586994 | 4117/4122 | {'COMPLETE': 61} |
| synth_500 | old | COMPLETE | 215.9 | 1509 | 57.868 | 145.97 | 0.115 | 1,664,100 | 1,063,866,581 | 18,943,153 | None | 7048/7051 | {'COMPLETE': 193, 'REFUSED_IRREGULAR': 6} |
| synth_500 | new | PARTIAL | 167.8 | 1331 | 58.383 | 99.773 | 0.143 | 1,731,958 | 1,016,037,256 | 20,706,808 | 16505040 | 7049/7050 | {'COMPLETE': 60, 'REFUSED_IRREGULAR': 2} |
| real_50 | old | COMPLETE | 9.4 | 123 | 8.204 | 0.738 | 0.001 | 4,463 | 7,948,867 | 143,054 | None | 151/147 | {'COMPLETE': 1} |
| real_50 | new | COMPLETE | 9.0 | 122 | 8.153 | 0.158 | 0.027 | 409 | 1,030,022 | 16,661 | 0 | 45/44 | {'COMPLETE': 31, 'REFUSED_IRREGULAR': 2} |
| real_100 | old | COMPLETE | 15.6 | 165 | 13.951 | 0.946 | 0.001 | 6,481 | 9,467,250 | 224,703 | None | 173/168 | {'COMPLETE': 1} |
| real_100 | new | COMPLETE | 15.9 | 175 | 14.324 | 0.298 | 0.101 | 545 | 1,881,312 | 13,613 | 0 | 48/51 | {'COMPLETE': 87, 'REFUSED_IRREGULAR': 8} |
| real_200 | old | COMPLETE | 31.1 | 263 | 27.422 | 1.376 | 0.001 | 7,512 | 11,298,521 | 317,843 | None | 178/181 | {'COMPLETE': 1} |
| real_200 | new | PARTIAL | 32.4 | 256 | 27.133 | 0.55 | 0.26 | 578 | 3,265,704 | 53,041 | 0 | 50/49 | {'COMPLETE': 205, 'REFUSED_IRREGULAR': 48} |

## C. Accuracy vs injected truth (synthetic, raised mode). found/total

| size | tree | prose num | prose neg | table num | clause add/del/move | annex move | row ops | simultaneous | FP clause rows | FP other rows | FP word chg | FP table rows | FP cells | clause-row precision |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 10 | old | 8/8 | 7/7 | 4/16 | 6/6 | 2/2 | 0/6 | 6/12 | 2 | 0 | 3 | 12 | 0 | 0.889 |
| 10 | new | 8/8 | 7/7 | 16/16 | 6/6 | 1/2 | 6/6 | 12/12 | 4 | 0 | 3 | 1 | 0 | 0.800 |
| 25 | old | 8/8 | 7/7 | 8/16 | 6/6 | 2/2 | 4/6 | 9/12 | 3 | 0 | 0 | 1 | 4 | 0.857 |
| 25 | new | 8/8 | 7/7 | 16/16 | 6/6 | 2/2 | 6/6 | 12/12 | 3 | 0 | 0 | 0 | 0 | 0.864 |
| 50 | old | 13/13 | 8/8 | 7/17 | 6/6 | 2/2 | 2/6 | 9/12 | 6 | 0 | 1 | 8 | 0 | 0.812 |
| 50 | new | 13/13 | 8/8 | 14/17 | 6/6 | 2/2 | 6/6 | 12/12 | 2 | 0 | 1 | 0 | 0 | 0.941 |
| 75 | old | 18/18 | 10/10 | 9/22 | 8/8 | 2/2 | 0/8 | 9/15 | 10 | 0 | 0 | 16 | 0 | 0.787 |
| 75 | new | 18/18 | 10/10 | 16/22 | 8/8 | 1/2 | 7/8 | 12/15 | 1 | 1 | 0 | 0 | 0 | 0.979 |
| 100 | old | 24/24 | 14/14 | 18/32 | 9/10 | 2/2 | 3/10 | 17/20 | 9 | 0 | 0 | 13 | 0 | 0.847 |
| 100 | new | 24/24 | 14/14 | 32/32 | 9/10 | 2/2 | 10/10 | 20/20 | 0 | 0 | 0 | 1 | 0 | 1.000 |
| 150 | old | 36/36 | 21/21 | 15/47 | 15/15 | 2/2 | 5/15 | 18/30 | 17 | 0 | 2 | 8 | 0 | 0.807 |
| 150 | new | 36/36 | 21/21 | 46/47 | 15/15 | 2/2 | 15/15 | 30/30 | 17 | 2 | 1 | 0 | 0 | 0.838 |
| 200 | old | 48/48 | 28/28 | 27/64 | 19/20 | 2/2 | 5/20 | 28/40 | 24 | 0 | 6 | 25 | 0 | 0.793 |
| 200 | new | 48/48 | 28/28 | 47/64 | 19/20 | 2/2 | 15/20 | 37/40 | 3 | 0 | 4 | 0 | 0 | 0.975 |
| 300 | old | 72/72 | 42/42 | 41/96 | 27/30 | 2/2 | 8/30 | 36/60 | 33 | 4 | 1 | 35 | 0 | 0.823 |
| 300 | new | 72/72 | 42/42 | 48/96 | 27/30 | 2/2 | 16/30 | 42/60 | 31 | 5 | 1 | 0 | 0 | 0.842 |
| 500 | old | 120/120 | 70/70 | 39/160 | 46/50 | 2/2 | 13/50 | 52/100 | 75 | 1 | 6 | 7 | 4 | 0.756 |
| 500 | new | 113/120 | 62/70 | 44/160 | 47/50 | 1/2 | 16/50 | 54/100 | 85 | 2 | 6 | 0 | 0 | 0.738 |

Table-numeric recall by kind and cause of misses (raised mode):

| size | tree | by kind found/total | miss causes |
|---|---|---|---|
| 10 | old | price 1/3, qty 1/5, note_date 0/1, note_months 1/2, note_negation 1/5 | {'table_refused:REFUSED_IRREGULAR': 5, 'node_paired_no_table_diff': 6, 'table_complete_row_missing_in_diff': 1, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 1, 'row:node_paired_no_table_diff': 2} |
| 10 | new | price 3/3, qty 5/5, note_date 1/1, note_months 2/2, note_negation 5/5 | {} |
| 25 | old | price 2/5, qty 2/3, note_date 0/1, note_percent 2/2, note_negation 2/5 | {'node_paired_no_table_diff': 6, 'table_refused:REFUSED_IRREGULAR': 1, 'table_complete_row_present_status_UNCHANGED': 1, 'row:table_refused:REFUSED_IRREGULAR': 1, 'row:table_complete_row_missing_in_diff': 1} |
| 25 | new | price 5/5, qty 3/3, note_date 1/1, note_percent 2/2, note_negation 5/5 | {} |
| 50 | old | qty 2/6, price 2/3, note_percent 1/2, note_months 0/1, note_negation 2/5 | {'node_paired_no_table_diff': 5, 'table_complete_row_missing_in_diff': 5, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:node_paired_no_table_diff': 1} |
| 50 | new | qty 6/6, price 3/3, note_percent 1/2, note_months 1/1, note_negation 3/5 | {'table_node_unpaired:DELETED': 3} |
| 75 | old | price 2/6, qty 3/7, note_percent 1/1, note_months 2/2, note_negation 1/6 | {'node_paired_no_table_diff': 7, 'table_complete_row_present_status_UNCHANGED': 1, 'table_complete_row_missing_in_diff': 4, 'table_refused:REFUSED_IRREGULAR': 1, 'row:table_complete_row_missing_in_diff': 5, 'row:table_refused:REFUSED_IRREGULAR': 1, 'row:node_paired_no_table_diff': 2} |
| 75 | new | price 4/6, qty 6/7, note_percent 1/1, note_months 2/2, note_negation 3/6 | {'table_refused:REFUSED_IRREGULAR': 6, 'row:table_refused:REFUSED_IRREGULAR': 1} |
| 100 | old | price 6/9, qty 5/9, note_date 0/2, note_percent 1/1, note_months 2/2, note_negation 4/9 | {'node_paired_no_table_diff': 6, 'table_complete_row_missing_in_diff': 5, 'table_complete_row_present_status_UNCHANGED': 1, 'table_complete_row_present_status_DELETED': 1, 'table_refused:REFUSED_IRREGULAR': 1, 'row:node_paired_no_table_diff': 4, 'row:table_complete_row_missing_in_diff': 3} |
| 100 | new | price 9/9, qty 9/9, note_date 2/2, note_percent 1/1, note_months 2/2, note_negation 9/9 | {} |
| 150 | old | price 6/15, qty 3/12, note_date 0/3, note_months 2/2, note_percent 1/2, note_negation 3/13 | {'table_complete_row_missing_in_diff': 11, 'node_paired_no_table_diff': 16, 'table_complete_row_present_status_UNCHANGED': 2, 'table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 4, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:node_paired_no_table_diff': 3} |
| 150 | new | price 15/15, qty 11/12, note_date 3/3, note_months 2/2, note_percent 2/2, note_negation 13/13 | {'table_refused:REFUSED_IRREGULAR': 1} |
| 200 | old | qty 11/20, price 8/16, note_months 3/6, note_percent 1/3, note_date 0/1, note_negation 4/18 | {'node_paired_no_table_diff': 17, 'table_complete_row_missing_in_diff': 16, 'table_complete_row_present_status_DELETED': 1, 'table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 7, 'row:node_paired_no_table_diff': 6, 'row:table_refused:REFUSED_IRREGULAR': 2} |
| 200 | new | qty 16/20, price 13/16, note_months 3/6, note_percent 1/3, note_date 1/1, note_negation 13/18 | {'node_paired_no_table_diff': 11, 'table_refused:REFUSED_IRREGULAR': 6, 'row:node_paired_no_table_diff': 3, 'row:table_refused:REFUSED_IRREGULAR': 2} |
| 300 | old | price 13/31, qty 8/23, note_percent 6/8, note_date 0/3, note_months 2/4, note_negation 12/27 | {'node_paired_no_table_diff': 27, 'table_complete_row_missing_in_diff': 10, 'table_complete_row_present_status_UNCHANGED': 3, 'table_refused:REFUSED_IRREGULAR': 9, 'table_complete_row_present_status_DELETED': 6, 'row:node_paired_no_table_diff': 10, 'row:table_complete_row_missing_in_diff': 7, 'row:table_refused:REFUSED_IRREGULAR': 5} |
| 300 | new | price 14/31, qty 12/23, note_percent 5/8, note_date 1/3, note_months 1/4, note_negation 15/27 | {'node_paired_no_table_diff': 47, 'table_complete_row_present_status_UNCHANGED': 1, 'row:node_paired_no_table_diff': 14} |
| 500 | old | qty 14/54, price 12/36, note_percent 2/9, note_months 2/8, note_date 0/8, note_negation 9/45 | {'node_paired_no_table_diff': 94, 'table_complete_row_missing_in_diff': 14, 'table_complete_row_present_status_UNCHANGED': 8, 'table_refused:REFUSED_IRREGULAR': 3, 'table_complete_row_present_status_MODIFIED': 1, 'table_complete_row_present_status_DELETED': 1, 'row:table_refused:REFUSED_IRREGULAR': 2, 'row:table_complete_row_missing_in_diff': 6, 'row:node_paired_no_table_diff': 29} |
| 500 | new | qty 15/54, price 12/36, note_percent 1/9, note_months 2/8, note_date 2/8, note_negation 12/45 | {'table_node_unpaired:DELETED': 25, 'node_paired_no_table_diff': 83, 'table_refused:REFUSED_IRREGULAR': 2, 'table_complete_row_present_status_UNCHANGED': 5, 'table_complete_row_present_status_MODIFIED': 1, 'row:node_paired_no_table_diff': 24, 'row:table_node_unpaired:DELETED': 10} |

## D. Self-compare (old file vs itself; raised): total reported changes must be 0

| pair | tree | result | wall s | RSS MB | changes |
|---|---|---|---|---|---|
| synth_10 | old | COMPLETE | 1.4 | 66 | 0 |
| synth_10 | new | COMPLETE | 1.4 | 67 | 0 |
| synth_25 | old | COMPLETE | 3.1 | 81 | 0 |
| synth_25 | new | COMPLETE | 3.2 | 87 | 0 |
| synth_50 | old | COMPLETE | 6.9 | 114 | 0 |
| synth_50 | new | COMPLETE | 7.0 | 117 | 0 |
| synth_75 | old | COMPLETE | 9.9 | 138 | 0 |
| synth_75 | new | COMPLETE | 9.9 | 140 | 0 |
| synth_100 | old | COMPLETE | 13.2 | 165 | 0 |
| synth_100 | new | COMPLETE | 13.4 | 168 | 0 |
| synth_150 | old | COMPLETE | 19.3 | 215 | 0 |
| synth_150 | new | COMPLETE | 19.5 | 216 | 0 |
| synth_200 | old | COMPLETE | 26.0 | 272 | 0 |
| synth_200 | new | COMPLETE | 26.5 | 275 | 0 |
| synth_300 | old | COMPLETE | 38.7 | 372 | 0 |
| synth_300 | new | COMPLETE | 39.4 | 356 | 0 |
| synth_500 | old | COMPLETE | 64.7 | 591 | 0 |
| synth_500 | new | COMPLETE | 68.0 | 565 | 0 |
| real_50 | old | COMPLETE | 9.1 | 122 | 0 |
| real_50 | new | COMPLETE | 8.5 | 123 | 0 |
| real_100 | old | COMPLETE | 15.2 | 167 | 0 |
| real_100 | new | COMPLETE | 14.5 | 173 | 0 |
| real_200 | old | COMPLETE | 29.0 | 264 | 0 |
| real_200 | new | COMPLETE | 26.5 | 257 | 0 |

## E. Real-PDF pairs (page-level truth: deleted / duplicated / swapped pages), raised mode

| pair | tree | result | wall s | RSS MB | deleted: strict / or-modified (probes) | duplicated: strict / or-modified (probes) | swapped: found-in-changed (probes) | changed rows | changed rows not near affected pages | relations |
|---|---|---|---|---|---|---|---|---|---|---|
| real_50 | old | COMPLETE | 9.4 | 123 | 16/16 (16) | 0/16 (16) | 11 (11) | 9 | 4 | {} |
| real_50 | new | COMPLETE | 9.0 | 122 | 8/16 (16) | 0/16 (16) | 11 (11) | 6 | 3 | {} |
| real_100 | old | COMPLETE | 15.6 | 165 | 8/32 (32) | 7/15 (16) | 16 (26) | 25 | 7 | {'PARAGRAPH_MOVE': 2} |
| real_100 | new | COMPLETE | 15.9 | 175 | 0/32 (32) | 7/15 (16) | 24 (26) | 14 | 6 | {'PARAGRAPH_MOVE': 2} |
| real_200 | old | COMPLETE | 31.1 | 263 | 0/59 (63) | 2/26 (26) | 62 (64) | 13 | 5 | {'PARAGRAPH_MOVE': 3} |
| real_200 | new | PARTIAL | 32.4 | 256 | 8/59 (63) | 0/26 (26) | 62 (64) | 7 | 2 | {} |
