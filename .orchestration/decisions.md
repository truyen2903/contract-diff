# Decisions

- 2026-12-01 Resume on the user's new request (previous handoff said stopped by user).
- 2026-12-01 User: do not scope around the submission date.
- 2026-12-01 Read-only agents run in a copy: headless `agy` writes files without asking.
  `agy --mode plan` answers with a plan instead of a report, so it is not used.
- 2026-12-01 Success requires the AEDD-DONE marker (heuristics on answer text misfired).
- 2026-12-01 Audit changes priority: silent wrong results and ReDoS go before P1/P2 work.
  Order: P0 gate -> H1 ReDoS -> H2 number parsing -> H3 modality/date/spelled amount ->
  H4 review flags -> P2.a labels -> alignment (F-02, F-19) -> P1 boundaries.
- Harness: row-aware metrics, version aedd-dev-v2 (prompts/P0.3-F-harness-fix.md).
- No commits: not requested by the user. All work is uncommitted in this worktree.
- 2026-12-01 P0.5-V2 #4 not adopted: successful codex stderr holds the whole transcript,
  including strings like '401 Unauthorized' from files it read, so scanning it on success
  rejects valid runs. The completion marker in the final answer is the success evidence.
- 2026-12-01 P0.5-V2 #3 fixed (Uncontained keeps write.lock); verification folded into P0.3-V.
- 2026-12-01 H1-H2 rejected: new lookbehind silently drops numbers glued to words or dots
  (found by Claude, differential probe against HEAD). Reopened as H1-H2b with a space-grouped
  digit defect that predates this work ('100 000 đồng' read as 0).
- 2026-12-01 Architect errors in H1-H2c spec: leading-zero rule made '05 ngay' ambiguous; en-dash
  ranges were not required. Corrected in H1-H2d. long_document +18% was timing noise (11-run
  median 0.585s vs 0.576s with the HEAD extractor).

## 2026-12-01 (third session) — user approvals
- Safety net approved: unexplained number/negation changes and date/duration changes require
  review; priority must not rise. Test expectations change only with that business basis.
- Merge of verified commits into the demo branch approved after backend regression and a
  frontend smoke test. No push.
- Done: f24137a, 4cb6259 fast-forwarded into phase-a-hardening (1046 backend, 21 frontend,
  UI smoke text+PDF+export, output/ hashes unchanged).
- User asked to continue Phases 1-7 autonomously with Codex and Antigravity afterwards.

## 2026-12-01 (fourth session — Antigravity Master Orchestrator)
- Compliance posture locked to `MODE_B = MANUAL_HANDOFF` per Master Goal §5: no unverified
  automated spawning of external CLIs (`codex`, `claude`) or `supervisor.py` external runs.
- Recovery verified: all 8 H3a4 uncommitted file SHA-256 hashes matched handoff §5, backup
  patch `aedd-handoff-20261201-uncommitted.patch` passed `git apply --check`, PID 40972
  confirmed dead with zero other active writers, stale `write.lock` removed safely, frozen
  pilot `output/` confirmed untouched (`git diff 6dd3d8c -- output` empty).
- Independent review of Codex's H3a4 (`reviews/H3a4-R-agy.md`) rejected release with 4
  runtime-reproduced blocking findings (B1 punctuation/sentence modal crossing, B2 partial
  entity masking on `05/03/2026.5`/`+05/03/2026`, B3 partial opcode intersection + OOB crash,
  B4 UI/HTML/print-PDF `needs_review` & `page_warnings` inconsistency) + M1/M2/M3.
- Antigravity implemented H3a5 with strict TDD (16 new backend + 4 new frontend tests);
  full verification passed (1242 backend, 26 frontend, tsc/oxlint/vite build, 14/14 compat,
  27/27 harness deterministic). Strictly held at `REVIEW_REQUIRED` (no self-approval, no
  commit/merge) pending Claude Code Independent Review (`prompts/H3a5-review.md`).
- Full mathematical specs (`specs/M2..M9`) and Mode B Task Packages (`prompts/P2a..P7`)
  prepared upfront without violating dependency gates (no code written past H3a5).

## 2026-12-01 — Standing Orchestration Governance (User-Approved Permanent Policy for MASTER GOAL)
1. Retain `MODE_B — MANUAL_HANDOFF` until an officially supported programmatic integration path
   (commercial API keys + explicit user billing authorization) is verified and granted. Official
   vendor policy audit recorded in `.orchestration/compliance-mode-assessment.md` (Anthropic,
   OpenAI, Google all restrict consumer subscription OAuth from automated external agent harnesses).
2. Never bypass Gate 6, never skip Independent Review, and never self-approve code implemented by
   the same agent.
3. Batch all independent Review, Design Challenge, and Cross-Milestone Architectural Consistency
   tasks into a single consolidated Master Task Package for Claude Code (`prompts/CLAUDE-MASTER-PACKAGE-01.md`)
   to minimize human handoff round-trips without skipping dependencies or Quality Gates.
4. Claude Code writes structured review outputs directly into `.orchestration/reviews/`
   (`H3a5-R-claude.md`, `M2-M9-design-challenge-claude.md`) for automatic ingestion upon resumption.
5. After receiving review results, Antigravity automatically resolves findings, verifies, closes
   Quality Gates, commits (no AI attribution, no remote push), fast-forwards `phase-a-hardening`
   after regression + smoke checks, and advances to the next ready milestone without routine prompts.
6. When external handoff to Claude Code or Codex is required under Mode B, emit the complete Task
   Package path and exact execution command immediately — NEVER present a coordination-mode choice menu.
7. Strictly prohibit quota bypass, credential sharing, account rotation, auth proxies, or any
   ToS-violating integration. Preserve full AEDD Phase 1–7 scope, mathematical rigor, and frozen pilot.

## 2026-12-01 — DEC-F02-20261201: Approved F-02 Behavior Change & Multi-Evidence Clause Alignment Policy
- **Decision ID:** `DEC-F02-20261201`
- **Traceability:** Audit finding `F-02` (`reviews/P0.2-agy.md`), Claude Design Challenge `M3-1` (`reviews/M2-M9-design-challenge-claude.md`), User executive decision 2026-12-01.
- **Policy:**
  1. When a clause is heavily edited but has sufficient evidence confirming correspondence with its old clause, represent it as a content modification of the paired clause (`MODIFIED` / `MOVED_AND_MODIFIED`) rather than splitting into `DELETED` + `ADDED`.
  2. Explicitly authorized to update legacy test expectations that directly contradict this business decision (specifically `tests/test_clause_aligner.py`: `test_weak_local_edge_is_not_resurrected_below_orphan_threshold` and `test_orphan_component_overflow_and_local_fallback`, plus `tests/test_assignment.py` L1 tie oracle when superseded by joint F-02/F-19 fix). Unrelated tests MUST NOT be modified or weakened.
  3. **Strict guardrails:**
     - Never mechanically lower global similarity thresholds.
     - Never assume two clauses with the same number label have the same content.
     - Never rely on structure as sole evidence, never force alignment without sufficient evidence, and never ignore competing candidates.
     - For the intermediate similarity band `0.55–0.59`, apply neither blind acceptance nor blind rejection by score alone: evaluate content evidence, parent/neighbor context, structure, subject/obligation correspondence, and candidate competition margin (`delta_margin`). Fall back to conservative / unresolved output when evidence is insufficient.
  4. F-02 and F-19 MUST be designed and verified jointly (mandatory 5-mode matrix: baseline, F-02 only, F-19 only, F-02+F-19, adversarial layouts including 370-layout sweep and 636 float-tie matrices) to eliminate cross-matching interference.
- **Independent Review Caveat & Policy (2026-12-01):**
  - Recorded Claude Code's disclosure that an earlier Claude session orchestrated H3a–H3a4; findings retain full technical value, while new implementations prefer a reviewer who did not write the code (`Codex implements -> Antigravity reviews (+ Claude as needed)`; `Antigravity implements -> external reviewer required, never self-approves Gate 6`). Design review prior to implementation is NOT code approval.
- **Early Security Hotfix Policy (2026-12-01):**
  - Approved splitting `F-15.2` (streaming `MAX_TEXT_CHARS` enforcement during PDF extraction) into an independent P0 security hotfix task & checkpoint (`SEC-F15.2`) ahead of M6, without polluting the H3a6 safety-net commit, benchmark baseline, or frozen pilot.

## 2026-12-01 — DEC-SAFE-20261201: Conservative Safety Net Policy (Approved Business Decision)
- **Decision ID:** `DEC-SAFE-20261201`
- **Traceability:** Claude Package #02 Review (`reviews/H3a6-R-claude.md` findings `H6-1`, `H6-2`), User Executive Directive 2026-12-01 §1–§4.
- **Core Principle:** `UNCERTAINTY MUST NOT SILENCE A SAFETY WARNING.`
- **Policy:**
  1. Reasonable false positives on `needs_review` warnings are explicitly accepted in order to minimize false negatives on edits that may alter contractual obligations, polarity, or quantities.
  2. When the semantic role of a negation token (`không`, `chưa`, `chẳng`, `chả`, `đừng`, `chớ`, `cấm`, `miễn`) is ambiguous and the system lacks positive structural proof excluding polarity risk, the safety net MUST emit a human-review warning (`UNEXPLAINED_NEGATION_CHANGE`) rather than suppressing it via fragile lexical n-gram whitelists/blacklists.
  3. **Semantic distinction preserved:** Safety-net warnings indicate *unexplained change / potential semantic risk requiring human review* — NEVER a confirmed legal conclusion. `change_guard` MUST NEVER raise `review_priority` or alter `semantic_signals`. `30 → 90 ngày` remains `HIGH` + `needs_review=True`; `needs_review == bool(warnings)`; `priority_rules_version == "b3-priority-v2"`.
  4. **Explicitly Authorized Test Updates (exact 6 quiet-compound tests only; zero other tests weakened):**
     - **Affected test file:** `tests/test_change_guard.py`
     - **Old tests (6 cases):**
       1. `test_review_quiet_cases_end_to_end["vận chuyển bằng đường hàng không" → "vận chuyển bằng đường biển"]`
       2. `test_review_quiet_cases_end_to_end["bàn giao không gian làm việc" → "bàn giao mặt bằng làm việc"]`
       3. `test_review_quiet_cases_end_to_end["bảo trì hệ thống điều hòa không khí" → "bảo trì hệ thống làm mát văn phòng"]`
       4. `test_review_quiet_cases_end_to_end["đóng gói chân không toàn bộ lô hàng" → "đóng gói tiêu chuẩn toàn bộ lô hàng"]`
       5. `test_h3a6_quiet_contextual_compounds_and_non_numeric_homonyms["gửi bằng hãng hàng không quốc gia" → "gửi bằng tàu biển quốc gia"]`
       6. `test_h3a6_quiet_contextual_compounds_and_non_numeric_homonyms["sử dụng túi chân không để bảo quản" → "sử dụng túi nhựa để bảo quản"]`
     - **Old expectation:** No guard warning (`UNEXPLAINED_NEGATION_CHANGE` absent; `needs_review=False`).
     - **New expectation:** `UNEXPLAINED_NEGATION_CHANGE` present in `warnings` and `review_reasons`, `needs_review=True`, with `review_priority` unchanged (`MEDIUM`) and `semantic_signals` unchanged.
     - **Business rationale:** Vietnamese lacks explicit word boundaries; local bigram/trigram exemptions for `hàng không`, `không gian`, `không khí`, `chân không` repeatedly silenced genuine obligation/polarity flips in commercial contracts (`bảo đảm trên đường hàng không bị hư hỏng → ... bị hư hỏng`, `ngành hàng không áp dụng chiết khấu → ... áp dụng chiết khấu`, `bên B không gian làm giả hồ sơ → bên B gian làm giả hồ sơ`). Removing ambiguous `không` exemptions costs one review flag ONLY when `"không"` itself (or its modal tail) is edited, while eliminating an entire class of silent polarity misses.
     - **Impact scope:** Paired modified rows whose word-diff opcodes directly touch a `"không"` token inside a nominal compound will now set `needs_review=True` (`UNEXPLAINED_NEGATION_CHANGE`) without changing `review_priority` or `semantic_signals`. Unchanged mentions of `"đường hàng không"` outside diff opcodes remain completely quiet.

## 2026-12-01 — DEC-SEC15-SPLIT-20261201: Split SEC-F15.2 into Narrow Hotfix (A) & Deep PDF DoS Hardening (B)
- **Decision ID:** `DEC-SEC15-SPLIT-20261201`
- **Traceability:** Claude Package #02 Design Re-Challenge (`reviews/M2-M9-rechallenge-claude.md` findings `SEC-1..SEC-4`), User Directive §6.
- **Policy:**
  - **`SEC-F15.2-A` (Early P0 Narrow Hotfix):** Streaming character counting (`\n\n` join accounting), `MAX_TEXT_CHARS` enforcement across `/documents/extract`, `/comparisons/pdf`, `/comparisons/structured/pdf`, verified `page.close()` resource release (replacing ineffective `flush_cache()`), strict `TextTooLongError` vs `InvalidPDFError` error propagation. Explicitly scoped as text-length & multi-page retention defense — does NOT claim to stop compressed stream inflation or vector-operator DoS.
  - **`SEC-F15.2-B` (Dedicated PDF Resource-Bomb & Process-Isolation Hardening):** Compressed stream inflation (`299 KiB → 602 MiB`), ToUnicode glyph expansion (`8k glyphs → 1.6M chars`), vector-operator CPU/RAM bombs (`3 KiB / 100k rects → 398 MiB / 51.7s`), OS-level worker memory cap (`RLIMIT_AS` / Windows Job Object), deadline-aware extraction, and cancellation behavior.

## 2026-12-01 — DEC-REVIEWER-H3a7-20261201: Independent Reviewer Realignment for H3a7
- **Decision ID:** `DEC-REVIEWER-H3a7-20261201`
- **Traceability:** Claude's independence disclosure (`reviews/H3a6-R-claude.md` §"Reviewer independence"), User Directive §14.
- **Policy:**
  - **Antigravity:** Master Orchestrator + H3a7 designer/implementer.
  - **OpenAI Codex:** Independent Gate 6 Reviewer for H3a7 (`prompts/CODEX-H3a7-REVIEW-PACKAGE.md` → `reviews/H3a7-R-codex.md`) because Codex did NOT implement H3a5, H3a6, or H3a7 and approaches the code artifact independently.
  - **Claude Code:** Mathematical Architect & Design Challenger for Revision 3 specifications (`prompts/CLAUDE-REVISION-3-DESIGN-PACKAGE.md` → `reviews/REV3-design-challenge-claude.md`).
  - Mode B (`MANUAL_HANDOFF`) and strict compliance remain permanently enforced.


## 2026-12-01 — DEC-INC-APPROVAL-20261201: Incremental Approval & Revision Snapshot Policy
- **Decision ID:** `DEC-INC-APPROVAL-20261201`
- **Traceability:** Claude Revision 3 Design Review (`reviews/REV3-design-challenge-claude.md`), User Executive Directive 2026-12-01 §1, §4, §9, §12.
- **Policy:**
  1. Milestone designs are approved and locked incrementally by revision and exact SHA-256 content hash; approved specs are NEVER re-reviewed in full unless a downstream shared-contract change alters their assumptions, contracts, or dependencies.
  2. **Locked APPROVED Revision 3 Designs (snapshot archived in `.orchestration/specs/snapshots/rev3/`):**
     - `SEC-F15.2-A`: `specs/SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`) — APPROVED (with test threshold note `N-A1`: unpadded fixture retained `< 1 MiB` at 25 pages).
     - `M6`: `specs/M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`) — APPROVED (`0/100,000` Counter mismatches verified).
     - `M9`: `specs/M9-Phase7-hardening-spec.md` (`e7f55118386e`) — APPROVED (consumes `RoutingMetadata` defined by M5/SHARED).
     - `TRACEABILITY-MATRIX`: `specs/TRACEABILITY-MATRIX.md` (`821945275506`) — APPROVED (with note `N-T-1` for spec-only status).
  3. Design approval is NOT implementation approval; Gate 6 code review remains mandatory per milestone, and no milestone may execute past an unsatisfied dependency.
  4. **No Specification Data Loss:** Historical snapshots (`rev1`, `rev2`, `rev3`, and future `rev4+`) are preserved permanently in `.orchestration/specs/snapshots/<rev>/` with `MANIFEST.json` (`revision_id`, exact SHA-256 hashes, `previous_revision`, `approval_status`). Every specification MUST be strictly self-contained (zero dangling `"same as Revision 2"` references).

## 2026-12-01 — DEC-RISK-PRESERVATION-20261201: Global Safety Invariant — Heuristic Risk Preservation (Invariant S8)
- **Decision ID:** `DEC-RISK-PRESERVATION-20261201`
- **Traceability:** Claude Revision 3 Design Review (`reviews/REV3-design-challenge-claude.md` findings `M3-2`, `M7-1`, `R3-M8-1`, `R3-X2`), User Executive Directive 2026-12-01 §3.
- **Core Principle:** `NO HEURISTIC ALIGNMENT OR RELATIONSHIP WITHOUT VERIFIED CONFIRMING EVIDENCE MAY LOWER REVIEW PRIORITY OR REMOVE REVIEW BELOW UNPAIRED BASELINE EVALUATION.`
- **Scope:** Applies uniformly across all heuristic / approximate / structural recovery mechanisms:
  - F-02 recovery (`M3`)
  - Clause & paragraph alignment (`M3`, `M5`)
  - Split, merge, many-to-many restructure, and cross-type relationships (`M7`)
  - Table row matching, table cell matching, and in-article grid span exclusion (`M8`)
  - Approximate diff fallback (`M9`) and heuristic routing (`M5`)
- **Formal Rule & Separation of Concepts:**
  - Separate cleanly:
    1. **Baseline risk (`baseline_priority`):** `max(classify(DELETED u_i), classify(ADDED v_j))` evaluated independently under the active `review_priority` contract over every involved old/new node, row, or cell.
    2. **Alignment confidence (`alignment_confidence` / match evidence):** Quantifies correspondence certainty, NEVER overrides material business risk by itself.
    3. **Confirmed semantic risk (`confirmed_priority`):** Risk established by direct entity/semantic/table-cell deltas on the paired content.
    4. **Uncertainty (`evidence_basis` / `limitations`):** Explicit record of whether downgrade/reclassification was supported by strong confirming evidence or withheld due to heuristic uncertainty.
    5. **Review warning (`warnings` / `needs_review`):** Mandatory human-review signal whenever heuristic pairing, structural split/merge, incomplete budget, or approximation occurs.
  - **Monotonicity Invariant (S8):**
    - For any heuristic match/relation lacking strong confirming evidence (e.g., F-02 recovery pairs with `lex < tau_orphan`, Stage 3 heuristic 1:1/N:M relations, refused/unpaired/over-budget tables, approximate diffs):
      `effective_priority >= baseline_priority` AND `needs_review == True` (with explicit diagnostic warning such as `AMBIGUOUS_CLAUSE_ALIGNMENT`, `SPLIT_RESTRUCTURE_REVIEW`, `TABLE_REQUIRES_MANUAL_REVIEW`, or `DIFF_SEGMENT_APPROXIMATED`).
    - NOT an unconditional severity inflation mechanism: when strong confirming evidence exists under an explicit approved rule (e.g., exact positional 1-to-1 verbatim counterpart match in a split with zero net entity/polarity/scope delta, or fully-assessed `table_status == "COMPLETE"` grid where every cell is evaluated and its max cell priority propagates to the owning row), the evidence rationale MUST be persisted and `needs_review` preserved wherever structural/scope ambiguity remains.

## 2026-12-01 — DEC-DELTA-REVIEW-20261201: Focused Delta Review Convergence Policy
- **Decision ID:** `DEC-DELTA-REVIEW-20261201`
- **Traceability:** User Executive Directive 2026-12-01 §14.
- **Policy:**
  1. All subsequent code and specification reviews operate as **focused delta reviews** scoped strictly by: Finding ID, previously approved contract, changed code/spec delta, affected invariants, and newly reproduced regressions.
  2. Never reopen CLOSED findings without newly reproduced regression evidence; never re-review locked APPROVED specs untouched by shared-contract changes; record non-blocking improvements in backlog without blocking milestone acceptance.
  3. Every review approval binds to exact artifact SHA-256 hashes; no agent may self-approve code it wrote.

## 2026-12-01 — DEC-HANDOFF-NO-POLL-20261201: Mode B Handoff Loop Prevention & Single-Notification Policy
- **Decision ID:** `DEC-HANDOFF-NO-POLL-20261201`
- **Traceability:** User Directive 2026-12-01 (`RESUME MASTER GOAL — HANDOFF LOOP CORRECTION`).
- **Mandatory Parameters (Permanent across all AEDD Phases 1–7):**
  - `AUTO_POLL_HANDOFF = false`
  - `REPEAT_CONFIRMATION_MENU = false`
  - `MAX_HANDOFF_NOTIFICATION = 1`
  - `REQUIRE_ROUTINE_CONFIRMATION = false`
  - `AUTO_CONTINUE_ON_VALID_REVIEW = true`
  - `PRESERVE_QUALITY_GATES = true`
- **Protocol on `EXTERNAL_HANDOFF_REQUIRED`:**
  1. Persist complete checkpoint (`handoff.md`, `task-board.json`, `quality-gates.json`, `decisions.md`).
  2. Emit Task Package path(s) and expected output path(s) **exactly once** (`MAX_HANDOFF_NOTIFICATION = 1`).
  3. Execute any remaining genuinely independent local tasks without mutating frozen artifacts under review.
  4. Once no independent local tasks remain, pause safely without polling, without repeating confirmation menus, and without repeatedly scanning the filesystem.
  5. Never treat a UI option click (including `(Recommended)`) as proof a review completed — accept ONLY real review files on disk containing valid verdicts, evidence, and matching SHA-256 artifact hashes.
  6. Upon user `RESUME`, check `.orchestration/reviews/` once: if EITHER expected review artifact exists and is valid, process it immediately and advance all newly unblocked tasks (never wait for both when one already unblocks work).
  7. Preserve all non-negotiable gates: never bypass Gate 6, never self-approve implementation, never mutate frozen review artifacts, never spawn unverified external CLIs automatically, never push remote.

## 2026-12-01 — Gate 6 Approvals (H3a8, SEC-F15.2-A) & Locked Revision 4 Design Approvals (`DEC-INC-APPROVAL-20261201`)
- **Independent Gate 6 Code Approvals (`reviews/H3a8-SEC15A-R-codex.md`, OpenAI Codex):**
  - **`H3a8` (`VERDICT_H3A8: APPROVED`):** Committed as `2239b82` on `aedd/integration` and fast-forwarded into `phase-a-hardening` (`rollback-pre-h3a8` tag at `4cb6259`; `H7-B1`, `H7-B2`, `H7-B3`, `H7-N1` CLOSED; optional non-blocking label suggestion `O-H8-1` logged to backlog).
  - **`SEC-F15.2-A` (`VERDICT_SEC15A: APPROVED`):** Committed separately as `c78da2c` on `aedd/sec-f15-2a`, cherry-picked cleanly onto `aedd/integration` as `07d9d2d` (pending combined `H3a8 + SEC-F15.2-A` regression when `FreeGB >= 8 GB` before fast-forwarding into `phase-a-hardening`).
- **Newly Locked APPROVED Revision 4 Designs (`reviews/REV4-delta-challenge-claude.md`, Claude Code, snapshot `snapshots/rev4/`):**
  - `SEC-F15.2-B`: `specs/SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`) — **APPROVED & LOCKED** with 3 mandatory implementation conditions (`I-SB-1` map `PdfminerException(__cause__=MemoryError)` to `PDFResourceLimitError` / don't rely on `peak >= limit` Windows Job Object heuristic; `I-SB-2` shared counter object across `subinterp()`; `I-SB-3` calibrate operator ceiling + preflight deadline raises timeout 504).
  - `SHARED-DATA-MODEL`: `specs/SHARED-DATA-MODEL.md` (`7e3308682434`) — **APPROVED & LOCKED** (implementation notes `N4-1` apply SHARED S8 `>= HIGH` on M9 approx diffs, `N4-2` `parent_status=None` on `cross_type_match`, `N4-3` wording aligns with `R4-M7-1`).
  - `M2`: `specs/M2-P2a-spec.md` (`e25406e79bf5`) — **APPROVED & LOCKED** (note `N4-2`).
  - `M4`: `specs/M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`) — **APPROVED & LOCKED** (note `N4-4` capture word x-coords for `PDF_GEOMETRY`).
  - `M5`: `specs/M5-Phase3-router-spec.md` (`43bd509c3bbd`) — **APPROVED & LOCKED** (note `N4-5` delete condition (b) or keep conservative warning behavior documented).
- **Previously Locked Rev 3 Designs Remaining APPROVED & LOCKED (9/13 total locked):**
  - `SEC-F15.2-A` (`c55d2bb3ed8b`), `M6` (`2024aecc737c`), `M9` (`e7f55118386e`), `TRACEABILITY-MATRIX` (`821945275506`).
- **Remaining Micro-Delta Specs for Revision 5 (4 files only):** `M3` (`R4-M3-1`), `M7` (`R4-M7-1`, `R4-M7-2`), `M8` (`R4-M8-1..4`), `ALGORITHM-RESEARCH` (`R4-A-1`).

## 2026-12-01 — DEC-M2-LABEL-SPAN-20261201: `LabelChange` Span Field Names (`old_span` / `new_span`)
- **Decision ID:** `DEC-M2-LABEL-SPAN-20261201`
- **Traceability:** Committed AEDD harness (`experiments/aedd/harness.py:112-115`), harness unit test (`tests/test_aedd_harness.py:224`), Master Goal §10 (`label_change.old_span` / `label_change.new_span`), vs `specs/SHARED-DATA-MODEL.md` (locked Rev 4 `7e3308682434`, which wrote `old_number_span`/`new_number_span`).
- **Policy:** `LabelChange` emits `old_span` and `new_span` (plus `old_label`, `new_label`, `kind`, `old_number_text`, `new_number_text`) so the committed harness `4cb6259` scores `LABEL` typed/coverage metrics with zero harness modification. Locked `SHARED-DATA-MODEL.md` (`7e3308682434`) is kept byte-identical; this decision governs the authoritative wire field names for M2+ implementations and Gate 6 reviews.

## 2026-12-01 — Locked Revision 5 Design Approvals (`M3`, `M7` + Mandatory `I-M7-1`) — `11/13` Specs Now Locked
- **Traceability:** Claude Revision 5 Micro-Delta Design Review (`reviews/REV5-micro-delta-claude.md`).
- **Newly Locked APPROVED Revision 5 Designs (snapshot `snapshots/rev5/` & `snapshots/rev6/`):**
  - **`M3` (`specs/M3-alignment-correctness-spec.md`, `8308f7398724`):** **APPROVED & LOCKED** (note `N5-1`: §5 S8 test constructs repeated-wording filler clauses and explicitly asserts gate admission; propagated into `prompts/M3-alignment-correctness.md`).
  - **`M7` (`specs/M7-Phase5-relationship-recovery-spec.md`, `cc72d4ecb1ff`):** **APPROVED & LOCKED** with **mandatory implementation condition `I-M7-1`** (apply §3 step 3 entity reclassification on member rows ONLY when every step 5 condition holds for the relation; otherwise member rows keep their own `entity_deltas`, `review_priority`, and `warnings` never lower than before recovery; required test: moved money sentence + exception-edited part 1 keeps BOTH member rows `CRITICAL`; copied verbatim into `prompts/P5-recovery.md` along with notes `N5-2` explicit closed sentence-punctuation set and `N5-3` keep `pairing_status` enum unchanged).
- **All 11/13 Locked APPROVED Specs (byte-identical, DO NOT re-review):**
  - Rev 3 (4): `SEC-F15.2-A` (`c55d2bb3ed8b`), `M6` (`2024aecc737c`), `M9` (`e7f55118386e`), `TRACEABILITY-MATRIX` (`821945275506`).
  - Rev 4 (5): `SEC-F15.2-B` (`e7c052d74c80`, `I-SB-1..3`), `SHARED-DATA-MODEL` (`7e3308682434`), `M2` (`e25406e79bf5`), `M4` (`d1e8d4406abb`), `M5` (`43bd509c3bbd`).
  - Rev 5 (2): `M3` (`8308f7398724`), `M7` (`cc72d4ecb1ff`, `I-M7-1`).
- **Remaining 2 Micro-Delta Specs for Revision 6:** `M8` (`0b4b4576a13b`, resolving `R5-M8-1` & `R4-M8-4`) and `ALGORITHM-RESEARCH` (`cb9fb190d5fd`, resolving `R4-A-1`).

## 2026-12-01 — FINAL DESIGN LOCK (`13/13 DESIGN_APPROVED_AND_LOCKED`, `reviews/REV6-micro-delta-claude.md`)
- **Traceability:** Claude Revision 6 Micro-Delta Design Review (`reviews/REV6-micro-delta-claude.md`, 98 lines, `AEDD-DONE`).
- **Newly Locked APPROVED Revision 6 Designs (final 2 of 13 — `14/14` snapshot hashes verified in `specs/snapshots/rev6/MANIFEST.json`):**
  - **`M8` (`specs/M8-Phase6-table-diff-spec.md`, `0b4b4576a13b`):** **APPROVED & LOCKED** with **mandatory implementation condition `I-M8-1`** (copied verbatim into `prompts/P6-tables.md` BEFORE activating lock: Part 1 — apply §2.3(e) whole-line floor to EVERY matched line pair whose text differs regardless of `TableRowDiff.status`, incl. deleted currency column Case E → `CRITICAL`; Part 2 — catch per-cell/per-line B3 limits [64 entities / 256 pair candidates] inside `table_diff` as unassessed `INCOMPLETE_BUDGET` + §3.1 `CRITICAL` floor without HTTP error or blanking non-table `30 → 90 ngày` clauses), plus notes `N6-1..6`.
  - **`ALGORITHM-RESEARCH` (`specs/ALGORITHM-RESEARCH.md`, `cb9fb190d5fd`):** **APPROVED & LOCKED** (`11 × 17 = 187` numbered axes verified, `R4-A-1` CLOSED, note `N6-7`).
- **Complete Locked Design Set (`13/13 DESIGN_APPROVED_AND_LOCKED` — NO Revision 7; Implementation-First Execution):**
  1. `SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`, Rev 3) — **LOCKED** (also Gate 6 code APPROVED!)
  2. `SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, Rev 4) — **LOCKED** (mandatory conditions **`I-SB-1`**, **`I-SB-2`**, **`I-SB-3`**)
  3. `SHARED-DATA-MODEL.md` (`7e3308682434`, Rev 4 + `DEC-M2-LABEL-SPAN-20261201`) — **LOCKED**
  4. `M2-P2a-spec.md` (`e25406e79bf5`, Rev 4) — **LOCKED**
  5. `M3-alignment-correctness-spec.md` (`8308f7398724`, Rev 5) — **LOCKED**
  6. `M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`, Rev 4) — **LOCKED**
  7. `M5-Phase3-router-spec.md` (`43bd509c3bbd`, Rev 4) — **LOCKED**
  8. `M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`, Rev 3) — **LOCKED**
  9. `M7-Phase5-relationship-recovery-spec.md` (`cc72d4ecb1ff`, Rev 5) — **LOCKED** (mandatory condition **`I-M7-1`**)
  10. `M8-Phase6-table-diff-spec.md` (`0b4b4576a13b`, Rev 6) — **LOCKED** (mandatory condition **`I-M8-1`**)
  11. `M9-Phase7-hardening-spec.md` (`e7f55118386e`, Rev 3) — **LOCKED**
  12. `TRACEABILITY-MATRIX.md` (`821945275506`, Rev 3) — **LOCKED**
  13. `ALGORITHM-RESEARCH.md` (`cb9fb190d5fd`, Rev 6) — **LOCKED**
- **Mandatory Standing Governance:** Design approval is NOT implementation approval. All 5 mandatory implementation conditions (`I-SB-1`, `I-SB-2`, `I-SB-3`, `I-M7-1`, `I-M8-1`) are preserved verbatim in implementation prompts and enforced at Gate 6. Do NOT re-open locked specs unless a new counterexample, invariant violation, or implementation conflict arises.

## 2026-12-01 — Resume checkpoint: RAM gate retained; no new approvals
- On explicit user RESUME, REV6 expected report was absent. Eleven locked specifications matched their exact source and rev6 snapshot hashes. M8 and ALGORITHM-RESEARCH remain pending independent review; no approval was inferred.
- Free RAM observed at resume: 7.06 GiB < 8.0 GiB threshold. No heavy suite, PDF calibration, benchmark, or frontend build was started; no RAM/review polling or app killing. No gate was waived.
- Prepared clean detached worktree `C:/Users/Admin/contract-diff-combined-07d9d2d` at exact `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`; dirty SEC-B and M2 worktrees preserved. Demo remains `2239b82` until combined regression passes. No commit/merge/push.
- Lightweight isolated calibration-builder probe found 140 pages / 290454 logical text characters, exceeding MAX_PDF_PAGES=100 and below near-500k target. Calibration JSON is absent. The script also lacks the claimed second structured run under configured cap. These are unresolved calibration prerequisites, not completed evidence; production limits/specs were not changed.
- Corrected two transcription errors in the DRAFT SEC15B/M2 review hash table (entity_delta.py and test_structured_jobs.py); all 8 SEC-B and 22 M2 table entries now match current source bytes. DRAFT/HOLD is retained until required heavy evidence passes.
- Evidence and ordered remaining work: `runs/resume-20261201T153127Z.json`. Existing targeted verification remains historical reported evidence, not a substitute for pending full regression/calibration.

## 2026-12-02 — DEC-STAGING-NONBLOCKING-20261202: Isolated Non-Blocking Staging of M3–M9 Pending Gate 6 Review
- **Decision ID:** `DEC-STAGING-NONBLOCKING-20261202`
- **Traceability:** User Unattended Autonomous Execution Directive 2026-12-02 §4, §7, §8, §11; Standing Governance Policy (`MODE_B = MANUAL_HANDOFF`); `compliance-mode-assessment.md`.
- **Context:** `SEC-F15.2-B` (`C:\Users\Admin\contract-diff-aedd`, `aedd/sec-f15-2b`) and `M2` (`C:\Users\Admin\contract-diff-m2`, `aedd/m2-p2a`) passed all local heavy verification and remain frozen awaiting OpenAI Codex Independent Gate 6 Review (`reviews/SEC15B-M2-R-codex.md`). Because commercial developer API keys (`OPENAI_API_KEY`, `CODEX_API_KEY`, `ANTHROPIC_API_KEY`) are not configured, `MODE_B = MANUAL_HANDOFF` remains strictly enforced (zero unauthorized external CLI automation). All 13/13 design specifications (`M3`–`M9`, `SHARED-DATA-MODEL`, `ALGORITHM-RESEARCH`, `TRACEABILITY-MATRIX`) are `DESIGN_APPROVED_AND_LOCKED` (`specs/snapshots/rev6/MANIFEST.json`).
- **Policy:**
  1. Keep `C:\Users\Admin\contract-diff-aedd` (all 8 `SEC-F15.2-B` files + calibration/harness runs), `C:\Users\Admin\contract-diff-m2` (all 22 `M2` files + harness run), `aedd/integration` (`07d9d2d`), `C:\Users\Admin\contract-diff` (`phase-a-hardening`, `07d9d2d`), frozen pilot `output/`, and all 13 locked specifications **100% untouched and byte-identical**.
  2. Create a dedicated isolated sparse staging worktree `C:\Users\Admin\contract-diff-staging` (`aedd/staging-m3-m9`, excluding `/output/`) with `SEC-F15.2-B` (`29003cc`) and `M2` (`7dfa69d`) staged solely as unapproved base snapshots (`code_gate6_approved: false`).
  3. Implement and fully verify **`M3` → `M4` → `M5` → `M6` → `M7` → `M8` → `M9`** strictly sequentially in canonical DAG order as atomic per-milestone staging commits on `aedd/staging-m3-m9`, preserving all 5 mandatory implementation conditions (`I-SB-1`, `I-SB-2`, `I-SB-3`, `I-M7-1`, `I-M8-1`), formal invariants `S1`–`S8`, full pytest, frontend builds, `14/14` Phase A compat, `27/27` AEDD harness, benchmarks, and security verification.
  4. **Never** mark any staged milestone `APPROVED` or `COMPLETED`, **never** merge or cherry-pick onto `aedd/integration` or `phase-a-hardening` prior to independent Gate 6 approval, and **never** push remote. Prepare complete SHA-256-bound Gate 6 review packages and `.orchestration/runs/OVERNIGHT-EXECUTION-REPORT.md` for immediate external review and frictionless integration upon user return.

## 2026-12-02 — DEC-M3-F19-SUPERMODULAR-20261202: Karamata-Supermodular Recovery Score Fix for Joint F-02 + F-19
- **Decision ID:** `DEC-M3-F19-SUPERMODULAR-20261202`
- **Traceability:** Runtime counterexample discovered on `audit_p02.py:63-66` (`F-19 crossed`) against locked `M3-alignment-correctness-spec.md` Rev 5 §1.1 (`8308f7398724`, kept byte-identical).
- **Counterexample:** On 3-clause shifted duplicates (`lex = 0.67615 >= 0.60`), `max(lex, s_local)` is strictly **convex** in `position_similarity`: uncrossed `(1→0)+(2→1)` gives `0.67615 + 0.67615 = 1.35230`, whereas crossed `(1→1)+(2→0)` gives `0.71933 + 0.67615 = 1.39548 > 1.35230`, forcing a false crossed `MOVED_AND_MODIFIED` match whenever `0.5 < lex < 1.0`.
- **Mathematical Fix (Preserving Locked Spec File Byte-Identical):**
  - For same-parent `(u, v)` in `MatchingLevel.recover()`:
    - When `lex >= tau_orphan (0.60)`: use position-free `s = score_orphan` (`= lex` for clauses), so identical duplicate blocks have equal primary weight and quantized $L_2^2$ guarantees zero crossings.
    - When `lex < tau_orphan (0.60)` and the §1.2 gate passes: use `s = min(s_local, tau_orphan)`. Because `min(c, a + b*p)` is **increasing and concave** in `p` and `position_similarity` is supermodular with `min(p_11, p_22) >= min(p_12, p_21)`, Karamata's inequality proves `f(p_11) + f(p_22) >= f(p_12) + f(p_21)` unconditionally, AND eliminates any downward score jump across `lex = tau_orphan`.
  - Preserves `audit_p02 F-02` (`0.4241`), `M3-1` (`0.59+0.59 vs 0.61`), `0.40+0.40 vs 0.70`, AND achieves `0/370` shifted-duplicate crossings and `0/636+` float-tie crossings (disclosed transparently for Gate 6 review).

## 2026-12-02 — DEC-M5-SENTENCE-FALLBACK-20261202: Wrap-Invariant Sentence Fallback for Single-Newline Swapped Paragraphs
- **Decision ID:** `DEC-M5-SENTENCE-FALLBACK-20261202`
- **Traceability:** `M5-Phase3-router-spec.md` Rev 4 §3 (`M5-2` wrap invariance) vs committed `experiments/aedd/cases.py:70-74` (`dev_moved_paragraph`, where the two swapped sentences are separated by a single `\n` without a blank line).
- **Policy:** `diff_router.detect_paragraph_moves()` uses M4's recorded `paragraph_boundaries` as the primary segmentation whenever both paired nodes have `paragraph_boundaries`. When `paragraph_boundaries` is empty, it falls back ONLY to M4's wrap-invariant `segment_sentences()` (which treats physical `\n` strictly as whitespace — NEVER splitting on raw physical line wraps!) on clause-free `ARTICLE`/`PARAGRAPH`/`PREAMBLE` nodes having `>= 2` complete sentences of length `>= 20` chars. Re-wrapping any single or multi-sentence paragraph produces bit-identical sentence order (`0` `PARAGRAPH_MOVE` relations), while `dev_moved_paragraph` emits the exact `PARAGRAPH_MOVE` relation passing all 8 `SDM-1` invariants.

## 2026-12-02 — DEC-M9-LEGACY-TESTS-20261202: Locked-Spec Updates to 3 Pre-M9 Legacy Tests (Zero Test Weakening)
- **Decision ID:** `DEC-M9-LEGACY-TESTS-20261202`
- **Traceability:** `M9-Phase7-hardening-spec.md` Locked Rev 3 (`e7f55118386e`) §1.2 (`F-16`, `M9-2`) and §3.1 (`F-09`); full M9 staging regression (`1,602/1,602` passed at `b7e892d`).
- **Context:** Full M9 regression caught 4 failures: 1 real algorithm defect in `app/engines/text_diff.py` (`test_repeated_phrase_deletion_keeps_valid_spans`, fixed in code via benign short-gap `SequenceMatcher` fast-path at `depth == 0`) and 3 pre-M9 baseline lock tests whose assertions directly tested the exact legacy behaviors that locked `M9-Phase7-hardening-spec.md` explicitly replaced:
  1. `tests/test_text_diff.py::test_unicode_normalization_forms_are_different_tokens` — previously locked non-NFC diffing (`# Baseline không chuẩn hóa NFC/NFD`); updated per locked `F-09` to assert `diff_words("Điều 1", "Điều 1") == []` AND exact raw-span preservation when NFC-normalized content differs.
  2. `tests/test_structured_jobs.py::test_local_diff_limit_precedes_matcher` — preserved `AlignmentBudget(max_diff_total=1)` raising `AlignmentBudgetError("diff_total")` untouched; updated the second assertion (`MAX_DIFF_PAIR_WORK = 1`) per locked `M9-2` (*"Remove the pre-diff `product > config.MAX_DIFF_PAIR_WORK` rejection (`compact_alignment.py:101-104`)"*) to verify actual-step `diff_total` accounting no longer blocks small-edit clauses.
  3. `tests/test_process_isolation.py::test_pathological_text_diff_times_out` — previously relied on `difflib.SequenceMatcher`'s cubic `F-16` hang on `"a x " * 120_000` to trigger HTTP 504; updated to verify BOTH that `PATHOLOGICAL_OLD/NEW` now completes cleanly in `< TIMEOUT + GRACE` with HTTP 200 and `diff_approximated == True`, AND that real worker stalls on `/api/v1/comparisons/text` (`stalled_startup(TIMEOUT + 1)`) still enforce HTTP 504 `PROCESSING_TIMEOUT`.
- **Governance:** Transparently disclosed in `prompts/CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md` §3 for independent Gate 6 audit.

## 2026-12-02 — DEC-R2-DELTA-FIXES-20261202: R1 Independent Review Ingestion & Focused R2 Delta Convergence
- **Decision ID:** `DEC-R2-DELTA-FIXES-20261202`
- **Traceability:** External Gate 6 R1 reports `reviews/SEC15B-M2-R-codex.md` (OpenAI Codex, `33/33` hashes MATCH) and `reviews/M3-M9-STAGING-R-independent.md` (Claude Code, `51/51` hashes MATCH); `DEC-DELTA-REVIEW-20261201`.
- **Verified R1 Standing Approvals:** Claude Code independently **APPROVED `M3`, `M5`, `M6`, `M7`, and `M8`** on first pass (conditional on prerequisite `SEC-F15.2-B` & `M2` approval and zero non-delta edits to approved files).
- **Architectural & Implementation Decisions for the 7 Blocking R1 Findings:**
  1. **`SEC-B1` (Fail-Closed OS Containment):** Windows Job Object creation and assignment failures MUST fail closed (`RuntimeError` → `WorkerCrashedError` → HTTP `500`) before `process.start()` / `READY` handshake; POSIX `RLIMIT_AS` failures MUST return `("failed", None)` before opening `job_path`. Never fall back to uncapped worker execution.
  2. **`SEC-B2` (Throughput & Operator-Bomb Pre-Scan Without Raising Production Limits):** Kept `30.0s / 768 MiB / 100p / 500k` 100% unmodified; added conservative C-level `_fast_prescan_stream_ops()` (deferring to exact `PDFContentParser` on nested `(` or inline image `BI`) and bit-exact `_extract_page_fast()` directly from pdfminer `LTChar`/`LTImage` (auto-falling back on monkeypatched `Page.extract_text`/`extract_text_lines`/`extract_words`). Live unmodified `2 × 94p` (`497,908` chars each) structured PDF now succeeds **HTTP `200` in `21.425s < 30.0s`**, and all operator bombs reject in `< 2.0s` (`0.156–0.255s`).
  3. **`M2-B1` & M3 `F-03C` Harmony:** Consolidated `is_polarity_safe_format_only()`, `BENIGN_FORMAT_PUNCT`, and `CHANGE_GUARD_WARNING_CODES` in `app/engines/similarity.py`, called verbatim by both producer (`compact_alignment.py`) and `b3-v2` validator (`app/schemas/alignment.py:_validate_v2_truth_table`). In staging (`M3`+), preserves M3 `F-03C` bounded (`<= 32` chars) unambiguous `money_spelled_raw` coverage immediately after `char_end` so `M3` tests and `M2-B1` anti-forgery validation agree 100%.
  4. **`M2-B2` (Equal-`kappa` Label-Format Visibility Without Violating `label_change == None`):** Added `rowHasVisibleChange()` (`category !== 'UNCHANGED' || change_types.length > 0`) and `oppositeNode` projection on `node.number_span` so `Điều 2 → ĐIỀU 2` renders in UI summary, DiffPane, and HTML report with `format` mark while keeping `label_change == null`.
  5. **`M2-B3` (`SDM-1` Inv 4 Empty-Cell Guard):** Enforced `cell_ref` lookup in `node.table_grids` (`TableGridCell.span`), permitting zero-width `TABLE_CELL_CHANGE` spans strictly on validated empty cells.
  6. **`F-M4-1` (`O((W+L) log(W+L))` Sweep-Line Min-Heap `page_line_words`):** Chosen over simple prefix-max `bisect_right` because a min-heap of active boxes `(end_y, center_y, line_idx)` pops dead intervals immediately and is immune even to adversarial full-page tall overlapping boxes while preserving bit-exact smallest-`idx` tie-breaking (`2,500`-line `8.69s → 0.0476s`, `2 × 2,400`-line HTTP `200` in `7.963s`).
  7. **`F-M9-1` (`M8×M9` Seam):** Routed `table_diff.py:_diff_chunk_shifted()` through `diff_words_with_anchors_and_meta()` charging actual `steps_used` (removing residual `product > MAX_DIFF_PAIR_WORK` gate) and forwarding `diff_max_gap_steps` from `compact_alignment.py` without touching any other M8 or M3/M5/M6/M7 code (`approved_m3_m5_m6_m7_m8_core_untouched = true`).
- **Governance:** Zero self-approval. Two SHA-256-bound focused delta packages prepared (`prompts/CODEX-SEC15B-M2-DELTA-REVIEW-PACKAGE.md` and `prompts/CLAUDE-M4-M9-DELTA-REVIEW-PACKAGE.md`); `aedd/integration` and demo `phase-a-hardening` remain strictly frozen at `07d9d2d` until both R2 delta reviews approve.


## 2026-12-02 — DEC-R3-MICRO-DELTA-20261202: M2 Integration (`5c4f88b`), M9 Standing Approval & R3 Micro-Delta Fixes (`SEC-B2` Exact Lexer, `F-M4-2`/`F-M4-3` Segment Tree)
- **Decision ID:** `DEC-R3-MICRO-DELTA-20261202`
- **Traceability:** External Gate 6 R2 reports `reviews/SEC15B-M2-R2-codex.md` (OpenAI Codex, `35/35` hashes MATCH: **`VERDICT_M2: APPROVED`**, `SEC-B1 CLOSED`, only `SEC-B2 OPEN`) and `reviews/M4-M9-R2-claude.md` (Claude Code, `18/18` + `4/4` hashes MATCH: **`VERDICT_M9: APPROVED`**, `M3/M5/M6/M7/M8` standing, only `F-M4-2` + `F-M4-3 OPEN`); `DEC-DELTA-REVIEW-20261201`.
- **Approved Integration Executed (`M2`):** Committed exact Codex-approved 23 files of `M2` (`P2.a`, `aedd/m2-p2a`) as `5c4f88b90844f1c694f3ea5a88a786df366486f7` (zero AI attribution) and fast-forwarded `aedd/integration` to `5c4f88b90844f1c694f3ea5a88a786df366486f7`. Demo `C:\Users\Admin\contract-diff` (`phase-a-hardening`) remains strictly untouched at `07d9d2d` until all 10 milestones pass Gate 6 and full combined verification.
- **Technical Decisions for the Final 2 R3 Micro-Delta Findings:**
  1. **`SEC-B2` (Exact Contiguous Lexer + Delimiter Stack Matching `pdfminer.psparser`):** Replaced `_FAST_OP_SCAN_RE` with `_FAST_OP_TOKEN_RE` (`re.DOTALL`) matching `PSBaseParser`/`PSStackParser` verbatim (`rb"/[^/%\[\]()<>{}\s]*"` for PDF Names across all punctuation & `#XX` hex escapes, explicit delimiter stack `<<`→`>>`, `[`→`]`, `{`→`}` because scalar depth diverged on mismatched closing delimiters like `{ ... >>`, multi-stream trailing-whitespace guard to defer stream-boundary token gluing cleanly, inline-image `BI`/`ID`/`EI` + catch-all `rb"(.)"` defer). Achieved **`0/15,000` random 1- & 2-stream differential mismatches** (`10,006` non-deferred) and **`0/1,536` (`256 × 6`) byte-position mismatches** vs `PDFContentParser`. Also inlined `_build_near_limit_contract_pdf()` directly into `tests/test_pdf_dos_hardening.py` so the near-500k test runs unconditionally (`0 skipped`) in every worktree (closing Claude R2 §6 `N-1`).
  2. **`F-M4-2` & `F-M4-3` (Strict Worst-Case `O((W+L) log(W+L))` Presence Segment Tree + `(x0, orig_word_idx)` Tie Order):** Replaced the linear `for ay, aidx in active` scan in `page_line_words` with an iterative array presence segment tree over compressed distinct finite `center_y` values + per-center lazy-deleted `line_idx` min-heaps + `end_y` min-heap + finite-float guard, querying strictly 1 active predecessor and 1 active successor center per word in `O(log L)`, and sorting each line's words by `(x0, orig_word_idx)`. Achieved **`0/40,000` raw differential mismatches** vs `b7e892d` original `O(W·L)` oracle, overlapping tall-box doubling ratio **`2.129×`** (`0.1748s → 0.3721s`), and Claude's exact `2 × 3,200`-line tall-glyph PDF **HTTP `200` in `10.361s`** (down from `30.3s 504`, 41% faster than base `07d9d2d`'s `17.5s`).
- **RAM-Gate Honesty & Governance:** Host `AvailPhys` was `4.67–4.79 GiB < 8.0 GiB` (`MIN_AVAILABLE_RAM_GIB = 8`) during R3 verification; heavy full `1,515`/`1,611`-test suites were skipped under the RAM gate (disclosed transparently in both R3 micro-delta packages; targeted `114/114` & `128/128` suites + `14/14` compat + `27/27` harness + benchmarks passed). Zero self-approval: prepared `prompts/CODEX-SEC15B-R3-MICRO-DELTA-PACKAGE.md` and `prompts/CLAUDE-M4-R3-MICRO-DELTA-PACKAGE.md`.


## 2026-12-02 — DEC-FINAL-INTEGRATION-CFEE62A-20261202: All 10/10 Milestones Gate 6 Approved & Sequentially Integrated (`aedd/integration` @ `cfee62a`), RAM Gate Enforced Before Heavy Combined Verification
- **Decision ID:** `DEC-FINAL-INTEGRATION-CFEE62A-20261202`
- **Traceability:** External Gate 6 R3 approvals `reviews/SEC15B-R3-codex.md` (`VERDICT_SEC15B: APPROVED`, `11/11` hashes MATCH, `SEC-B2 CLOSED`) and `reviews/M4-R3-claude.md` (`VERDICT_M4: APPROVED`, `VERDICT_CROSS_MILESTONE_INTEGRATION: APPROVED`, `6/6` hashes MATCH, `160,000/160,000` differential parity `0` diffs, `F-M4-2`/`F-M4-3 CLOSED`, `M3`/`M5`/`M6`/`M7`/`M8`/`M9` standing).
- **Sequential Integration Executed:** Committed exact Codex-approved 8 files of `SEC-F15.2-B` on `aedd/sec-f15-2b` (`46e939b12a46cfc599c33c9fc46990ccf0f1771a`) and integrated `SEC-F15.2-B` (`979cc8c`) → `M3` (`8ca82b6`) → `M4` (`2950cd7`) → `M5` (`b9f90a4`) → `M6` (`ff7e4ea`) → `M7` (`269d055`) → `M8` (`7e824b3`) → `M9` (`cfee62a`) onto `aedd/integration` on top of approved `M2` (`5c4f88b`), zero AI attribution. Verified `0` bytes of diff vs independently-approved `fb440b7` across all `app/`, `tests/`, `README.md`, `experiments/`, and `output/` files, and passed static security + `14/14` locked spec + frozen pilot audit (`runs/security-audit-aedd-integration-cfee62a.json`).
- **Strict RAM-Gate Enforcement:** Host `AvailPhys` measured `7.45–7.897 GiB` (`7.588 GiB` at checkpoint), strictly below `MIN_AVAILABLE_RAM_GIB = 8.0`. Per Master Goal policy (`Không hạ RAM gate`) and BOTH Codex's and Claude's explicit pre-demo conditions (`>= 8 GiB`), heavy combined verification and demo fast-forward are held cleanly until host `AvailPhys >= 8.0 GiB`, leaving demo `phase-a-hardening` untouched at `07d9d2d`.
