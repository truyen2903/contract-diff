# Technical Specification — Milestone 3: Alignment & Semantic Correctness (F-02, F-19, F-22 Bound, F-03A/C, F-08, F-10)

- **Phase:** AEDD Milestone 3 (depends on `M2` per `SHARED-DATA-MODEL.md §5`)
- **Governance:** Incorporates owner-approved business decision **`DEC-F02-20261201`** (`.orchestration/decisions.md`)
- **Resolves:** `F-02` (critical), `F-19` (high), `F-22` scorer bound (high; parser split deferred cleanly to M4 per `C-3`), `F-03A` (high), `F-03C` (high), `F-08` (medium), `F-10` (low), plus Claude Design Challenge findings `M3-1`, `M3-2`, `M3-3`, `M3-4`, `M3-5`, `M3-6`, `M3-7`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. F-02 (Critical) — Two-Pass Multi-Evidence Recovery (Resolves `M3-1`, Implements `DEC-F02-20261201`)

### 1.1 Root Cause & Design Constraints
- In `clause_aligner.py:204-219`, `recover()` releases any same-parent `LOCAL` match with $s_{\text{local}} < \tau_{\text{high}}\,(0.65)$ or margin $< \delta_{\text{margin}}\,(0.08)$ and calls `assign(left, right, ORPHAN)`. Line 164 overwrites cached same-parent `LOCAL` entries with `position=None`, `threshold=tau_orphan (0.60)`, discarding heavily edited clauses (e.g. `audit_p02 F-02`: `lex=0.3355, s_local=0.4241`) into `DELETED` + `ADDED`.
- Simply preserving all `LOCAL` edges inside a single flat `ORPHAN` Hungarian sum fails two ways identified by Claude (`M3-1`):
  1. Because `edge_penalty_alpha = 0.0`, two weak locals (`0.40 + 0.40 = 0.80`) can outbid one strong cross-parent move (`0.70`)!
  2. Structure/position alone (`pos=1.0`, zero real content overlap) would wrongly align unrelated clauses.
- Per **`DEC-F02-20261201`**, heavily edited same-parent clauses with sufficient multi-dimensional evidence MUST align as `MODIFIED`/`MOVED_AND_MODIFIED`, WITHOUT mechanically lowering global thresholds or relying on structure alone, and falling back conservatively to `DELETED`+`ADDED` when evidence is insufficient.

### 1.2 Exact Two-Pass Recovery Algorithm (`MatchingLevel.recover()`)
Keep cached same-parent `LOCAL` entries intact (in a dedicated `self.local_scores[u][v]` map, NEVER overwritten when `ORPHAN` scores `(u, v)`!).

1. **Release step (unchanged):** Release any `LOCAL` match `(u, v)` with `s_local < tau_high (0.65)` or `s_local - runner_up < delta_margin (0.08)`.
2. **Pass 1 — Cross-Parent / Strong Global `ORPHAN` Assignment (Cross-Parent Moves Always Win First!):**
   - Score all released `(left, right)` under `ORPHAN` (`position = None`, `threshold = tau_orphan = 0.60`) and solve via quantized $L_2^2$ `solve_assignment`.
   - Any cross-parent move with `lex >= 0.60` (e.g. `0.70`) is matched **immediately** here! Two weak locals (`0.40 + 0.40`) can **NEVER** block a genuine `0.70` cross-parent move!
   - If a same-parent pair wins in Pass 1 (`lex >= 0.60`), record its stage as `LOCAL` (`STAGE1_INTRA_CLAUSE`, preserving `alignment.py:302` invariant since `parent_status == "SAME"`).
3. **Pass 2 — Multi-Evidence Same-Parent Local Fallback on Residual Unmatched Nodes:**
   - Let `rem_left` and `rem_right` be the nodes still unmatched after Pass 1.
   - For each `(u, v) in rem_left × rem_right` that has an existing cached same-parent `LOCAL` score `(s_local, lex, eligible)` in `self.local_scores`:
     Evaluate the deterministic **Multi-Evidence Predicate `evidenced_local_recovery(u, v)`**:
     - **Gate A (Composite & Lexical Content Floor):** `eligible` (`lex >= tau_lex_floor = 0.15`), `s_local >= tau_min (0.40)`, AND `lex >= tau_local_recovery_lex (0.30)`.
       *(Rejects structure-only coincidence such as `lex = 0.16, pos = 1.0 -> s_local = 0.28` or near-empty overlap.)*
     - **Gate B (Meaningful Content / Subject / Obligation Correspondence):**
       Compute non-stopword content tokens (`tokens - _VI_LEGAL_STOPWORDS`, where `_VI_LEGAL_STOPWORDS` is the closed set of high-frequency Vietnamese legal function/boilerplate words: `bên, hợp, đồng, của, và, các, theo, quy, định, trong, tại, với, cho, về, là, có, này, đó, được, phải, sẽ, nếu, khi, hoặc, hay, từ, đến, kể, ngày, như, sau, trên, dưới, để, do, bởi, một, những, mọi, toàn, bộ, nội, dung, điều, khoản`).
       Require AT LEAST ONE of:
       1. `|content_tokens(u) ∩ content_tokens(v)| >= 2` (at least 2 shared non-boilerplate content tokens), **OR**
       2. `|content_tokens(u) ∩ content_tokens(v)| >= 1` **AND** (`shared_subject_party(u, v)` OR `shared_obligation_class(u, v)` OR `shared_entity_category(u, v)` — e.g., both name `"bên mua"`/`"bên bán"`/`"bên a"`/`"bên b"`, or share a currency/percentage/date/modality anchor) **AND** `same_canonical_label(u, v)` ($\kappa(\ell_u) == \kappa(\ell_v)$).
       *(Example — `audit_p02 F-02`: `lex=0.3355 >= 0.30`, `s_local=0.4241 >= 0.40`, shared non-stopword tokens `{"mua", "thanh", "toán"}` = 3 >= 2 + shared subject `bên mua` + shared `MONEY` entity -> **PASSES**!)*
       *(Example — `0.55–0.59` heavily edited clauses with shared topic/subject/obligation -> **PASSES**!)*
       *(Example — synthetic zero-content `group("u")` vs `group("v")` or unrelated same-article clauses sharing only boilerplate -> **FAILS Gate B -> conservative `DELETED` + `ADDED`**!)*
     - **Gate C (Candidate Competition & Review Margin):**
       Run quantized $L_2^2$ `solve_assignment` on the Gate-A+B-passing residual same-parent pairs (grouped by parent article so scope positions are exact intra-article positions!).
       For every recovered pair `(u, v)` selected in Pass 2 (`s_local < tau_high`):
       - Compute `runner_up` across BOTH `self.scores` (ORPHAN) and `self.local_scores` (LOCAL).
       - If `s_local - runner_up < delta_margin (0.08)` OR `lex < 0.45`, attach warning `AMBIGUOUS_CLAUSE_ALIGNMENT` (`needs_review = True`) so borderline heavy-rewrite pairings ALWAYS trigger human review!
4. **Retained competition pass (unchanged):** Score `(final_unmatched_left, fixed_new)` and `(fixed_old, final_unmatched_right)` under `ORPHAN` so `alternatives()` and `second_best_gap` remain exact.

### 1.3 Authorized Legacy Test Updates (per `DEC-F02-20261201` & `M3-3`)
1. `tests/test_clause_aligner.py:222` (`test_weak_local_edge_is_not_resurrected_below_orphan_threshold`):
   - Keep the zero-content synthetic test proving that `u` vs `v` with no content evidence is NOT forced at `0.55`/`0.59`!
   - Add companion test proving that evidenced Vietnamese clauses at `0.55` and `0.59` (and `0.4241` `audit_p02 F-02`) ARE aligned as `MODIFIED` (`STAGE1_INTRA_CLAUSE`).
2. `tests/test_clause_aligner.py:206` (`test_orphan_component_overflow_and_local_fallback`):
   - Preserves component overflow test AND verifies zero-content fallback vs evidenced recovery.
3. `tests/test_assignment.py:23-35` & `experiments/reference_labels.py` (`M3-3`):
   - Explicitly update `assignment_objective` tie formula from L1 (`a*b - |p*b - q*a|`) to exact L2² (`(a*b)^2 - (p*b - q*a)^2`) so the exhaustive 500-case oracle matches the strictly supermodular L2² contract!
4. **Zero other existing tests may be modified or weakened.**

---

## 2. F-19 (High) — Quantized Primary Objective + $L_2^2$ Tie-Breaker + Key-Agnostic `uncross` (Resolves `M3-2`, `M3-3`)

### 2.1 Root Cause of Joint F-02 + F-19 Failure (Verified by Claude: 30/370 layouts, 636/636 float-tie matrices)
1. `similarity.py:114` computes `abs(i / (m - 1) - j / (n - 1))`, producing `1.1e-16` IEEE-754 rounding differences between mathematically equal distances (e.g. `|0/3 - 1/3|` vs `|1/3 - 2/3|`).
2. `assignment.py:125` calls `value.as_integer_ratio()`, amplifying `1e-16` float noise into exact dyadic integer differences that override the tie-breaker `t_2`!

### 2.2 Three-Part Exact Fix (`app/engines/similarity.py`, `app/engines/assignment.py`)
1. **Exact-numerator `position_similarity` (`similarity.py`):**
   ```python
   def position_similarity(i, m, j, n):
       a, b = max(m - 1, 1), max(n - 1, 1)
       return 1.0 - abs(i * b - j * a) / (a * b)
   ```
2. **Quantized integer primary weight + $L_2^2$ exact integer tie-breaker (`assignment.py`):**
   - Quantize eligible weights and penalty at `SCORE_QUANT = 10 ** 9` (eliminates `1e-16` IEEE-754 noise by 7 orders of magnitude while preserving `1e-7` distinctions tested in `test_assignment.py:15,27` with 100× headroom):
     ```python
     q_val = round(value * SCORE_QUANT)
     q_alpha = round(alpha * SCORE_QUANT)
     ```
   - Let $M = a \cdot b$, $x_i = \text{old\_pos}[i] \cdot b$, $y_j = \text{new\_pos}[j] \cdot a$.
   - Strictly supermodular integer tie-breaker:
     $$t_2(i, j) = M^2 - (x_i - y_j)^2 \in [0, M^2].$$
   - Set `base = size * (M * M) + 1` (exact Python `int`); primary weight `w_q = q_val - q_alpha` (strictly positive since `value >= threshold > alpha`); total edge weight `w_q * base + t_2(i, j)`.
   - **Strict Supermodularity Proof:** For all $x_1 < x_2, y_1 < y_2$:
     $$(t_2(1,1) + t_2(2,2)) - (t_2(1,2) + t_2(2,1)) = 2(x_2 - x_1)(y_2 - y_1) > 0.$$
   - **Lexicographic Optimality:** $\sum_{k=1}^{\text{size}} t_2(i_k, j_k) \le \text{size} \cdot M^2 < \text{base}$, so $t_2$ never alters any quantized primary maximum-weight sum.
3. **Key-Agnostic Equal-Weight `uncross()` (`assignment.py`):**
   - Run post-Hungarian uncrossing across **all** matched pairs `(i < k, j > l)` regardless of `old_keys`/`new_keys` whenever both swap edges `(i, l)` and `(k, j)` are eligible and their raw primary sum agrees within $\epsilon_{\text{tie}} = 10^{-12}$:
     `abs((raw[i][l] + raw[k][j]) - (raw[i][j] + raw[k][l])) <= 1e-12`
     (defensively closes even theoretical `.5 * 10**-9` quantization-midpoint straddles!).

### 2.3 Mandatory 5-Mode Verification Matrix (Resolves `M3-2`)
In `tests/test_alignment_correctness.py`, run ALL 5 verification modes:
1. Baseline reproduction reference (confirming crossing before fix).
2. F-02 only verification.
3. F-19 only verification (including exhaustive 500-case L2² oracle).
4. **Joint F-02 + F-19 verification** (including `n=3`, old duplicates at `(1, 2)`, new at `(2, 3)`!).
5. **Adversarial sweeps:** ALL 370 duplicate-edit article layouts AND ALL 636 float-tie position/score matrices asserting **0 crossings**!

---

## 3. F-22 Scorer Bound Only (Resolves `M3-4` & `C-3`)
- **Explicit boundary per `SHARED-DATA-MODEL.md §2.3`:** M3 does **NOT** modify `contract_parser.py` `read_heading()` (that lands ONCE in M4 with `has_inline_body: bool` so `ARTICLE_TITLE_UNRESOLVED` never false-fires!).
- M3 adds ONLY the defensive work bound inside `app/engines/similarity.py` (`title_similarity`) and `app/engines/clause_aligner.py:134-137`:
  - Define `MAX_TITLE_LEVENSHTEIN_WORK = 65_536`.
  - When `a and b and a != b`:
    - If `len(a) * len(b) <= MAX_TITLE_LEVENSHTEIN_WORK`: compute exact character Levenshtein and charge `len(a) * len(b)` to `score_work` (unchanged for all normal titles `<= 256` chars!).
    - Else (`len(a) * len(b) > MAX_TITLE_LEVENSHTEIN_WORK`, e.g., 2.4 KB inline article): compute token-level Jaccard similarity on normalized words of `a` and `b`, charging `len(a) + len(b)` to `score_work`!
  - Result: 2.4 KB single-line contract (`F-22` / `dev_long_inline`) drops from `5,676,350 > 5,000,000` (HTTP 422) to `< 10,000` `score_work` (HTTP 200 in milliseconds) with zero false `ARTICLE_TITLE_UNRESOLVED` warnings!
  - **Note (`M3-7`):** M6's differential reference MUST be post-M3 (incorporating this `title_similarity` bound).

---

## 4. Verified Semantic & Priority Fixes (`F-03A`, `F-03C`, `F-08`, `F-10`; Resolves `M3-5`, `M3-6`, `M3-7`)

1. **`F-03A` (`app/engines/review_priority.py:70-73`):**
   - Guard verbatim-move branch: `if category == "MOVED" and not deltas:` sets `priority = "MEDIUM"` ONLY when `not critical and not high` (never downgrading `HIGH` cross-article moves / `AMBIGUOUS_ENTITY` / `TABLE`!), keeps `"VERBATIM_MOVE"` in `reasons`, and preserves `test_verbatim_move_is_medium`.
2. **`F-03C` (`app/engines/review_priority.py` + `app/engines/compact_alignment.py`, Resolves `M3-5`):**
   - Formatting-only downgrade to `LOW` applies **iff** `deltas` are all `not is_value_changed` **AND** every `word_changes` opcode on the row has **zero non-punctuation residue** outside formatting-only delta entities on BOTH old and new sides!
   - Specifically: for each opcode span `[s, e)` on side $x$, subtract all char ranges covered by formatting-only entity spans (including `money_spelled_raw` where matched), strip whitespace and punctuation (`.,;:!?()[]{}“”‘’"'–—-/`), and check whether any character remains.
   - Examples:
     - `"Giá là 100.000 đồng."` → `"Giá là 100.000 VND."`: residue is `"."` → stripped `""` → stays `LOW` (`FORMATTING_ONLY`)!
     - `"Giá là 100.000 đồng, (VAT)"` → `"Giá là 100.000 VND, (VAT)"`: stays `LOW`!
     - `"Bên A giao hàng giá 100.000 đồng."` → `"Bên B chấm dứt giá 100.000 VND."`: residue `"Bên A giao hàng"` / `"Bên B chấm dứt"` non-empty → `MEDIUM` (`TEXT_EDIT`)!
3. **`F-08` (`app/engines/entity_extractor.py:357-363`, Resolves `M3-6`):**
   - Before searching `before`/`after` context windows for `percentage_base`, `percentage_cap`, `percentage_trigger`:
     1. Normalize physical line wraps (`\r\n`, `\r`, `\n` → `" "`) so PDF line wrapping NEVER splits a sentence (`"Phạt 8% trên phần\nvi phạm"` → `"Phạt 8% trên phần vi phạm"`!).
     2. Truncate `before` after the last true sentence boundary and `after` at the first true sentence boundary: `;`, `!`, `?`, or `.` followed by whitespace/end **EXCLUDING** numeric decimals (`\d\.\d`) and Vietnamese/legal abbreviations (`TP.`, `TNHH.`, `CP.`, `Mr.`, `Ms.`, `Mrs.`, `Dr.`, `Stt.`, `STT.`, `Số.`, `v.v.`, `QĐ.`, `NĐ.`, `TT.`, `BLDS.`).
   - Tests: re-wrapped percentage clause + unrelated edit emits zero false `PERCENTAGE_CHANGE`; `"Phạt 8% tại TP. Hồ Chí Minh"` keeps full location; `"Phạt 8% phần vi phạm. Bên A gửi văn bản."` → `"...gửi email."` emits zero `PERCENTAGE_CHANGE`!
4. **`F-10` (`app/engines/entity_extractor.py:394-403`, `compact_alignment.py`, Resolves `M3-7`):**
   - Extract parent `ARTICLE` direct `MODALITY` entities **once per parent article** (using the existing `"bên phải"` party-noun guard!) and cache them in a dict `parent_modalities[article_id]` (`O(parent_len)` once per article, NOT `O(children * parent_len)`).
   - Child clauses inherit copies with `evidence_scope="INHERITED"`, `context_source_node_id=parent_id`, `char_start=0`, `char_end=0` WITHOUT charging against the child's `MAX_B3_ENTITIES_PER_NODE` cap.

---

## 5. Verification & Acceptance Criteria
1. **`tests/test_alignment_correctness.py`:**
   - All 5 modes of F-02 + F-19 matrix, including 370-layout sweep and 636 float-tie matrix sweep asserting **0 crossings**.
   - `audit_p02 F-02` (`lex=0.3355, s_local=0.4241`) and evidenced `0.55–0.59` clauses align as `MODIFIED` (`STAGE1_INTRA_CLAUSE`).
   - Unrelated / zero-content same-parent pairs (`0.55`, `0.59`) fall back conservatively to `DELETED`+`ADDED`.
   - Two weak locals (`0.40 + 0.40`) vs one strong cross-parent move (`0.70`) -> cross-parent move wins in Pass 1!
   - `F-22` 2.4 KB inline article completes in milliseconds with zero false `ARTICLE_TITLE_UNRESOLVED` warning.
   - `F-03A`, `F-03C` (sentence-final, comma-final, parenthesised formatting vs prose edit), `F-08` (re-wrapped PDF line + `TP. Hồ Chí Minh` + cross-sentence edit), `F-10` (cached parent modality + `"bên phải"` guard + no child cap charge).
   - Global safety-net invariant (`C-2`): recovered heavily-edited clause with unexplained number/negation change sets `needs_review=True`.
2. Full backend pytest + `14/14` Phase A compat + `27/27` benchmark harness (`--repeat 3`) + Claude Gate 6 `APPROVED`.
