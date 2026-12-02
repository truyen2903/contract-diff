# Technical Specification — Milestone 3 (`M3-ALIGN`, Revision 5): Single-Pass Joint F-02 + F-19 Alignment, Risk Preservation & Semantic Correctness

- **Revision ID:** `rev5`
- **Previous Revision:** `.orchestration/specs/snapshots/rev4/M3-alignment-correctness-spec.md` (`0636c12116bf`)
- **Depends On:** `M2` (`P2.a`, APPROVED)
- **Governance:** Implements **`DEC-F02-20261201`** & **`DEC-RISK-PRESERVATION-20261201`** (Invariant **S8**, `SHARED-DATA-MODEL.md` Rev 4 §3, LOCKED `7e3308682434`)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 5
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (micro-delta re-review by Claude Code on `R4-M3-1` ONLY)
- **Change Log (Rev 4 → Rev 5):**
  - Resolves **`R4-M3-1` (HIGH — Production Unpaired `P_base` Definition & Test):** Fixed §1.3 step 1 to compute `P_base(u, v)` via the EXACT unpaired production path — passing non-empty whole-node `delete`/`insert` opcodes into `pair_entities(old_entities, [], del_op)` / `pair_entities([], new_entities, add_op)` (avoiding `entity_delta.py:76` empty-changes short-circuit!) and feeding those `deltas` into `classify_pair` (never `deltas=[]`, which missed `CRITICAL` modality/money rows!). Corrected the `"Công ty Minh Long ... bảo mật ..."` worked example (`P_base = CRITICAL` → stays **`CRITICAL`**, never `HIGH`/`MEDIUM`) and strengthened §5 to assert `paired.review_priority >= max(unpaired_deleted_priority, unpaired_added_priority)` produced by the pipeline on a multi-clause corpus where the gate genuinely admits the pair! Also noted `N4-7` recall limitation on tiny 2-clause corpora.
- **Preserved Already-CLOSED Items:** `M3-1` (`0/60,000`), `M3-3`, `M3-4`, `R3-X1`, `N-M3-1`, `F-19` (`0/370` & `0/194,040`), `F-22` bound, `F-03A`, `F-03C`, `F-08`, `F-10`.

---

## 1. F-02 — Single-Pass Unified Recovery with Discriminative Gate & S8 Risk Preservation (`DEC-F02-20261201`, `M3-1`, `M3-2`, `M3-4`)

### 1.1 Exact Single-Pass Unified Recovery Objective (`M3-1` — VERIFIED 0/60,000 by Claude!)
Preserve Stage 1 intra-article `LOCAL` scores cached cleanly in `self.local_scores[u][v]` (never overwritten by `ORPHAN`). When `MatchingLevel.recover()` releases uncertain local matches (`s_local < tau_high (0.65)` or `s_local - runner_up < delta_margin (0.08)`):

1. **Unified Eligibility Table over `(left, right)` (ONE matrix, ONE Hungarian solve, ONE quantized $L_2^2$ objective, ONE `recovery_scores` scale for `second_best_gap` — `M3-4`):**
   For each `(u, v) in left × right`:
   - **Cross-parent (`parent(u) != paired_parent(v)`):**
     - Score `s = lex(u, v)` (`position = None`); **eligible iff `s >= tau_orphan (0.60)`** (stage `STAGE2_ORPHAN_CLAUSE`).
   - **Same-parent (`parent(u) == paired_parent(v)`):**
     - If `lex(u, v) >= tau_orphan (0.60)`: **eligible** with score `s = max(lex, s_local)` (stage `STAGE1_INTRA_CLAUSE`).
     - Else (`lex < 0.60`): **eligible** with score `s = s_local` (stage `STAGE1_INTRA_CLAUSE`, marked `via_recovery_gate = True`) **iff** `(u, v)` passes §1.2 Discriminative Multi-Evidence Gate!
2. **Exact Recovery Edge Penalty `alpha_rec = 0.25` (internal to `recover()` only; does NOT alter `ALIGNMENT_CONFIG`):**
   Solve ONE quantized $L_2^2$ assignment `solve_assignment(matrix, threshold=tau_min (0.40), alpha=0.25, ...)`:
   - `M3-1` (`u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05`): `(0.59-0.25)*2 = 0.68 > 0.36 = (0.61-0.25)` → `(u1→v1, u2→v2)` wins!
   - Cross-parent move (`0.40+0.40` vs `0.70`): `(0.70-0.25) = 0.45 > 0.30 = (0.40-0.25)*2` → `0.70` cross-parent move wins!
   - `audit_p02 F-02` (`s_local=0.4241`): `(0.4241-0.25) = +0.1741 > 0` → aligns as `MODIFIED`!
   - **Disclosed additive-objective property (`N-M3-2`):** Under any additive edge objective with `alpha_rec = 0.25`, two moderate gate pairs (`0.62 + 0.62`, net `0.74`) can outscore one single high cross-parent move (`0.95`, net `0.70`); this is an inherent property of additive maximum-weight bipartite matching and is explicitly disclosed.
3. **Retained competition pass:** Score `(final_unmatched_left, fixed_new)` and `(fixed_old, final_unmatched_right)` under `ORPHAN` so `alternatives()` and `second_best_gap` remain exact on the single unified `recovery_scores` scale.

### 1.2 Discriminative Content Gate & Exact Enumerated Stopword/Scaffold Lists (`M3-2`)
A same-parent pair `(u, v)` with `lex < tau_orphan (0.60)` is eligible (`via_recovery_gate = True`) **iff ALL hold:**
1. **Score floor:** `s_local >= tau_min (0.40)` AND `lex >= 0.30`.
2. **Closed Enumerated Stopword & Scaffold Sets (shared identically with M7):**
   - `_VI_LEGAL_STOPWORDS` (47 words):
     `{"bên", "hợp", "đồng", "của", "và", "các", "theo", "quy", "định", "trong", "tại", "với", "cho", "về", "là", "có", "này", "đó", "được", "phải", "sẽ", "nếu", "khi", "hoặc", "hay", "từ", "đến", "kể", "ngày", "như", "sau", "trên", "dưới", "để", "do", "bởi", "một", "những", "mọi", "toàn", "bộ", "nội", "dung", "điều", "khoản", "việc", "thực"}`
   - `_VI_LEGAL_SCAFFOLD_PHRASES` (22 phrases, stripped on token-sequence boundaries before word extraction):
     `("bên a", "bên b", "bên mua", "bên bán", "các bên", "chịu trách nhiệm", "có trách nhiệm", "có nghĩa vụ", "có quyền và nghĩa vụ", "có quyền", "thực hiện", "cam kết", "bảo đảm", "đảm bảo", "tuân thủ", "thỏa thuận", "thống nhất", "liên quan đến", "trong trường hợp", "theo quy định", "của hợp đồng", "nội dung hợp đồng")`
3. **Distinctive Content Check:**
   - Compute distinctive word sets $D(u), D(v)$ and distinctive word IDF cosine $\cos_w^{\text{dist}}(u, v)$ over the fitted word IDF weights after removing `_VI_LEGAL_SCAFFOLD_PHRASES` and `_VI_LEGAL_STOPWORDS`.
   - Require $\cos_w^{\text{dist}}(u, v) \ge 0.25$ **AND** $|D(u) \cap D(v)| \ge 2$ **AND** at least 1 shared word in $D(u) \cap D(v)$ has $\text{IDF}(w) \ge \text{median\_idf}$ (or shared non-boilerplate `MONEY`/`DURATION`/`DATE`/`PERCENTAGE` entity category).
   - **Honest Disclosure (`M3-2`, `N4-7`):** Because Vietnamese party/entity proper names (e.g., `"Công ty Minh Long"`, `"Nhà thầu"`) are not closed stopwords, two unrelated clauses in the same article naming the same company/contractor can pass this lexical gate. Additionally, in very small 2-clause corpora, shared words may fall below `median_idf` so admission relies on the shared-entity alternative (a conservative recall bound; `N4-7`). Safety against risk downgrade on ANY admitted pair is **guaranteed by §1.3 Invariant S8 below**, NOT by claiming a perfect semantic classifier!

### 1.3 Mandatory Risk Preservation Rule (`DEC-RISK-PRESERVATION-20261201`, Invariant S8 — Resolves `M3-2` & `R4-M3-1`!)
For **EVERY** paired row admitted via the F-02 recovery gate (`lex < tau_orphan (0.60)`, regardless of whether `lex` is `0.35`, `0.42`, or `0.55`!):
1. Compute unpaired baseline priority using the **EXACT production unpaired path** (crucial: `classify_pair` elevates `CRITICAL` through `deltas`, AND `entity_delta.pair_entities` short-circuits to `[]` if `changes` is empty, so pass the synthetic whole-node `delete`/`insert` opcode just like `add_local_changes` does!):
   ```python
   del_op = [{"type": "delete", "old_span": {"start": 0, "end": len(u["own_text"])}, "new_span": None}]
   add_op = [{"type": "insert", "old_span": None, "new_span": {"start": 0, "end": len(v["own_text"])}}]
   del_deltas = pair_entities(old_entities, [], del_op)
   add_deltas = pair_entities([], new_entities, add_op)
   p_del = classify_pair("DELETED", u["node_type"], False, [], del_deltas, old_entities, [])["review_priority"]
   p_add = classify_pair("ADDED", v["node_type"], False, [], add_deltas, [], new_entities)["review_priority"]
   p_base = max_priority(p_del, p_add)
   ```
2. Enforce **Priority Monotonicity:**
   $$\text{row.review\_priority} = \max(\text{row.review\_priority},\; P_{\text{base}}(u, v))$$
   *(When `P_base == "CRITICAL"` elevates the row to `"CRITICAL"`, also add `"CRITICAL_PRIORITY_CHANGE"` to `row.warnings` and `row.review_reasons` so `alignment.py` validation invariants hold cleanly!)*
   - `"Công ty Minh Long chịu trách nhiệm bảo mật..."` vs `"...sửa chữa mái..."` (modality/obligation entity present in unpaired production path): `P_base = CRITICAL` → row stays **`CRITICAL`** (NEVER drops to `HIGH` or `MEDIUM`!).
   - Non-modality / non-money unrelated clause pair (`P_base = HIGH`): row stays **`HIGH`** (NEVER drops to `MEDIUM`!).
   - Two unrelated clauses with equal amounts (`5 triệu đồng` deleted in old, `5 triệu đồng` added in new): `P_base = CRITICAL` → row stays **`CRITICAL`** (NEVER drops to `HIGH` or `MEDIUM`!).
   - `audit_p02 F-02` (`100M → 150M`): `P_sem = CRITICAL`, `P_base = CRITICAL` → **`CRITICAL`**!
3. Always attach **`AMBIGUOUS_CLAUSE_ALIGNMENT`** to `row.warnings` and `row.review_reasons`, and guarantee **`row.needs_review = True`**!

### 1.4 Authorized Legacy Test Updates (`DEC-F02-20261201`)
1. `tests/test_clause_aligner.py:222` (`test_weak_local_edge_is_not_resurrected_below_orphan_threshold`): preserve zero-content refusal (`u` vs `v`) + add companion evidenced Vietnamese clause recovery test (`0.55`, `0.59`, `0.4241`).
2. `tests/test_clause_aligner.py:206` (`test_orphan_component_overflow_and_local_fallback`): preserve overflow test + verify zero-content fallback vs evidenced recovery.
3. `tests/test_assignment.py:23-35` & `experiments/reference_labels.py`: update `assignment_objective` tie formula from L1 to exact L2² `(a*b)^2 - (p*b - q*a)^2`.
4. Zero other existing tests may be weakened or modified.

---

## 2. F-19 — Exact Quantized Primary + $L_2^2$ Tie-Breaker + Key-Agnostic `uncross` (Complete Self-Contained Spec — `R3-X1` Restored)

1. **Exact-numerator `position_similarity` (`app/engines/similarity.py`):**
   ```python
   def position_similarity(i: int, m: int, j: int, n: int) -> float:
       a, b = max(m - 1, 1), max(n - 1, 1)
       return 1.0 - abs(i * b - j * a) / (a * b)
   ```
   *(Eliminates `1.1e-16` IEEE-754 drift between equal fractions like `|0/3 - 1/3|` and `|1/3 - 2/3|`.)*
2. **Quantized Integer Primary Weight + Exact Integer $L_2^2$ Tie-Breaker (`app/engines/assignment.py`):**
   - Let `SCORE_QUANT = 10 ** 9`, `q_val = round(value * SCORE_QUANT)`, `q_alpha = round(alpha * SCORE_QUANT)`.
   - Let $a = \max(\text{old\_len} - 1, 1)$, $b = \max(\text{new\_len} - 1, 1)$, $M = a \cdot b$.
   - For component row $i$ with original position $p_i = \text{old\_pos}[i]$ and column $j$ with $q_j = \text{new\_pos}[j]$:
     $$x_i = p_i \cdot b,\quad y_j = q_j \cdot a,\quad t_2(i, j) = M^2 - (x_i - y_j)^2 \in [0, M^2].$$
   - Let `base = size * (M * M) + 1` (exact arbitrary-precision Python `int`).
   - Primary edge weight `w_q = q_val - q_alpha` (strictly positive since `value >= threshold > alpha`).
   - Total integer weight: `w_total(i, j) = w_q * base + t_2(i, j)`.
   - **Strict Supermodularity Proof:** For any $x_1 < x_2$ and $y_1 < y_2$:
     $$(t_2(1, 1) + t_2(2, 2)) - (t_2(1, 2) + t_2(2, 1)) = 2(x_2 - x_1)(y_2 - y_1) > 0.$$
   - **Lexicographic Optimality:** $\sum_{k=1}^{\text{size}} t_2(i_k, j_k) \le \text{size} \cdot M^2 < \text{base}$, so $t_2$ never alters any quantized primary optimum.
3. **Key-Agnostic Equal-Weight `uncross()` (`app/engines/assignment.py`):**
   - Across ALL matched pairs `(i < k, j > l)` regardless of `old_keys`/`new_keys`, whenever both swap edges `(i, l)` and `(k, j)` are eligible and `abs((raw[i][l] + raw[k][j]) - (raw[i][j] + raw[k][l])) <= 1e-12`, uncross `(i, l), (k, j)` (defensively closing `.5e-9` quantization midpoint straddles!).

---

## 3. F-22 Scorer Bound Only (Self-Contained — Zero `contract_parser.py` Edits in M3)

- Define `MAX_TITLE_LEVENSHTEIN_WORK = 65_536` in `app/engines/similarity.py` (`title_similarity`) and `app/engines/clause_aligner.py:134-137`.
- When `a and b and a != b`:
  - If `len(a) * len(b) <= MAX_TITLE_LEVENSHTEIN_WORK`: run exact character Levenshtein and charge `len(a) * len(b)` to `score_work` (unchanged for normal titles `<= 256` chars!).
  - Else (`len(a) * len(b) > MAX_TITLE_LEVENSHTEIN_WORK`): compute normalized word-token Jaccard similarity on `a` and `b`, charging `len(a) + len(b)` to `score_work`.
- Inline article heading splitting (`has_inline_body`) lands ONCE in M4.

---

## 4. Semantic & Priority Fixes (`F-03A`, `F-03C`, `F-08`, `F-10` — Full Self-Contained Spec, `R3-X1` Restored)

1. **`F-03A` (`app/engines/review_priority.py:70-73`):**
   - Guard verbatim-move branch: `if category == "MOVED" and not deltas:` sets `priority = "MEDIUM"` **ONLY when `not critical and not high`** (never downgrading `HIGH` cross-article moves, `AMBIGUOUS_ENTITY`, or `TABLE`!), retains `"VERBATIM_MOVE"` in `reasons`, preserves `test_verbatim_move_is_medium`.
2. **`F-03C` (`app/engines/review_priority.py` & `compact_alignment.py`):**
   - Formatting-only downgrade to `LOW` applies **iff** `deltas` are all `not is_value_changed`, `change_guard` warnings are empty, **AND** every `word_changes` opcode on both sides has zero non-formatting residue outside formatting-only entity spans (including matched `money_spelled_raw`), stripping ONLY benign sentence punctuation `. , ; : ! ? “ ” ‘ ’ " '` — **NEVER** stripping `(` `)` or sign chars `+ - − – ±` adjacent to digits!
3. **`F-08` (`app/engines/entity_extractor.py:357-363`, Resolves `M3-3` & `N-M3-1`):**
   - Replace `re.search(r"\btrên\s+([^,.;]+)", ...)` with `_extract_clause_phrase(text, keyword_pattern)`:
     1. Normalize `\r\n`, `\r`, `\n` → `" "` first (PDF wrap invariance).
     2. Scan forward from keyword to the first true clause/sentence boundary (`,`, `;`, `!`, `?`, or `.` ONLY when NOT inside a decimal `\d\.\d` AND NOT immediately after a **case-insensitive** abbreviation in `_VI_ABBREVIATIONS = {"tp.", "q.", "p.", "tnhh.", "cp.", "v.v.", "stt.", "số.", "mr.", "ms.", "mrs.", "dr.", "qđ.", "nđ.", "tt.", "blds."}`!).
     - Handles `TP. Hồ Chí Minh`, `Tp. Hồ Chí Minh` (`N-M3-1`!), `Q. 1`, `P. Bến Nghé`, re-wrapped `"phần\nvi phạm"`, and truncates cleanly at real sentence boundaries!
4. **`F-10` (`app/engines/entity_extractor.py:394-403` & `compact_alignment.py`):**
   - Extract parent `ARTICLE` direct `MODALITY` entities **once per parent article** (preserving the `"bên phải"` party-noun guard!), cache in `parent_modalities[article_id]` (`O(parent_len)` once per article).
   - Child clauses inherit copies with `evidence_scope="INHERITED"`, `context_source_node_id=parent_id`, `char_start=0`, `char_end=0` WITHOUT charging against `MAX_B3_ENTITIES_PER_NODE`.

---

## 5. Complete Verification & Acceptance Criteria

1. **`tests/test_alignment_correctness.py`:**
   - Single-pass recovery brute-force oracle on 2×2 & 3×3 score grids (`M3-1`: `0.59+0.59 vs 0.61`, `0.40+0.40 vs 0.70`, `0.4241`).
   - **S8 Priority Monotonicity Test (`M3-2`, `R4-M3-1`):**
     - Embed `"Công ty Minh Long ... bảo mật ..."` vs `"... sửa chữa mái ..."`, `"Nhà thầu ... bảo hiểm ..."` vs `"... dọn vệ sinh ..."`, a non-modality/non-money party-name pair, and an equal-amount (`5 triệu đồng`) unrelated clause pair inside a **multi-clause corpus (6+ clauses)** so the median-IDF condition is genuinely exercised and the F-02 recovery gate ACTUALLY admits the pairs!
     - Assert for EVERY gate-admitted pair (`via_recovery_gate == True`): `paired.review_priority >= max(unpaired_del_priority, unpaired_add_priority)` where `unpaired_del_priority` and `unpaired_add_priority` are computed by running the actual production pipeline on those exact clauses unpaired (specifically: `"Công ty Minh Long ... bảo mật ..."` stays **`CRITICAL`**, NEVER `HIGH` or `MEDIUM`; equal-amount pair stays **`CRITICAL`**; non-modality pair stays **`>= HIGH`**), AND `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review=True` are present!
     - Verify `"Bên A chịu trách nhiệm bảo mật..."` vs `"...sửa chữa mái..."` stays `DELETED+ADDED`; verify `audit_p02 F-02` aligns `MODIFIED CRITICAL`.
   - Single-scale `second_best_gap` assertion (`M3-4`).
   - **Mandatory 5-mode F-02 + F-19 matrix:** baseline reference, F-02 only, F-19 only (500-case L2² oracle), joint F-02+F-19 (`n=3` duplicates), and adversarial sweeps (`0/370` layouts & `0/636+` float-tie matrices).
   - `F-22` 2.4 KB inline article `< 10k` `score_work` with zero false `ARTICLE_TITLE_UNRESOLVED`.
   - `F-03A`, `F-03C` (polarity-safe `(5 triệu đồng) → 5 triệu VND` vs `100.000 đồng. → 100.000 VND.`), `F-08` (`TP.`, `Tp.`, `Q. 1`, re-wrap, cross-sentence), `F-10` (cached parent modality + `"bên phải"` guard + no child cap charge).
   - `tests/test_safety_invariants.py` (`S1`–`S8`) + full pytest + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
