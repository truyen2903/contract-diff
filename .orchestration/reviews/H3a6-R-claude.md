# Independent Gate 6 Re-Review of H3a6 (Claude Code)

VERDICT: CHANGES_REQUIRED

- **Date:** 2026-12-01. Worktree `C:/Users/Admin/contract-diff-aedd`, HEAD `4cb6259` + uncommitted H3a6.
- **Target:** `app/engines/change_guard.py` SHA-256 `93fcc310…0c7b`.
- **Writes:** only this file and `M2-M9-rechallenge-claude.md`. Experiments ran on scratch copies.

## Reviewer independence (read first)

Independence is **limited** in two ways:
1. An earlier Claude session orchestrated H3a–H3a4.
2. **The compound design under review partly comes from my own H3a5 review.** I proposed exempting `không` inside five trigrams (`đường hàng không`, `hãng hàng không`, `không gian làm`, `hòa không khí`, `gói chân không`). H3a6 adopted and widened that idea. **My recommendation was wrong:** it contradicted the principle I stated beside it ("when uncertain, keep the negation"), and two of my own trigrams are among the bypasses below. This review corrects it. Another reviewer should confirm the final fix.

Labels: **VERIFIED** (executed here), **DERIVED** (from reading code/spec), **NOT_VERIFIED**.

---

## 1. Verification executed

| Check | Status | Result |
|---|---|---|
| Full backend pytest, external temp root | VERIFIED | 1298 passed, 82.68s |
| `tests/test_change_guard.py` | VERIFIED | **279** tests collected and passing (records say 278) |
| Frontend vitest / `tsc -b` / `oxlint src` / `vite build` (scratch copy) | VERIFIED | 27 passed, 7 files; exit 0; clean; built |
| Phase A compatibility vs `4cb6259` | VERIFIED | 14/14 identical (snapshot method) |
| Harness `--repeat 3` | VERIFIED | 27/27 deterministic (`ok` + one `ALIGNMENT_BUDGET_EXCEEDED`); no non-timing differences vs `after-h3a6-verify.json` and `after-h3a5-verify.json`; H3a6 run hashes match disk |
| `fuzz_change_guard.py --seed 20261201 --cases 5000` | VERIFIED | Same target hash, distribution, properties and samples as the committed report; 0 exceptions, 0 nondeterminism, 0 Mode A, 93 Mode B; 8.3s |
| HTTP text (`khách hàng không được → không phải`) and PDF fixtures | VERIFIED | 200; `needs_review=True`, LOW, `UNEXPLAINED_NEGATION_CHANGE`; PDF `COMPLETE` |
| `30 ngày → 90 ngày` | VERIFIED | HIGH, `needs_review=True`; guard does not touch priority or signals |
| Frozen pilot | VERIFIED | `git diff 6dd3d8c -- output` empty; `CHECKSUMS.sha256` OK |
| H3a5 §2 counterexamples | VERIFIED | Covered by the new tests, which pass |
| `escapeHtml(String(entry.page))` (A-N9) | VERIFIED | Present; test passes |
| A-N3 / A-N5 / A-N7 in `known-issues.md` | VERIFIED (read) | Recorded without overclaiming |
| Browser rendering / print layout | NOT_VERIFIED | |

---

## 2. Blocking findings

### H6-1 — Context n-grams still erase real negations (CRITICAL)
- **Location:** `app/engines/change_guard.py:21-24` (prefix/suffix lists), `:50-67` (`_is_nominal_khong_compound`), `:152-154`.
- **Evidence:** VERIFIED end to end, both directions, `needs_review=False`, no warnings.
- **Counterexamples:**
  - `bên vận tải bảo đảm trên đường hàng không bị hư hỏng` → `… trên đường hàng bị hư hỏng` ("goods are **not** damaged in transit" → "are damaged")
  - `khi về đến cảng hàng không hư hỏng` → `… cảng hàng hư hỏng`
  - `đối với ngành hàng không áp dụng chiết khấu` → `… ngành hàng áp dụng chiết khấu` (`ngành hàng` = product line)
  - `bên B không gian làm giả hồ sơ` → `bên B gian làm giả hồ sơ`
  - `cước hàng không bao gồm phí bốc xếp` → `cước hàng bao gồm …` (ambiguous reading; the two readings are opposite, which is why it must flag)
- **Root cause:** a local n-gram cannot decide Vietnamese word boundaries, yet a match **suppresses** evidence. Gate 1 only rescues modal tails; ordinary predicates (`bị`, `áp dụng`, `chịu`, `bao gồm`) pass. Adding words to the lists moves the failure rather than removing it.
- **Contract violated:** `SHARED-DATA-MODEL.md` §3.1 (every negation change reaches `needs_review`); ALGORITHM-RESEARCH Alg 1 axis 15 ("uncertain compounds retain NEGATION").
- **Correction:** delete the `không` compound exemption entirely. VERIFIED on a scratch copy: every counterexample flags; the only test failures are the six "quiet compound" cases (`test_review_quiet_cases_end_to_end` ×4, `test_h3a6_quiet_…` `hãng hàng không`, `túi chân không`). Their cost when removed is one extra review **only when `không` or its following word is itself edited**. Those tests were added in this uncommitted work, but changing them should be recorded as an owner-visible decision: *a false alarm is acceptable, a silent polarity change is not.*
- **Regression tests:** the five rows in both directions + NFD; convert the six quiet cases to expect `UNEXPLAINED_NEGATION_CHANGE`.
- **Re-review:** focused diff.

### H6-2 — New numeric compounds hide magnitude changes — regression from H3a5 (HIGH)
- **Location:** `change_guard.py:19-20` (`triệu tập`, `tỷ lệ`), `:124-130`.
- **Evidence:** VERIFIED. H3a5 flags both rows (`needs_review=True`); H3a6 does not.
- **Counterexamples:** `giao hai triệu tập tài liệu` → `giao hai tập tài liệu` (2,000,000 → 2); `nộp hai tỷ lệ phí` → `nộp hai lệ phí` (2 billion → 2).
- **Root cause:** the bigram is exempted without checking whether a number precedes it; only `tư bản` has such a guard.
- **Contract violated:** §3.1 number invariant.
- **Correction:** do not treat `triệu tập` / `tỷ lệ` as compounds when preceded by a digit token or a standalone number word. VERIFIED on scratch (guarding on `_STANDALONE_NUMBER_WORDS` or a numeric token): both flag and `có một tỷ lệ nhỏ` stays quiet.
- **Regression tests:** both rows in both directions; `5 triệu tập`; quiet `một tỷ lệ`, `triệu tập cuộc họp`.
- **Re-review:** focused diff.

---

## 3. Non-blocking findings

### H6-3 — Sign and accounting coverage (A-N1) incomplete (MEDIUM)
- **Location:** `change_guard.py:82-86` (skips only `" \t"`), `:95-98` (parentheses must hug digits).
- **Evidence:** VERIFIED, all `needs_review=False`.
- **Counterexamples:** `-\u00a05` → `+\u00a05` (NBSP, common in PDFs); `( 5.000 )` → `5.000`; `(5%)` → `5%`; `Số dư (5 triệu đồng)` → `Số dư 5 triệu VND` (LOW, no review: negative marker removed together with a currency alias); also `~-5`, `|-5|`, `-½` → `+…`.
- **Root cause:** whitespace set and delimiter set are literal lists; accounting form requires digits only inside parentheses, and a `FORMATTING_ONLY` entity masks the digits.
- **Contract violated:** §3.1 polarity/sign clause.
- **Correction:** use `str.isspace()` (excluding newline) after a sign; treat a parenthesised amount including unit/currency/% as one polarity marker. Otherwise list the gaps in `known-issues.md`.
- **Tests:** one per counterexample.
- **Re-review:** focused diff.

### H6-4 — Spaced-sign rule raises false alarms (MEDIUM)
- **Location:** `change_guard.py:10`, `:82-94`.
- **Evidence:** VERIFIED, all flag `UNEXPLAINED_NUMBER_CHANGE`.
- **Counterexamples:** `từ 5 - 10 bộ` → `5 – 10`; `hạng mục - 5 bộ` → `hạng mục – 5 bộ` (word-processor autocorrect); `hạng mục - 5` → `hạng mục: 5`.
- **Root cause:** a binary range/list dash preceded by a space is read as a unary sign; hyphen and en dash are then asymmetric.
- **Contract violated:** quiet-on-reformatting intent of the H3a6 quiet tests.
- **Correction:** a spaced dash preceded by a number is a range operator; document the list-dash trade-off.
- **Tests:** the three rows quiet; `là - 5` vs `là + 5` flags.
- **Re-review:** focused diff.

### H6-5 — Scope-modifier detection bypassed by replace opcodes (MEDIUM)
- **Location:** `change_guard.py:248`, `:265-270`.
- **Evidence:** VERIFIED, `needs_review=False`.
- **Counterexamples:** `không bán cổ phần` → `không chỉ chuyển nhượng cổ phần`; → `không chỉ cầm cố phần`; `không được bán` → `chỉ không được bán`.
- **Root cause:** only pure insert/delete opcodes starting right after the negation are examined.
- **Contract violated:** §3.1 "modal-scope token".
- **Correction:** also check when the first token of either side of an opcode follows a negation and is a scope adverb (`chỉ`, `nhất`, `bao giờ`, …); document the rest.
- **Tests:** three rows; quiet distant insert.
- **Re-review:** focused diff or recorded limitation.

### H6-6 — Quantity words removed or moved across opcodes stay silent (LOW)
- **Location:** `change_guard.py:298`.
- **Evidence:** VERIFIED.
- **Counterexample:** `giao năm hồ sơ gốc` → `giao hồ sơ gốc` (`needs_review=False`).
- **Root cause:** ambiguous words count only when both sides of one opcode contain one.
- **Contract violated:** §3.1 "contrasting ambiguous number words" covers substitution only; deletion is unstated.
- **Correction:** record as a limitation next to A-N3.
- **Tests:** document current behaviour explicitly.
- **Re-review:** none if recorded.

### H6-7 — Paragraph-break rule is unreachable in the pipeline (MEDIUM)
- **Location:** `app/parsers/contract_parser.py:395` (blank lines filtered); `change_guard.py:27-29`.
- **Evidence:** VERIFIED: `own_text` of text containing a blank line is `…\nĐoạn một không\nĐược giữ…`; `không\n\ncần` → `không\n\nxem` flags across the paragraph break.
- **Counterexample:** as above; the A-N10 test calls the guard directly with `"\n\n"`, which the pipeline never produces.
- **Root cause:** the guard depends on a boundary the parser discards.
- **Contract violated:** B1/A-N10 adjacency across paragraphs.
- **Correction:** carry paragraph boundaries from the parser (M4) or state that adjacency spans paragraphs. Current effect is a false alarm, not a miss.
- **Tests:** end-to-end blank-line case, not direct-call.
- **Re-review:** with M4.

### H6-8 — Fuzz evidence is weaker than described (MEDIUM)
- **Location:** `.orchestration/repro/fuzz_change_guard.py:159`, `:229-243`; `known-issues.md:94`.
- **Evidence:** VERIFIED by reading and re-running.
- **Counterexamples:**
  - `root_cause` is a **constant string** attached to every Mode B case; nothing is classified.
  - Mode B compares only delta-free cases: **93 of 3,428**, not "93/5000".
  - Only 10 asymmetries are preserved.
  - Scaling passes `()` as entity deltas, including the shape named `dense_numbers_and_entities`; masking/pairing paths are never timed. One run per point.
  - No false-negative oracle, so H6-1/H6-2 cannot be detected; its vocabulary contains `triệu`, `tập`, `hàng`, `không`.
- **Root cause:** harness checks only crash, determinism and mirrored symmetry.
- **Contract violated:** package requirement "classify the 93 asymmetries"; TRACEABILITY status wording.
- **Correction:** compute the class per case, save all, fix the denominator, time with real deltas, add metamorphic checks ("deleting a negation token must flag").
- **Tests:** harness fails if a metamorphic check fails.
- **Re-review:** focused.

### H6-9 — Review status depends on old/new order (LOW)
- **Location:** `app/engines/text_diff.py:22-28` (upstream opcode choice).
- **Evidence:** VERIFIED.
- **Counterexample:** `bên mua trả phí 5 lần` → `trả 5 phí lần` flags; the reverse does not (`needs_review` differs).
- **Root cause:** `SequenceMatcher` picks one of several equal-length alignments.
- **Contract violated:** none published (only mirrored symmetry); it does mean §3.1 cannot be guaranteed for reorderings.
- **Correction:** document; optionally union the guard over both diff directions.
- **Tests:** the pair above, expected behaviour stated.
- **Re-review:** none if documented.

### H6-10 — "All 40 codes labelled" is incomplete (LOW)
- **Location:** `frontend/src/semanticStage.ts:13-60`; `app/engines/similarity.py:23`.
- **Evidence:** VERIFIED by comparing backend constants with labels.
- **Counterexample:** `LABEL_NOT_AT_START` is a node/row warning and renders raw. (Other unlabelled constants are error codes, enum values or mask reasons.)
- **Root cause:** the test's list is hand-written.
- **Contract violated:** A-N8 completeness claim.
- **Correction:** add the label; derive the test list from the backend.
- **Tests:** that code.
- **Re-review:** focused diff.

---

## 4. Mode B asymmetry analysis (requested questions)

VERIFIED over the harness seed: 3,428 comparisons, 93 asymmetric: **79** where one direction is silent, **14** where both flag with different codes. In 12 of the 79 the guard's own number/negation counts differ between the two texts, because a moved neighbour reclassifies a token (e.g. `triệu`, `tư`).

| Question | Answer |
|---|---|
| Lose business warnings? | Yes, in one direction, in 79 fuzz cases |
| Change review status? | Yes (H6-9, end to end) |
| Lose diff evidence? | No: both opcode sets cover the differing tokens (DERIVED) |
| Order dependent? | Yes |
| Violate a published invariant? | Not the mirrored-opcode one. It weakens the §3.1 global invariant |
| Legitimate tie-breaking? | The diff choice is legitimate; its effect is not automatically harmless |

---

## 5. Complexity (H3a6)

- **Empirical:** reproduced; time ratio ÷ size ratio stays 0.83–1.13 over 5k→100k on three shapes, one run each, **no entity deltas**.
- **Formal (DERIVED):** with sorted, disjoint opcodes, `O(n + C + E + Σ|span|)` time. `_opcode_lookup` is `O(n + Σ|span|)`; the two-pointer scan rescans at most the last straddling token; `_DIGITS` has no nested ambiguity; sign/parenthesis look-ahead re-reads a digit run at most twice; each token gap is re-checked a constant number of times.
- **Worst case:** overlapping opcodes (outside precondition) give `O(n·C)`; per-token NFC is quadratic in a combining-mark run (A-N7, deferred to M9).
- **Memory:** three `O(n)` integer lists per side plus one dict per token.

This is an argument about the code plus measurements, not a measured proof of linearity.

## 6. Checks with no defect found

Full-token masking; clamping of invalid spans (fuzzed); determinism; NFD/astral offsets; `needs_review == bool(warnings)`; guard leaves `review_priority` / `semantic_signals` unchanged; contrasting-word substitution (A-N2) for the tested cases; one-sided insert/delete scope modifiers (A-N4) for the tested cases; export escaping and CSP.

## 7. Gate decision

**Do not commit or fast-forward H3a6.** Fix H6-1 and H6-2 (both verified as small changes), update the six quiet tests with a recorded decision, then send a focused diff. H6-3…H6-10 may be fixed or recorded. SEC-F15.2 is sequenced behind this gate.

AEDD-DONE
