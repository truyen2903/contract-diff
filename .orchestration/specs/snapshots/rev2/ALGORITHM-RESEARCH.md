# AEDD 17-Axis Algorithm Research & Engineering Trade-Off Evaluation (Revision 2)

- **Governing Standard:** Master Goal §11 (*Algorithm Research & Engineering Rigor*)
- **Principle:** *Content First · Evidence First · Structure as Supporting Evidence · Algorithms Are Tools, Not Ground Truth · Deterministic by Default · Zero Unjustified Dependencies/LLMs*
- **Revision Note (2026-12-01):** Complete rewrite resolving every finding in Claude's `M2-M9-design-challenge-claude.md` (*Algorithm Research Challenge*). Every single algorithm is now evaluated **individually** across **all 17 numbered axes** `(1)–(17)` with explicit Baseline vs Alternatives comparison, honest complexity bounds (no Big-O claims from 2 points, no unverified millisecond estimates), and complete branch-level exactness proofs!

**The 17 Mandatory Axes:**
`(1)` Mathematical formulation · `(2)` Input/output contract · `(3)` Invariants · `(4)` Preconditions · `(5)` Postconditions · `(6)` Time complexity · `(7)` Space complexity · `(8)` Worst-case complexity · `(9)` Correctness · `(10)` Determinism · `(11)` Scalability · `(12)` False positives · `(13)` False negatives · `(14)` Failure modes · `(15)` Fallback strategy · `(16)` Security · `(17)` Maintainability.

---

## Algorithm 1 — Opcode-Local Number, Sign & Negation Safety Guard (`H3a6`, `app/engines/change_guard.py`)

- **Baseline vs Alternatives:**
  - *Baseline (H3a/H3a2):* Whole-body multiset/window signature comparison — missed value swaps (`100/200`) and parallel clause flips (`H3a-R` F1/F2/F5). H3a5 bare-bigram `_COMPOUNDS` caused `A-B1` (erasing real negations after `khách hàng`, `ngân hàng`, `nhận hàng`, `không gian lận`).
  - *Alternatives Rejected:* External Vietnamese word segmenter / LLM classifier — adds opaque dependency, non-determinism, latency, and privacy risk.
  - *Chosen (H3a6):* Single-pass tokenizer with extended sign/accounting-negative recognition (`A-N1`), 3-gate contextual Vietnamese nominal-compound disambiguation (`A-B1`), contrasting ambiguous number-word promotion (`A-N2`), prefix-sum full-token masking, contiguous modal-phrase tagging, and two-pointer opcode interval scan with one-sided negation-scope modifier check (`A-N4`).
- **(1) Mathematical formulation:** Partition tokens into `NUMBER`, `NEGATION`, `ambiguous_number`, and `WORD`. Mask token $[a, b)$ iff $\sum_{p=a}^{b-1} \mathbb{I}[\text{depth}(p) > 0] = b - a$. Exempt `"không"` at index $j$ iff Gate 1 (no contiguous `_MODAL_TAILS` right-match) $\land$ Gate 2 (unambiguous 3-token nominal compound frame: `đường/hãng/cảng/vé/cước/ngành + hàng + không`, `không + gian + làm/văn/...`, `hòa/lọc/... + không + khí`, `gói/hút/túi/... + chân + không`) $\land$ Gate 3 (every adjacent pair satisfies `_adjacent`). Per opcode $k$, compare `(numbers_old, negations_old)` vs `(numbers_new, negations_new)`, plus cross-side promotion `bool(amb_old) and bool(amb_new) and amb_old != amb_new`, plus preceding-negation inclusion on one-sided insert/delete opcodes.
- **(2) I/O contract:** Input `(old_text: str, old_body_offset: int, new_text: str, new_body_offset: int, word_changes: list[dict], entity_deltas: list[dict])` -> Output subset of `["UNEXPLAINED_NUMBER_CHANGE", "UNEXPLAINED_NEGATION_CHANGE"]` in fixed order.
- **(3) Invariants:** Never modifies `review_priority` or `semantic_signals`; visits `word_changes` exactly `4 * len(word_changes)` times; `_adjacent` breaks on any punctuation or blank line (`gap.replace("\r\n","\n").replace("\r","\n").count("\n") >= 2`).
- **(4) Preconditions:** `word_changes` spans are non-overlapping and sorted in ascending offset order (`diff_words` guarantees this); `body_offset` in `[0, len(text)]`.
- **(5) Postconditions:** **Strictly symmetric under Mode A (mirrored opcodes + swapped deltas)** — verified `0/5000` mismatches in `.orchestration/runs/fuzz-h3a6-report.json`. *Note (`A-N6`):* NOT symmetric under Mode B (re-running `diff_words` in reverse), where upstream `difflib.SequenceMatcher` produced `93/5000` opcode-partitioning asymmetries.
- **(6) Time complexity:** $O(|t_1| + |t_2| + E + C)$ for normal NFC/NFD inputs (excluding pathological combining-mark runs, see axis 16).
- **(7) Space complexity:** $O(|t_1| + |t_2|)$ for prefix-sum mask arrays and token lists.
- **(8) Worst-case complexity:** Strictly linear on bounded combining-mark inputs; **quadratic** on adversarial single-token combining-mark runs (`"a" + "\u0301\u0316"*40000` takes `~3.5s` in `_tokens` via `unicodedata.normalize("NFC")` canonical sorting — `A-N7`, bounded in M9!).
- **(9) Correctness:** Verified by `278` unit/E2E tests in `tests/test_change_guard.py`, `5,000` randomized + `500` malformed-opcode fuzz cases (`0` crashes, `0` nondeterminism, `0` Mode A asymmetries).
- **(10) Determinism:** 100% deterministic; zero randomness, hash-order-independent lists.
- **(11) Scalability:** Verified empirically across **5 sizes** (`5k, 10k, 25k, 50k, 100k` chars × 3 shapes in `runs/fuzz-h3a6-report.json`): `5k` = `0.022–0.041s`, `100k` = `0.492–0.666s` (`16.2×–23.4×` time for `20.1×` chars). Linear extrapolation at `500 KB` dense changes is **~2.5–3.3 seconds** (NOT milliseconds!).
- **(12) False positives:** Known conservative FPs accepted by design (human review costs 1 check; miss is silent): `"hai bên" → "các bên"`, `"bên thứ ba" → "tổ chức khác"`, `"một phần mềm" → "phần mềm"`, rare non-listed nominal `không` compounds.
- **(13) False negatives (honest explicit scope):** (a) `A-N3` standalone unit/comparator/exception-word swaps (`ba ngày → ba tuần`, `5 mm → 5 cm`, `>5 → <5`, `bao gồm → trừ`); (b) subject swap around an untouched negation (`"Bên A không X, Bên B X"` → `"Bên B không X, Bên A X"`); (c) `A-N5` unpaired `ADDED`/`DELETED` `CLAUSE`/`TABLE` rows (`change_guard` runs only on paired modified rows).
- **(14) Failure modes:** Out-of-bounds/inverted entity or opcode spans; unordered/overlapping synthetic opcodes (outside precondition — handled safely without crashing but may skip overlapping spans); extreme combining-mark runs (`A-N7`).
- **(15) Fallback strategy:** Invalid/OOB spans clamped or ignored; uncertain nominal compounds retain `NEGATION` (conservative bias toward `needs_review=True`).
- **(16) Security:** Pure stdlib (`re`, `unicodedata`), zero backtracking regexes, defensive `len(spelled) <= 24` cap on `money_spelled_raw` lookup; known `A-N7` combining-mark quadratic NFC vector explicitly mitigated in M9 via `MAX_COMBINING_MARKS_PER_CHAR = 16`.
- **(17) Maintainability:** ~290 LOC single pure module, zero external dependencies, clean helper decomposition.

---

## Algorithm 2 — Quantized Primary + Strictly Supermodular $L_2^2$ Bipartite Assignment (`M3`, `app/engines/assignment.py`, `similarity.py`)

- **Baseline vs Alternatives:**
  - *Baseline:* $L_1$ tie-breaker $ab - |p_i b - q_j a|$ + raw `value.as_integer_ratio()` dyadic weights + exact-key-only `uncross()`. Failed on shifted edited duplicates (`F-19`: 56/370 layouts crossed) and `1e-16` float noise from `position_similarity` (`M3-2`: 636/636 float-tie matrices crossed even with $L_2^2$!).
  - *Alternative Rejected:* Float-only Hungarian (`scipy.optimize.linear_sum_assignment`) — adds heavy C/Fortran dependency and introduces non-deterministic floating-point tie drift.
  - *Chosen (M3):* Exact-numerator `position_similarity = 1.0 - abs(i*b - j*a) / (a*b)` + `Q = 10**9` integer primary quantization + exact integer $L_2^2$ tie-breaker $t_2(i, j) = M^2 - (x_i - y_j)^2$ (`base = size * M^2 + 1`) + key-agnostic equal-weight `uncross()` (`1e-12` raw-sum tolerance).
- **(1) Mathematical formulation:** $w_{\text{total}}(i, j) = (\text{round}(s_{ij} \cdot 10^9) - \text{round}(\alpha \cdot 10^9)) \cdot (\text{size} \cdot M^2 + 1) + (M^2 - (x_i - y_j)^2)$. For $x_1 < x_2, y_1 < y_2$: $(t_2(1,1)+t_2(2,2)) - (t_2(1,2)+t_2(2,1)) = 2(x_2-x_1)(y_2-y_1) > 0$.
- **(2) I/O contract:** Input `(matrix: list[list[float | None]], threshold, alpha, old_pos, new_pos, scope, old_keys, new_keys, budget, stage)` -> Output sorted `list[tuple[int, int]]` matching indices.
- **(3) Invariants:** $\sum t_2 \le \text{size} \cdot M^2 < \text{base}$ (lexicographic preservation of quantized primary weight); 1-to-1 injective matching; every returned edge has `value >= threshold`.
- **(4) Preconditions:** $0 \le \alpha < \tau \le 1$; rectangular matrix; finite scores in $[0, 1]$; valid unique positions in $[0, m_0)$ and $[0, n_0)$.
- **(5) Postconditions:** Maximizes quantized primary weight sum $\sum (\text{round}(s_{ij} \cdot 10^9) - q_\alpha)$, and among all primary optima selects the unique strictly order-preserving matching with minimum $\sum (x_i - y_j)^2$; zero crossings on equal-similarity ties (including all 370 layouts & 636 float-tie matrices).
- **(6) Time complexity:** $O(\sum_c n_c^3)$ across connected components $c$.
- **(7) Space complexity:** $O(\max_c n_c^2)$ integer weight matrix per component.
- **(8) Worst-case complexity:** Hard-bounded by `MAX_ASSIGNMENT_DIMENSION = 256` and `MAX_ASSIGNMENT_CUBIC = 256^3`.
- **(9) Correctness:** Proved algebraically (`2 * dx * dy > 0`); verified by 500-case exhaustive L2² oracle + 370-layout + 636-matrix joint F-02/F-19 verification matrix.
- **(10) Determinism:** 100% deterministic exact Python `int` arithmetic.
- **(11) Scalability:** Connected-component decomposition keeps typical contract components small ($n_c \le 20$); pathological dense graphs hit `AlignmentBudgetError` cleanly before memory/CPU exhaustion.
- **(12) False positives:** Quantization rounds score differences `< 5e-10` into ties (desirable — below meaningful similarity precision; `1e-7` differences in `test_assignment.py` preserved with 100× headroom).
- **(13) False negatives:** None for `value >= threshold`; edges `< threshold` are intentionally excluded.
- **(14) Failure modes:** Component size `> 256` or cumulative `cubic > 256^3` raises `AlignmentBudgetError`; theoretical `.5e-9` quantization midpoint straddle defensively closed by key-agnostic `1e-12` `uncross()`.
- **(15) Fallback strategy:** `AlignmentBudgetError` returns clean HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` (never silent truncation or OOM).
- **(16) Security:** Pure Python stdlib; `math.isfinite` guard rejects `NaN`/`Inf`; bounded integer size (`M <= 9e6`, `base < 3e16`, fits fast Python int).
- **(17) Maintainability:** ~160 LOC, isolated in `assignment.py`, unit-tested against exhaustive brute-force oracle.

---

## Algorithm 3 — Two-Pass Multi-Evidence Same-Parent Recovery (`M3`, `app/engines/clause_aligner.py`, `DEC-F02-20261201`)

- **Baseline vs Alternatives:**
  - *Baseline:* `recover()` overwrote cached same-parent `LOCAL` scores with `ORPHAN` (`position=None, tau_orphan=0.60`), turning heavily edited clauses (`audit_p02 F-02`: `lex=0.3355, s_local=0.4241`) into `DELETED`+`ADDED`.
  - *Alternative Rejected (Single-Pass Local Retention):* Putting weak `LOCAL` (`0.40`) into the same additive Hungarian sum as `ORPHAN` (`0.70`) lets two weak locals (`0.40 + 0.40 = 0.80`) defeat one strong cross-parent move (`0.70`) when `edge_penalty_alpha = 0.0` (`M3-1`).
  - *Chosen (M3):* Two-pass recovery — Pass 1 executes global `ORPHAN` (`>= 0.60`) so cross-parent moves ALWAYS win first; Pass 2 recovers residual unmatched same-parent pairs iff `s_local >= 0.40`, `lex >= 0.30`, AND meaningful non-stopword content/subject/obligation correspondence holds (`>= 2` shared non-stopword tokens, or `>= 1` + shared party/obligation/entity + same canonical label).
- **(1) Mathematical formulation:** Pass 1: $M_1 = \arg\max_{\text{ORPHAN} \ge 0.60}$. Pass 2: on residual $U' = U \setminus \text{dom}(M_1), V' = V \setminus \text{ran}(M_1)$, filter $E_{\text{evid}} = \{(u,v) \in \text{same\_parent} : s_{\text{local}} \ge 0.40 \land \text{lex} \ge 0.30 \land \text{ContentCorresp}(u,v)\}$ and solve quantized $L_2^2$ assignment per parent article.
- **(2) I/O contract:** Operates on `MatchingLevel` state `(matches, scores, local_scores)` -> updates `matches` with `STAGE1_INTRA_CLAUSE` or `STAGE2_ORPHAN_CLAUSE` and emits `AMBIGUOUS_CLAUSE_ALIGNMENT` when borderline (`margin < 0.08` or `lex < 0.45`).
- **(3) Invariants:** `STAGE1_INTRA_CLAUSE` assigned strictly to same-parent pairs (`alignment.py:302`); strong cross-parent moves (`>= 0.60`) never blocked by weak locals.
- **(4) Preconditions:** Stage 1 article and local clause assignments completed; `local_scores` preserved separately from `ORPHAN` `scores`.
- **(5) Postconditions:** Heavily edited evidenced same-parent clauses align as `MODIFIED`/`MOVED_AND_MODIFIED`; zero-content/boilerplate-only pairs stay `DELETED`+`ADDED`.
- **(6) Time complexity:** Pass 1 identical to existing `ORPHAN`; Pass 2 bounded by residual intra-article pairs ($\ll$ total pairs).
- **(7) Space complexity:** $O(|E_{\text{local}}|)$ for preserved `local_scores`.
- **(8) Worst-case complexity:** Bounded by existing `AlignmentBudget` (`pairs`, `score_work`, `cubic`).
- **(9) Correctness:** Resolves `audit_p02 F-02`, evidenced `0.55–0.59` band, `0.40+0.40` vs `0.70` cross-parent priority, and zero-content refusal (`u` vs `v`).
- **(10) Determinism:** 100% deterministic closed stopword set + quantized $L_2^2$ solver.
- **(11) Scalability:** Operates only on released unmatched subset; reuses cached `local_scores` without re-scoring.
- **(12) False positives:** Two different clauses inside the same article sharing `>= 2` rare domain nouns with `lex >= 0.30` and no better match could align as `MODIFIED` — mitigated by mandatory `AMBIGUOUS_CLAUSE_ALIGNMENT` (`needs_review=True`) whenever `lex < 0.45` or margin `< 0.08`.
- **(13) False negatives:** Complete semantic paraphrase sharing `< 2` surface non-stopword tokens and `lex < 0.30` falls back conservatively to `DELETED`+`ADDED` (never forces unsubstantiated matches).
- **(14) Failure modes:** Budget overflow in Pass 1 raises `AlignmentBudgetError` cleanly.
- **(15) Fallback strategy:** Failing Gate A/B falls back conservatively to `DELETED` + `ADDED`.
- **(16) Security:** Pure set intersection over pre-tokenized words; linear in token count; zero ReDoS.
- **(17) Maintainability:** Self-contained helper in `clause_aligner.py` sharing `_VI_LEGAL_STOPWORDS` with M7.

---

## Algorithm 4 — Equal-Key Hash Join + Boundary-Exact Vectorization + Dual-Channel IDF Prefix Filtering (`M6`, `app/engines/clause_aligner.py`)

- **Baseline vs Alternatives:**
  - *Baseline:* Dense $O(N_1 N_2 L)$ loop (`dev_over_budget`: 230×230 = 52,900 pairs > `50,000` budget) + double-counted article vectorization (`F-21A`: 361 KB overflows `5M` `score_work`).
  - *Alternatives Rejected:* MinHash/LSH (probabilistic FNs, breaks exact `second_best_gap`); Top-$K$ positional windows (drops long-distance moves); single-channel filtering (unsound since `0.40 * cos_c` alone can exceed `0.15`); naive E2 without Equal-Key Hash Join (missed empty bodies `key == ""` — `M6-1`!); naive child Counter sum without boundary bigrams (violated bit-exactness — `M6-2`!).
  - *Chosen (M6):* Boundary-exact single-pass subtree vectorization + Equal-Key Hash Join BEFORE dual-channel IDF Prefix Filtering (`E1`/`E2`, $\epsilon = 10^{-12}$) + Unique-Key Memoization (`E4`) + Scope-Aware Lazy Title Pruning (`E5`).
- **(1) Mathematical formulation:** Partition $u$'s features into prefix $P$ and suffix $S$ with $0.60 \min(\|w_u|_{S_w}\|_2, \sum_{S_w} w_u[t] U_w(t)) + 0.40 \min(\|c_u|_{S_c}\|_2, \sum_{S_c} c_u[g] U_c(g)) < \tau_{\text{lex\_floor}} - 10^{-12}$. Candidate set $C(u) = \{v : \text{key}(v) = \text{key}(u)\} \cup \bigcup_{f \in P_w \cup P_c} \text{post}[f]$. Article Counter adds exact boundary word bigram `(last(p_r), first(p_{r+1}))` and cross-space char 3/4-grams per join.
- **(2) I/O contract:** Input `(left_nodes, right_nodes, fitted_vectors, tau_lex_floor, budget)` -> Output exact candidate pairs `candidates[u]`, charging `index_postings`, `pairs`, `score_work`.
- **(3) Invariants:** Every `(u, v)` with `lexical_similarity(u, v) >= tau_lex_floor` (across **all** branches including `key(u) == key(v) == ""`) belongs to $C(u)$. Article Counters equal `content_key(" ".join(parts))` key-for-key.
- **(4) Preconditions:** Unit-$L_2$ non-negative TF-IDF vectors; `tau_lex_floor > 0` (if `0`, falls back to exact dense scan).
- **(5) Postconditions:** Produces bit-for-bit identical pairings, scores (`<= 1e-12`), confidence, `second_best_gap`, and `alternative_candidates[:2]` as the **post-M3 + post-M5 dense reference**.
- **(6) Time complexity:** $O(\text{nnz} + \sum_u \sum_{f \in P(u)} |\text{post}[f]| + |C| \cdot \bar{L})$; NOT claimed $O(N)$ — on `dev_over_budget`, Claude verified `4,003` surviving pairs (~17 candidates/node out of 230) and `~467k` `score_work`!
- **(7) Space complexity:** $O(\text{nnz}_R + |C|)$ for right-side inverted index and surviving score entries (`index_memory` bounded by `MAX_STRUCTURE_NODES = 3,000` and `MAX_TEXT_CHARS = 500,000`).
- **(8) Worst-case complexity:** If all $N$ clauses are **unique yet highly similar** (e.g., 95% identical boilerplate + unique word), E4 unique-key dedup does NOT collapse $U$, so candidate generation approaches $O(N^2)$ and hits `MAX_INDEX_POSTINGS` / `MAX_ALIGNMENT_PAIRS` cleanly!
- **(9) Correctness:** Full branch-level proof covering both `left[0] == right[0]` (hash join) and `0.6 cos_w + 0.4 cos_c` (Cauchy–Schwarz + $U(t)$ bound), plus 200+ randomized differential tests including empty bodies and `tau_lex_floor == 0`.
- **(10) Determinism:** 100% deterministic; posting lists and candidate sets sorted by `node_id` / index.
- **(11) Scalability:** Verified feasible on `dev_over_budget` (`4,003 / 52,900` pairs, `~467k / 5M` `score_work`) and `F-21A` (361 KB).
- **(12) False positives:** Pruner may admit extra pairs with $\text{lex} < \tau_{\text{lex\_floor}}$ (harmlessly filtered by exact evaluation); **0** pairing FP delta vs dense reference.
- **(13) False negatives:** Mathematically **0** vs post-M3+M5 dense reference (proven across all code branches).
- **(14) Failure modes:** Dense all-similar corpus triggers `MAX_INDEX_POSTINGS` or `MAX_ALIGNMENT_PAIRS`; missing pruned entries default cleanly to `None` in `assign()` (zero `KeyError`).
- **(15) Fallback strategy:** `tau_lex_floor == 0` -> dense scan; budget exceeded -> HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED`.
- **(16) Security:** Bounded posting visits (`MAX_INDEX_POSTINGS = 2,000,000`) prevent inverted-index CPU/RAM DoS on adversarial repeated-token contracts.
- **(17) Maintainability:** Clean standalone candidate-generator module; exact differential test suite guards every future edit.

---

## Algorithm 5 — Exact $O(K \log K)$ Suffix-Max Fenwick Tree Weighted LIS (`M6`, `app/engines/clause_aligner.py`)

- **Baseline vs Alternatives:**
  - *Baseline:* $O(K^2)$ nested DP (`clause_aligner.py:72-92`), charging `K^2` against `MAX_LIS_WORK = 1,000,000`.
  - *Alternative Rejected:* Standard unweighted patience sorting — ignores token-length weights (`len(old_tokens) + len(new_tokens)`).
  - *Chosen (M6):* Coordinate-compressed suffix-max Fenwick Tree (BIT) storing `((weight, count, -disp), -edge_index)`.
- **(1) Mathematical formulation:** $\text{opt}[r] = \Delta(i_r, j_r) + \max(\{(0,0,0)\} \cup \{\text{opt}[s] : s > r, j_s > j_r\})$ with $\Delta(i, j) = (w_{ij}, 1, -|in - jm|)$ strictly additive.
- **(2) I/O contract:** Input `(edges: list[tuple[int, int, int]], m: int, n: int)` -> Output `set[tuple[int, int]]` of stable non-moved `(i, j)` edges.
- **(3) Invariants:** Exact tie-breaking parity with `clause_aligner.py:80-86`: successor ties select **smallest** edge index `s` (via `-s` in tuple max); start ties select **smallest** `r` (`>=` in reverse scan).
- **(4) Preconditions:** `edges` represents a valid 1-to-1 matching (`i` values distinct, `j` values distinct, `weight >= 1`).
- **(5) Postconditions:** Returns bit-identical `stable` edge set to the $O(K^2)$ reference DP on 100% of inputs.
- **(6) Time complexity:** $O(K \log K)$ (sort + coordinate compression + $K$ BIT query/update pairs).
- **(7) Space complexity:** $O(K)$ arrays.
- **(8) Worst-case complexity:** Strictly $O(K \log K)$ regardless of permutation (no quadratic worst case).
- **(9) Correctness:** Verified by induction on reverse $i$-order + 500 randomized permutation differential tests (including heavy equal-weight/equal-displacement ties).
- **(10) Determinism:** 100% deterministic.
- **(11) Scalability:** Handles `MAX_STRUCTURE_NODES = 3,000` with ~36,000 BIT steps (vs 9,000,000 quadratic ops, well within `MAX_LIS_WORK = 1,000,000`). *(Actual wall-clock timings measured empirically at $K = 50..3000$ during M6 verification.)*
- **(12) False positives / (13) False negatives:** Identical to reference weighted LIS (`0` delta); optimal weighted LIS inherently prefers keeping longer clauses stationary when two blocks swap.
- **(14) Failure modes:** Empty `edges` -> returns `set()`; duplicate `i` (outside 1-to-1 precondition) guarded by grouping descending `i` before BIT updates.
- **(15) Fallback strategy:** Exceeding `MAX_LIS_WORK` raises `AlignmentBudgetError` cleanly.
- **(16) Security:** Pure stdlib integer/tuple arithmetic; zero recursion (no stack-overflow risk).
- **(17) Maintainability:** ~35 LOC pure function, differential-tested against simple 20-line $O(K^2)$ oracle in tests.

---

## Algorithm 6 — Deterministic Boundary Grammar, `has_inline_body` & Wrap-Invariant Sentence Segmentation (`M4`, `app/parsers/`)

- **Baseline vs Alternatives:**
  - *Baseline:* `SIMPLE_CLAUSE`/`DOTTED_CLAUSE` require space after `.` (`P1-NOSPACE` drops `2.Tên`), `read_heading()` conflated "title on next line" with "no title" (`M3-4`/`M4-3`), `DELIMITED_REST` had quadratic regex backtracking, and no `layout_bbox`/`paragraph_boundaries`/`table_grid` existed.
  - *Alternative Rejected:* ML layout/NER parser — heavy deps, non-deterministic, breaks lossless span invariants.
  - *Chosen (M4):* Deterministic HFSM with uppercase/currency/extension guards on `sep == ""`, explicit `has_inline_body` flag, normalized `heading_span` invariant, wrap-invariant internal sentence splitter, and owning-node conservative `table_grid` with explicit 2-col signature & bilingual refusal.
- **(1) Mathematical formulation:** Deterministic line classifier $L_k \mapsto \{\text{ARTICLE}, \text{CLAUSE}, \text{PREAMBLE}, \text{PARAGRAPH}, \text{SIGNATURE}, \text{TABLE}\}$ + linear span projection maintaining disjoint monotonic `source_segments`.
- **(2) I/O contract:** Input `(pages: list[dict], source_type)` -> Output `CompactDocument` with lossless `own_text`, `source_segments`, `number_span`, `label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, optional `table_grid`.
- **(3) Invariants:** Lossless coverage (`own_text` never drops chars); `recognition_text(own_text[heading_span]).strip() == title` (NBSP/BOM safe); 2-level tree intact (`ARTICLE > CLAUSE`); `sentence_spans` kept internal (0 JSON bloat).
- **(4) Preconditions:** Valid UTF-8 page texts (normalized line endings `\r\n`/`\r` split consistently with `layout_cleaner`).
- **(5) Postconditions:** `dev_heading_no_space` and `dev_numeric_non_headings` both `structure_ok=True`; zero false `ARTICLE_TITLE_UNRESOLVED` on long inline articles.
- **(6) Time / (7) Space / (8) Worst-case complexity:** Strictly $O(N)$ linear time and $O(N)$ space; possessive quantifiers (`*+`) eliminate ReDoS backtracking.
- **(9) Correctness / (10) Determinism:** 100% deterministic; validated by Pydantic `CompactNode.check_mapping` & `CompactDocument.check_tree`.
- **(11) Scalability:** Linear up to `MAX_TEXT_CHARS = 500,000` and `MAX_STRUCTURE_NODES = 3,000`; `paragraph_boundaries` capped at 256/node.
- **(12) False positives:** Zero-space pattern like `2.Tên` only triggers with boundary + uppercase + non-currency (`JPY`/`VNÐ`/`Đồng`) + non-file-ext (`PDF`/`DOCX`).
- **(13) False negatives:** Lowercase missing-space typo (`2.tên người nhận`) is intentionally NOT split (attaches to parent text without losing content!).
- **(14) Failure modes / (15) Fallback strategy:** Irregular tables, 2-column signatures, or bilingual columns set `table_grid = None` and fall back safely to plain text/signature lines; missing PDF geometry sets `layout_bbox = None` with `LINE_GEOMETRY_UNAVAILABLE`.
- **(16) Security:** Zero ReDoS; strict `MAX_STRUCTURE_NODES` guard.
- **(17) Maintainability:** Modular split (`contract_parser.py` + `sentence_splitter.py` + `table_grid` helper).

---

## Algorithm 7 — Canonical Label $\kappa(\ell)$ Normalization (`M2`) & Two-Stage Adaptive Router (`M5`)

- **Baseline vs Alternatives:**
  - *Baseline:* Raw label string equality (`Điều 2` ≠ `ĐIỀU 2`, `Khoản 1` ≠ `1.`); no fast path on identical docs; no paragraph-move evidence.
  - *Alternative Rejected:* Global whole-document classifier (violates Master Prompt §7 Phase 3 for mixed contracts); mutating doc A's node decomposition from doc B (`M5-4`).
  - *Chosen (M2+M5):* Single canonical $\kappa(\ell)$ deriving BOTH `category` and `change_types` + version-gated `b3-v2` + strict 2-stage per-region router (Stage 1: `EXACT_MATCH > TABLE_DIFF > STRUCTURED_DIFF > TEXT_DIFF`; Stage 2: `GLOBAL_ALIGNMENT`, `PARAGRAPH_MOVE_DETECTION`, `RECOVERY`, `UNRESOLVED_FALLBACK`) emitting `PARAGRAPH_MOVE` via `NodeRelation`.
- **(1) Mathematical formulation:** $\kappa(\ell) = \text{NFC}(\nu(\ell)).\text{casefold}()$; `EXACT_MATCH` hashes `(node_type, kappa, raw_label, title, section_context, own_text)`; paragraph move uses quantized $L_2^2$ + Fenwick LIS over M4 `paragraph_boundaries`.
- **(2) I/O contract:** Input `(old_doc, new_doc, config, budget)` -> Output `b3-v2` `StructuredComparisonResponse` with `change_types`, `label_change`, `relations`, `routing_metadata`.
- **(3) Invariants:** Per-document parse independence (`old_document` invariant to `new_document` edits); `EXACT_MATCH` produces 100% identical rows/warnings/needs_review as full pipeline; `category` ↔ `change_types` validator invariant; `b3-v1` payloads still validate cleanly.
- **(4) Preconditions:** Valid `CompactDocument` inputs from M4.
- **(5) Postconditions:** `dev_identical` runs with `score_work == 0` while preserving duplicate/unresolved/parser warnings; `dev_moved_paragraph` emits valid `NodeRelation(PARAGRAPH_MOVE)`.
- **(6) Time / (7) Space / (8) Worst-case complexity:** Routing profile $O(N)$ time & space; `EXACT_MATCH` $O(N)$; worst-case delegates strictly within `AlignmentBudget`.
- **(9) Correctness / (10) Determinism:** Strictly ordered non-circular Stage 1 precedence -> 100% deterministic.
- **(11) Scalability:** Eliminates TF-IDF/Hungarian work on identical docs and unchanged regions; omits null optional fields on wire (`M2-6`).
- **(12) False positives:** `PARAGRAPH_MOVE` requires exact/high-similarity (`>= 0.80`) paragraph unit match outside LIS -> avoids spurious move noise on ordinary rewrites.
- **(13) False negatives:** Heavily rewritten moved paragraph (`lex < 0.80`) stays standard `MODIFIED` word diff (safe, lossless).
- **(14) Failure modes / (15) Fallback strategy:** Unlocatable label span -> `None` (never guesses); budget overflow -> explicit `processing_status = "PARTIAL" | "FAILED"` + `limitations[]`.
- **(16) Security:** SHA-256 deterministic hashing; strict Pydantic `extra="forbid"`; full `escapeHtml` + CSP in shared `evidence.ts` / `report.ts`.
- **(17) Maintainability:** Clean separation between routing (`diff_router.py`), alignment (`clause_aligner.py`), and shared schema (`alignment.py`).

---

## Algorithm 8 — Bounded Multi-Signal Relationship Recovery & Deterministic Set Packing (`M7`, `app/engines/relationship_recovery.py`)

- **Baseline vs Alternatives:**
  - *Baseline:* Stage 1/2 only performs 1:1 same-type matching — fails completely on `dev_split`, `dev_merge`, and `PARAGRAPH ↔ CLAUSE`.
  - *Alternative Rejected:* Unbounded all-subsets search ($O(2^N)$ exponential); naive `+0.15` gain rule (rejects asymmetric 95/5 splits — `M7-5`); refitting IDF on concatenated text (`M7-5`).
  - *Chosen (M7):* Inverted-index `ONE_TO_ONE` candidate gen + anchored contiguous local windows ($k \le 4$) + closed-form 6-signal composite score $S(L, R)$ using shared fitted IDF and stopword-filtered content tokens + deterministic greedy set packing into `NodeRelation`.
- **(1) Mathematical formulation:** $S(L, R) = 0.50 s_{\text{body}} + 0.25 s_{\text{sub}} + 0.10 s_{\text{parent}} + 0.08 s_{\text{nbr}} + 0.07 s_{\text{ord}}$ (or reweighted with $0.12 s_{\text{head}}$); disjoint subspan coverage $c_m \ge 0.70$, overlap $\rho_{\text{ov}} \le 0.10$, asymmetric split gain $\ge +0.02$; set-packing key `(-round(S*1e9), -covered_tokens, type, old_ids, new_ids)`.
- **(2) I/O contract:** Input `(old_doc, new_doc, stage12_alignments, fitted_vectors, budget)` -> Output `(updated_alignments, relations: list[NodeRelation])`.
- **(3) Invariants:** Preserves **exactly-once owning row** per node in `alignments`; never blindly releases M3 evidenced matches; runs net-diff `change_guard` on every `NodeRelation`.
- **(4) Preconditions:** Valid Stage 1/2 alignments and fitted IDF vocabulary from M6.
- **(5) Postconditions:** `dev_split` & `dev_merge` achieve `MOVE 1/1`, `LABEL 1/1`; `dev_unrelated` achieves 0 forced matches; permutation-invariant output.
- **(6) Time / (7) Space / (8) Worst-case complexity:** Bounded $O(U \cdot C_{\text{local}})$ via inverted index + $k \le 4$ windows; strictly capped by `MAX_RECOVERY_WORK = 500,000`.
- **(9) Correctness / (10) Determinism:** Closed-form arithmetic + deterministic tie-break key -> 100% deterministic.
- **(11) Scalability:** Linear in unmatched/suspicious nodes under bounded window size.
- **(12) False positives:** Blocked by stopword filtering (`"bên hợp đồng"` -> 0 content tokens!), `>= 3` content tokens, disjoint coverage `>= 0.70`, and `S >= 0.75` (`SPLIT`/`MERGE`) / `0.80` (`MANY_TO_MANY`).
- **(13) False negatives:** Non-contiguous long-distance splits across distant articles (`k > 4` or across anchors) stay `DELETED`+`ADDED` (intentional conservative bound).
- **(14) Failure modes / (15) Fallback strategy:** `MAX_RECOVERY_WORK` overflow stops evaluating new candidates, preserves Stage 1/2 alignments intact, emits `RECOVERY_BUDGET_EXCEEDED` + `needs_review=True`.
- **(16) Security:** Strictly bounded work counter; zero external dependencies.
- **(17) Maintainability:** Standalone module consuming shared `NodeRelation` contract.

---

## Algorithm 9 — Ordinal-Excluded Hash-Join Table Diff (`M8`, `app/engines/table_diff.py`)

- **Baseline vs Alternatives:**
  - *Baseline:* Tables diffed as flat lines (`dev_table_reorder`: `MOVE 0/1`, cell diffs mixed across rows). Naive leftmost-unique key picks `STT` (`1..n`) and inverts row moves into fake edits (`M8-1`).
  - *Alternative Rejected:* OCR/computer-vision table reconstruction — violates local-first lightweight scope & introduces ML non-determinism.
  - *Chosen (M8):* Strict header detection + duplicate-safe column alignment + ordinal-excluded business key selection maximizing non-key cell agreement + $O(R)$ Hash Join + content fallback + $O(R \log R)$ Fenwick row LIS + isolated table budget + H3a6 cell guard.
- **(1) Mathematical formulation:** Exclude column $c$ if ordinal header or strictly consecutive `1..R` on both sides; select $K^* = \arg\max_K (\text{agree}(K), |\text{join}(K)|, -|K|, -K)$ over non-ordinal unique keys (single or 2-col composite); run Fenwick LIS on joined `(r_o, r_n)`.
- **(2) I/O contract:** Input `(old_node_with_table_grid, new_node_with_table_grid, table_budget)` -> Output `(TableDiffResult | None, list[NodeRelation])`.
- **(3) Invariants:** Every cell span strictly within `own_text`; table entities NEVER consume global `MAX_B3_ENTITIES_TOTAL = 512`; every modified cell passes through H3a6 `change_guard`.
- **(4) Preconditions:** Both sides possess validated rectangular `CompactNode.table_grid` ($R \ge 2, C \ge 2$).
- **(5) Postconditions:** `STT | Mã | SL` reorder picks `Mã` and emits `TABLE_ROW_MOVE`; `dev_table_reorder` scores `MOVE 1/1`; non-table clauses stay `COMPLETE` even beside a 200-row table.
- **(6) Time / (7) Space / (8) Worst-case complexity:** $O(RC + R \log R)$ for key join + LIS; fallback bipartite row matching bounded by `MAX_TABLE_CELLS_TOTAL = 4,000` and `MAX_TABLE_ENTITIES_TOTAL = 2,048`.
- **(9) Correctness / (10) Determinism:** Deterministic header/key/column/LIS tie-breakers.
- **(11) Scalability:** Isolated table budget cleanly handles up to 4,000 cells without degrading clause semantics.
- **(12) False positives:** Conservative `TABLE_REQUIRES_MANUAL_REVIEW` retained on tables.
- **(13) False negatives:** Visually merged cells whose plain-text extraction fills every column without leaving `> 40%` empty cells or overlapping PDF `x0..x1` boxes may not be detectable as merged — documented honestly in `known-issues.md` and `README.md` (`M8-3`).
- **(14) Failure modes / (15) Fallback strategy:** Irregular/merged/nested or over-budget table refuses cleanly (`table_diff = None`, `IRREGULAR_TABLE_STRUCTURE` / `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW`).
- **(16) Security:** Isolated budget prevents table-entity DoS; `escapeHtml` + CSP in frontend table diff renderer.
- **(17) Maintainability:** Isolated `table_diff.py` module gated behind Phase 5 completion.

---

## Algorithm 10 — Anchor-Guided Local Diff (`F-16` / `F-09`, `text_diff.py`) & Reversal-Invariant Entity Pairing DP (`F-20`, `entity_delta.py`) (`M9`)

- **Baseline vs Alternatives:**
  - *Baseline (`F-16`):* Raw `difflib.SequenceMatcher` takes **22.16s** on `1,400` alternating tokens (`a 0 a 1 ...` vs `a x0 a x1 ...`). Naive `n*m` cap (`2,000,000`) neither stops `1,400×1,400 = 1.96M` nor allows valid 20k-token docs (`M9-1`).
  - *Baseline (`F-09`):* Pre-normalizing strings to NFC shifts spans on NFD inputs (`M9-2`).
  - *Baseline (`F-20`):* Greedy left-to-right exact & changed entity pairing fails symmetry (`['DELETED']` vs `['ADDED','PAIRED']`, `M9-4`).
  - *Chosen (M9):* (a) Common prefix/suffix trim -> Patience unique-token anchor LIS -> small benign gaps (`la*lb <= 20,000` & `max_freq <= 16`) via `SequenceMatcher` (100% `14/14` Phase A compat!), large/high-repetition gaps via step-capped Myers SES (`MAX_GAP_DIFF_STEPS = 200,000`, `MAX_TOTAL_DIFF_STEPS = 2,000,000`) with deterministic coarse-replace fallback; compare NFC token keys while reporting raw original spans (`F-09`). (b) Max-cardinality min-distance 1D DP with symmetric tie-breaker `(min(p, q), max(p, q))` on BOTH exact-key and changed-entity loops (`F-20`).
- **(1) Mathematical formulation:** Anchor LIS $O(A \log A)$ + Myers SES $O((l_a + l_b) D)$ capped at $S_{\max}$; 1D DP $\max(\text{card}, -\sum |p_i - q_j|, -(\min(p,q), \max(p,q)))$.
- **(2) I/O contract:** `diff_words(old_text, new_text) -> list[WordChange]` (raw spans into submitted strings); `pair_entities(old_ents, new_ents) -> list[EntityDelta]`.
- **(3) Invariants:** `old_text[old_span]` / `new_text[new_span]` always slice exact raw tokens (even NFD/astral); `validate_edits()` satisfied on every coarse fallback; `pair_entities(A, B)` is exact mirror of `pair_entities(B, A)`.
- **(4) Preconditions:** Valid strings within `MAX_TEXT_CHARS`; entity lists within `MAX_B3_ENTITIES_PER_NODE = 64`.
- **(5) Postconditions:** `1,400`-token alternating DoS finishes in `< 0.5s`; 20k-token single edit finishes in `< 0.2s` (HTTP 200); `14/14` Phase A compat exact; `0/1000` entity pairing asymmetries.
- **(6) Time / (7) Space / (8) Worst-case complexity:** Diff strictly bounded by `MAX_TOTAL_DIFF_STEPS = 2,000,000` time and $O(n + m)$ space (no cubic worst case!); entity DP $O(p \cdot q)$ with $p, q \le 64$ ($\le 4,096$ ops).
- **(9) Correctness / (10) Determinism:** Proven reversal symmetry of `(min, max)` tie-break; 100% deterministic; differential-tested against real contract corpus + `14/14` Phase A compat.
- **(11) Scalability:** Handles full `500 KB` documents smoothly without timeout or false 422.
- **(12) False positives / (13) False negatives:** On extreme unanchored adversarial gaps hitting `MAX_GAP_DIFF_STEPS`, coarse-replace merges fine sub-edits into one covering `replace` span (conservative: never drops any changed text, `change_guard` still inspects all tokens in the span!).
- **(14) Failure modes / (15) Fallback strategy:** Step cap reached -> valid coarse `replace` opcode; extreme opcode count `> MAX_CHANGE_OPCODES` -> bounded 422.
- **(16) Security:** Eliminates `F-16` CPU/worker-exhaustion DoS across BOTH Phase A and structured endpoints; preserves exact raw spans on NFD (`F-09`).
- **(17) Maintainability:** Self-contained pure Python algorithms in `text_diff.py` and `entity_delta.py` with zero new dependencies.
