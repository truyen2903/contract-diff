You are the implementation engineer on ContractDiff. Work ONLY in /home/truien/contract-diff-table-diff (branch aedd/table-diff-improvements, base 8ceff57 on cfee62a). Do not git commit/push. Interpreter: /home/truien/contract-diff/.venv/bin/python (never pip install). Keep one heavy process at a time.

GOAL (T2): improve real Table Diff accuracy by fixing ROOT CAUSES in app/, using the harness in experiments/blitz/ (read README.md first). Current measurement (experiments/blitz/results/candidate-start.json): cell precision 0.20, recall 0.605, F1 0.301; table pairing OK; rows/cols badly aligned.

Known root-cause hypotheses (verify each by reproducing on a DEV pair before fixing; reject any that do not reproduce):
1. app/parsers/contract_parser.py ~:666 grid detection requires consecutive lines with equal column-cluster counts; blank/merged/wrapped cells fragment a table (pair 01: 3 old grids vs 4 new).
2. Grid detection stops at page boundaries (~:670); table_diff row alignment searches only inside each paired grid, so rows moving across a page break become delete+add. Multi-page table continuation with repeated header should be joined.
3. app/engines/table_diff.py ~:1209 pairs tables by position; swapped similar tables (East/West payment schedules, pairs 02,03,05) get cross-paired. Pair by content/header/caption similarity with evidence threshold; do not force a pairing without evidence.
4. table_diff.py :91/:157 header detection examines row 0 only; two-level headers lose column labels (has_header false), so column reorder falls to positional fallback. Support multi-row headers.
5. table_diff.py :339/:419 business key rejected when any tuple blank or duplicated; handle duplicate keys (disambiguate by occurrence order + other columns) instead of giving up.

RULES (hard):
- TUNE ON DEV PAIRS ONLY (01-05). Holdout pairs 06-08: run only the final aggregate, do not inspect per-pair misses to tune.
- Never edit ground truth, existing test expectations, security controls, resource limits, budgets or config limits. Do not touch app/core/worker.py or app/extractors/pdf_extractor.py unless a failure is proven to originate there.
- Do not force-match without evidence: ambiguous cases must stay DELETE+ADD (or flagged) rather than fabricating a match. Numeric changes must never be dropped. Formatting-only changes must not appear as changes.
- Don't hide errors in rendering/frontend; fix at the stage where the error originates (extraction -> IR -> alignment -> semantic diff).
- Add regression tests in tests/test_table_diff_blitz.py (small synthetic text inputs via parse_contract_pages/build_result like tests/test_table_diff.py), one per fixed root cause.
- Rapid loop: reproduce -> fix -> targeted tests (tests/test_table_diff.py, tests/test_contract_parser*.py, any test files touching the parser/table_diff) -> re-run harness on dev -> next. After 3 failed attempts on the same cause, write it as a blocker in experiments/blitz/BLOCKERS.md and move on.
- At the end run the FULL suite once (python -m pytest -q). Known flaky, unrelated: test_layer_a_os_memory_limit_enforced_before_job_execution and test_f_m4_2_and_f_m4_3_... (see experiments/blitz/flaky_investigation.md); report them separately, do not edit them.
- Save harness output as experiments/blitz/results/candidate-t2.json/.md. Do not invent numbers.

FINAL MESSAGE: per root cause: reproduced? fixed? file:line of change, test added; before/after dev P/R/F1; holdout aggregate P/R/F1 (aggregate only); full-suite result; blockers.
