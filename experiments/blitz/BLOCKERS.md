# T2 blockers

## Borderless PDF rowspans

In DEV 01–05, the shared location label shifts between the first two body rows when those rows swap. One PDF revision has no ruling for the cell, and the extracted text and coordinates show the same geometry as a populated cell followed by an intentional blank. The parser preserves the observed blank and the diff reports the two location changes. Inferring inheritance from adjacent values would also suppress genuine edits to blank cells. The scorer counts two extra cell reports per DEV pair for these rowspans. Every expected numeric and text edit is retained, and the explicit formatting-only probes produce no cell reports.

## Full-suite verification

The full suite timed out after 60 seconds in `test_zero_length_anchors_and_wire_exact_http_serialization` while entering Starlette's `TestClient`. A minimal FastAPI endpoint with no ContractDiff imports also stalled in this environment. The two documented flaky tests were unreached. Separate parser, alignment, structured-job, and change-evidence selections passed 259 tests.

## Holdout measurement

The final holdout aggregate has four exact cell misses, including two numeric misses. The holdout restriction prevents investigating those misses during T2.

# T4 notes

## Review findings A–F

All six review findings (A–F) on commit `4a6b83d` reproduced with failing tests in `tests/test_table_diff_review.py` and were fixed at the root cause; no finding was rejected.

## Finding G — Borderless PDF rowspans (DEV pairs 01–08)

Verified on pairs 01–08: `extract_pdf_lines` exposes only text and word/line bboxes (no PDF ruling vectors), and the revised PDF renders the table without ruling lines (`plain` class). When the first two rows swap, the rowspan anchor (`Khu A`) moves with row 0, producing geometry identical to a populated cell followed by an intentional blank cell. Inheriting values from adjacent rows would suppress genuine edits that blank out a cell, so the parser preserves the observed blank and `table_diff` reports the two location cell diffs (2 FP per pair, 0 FN).

## Finding J — Identical-row swap (DEV pair 11)

In pair 11 (`shifts`), two rows with identical non-ordinal content swap identity; without an ordinal column or distinguishing cell value the swap is inherently unobservable and is left in deterministic occurrence order (`12/14` rows, `2/0/0` cells, F1 `1.000`).

## Whole-node deleted/added tables (DEV pair 12)

In pair 12 (`12-doi-soat`), the missed `trial` table (`120 -> 150` edit) is now detected and diffed (`2/4` tables, `7/0/21` cells). The remaining 21 missed cells belong to `retired` (9 deleted cells) and `introduced` (12 added cells), which reside in unpaired `DELETED`/`ADDED` article nodes and have no paired structured table diff under the current scorer (`experiments/blitz/README.md`).

# T7 blockers

## Row identity exists only in the edit lineage (DEV pairs 20 and 23)

Pair 20 has one fully rewritten and reordered row whose old outcome column was removed. Pair 23 has two populated quotes replacing blank template lines with no shared business key or row text. Exact keys, matched row content and surrounding order supply no unique link in these cases. The engine reports the affected rows as `DELETED` and `ADDED` with `needs_review`, preserving the numeric values. The oracle still expects the generator's in-place mappings. The page evidence is in [T7 findings](results/t7-findings.md).

## Empty physical rows in a bid form (DEV pair 18)

Page 1 has ruled rows with no text in any column. The job's text geometry cannot represent those rows, and they contain no expected cell edits. Cell scoring can be exact while the strict row-mapping verdict still fails.

The whole-node gap for pairs 12 and 16 is resolved in scorer v2. Each pair gains 21 correctly scored cells on the archived pre-T7 engine as well as on the T7 candidate.
