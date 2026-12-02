# Technical Specification — H3a7 Safety-First Redesign & Formal Safety Invariants (`S1`–`S7`)

- **Task ID:** `H3a7`
- **Governing Decisions:** `DEC-SAFE-20261201` (Conservative Safety Net), `DEC-REVIEWER-H3a7-20261201` (OpenAI Codex Independent Gate 6 Reviewer)
- **Author:** Antigravity (Master Orchestrator)
- **Independent Reviewer (Gate 6):** OpenAI Codex (`prompts/CODEX-H3a7-REVIEW-PACKAGE.md` → `reviews/H3a7-R-codex.md`)
- **Status:** `IN_PROGRESS` (NO commit or merge until Codex Gate 6 `VERDICT: APPROVED`)

---

## 1. Root-Cause Failure Analysis of H3a4 → H3a5 → H3a6

Why did three consecutive iterations fail Gate 6 on the same core defect family?

| Iteration | Design Assumption | Observed Failure | Structural Root Cause |
|---|---|---|---|
| **H3a4** | Bare bigram `_COMPOUNDS` (`hàng không`, `không gian`, `không khí`, `chân không`) + permissive punctuation gap + partial entity masking + non-intersecting opcode scan | B1–B4 (punctuation crossing, partial entity overlap masking whole number, partial opcode drop + OOB crash, UI/report mismatch) | Boundary invariants were not enforced per-character or per-punctuation; suppression relied on loose heuristics |
| **H3a5** | Fixed B1–B4, kept bare bigram `_COMPOUNDS` | `A-B1` (CRITICAL): `khách hàng không được hủy đơn → ...không phải`, `ngân hàng không bảo lãnh`, `nhận hàng không đúng`, `không gian lận` all silent (`needs_review=False`) | Vietnamese has **no whitespace word-boundary markers**; bare bigrams cannot separate `[khách hàng][không]` from `[hàng không]` |
| **H3a6** | Widened bare bigrams into 3-gate trigram framing (`đường/ngành/cảng + hàng + không`, `không + gian + làm/...`) + unguarded `triệu tập`/`tỷ lệ` numeric compounds | `H6-1` (CRITICAL): `trên đường hàng không bị hư hỏng`, `ngành hàng không áp dụng chiết khấu`, `bên B không gian làm giả hồ sơ`, `cước hàng không bao gồm phí bốc xếp` all silent! `H6-2` (HIGH): `hai triệu tập tài liệu → hai tập tài liệu` silent! | **A local lexical $k$-gram over Vietnamese syllables cannot decide syntactic word boundaries.** Any heuristic exemption that *silences* a negation token under ambiguity creates an infinite whack-a-mole surface of silent polarity misses. Similarly, exempting numeric scale words (`triệu`, `tỷ`, `tư`) without checking preceding numeric context erases magnitude changes. |

**Fundamental Engineering Conclusion:**
Stop adding whitelists, blacklists, bigrams, or trigrams to suppress `"không"`. Enforce the single architectural principle:
> **`UNCERTAINTY MUST NOT SILENCE A SAFETY WARNING.`**

---

## 2. Systematic Option Comparison (A vs B vs C)

| Criterion | Option A — H3a6 (3-Gate Trigram Compound Exemption) | Option B — Conservative Negation Detection (Zero `không` Exemptions) | Option C — Evidence-Based Suppression Only (Suppress ONLY via Verified Entity Mask) | **Chosen: Unified Option B + Option C** |
|---|---|---|---|---|
| **Correctness on polarity flips** | Fails (`H6-1`: 5+ verified Vietnamese commercial bypasses) | **0 misses** on every `không`-adjacent polarity flip | **0 misses** on every unmasked polarity flip | **0 misses** on every unmasked polarity flip; only verified 100%-covered explained entities suppress |
| **False Negatives (FN)** | Unbounded class of Vietnamese nominal/predicate collisions | Eliminates entire `H6-1` FN class; fixes `H6-2` via universal preceding-number guard | Same as B; prevents partial-mask or formatting-alias polarity hiding (`H6-3`) | Minimal, explicitly bounded & documented (`A-N3`, `A-N5`, `H6-6`, subject-swap) |
| **False Positives (FP)** | Lower on 6 nominal-compound edits (`đường hàng không → đường biển`), at the unacceptable cost of silent polarity FNs | Flags `needs_review=True` (without raising `review_priority`!) ONLY when an edit directly modifies `"không"` inside a nominal compound | Identical to B | Explicitly accepted by owner (`DEC-SAFE-20261201`); zero FP on unedited nominal compounds |
| **Complexity** | High (~70 LOC of fragile prefix/suffix/trigram tables & 3-gate helpers) | **Low** (deletes 35+ LOC of trigram logic) | Low (reuses existing O(N) prefix-sum full-token masking) | **Simpler & cleaner than H3a6**, strictly $O(N + E + C)$ |
| **Maintainability** | Poor (whack-a-mole fixture tuning) | **High** (1 simple invariant) | **High** (1 masking invariant) | **High** — zero `không` whitelist tables to maintain |

**Semantic Distinction Contract (`DEC-SAFE-20261201`):**
- *Confirmed semantic change:* material entity delta (`MONEY_CHANGE`, `PERCENTAGE_CHANGE`, `MODALITY_SIGNAL_CHANGE`, `DATE_DURATION_CHANGE`, `CROSS_REF_CHANGE`).
- *Unexplained / Potential semantic change (`change_guard`):* `UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` -> sets `needs_review=True` as a technical review signal, **NEVER** asserts a legal conclusion, **NEVER** raises `review_priority`, and **NEVER** alters `semantic_signals`.

---

## 3. Formal Safety Invariants (`S1`–`S7`)

Every invariant below is independently tested in `tests/test_safety_invariants.py`:

| ID | Invariant Statement | Scope & Assumptions | Explicit Valid Exceptions |
|---|---|---|---|
| **S1** | Any unexplained change (insert, delete, replace, polarity flip, modal/scope flip) touching an unmasked number, sign/accounting negative, or negation token inside a paired modified row MUST NOT pass silently (`needs_review == True` with explicit guard or semantic warning). | Paired `MODIFIED` / `MOVED_AND_MODIFIED` rows in `compare_structured_texts` and direct `change_guard` calls; valid non-overlapping opcodes. | (a) Token 100% covered by an explained entity delta (which already forces `needs_review=True` on material changes or same-opcode non-polarity formatting); (b) explicitly documented scope limits: `A-N3` (standalone unit/comparator/exception words), `A-N5` (unpaired `CLAUSE`/`TABLE` in `b3-v1`), `H6-6` (standalone deletion of single ambiguous word `một`/`năm` without unit/digit), subject swap around untouched negation, spaced ASCII hyphen without `+` (`H6-4`). |
| **S2** | Absence of positive disambiguation evidence MUST NOT be treated as proof of "no semantic change" (uncertain lexical boundaries default to emitting `needs_review=True`, never silent suppression). | All negation tokens (`_NEGATIONS`) and number-preceded numeric compounds (`_NUMERIC_COMPOUNDS` preceded by digit / standalone number word / `thứ` / `quý` / `hàng`). | Non-numeric compounds with NO preceding numeric context (e.g., `đầu tư`, `vật tư`, `tư vấn`, `tư bản` after `vốn`, `bán lẻ`, `chín chắn`, `thống nhất`, `tỷ lệ` after non-numeric/`một`, `triệu tập` without preceding number). |
| **S3** | Fallback, timeout, budget exhaustion (`INCOMPLETE_BUDGET`), or coarse diff approximation MUST NEVER silently erase detected warnings or present unassessed output as `COMPLETE` / `LOW` / `needs_review=False`. | `semantic_stage.status == "INCOMPLETE_BUDGET"`, `ALIGNMENT_BUDGET_EXCEEDED`, M9 coarse-diff fallback, M7/M8 degraded budgets. | None (hard invariant: degraded state always forces `needs_review=True` + explicit warning/error). |
| **S4** | Safety Net MUST NOT raise `review_priority` or modify `semantic_signals`; `needs_review == bool(warnings)`; `30 → 90 ngày` remains `HIGH` + `needs_review=True`; `priority_rules_version == "b3-priority-v2"`. | All paired rows passing through `compact_alignment.py` + `review_priority.py`. | None (hard business contract). |
| **S5** | Every warning and `needs_review` status MUST propagate consistently across Backend → API JSON → Frontend UI (`App.tsx`, `AnalysisPanel.tsx`) → HTML/print-PDF export (`report.ts`), with localized Vietnamese labels for 100% of backend warning/reason codes and strict XSS escaping (`escapeHtml` + CSP). | All warning/review_reason codes emitted by `app/` and `page_warnings`. | API-level `result.warnings` keeps `page_warnings` on `old_document`/`new_document.page_warnings` (documented `F-12` / `T-7` schema contract); UI & HTML export render both. |
| **S6** | Optimizations, Unicode normalization (NFC/NFD), astral characters, or offset mapping MUST NOT corrupt or lose source spans/evidence. | `change_guard.py`, `entity_extractor.py`, `compact_alignment.py`, `report.ts`, and all M2–M9 specs. | Pathological combining-mark runs `> 16` capped at input in M9 (`A-N7`). |
| **S7** | **Order-Invariance of Safety Warnings:** Reversing comparison direction `(old, new) ↔ (new, old)` MUST preserve safety-net warnings (`UNEXPLAINED_NUMBER_CHANGE`, `UNEXPLAINED_NEGATION_CHANGE`) even when upstream `SequenceMatcher` picks different minimal edit scripts! | (a) Direct `unexplained_changes`: strictly symmetric under Mode A mirrored opcodes (`0` mismatches); (b) Pipeline `symmetric_unexplained_changes` (called by `compact_alignment.py` on paired modified rows within symmetric `MAX_SYMMETRIC_DIFF_WORK = 200_000` token product): takes union of forward & reverse minimal-edit-script guard warnings (`W_fwd | W_rev`), achieving **0** guard-stage order asymmetries! | Upstream `entity_delta.pair_entities` asymmetry (`F-20`, fixed in M9); clauses exceeding `MAX_SYMMETRIC_DIFF_WORK` (`> 200_000` token product, where `F-16` bounded diff in M9 removes the need for a product cap). |

---

## 4. Exact H3a7 Changes (Resolving `H6-1`..`H6-10`)

1. **`H6-1` (Delete ALL `không` compound exemptions):** Remove `_is_nominal_khong_compound`, `_has_modal_tail`, `_AVIATION_PREFIXES`, `_SPACE_SUFFIXES`, `_AIR_PREFIXES`, `_VACUUM_PREFIXES`. Every unmasked word in `_NEGATIONS` ALWAYS becomes `NEGATION`.
2. **`H6-2` (Universal Preceding-Number Guard on `_NUMERIC_COMPOUNDS` + Digit `number_neighbor`):**
   - For any pair `(tokens[j], tokens[j+1])` in `_NUMERIC_COMPOUNDS`: if `tokens[j]["value"] in _NUMBER_WORDS` AND preceded (adjacent) by a token with `kind == "NUMBER"` or `value in _STANDALONE_NUMBER_WORDS` or `value in {"thứ", "quý", "hàng"}`, do NOT mark as compound!
   - In `number_neighbor` check: accept `tokens[other]["kind"] == "NUMBER" or tokens[other]["value"] in _NUMBER_WORDS` so `"5 triệu tập" → "5 tập"` ALSO flags!
3. **`H6-3` & `H6-4` (Signs, NBSP, Accounting Parenthesised Amounts, Spaced Range Dash):**
   - `_SIGN_DELIMITERS = set("([{:;,=≥≤<>\"'“‘«/~|")`.
   - Glued unary signs (`+-−–±`): match `_DIGITS` OR Unicode numeric char (`text[i+1].isnumeric()`, e.g., `-½ → +½`).
   - Spaced explicit unary signs (`+−±` — excludes BOTH ASCII hyphen `-` and en-dash `–` symmetrically, resolving `H6-4` range/list false alarms `5 - 10 → 5 – 10`, `hạng mục - 5 → hạng mục: 5` while still flagging `hệ số - 5 → + 5`, `là - 5 → + 5`, `-\u00a05 → +\u00a05`!): skip any horizontal whitespace `ch.isspace() and ch not in "\r\n"` (handles NBSP `\u00a0`!).
   - Parenthesised accounting negative (`(` + optional hspaces + `_DIGITS` + optional `%` or up to 2 hspaced `_NUMBER_WORDS | _UNITS` words + optional hspaces + `)`): tokenized as ONE `NUMBER` token spanning `(` through `)` inclusive! Resolves `( 5.000 ) → 5.000`, `(5%) → 5%`, AND `Số dư (5 triệu đồng) → Số dư 5 triệu VND` (full-token masking prevents `FORMATTING_ONLY` entity inside parens from hiding removed parentheses!).
4. **`H6-5` (Scope Adverbs in Replace Opcodes & Before Negation):**
   - `_SCOPE_ADVERBS = set("chỉ nhất bao đơn hoàn tuyệt duy".split())`.
   - Keep one-sided `insert`/`delete` check immediately after any unmasked negation/modal-tail token.
   - Add: on ANY opcode (including `replace`), if `token["value"] in _SCOPE_ADVERBS` and immediately preceded (adjacent) by an unmasked negation/modal-tail token -> include `(neg_idx, (*phrase, token["value"]))`.
   - Add: on ANY opcode, if `token["value"] in _SCOPE_ADVERBS` and immediately followed (adjacent) by an unmasked `NEGATION` token -> include `(neg_idx, (token["value"], *phrase))`.
   - Catches `không bán cổ phần → không chỉ chuyển nhượng cổ phần`, `→ không chỉ cầm cố phần`, and `không được bán → chỉ không được bán`, while keeping `không tiết lộ → không chia sẻ` and `đơn giá không bao gồm → phí dịch vụ không bao gồm` quiet!
5. **`H6-9` & Invariant S7 (`symmetric_unexplained_changes`):**
   - Add `symmetric_unexplained_changes(old_text, old_body_offset, new_text, new_body_offset, word_changes, entity_deltas, diff_fn)` in `change_guard.py`, called by `compact_alignment.py`.
   - Keeps `unexplained_changes()` signature & `4 * count` visit count 100% unchanged!
   - When `len(fwd_codes) < 2` and `len(old_body) * len(new_body) <= 200_000` (wait: token count product `<= 200_000`, strictly symmetric in `(old, new)`!) and at least one unflagged category (`NUMBER` or `NEGATION`) exists in the tokens of `old` or `new`, computes `rev_changes = diff_fn(new_body, old_body)` (offset-shifted) and returns the union `fwd_codes | rev_codes` in canonical order!
   - Eliminates `H6-9` (`bên mua trả phí 5 lần ↔ trả 5 phí lần`) and drops Mode B guard-stage asymmetries from `93 / 3,428` to **`0 / 3,428`**!
6. **`H6-10` (`LABEL_NOT_AT_START` + Programmatic Backend Sync Test):**
   - Add `'LABEL_NOT_AT_START': 'Nhãn điều khoản không nằm ở đầu đoạn'` in `frontend/src/semanticStage.ts`.
   - Add programmatic pytest check in `tests/test_safety_invariants.py` scanning `app/` for all emitted warning/review_reason constants and asserting every single one exists in `frontend/src/semanticStage.ts`!
7. **`H6-6`, `H6-7` Documented Honestly:**
   - Record `H6-6` (deletion of single uncontextualized ambiguous word `giao năm hồ sơ gốc → giao hồ sơ gốc`) in `known-issues.md` next to `A-N3`.
   - Record `H6-7` (parser currently filters blank lines before `own_text`, so blank-line adjacency break applies to direct callers and awaits M4 `paragraph_boundaries` from line ledger; current pipeline behavior errs conservatively on the side of flagging, never missing).
