# Focused Delta Gate 6 Re-Review R2 — M4 (F-M4-1) / M9 (F-M9-1) / Cross-Milestone Seams (`aedd/staging-m3-m9` @ `f85334b`)

VERDICT_M4: CHANGES_REQUIRED
VERDICT_M9: APPROVED
VERDICT_CROSS_MILESTONE_INTEGRATION: CHANGES_REQUIRED

Prior R1 approvals M3, M5, M6, M7, M8: **STAND** (details §2). Prior R1 report: `reviews/M3-M9-STAGING-R-independent.md`.
Date 2026-12-02. Reviewer: Claude Code, independent of Antigravity. Worktree HEAD `f85334b4c26ee72a7b2144c65f082d847c05fdf0` (verified), `git status` empty before and after. No file in the worktree, no spec, no Git object was changed; all scripts, `git archive` copies (`07d9d2d`, `b7e892d`) and a frontend copy lived in the session scratchpad. No external agent was called. The prerequisite Codex R2 report (`reviews/SEC15B-M2-R2-codex.md`) **does not exist yet**; I did not assume it approves (§5).

Verdict semantics: `APPROVED` = no blocking defect in that milestone's own contract at the bound hashes, still conditional on the prerequisite gate; nothing here authorises merge.

## 1. Identity and bindings (VERIFIED)

`git diff --name-only b7e892d..f85334b` = 18 files; all 18 SHA-256 equal package §3 (16 matched automatically; `compact_alignment.py` `2606da68…` and `pdf_extractor.py` `8e48b980…` checked by hand because their two-commit cell broke my parser). The 4 R2 evidence artifacts hash-match package §3 (`after-m9-r2-staging-verify` `34190a99…`, `r2-delta-benchmarks` `bdc7597c…`, `m9-responsive-e2e-chrome` `9fcd0e45…`, `security-audit-m9-r2-staging` `c8155fde…`).

```
5c7a93a788200f732dc16f971bc7bc0fb57230a916e724d94fb105f4d1b7bb94  README.md
8fe95c81de98cad09fa1f3a9c9c71caa739accc109b3e4edf0fcc2f63a7c20a0  app/core/worker.py
2606da68c301ecdcfc104c59c23a270e24d25224f7f85e4359829c2cfda150e9  app/engines/compact_alignment.py
e10167eb0a20689a7d8203300360dde4e368fda97586323c31cd6f74f3bbcccf  app/engines/similarity.py
2428e962a66f4bc944869ab8086c51db01123f6e5931d3c441be0d8f914769c7  app/engines/table_diff.py
8e48b980365ddd58a6f93ade7cace93e82cfc055603bc426efc162837f605e98  app/extractors/pdf_extractor.py
893f18dd575dbc20c28a511f64b1727479e58e4834256e267039b8e5eea82b6a  app/schemas/alignment.py
e5ba5db5480df980847cb203da5bac939bc69b657f9fbe766fc6542822f008c1  frontend/index.html
70a44e3991f8ca7d163380610a80e8c74144657da24cc86436a7b3fab57b11d6  frontend/src/App.tsx
445496ec087cf01ce7265aeb531f3076c203a29b06551261e94be5ba25164f14  frontend/src/components/DiffPane.tsx
81f598c59271b230a1f96ba25700fdb34a63301f766a35174f9ddaae937af493  frontend/src/evidence.test.ts
41b5ef608cdca606767c5537058438f092a6e307730bec09969f3fd0c7888c2c  frontend/src/evidence.ts
b8faefc2a89ddbbe237858703e26c98a6c8ba286227db85c5785294bc7f40a5f  frontend/src/report.test.ts
148792dbba5c34bb9d55808b7ffe8d5ffbd41582b9ace7fa60879401266cd74b  frontend/src/report.ts
49254c3206867e0c4649f8b3d229ece1457bf5409f0dcac76cca72517ea45ceb  tests/test_change_evidence.py
9cdb5dcc554501dc014ee907fe02fb9408d61d0418fa81cdeee016316bd7f864  tests/test_pdf_dos_hardening.py
086f22119e2211e308807fe3b91f2103bd4bab094df29ca78bdca85cb287bb83  tests/test_production_hardening.py
f4ad653db9066fbbf1778b7d2fb320ddc6a1e6011751d74f221b468c63499e02  tests/test_unified_document.py
```

## 2. Non-interference with prior approvals (VERIFIED)

`git diff b7e892d..f85334b` is empty for `assignment.py, change_guard.py, clause_aligner.py, diff_router.py, entity_delta.py, entity_extractor.py, relationship_recovery.py, review_priority.py, text_diff.py` and all of `app/parsers/`. Files of approved milestones that **did** change (not all listed as such in the package) were re-checked:
- `app/engines/similarity.py` (M3): append-only. The F-03C predicate moved into `is_polarity_safe_format_only` (adds a `guard_codes` check and `len(money_spelled_raw) <= 32`; same punctuation set). `compact_alignment._has_only_formatting_residue` delegates to it. My 11 F-03C probes re-run: output **identical** to R1 (trailing `.` MEDIUM, `-5/+5` CRITICAL, polarity flip CRITICAL, parentheses/signs never stripped).
- `app/engines/compact_alignment.py`: import swap, F-03C delegation, and `diff_max_gap_steps` forwarding only.
- `app/engines/table_diff.py` (M8): only `_diff_chunk_shifted` / `build_table_aware_word_changes` (the F-M9-1 seam). All 15 M8 scenarios from R1 re-run on `f85334b` (Cases A, C, D, E, header %, modality/negation cell, price swap, reorder, 300×5, 450×5 cells, 300×4 + added money row, 30×3, >64 entities, >256 candidates): **identical priorities and statuses**. One benign change: the 300-row all-modified-date table is no longer flagged `DIFF_SEGMENT_APPROXIMATED` (it is now diffed exactly); it is still `INCOMPLETE_BUDGET`/CRITICAL/`PARTIAL` and the unrelated clause `30→90 ngày` is still `COMPLETE` HIGH.
- Re-run on `f85334b`: router shortcut-vs-full differential (150 documents, 0 differences), pruned-vs-dense differential (40 documents, 0 divergences), F-19 duplicate layouts (800, 0 avoidable crossings), re-wrap/genuine-swap (0/60 false, 0/60 missed), M7 split/merge/exception/negation matrix (same relation priorities as R1), `dev_moved_paragraph (25,56)→(118,149)`, `dev_table_reorder (48,66)→(87,105)`.

⇒ **M3, M5, M6, M7, M8 approvals stand** (same conditionality on the prerequisite gate).

## 3. F-M4-1 / M4 — `page_line_words` sweep-line

### 3.1 Closure status

| Item | Status |
|---|---|
| F-M4-1 original counterexample (2,400 lines × 16 words, normal geometry) | **CLOSED** — 2 × 2,400-line comparison: HTTP 200 in 6.3 s (package: 7.963 s; base `07d9d2d`: 9.9 s; `b7e892d`: 504 at 30.3 s). `page_line_words` on 32.5k words / 2.5k lines: 0.05 s vs 8.69 s before (≈170×; package says 182.5×, same order). |
| Claim "exact O((W+L) log(W+L)), no quadratic degradation on overlapping/tall boxes" | **FALSE** — F-M4-2 |
| Claim "exact parity with the O(W·L) scan" | **FALSE in one tie class** — F-M4-3 |

### 3.2 Mathematical analysis of the implementation (`pdf_extractor.py:696-760`)

Correct parts. The old code admits box *b* for word *w* iff `top_b−2 ≤ m_w ≤ bottom_b+2` (closed interval, `m_w` = word mid-y). The new code pushes *b* once `top_b−2 ≤ m_w` (boxes sorted by `(top−2, idx)`, so every box with start ≤ m is pushed) and keeps it iff `end_b ≥ m_w`. Words are processed in non-decreasing `m_w`, so a box with `end < m` can never match a later word, and a min-heap keyed by `end` pops exactly the dead boxes (everything below the top has `end ≥ top.end ≥ m`). Hence the active set at each word equals the old admissible set exactly, boundaries inclusive on both sides, and ties on distance resolve to the smaller `line_idx` (explicit `dist == best_dist and line_idx < best_idx`), as in the old scan. Sorting is O(W log W + L log L), memory O(W+L). Precondition: finite floats (NaN would break the sort/heap order; the old scan simply never matched NaN).

Complexity claim fails. For every word with |active| ≥ 2 the code **scans the whole active set** (`for _, center_y, line_idx in active`). Total cost is Σ_w A_w (A_w = number of boxes covering `m_w`), which is Θ(W·L) whenever Θ(L) boxes overlap Θ(W) word midpoints (e.g. half the boxes far taller than the line pitch). The benchmark in `r2-delta-benchmarks.json` and the unit test use disjoint 3.5-pt boxes (A_w ≈ 1) and cannot expose this; the stated doubling ratio is also inconsistent (artifact 3.117, package text 1.912).

### 3.3 Findings

**F-M4-2 — MEDIUM, blocking M4: residual O(W·A) in `page_line_words`; reachable within all documented caps; regression vs base.**
- Location: `app/extractors/pdf_extractor.py:743-753` (linear scan of the active set).
- Violated contract: R1 F-M4-1 requirement (sub-quadratic word→line assignment) and the package's explicit claim of no quadratic degradation on overlapping/tall boxes; SEC resource-bounded extraction posture.
- Evidence (EXECUTED):
  - Function level, 2,500 lines / 32.5k words with every second box 10,000 pt tall: **2.55–2.80 s** (vs 0.05 s disjoint); 5,000 lines / 65k words / 100,000-pt boxes: **9.9–11.7 s**.
  - Real PDF built by me (one page, MediaBox 14400², 4-pt text lines `ab ab …` plus one 12,000-pt glyph `I` per line, so pdfplumber yields tall line boxes): 3,200 lines × 18 words → 424,374 bytes, L = 5,314 boxes, W = 60,800 words, within the 200k decoded-char cap. `read_page_layouts` **22.8 s**, of which `page_line_words` **17.7 s** (base `07d9d2d`: 8.44 s; same file with normal glyphs: 0.08 s). A 3,000 × 14 variant with 14,000-pt glyphs: 17.5 s (13.1 s in the function).
  - End-to-end `POST /api/v1/comparisons/structured/pdf` with that 424 KB PDF as both files: **`f85334b` → 504 `PROCESSING_TIMEOUT` at 30.3 s; base `07d9d2d` → 200 in 17.5 s.**
- Impact: an attacker-chosen valid PDF still holds a worker for the full 30 s (≈2.7× base per file) and a previously successful comparison now times out; bounded by the 30 s timeout and 2 slots, hence MEDIUM.
- Regression requirements: (1) make nearest-centre selection among active boxes sub-linear, e.g. keep active boxes in an ordered structure keyed `(center_y, line_idx)` (balanced tree, or sorted list with `bisect` and lazy deletion by `end_y`) and query the neighbours of `m_w`, resolving equal distances to the smaller `line_idx`; or bound the active overlap and mark the page `LINE_GEOMETRY_UNAVAILABLE` (S3-visible); (2) add a test with overlapping boxes (≥ 2,500 lines, ≥ 30k words, ≥ half the boxes taller than 1,000 line pitches) asserting ≤ ~1 s and a doubling ratio ≤ ~2.5 on that input; (3) keep output equal to the old scan (property test below); (4) the 424 KB end-to-end case must return 200 in no more than the base time.

**F-M4-3 — LOW (non-blocking; fix together with F-M4-2): ordering differs from the old scan for equal-`x0` words.**
`sorted_words.sort(key=mid_y)` changes the per-line append order (old: raw word order). The later stable `sort(key=x0)` then orders equal-`x0` words differently, which changes the adjacent-gap list, the median-space/`col_gap_threshold`, and can flip a line between "retained" and `None`. Property test (EXECUTED, old function exec'd from `b7e892d`): 40,000 random cases with quantised coordinates and repeated `x0` → 2,018 raw differences, 363 remaining after sorting each line (i.e. retention/threshold changes); 60,000 cases with random distinct `x0` → 2 differences (consistent with accidental `x0` collisions). Fix: sort by `(x0, original_word_index)`.

### 3.4 `_extract_page_fast` (Unicode and span preservation)
The fast path rebuilds chars from `LTChar`, applies pdfplumber's `normalize_unicode` when configured, and feeds the same `chars_to_textmap` / `extract_words`; text and text lines are produced by pdfplumber helpers, so `raw_start/raw_end` offsets in `layout_cleaner` are untouched and word text is used only for geometry. Parity EXECUTED on every page of the 2 fixture PDFs (`contract_old/new.pdf`) and 5 synthetic pages (including tall-glyph pages): text, text lines, words, images — **0 mismatches over 7 pages**. Limitation: only two real PDFs exist in the tree. Phase A `/documents/extract` now also uses the fast path (`read_page_texts`); 14/14 compat shows no observable change. Fallback to pdfplumber when `extract_*` is monkeypatched is present by code reading.

## 4. F-M9-1 / M9 — residual product gate and seam

**F-M9-1: CLOSED.** `table_diff._diff_chunk_shifted` no longer has the `product > MAX_DIFF_PAIR_WORK` rejection or `allow_gap_fallback`; every chunk (prose before/after grids, non-LIS gaps, modified stable rows) goes through `diff_words_with_anchors_and_meta`, charges `steps_used` to `diff_total`, returns `approximated`, and `diff_max_gap_steps` is forwarded from `add_local_changes` (`compact_alignment.py:122-126`).

Independent evidence (EXECUTED through `build_result` / `compare_structured_texts` + `StructuredComparisonResponse.model_validate`):
- R1 counterexamples now: 3,000-token prose + paired PIPE table, 1 prose edit → COMPLETE in 0.47 s (was `AlignmentBudgetError 9,012,004`); table then 3,000-token prose → COMPLETE; 1,500-token prose + table → COMPLETE; prose and price both edited → COMPLETE, CRITICAL. 20,000-token prose + table → PARTIAL / `SEMANTIC_ANALYSIS_INCOMPLETE` / UNASSESSED (global B3 token cap; S3-honest; unchanged behaviour).
- Randomised seam fuzz: 300 documents mixing spaced PIPE, no-space PIPE and TAB tables with random prose before/after, row edits/adds/deletes, and `diff_max_gap_steps ∈ {None,1,3,50}`: **300/300 validated** (`validate_edits` runs inside `model_validate`), 0 exceptions. **27 rows were approximated; all 27 carried** `DIFF_SEGMENT_APPROXIMATED`, `needs_review=True`, `review_priority ≥ HIGH`, `processing_status="PARTIAL"` and the limitation: **0 safety-field misses** (S3/S8 preserved; the fallback loses no warning). `PDF_GEOMETRY` grids rely on the repo test (passes); I did not fuzz them.
- Budget accounting: actual steps are charged; exhaustion of `diff_total` (10M) is still an explicit `AlignmentBudgetError`/HTTP 422 (fail-closed, not silent); benign `SequenceMatcher` gaps are charged `la·lb ≤ 20,000`. A single-token edit with `diff_max_gap_steps=1` is *not* approximated because prefix/suffix trimming leaves a 1×1 gap (expected; multi-edit gaps are approximated, per the fuzz).
- Phase A `diff_approximated` omission and PDF `needs_review` logic unchanged (14/14 below). N-B2 README disclosure of the 200,000-char/page cap present; `<link rel="icon" href="data:,">` present in `frontend/index.html`.

⇒ **VERDICT_M9: APPROVED** (its own contract; merge still gated by §5).

## 5. Cross-milestone seams and prerequisite gate

- Prerequisite fixes inherited into the staged tree, spot-checked (not a substitute for Codex R2): the R1 forged-`FORMAT_CHANGED` replay (M2-B1) is now **rejected** by the validator; the SEC-B1 handshake evaluates `assigned = … _assign_windows_job(...)` before `ready_write.send_bytes` (`worker.py:576-583`); F-03C, M8 `table_diffs`, M9 `F-17`/`MAX_B3_HTML_BYTES` still present and tested (1,609 tests pass).
- Open integration item: **F-M4-2** (PDF geometry ↔ resource posture) is inherited by the staged chain.
- `reviews/SEC15B-M2-R2-codex.md` is absent ⇒ prerequisite gate unmet; no merge.

⇒ **VERDICT_CROSS_MILESTONE_INTEGRATION: CHANGES_REQUIRED.**

## 6. Verification matrix (VERIFIED / REPORTED / NOT_VERIFIED)

| Claim | Status | Evidence |
|---|---|---|
| HEAD `f85334b`, clean worktree | VERIFIED | `git rev-parse`, `git status` empty |
| 18/18 delta SHA-256, 4 evidence hashes | VERIFIED | §1 |
| 1609 passed, 1 skipped | VERIFIED | `pytest -q -rs`: `1609 passed, 1 skipped in 193.26s` |
| Reason for the skip | VERIFIED — **package statement is wrong** | The skipped test is `tests/test_pdf_dos_hardening.py:600` `test_sec_b2_valid_near_500k_structured_pdf_passes_http_200_under_production_limits` ("Calibration builder not present in this checkout"; the builder lives in the aedd repo `.orchestration/repro/`, not in the staging tree), **not** a POSIX `RLIMIT_AS` path as the package says. Effect: the only automated near-limit structured-PDF acceptance gate (M4/M9-4/SEC-B2) never runs in staging. I executed it manually against `f85334b` (2 × 94 pages, ~498k chars): HTTP 200, 22 alignments, wall 24.8 s / 29.0 s / 27.5 s / 23.9 s / 29.2 s against a 30 s limit — passes, but the margin is thin and machine-dependent (N-1). |
| 42/42 frontend, tsc, oxlint, vite build | VERIFIED | copy of `frontend/` at `f85334b`: 8 files / 42 tests, `tsc -b` exit 0, oxlint no output, build OK |
| 14/14 Phase A vs true base `07d9d2d` | VERIFIED | fresh-process snapshots of `07d9d2d` vs `f85334b`: 14 keys byte-identical |
| 27/27 harness, deterministic, clean tree | VERIFIED | 27 ok, all deterministic, `git.dirty=false`, CONTENT typed 242/242 |
| Benchmarks (`r2-delta-benchmarks.json`) | PARTIALLY VERIFIED | 2×2,400-line HTTP 200 reproduced (6.3 s vs 7.963 s reported); 3k-prose+table verified via `build_result` (0.47 s; HTTP 1.897 s not re-run); ratio fields inconsistent (N-2); all benchmark inputs have disjoint boxes |
| Chrome E2E (`m9-responsive-e2e-chrome.json`, head `f85334b`) | REPORTED / NOT_VERIFIED | not re-run; artifact shows 0 overflow and 0 console/page errors at 390/768/1024/1440, but `export_html_verified` is `null` at 390/768/1024 and `true` only at 1440 — contradicts the package line "export_html_verified=true" for all viewports |
| Security audit artifact | REPORTED | hash matches; my greps found no new dangerous primitives in the delta |

## 7. Non-blocking observations
- **N-1** Near-limit structured PDF takes 24–29 s of the 30 s budget here; one slower run fails both the test and the user request. Add the builder to the staging tree so the test runs, and calibrate a margin policy (SEC domain).
- **N-2** Doubling ratio is 1.912× in the package and 3.117× in the artifact; both measure non-overlapping boxes only.
- **N-3** `export_html_verified` is `null` at three viewports.
- **N-4** Package §1 "untouched" list omits `similarity.py` and `compact_alignment.py` (changed, harmlessly — §2).
- **N-5** `_extract_page_fast` parity corpus is two real PDFs; add Vietnamese multi-column/rotated samples if available.

## 8. Required next actions
1. Fix F-M4-2 (and F-M4-3) in `pdf_extractor.py` with the overlap regression test; re-review M4 only (`pdf_extractor.py`, `tests/test_unified_document.py`). M3 and M5–M9 approvals stand if no other file changes.
2. Obtain Codex `SEC15B-M2-R2-codex.md` approval and run the near-limit test inside staging; no merge before both.

AEDD-DONE
