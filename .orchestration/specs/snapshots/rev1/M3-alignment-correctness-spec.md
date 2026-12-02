# Technical Specification — Milestone 3: Alignment & Semantic Correctness (F-02, F-19, F-22 + Verified F-03A/C, F-08, F-10)

- **Phase:** AEDD Milestone 3 (Alignment Correctness; depends on P2.a)
- **Resolves:** `F-02` (critical), `F-19` (high), `F-22` (high), `F-03A` (high), `F-03C` (high), `F-08` (medium), `F-10` (low) — **all 7 runtime-reproduced** on `aedd/integration`
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION

---

## 1. Mathematical Specifications & Proofs

### 1.1 F-02 (Critical) — Preserve Same-Parent `LOCAL` Scores During `MatchingLevel.recover()`

- **Location:** `app/engines/clause_aligner.py:143-220`
- **Verified failure:** In `recover()` (lines 205–216), any `LOCAL` clause match with $s_{\text{local}} < \tau_{\text{high}}\,(0.65)$ or gap $< \delta_{\text{margin}}\,(0.08)$ is deleted from `self.matches` so it can compete globally against cross-parent clauses. Line 216 then calls `self.assign(left, right, ORPHAN)`. Line 164 checks:
  ```python
  if v in self.scores[u] and (stage != ORPHAN or self.scores[u][v][3] == ORPHAN):
      continue
  ```
  Because cached same-parent entries have stage `LOCAL != ORPHAN`, line 164 **overwrites** them with `position = None`, `score = lex`, `threshold = tau_orphan (0.60)`, `stage = ORPHAN`. Every same-parent clause with $0.40 \le s_{\text{local}} < 0.65$ and $\text{lex} < 0.60$ is permanently destroyed into `DELETED` + `ADDED`.
- **Mathematical fix:**
  - When `stage == ORPHAN` and `(u, v)` is already cached with stage `LOCAL` (which by construction exists **iff** `old[u]["parent_id"]` and `new[v]["parent_id"]` are paired articles!), **do NOT overwrite** `self.scores[u][v]`:
    ```python
    if v in self.scores[u] and (stage != ORPHAN or self.scores[u][v][3] in (LOCAL, ORPHAN)):
        continue
    ```
    And update `cached` count at line 149 consistently:
    ```python
    cached = sum(
        sum(1 for v in right_ids.intersection(self.scores[u])
            if self.scores[u][v][3] == stage or (stage == ORPHAN and self.scores[u][v][3] == LOCAL))
        for u in left
    )
    ```
- **Invariants verified:**
  1. Cross-parent pairs `(u, v)` were NEVER scored in `LOCAL`, so they are scored in `ORPHAN` with `position = None` and `threshold = tau_orphan (0.60)`.
  2. Same-parent pairs `(u, v)` retain `(s_local, lex >= tau_lex_floor, tau_min, LOCAL)` — so they can still lose to a higher-scoring cross-parent `ORPHAN` candidate ($\ge 0.60$) during global assignment, OR be re-selected as `STAGE1_INTRA_CLAUSE` when no cross-parent candidate beats them!
  3. Schema invariant `alignment.py:302` (`STAGE1_INTRA_CLAUSE` requires `parent_status == "SAME"`) holds identically because `LOCAL` entries exist strictly for same-parent pairs.
  4. `pairs` budget is no longer double-charged for already-scored same-parent pairs.
  5. **Complexity:** strictly reduces work; preserves exact score formulas and thresholds (`tau_min=0.40`, `tau_orphan=0.60`, `tau_high=0.65`, `delta_margin=0.08`).

---

### 1.2 F-19 (High) — Strictly Supermodular Tie-Breaker & General Uncrossing in `solve_assignment`

- **Location:** `app/engines/assignment.py:75-95, 136-150`
- **Verified failure:** $L_1$ tie-breaker $t_1(i, j) = ab - |p_i b - q_j a|$ is only weakly supermodular: whenever $q_1/b \le p_1/a \le q_2/b \le p_2/a$ (shifted duplicate edited clauses, e.g. `[1,2] → [0,1]`), uncrossed and crossed matchings have identical total $L_1$ tie-breaker; `hungarian()`'s strict `<` yields the crossed matching, and `uncross()` skips it because `old_keys[u] != new_keys[v]` after identical edits.
- **Mathematical formulation ($L_2^2$ exact integer tie-breaker):**
  Define normalized scaled positions $x_i = \text{old\_pos}[i] \cdot b$ and $y_j = \text{new\_pos}[j] \cdot a$, with $M = a \cdot b$.
  Define the integer tie-breaker:
  $$t_2(i, j) = M^2 - (x_i - y_j)^2 \in [0, M^2].$$
  Set primary weight multiplier `base = size * (M * M) + 1` (Python exact arbitrary-precision `int`; for `size <= 256, M <= 3000^2`, `base < 2.1e16`, exact integer ops take nanoseconds).
- **Theorem (Strict Supermodularity & Order Preservation):**
  For any $x_1 < x_2$ and $y_1 < y_2$:
  $$\big(t_2(1, 1) + t_2(2, 2)\big) - \big(t_2(1, 2) + t_2(2, 1)\big) = 2 (x_2 - x_1)(y_2 - y_1) > 0.$$
  *Corollary 1:* For ANY two pairs with identical primary similarity sums $w(1,1)+w(2,2) = w(1,2)+w(2,1)$ (whether identical unchanged nodes, identical edited duplicates, or equally scored pairs), the monotonic uncrossed matching $(1,1),(2,2)$ achieves **strictly higher** total objective than the crossed matching $(1,2),(2,1)$.
  *Corollary 2:* Because $\sum_{k=1}^{\text{size}} t_2(i_k, j_k) \le \text{size} \cdot M^2 < \text{base}$, the tie-breaker can **never** alter the primary maximum-weight similarity sum (exact lexicographic optimality).
- **Defensive `uncross()` generalization:** Keep `uncross()` as a post-check comparing primary weights (or `weights[i][l] + weights[k][j] == weights[i][j] + weights[k][l]`): with strictly supermodular $t_2$, any crossing with equal primary weight already has strictly lower total weight, so `hungarian()` cannot return a crossed optimum on equal-similarity pairs; keep `uncross` for any residual exact tie with identical primary+tie weights across arbitrary keys.
- **Complexity:** $O(n^3)$ Hungarian unchanged; zero extra asymptotic cost; 100% deterministic.

---

### 1.3 F-22 (High) — Bounded Inline Heading Title & Safe `title_similarity`

- **Location:** `app/parsers/contract_parser.py:69-79`, `app/engines/clause_aligner.py:134-137`, `app/engines/similarity.py:89-106`
- **Verified failure:** `read_heading()` stores the entire remainder of an inline line (`Điều 1. <2.4KB text>`) in `heading["title"]` with no length cap, unlike 2-line `is_title_line()` (`len(text) <= 120`). When edited, `clause_aligner.py:135` computes `title_work = len(a) * len(b) = 5,676,350 > MAX_SCORE_WORK (5,000,000)` → HTTP 422 on a 2.4 KB contract!
- **Root-cause fix (two complementary defenses):**
  1. **Parser title length discipline (`contract_parser.py:69-78`):** A single-line inline `Điều N. <rest>` only sets `heading["title"]` when `<rest>` looks like a title rather than a full paragraph body — specifically:
     - Check existing `tests/test_contract_parser.py` to preserve 100% of existing title expectations!
     - If `len(tail) > MAX_INLINE_TITLE_CHARS` (e.g. `120` chars — matching `is_title_line` line 169! — or check if any existing test has an inline title > 120 chars; if so, split at first sentence break / colon within 120 chars or treat long multi-sentence remainder as body, setting `title = None` while keeping 100% of the text in `own_text`!).
     - **Important invariant:** `own_text` NEVER loses a single character; only `heading["title"]` is `None` (just like an untitled article whose body starts on the same line), so `body_start()` still starts right after `Điều 1.` and full lexical scoring covers 100% of the text!
  2. **Defensive `title_similarity` bound (`clause_aligner.py:134-137`, `similarity.py:89-106`):** Even if a caller injects nodes directly into `align_documents` with long `title` strings (`len > 256`), cap character-Levenshtein or fall back to token-level Jaccard/Levenshtein when `len(a) * len(b) > MAX_TITLE_LEVENSHTEIN_WORK` (e.g. `65_536`), charging actual work performed instead of blowing up $O(L^2)$.

---

### 1.4 Verified Semantic & Priority Defects (F-03A, F-03C, F-08, F-10)

1. **F-03A (`app/engines/review_priority.py:70-73`):**
   - Currently `if category == "MOVED" and not deltas: priority = "MEDIUM"` runs unconditionally AFTER `if critical ... elif high ...`, downgrading cross-article moves (`parent_changed=True` / `AMBIGUOUS_ENTITY` / `TABLE`) from `HIGH` to `MEDIUM` and falsely adding `"TEXT_EDIT"`.
   - Fix: Only set `priority = "MEDIUM"` when `not critical and not high`, and do NOT add `"TEXT_EDIT"` to verbatim moves (keep `"VERBATIM_MOVE"` in `reasons`; verify against `tests/test_review_priority.py`!).
2. **F-03C (`app/engines/review_priority.py:59-66` + `compact_alignment.py:158`):**
   - Currently `elif deltas and all(not delta["is_value_changed"] for delta in deltas): priority = "LOW"` masks substantive prose rewrites whenever one `FORMATTING_ONLY` entity delta exists on the row.
   - Fix: Check whether all `word_changes` opcodes on the row are fully covered by formatting-only delta entities (linear check). If any word-change text lies outside formatting-only entities on a `MODIFIED` row, keep `priority = "MEDIUM"` and add `"TEXT_EDIT"`! Pure formatting-only edits (`100.000.000 đồng` → `100.000.000 VND` with no other text change) remain `LOW`!
3. **F-08 (`app/engines/entity_extractor.py:357-363`):**
   - Truncate `before` after the last sentence terminator (`. `, `;`, `\n`, `!`, `?` — NOT decimal dots `\d\.\d`) and truncate `after` at the first sentence terminator before searching for `percentage_base`, `percentage_cap`, `percentage_trigger`.
   - Result: `"Phạt 8% trên phần vi phạm. Bên A báo khi gửi văn bản."` → `"...gửi email."` emits zero `PERCENTAGE_CHANGE` (`MEDIUM`, `TEXT_EDIT`).
4. **F-10 (`app/engines/entity_extractor.py:394-403`):**
   - Extract inherited modality by passing/filtering parent's direct `MODALITY` extraction (which already applies the `"bên phải"` party-noun guard and respects `max_entities`), instead of raw `matcher.search(parent["own_text"])`.

---

## 2. Verification & Acceptance Criteria

- `.orchestration/repro/audit_p02.py`: `F-02`, `F-08`, `F-19`, `F-22` all resolved!
- New dedicated tests in `tests/test_alignment_correctness.py` covering every defect + boundary cases + property/symmetry tests on `solve_assignment` (no crossed matchings on any shifted duplicate set).
- `dev_long_inline` and 2.4 KB single-line contract succeed in milliseconds without `ALIGNMENT_BUDGET_EXCEEDED`.
- Full backend suite passes with zero weakened assertions; `check_phase_a_compat` 14/14 match; `experiments.aedd.harness --repeat 3` deterministic with zero quality regression.
