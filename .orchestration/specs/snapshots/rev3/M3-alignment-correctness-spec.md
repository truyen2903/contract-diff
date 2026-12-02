# Technical Specification — Milestone 3 (`M3-ALIGN`, Revision 3): Single-Pass Joint F-02 + F-19 Alignment & Semantic Correctness

- **Phase:** AEDD Milestone 3 (depends on `M2`)
- **Governance:** Implements **`DEC-F02-20261201`** & User Directive §7 (*Alignment Safety*)
- **Already Verified Sound by Claude (DO NOT REWORK):**
  - **F-19** quantized primary + exact-numerator `position_similarity` + $L_2^2$ + key-agnostic `uncross` (`0/370` layouts, `0/194,040` matrices VERIFIED!)
  - **F-22** `title_similarity` scorer bound (`MAX_TITLE_LEVENSHTEIN_WORK = 65_536`; parser split stays in M4)
  - **F-03A** verbatim-move priority guard
  - **F-10** cached per-parent direct modality
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M3-1` (CRITICAL)**, **`M3-2` (CRITICAL)**, **`M3-3` (HIGH)**, **`M3-4` (LOW)**, and **`M2-3`** (polarity-safe F-03C residue)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. F-02 Redesign — Single-Pass Unified Recovery with Discriminative Content Gate & Severity Preservation (Resolves `M3-1`, `M3-2`, `M3-4`)

### 1.1 Why Two-Pass Recovery Failed (`M3-1`) and Why Syllable Counting Failed (`M3-2`)
1. **Greedy Pass-1 Stranding (`M3-1`):** On `u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05`, a hard two-pass split greedily locks `u1→v2` (`>= 0.60`) in Pass 1 and strands `u2`+`v1`, violating both `DEC-F02-20261201` ("never ignore competing candidates") and cross-pass monotonicity.
2. **Boilerplate-Syllable False Alignment (`M3-2`):** Whitespace syllable counting paired `"Bên A chịu trách nhiệm bảo mật dữ liệu khách hàng."` vs `"Bên A chịu trách nhiệm sửa chữa mái nhà xưởng."` because `"trách nhiệm"` alone supplied 2 syllables, turning a `DELETED+ADDED` **CRITICAL** pair into a `MODIFIED` **MEDIUM** pair!
3. **Dual-Scale Gap (`M3-4`):** Computing `LOCAL` and `ORPHAN` in separate maps caused `second_best_gap` to subtract scores from different formulas.

### 1.2 Exact Single-Pass Unified Recovery Objective (Solves `M3-1` AND `0.40+0.40 vs 0.70` Simultaneously!)
Keep Stage 1 intra-article `LOCAL` scores cached cleanly; when `recover()` releases uncertain local matches (`s_local < tau_high (0.65)` or `margin < delta_margin (0.08)`):

1. **Unified Eligibility Table over `(left, right)` (SINGLE matrix, SINGLE Hungarian solve, ONE quantized $L_2^2$ objective!):**
   For each `(u, v) in left × right`:
   - If `u` and `v` are **cross-parent** (different parent articles):
     - Score `s = lex(u, v)` (`position = None`); **eligible iff `s >= tau_orphan (0.60)`**.
   - If `u` and `v` are **same-parent** (same paired parent article):
     - If `lex(u, v) >= tau_orphan (0.60)`: **eligible** with score `s = max(lex, s_local)` (stage `STAGE1_INTRA_CLAUSE`).
     - Else (`lex < 0.60`): **eligible** with score `s = s_local` (`STAGE1_INTRA_CLAUSE`) **iff** `(u, v)` passes the **Discriminative Multi-Evidence Gate** (§1.3 below)!
2. **Exact Recovery Edge Penalty `alpha_rec = 0.25` (internal to `recover()` assignment only — does NOT modify `ALIGNMENT_CONFIG`!):**
   Solve **ONE** quantized $L_2^2$ assignment `solve_assignment(matrix, threshold=tau_min (0.40), alpha=0.25, ...)`!
   - **Mathematical Verification on ALL Adversarial Scenarios:**
     - **Scenario 1 (`M3-1`: `u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05`):**
       - `(u1→v1, u2→v2)` net weight = `(0.59 - 0.25) + (0.59 - 0.25) = 0.68`.
       - `(u1→v2)` alone net weight = `(0.61 - 0.25) = 0.36`.
       - **`0.68 > 0.36` → `(u1→v1, u2→v2)` wins cleanly! Zero stranded nodes, zero crossings!**
     - **Scenario 2 (`0.40 + 0.40` weak locals vs `0.70` cross-parent move):**
       - Two weak locals net weight = `(0.40 - 0.25) + (0.40 - 0.25) = 0.30`.
       - One strong cross-parent move net weight = `(0.70 - 0.25) = 0.45`.
       - **`0.45 > 0.30` → strong `0.70` cross-parent move wins cleanly!**
     - **Scenario 3 (`audit_p02 F-02`: `s_local = 0.4241`, single evidenced pair):**
       - Net weight = `(0.4241 - 0.25) = +0.1741 > 0` → **aligns as `MODIFIED` (`STAGE1_INTRA_CLAUSE`)!**
     - **Scenario 4 (Unified `second_best_gap`, resolves `M3-4`):** Every candidate in `recover()` lives in ONE unified `recovery_scores[u][v]` table on the exact same score scale, so `alternatives()` and `second_best_gap` compare directly comparable scores!
     - **Scenario 5 (F-19 monotonicity preserved):** Because `t_2` operates on the single unified quantized matrix with key-agnostic `uncross`, cross-pass inversions are mathematically impossible!

### 1.3 Discriminative Multi-Evidence Gate & Priority Monotonicity (Resolves `M3-2` CRITICAL & User §7)
A same-parent pair `(u, v)` with `lex < tau_orphan (0.60)` is eligible for recovery **ONLY IF ALL 3 conditions hold**:
1. **Score floor:** `s_local >= tau_min (0.40)` AND `lex >= 0.30`.
2. **Boilerplate-Stripped Distinctive Content Evidence (`M3-2`):**
   - Strip closed Vietnamese legal scaffold phrases (`_VI_LEGAL_SCAFFOLD_PHRASES`: `bên a`, `bên b`, `các bên`, `chịu trách nhiệm`, `có trách nhiệm`, `có nghĩa vụ`, `có quyền`, `có quyền và nghĩa vụ`, `thực hiện`, `cam kết`, `bảo đảm`, `đảm bảo`, `tuân thủ`, `thỏa thuận`, `thống nhất`, `liên quan đến`, `trong trường hợp`, `theo quy định`, `của hợp đồng`, `nội dung hợp đồng`) AND `_VI_LEGAL_STOPWORDS` from both bodies, yielding distinctive word sets $D(u), D(v)$ and distinctive word TF-IDF cosine $\cos_w^{\text{dist}}(u, v)$ computed over the fitted word IDF weights!
   - Require:
     - **Distinctive IDF-weighted word similarity $\cos_w^{\text{dist}}(u, v) \ge 0.25$**, **AND**
     - **At least 2 shared distinctive non-boilerplate words** ($|D(u) \cap D(v)| \ge 2$) **WITH** at least 1 shared distinctive word having $\text{IDF}(w) \ge \text{median\_idf}$ (or shared non-boilerplate `MONEY`/`DURATION`/`DATE`/`PERCENTAGE` domain anchor with matching predicate!).
   - **Verification on `M3-2` Counterexample:**
     `"Bên A chịu trách nhiệm bảo mật dữ liệu khách hàng."` vs `"Bên A chịu trách nhiệm sửa chữa mái nhà xưởng."`
     - After stripping scaffold `"bên a chịu trách nhiệm"`: $D(u) = \{\text{bảo, mật, dữ, liệu, khách, hàng}\}$, $D(v) = \{\text{sửa, chữa, mái, nhà, xưởng}\}$.
     - $|D(u) \cap D(v)| = 0$, $\cos_w^{\text{dist}} = 0.00 < 0.25$ → **REJECTED! Stays `DELETED` + `ADDED`!**
   - **Verification on `audit_p02 F-02`:**
     `"Bên mua thanh toán 100.000.000 đồng tiền mặt tại văn phòng Hà Nội."` vs `"Bên mua thanh toán 150.000.000 đồng chuyển khoản qua ngân hàng Vietcombank."`
     - Distinctive shared tokens `{"mua", "thanh", "toán", "đồng"}` = `4 >= 2` + high IDF + shared `MONEY` anchor → **PASSES! Aligns as `MODIFIED` (`CRITICAL` via `MONEY_CHANGE`)!**
3. **Severity Preservation Invariant (User §7 & `M3-2`):**
   - For any clause pair recovered with `s_local < tau_high (0.65)`:
     - Always attach `AMBIGUOUS_CLAUSE_ALIGNMENT` (`needs_review = True`) when `second_best_gap < delta_margin (0.08)` OR `lex < 0.50`.
     - **Priority floor (`M3-2`):** A recovered clause pair with `lex < 0.50` MUST have `review_priority` at least `"HIGH"` (matching `CLAUSE_OR_TABLE_ADD_DELETE` severity — never downgrading an ambiguous heavy rewrite below `HIGH`, and if either side contains an unmatched `MODALITY`/`MONEY`/`PERCENTAGE` entity, `entity_delta` ALREADY elevates to `"CRITICAL"`!).

---

## 2. F-19 (Preserved — Approved), F-22 Bound (Preserved — Approved), F-03A/C, F-08, F-10

1. **F-19:** Exact-numerator `position_similarity`, `Q = 10**9` quantization, exact integer $t_2(i, j) = M^2 - (x_i - y_j)^2$, key-agnostic `1e-12` `uncross()`, authorized L2² oracle update in `experiments/reference_labels.py` & `tests/test_assignment.py:23-35`. *(Note: empirical 0/370 and 0/194,040 sweeps are verification evidence alongside the algebraic proof `2(x_2-x_1)(y_2-y_1) > 0`, not a claim of universal non-quantization equivalence beyond `1e-9`.)*
2. **F-22 Scorer Bound:** `MAX_TITLE_LEVENSHTEIN_WORK = 65_536` in `similarity.title_similarity` (zero `contract_parser.py` edits in M3).
3. **F-03A & F-10:** Preserved verbatim from Revision 2 (approved by Claude).
4. **F-03C (Polarity-Safe Residue, Resolves `M2-3`):** Residue comparison strips ONLY benign sentence/clause punctuation `. , ; : ! ? “ ” ‘ ’ " '` — **NEVER** stripping `(` `)` or sign chars `+ - − – ±` adjacent to digits, and requires `change_guard` warnings empty!
5. **F-08 (Abbreviation-Aware Capture Boundary, Resolves `M3-3` HIGH):**
   - Replace `re.search(r"\btrên\s+([^,.;]+)", ...)` (lines 359–363 of `entity_extractor.py`) with a dedicated helper `_extract_clause_phrase(text, keyword_pattern)` that:
     1. Collapses `\r\n`/`\r`/`\n` to `" "` first (PDF line-wrap invariance).
     2. Captures forward from the keyword up to the first true clause/sentence boundary (`,`, `;`, `!`, `?`, or `.` ONLY when NOT inside a decimal `\d\.\d` AND NOT immediately after an abbreviation in `{TP., Q., P., TNHH., CP., v.v., Stt., STT., Số., Mr., Ms., Mrs., Dr., QĐ., NĐ., TT., BLDS.}`!).
   - Verification (`M3-3`):
     - `"Phạt 8% trên doanh thu tại TP. Hồ Chí Minh."` → `percentage_base == "doanh thu tại TP. Hồ Chí Minh"`!
     - `"Phạt 8% trên doanh thu tại Q. 1."` → `percentage_base == "doanh thu tại Q. 1"`!
     - `"Phạt 8% trên phần\nvi phạm"` → `"phần vi phạm"`!
     - `"Phạt 8% trên phần vi phạm. Bên A gửi văn bản."` → `"...gửi email."`: zero false `PERCENTAGE_CHANGE`!

---

## 3. Verification & Acceptance Criteria
1. **`tests/test_alignment_correctness.py`:**
   - Exact brute-force oracle test of the single-pass recovery objective across exhaustive 2×2 and 3×3 score grids in `[0.40, 0.70]` (incl. `u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05` AND `0.40+0.40` vs `0.70`) (`M3-1`).
   - Labeled set of related vs unrelated same-article Vietnamese clauses (incl. `"Bên A chịu trách nhiệm bảo mật dữ liệu khách hàng."` vs `"Bên A chịu trách nhiệm sửa chữa mái nhà xưởng."` staying `DELETED+ADDED`, AND `audit_p02 F-02` aligning as `MODIFIED CRITICAL`) + priority monotonicity assertions (`M3-2`).
   - `second_best_gap` single-scale assertion on recovered pairs (`M3-4`).
   - 5-mode F-02 + F-19 verification matrix (`0/370` layouts, `0/636+` float-tie matrices).
   - `F-08` tests for `TP. Hồ Chí Minh`, `Q. 1`, re-wrapped PDF line, and cross-sentence edit (`M3-3`).
   - `F-03C` polarity-safe test (`Số dư (5 triệu đồng) → 5 triệu VND` stays flagged, `100.000 đồng. → 100.000 VND.` stays `LOW`).
   - `tests/test_safety_invariants.py` (`S1`–`S7`) + full pytest + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
