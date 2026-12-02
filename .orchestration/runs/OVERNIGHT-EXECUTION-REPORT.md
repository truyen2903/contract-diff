# AEDD Overnight Unattended Execution Report

- **Generated:** `2026-12-02T03:03+07:00`
- **Orchestrator:** Antigravity (Autonomous Unattended Mode, `MODE_B = MANUAL_HANDOFF` strictly respected)
- **Final Session State:** `EXTERNAL_HANDOFF_REQUIRED` — **ALL 7 remaining implementation milestones (`M3`–`M9`) are fully implemented, regression-verified, benchmarked, security-audited, and atomically committed in isolated staging worktree `C:\Users\Admin\contract-diff-staging` (`aedd/staging-m3-m9` @ `b7e892d`), with ZERO remaining safe independent local tasks.** Execution paused cleanly per Master Goal §11 & §13 awaiting external independent Gate 6 code reviews (`SEC-F15.2-B`/`M2` and `M3`–`M9`).

---

## 1. Tasks Completed (Isolated Staging Worktree `aedd/staging-m3-m9`)
1. **Project State & Compliance Recovery:** Verified all 14/14 locked specs (`specs/snapshots/rev6/MANIFEST.json`), frozen `SEC-F15.2-B` (`10/10`) and `M2` (`23/23`) worktrees, integrated base `07d9d2d`, frozen pilot `output/`, and `MODE_B = MANUAL_HANDOFF` compliance lock (`DEC-STAGING-NONBLOCKING-20261202`).
2. **M3 (`M3-ALIGN`, commit `f1df8bb`):** Implemented single-pass `alpha_rec=0.25` F-02 recovery, boilerplate-stripped distinctive IDF, Karamata-supermodular F-19 quantized `L2^2` (`DEC-M3-F19-SUPERMODULAR-20261202`), S8 floor (`N5-1`), `F-22`, `F-03A/C`, `F-08` (`TP.`/`Q.`), `F-10`.
3. **M4 (`P1`, commit `416a333`):** Implemented `P1-NOSPACE`, 4-rule heading precedence + `has_inline_body`, NBSP/BOM `heading_span`, `line_index`-gap `paragraph_boundaries` (resolving `H6-7`), wrap-invariant `sentence_splitter.py`, span-only capped `table_grids` (`MAX_PARSE_TABLE_CELLS = 4,000`), `N4-4` word x-coords.
4. **M5 (`P3-ROUTER`, commit `7779a82`):** Implemented 5-class honest router taxonomy (`EXACT_FAST_PATH`, `CERTIFIED_SHORTCUT`, `FULL_STRUCTURED`, `HEURISTIC_ROUTE`, `BUDGET_LIMITED`), `N4-5`, and wrap-invariant `PARAGRAPH_MOVE` (`DEC-M5-SENTENCE-FALLBACK-20261202`).
5. **M6 (`P4-PRUNING`, commit `4dbd6c9`):** Implemented single-pass subtree vectorization (`500`-part exact Counter match), Equal-Key Hash Join + E1–E5 exact pruning + lazy `recover()`, `MAX_INDEX_POSTINGS = 2_000_000` (zero existing limits raised), exact Fenwick LIS (`20,000` perms), `F-21A` under `MAX_SCORE_WORK`, resolving `dev_over_budget` (`230/230`).
6. **M7 (`P5-RECOVERY`, commit `4cb7ae5`):** Implemented Stage 3 relationship recovery with unified IDF, bounded inverted-index 1:1/cross-type & local anchored split/merge/M:N (`k <= 4`), explicit `s_nbr = 0.0`, residue conflict `< 0.25`, closed `{.,;:}` (`N5-2`), unchanged `pairing_status` enum (`N5-3`), and **mandatory `I-M7-1`** member-row S8 floor.
7. **M8 (`P6-TABLES`, commit `7ded9f6`):** Implemented structure-aware table diff (`REFUSED_IRREGULAR`, 3-rule header, duplicate-safe 3-pass columns, ordinal+value key exclusion `M8-2`, Fenwick LIS `TABLE_ROW_MOVE`, **mandatory `I-M8-1` Parts 1 & 2**, `N6-1..6`, `R4-M8-3` whitespace-safe projection, frontend `table_diffs` UI & HTML export).
8. **M9 (`P7-HARDENING`, commit `b7e892d`):** Implemented fallback-safe `F-16` anchor-guided diff (Patience + benign `SequenceMatcher` fast-path + step-capped Myers SES + coarse fallback enforcing `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + `HIGH` [`N4-1`] + `PARTIAL`), complete `F-20` exact integer Hungarian symmetry (`1,000/1,000`), `F-09` raw-span NFC, `F-17` owner-marker temp sweep refusing Windows junctions/symlinks, `A-N7` combining-mark cap (`16`), `F-18` `safe_filename` (`N4-9`) on all 3 upload routes, `F-23.3` single parent-side validation, `F-13` `StructuralTree` parent map, `MAX_B3_HTML_BYTES = 4 MiB` + deferred `URL.revokeObjectURL`, `README.md` support matrix.
9. **Final Security Audit, Frozen Integrity Verification & Review Packages:** Produced `runs/security-audit-m9-staging.json`, `runs/m9-hardening-benchmarks.json`, `runs/b3v2-extended-dev-scoring-m9.json`, `runs/audit-p02-after-m9-staging.txt`, `runs/FINAL-EVIDENCE-REPORT-DRAFT.md`, and `prompts/CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md`.

---

## 2. Tests Executed & Pass/Fail Summary

| Milestone | Backend Pytest | Frontend (Vitest + tsc + oxlint + vite build) | Phase A Compat (`4cb6259`) | AEDD Harness (`--repeat 3`) | RAM Free (GiB) |
|---|---|---|---|---|---|
| Staging Base (`SEC-B + M2`) | `114/114` targeted sanity | — | — | — | `15.1` |
| `M3` (`f1df8bb`) | `1,549 passed, 0 failed` | — | `14/14` exact SHA-256 | `26/27 ok, 27/27 det` | `15.1` |
| `M4` (`416a333`) | `1,556 passed, 0 failed` | — | `14/14` exact SHA-256 | `26/27 ok, 27/27 det, 2/2 struct` | `15.0` |
| `M5` (`7779a82`) | `1,562 passed, 0 failed` | — | `14/14` exact SHA-256 | `26/27 ok, 27/27 det` | `15.0` |
| `M6` (`4dbd6c9`) | `1,570 passed, 0 failed` (`153.40s`) | — | `14/14` exact SHA-256 | **`27/27 ok, 27/27 det`** | `15.07 -> 15.07` |
| `M7` (`4cb7ae5`) | `1,584 passed, 0 failed` (`174.94s`) | — | `14/14` exact SHA-256 | `27/27 ok, 27/27 det` | `15.09 -> 14.88` |
| `M8` (`7ded9f6`) | `1,592 passed, 0 failed` (`156.69s`) | `37/37` Vitest + `tsc` + `oxlint` (0 warn) + `vite` | `14/14` exact SHA-256 | `27/27 ok, 27/27 det` | `15.02 -> 15.00` |
| **`M9` (`b7e892d`)** | **`1,602 passed, 0 failed` (`176.81s`)** | **`40/40` Vitest + `tsc` + `oxlint` (0 warn) + `vite` (`2.11s`)** | **`14/14` exact SHA-256** | **`27/27 ok, 27/27 det, 2/2 struct, 0% approx`** | **`14.96 -> 14.97`** |

- **Post-M9 `audit_p02.py` (`runs/audit-p02-after-m9-staging.txt`):** `exit 0`, all reproduced baseline P0.2 defects resolved.
- **Live Headless Chrome Responsive E2E (`runs/m9-responsive-e2e-chrome.json`):** Verified built staging frontend + live FastAPI backend across `390x844`, `768x1024`, `1024x768`, `1440x900` — **`0 px` horizontal overflow** on Overview, Form, and Results views across all 4 viewports, `0` uncaught `page_errors`, `0` failed API requests, HTML report export downloaded and verified (`Content-Security-Policy` + content intact), and blank PDF live upload verified (`summary_visible=true`, `export_visible=true`, `alert_count=1`).
- **Adversarial Invariant Probe Suite (`runs/adversarial-probes-m3-m9-staging.txt`):** **`23/23` probes PASSED (`0` failures)** covering `M6` zero raised limits vs `07d9d2d`, `M3` `F-03A`/`F-03C`/`F-10`, `M4` `paragraph_boundaries` & `4,000`-cell parse cap, `M5` wrap invariance, `M7` `I-M7-1` + `N5-2` + `N5-3`, `M8` `I-M8-1` Parts 1 & 2 + `REFUSED_IRREGULAR` + `R4-M8-1` + `N5-4` + `N6-2`, and `M9` `M9-1` + `N4-1` + `F-18`/`N4-9` + `A-N7` + `F-09` NFC/NFD interaction.
- **Security & Frozen Integrity (`runs/security-audit-m9-staging.json`):** `0` secrets, `0` XSS sinks, `0` dangerous Python primitives, `3/3` routes use `safe_filename()`, `14/14` locked specs, `10/10` `SEC-F15.2-B` files, `23/23` `M2` files, `07d9d2d` base, and `output/` git tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` (`372` files) verified **0 mismatches**.

---

## 3. Bugs Found & Fixed During Execution (Root-Cause Log)
1. **M3 F-19 convexity crossing on `audit_p02.py`:** `max(lex, s_local)` was convex in `position_similarity` (`1.39548 > 1.35230`). Fixed via Karamata-supermodular piecewise formula (`DEC-M3-F19-SUPERMODULAR-20261202`), achieving `0/370` & `0/636+` crossings.
2. **M6 monkeypatched `level.score` tests & `F-21A` posting-list explosion:** Added `_can_prune()` (`"score" not in self.__dict__`), strengthened E5 `top3` with `min(score_local, score_orphan)` + anchor awareness, and added `if len(cand_u) == num_right: break` + `key_u` memoization, cutting `F-21A` `index_postings` **139x** (`2,000,098 -> 14,400`) and `dev_over_budget` (`15,990 -> 5,631`).
3. **M7 `I-M7-1` cross-sentence fragment window & M:N empty `ARTICLE` container splits:** Fixed `_match_fragments_in_combined` (`-noise_words`, `is_sent_aligned`, stopword boundary expansion → `rho_ov = 0.0` exact char spans) and `_match_m2m_fragments_in_combined` filtering empty container headers.
4. **M8 `tokenize_with_spans` dict access & monkeypatch `corrupt(*args)` compatibility:** Fixed dict key access (`t["text"]`, `t["start"]`, `t["end"]`) and passed `row_table_info` only when non-empty.
5. **M9 `test_repeated_phrase_deletion_keeps_valid_spans` greedy prefix shift:** Greedy prefix/suffix trim shifted `"Bên A và Bên A và Bên B"` → `["A", "và", "Bên"]`. Added `depth == 0` benign `SequenceMatcher` fast-path (`la*lb <= 20_000`, `non_stop <= 32`, `max_any <= 64`), restoring exact `["Bên", "A", "và"]` while keeping large/repetitive inputs strictly bounded.
6. **M9 `StructuralTree.test.tsx` DOM leakage:** Added `afterEach(cleanup)` (`40/40` Vitest pass).
7. **M9 3 legacy tests superseded by locked `M9-Phase7-hardening-spec.md` (`e7f55118386e`):** Transparently updated `test_text_diff.py::test_unicode_normalization_forms_are_different_tokens` (`F-09`), `test_structured_jobs.py::test_local_diff_limit_precedes_matcher` (`M9-2` removing `MAX_DIFF_PAIR_WORK` pre-diff gate while keeping `diff_total` guard), and `test_process_isolation.py::test_pathological_text_diff_times_out` (`F-16` bounded HTTP 200 + `stalled_startup` HTTP 504 timeout coverage).

---

## 4. Key Benchmarks (`runs/m9-hardening-benchmarks.json` & `runs/after-m9-staging-verify.json`)
- **`dev_over_budget`:** `ALIGNMENT_BUDGET_EXCEEDED` → **`ok` (`0.649s`, `pairs: 52,900 -> 4,003`, `CONTENT 230/230`, 0 raised limits)**.
- **F-16 alternating tokens (median of 3 runs):** `200t = 0.0111s` (exact), `400t = 0.0469s` (exact), `800t = 0.1907s` (exact; **`23.1x` faster** than `4.401s` baseline), `1400t = 0.3091s` (`approximated=True` + `DIFF_SEGMENT_APPROXIMATED` + `HIGH` + `PARTIAL`).
- **Large single-edit documents (`0%` coarse fallback):** `3,000`-token structured clause = `0.2544s` (`COMPLETE`); `20,000`-token Phase A = `0.0390s` (`1` opcode).
- **Dev harness (`27/27`):** `ok 27/27`, `det 27/27`, `struct 2/2` (`1/2 -> 2/2`), `CONTENT 242/242` (`12/242 -> 242/242`), row-level `LABEL 4/6` (`0/6 -> 4/6`), plus exact `b3-v2` `PARAGRAPH_MOVE`/`ONE_TO_MANY_SPLIT`/`MANY_TO_ONE_MERGE`/`TABLE_ROW_MOVE` covering the remaining `4` `MOVE` and `2` `LABEL` cases (`runs/b3v2-extended-dev-scoring-m9.json`).

---

## 5. Commits Created (`aedd/staging-m3-m9` ONLY — Zero Remote Push)
- `29003cc` — `staging: base SEC-F15.2-B snapshot (unapproved, pending Gate 6)`
- `7dfa69d` — `staging: base M2 (P2.a) snapshot (unapproved, pending Gate 6)`
- `f1df8bb` — `staging(M3): implement single-pass F-02+F-19 alignment, S8 floor, and semantic fixes`
- `416a333` — `staging(M4): implement unified document IR, P1-NOSPACE, paragraph boundaries, and table grids`
- `7779a82` — `staging(M5): implement two-stage adaptive diff router and wrap-invariant PARAGRAPH_MOVE`
- `4dbd6c9` — `staging(M6): implement exact candidate pruning, single-pass subtree vectorization, and Fenwick LIS`
- `4cb7ae5` — `staging(M7): implement Stage 3 relationship recovery with strict verbatim Rule 5 and I-M7-1`
- `7ded9f6` — `staging(M8): implement structure-aware table diff, whitespace-safe projection, and I-M8-1`
- `b7e892d` — `staging(M9): implement fallback-safe F-16 diff, F-20 symmetry, and production hardening`

---

## 6. Integrated Milestones (Verified on `aedd/integration` & Demo `phase-a-hardening`)
- **Integrated & Gate 6 APPROVED:** `P0`, `H1-H2` (`f24137a`, `4cb6259`), `H3a8` (`2239b82`), `SEC-F15.2-A` (`07d9d2d`).
- **NOT Integrated (strictly gated on Mode B Gate 6 approval):** `SEC-F15.2-B`, `M2`, `M3`, `M4`, `M5`, `M6`, `M7`, `M8`, `M9`.

---

## 7. Pending Independent Reviews (Mode B Manual Handoff)
1. **Package 1 (`SEC-F15.2-B` & `M2` — Prerequisite):**
   - Prompt: `C:\Users\Admin\contract-diff-aedd\.orchestration\prompts\CODEX-SEC15B-M2-REVIEW-PACKAGE.md`
   - Expected Output: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R-codex.md`
2. **Package 2 (`M3`–`M9` Staged — Full End-to-End Implementation):**
   - Prompt: `C:\Users\Admin\contract-diff-aedd\.orchestration\prompts\CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md`
   - Expected Output: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M3-M9-STAGING-R-independent.md`

---

## 8. Blockers
- **Single Genuine External Blocker:** `MODE_B = MANUAL_HANDOFF` external independent Gate 6 code reviews (`SEC15B-M2-R-codex.md` and `M3-M9-STAGING-R-independent.md`). Local consumer-subscription CLIs cannot be spawned automatically under compliance policy, and Antigravity cannot self-approve its own code.
- **Minor Operational Note (non-blocking for staging):** `pip-audit` is not installed in `.venv` and online CVE advisory checks (`pip-audit` / `npm audit`) should be executed in CI with network access.

---

## 9. Remaining Tasks
1. External Mode B independent Gate 6 reviews for `SEC-F15.2-B`, `M2`, and `M3`–`M9`.
2. Fix any `CHANGES_REQUIRED` findings (if reported) and re-verify.
3. Sequential integration onto `aedd/integration` (`SEC-F15.2-B` → `M2` → `M3`–`M9`) once Gate 6 `APPROVED`.
4. Final combined post-integration regression, frontend production build, live HTTP/UI smoke test, fast-forward of `C:\Users\Admin\contract-diff` (`phase-a-hardening`, no remote push), cleanup of staging/feature worktrees, and promotion of `FINAL-EVIDENCE-REPORT-DRAFT.md` to final `FINAL-EVIDENCE-REPORT.md`.

---

## 10. Exact Next Action
1. Run OpenAI Codex against `C:\Users\Admin\contract-diff-aedd\.orchestration\prompts\CODEX-SEC15B-M2-REVIEW-PACKAGE.md` → write `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R-codex.md`.
2. Run OpenAI Codex / Claude Code against `C:\Users\Admin\contract-diff-aedd\.orchestration\prompts\CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md` → write `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M3-M9-STAGING-R-independent.md`.
3. Resume Antigravity to verify verdicts + hashes, resolve any findings, integrate all approved milestones sequentially onto `aedd/integration`, run final combined regression + smoke verification, and fast-forward demo `phase-a-hardening`.
