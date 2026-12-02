# Known issues — adjudicated by Claude, 2026-12-01, commit 6dd3d8c

Source of F-xx: reviews/P0.2-agy.md. "Reproduced" = observed by running
`python .orchestration/repro/audit_p02.py` from the worktree root. None is fixed yet.

## Reproduced

| ID | Severity | Observed |
|---|---|---|
| F-01 | critical | `1,000.50 USD`->`100050 USD` and `0,025%`->`25%` reported as no value change, LOW |
| F-02 | critical | heavily edited clause in the same article becomes DELETED + ADDED |
| F-14 | critical (raised from high) | digit run: 2k=2.1s, 4k=8.1s, 8k=33.5s; no budget stops it |
| F-05 | high | `cam kết` -> `không cam kết`: no delta, no review flag |
| F-04 | high | spelled-out amount changes: no delta, no review flag |
| F-06 | high | month/year change and dot-separated dates: no delta (variants A, C) |
| F-19 | high | shifted duplicate edited clauses matched crossed, one reported MOVED_AND_MODIFIED |
| F-22 | high | ~2.4 KB single-line article exceeds score_work |
| F-03 (case B) | high | review_priority HIGH with needs_review=false |
| F-08 | medium | words from the next sentence produce a CRITICAL percentage change |
| F-07.1 | medium | `điểm đ` dropped from cross reference |
| P2-LABEL | high | renumbered + edited row emits no number evidence; no renumber cross-ref risk |
| P1-NOSPACE | high | `2.Tên` without a space merges into the previous clause |

## Reported, not yet reproduced (do not fix before reproducing)

F-03 cases A and C, F-07.2-6, F-09, F-10, F-11, F-12, F-13, F-15, F-16, F-17, F-18, F-20,
F-21, F-23. (My probes for F-03C and F-07.2 paired differently from the report's claim.)

## Tooling

- Harness aedd-dev-v1 rejected (reviews/P0.3-R-agy.md): MOVE scored for delete+insert, no
  coverage figure, other defects. Fix task: P0.3-F.
- Supervisor limits are listed in its module docstring.

## H1/H2 status (reviews/H-R-agy.md rejected round two; reproduced by Claude)

Round two silently drops an amount that follows a date, loses the scale word for unparsed
amounts, and treats `00.025%` = `25%`. Round three (prompts/H1-H2c.md) in progress.

Pre-existing, out of H1/H2 scope, not yet fixed (reviewer findings 13-15):
compound scales (`1 tỷ 500 triệu`), prefix currencies (`$100`, `USD 100`), bare scales
without currency, money period (`USD/tháng`), spelled-amount window of 24 characters and
missing `ngàn`/`tỉ`, full-width punctuation, `VNÐ` (U+00D0). `DELIMITED_REST` in the parser
is quadratic on multi-line input (its caller passes one line today).

## After H1/H2 passed (2026-12-01)

F-01 and F-14 fixed. Space-grouped digits ('100 000 dong' read as 0) fixed. DELIMITED_REST
quadratic on multi-line input remains (caller passes one line).

Recorded, not blocking (reviews/H-R3-agy.md): range dash merging across a newline; dotted or
slashed labels before a dash ('Muc 1.2 - 500...'); leading separator right after body_offset;
frequency words suppressing grouping; tab-separated columns and unlisted labels merging into
space-grouped numbers; mixed dot/space grouping dropping a group; quoted or doubled signs.
Number extraction is heuristic and will keep having edge cases.

Proposed safety net (not implemented): when digits or negation words change inside a paired
row and no value-changed delta explains it, force needs_review with a specific reason. It
would cover unknown formats, F-04, F-05 and F-06 without parsing them. Existing tests expect
HIGH with needs_review=false for some duration changes (F-03), so changing that is a
user-visible policy decision.

## After H3a4 Independent Review & H3a5 Fix (Antigravity, 2026-12-01)

- **Safety net H3a5 (`REVIEW_REQUIRED` awaiting Claude Code independent review):**
  - Covers F-03B (30→90 ngày `HIGH` + `needs_review=True`), F-04, F-05, F-06A/C (via safety-net review warnings without raising priority).
  - Independent review `reviews/H3a4-R-agy.md` caught 4 blocking defects in Codex's H3a4 (B1 modal/following_word across punctuation/sentence boundaries, B2 partial entity overlap masking whole tokens on `05/03/2026.5`→`5/3/2026.9` and `+05/03/2026`→`-5/3/2026`, B3 partial opcode intersection drop + OOB `IndexError`, B4 UI/HTML/print-PDF `needs_review` & `page_warnings` inconsistency) plus M1 (`:-5`/`=-5` unary sign delimiters), M2 (`VNÐ`), M3 (`không thể`/`không nên`).
  - All B1–B4 and M1–M3 fixed and verified in H3a5 (`1242` backend tests, `26` frontend tests, `tsc`/`oxlint`/`vite build`, `14/14` Phase A compat, `27/27` harness deterministic). **Uncommitted** pending Gate 6 independent review by Claude Code (`prompts/H3a5-review.md`).
- **Additional P0.2 audit findings runtime-reproduced on 2026-12-01 (now mapped to M2–M9 specs):**
  - `F-03A`: cross-article verbatim `MOVED` downgraded from `HIGH` to `MEDIUM` with bogus `TEXT_EDIT` (scheduled in `M3-ALIGN`).
  - `F-03C`: `FORMATTING_ONLY` money delta masks substantive prose rewrite to `LOW` (scheduled in `M3-ALIGN`).
  - `F-07.2`: `"khoản nêu trên"` → `"điều này"` on paired row emits `FORMATTING_ONLY` instead of `CHANGED` (scheduled in `P2.a`).
  - `F-07.3`: renumbered + edited article omitted from `renumbered_targets` (scheduled in `P2.a`).
  - `F-07.4`: case-only `Điều 2` → `ĐIỀU 2` falsely marks `RENUMBERED` and triggers `INTERNAL_CROSS_REFERENCE_RISK` (scheduled in `P2.a`).
  - `F-07.5`: explicit `Khoản 2` produces `"KHOẢN KHOẢN 2 ĐIỀU 2"` key mismatch (scheduled in `P2.a`).
  - `F-09`: Phase A `text_diff` treats NFC vs NFD Vietnamese text as `replace` (scheduled in `P7-HARDENING`, compat-checked).
  - `F-10`: inherited modality bypasses `"bên phải"` party-noun guard (scheduled in `M3-ALIGN`).
  - `F-11` & `F-12` (UI/HTML export layer): fixed in H3a5 (`report.ts` includes `UNCHANGED` review rows + `page_warnings`, `App.tsx` surfaces `page_warnings` cleanly); backend `result.warnings` schema intentionally preserved for Phase B1/B2 compatibility.
  - `F-16`: Phase A `diff_words` exhibits cubic blowup on alternating tokens (reproduced 2026-12-01: `200` pairs / `1.1 KB` = `0.522s`, `400` pairs / `2.3 KB` = `4.401s`, `8.43x`; scheduled in `P7-HARDENING`).
  - `F-18`: `/api/v1/documents/extract` reflects unsanitized path traversal filename `../../../etc/passwd` in HTTP 400 `detail` (reproduced 2026-12-01; scheduled in `P7-HARDENING`).
  - `F-20`: `pair_entities` exact-key cancellation is asymmetric under `(old, new)` reversal (scheduled in `P7-HARDENING`).
  - `F-21A`: 361 KB valid contract exceeds `MAX_SCORE_WORK` (6.35M > 5M) during double-counted vectorization (scheduled in `P4-PRUNING`).
- **Not reproduced (will NOT be changed):** `F-07.6` (both `UNCHANGED` and `MODIFIED` rows with unresolved cross-reference already receive `HIGH` via `AMBIGUOUS_ENTITY`).
- **Still unverified / deferred until touching module:** `F-13`, `F-15` (`extract_pdf_file` verified lacking `MAX_TEXT_CHARS`, now split out as early P0 hotfix `SEC-F15.2`), `F-17`, `F-23` (code-verified in P0.2, reproduction tests required before fixing in `SEC-F15.2` / `P4-PRUNING` / `P7-HARDENING`).

## After H3a5 Independent Review (Claude Code) & H3a6 Fix (Antigravity, 2026-12-01)

- **Claude Code independent review `reviews/H3a5-R-claude.md`** returned `CHANGES_REQUIRED` with 1 critical blocker (`A-B1`) and non-blocking findings `A-N1`–`A-N10`.
- **Resolved in H3a6 (`REVIEW_REQUIRED`, awaiting Claude Package #02 re-review `reviews/H3a6-R-claude.md`):**
  - `A-B1` (CRITICAL): Replaced bare `không` bigrams with a 3-gate contextual Vietnamese nominal-compound disambiguator (Gate 1 modal tail override, Gate 2 positive 3-token nominal compound framing, Gate 3 adjacency contiguity). Also added `thống nhất`, `tỷ lệ`, `triệu tập` to numeric compounds and guarded `tư bản` after `thứ`/`quý`. Verified on all Claude counterexamples in both directions + HTTP E2E (`khách hàng không được hủy đơn → ... không phải hủy đơn` returns `needs_review=True`, `LOW`, `UNEXPLAINED_NEGATION_CHANGE`).
  - `A-N1` (MEDIUM): Extended `_SIGN_DELIMITERS` (`([{:;,=≥≤<>"'“‘«/`), normalized glued unary signs (`+-−–±`), supported spaced explicit signs (`+-−±`, excluding en-dash `–` list separator), and tokenized accounting parenthesised negatives `(digits)`.
  - `A-N2` (MEDIUM): Cross-side promotion of contrasting `ambiguous_number` words inside the same opcode (`giao năm hồ sơ → giao một hồ sơ`), keeping `một bên → mỗi bên` and `gửi một thông báo → gửi thông báo` quiet.
  - `A-N4` (MEDIUM): One-sided insert/delete opcodes immediately adjacent after an unmasked negation or modal tail flag `UNEXPLAINED_NEGATION_CHANGE` (`không bán → không chỉ bán`, `không có quyền chấm dứt → không có quyền đơn phương chấm dứt`), keeping predicate replacements and distant inserts quiet.
  - `A-N6` (LOW): Restated symmetry postcondition truthfully: strictly symmetric under **Mode A (mirrored opcodes)** (`0/5000` in `.orchestration/runs/fuzz-h3a6-report.json`); **Mode B** (`diff_words` reversal) has `93/5000` upstream `difflib.SequenceMatcher` opcode-partitioning asymmetries. Committed reproducible harness `.orchestration/repro/fuzz_change_guard.py`.
  - `A-N8` (LOW): Added Vietnamese labels in `frontend/src/semanticStage.ts` for all 40 backend warning & review_reason codes (tested in `semanticStage.test.tsx`).
  - `A-N9` (LOW): Escaped `entry.page` via `escapeHtml(String(entry.page))` in `frontend/src/report.ts` (XSS test added in `report.test.ts`).
  - `A-N10` (LOW): `_adjacent` now rejects blank lines containing spaces (`gap.replace("\r\n","\n").replace("\r","\n").count("\n") < 2`); updated `len(spelled) <= 24` comment accurately as a defensive direct-caller bound.
- **Explicitly Documented Limitations & Scheduled Follow-Ups (NOT claimed covered by H3a6):**
  - `A-N3` (MEDIUM — outside guard scope): Standalone unit swaps (`ba ngày → ba tuần`, `5 mm → 5 cm`), comparator flips (`>5 tấn → <5 tấn`), and exception-word flips (`bao gồm thuế → trừ thuế`) without a numeric or negation token change are NOT detected by `change_guard`.
  - `A-N5` (MEDIUM — pre-existing `b3-v1` product policy): Unpaired `ADDED`/`DELETED` `CLAUSE`/`TABLE` rows receive `review_priority=HIGH` (`CLAUSE_OR_TABLE_ADD_DELETE`) with `needs_review=False` on the child row while the parent `ARTICLE` carries structural warnings; `change_guard` runs strictly on paired modified rows under `b3-v1`.
  - `A-N7` (LOW — scheduled in M9): Adversarial long combining-mark runs (`"a" + "\u0301\u0316"*40000`) exhibit quadratic cost inside Python's `unicodedata.normalize("NFC")` (`~3.5s` in `_tokens`, `~13.9s` pipeline); bounded via `MAX_COMBINING_MARKS_PER_CHAR = 16` in `M9-Phase7-hardening-spec.md`.
  - `F-12` API-level note (`T-7`): Page warnings are surfaced in UI (`App.tsx`) and HTML export (`report.ts`); top-level API `result.warnings` continues to keep page warnings on `old_document.page_warnings` and `new_document.page_warnings`.
  - `M8-3` Table merged-cell note: Plain-text/pipe PDF extraction cannot detect visually merged cells that fill every column without leaving `> 40%` empty cells or overlapping PDF `x0..x1` boxes; table diffs therefore retain conservative `TABLE_REQUIRES_MANUAL_REVIEW`.

## After Claude Package #02 Review & H3a7 Safety-First Redesign (Antigravity, 2026-12-01)

- **Claude Package #02 reviews (`reviews/H3a6-R-claude.md`, `reviews/M2-M9-rechallenge-claude.md`)** caught critical root causes (`H6-1` trigram `không` exemptions, `H6-2` unguarded `triệu tập`/`tỷ lệ`, `SEC-1..4`, `SDM-1..4`, `M2..M9` gaps).
- **H3a7 Safety-First Redesign (`RESOLVED_PENDING_REVIEW` — assigned to OpenAI Codex for Independent Gate 6 Review per `DEC-REVIEWER-H3a7-20261201`):**
  - `DEC-SAFE-20261201`: Deleted ALL ambiguous `không` compound exemptions (`H6-1`). Editing `"không"` directly inside nominal compounds (`đường hàng không → đường biển`) now conservatively sets `UNEXPLAINED_NEGATION_CHANGE` (`needs_review=True`, priority unchanged); unedited nominal compounds remain quiet.
  - Resolved `H6-2` (universal preceding-number guard on `_NUMERIC_COMPOUNDS` + digit `number_neighbor`), `H6-3` (NBSP, `~|`, glued unicode numeric sign, accounting `( 5.000 )`/`(5%)`/`(5 triệu đồng)`), `H6-4` (symmetric spaced `-`/`–` range/list dashes), `H6-5` (scope adverbs in replace opcodes & before negation), `H6-8` (exact denominator `3,423`, computed per-case root causes, 7-profile 3-repeat entity-rich scaling, 600-case metamorphic oracle), `H6-9` (`symmetric_unexplained_changes` achieving `0/5,000` Mode B guard asymmetry on Invariant S7), and `H6-10` (`LABEL_NOT_AT_START` + programmatic `S5` sync test).
- **Explicitly Documented H3a7 Scope Limitations (NOT claimed covered):**
  - `H6-6`: Standalone deletion of a single uncontextualized ambiguous number word (`giao năm hồ sơ gốc → giao hồ sơ gốc`, without unit/digit/contrasting word) stays quiet to avoid high false positives on the Vietnamese indefinite article `một` (`gửi một thông báo → gửi thông báo`).
  - `H6-7`: `contract_parser.py:395` currently filters blank lines before joining `own_text` with `"\n"`, so blank-line modal adjacency break applies to direct `change_guard` callers and awaits M4 `line_index`-gap `paragraph_boundaries` (current pipeline behavior errs conservatively by flagging, never missing).
  - `H6-4` trade-off: Spaced ASCII hyphen `- 5 → 5` (without `+`) is treated symmetrically with list/range en-dash `–` (`từ 5 - 10 → 5 – 10`, `hạng mục - 5 → hạng mục: 5` stay quiet; glued `-5` and spaced `− 5`/`+ 5`/`± 5` always flag).
  - `A-N3`, `A-N5`, `A-N7` (combining-mark cap in M9), `F-12` API-level note, and `F-20` upstream `entity_delta` asymmetry (fixed in M9) remain accurately tracked.
- **PDF Security Split (`DEC-SEC15-SPLIT-20261201`):**
  - `SEC-F15.2-A` (narrow hotfix): streaming `MAX_TEXT_CHARS` + source-verified `page.close()` (replacing `flush_cache()` which left `get_textmap` `lru_cache` retaining ~75% RAM). Does NOT claim compressed stream or vector-operator DoS protection.
  - `SEC-F15.2-B` (deep PDF DoS hardening): streaming FlateDecode inflation cap (`299 KiB → 602 MiB`), ToUnicode decoded-char cap (`8k → 1.6M` chars), graphics/rect op cap (`3 KiB / 100k rects → 398 MiB / 51.7s`), and empirically calibrated OS worker memory cap (`RLIMIT_AS` / Windows Job Object).


## After Codex H3a7 Review, Claude Rev 3 Review, H3a8 Fixes & Isolated SEC-F15.2-A (Antigravity, 2026-12-01)

- **Codex H3a7 Gate 6 Review (`reviews/H3a7-R-codex.md`):** `CHANGES_REQUIRED` with 3 HIGH blockers (`H7-B1` numeric compounds after `một`/`năm`/`trăm`/`nghìn`, `H7-B2` accounting parens `(25 000)`/`(25\u00a0000)`/`(5 nghìn tỷ đồng)`/`(5 triệu đô la)`, `H7-B3` empty-alignment UI hiding PDF page warnings & export) + 1 LOW non-blocking (`H7-N1` `(7 triệu đồng) → (7 triệu VND)`).
- **H3a8 Focused Corrections (`RESOLVED_PENDING_REVIEW` — assigned to Codex focused delta re-review):**
  - Fixed `H7-B1` (`_preceded_by_numeric` covers all `_NUMBER_WORDS` with `compounds` guard while keeping standalone `một tỷ lệ <non-phí>` & `một tư vấn` quiet), `H7-B2` & `H7-N1` (bounded `<= 80`-char `_find_accounting_paren_close` emitting `ACCOUNTING_PAREN("(-)")` at `(` and `)` strictly outside interior entity spans), and `H7-B3` (`App.tsx` renders full toolbar/export/`SummaryBar`/top/doc/page/semantic alerts whenever `hasResultWarningsOrReview(result)` is true; `report.ts` includes document warnings and fixes empty-rows review text).
  - Additional honest boundaries documented from Codex's audit: zero-width characters (`-\u200b73 → +\u200b73`, `-\ufeff73 → +\ufeff73`) between sign and digit are unsupported sign-tokenization forms; H6-7 blank-line removal can normalize `không\n\nđược → không được` to `UNCHANGED` (deferred to M4 `paragraph_boundaries`); reverse diff in `symmetric_unexplained_changes` is not charged to `diff_total` and runs up to `product <= 200_000` (addressed in M9).
- **Claude Revision 3 Review (`reviews/REV3-design-challenge-claude.md`) & Revision 4 Delta Specs:**
  - **Incremental approvals locked (`DEC-INC-APPROVAL-20261201`, `snapshots/rev3/`):** `SEC-F15.2-A` (`c55d2bb3ed8b`), `M6` (`2024aecc737c`), `M9` (`e7f55118386e`), `TRACEABILITY-MATRIX` (`821945275506`).
  - **Global Risk Preservation (`DEC-RISK-PRESERVATION-20261201`, Invariant S8):** Enforced across M3, M5, M7, M8, M9 (`SHARED-DATA-MODEL.md` Rev 4 §3).
  - **Verbatim Rev 1 & Rev 2 snapshots recovered** from conversation transcript into `snapshots/rev1/` & `snapshots/rev2/` and restored into 100% self-contained Revision 4 specs (`snapshots/rev4/`).
  - **Isolated `SEC-F15.2-A` implemented** in dedicated worktree `C:\Users\Admin\contract-diff-sec15a` (`aedd/sec-f15-2a` from `4cb6259`, zero overlap with H3a8 or demo) for independent Codex Gate 6 review.
  - **Documented Revision 4 boundaries (`N-A1`, `N-B2`, `N-M3-2`, `N-M4-2`, `R3-SB-2/3`):** `SEC-F15.2-A` leaves decoded content streams referenced on `pdfplumber.Page` (~`0.18 MiB` at 25 unpadded pages vs `87.9 MiB` with `flush_cache()`); `SEC-F15.2-B` `/XRef`, `/ObjStm`, and `/ToUnicode` `bfrange` CMap loads are explicitly documented residuals contained by Layer A OS process memory cap + wall-clock kill, and single-page `> 200k` decoded chars is capped; M3 additive recovery allows `0.62+0.62` to beat `0.95`; M4 does not fabricate paragraph boundaries across page breaks without gap cues; M8 irregular (`REFUSED_IRREGULAR`) tables `> 100` rows remain subject to `MAX_DIFF_PAIR_WORK` until M9 removes the legacy product gate.

## After Gate 6 Approvals (`H3a8`, `SEC-F15.2-A`), Rev 4 Locks & `SEC-F15.2-B` / `M2` Implementation (Antigravity, 2026-12-01)

- **Closed in Committed/Verified Milestones:**
  - **`H3a8` (`2239b82`, fast-forwarded into `phase-a-hardening`):** Codex Gate 6 `APPROVED` (`reviews/H3a8-SEC15A-R-codex.md`); `H7-B1`, `H7-B2`, `H7-B3`, `H7-N1` CLOSED. Optional non-blocking UI polish suggestion `O-H8-1` (distinct Vietnamese label for empty-rows `needs_review` alert vs normal review rows) logged to backlog.
  - **`SEC-F15.2-A` (`c78da2c` → cherry-picked `07d9d2d` on `aedd/integration`):** Codex Gate 6 `APPROVED`; awaiting combined `H3a8 + SEC-F15.2-A` full regression at `FreeGB >= 8 GB` before fast-forwarding into `phase-a-hardening`.
- **Implementation Conditions & Review Notes Tracked Across Active Milestones:**
  - **`SEC-F15.2-B` (`I-SB-1..3`, `N-B1..3`):** All 3 mandatory Claude conditions implemented in `aedd/sec-f15-2b` (`I-SB-1` `_has_memory_error` exception-chain walk + zero-import error classes in `worker.py`; `I-SB-2` shared `_PreflightBudget` across `subinterp()`; `I-SB-3` `MAX_PDF_TOTAL_OPS = 1_500_000` + preflight deadline raising `PDFExtractionTimeoutError` → HTTP 504), plus `N-B2` single-page `200,000`-char decoded cap documented as explicit boundary. Empirical calibration completed (`runs/sec-f15-2b-calibration.json`): valid `94p / 497,908`-char Vietnamese contract PDF passes `/documents/extract` HTTP 200 (`20.77s`), two `94p / 497,908`-char PDFs peak at **`113.9 MiB`** under Windows Job Object (`recommended = 768 MiB == configured`), and two `48p` PDFs pass `/comparisons/structured/pdf` HTTP 200 (`23.73s < 30s`). Disclosed baseline throughput note: pure `pdfplumber` `extract_text()` runs at `~27k–29k chars/s` on this CPU (`~37s` on `2 × 498k` chars vs unmodified `COMPARISON_TIMEOUT_SECONDS = 30.0s`; Layer B/C preflight overhead is only `~2.0s` / `~5%`).
  - **`M2` (`P2.a`, `DEC-M2-LABEL-SPAN-20261201`, `N4-2`):** Uses `LabelChange.old_span`/`new_span` (matching committed `experiments/aedd/harness.py:112-115` and `tests/test_aedd_harness.py:224`); sets `parent_status=None` when cross-type match applies (`N4-2`).
  - **Baseline Security Audit (`runs/security-audit-baseline.json`, Gate 7/11):** Zero secrets, zero frontend XSS sinks, zero backend dangerous primitives; noted `app/api/routes/documents.py` & `comparisons.py` raw filename reflection (`F-18`, scheduled in `M9`).
  - **Upcoming Milestone Implementation Notes (from `REV4`, `REV5`, & `REV6` — `13/13 DESIGN_APPROVED_AND_LOCKED`):** `N4-1` (apply SHARED S8 `>= HIGH` floor on M9 approx diffs), `N4-3` (exception-clause exclusion aligned in M7), `N4-4` (M4 captures word x-coordinates for `PDF_GEOMETRY`), `N4-5` (M5 conservative warning vs condition (b) cleanup), `N4-8` (`ALGORITHM-RESEARCH` Alg 11 aligned), `N4-9` (Gate 6 reviewer verifies `safe_filename` in M9), `N5-1` (M3 §5 test asserts gate admission on repeated-wording fillers), **`I-M7-1`** (mandatory M7 member-row S8 floor), `N5-2` (explicit closed sentence-punctuation set `. , ; :`, excluding `%` and `-`), `N5-3` (M7 keeps `pairing_status` enum unchanged), `N5-4` (M8 header currency-only change `(VND) → (USD)` without a number yields no `MONEY` entity), **`I-M8-1`** (mandatory M8 Part 1 text-based changed-line whole-line floor incl. Case E deleted `Tiền tệ` column → `CRITICAL`; Part 2 catch per-cell/per-line 64-entity/256-candidate limits inside `table_diff` as `INCOMPLETE_BUDGET` + `CRITICAL` floor preserving unrelated `30 → 90 ngày` `COMPLETE HIGH`), `N6-1..7` (union whole-line signals into owning row; pass `node_type="CLAUSE"` to `classify_pair` on added lines; assert `<= 2,048` not `4` on 30-row 3-money-col test; overflow cross-ref conservatively `CRITICAL`; documented boundaries).

## After Isolated Non-Blocking Staging of `M3`–`M9` (`aedd/staging-m3-m9` @ `b7e892d`, Antigravity, 2026-12-02)

- **Resolved in Staged `M3`–`M9` (`STAGED_PENDING_GATE6_REVIEW` — NOT yet Gate 6 APPROVED or merged into `aedd/integration`):**
  - All remaining P0.2 audit defects (`F-02`, `F-03A/C`, `F-08`, `F-09`, `F-10`, `F-13`, `F-16`, `F-17`, `F-18`, `F-19`, `F-20`, `F-21A`, `F-22`, `F-23.3`, `P1-NOSPACE`, `H6-7`, `A-N7`) are implemented and verified in `aedd/staging-m3-m9` (`1,602/1,602` pytest, `40/40` Vitest + `tsc`/`oxlint`/`vite`, `14/14` Phase A compat, `27/27 ok` & `27/27 det` harness, `runs/audit-p02-after-m9-staging.txt` exit 0, `runs/security-audit-m9-staging.json` `0` secrets/XSS/dangerous primitives and `3/3` routes using `safe_filename()`).
  - All 5 mandatory implementation conditions (`I-SB-1..3`, `I-M7-1`, `I-M8-1` Parts 1 & 2) and implementation notes (`N4-1`, `N4-4`, `N4-5`, `N4-9`, `N5-1..4`, `N6-1..6`) implemented and tested.
- **Explicitly Documented Operational Residuals & Boundaries (Unchanged — Honest Disclosure):**
  - `A-N3` (standalone unit swaps / comparator flips without numeric or negation tokens), `A-N5` (`b3-v1` unpaired `ADDED`/`DELETED` `needs_review` policy), `H6-6` (standalone uncontextualized ambiguous `một`/`năm` deletion), zero-width chars inside sign tokens (`-\u200b73`), `F-12` API-level `result.warnings` schema note, `N-B2` single-page `200,000`-char decoded cap, `/XRef`/`/ObjStm`/`bfrange` CMap residuals contained by Layer A OS cap + timeout, baseline `pdfplumber` `~27k chars/s` CPU throughput on `2 × 498k` char PDFs, and `M8-3` visually merged plain-text cells remain explicitly documented in `README.md` (`Phases 1–7 Support Matrix & Operational Boundaries`).
  - **Offline dependency CVE audit note (`runs/security-audit-m9-staging.json`):** Local `.venv` contains `74` Python packages and `frontend/package-lock.json` is present, but `pip-audit` is not installed locally and live advisory DB queries (`pip-audit` / `npm audit`) should be executed in CI with network access.
  - **Frozen `aedd-dev-v2` harness vs `b3-v2` relations:** Unmodified `experiments/aedd/harness.py` (`4cb6259`) scores row-level `alignments` only (`27/27 ok`, `2/2 struct`, `CONTENT 242/242`, `LABEL 4/6`, `MOVE 1/5`); the remaining `4` `MOVE` and `2` `LABEL` cases (`dev_moved_paragraph`, `dev_split`, `dev_merge`, `dev_table_reorder`) are verified char-for-char via `b3-v2` `result["relations"]` in `runs/b3v2-extended-dev-scoring-m9.json`.

## After External Gate 6 R1 Reviews & Focused R2 Delta Fixes (`2026-12-02`, Pending R2 Delta Approval)

- **R1 Blocking Findings — ALL 7 RESOLVED & VERIFIED (Pending Independent R2 Delta Approval):**
  - `SEC-B1` (HIGH): Fail-closed Windows Job Object creation/assignment + POSIX `RLIMIT_AS` enforcement in `app/core/worker.py`; verified via 3 new fail-closed tests.
  - `SEC-B2` (HIGH): `_fast_prescan_stream_ops` + `_extract_page_fast` in `app/extractors/pdf_extractor.py`; live unmodified `2 × 94p` (`497,908` chars each) structured PDF now passes **HTTP `200` in `21.425s < 30.0s`** under unmodified `768 MiB` cap (superseding the earlier R1 `~39s` baseline `pdfplumber` throughput limitation!); all `< 2.0s` operator-bomb and image-heavy control assertions tightened and passing; V2b `bfrange` CMap upgraded to genuine 48-range 3-byte bomb unconditionally raising `PDFResourceLimitError`.
  - `M2-B1` (HIGH): Canonical `is_polarity_safe_format_only` shared verbatim between `compact_alignment.py` and `app/schemas/alignment.py:_validate_v2_truth_table`.
  - `M2-B2` (MEDIUM): `rowHasVisibleChange` and equal-`kappa` label-format highlight on `node.number_span` (`Điều 2 → ĐIỀU 2`) visible in UI summary, DiffPane, and HTML report with `label_change == null`.
  - `M2-B3` (MEDIUM): `SDM-1` invariant 4 restricts zero-width `TABLE_CELL_CHANGE` spans strictly to validated empty cells in `node.table_grids`.
  - `F-M4-1` (MEDIUM): `page_line_words` rewritten as exact `O((W+L) log(W+L))` vertical sweep-line min-heap (`2,500`-line `8.69s → 0.0476s`, `182.5×` speedup, `1.912×` doubling ratio; Claude's `2 × 2,400`-line single-page PDF HTTP `200` in `7.963s` vs old `30.3s` 504 timeout and base `9.9s`).
  - `F-M9-1` (MEDIUM): Removed residual `product > MAX_DIFF_PAIR_WORK` gate in `app/engines/table_diff.py:_diff_chunk_shifted`, routing through `diff_words_with_anchors_and_meta` with actual `steps_used` budget charging and forwarding `diff_max_gap_steps` (`3,000`-token prose + paired PIPE table HTTP `200` `COMPLETE` in `1.897s`; full S3/S8 safety flags under `diff_max_gap_steps=1`).
- **R1 Non-Blocking Notes Closed / Tracked:**
  - **Closed in R2:** `N-B2` (`MAX_PDF_PAGE_DECODED_CHARS = 200,000` disclosed in `README.md`), `N-4` (harness re-run at clean committed `HEAD` `f85334b`, `dirty: false`), `N-6` Phase A compat explicitly run with `--revision 07d9d2d` (`14/14` exact SHA-256), Chrome E2E 404 favicon fixed (`frontend/index.html` → `0` console errors across all 4 viewports).
  - **Tracked Non-Blocking Backlog (from Claude `reviews/M3-M9-STAGING-R-independent.md` §6, no action required for Gate 6 approval):** `N-1` (`CERTIFIED_SHORTCUT` `second_best_gap=1.0` documentation note), `N-2` (`DEC-M5-SENTENCE-FALLBACK-20261202` formal spec ratification note), `N-3` (harness `typed_hit` vs `NodeRelation` phrasing), `N-5` (irregular row cliff on large tables stays safe `UNASSESSED`/PARTIAL per S3), `N-6` (F-17 `owner_start_time` comparison), `N-7` (M3 F-08 NFD abbreviation conservatism).


## After External Gate 6 R2 Reviews & R3 Micro-Delta Fixes (`2026-12-02`, Pending R3 Micro-Delta Approval)

- **Closed by External Reviewers in R2 (`reviews/SEC15B-M2-R2-codex.md` & `reviews/M4-M9-R2-claude.md`):**
  - **`SEC-B1`** (CLOSED by OpenAI Codex), **`M2-B1` / `M2-B2` / `M2-B3`** (ALL CLOSED by OpenAI Codex → **`VERDICT_M2: APPROVED`**, committed & integrated onto `aedd/integration` as `5c4f88b90844f1c694f3ea5a88a786df366486f7`), **`F-M4-1`** original 2,400L disjoint case (CLOSED by Claude Code), and **`F-M9-1`** (CLOSED by Claude Code → **`VERDICT_M9: APPROVED`**, joining standing `M3`, `M5`, `M6`, `M7`, `M8`).
- **Final 2 R3 Micro-Delta Findings Fixed & Target-Verified (Pending External R3 Approval):**
  - **`SEC-B2` (HIGH, Codex R2):** Valid punctuated PDF Name false rejection (`/a:a:a...`) fixed via exact contiguous `_FAST_OP_TOKEN_RE` + explicit delimiter stack + multi-stream whitespace guard matching `PSBaseParser`/`PSStackParser` verbatim (`0/15,000` random 1- & 2-stream mismatches + `0/1,536` byte-position mismatches vs `PDFContentParser`; live `>200 KB` punctuated PDF Name HTTP `200` in `1.931s`; `114/114` targeted pytest `0 skipped`).
  - **`F-M4-2` (MEDIUM, Claude R2) & `F-M4-3` (LOW, Claude R2):** Residual `O(W·A)` overlapping tall-box active-set scan and equal-`x0` tie-breaking fixed in `app/extractors/pdf_extractor.py:page_line_words` (`fb440b7`) via strict worst-case `O((W+L) log(W+L))` iterative array presence segment tree + per-center lazy-deleted `line_idx` min-heaps + `(x0, orig_word_idx)` sort (`0/40,000` raw differential mismatches vs `b7e892d` oracle; overlapping tall-box `2500L=0.1748s → 5000L=0.3721s`, ratio `2.129×`; Claude's `2 × 3,200L` tall-glyph PDF HTTP `200` in `10.361s`, down from `30.3s 504` and 41% faster than base `07d9d2d`'s `17.5s`; `128/128` targeted staging pytest `0 skipped`).
  - **Claude R2 §6 `N-1` (Staging Near-500k Test Skip):** Fixed by inlining self-contained `_build_near_limit_contract_pdf()` directly into `tests/test_pdf_dos_hardening.py` (`0 skipped` in both `contract-diff-aedd` and `contract-diff-staging`).
- **Host RAM Note (R3 Verification):** `AvailPhys = 4.67–4.79 GiB < 8.0 GiB` during R3 verification; heavy full `1,515`/`1,611`-test suites deferred until `AvailPhys >= 8.0 GiB` for final combined post-integration acceptance.


## After R3 Approvals & Sequential Integration (`aedd/integration` @ `cfee62a`, 2026-12-02)

- **ALL Blocking Review Findings Closed (`10/10` Milestones Gate 6 `APPROVED`):**
  - `SEC-B2` (`CLOSED` by OpenAI Codex in `reviews/SEC15B-R3-codex.md`, `VERDICT_SEC15B: APPROVED`).
  - `F-M4-2` & `F-M4-3` (`CLOSED` by Claude Code in `reviews/M4-R3-claude.md`, `VERDICT_M4: APPROVED`, `VERDICT_CROSS_MILESTONE_INTEGRATION: APPROVED`).
- **Non-Blocking R3 Informational Notes Logged (No Gate 6 Action Required):**
  - Codex R3 §Findings #2: `_fast_prescan_count_ops` docstring says unclosed delimiters return `None`, while incomplete trailing-stack syntax currently returns its partial count and still defers to exact `_BudgetedPageInterpreter` when under budget (no bypass, no valid-PDF regression; optional future docstring/fallback polish).
  - Claude R3 `N-R3-1` (LOW): non-finite `±inf` coordinates dropped by `page_line_words` finite guard (NaN matches `b7e892d`; real-PDF reachability unverified; falls back safely to non-column handling).
  - Claude R3 `N-R3-2` / `N-R3-3` (LOW/INFO): wall-clock assertions in `test_unified_document.py` (`t_2500 < 0.8s`, ratio `<= 2.5`, extract `< 8s`, HTTP `< 17s`) may vary under heavy host load.
- **Current Gate Blocker (Operational Resource Only):** Host `AvailPhys` (`7.45–7.90 GiB`, last reading `7.588 GiB`) is `< 8.0 GiB` (`MIN_AVAILABLE_RAM_GIB = 8`). Heavy combined post-integration verification, rollback tagging, and demo fast-forward are cleanly paused without lowering the RAM gate until `AvailPhys >= 8.0 GiB`.
