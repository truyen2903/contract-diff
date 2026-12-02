# Independent Review of H3a4 Safety Net (Antigravity)

- **Date:** 2026-12-01
- **Worktree:** `C:/Users/Admin/contract-diff-aedd` (HEAD `4cb6259`, uncommitted H3a4 state verified against all 8 SHA-256 hashes in `docs/implementation/aedd-handoff-20261201.md`)
- **Implemented by:** Codex (`H3a`, `H3a2`, `H3a3`, `H3a4`)
- **Reviewed by:** Antigravity (Independent Reviewer)
- **Verdict:** **CHANGES REQUIRED** (4 blocking defects, 3 minor/medium adversarial findings)

---

## 1. Verification Executed

| Check | Command / Scope | Observed Result |
|---|---|---|
| Checkpoint SHA-256 | All 8 uncommitted H3a4 files vs handoff §5 | **8/8 exact match** |
| Frozen pilot integrity | `git -C C:/Users/Admin/contract-diff diff 6dd3d8c -- output` | **Empty (untouched)** |
| Backup patch | `git apply --check docs/implementation/aedd-handoff-20261201-uncommitted.patch` | **Exit 0 (valid)** |
| Full backend regression | `pytest -q -p no:cacheprovider` (`PYTEST_DEBUG_TEMPROOT` outside repo) | **1224 passed in 91.78s (exit 0)** |
| Frontend tests | `vitest run` (temp copy + junction to `node_modules`) | **7 files, 22 passed** |
| Frontend typecheck / lint / build | `tsc -b --pretty false`, `oxlint`, `vite build` | **0 errors, 0 warnings, built in 4.71s** |
| Phase A API compatibility | `python -m experiments.check_phase_a_compat` | **14/14 matched (exit 0)** |
| Development benchmark harness | `python -m experiments.aedd.harness --output .orchestration/runs/after-h3a4-verify.json --repeat 3` | **27/27 deterministic, zero quality regression** |
| `probe_guard.py` (handoff §9.7) | All 17 adversarial cases | **17/17 expected review direction** |
| Linearity scaling | `unexplained_changes` 10k → 100k chars (4 shapes) | **9.71× – 12.34× (linear)** |

---

## 2. Blocking Findings (All 4 Hypotheses Confirmed with Runtime Reproduction)

### B1 (BLOCKING — Hypothesis 1): Modal phrases and `following_word` cross sentence and punctuation boundaries
- **Location:** `app/engines/change_guard.py:139-159`
- **Root cause:** `_tokens()` discards all punctuation (`.`, `,`, `;`, `:`, `!`, `?`, `(`, `)`) except `%`. `_signatures()` then builds `following_word` (lines 139–144) and matches `_MODAL_TAILS` against `tokens[index + 1:index + 1 + len(tail)]` (lines 151–157) **without** checking contiguity (`adjacent`) between consecutive tokens.
- **Verified end-to-end SILENT PASSES (`needs_review=False, warnings=[]`, wrapped in `Điều 1: Thực hiện\n1. {} theo hợp đồng này.`):**
  - `Bên A trả lời không. Cần báo cáo kết quả` → `Bên A trả lời không cần báo cáo kết quả`
  - `Bên A trả lời không. Bắt buộc báo cáo kết quả` → `Bên A trả lời không bắt buộc báo cáo kết quả`
  - `Bên A nói không, cần báo cáo kết quả` → `Bên A nói không cần báo cáo kết quả`
  - `Bên A trả lời không. Giao hàng tại kho` → `Bên A trả lời không giao hàng tại kho`
  - `Nếu không, Bên A giao hàng` → `Nếu không Bên A giao hàng`
- **Verified end-to-end FALSE ALARMS (spurious `UNEXPLAINED_NEGATION_CHANGE` on unrelated clause edits):**
  - `Bên A trả lời không. Cần kiểm tra hồ sơ` → `Bên A trả lời không. Xem kiểm tra hồ sơ`
  - `Bên A nói không, được tặng quà` → `Bên A nói không, nhận tặng quà`
- **Required fix:** Require strict contiguity (`all(c.isspace() or c in "-_" for c in text[left.end:right.start])`) between every adjacent pair in a modal phrase and between a negation token and its `following_word`.

### B2 (BLOCKING — Hypothesis 2): Entity masking suppresses an entire token on any 1-character overlap
- **Location:** `app/engines/change_guard.py:141`
- **Root cause:** `token["masked"] = masked[token["end"]] != masked[token["start"]]` treats any partial overlap with an explained entity span as masking the entire token, erasing unmasked adjacent digits, decimals, or unary signs.
- **Verified end-to-end SILENT PASSES (`review_priority='LOW', needs_review=False, warnings=[]`, paired `FORMATTING_ONLY` `DATE`):**
  - `Hiệu lực ngày 05/03/2026.5 tại kho` → `Hiệu lực ngày 5/3/2026.9 tại kho` (`.5` → `.9` erased)
  - `Hiệu lực ngày 05/03/2026,5 tại kho` → `Hiệu lực ngày 5/3/2026,9 tại kho` (`,5` → `,9` erased)
  - `Mức +05/03/2026 tại kho` → `Mức -5/3/2026 tại kho` (`+` → `-` erased)
- **Verified direct-call SILENT PASSES:**
  - `unexplained_changes("+1005", 0, "-1009", 0, ...)` with `FORMATTING_ONLY` entity `[1, 4)` → `[]`
  - `unexplained_changes("100.5", 0, "200.9", 0, ...)` with value-changed entity `[1, 4)` → `[]`
- **Required fix:** Mask a token only when every character of the token is covered by explained entity spans: `(masked[token["end"]] - masked[token["start"]]) == (token["end"] - token["start"])`.

### B3 (BLOCKING — Hypothesis 3): Tokens partially intersecting an opcode are silently dropped, and out-of-bounds opcode spans crash
- **Location:** `app/engines/change_guard.py:88-96, 160-180`
- **Root cause:**
  1. `_signatures()` skips any token with `token["start"] < span["start"] < token["end"]` (line 167) and drops any token with `token["start"] < span["end"] < token["end"]` (line 171), while unconditionally advancing `cursor += 1` (line 178) so a token spanning two adjacent opcodes is dropped from both.
  2. `_opcode_lookup()` writes `following[pos] = preceding[pos] = index` without clamping `span["start"]`/`span["end"]` to `[0, len(text)]` or checking `start < end`.
- **Verified reproductions:**
  - `"-5"` → `"+5"` with opcode `[0, 1)` → `[]` (dropped)
  - `"100.50"` → `"100.90"` with opcode `[4, 6)` → `[]` (dropped)
  - `"100.50"` → `"200.90"` with two opcodes `[0, 3)` and `[4, 6)` → `[]` (dropped from both)
  - `"mã 17"` → `"mã 29"` with opcode `[0, 99)` → `IndexError: list assignment index out of range`
- **Required fix:** Clamp/validate opcode spans to `[0, len(text)]` and collect every unmasked token whose interval intersects the opcode (`token["start"] < span_end and token["end"] > span_start`), keeping the walk $O(T + C)$ linear.

### B4 (BLOCKING — Hypothesis 4): UI and HTML/print-PDF export are inconsistent with `needs_review` and warning metadata
- **Location:** `frontend/src/report.ts:31-39`, `frontend/src/components/AnalysisPanel.tsx:8`, `frontend/src/App.tsx:37-42`, `frontend/src/semanticStage.ts:13-20`
- **Verified inconsistencies:**
  1. `report.ts:32` filters `row.category !== 'UNCHANGED'`, silently dropping `UNCHANGED` rows that have `needs_review === true` (e.g., `INTERNAL_CROSS_REFERENCE_RISK`, `AMBIGUOUS_ENTITY`, `TABLE_REQUIRES_MANUAL_REVIEW`, `SEMANTIC_ANALYSIS_INCOMPLETE`).
  2. `report.ts:36` prints `row.review_reasons` regardless of `row.needs_review`, omits `row.warnings` when `review_reasons` is empty, omits `result.warnings` and document `page_warnings` (such as `EMPTY_OR_SCANNED_PAGE`), omits `delta.summary`, omits review counts, and has no `@media print` support for browser PDF export.
  3. `App.tsx:40` (`SummaryBar`) displays `"Có nội dung cần xem lại"` alongside `"Các phiên bản đã được xử lý đầy đủ"` and `Cần review: 0` when `result.needs_review === true` due to document `page_warnings` (e.g., an empty/scanned PDF page).
  4. `AnalysisPanel.tsx:8` displays only `"Có cảnh báo từ pipeline."` when `row.needs_review === true` via `row.warnings` with empty `review_reasons`, and displays `"Không phát hiện thay đổi semantic trên nút này."` alongside a safety-net review alert on guard-flagged rows with no `entity_deltas`.
- **Required fix:** Align `App.tsx`, `AnalysisPanel.tsx`, `semanticStage.ts`, and `report.ts` so UI, HTML export, and print-to-PDF all show the exact same review status, review rows (including `UNCHANGED` rows with `needs_review=true`), review reasons + warnings, and document/page warnings without XSS or CSP regression.

---

## 3. Additional Adversarial Findings (Minor / Medium)

- **M1 (Medium):** Unary sign delimiter mismatch with `entity_extractor.py:76`. `change_guard.py:27` only allows unary `+-−` after start, whitespace, or `"("`, letting `"Mức phạt:-5 điểm"` → `"Mức phạt:+5 điểm"` and `"Hệ số=-5"` → `"Hệ số=+5"` pass silently (`needs_review=False`). Align delimiter set to `"([{:;,="`.
- **M2 (Minor):** `VNÐ` (`U+00D0`, common in Vietnamese PDFs) casefolds to `"vnð"` and is absent from `_UNITS`, so `"Giá một VNÐ"` → `"Giá năm VNÐ"` passes silently. Add `"vnð"` to `_UNITS`.
- **M3 (Minor):** `"không thể"` → `"không nên"` (`"Bên A không thể bán"` → `"Bên A không nên bán"`) passes silently because `"thể"`/`"nên"` are absent from `_MODAL_TAILS`. Adding `"thể"` and `"nên"` catches modality softening while keeping `"không thể bán"` → `"không thể thuê"` quiet.

---

## 4. Known Scope Boundaries (Documented, Not Regressions)

- Subject swaps around an unchanged negation (`"Bên A không chịu trách nhiệm và Bên B chịu trách nhiệm"` → `"Bên B không chịu trách nhiệm và Bên A chịu trách nhiệm"`) have opcodes covering only `"Bên A"` ↔ `"Bên B"`, outside the opcode-local negation guard design.
- `DATE_OR_DURATION_CHANGE` on `30 ngày → 90 ngày` remains `HIGH` with `needs_review=True` per approved business policy.
- Guard flagging leaves `review_priority` and `semantic_signals` untouched.

changes required

AEDD-DONE
