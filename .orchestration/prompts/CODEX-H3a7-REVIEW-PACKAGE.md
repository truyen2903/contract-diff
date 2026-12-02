# OpenAI Codex Independent Gate 6 Review Package — H3a7 Safety-First Redesign

## 0. Role, Governance & Strict Rules
- **Your Role:** Independent Gate 6 Code & Safety Reviewer for **H3a7** (`DEC-REVIEWER-H3a7-20261201`).
  - Antigravity designed and implemented H3a7; Claude Code had limited independence on `không` exemptions because Claude originally proposed the H3a5 trigram pattern. Therefore **you (OpenAI Codex)** are the independent adversarial reviewer for H3a7.
  - **Zero rubber-stamping:** Actively try to break `change_guard.py`, `compact_alignment.py`, `semanticStage.ts`, and `tests/test_safety_invariants.py`. Report every real defect with exact `file:line`, minimal failing input, and observed output.
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (branch `aedd/integration`).
- **STRICT WRITE BOUNDARY:**
  - **DO NOT** modify any application, frontend, test, spec, or orchestration file.
  - Write **ONLY** one file: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\H3a7-R-codex.md`.
  - **DO NOT** run `git add`, `git commit`, `git push`, or edit anything inside `C:\Users\Admin\contract-diff`.
- **Windows Test Execution Hygiene:**
  - Never run `pytest` with default temp/cache paths inside repo: always use `pytest -q -p no:cacheprovider` and set `$env:PYTEST_DEBUG_TEMPROOT = "$env:TEMP\pytest-codex-h3a7"` (or run targeted python scripts).
  - Run only one heavy test process at a time (`FreeGB >= 8 GB`).

---

## 1. Governing Business Decisions (Approved by User — Do NOT Reverse)
Read `.orchestration/decisions.md` and `.orchestration/specs/H3a7-safety-redesign-spec.md` (`108bbcf511bb`) in full. Key binding decisions:
1. **H3a Safety Rule:**
   - `30 → 90 ngày` remains `HIGH` + `needs_review=True`.
   - `change_guard` **NEVER** raises `review_priority` and **NEVER** mutates `semantic_signals`.
   - `needs_review == bool(warnings)` and `priority_rules_version == "b3-priority-v2"`.
2. **`DEC-SAFE-20261201` (Conservative Safety Net Policy):**
   - *"UNCERTAINTY MUST NOT SILENCE A SAFETY WARNING."*
   - Reasonable `needs_review` false positives on benign lexical compounds containing `không` are explicitly accepted to eliminate silent Vietnamese polarity false negatives.
   - **ONLY** these **6 exact quiet-compound tests** in `tests/test_change_guard.py` were authorized to be updated from `warnings == []` to expecting `UNEXPLAINED_NEGATION_CHANGE` (`needs_review=True`, `review_priority` & `semantic_signals` unchanged):
     1. `đường hàng không`
     2. `không gian làm việc`
     3. `điều hòa không khí`
     4. `đóng gói chân không`
     5. `hãng hàng không`
     6. `túi chân không`
   - **ZERO other tests** may be weakened, skipped, or deleted. Verify this directly via `git diff`!

---

## 2. Exact Target Files & SHA-256 Hashes to Verify
Verify every file matches these exact SHA-256 prefixes (if any differs, flag immediately):
- `87a414bd47db` — `app/engines/change_guard.py`
- `1d24e5f79bb3` — `app/engines/compact_alignment.py`
- `0dbf12bb6019` — `app/engines/review_priority.py`
- `21d7ae598ad8` — `app/schemas/alignment.py`
- `a90cb3c10815` — `frontend/src/semanticStage.ts`
- `987d323b9c84` — `frontend/src/semanticStage.test.tsx`
- `efbf759c63b1` — `tests/test_change_guard.py`
- `94d7ec93fd19` — `tests/test_safety_invariants.py`
- `108bbcf511bb` — `.orchestration/specs/H3a7-safety-redesign-spec.md`
- `62daf3d09d15` — `.orchestration/repro/eval_h3a7_corpus.py`
- `90132f2966eb` — `.orchestration/repro/fuzz_change_guard.py`

Also inspect `git diff -- app/ frontend/ tests/` and `.orchestration/reviews/H3a6-R-claude.md` (the H3a6 findings `H6-1`..`H6-10` that H3a7 resolves).

---

## 3. Mandatory Independent Verification Checklist

### A. Verify Every Finding `H6-1`..`H6-10` from `reviews/H3a6-R-claude.md`
1. **`H6-1` (CRITICAL):** Confirm ALL `không` compound exemptions (`_is_nominal_khong_compound` etc.) are completely deleted. Verify polarity flips adjacent to `hàng không`, `chân không`, `không gian`, `không khí` (e.g., `bảo đảm trên đường hàng không bị hư hỏng → ...bị hư hỏng`, `ngành hàng không áp dụng → ...áp dụng`) ALL emit `UNEXPLAINED_NEGATION_CHANGE`.
2. **`H6-2` (HIGH):** Confirm `_NUMERIC_COMPOUNDS` uses a universal `_preceded_by_numeric` guard AND `number_neighbor` checks `tokens[other]["kind"] == "NUMBER"`. Verify `giao hai triệu tập tài liệu → giao hai tập tài liệu` and `giao 5 triệu tập → giao 5 tập` fire `UNEXPLAINED_NUMBER_CHANGE`, while `triệu tập cuộc họp → tổ chức cuộc họp` and `một tỷ lệ nhỏ → một phần nhỏ` remain quiet. Check whether ANY other entry in `_NUMERIC_COMPOUNDS` or `_NUMBER_WORDS` still has an unguarded bypass!
3. **`H6-3` (MEDIUM):** Verify `_is_hspace` handles NBSP (`\u00a0`) and other horizontal whitespace; `~|` delimiters work; glued Unicode numeric signs (`-½`) work; `_match_parenthesised_number` spans `( 5.000 )`, `(5%)`, `(5 triệu đồng)` so entity masking (`FORMATTING_ONLY`) cannot conceal removed accounting parentheses.
4. **`H6-4` (MEDIUM):** Verify BOTH spaced `-` and `–` are excluded from `_SPACED_SIGNS` (`+−±` only), glued `-5`/`−5`/`–5` are still signed, `từ 5 - 10 → từ 5 – 10` and `hạng mục - 5 → hạng mục: 5` are quiet, and `là - 5 → là + 5` flags.
5. **`H6-5` (MEDIUM):** Verify `_SCOPE_ADVERBS` triggers in ANY opcode (including `replace`) after negation/modal AND immediately before `NEGATION` (`không bán → không chỉ chuyển nhượng`, `không được bán → chỉ không được bán`), without falsely flagging ordinary verb swaps (`không bán → không cho thuê`).
6. **`H6-6` (LOW):** Confirm ambiguous words (`một`/`năm` deletion without substitution) are honestly documented as a scope limitation (`DOCUMENTED_LIMITATION`) in `H3a7-safety-redesign-spec.md` & `known-issues.md`, without falsely claiming it is solved.
7. **`H6-7` (MEDIUM):** Confirm blank-line filtering in `contract_parser.py:395` is honestly documented as erring conservatively in H3a7 and handed off to M4 `paragraph_boundaries`.
8. **`H6-8` (MEDIUM):** Inspect `.orchestration/repro/fuzz_change_guard.py` and `.orchestration/runs/fuzz-h3a7-report.json`: verify exact denominator (`3,423` delta-free pairs), computed per-case root-cause breakdown (no hardcoded constant), ALL 72 raw Mode B asymmetries saved, `0/5,000` Mode A, `0/5,000` symmetric Mode B, `0/600` failing metamorphic oracle violations, and 7-profile 3-repeat entity-rich scaling (`5k..100k`).
9. **`H6-9` (LOW) & Invariant S7:** Inspect `symmetric_unexplained_changes()` in `change_guard.py` and its call site in `compact_alignment.py`:
   - Confirm `unexplained_changes()` still obeys exact `4 * count` token-visit budget semantics.
   - Confirm monkeypatching `compact_alignment.unexplained_changes` still works (`guard_fn=unexplained_changes`).
   - Check the `product <= 200_000` guard and reverse-order invocation: can any input bypass symmetry, trigger double-counting, or cause quadratic blowup?
10. **`H6-10` (LOW) & Invariant S5:** Inspect `frontend/src/semanticStage.ts`, `frontend/src/semanticStage.test.tsx`, `frontend/src/report.ts`, `frontend/src/components/AnalysisPanel.tsx`, `frontend/src/App.tsx`, and `tests/test_safety_invariants.py::test_invariant_s5_*`. Confirm `LABEL_NOT_AT_START` is mapped cleanly, HTML/print-PDF/UI all agree on `needs_review`, XSS escaping (`escapeHtml`) is intact, and S5 truly scans backend code programmatically (not a hardcoded list).

### B. Adversarial Red-Team Probing (Write & Run Your Own In-Memory Python Probes)
Do NOT rely solely on Antigravity's tests. Run your own Python one-liners / probes via `python -c "..."` (without leaving stray files in the repo!) to attack:
1. **Vietnamese polarity bypasses:** `không` / `chưa` / `chẳng` / `đếch` / `miễn` / `trừ` / `ngoại trừ` / `không được` / `không phải` / `không thể` / `không nên` / `cấm` / `chỉ` / `duy nhất` / `tối thiểu` / `tối đa` / `hoặc` ↔ `và` (note scope of H3a7 vs documented limitations).
2. **Numeric & accounting sign bypasses:** Negative amounts in parens `(100.000 VNĐ)`, `(5,5%)`, Unicode minus `\u2212`, en-dash `\u2013`, spaced signs, NBSP `\u00a0`, zero-width chars (`\u200b`, `\ufeff`), NFD Vietnamese diacritics, astral emoji before numbers/negations, multi-word Vietnamese numbers (`mười lăm`, `hai trăm nghìn`, `ba triệu đồng`), `triệu`/`tỷ` edge cases.
3. **Entity-masking / partial-opcode bypasses:** When an entity delta covers part of a changed clause (e.g., `FORMATTING_ONLY` on `5.000.000 đồng` while `( )` or `không` changed right next to it, or overlapping entities, or budget-truncated entity extraction `INCOMPLETE_BUDGET`).
4. **Priority & signal non-interference (Invariant S4):** Confirm `change_guard` NEVER elevates `review_priority` and NEVER alters `semantic_signals`, and `30 → 90 ngày` remains `HIGH` + `needs_review=True`.
5. **Diff-scope & test-integrity audit:** Inspect `git diff -- tests/` to confirm ONLY the 6 authorized `DEC-SAFE-20261201` quiet-compound tests changed expectations, and NO other test was weakened or removed.

### C. Independent Runtime Verification
Execute directly (do not merely trust prior logs):
1. `pytest -q -p no:cacheprovider tests/test_change_guard.py tests/test_safety_invariants.py tests/test_review_priority.py tests/test_number_safety.py`
2. Run `.orchestration/repro/eval_h3a7_corpus.py` (verify exit 0 and inspect every category's FN/FP).
3. Run the full backend suite (`pytest -q -p no:cacheprovider`) if `FreeGB >= 8 GB`, OR verify targeted + integration suites and explicitly report which commands you executed.
4. Check `git -C C:\Users\Admin\contract-diff diff 6dd3d8c -- output` is empty and `git -C C:\Users\Admin\contract-diff status --short` shows 0 modified tracked files.

---

## 4. Required Output Format (`.orchestration/reviews/H3a7-R-codex.md`)
Write `.orchestration/reviews/H3a7-R-codex.md` containing:
1. **Header:** Date, Reviewer (`OpenAI Codex`), Verified SHA-256 table, and clear **`VERDICT: APPROVED`** or **`VERDICT: CHANGES_REQUIRED`**.
2. **Finding Closure Table (`H6-1`..`H6-10`):** Status (`CLOSED` / `DOCUMENTED_LIMITATION` / `OPEN`) + file:line evidence.
3. **`DEC-SAFE-20261201` Test-Integrity Audit:** Confirmation of exact 6 updated tests and zero unauthorized weakening.
4. **Independent Adversarial Probes:** Exact inputs tested and observed outputs (including any edge cases that broke or held).
5. **Executed Verification Commands & Results:** Exact commands, exit codes, pass counts, and timings.
6. **New Findings (if any):** Classified as `BLOCKING (CRITICAL/HIGH)` or `NON-BLOCKING (MEDIUM/LOW)` with exact `file:line`, minimal repro, and required fix.
7. End the file with the exact sentinel line: `AEDD-DONE`
