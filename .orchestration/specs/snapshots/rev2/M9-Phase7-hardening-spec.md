# Technical Specification — Milestone 9 (Phase 7): Integration, Security & Production Hardening

- **Phase:** AEDD Phase 7 (Final Integration, Security Hardening, UI/Export Polish, Documentation & Final Evidence Report)
  - *Note:* `F-16` (Anchor-Guided Local Diff) is module-isolated in `app/engines/text_diff.py` and may optionally be elevated right after `SEC-F15.2` without breaking the DAG (`SHARED-DATA-MODEL.md §5`).
- **Resolves:** `F-16` (critical/high cubic diff DoS), `F-09` (raw-span-preserving NFC diff), `F-17` (owner-marker temp sweep), `F-18` (Phase A filename sanitization), `F-20` (reversal-invariant entity pairing), `F-13` (`StructuralTree` parent-based collapse), `F-23.3` (single validation, zero redundant encoding), `A-N7` (combining-mark quadratic NFC cap), OS-level worker RAM cap (`M6-3`), `MAX_B3_HTML_BYTES` + `URL.revokeObjectURL` deferral, dependency & secret scans (Master §11), plus Claude Design Challenge findings `M9-1`, `M9-2`, `M9-3`, `M9-4`, `M9-5`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Security & Algorithmic Hardening Specifications

### 1.1 `F-16` — Anchor-Guided Local Diff with Step-Capped Myers & Coarse Fallback (Resolves `M9-1` CRITICAL)
- **Why naive `n*m` token-product cap is REJECTED (`M9-1`):** Claude proved `1,400×1,400 = 1.96M < 2M` alternating tokens (`a 0 a 1 ...` vs `a x0 a x1 ...`) takes **22.16s** in `difflib.SequenceMatcher`, while a legitimate 20,000-token single-edit document (`4e8` product) takes **0.2s** and would be wrongly rejected with HTTP 422!
- **Exact Algorithm (`app/engines/text_diff.py`, Master Prompt Phase 4 "Anchor-Guided Local Diff"):**
  1. **Step 1 — Common Prefix & Suffix Trim ($O(\min(n, m))$):** Strip equal leading and trailing tokens immediately (reduces 20,000-token single-edit docs to a 1-token gap in < 10 ms!).
  2. **Step 2 — Patience Unique-Token Anchor Splitting ($O(n + m + A \log A)$):**
     - Find all tokens occurring **exactly once** in remaining `old_keys` AND **exactly once** in remaining `new_keys`.
     - Run exact $O(A \log A)$ LIS on `(old_idx, new_idx)` to obtain strictly ordered unique anchors partitioning the diff into independent local gaps `(old_gap, new_gap)`.
  3. **Step 3 — Bounded Local Gap Diff (Strict Step Budget + Safe Coarse Fallback):**
     - For each gap `(ga, gb)` of sizes `(la, lb)`:
       - **Benign small gap (`la * lb <= 20_000` AND `max_token_freq(ga, gb) <= 16`):** Run `SequenceMatcher(None, ga, gb, autojunk=False)` (proven `< 5 ms`, preserves 100% byte-for-byte `14/14` Phase A compatibility!).
       - **Large or high-repetition gap (`la * lb > 20_000` OR `max_token_freq > 16`):** Run **bounded Myers $O((la + lb) D)$ SES** with explicit step counter `steps <= MAX_GAP_DIFF_STEPS (200_000)` and cumulative `total_steps <= MAX_TOTAL_DIFF_STEPS (2_000_000)` (also trim nested common prefix/suffix inside gap).
       - **Graceful coarse fallback:** If a gap's edit distance or step counter exceeds `MAX_GAP_DIFF_STEPS` (or `total_steps` hits `MAX_TOTAL_DIFF_STEPS`), emit a **single deterministic `replace` opcode** covering `(old_gap_span, new_gap_span)` (always valid under `validate_edits` and `MAX_CHANGE_OPCODES`!).
  4. **Reuse in M2/B3 (`M9-1`):** M2 zero-length anchors consume existing `diff_words` opcodes in one pass — NEVER running a second diff.
  5. **Guaranteed bounds:**
     - `200`, `400`, `800`, `1,400` alternating-token pairs complete in **< 0.5s** (down from 22.16s!).
     - 20,000-token valid contract with 1 edit completes in **< 0.2s** with HTTP 200 (never falsely rejected!).
     - Both Phase A (`/comparisons/text`, `/comparisons/pdf`) AND structured paths use the exact same bounded `diff_words`.

### 1.2 `F-09` — Raw-Span-Preserving NFC Diff (Resolves `M9-2` CRITICAL)
- **Never** overwrite input strings with NFC before computing spans (NFD `Điề` = 5 code points vs NFC = 3 shifts every downstream span!).
- In `tokenize_with_spans(text)`: record exact **raw** `(start, end)` Python code-point offsets into `text`, AND store a separate comparison key `norm = unicodedata.normalize("NFC", text[start:end])`.
- `diff_words` compares `norm` keys while emitting the **original raw `(start, end)` spans**!
- Invariant: `original_text[span["start"]:span["end"]]` ALWAYS slices the exact original token, even in mixed NFD/NFC documents, AND `14/14` Phase A compat remains 100% identical!

### 1.3 `F-17` — Owner-Marker Safe Temp Sweep (`app/core/worker.py`, Resolves `M9-3` HIGH)
- When `run_in_worker()` creates `temp_dir = tempfile.mkdtemp(prefix="contractdiff-")`:
  - Set mode `0700` on POSIX (`os.chmod(temp_dir, 0o700)`).
  - Immediately write marker `.contractdiff-worker.json` with `{"owner_pid": os.getpid(), "owner_start_time": process_start_time(), "worker_nonce": secrets.token_hex(8), "created_monotonic": ..., "created_epoch": time.time()}`.
- **Safe startup sweep (`sweep_stale_worker_dirs()`):**
  - Iterate entries in `tempfile.gettempdir()` starting with `"contractdiff-"`.
  - **Refuse symlinks & junctions:** Skip any entry where `os.path.islink(path)` or (on Windows) `os.stat(path, follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT`.
  - **Require valid marker:** Skip any directory lacking a valid JSON `.contractdiff-worker.json` (protects foreign dirs like `contractdiff-export`!).
  - **Liveness check:** Verify `owner_pid` is dead (or PID reused with different `owner_start_time`) AND age `> COMPARISON_TIMEOUT_SECONDS * 2` (protects live sibling API processes and active reapers!).
  - **Strict known-file deletion:** Remove ONLY known worker filenames (`0.pdf`, `1.pdf`, `job.pickle`, `.contractdiff-worker.json`) with `follow_symlinks=False`, then `os.rmdir(path)` (never blind recursive `rmtree`!).
  - On normal worker teardown in `release_worker()`, retry `rmtree` up to 3× (`0.05s`, `0.15s`, `0.3s`) on Windows transient file locks and log a structured warning (zero contract text!) if cleanup fails.

### 1.4 `F-20` — Strictly Reversal-Invariant Entity Pairing (`app/engines/entity_delta.py`, Resolves `M9-4` MEDIUM)
- Replace **both** greedy loops (`lines 82-92` exact-key AND `lines 96-117` changed-entity matching!) with deterministic **maximum-cardinality, minimum-distance 1D DP** using a **symmetric reversal-invariant tie-breaker**:
  - For any candidate pair `(old_i, new_j)` with positions `(p_i, q_j)`:
    - Primary: maximize matched count `cardinality`.
    - Secondary: minimize total position distance `sum |p_i - q_j|`.
    - Tertiary (reversal-invariant tie-breaker!): minimize sorted pair of `(min(p_i, q_j), max(p_i, q_j))` (and if equal, `(min(raw_i, raw_j), max(raw_i, raw_j))`)!
    - **Proof of reversal invariance:** Because `|p - q| == |q - p|` and `(min(p, q), max(p, q)) == (min(q, p), max(q, p))`, swapping `(old, new) ↔ (new, old)` yields the **exact mirrored matching** on 100% of inputs (including `a=[0,2], b=[1]`)!

### 1.5 Additional Hardening & Security Gates (`A-N7`, `F-18`, `F-13`, `F-23.3`, `M6-3`, `M9-5`)
1. **`A-N7` — Combining-Mark Run Cap (`app/extractors/layout_cleaner.py`, `app/engines/change_guard.py`, `app/core/jobs.py`):**
   - Reject or bound consecutive Unicode combining marks (`unicodedata.category(ch) in ("Mn", "Mc", "Me")`) exceeding `MAX_COMBINING_MARKS_PER_CHAR = 16` via linear $O(N)$ pre-check (`TextInputError` -> HTTP 422 `INVALID_TEXT_COMBINING_RUN`, or safe cap before NFC). Defeats `"a" + "\u0301\u0316"*40000` 13.9s NFC quadratic DoS!
2. **OS-Level Worker Memory Cap (`M6-3`, `M9-5`, `app/core/worker.py`):**
   - Configurable `MAX_WORKER_MEMORY_BYTES = 1024 * 1024 * 1024` (1 GiB).
   - POSIX: `resource.setrlimit(resource.RLIMIT_AS, ...)` inside `worker_main`.
   - Windows: attach spawned worker process to a Windows Job Object (`CreateJobObjectW` + `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` `JOB_OBJECT_LIMIT_PROCESS_MEMORY` via stdlib `ctypes.windll.kernel32` — zero external deps!), so runaway memory bombs fail cleanly as `WorkerCrashedError` (HTTP 500) without risking host OOM!
3. **`F-18` — Filename Sanitization:** Reuse `safe_filename` from `structured.py` across `comparisons.py` and `documents.py` (`14/14` Phase A compat preserved).
4. **`F-23.3` — Keep Single Trust-Boundary Validation (`M9-5`):** Retain `StructuredComparisonResponse.model_validate(result)` in `structured_comparison_service.py` (parent trust boundary!); eliminate only redundant duplicate `json.dumps`/validation passes in inner helpers.
5. **Client Cancellation Behavior (`M9-5`):** Explicitly document synchronous FastAPI endpoint behavior (bounded by `COMPARISON_TIMEOUT_SECONDS = 30s` and `MAX_ACTIVE_WORKERS = 2` semaphore, with orphan watchdog `WATCHDOG_GRACE_SECONDS = 5s`; add clean disconnect check before launching worker where applicable).
6. **`F-13` & Frontend Polish:**
   - Fix `StructuralTree.tsx:11-16` using `node.parent_id` map instead of `visible.at(-1)?.articleKey`.
   - Enforce `MAX_B3_HTML_BYTES` in `report.ts` + defer `URL.revokeObjectURL` (`setTimeout(..., 1000)`).
   - Verify responsive layout (`390px`, `768px`, `1024px`, `1440px`), `INCOMPLETE_BUDGET` & `UNRESOLVED` states, zero XSS, intact CSP.
7. **Master §11 Security Audit Gates (`M9-5`):**
   - Dependency vulnerability audit (`pip-audit` or version CVE check on `requirements.txt` + `npm audit` on `frontend/package-lock.json`).
   - Repository secret scan (zero credentials, API keys, OAuth tokens, cookies).
   - Static check verifying zero `shell=True`, `eval`, `exec`, or unsanitized subprocess sinks.

---

## 2. Documentation & Final Evidence Report (Master Prompt §8 & §16)
Update `README.md` (architecture, safety-net policy, support matrix: Supported / Conditionally Supported / Out of Scope) and produce the complete 14-section Final Evidence Report distinguishing verified evidence, derived analysis, and remaining limitations.

---

## 3. Verification & Acceptance Criteria
1. **`tests/test_production_hardening.py`:**
   - `F-16`: Claude's 4 alternating-token rows (`200`, `400`, `800`, `1,400` tokens) ALL finish in `< 0.5s`; 20,000-token single-edit doc succeeds in `< 0.5s` with HTTP 200; differential opcode test on real contracts + `14/14` Phase A compat (`M9-1`).
   - `F-09`: mixed NFD/NFC text asserts `original[span["start"]:span["end"]]` matches exact raw tokens (`M9-2`).
   - `F-17`: foreign `contractdiff-export` dir survives; junction/symlink NOT followed; live worker dir survives; dead marker dir cleaned (`M9-3`).
   - `F-20`: 1,000-case randomized property test on `pair_entities(old, new)` vs mirrored `pair_entities(new, old)` asserts **0 asymmetries** on BOTH exact and changed entities, including `a=[0,2], b=[1]` (`M9-4`).
   - `A-N7`: `"a" + "\u0301\u0316"*40000` rejects with HTTP 422 or completes in `< 0.5s` (`M9-5`).
   - Worker RAM cap test: synthetic memory-bomb job inside `run_in_worker` with small test limit cleanly returns `WorkerCrashedError` (`M9-5`).
   - `F-18` (no path traversal reflection), `F-13` (Vitest collapsing `Điều 2` leaves `SIGNATURE`/`PARAGRAPH`/`Điều 1` clauses visible), `MAX_B3_HTML_BYTES` guard, dependency & secret scans.
2. All 12 Quality Gates PASS; Claude Gate 6 `APPROVED`; final commit & fast-forward to `phase-a-hardening` after final verification!
