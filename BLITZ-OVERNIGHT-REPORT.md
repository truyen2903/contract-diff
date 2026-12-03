# BLITZ OVERNIGHT REPORT — ContractDiff Table Diff

Branch `aedd/table-diff-improvements` (worktree `/home/truien/contract-diff-table-diff`), base `aedd/integration` @ `cfee62a`.
Nothing was pushed or merged. Demo (`contract-diff`) and integration (`contract-diff-int`) were not modified.
Status: **CANDIDATE, NOT APPROVED.** Independent reviews were done by Claude subagents (not by the implementing agent), but the
formal Independent Gate 6 and the SEC15B Linux blocker are untouched. Real-world accuracy is below target (see section 3).

## 1. Headline (read this first)

| Measurement | Baseline `cfee62a` | Candidate `676ad89` | Notes |
|---|---:|---:|---|
| Synthetic + real-derived DEV pairs 01–24, cell F1 (scorer v2) | 0.308 | **0.970** | Used to find and fix bugs → NOT evidence of generalization |
| **Holdout3 pairs 25–32, cell F1 (scorer v2)** | 0.000 | **0.397** (P 0.336, R 0.484) | 8 NEW public tables, never seen before final run |
| Holdout3, scorer v1 | 0.000 | 0.391 (P 0.331, R 0.478) | Reported both scorers so the choice was not made after seeing holdout |
| Full test suite | 1630 pass / 2 flaky fail | **1677 pass / 1 known-flaky fail** / 5 skipped | Flaky: `test_layer_a_os_memory_limit_enforced_before_job_execution` (timing race, see 6) |
| Frontend (typecheck, lint, vitest) | n/a | pass, 49 tests | New table grid view + HTML export |

**Real-world target (F1 ≥ 0.80 on a representative new holdout) was NOT reached.** On unseen real tables the candidate is
~0.40. Fixes generalized well to the failure classes already seen (DEV 0.97) but not to new ones. Holdout3 has now been used for
diagnosis and is being converted to DEV; a fresh holdout4 source set was collected (`real_contracts_h4/`) but not yet built or evaluated.
Do not quote 0.97 as accuracy.

Progression of the real-table score (pairs 17–24, built from public tender tables): 0.153 (candidate at `99c73d3`) → 0.766 → 0.919
(these were development sets after being used for diagnosis).

## 2. What was built

* **Harness and datasets** (`experiments/blitz/`): `gen_pairs.py`, `gen_holdout2.py`, `gen_holdout3.py`, `run_eval.py` (strict table/row/column/cell
  scoring, per-process peak RSS, baseline vs candidate on the same tree-isolated subprocess), 32 pairs with ground truth written from the
  edit operations before any engine run, `diagnose_layers.py` (per-layer loss attribution). Splits: DEV 01–24 (some reclassified after being seen,
  see `ground_truth/splits/`), holdout3 25–32. Fixtures for pairs 01–24 verified byte-identical to their commits.
* **Engine** (`app/parsers/contract_parser.py`, `app/engines/table_diff.py`, `app/extractors/layout_cleaner.py`, schemas, additive fields only):
  fragmented-grid recovery (blank/wrapped cells), multi-page table joining with repeated headers, content-based table pairing
  (ambiguous → refused/flagged, never forced), two-level headers, joint old/new header decision, duplicate/blank business keys with
  identifying-column classification, headerless fragments, rowspan/banner rows, no numeric warnings or HIGH priority on unchanged/moved rows
  (real numeric changes stay HIGH, `MOVED_AND_MODIFIED` preserved).
* **Frontend** (`frontend/src/components/TableDiffView.tsx`, `tableDiff.ts`, `report.ts`): merged old/new grid with row/column statuses,
  old→new cell values with numeric emphasis, "changes only / all rows" toggle, collapsed unchanged runs, refused/incomplete-table banner,
  sticky header and first column, horizontal scroll (verified 1280 px and 390 px), and the same table section in the standalone HTML export
  (no scripts, no external URLs).
* **Regression tests added:** `tests/test_table_diff_blitz.py`, `test_table_diff_review.py`, `test_table_diff_real.py`, `test_table_diff_t9.py`,
  new cases in `tests/test_layout_cleaner.py`, and frontend vitest cases. No existing test expectation was edited (checked at each commit).

## 3. Accuracy detail (all numbers are raw harness output in `experiments/blitz/results/`)

| Run (scorer v2 unless noted) | Pairs | P | R | F1 | Files |
|---|---|---:|---:|---:|---|
| baseline `cfee62a` | 01–24 | 0.227 | 0.476 | 0.308 | `baseline-int-final-v2.json` |
| candidate `676ad89` | 01–24 | 0.959 | 0.982 | 0.970 | `candidate-final-v2.json` |
| baseline | holdout3 25–32 | 0.000 | 0.000 | 0.000 | same files (aggregate only) |
| candidate | holdout3 25–32 | 0.336 | 0.484 | 0.397 | same files (aggregate only; TP 228 / FP 451 / FN 243) |

* Baseline 0.000 on real tables means it recognizes essentially no tables in these PDFs (see 4), not that its scorer was unfair.
* Pairs 12 and 16 (F1 0.4/0.3 → 1.0) were fixed by **scorer v2** (counts tables inside wholly added/deleted nodes), which an independent review found
  legitimate and applied identically to both trees; the pre-T7 engine already scored 1.0 there, so those two pairs carry no signal about the engine fixes.
* Known residual on DEV: two extra reports per pair on 01–08 from borderless vertically merged cells (geometry indistinguishable from a populated
  cell followed by an intentional blank; not suppressed, to avoid hiding real edits to blank cells). Pairs 20 and 23: rows whose identity exists only in
  the generator's edit lineage are reported DELETED+ADDED with `needs_review` (values preserved). Pair 11: identical rows are inherently ambiguous.
* Numeric changes: all 40 numeric expectations on the original DEV set recovered, 0 formatting-only false positives; numeric misses on holdout3
  are in the aggregate FN above (not yet individually attributed).

## 4. Before/after on real PDFs and performance (same machine, self-compare, `experiments/blitz/real_contracts/`)

| Document | Baseline: table rows found, s, RSS | Candidate: table rows found, s, RSS | Non-UNCHANGED rows (should be 0) |
|---|---|---|---:|
| 01 Khánh Hòa quote request (23 p) | 0, 5.95 s, 71.6 MiB | 53, 6.08 s, 73.4 MiB | 0 |
| 03 Lai Châu forms (48 p) | 0, 8.19 s, 68.6 MiB | 28, 8.03 s, 68.7 MiB | 0 |
| 05 Nghệ An quote request (6 p) | 0, 0.56 s, 54.0 MiB | 41, 0.59 s, 55.4 MiB | 0 |
| 04 Lạng Sơn e-tender (142 p) | refused: 100-page limit | refused: 100-page limit | – |

Pairs 01–24 job time median 0.165 s → 0.182 s, peak RSS median 58.7 → 59.1 MiB. Input limits, budgets and security controls were not raised.
The 100-page limit still blocks 04 and a score-work budget error remains on `02_hatinh…` (pre-existing, unchanged).

## 5. Run the demo (Ubuntu)

```
cd /home/truien/contract-diff-table-diff
/home/truien/contract-diff/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000     # backend
cd frontend && npm ci && npm run dev -- --host 127.0.0.1 --port 5173                                   # frontend
```
Open http://127.0.0.1:5173 → "So sánh mới" → tab "PDF kỹ thuật số" → choose a pair's `old.pdf` and `new.pdf` → "Phân tích phiên bản".
Select the node that holds the table (e.g. "Điều 2") to see the grid; "Xuất báo cáo" downloads the standalone HTML (a confirm dialog appears by design).

Demo pairs (`experiments/blitz/pairs/<pair>/old.pdf`, `new.pdf`; ground truth in `experiments/blitz/ground_truth/`):
* `10-giao-nhan` — column reorder + add + delete, row move/add/delete, 620→680 numeric change (best short demo).
* `24-khanh-hoa-may-tinh` — real tender spec table (46 rows), 8GB→16GB, quantity changes, added column.
* `19-lang-son-hoa-canh` — 33-row table across 5 pages with repeated headers.
* `01-khoi-luong-tram-bom` — two-level header, merged cells, duplicate item names, negative values.
Screenshots and an exported report: `experiments/blitz/results/ui/` (synthetic and public-tender data only).

## 6. Quality, reviews, blockers

* Independent reviews (Claude subagents; implementers were agy or Codex): found and got fixed — numeric/keys findings A–F, header/footer masking leak (F1),
  distinct rows paired as MODIFIED (F2), header-rename misread as an added row (H1), false numeric warnings on unchanged/moved rows (H2, found by looking at the UI).
  Open minor items: group-heading rename is only MEDIUM; two same-header tables ~160 pt apart on one page can collapse into one diff (pre-existing);
  repeated page-2 header case/whitespace-only edits are not reported.
* Flaky tests (not fixed, proposals in `experiments/blitz/flaky_investigation.md`): `test_layer_a_os_memory_limit_enforced_before_job_execution` is a
  timing race (0.1 s RSS poll vs a millisecond allocation job); `test_f_m4_2_and_f_m4_3_…` has a wall-clock ratio bound (≤2.5×) that jitter exceeds.
  Both need a deliberate decision because fixes touch test timing/acceptance bounds.
* SEC15B Linux R7 and Independent Gate 6 remain open and were not touched; this candidate must not be merged before the mandatory gates.
* Source documents are public tender/quote/template PDFs (no signed contracts); redistribution terms are unstated, so the source PDFs are not committed
  (manifests only).

## 7. Providers and cost

* agy `gemini-4-carbon-high`: first call returned HTTP 403 (disabled), later worked; used for T6 until HTTP 429 (Gemini weekly quota ~2%).
  `gemini-4-neon-high` used for T4 (agy). `claude-opus-5-5-high` via agy hit its own 429 ("Third-party quota", reset ~3 h).
* Codex did T1, T2, T3, T5a, T7, T8, T9; Claude orchestrated, ran every full suite and every final measurement, and reviewed (via subagents) all engine and scorer changes.
* agy headless needs scoped allow-rules via `--settings` (no `--dangerously-skip-permissions`; `git commit/push` not allowed); a denied command ends the turn.
  No account switching, no extra API cost.

## 8. Commits (local, in order)

`8ceff57` harness+baseline · `4a6b83d` T2 table fixes · `a7d854f` diverse pairs · `99c73d3` T4 (agy) · `3b336f3` holdout2 · `b5bebc9` layer attribution ·
`940b980`,`ef57a17` T6 WIP (agy carbon/opus) · `05f671b` T7 + scorer v2 · `184d26b` holdout3 · `d3a691a` frontend table view · `676ad89` T9 · `5795dd0` final measurements.

## 9. Next steps (checkpoint)

1. Layer attribution of holdout3 25–32 (in progress, `results/layer_attribution_25-32.md`), then fix the top general causes; holdout3 becomes DEV.
2. Build holdout4 from `real_contracts_h4/` (collected, unbuilt) with a non-implementing agent; evaluate once, aggregate only.
3. A synthetic holdout (≥0.85 target) does not exist yet: the earlier synthetic holdout became DEV when it was used.
4. Decide on the two flaky tests; then run the mandatory gates and the independent Gate 6 review; resolve SEC15B separately.
