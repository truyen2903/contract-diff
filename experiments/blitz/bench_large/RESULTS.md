# ContractDiff large-document benchmark (50 / 100 / 200 / 500 pages)

Python 3.14 venv, 16 cores, one run at a time, each run in a fresh subprocess (RLIMIT_AS 12 GiB, MemAvailable >= 8 GiB gate, never tripped; MemAvailable stayed ~22-24 GiB).
Reproduce: `gen_large.py all` (data/, deterministic, sha256 in `data/MANIFEST.json`), `run_matrix.sh`, `run_matrix2.sh`, `make_tables.py` (full raw tables: `results/tables.md`, raw JSON per run: `results/*.json`).

CAVEATS (read first)
- Code under test = working tree of /home/truien/contract-diff-table-diff, which at the end of the run had 334 lines of UNCOMMITTED changes (not made by me) in app/engines/clause_aligner.py, app/engines/table_diff.py, app/parsers/contract_parser.py. So this is "HEAD + those edits", not pure HEAD. I did not edit app/.
- Production limits were never changed. Modes: `prod_worker` = `run_in_worker(compare_structured_pdf_files)` with default limits (30 s, 768 MiB RSS, 1.5 GiB AS); `prod_direct` = same function with defaults, no OS caps (shows which limit trips); `raised` = every `MAX_*` x20 (PDF/worker caps x20), set on `app.core.config` inside the child BEFORE other app imports; `raised1000` = alignment/B3/table budgets x1000 (PDF stream caps stay x20; x1000 on them made the extractor raise a memory error), pages 2000, text 50M chars, timeout 7200 s, assignment dimension 1024.
- Synthetic data is template-generated Vietnamese text (limited vocabulary, 13 repeating article titles, 200 look-alike tables at 500 pages). That is probably harsher for token-index candidate generation than real contracts; real-PDF runs show a smaller (but still superlinear) alignment cost. Treat synthetic accuracy at 500 pages as "stress", not typical.
- Real-PDF pairs: public PDFs cannot be edited in place, so NEW = OLD with whole pages deleted (2/4/8/20 pages) and page pairs swapped; truth is page-level only. Real PDFs created via pdfium import_pages are large (13 / 24 / 43 / 115 MB for 50/100/200/500 pages; the 15 MiB upload limit alone would reject all but the 50-page one).
- Pages actually rendered (old/new): synth 50/51, 100/100, 202/201, 495/496 (clauses 803 / 1584 / 3169 / 7968; tables 21 / 42 / 85 / 200). Real: 50/48, 100/96, 200/192, 500/480.
- Profile of the 500-page run was NOT obtained: cProfile run hit my 3000 s harness timeout (unprofiled run takes 309 s). Profile data is for synth_200 only.

## 1. Production behaviour (default limits)

| pair | worker path (`run_in_worker`) | direct, no OS caps | wall |
|---|---|---|---|
| synth 50 pages | AlignmentBudgetError STAGE1_ARTICLE `score_work 5000585 > 5000000` (HTTP 422 ALIGNMENT_BUDGET_EXCEEDED in the service) | same | 7.3 s / 6.6 s |
| synth 100 pages | AlignmentBudgetError STAGE1_ARTICLE `pairs 72135 > 50000` | same | 12.4 s / 12.0 s |
| synth 200 / 500 pages | PDFPageLimitError ("vượt quá 100 trang", side=old) | same | 0.3-0.4 s / 0.0 s |
| real 50 pages | AlignmentBudgetError STAGE1_ARTICLE `score_work 5000144 > 5000000` | same | 14.3 s / 13.9 s |
| real 100 pages | AlignmentBudgetError STAGE1_ARTICLE `score_work 5002325 > 5000000` | same | 21.9 s / 21.5 s |
| real 200 / 500 pages | PDFPageLimitError (100 pages) | same | 0.4-0.6 s / <0.1 s |

Finding: in this benchmark NO document of 50 pages or more completed under production limits. The page cap (100) is not the binding limit; the alignment budget (score_work 5M / pairs 50k) trips already at 50 pages with ~900 nodes (synthetic) or ~155 nodes of long real-document articles. Also note 30 s COMPARISON_TIMEOUT: raised runs show real_100 needs 23 s (almost all extraction) and real_200 54 s, so the timeout would be next. Worker RSS stays within 768 MiB only up to ~100 real pages (593 MiB at 100 real pages; real_200 needs ~1 GiB).

## 2. Raised-limit runs (non-self): time, RSS, completeness

(`raised1000` unless noted; wall in s; RSS = peak RSS of the child process, MB; extract/align = stage times)

| pair | result | wall | peak RSS | nodes old/new | extract | align_documents | notes |
|---|---|---|---|---|---|---|---|
| synth 50 | COMPLETE | 9.0 | 150 | 918/918 | 5.3 | 2.4 | also complete at x20 |
| synth 100 | COMPLETE | 21.5 | 281 | 1822/1822 | 10.3 | 8.8 | also at x20 |
| synth 200 | COMPLETE | 57.3 | 586 | 3620/3620 | 21.0 | 31.5 | x20: AlignmentBudgetError score_work 100000931 > 100M (needs 284M) |
| synth 500 | COMPLETE | 308.7 | 2126 | 9139/9139 | 56.7 | 239.4 | x20: AlignmentBudgetError pairs 1767782 > 1M; needs score_work 1.71G, pairs 2.31M |
| real 50 | COMPLETE | 14.9 | 497 | 155/154 | 13.4 | 0.9 | x20: PARTIAL (B3 "entity pairing limit exceeded", RESULT_TOO_LARGE) |
| real 100 | COMPLETE | 23.0 | 609 | 261/248 | 20.4 | 1.4 | x20: PARTIAL (same B3 limit) |
| real 200 | COMPLETE | 56.2 | 1007 | 597/579 | 49.6 | 4.9 | |
| real 500 | COMPLETE | 143.0 | 2357 | 1471/1431 | 103.6 | 34.9 | x20: AlignmentBudgetError score_work 100006791 > 100M (needs 385M) |

Result sizes (pickle): synth_500 14.2 MB, real_500 4.6 MB; production MAX_COMPACT_BYTES is 8 MiB so synth_500 would also exceed the result cap.

Growth (log-log fit over 50/100/200/500 pages): synthetic wall exponent 1.54 (align_documents 1.99, extraction 0.95-1.08, RSS 1.15; 200->500 alone: wall 1.84, align 2.21, RSS 1.41). Real wall exponent 1.01 (align 1.62, between-size 2.14 at 200->500; extraction roughly linear ~0.6-1.3; RSS 0.69 fit). Extraction (pdfminer) dominates real docs (70-85% of wall) and is ~linear (~0.1-0.2 s/page/side for real, ~0.05 for synthetic); alignment is quadratic and takes over at ~300+ pages (synth_500: 78% of wall).

## 3. Accuracy vs injected ground truth (synthetic)

Edits per size: prose numeric P/5, table numeric P/10, clause add/delete P/25, clause move P/50, row add/delete P/25, row reorder P/50 (min counts apply). Matcher: numeric edits counted found if a word_change span overlaps the old/new value in the node (prose) or a cell_diff has exactly the old/new cell text (table); add/delete by ADDED/DELETED rows with same body text; moves by pairing across parents or DELETED+ADDED; row ops by table_diffs row status.

| size (mode) | numeric found | all found | clause_moved | row add/del/reorder | FP clause rows | FP word chg | FP table rows | FP cells |
|---|---|---|---|---|---|---|---|---|
| 50 | 15/15 | 27/27 | 2/2 | 2/2, 2/2, 2/2 | 0 | 0 | 0 | 0 |
| 100 | 30/30 | 50/50 | 2/2 | 4/4, 4/4, 2/2 | 0 | 0 | 2 | 0 |
| 200 | 54/60 | 93/100 | 3/4 | 8/8, 8/8, 4/4 | 7 | 0 | 0 | 0 |
| 500 | 114/150 | 178/250 | 9/10 | 6/20, 7/20, 2/10 | 45 | 2 | 3 | 0 |

At 500 pages: prose numeric 98/100, clause add/delete 20/20 each, but table numeric 16/50, row added 6/20, deleted 7/20, reordered 2/10. At 200: table numeric 17/20, prose 37/40. Misses are unevenly distributed: ~all of the 500-page loss is in tables. I did NOT root-cause it (a quick diagnostic run on 200 pages was inconclusive); candidates are table/clause mispairing when 200 look-alike tables share headers and item names (so FP clause rows 45 and missed table edits co-occur), or a matcher limitation of mine. Treat as "needs investigation", not as established engine behaviour. Note COMPLETE status was reported despite these misses (processing_status does not signal them).
Real PDFs (page-level truth only): fraction of probe lines from deleted pages found inside DELETED nodes 0.17-0.36; inside DELETED-or-modified nodes 0.71-1.0 (deleted pages often get absorbed into MODIFIED/MOVED nodes rather than whole-node DELETED). Page swaps give MOVED rows (10 at 50 pages, 35+4 at 500) and almost no relations. No precise precision figure for real data.

Self-compare (old vs old, raised/raised1000): 0 changes for synth 50/100/200/500 and real 50/100/200 (alignment rows, table rows, relations all 0). real_500 self hit AlignmentBudgetError at x20 (score_work 100M); synth_500 self at x20 was PARTIAL (B3 entities 10242 > 10240) but with 0 changes, COMPLETE with 0 changes at x1000. real_500 self was not re-run at x1000 (time).

## 4. Hotspots (cProfile, synth_200, raised1000; profiled wall 169.5 s vs 57.3 s unprofiled, so ratios not absolutes)

Top cumulative (file:line):
1. app/engines/compact_alignment.py:506 build_result 93.1 s -> app/engines/clause_aligner.py:905 align_documents 88.3 s -> clause_aligner.py:449 `MatchingLevel.assign` 80.6 s (532 calls)
2. app/engines/clause_aligner.py:397 `_compute_lex` 63.2 s, 354,907 calls -> app/engines/similarity.py:275 lexical_similarity -> similarity.py:269 `cosine` 61.9 s, genexpr at :272 executed 230,875,245 times (48 s cum; dict.get 242M calls; math.fsum 1.49M calls 13.6 s tot)
3. app/extractors/pdf_extractor.py:980 extract_pdf_lines 71.3 s -> :916 read_page_layouts -> pdfminer pdfinterp.py:1352 process_page 63.8 s (psparser nexttoken 7.7M calls) ; pdf_extractor.py:141 _extract_page_fast 42.3 s; :599 _preflight_page 27.9 s (operator pre-scan duplicates the PDF content-stream parse)
4. app/engines/clause_aligner.py:415 `_compute_title` 15.4 s, similarity.py:281 `title_similarity` 9.0 s tot, 104,507 calls
Budget pressure at 200 pages: score_work 284.5M (limit 5M), pairs 355k (50k), index_postings 3.3M (2M), cubic 614k (16.8M ok), b3_entities 9.9k (512), table_cells 8.0k (4k).
Tripped budgets are always at STAGE1_ARTICLE: pairs (synth 100), score_work (every other size; 02_hatinh-style template effect reproduced on real PDFs), then at larger size B3 entity pairing / entities and MAX_STRUCTURE_NODES (3000 nodes; synth_200 has 3620, synth_500 9139) would trip next; MAX_COMPACT_BYTES (8 MiB) trips at 500 synth.

## 5. Optimization proposals (top 3 + extraction), not implemented

1. Candidate generation at ARTICLE/CLAUSE level (clause_aligner.py prune_candidate_pairs ~:180-300 and assign :449). At 500 pages pairs 2.3M ~ all-pairs of ~1,300 articles. Articles share boilerplate vocabulary so token-posting pruning does not prune. Proposal: (a) block by exact-key/number-label/title hash first, resolve unique anchors, and only score the remaining unmatched residue; (b) banded candidate window around the monotone diagonal from anchors (Sakoe-Chiba style, band = max(50, 5% of n), widened only for unmatched residue; moves are handled by the later recovery stage); (c) use IDF-weighted term pruning that drops terms present in > ~5% of nodes. Expected: pairs and score_work from O(n^2) to O(n * band); I expect 5-20x fewer scored pairs at 500 pages and align stage from 239 s to roughly 20-40 s (estimate, not measured).
2. Cosine inner loop (similarity.py:269-273, 230M genexpr iterations at 200 pages, memoised only per unique key pair at clause_aligner.py:397). Proposal: pre-normalise sparse vectors into integer-indexed arrays and compute all candidate dot-products with one scipy.sparse/numpy matrix product per block (or at least iterate the smaller dict with a local `get` and plain `sum` instead of `fsum` over a generator); add an upper-bound early exit using the existing bound logic. Expected: 3-10x on that function (typical for pure-Python dict dot product -> sparse matmul), i.e. ~35% of align time at 200 pages. numpy/scipy availability in the venv was not checked; a pure-Python fallback with local variable binding gives maybe 1.5-2x.
3. Title similarity (similarity.py:281, 104k calls, 9 s tot): cache `content_key(title).lower()` per node once in prepare (it is recomputed per pair at clause_aligner.py:415-421) and memoise title_similarity by (title_a, title_b) unique pair, since the 13 repeating titles collapse 104k calls to a few hundred. Expected: near elimination of the 15 s cumulative (~9% of profiled wall).
4. Extraction (pdf_extractor.py:599 preflight + :141 fast extract + pdfminer): 37% of wall at 200 synth, 70-85% on real PDFs. Proposal: run the two PDFs in parallel processes (2x on wall, doubles RSS) and/or fuse `_preflight_page` into the single content-stream parse (avoid parsing each page twice: preflight 27.9 s + extract 42.3 s). Expected: up to ~1.5-2x on extraction.

## 6. Could production limits be raised safely?

Measured, at these raised settings: 100 pages ~22 s / 0.3-0.6 GB; 200 pages 55 s / 0.6-1.0 GB; 500 pages 143-309 s / 2.1-2.4 GB (RSS ~linear, exponent ~1.0-1.4). Required to complete at 500 pages: score_work >= 1.7G (340x current), pairs 2.3M (46x), index_postings 22M (11x), b3_entities 25k (49x), table_cells 8k (2x), MAX_STRUCTURE_NODES 9.2k (3x), MAX_COMPACT_BYTES > 14 MB (1.8x), COMPARISON_TIMEOUT >= ~330 s for 500 pages (currently 30 s; 30 s allows roughly 100 real pages if alignment is cheap), MAX_WORKER_MEMORY >= ~2.5 GB / AS ~4+ GB (currently 768 MiB / 1.5 GiB; the 768 MiB RSS cap would already be hit near 150 real pages).
Assessment: simply raising counters is not safe. (1) The quadratic ARTICLE stage is the DoS surface: wall grows ~n^2 for adversarial/templated inputs and the 30 s timeout/2 worker slots are the only real protection; (2) raising score_work 340x makes the budget meaningless as a guard unless candidate generation is fixed first (proposal 1), after which budgets can be re-expressed per node (e.g. pairs <= 40 * n_nodes) so cost is linear and limits scale with pages; (3) memory is the second bound: allow ~25 MB RSS per page per side plus ~5 MB/page result, with RLIMIT_AS >= 3x RSS; (4) accuracy on table-heavy 500-page inputs was poor in my synthetic test (table edits 16/50) while status said COMPLETE, so a 500-page limit should not ship without investigating that; (5) the 15 MiB upload limit is the practical page limit for real scanned/imported PDFs (real 100-page pdfium-imported files are 24 MB; natively authored files are much smaller). A defensible interim step is raising to ~100 pages with score_work/pairs scaled ~4-5x (real_100 needed score_work ~5.0M+ and synth_100 pairs 72k) and the timeout to ~60 s; 200 pages needs an extraction speed-up first (54 s extract alone for real).

## Appendix: full tables
See `results/tables.md` (generated by `make_tables.py`) and per-run JSON in `results/` (stage times, budget usage, accuracy items, profile).
