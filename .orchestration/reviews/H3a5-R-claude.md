# Independent Review of H3a5 Safety Net (Claude Code)

VERDICT: CHANGES_REQUIRED

- **Date:** 2026-12-01
- **Worktree:** `C:/Users/Admin/contract-diff-aedd`, `aedd/integration`, HEAD `4cb6259` + uncommitted H3a5
- **Reviewer:** Claude Code. No product, test or frontend file was edited; nothing was staged or committed.
- **Independence caveat:** an earlier Claude session was the orchestrator for H3a–H3a4 and wrote the handoff. I did not implement H3a5, but this reviewer is not a stranger to the design.
- **Evidence labels:** **VERIFIED** = I ran it in this session. **REPORTED** = taken from Antigravity's records. **NOT_VERIFIED** = I could not reproduce or check it.

One blocking defect (A-B1). It lets a prohibition become "no obligation" with `review_priority=LOW`, `needs_review=False` and no warning.

---

## 1. Verification of reported results

| Reported | Status | What I observed |
|---|---|---|
| 1242 backend tests | **VERIFIED** | `pytest -p no:cacheprovider -q`, temp root outside the repo: `1242 passed in 92.95s`, exit 0 |
| 26 frontend tests, 7 files | **VERIFIED** | `vitest run` in a scratch copy (`node_modules` copied from the demo checkout; lockfiles equal apart from CRLF): 7 files, 26 passed |
| `tsc -b`, `oxlint`, `vite build` | **VERIFIED** | exit 0 each (`oxlint` limited to `src`, configs, `scripts`); build in 1.96s |
| 14/14 Phase A compatibility | **VERIFIED** (equivalent method) | Ran `check_phase_a_compat.py --snapshot` against a `git archive` of `4cb6259` and against the worktree, so no temp directory was created in the worktree: 14 keys, 14 identical. H3a5 does not touch Phase A code |
| 27/27 harness, deterministic | **VERIFIED** | `--repeat 3`: 27 deterministic. Statuses are `ok` **and** `ALIGNMENT_BUDGET_EXCEEDED` (`dev_over_budget`), so 27/27 deterministic is not 27/27 successful |
| Zero quality regression vs H3a4 | **VERIFIED** | All non-timing, non-memory fields equal to `after-h3a4-verify.json` and `after-h3a5-verify.json`; 32 `app_sha256` entries match the files on disk |
| 17/17 `probe_guard.py` | **VERIFIED** with a note | Script found in an old session scratchpad. 12 rows flag, 5 stay quiet, matching intent. The script has no assertions; "expected" is a human reading |
| 1,000-case fuzz, 0 exceptions, 0 asymmetry | **NOT_VERIFIED** | Script not found. Substitute: 5,000 cases with NFD, astral, invalid spans/entities: 0 exceptions, 0 nondeterminism, 0 offset mismatches |
| "Symmetric under reversal" | **VERIFIED, narrower than stated** | 30,000 cases: 0 mismatches when opcodes are mirrored; **217** when `diff_words` is re-run in reverse (`SequenceMatcher` is not symmetric). See A-N6 |
| Linearity 10k→100k | **VERIFIED** (one shape) | 10k → 100k repeated three-word groups (about 130k → 1.3M characters): 1.07s → 9.77s (9.1×) |
| HTTP/PDF E2E | **VERIFIED** | structured text and PDF fixtures: HTTP 200, schema valid, `b3-priority-v2`, `COMPLETE` |
| Frozen pilot integrity | **VERIFIED** | `git diff 6dd3d8c -- output` empty in the demo checkout; 176 entries of `CHECKSUMS.sha256` all OK |
| Test integrity | **VERIFIED** | Only existing test changed: `test_high_date_change_requires_review` (+3/−2). Frontend changes are additions |
| Print-PDF and responsive layout | **NOT_VERIFIED** | CSS read only; no browser rendering |

Passing gates do not detect A-B1: no test or benchmark case contains "khách hàng không", "ngân hàng không" or "nhận hàng không".

---

## 2. Blocking finding

### A-B1 — Compound stop-list erases real negations (CRITICAL, VERIFIED)

- **Location:** `app/engines/change_guard.py:16-18` (list), `:65-68` (bigram match), `:70-71` (the token is skipped before it can become `NEGATION`).
- **Counterexamples**, all end to end through `compare_structured_texts`, template `Điều 1: …\n1. Các bên thống nhất {} theo nội dung hợp đồng này.`:

| Old → New | Result |
|---|---|
| `khách hàng không được hủy đơn` → `khách hàng không phải hủy đơn` | **LOW, needs_review=False, []** (prohibition → no obligation; also reproduced over HTTP, document `needs_review=False`) |
| `khách hàng không thanh toán phí` → `khách hàng thanh toán phí` | MEDIUM, False, [] |
| `khách hàng thanh toán phí` → `khách hàng không thanh toán phí` | MEDIUM, False, [] |
| `ngân hàng không bảo lãnh` → `ngân hàng bảo lãnh` | MEDIUM, False, [] |
| `bên mua nhận hàng không đúng chất lượng` → `… hàng đúng chất lượng` | MEDIUM, False, [] |
| `bên bán giao hàng không chậm trễ` → `… hàng chậm trễ` | MEDIUM, False, [] |
| `bên B không gian lận khi giao nhận` → `bên B gian lận …` | MEDIUM, False, [] |
| NFD form of `khách hàng không thanh toán` → `khách hàng thanh toán` | MEDIUM, False, [] |

Control: `nhận lô không đúng` → `nhận lô đúng` correctly flags `UNEXPLAINED_NEGATION_CHANGE`.

- **Root cause:** `hàng không`, `không gian` (and by the same mechanism `không khí`, `chân không`) are matched as bare bigrams. Vietnamese does not mark word boundaries, so `khách hàng | không`, `ngân hàng | không`, `giao hàng | không` and `không | gian lận` are matched too. `…hàng không…` is among the most common sequences in commercial contracts.
- **Impact:** defeats the purpose of the safety net; the traceability status of F-05 (`cam kết` → `không cam kết`) is wrong whenever the subject ends in `hàng`.
- **Suggested fix (prototyped in a scratch copy, VERIFIED):** remove the four `không` bigrams and exempt `không` only inside these trigrams: `đường hàng không`, `hãng hàng không`, `không gian làm`, `hòa không khí`, `gói chân không`. Result: `tests/test_change_guard.py` 223 passed unchanged (including the quiet cases at `:245-248`), every row above flags, the two quiet cases tried stay quiet. The principle matters more than this list: **when a compound reading is uncertain, keep the negation**. A false alarm costs one review; a miss is silent.
- **Required regression tests (end to end, `needs_review is True`):** every row of the table in both directions; `bên mua trả lại hàng không đạt` added/removed; `không gian lận`; the NFD variant; keep the four quiet compound cases.

---

## 3. Non-blocking findings

### A-N1 — Sign and polarity markers lost (MEDIUM, VERIFIED)
- **Location:** `change_guard.py:39` (sign accepted only after start, whitespace or `([{:;,=`, and only `+-−`), `:7`.
- **Counterexamples, all `needs_review=False`:** `–5` (U+2013) → `5`; `- 5` → `+ 5`; `≥-5` → `≥+5`; `“-5”` → `“+5”`; `1/-5` → `1/+5`; `±5` → `5`; accounting `(5.000)` → `5.000`.
- **Root cause:** only an adjacent ASCII/U+2212 sign after a closed delimiter set belongs to the number token.
- **Fix:** also treat `±`, `≥ ≤ < > / “ ‘ " '` as sign delimiters; decide explicitly for en dash and parenthesised negatives (en dash is also a list separator, so document whichever choice is made).
- **Tests:** one per counterexample, plus a list-dash quiet case.

### A-N2 — Ambiguous number words change silently (MEDIUM, VERIFIED)
- **Location:** `change_guard.py:8-10`, `:86-88`.
- **Counterexample:** `giao năm hồ sơ` → `giao một hồ sơ`: MEDIUM, False, [].
- **Root cause:** `một`, `năm`, `tư` count as numbers only beside another number word, `thứ/hàng`, or a unit in `_UNITS`; `hồ sơ` is none of these.
- **Fix:** if one ambiguous word replaces another number word in the same opcode, treat both as numbers.
- **Tests:** `năm`↔`một`↔`ba` before a noun not in `_UNITS`; `một bên` → `mỗi bên` stays quiet.

### A-N3 — Unit change on spelled or unlisted quantities (MEDIUM, VERIFIED, outside the guard's stated scope)
- **Location:** `change_guard.py:203-226` compares numbers and negations only.
- **Counterexamples:** `ba ngày` → `ba tuần`; `5 mm` → `5 cm`; `>5 tấn` → `<5 tấn`; `bao gồm thuế` → `trừ thuế`. All `needs_review=False`.
- **Root cause:** units, comparators and exception words are not signature members.
- **Action:** record as a known limitation in `known-issues.md` and the README; do not claim the net covers them. **Tests** if added later: one per counterexample.

### A-N4 — Inserted word changes negation scope (MEDIUM, VERIFIED)
- **Location:** `change_guard.py:155-175`, `:192-195` (a negation is compared only when one of its member tokens is inside an opcode).
- **Counterexample:** `không bán cổ phần` → `không chỉ bán cổ phần`: MEDIUM, False, [].
- **Root cause:** the insert opcode starts after `không`.
- **Fix:** also include a negation whose following word lies inside, or is adjacent to, an insert/delete opcode.
- **Tests:** insert `chỉ`, `nhất thiết` after `không`; an unrelated insert elsewhere stays quiet.

### A-N5 — Unpaired rows can be HIGH without review (MEDIUM, pre-existing, VERIFIED)
- **Location:** `compact_alignment.py:162` (guard runs only on paired modified rows); `review_priority.py:32-34`.
- **Counterexample:** clause `Giao 5 xe tải…` replaced by an unrelated clause with `9 đơn vị`: rows `DELETED HIGH needs_review=False` and `ADDED HIGH needs_review=False`; only the parent ARTICLE row carries a warning.
- **Root cause:** `CLAUSE_OR_TABLE_ADD_DELETE` sets `high` but adds no warning.
- **Action:** product decision (same family as F-03B). **Test:** whatever policy is chosen, assert it for ADDED and DELETED clauses.

### A-N6 — Symmetry postcondition is overstated (LOW, VERIFIED)
- **Location:** `.orchestration/specs/ALGORITHM-RESEARCH.md` Algorithm 1 postcondition; the diff source is `app/engines/text_diff.py:22-28`.
- **Counterexample:** `"% \n một"` ↔ `"một %"`: one direction flags, the other does not (diff opcodes differ).
- **Root cause:** the guard is symmetric; the pipeline is not.
- **Fix:** restate as "symmetric for mirrored opcodes". **Test:** property test with mirrored spans.

### A-N7 — Quadratic cost on long combining-mark runs (LOW, pre-existing, VERIFIED)
- **Location:** `change_guard.py:59` (NFC per token); same cost already in `app/extractors/layout_cleaner.py` NFC.
- **Counterexample:** `"a" + "\u0301\u0316"*40000`: whole pipeline 13.9s (3.6s at half the size). `_tokens` alone: 3.5s at 80,000 marks.
- **Root cause:** canonical reordering in `unicodedata.normalize`.
- **Fix (M9):** cap consecutive combining marks at input. So "immune to ReDoS / milliseconds at 500 KB" is not "bounded for all input". **Test:** adversarial combining run returns 422 or completes within budget.

### A-N8 — Unlabelled warning codes (LOW, VERIFIED by search)
- **Location:** `frontend/src/semanticStage.ts:13-31`.
- **Example:** `CROSS_ARTICLE_CLAUSE_MOVE`, `PARENT_ALIGNMENT_UNKNOWN`, `AMBIGUOUS_CLAUSE_CANDIDATE`, `CLAUSE_STRUCTURE_MISMATCH` render as raw codes in an otherwise Vietnamese UI and report.
- **Root cause:** partial switch. **Fix:** add labels. **Test:** every backend warning constant has a label.

### A-N9 — Unescaped dynamic value in export (LOW, VERIFIED by reading)
- **Location:** `frontend/src/report.ts:39` interpolates `entry.page` without `escapeHtml`.
- **Counterexample:** not exploitable through the API (Pydantic `int`), but `api.ts` does not check node/page types at runtime, so a hand-crafted response with a string page would be inserted verbatim (scripts still blocked by CSP).
- **Root cause:** TypeScript type trusted at a trust boundary. **Fix:** `escapeHtml(String(entry.page))`. **Test:** string page with `<img>` is escaped.

### A-N10 — Nits (VERIFIED by reading/probe)
- `change_guard.py:139-140`: `len(spelled) <= 24` is always true (the extractor slices 24 characters), so the "reject" comment describes dead logic.
- `change_guard.py:23`: only a literal `"\n\n"` breaks adjacency; `"\n \n"` does not.
- Root cause: both are untested edge conditions. **Tests:** blank line with spaces breaks a modal phrase; delete or test the length branch.

---

## 4. Checks with no defect found

- **Full-token masking** (`change_guard.py:151-153`): partial overlap leaves the token visible; H3a4 B2 cases are covered by tests that pass.
- **Masking soundness:** every `is_value_changed` delta that can mask tokens also yields a row warning (money/percentage/modality → CRITICAL; date/duration and cross-reference → explicit warning). Masking therefore cannot by itself make a changed row silent.
- **Opcode walk** (`:177-199`): linear for ordered disjoint spans; out-of-range, inverted and empty spans did not raise in fuzzing. Overlapping or unordered opcodes are outside the precondition (`diff_words` does not produce them).
- **Offsets:** NFD and astral input kept code-point offsets (0 mismatches in 5,000 cases).
- **Business rules:** the guard does not write `review_priority` or `semantic_signals`; `needs_review == bool(warnings)`; `30 ngày → 90 ngày` is HIGH with review; version is `b3-priority-v2`.
- **H3a4 B1–B4, M1–M3:** the corresponding tests pass; I found no regression of those exact cases.
- **Frontend consistency:** export keeps `UNCHANGED` + `needs_review` rows, de-duplicates reasons and warnings, renders page warnings in app and export, and no longer claims full processing when `needs_review` is true. CSP unchanged; row titles, text, warnings, deltas and reasons are escaped.

---

## 5. Commands run

`git status/diff/log`; full `pytest`; `vitest run`, `tsc -b`, `oxlint`, `vite build` (scratch copy); Phase A snapshot comparison; `experiments.aedd.harness --repeat 3` (output outside the repo); `probe_guard.py`; `TestClient` text/PDF/repro requests; read-only Python probes for the counterexamples, fuzz, symmetry and timing; pilot `git diff` and `sha256sum -c`.

## 6. Release condition

Fix A-B1 with its regression tests, re-run the gates, and send the diff for a focused re-review. A-N1, A-N2 and A-N4 are cheap in the same pass but do not block if recorded in `known-issues.md`. Do not commit or fast-forward H3a5 before that.

AEDD-DONE
