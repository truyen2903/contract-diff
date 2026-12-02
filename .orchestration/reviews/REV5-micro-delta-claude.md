# Focused Micro-Delta Design Review, Revision 5 (Claude Code)

- **Date:** 2026-12-01.
- **Scope:** closure of the 8 Revision 4 findings in M3, M7, M8 and Algorithm Research. The 9 locked specs were not re-reviewed.
- **Code baseline for experiments:** this worktree at `07d9d2d` plus its uncommitted changes (seven files under `app/core`, `app/extractors`, `app/services`; `app/engines` and `app/schemas` are unmodified). This is newer than the Revision 4 review baseline (`4cb6259`).
- **Independence:** limited. Earlier Claude sessions reviewed these specs and several designs follow their recommendations. Design approval is not code approval.
- **Evidence labels:** **VERIFIED** = executed now (scripts in the session scratchpad only); **DERIVED** = from spec or code text; **ASSUMPTION** = not checked.

## 0. Revision hashes (VERIFIED, SHA-256 first 12)

| Revision 5 file | Hash | Matches package |
|---|---|---|
| `REVISION-5-FINDING-LEDGER.md` | `22e7323966a1` | yes |
| `M3-alignment-correctness-spec.md` | `8308f7398724` | yes |
| `M7-Phase5-relationship-recovery-spec.md` | `cc72d4ecb1ff` | yes |
| `M8-Phase6-table-diff-spec.md` | `db1552fd80bf` | yes |
| `ALGORITHM-RESEARCH.md` | `76948ed23ff8` | yes |

Locked, all unchanged, **approvals preserved**: SEC-F15.2-A `c55d2bb3ed8b`, M6 `2024aecc737c`, M9 `e7f55118386e`, TRACEABILITY-MATRIX `821945275506`, SEC-F15.2-B `e7c052d74c80`, SHARED-DATA-MODEL `7e3308682434`, M2 `e25406e79bf5`, M4 `d1e8d4406abb`, M5 `43bd509c3bbd`.

(The package line counts differ slightly from `wc -l` for M3 and the ledger; the hashes match, so this has no effect.)

## 1. Per-document verdicts

| Document | Verdict | Open items |
|---|---|---|
| M3 | **APPROVED** | note N5-1 |
| M7 | **APPROVED**, with mandatory implementation condition **I-M7-1** | notes N5-2, N5-3 |
| M8 | **CHANGES_REQUIRED** | R5-M8-1, R4-M8-4 (remaining part) |
| ALGORITHM-RESEARCH | **CHANGES_REQUIRED** | R4-A-1 (remaining part) |

Nothing is BLOCKED.

## 2. Revision 4 finding closure

| Finding | Status | Basis |
|---|---|---|
| R4-M3-1 | **CLOSED** | VERIFIED: the §1.3 snippet gives the same priority as production unpaired rows on three pairs (`CRITICAL`, `HIGH`, `CRITICAL`). Worked example and §5 assertion corrected |
| R4-M7-1 | **CLOSED** | DERIVED: rule 5 now needs a label/punctuation-only residual; VERIFIED: both exception splits have lexical residuals, so they take rule 6. Member rows: see I-M7-1 |
| R4-M7-2 | **CLOSED** | DERIVED: §2.4(3) and §4 now accept rejection or S8-safe recovery |
| R4-M8-1 | **CLOSED** for the two reported cases | Header and added/deleted-column assessment added; VERIFIED: both cell inputs classify `CRITICAL`. The wider exclusion problem is R5-M8-1 |
| R4-M8-2 | **CLOSED** | DERIVED: union formulas at row, table and owning row; VERIFIED: the modality cell classifies `CRITICAL` with `CRITICAL_PRIORITY_CHANGE` |
| R4-M8-3 | **CLOSED** | VERIFIED: per-row projection passes the real `validate_edits` for no-space PIPE, spaced PIPE, TAB and space-joined rows, with 0 failures in 3,000 random reorder/insert/delete cases each (prototype of §3.2) |
| R4-M8-4 | **REMAINING** (one part) | Charging rule and tests are now consistent; the over-budget priority rule still contradicts SHARED §3 (§3.2 below) |
| R4-A-1 | **REMAINING** (narrow) | Two statements still claim proof or verification that does not exist (§3.3 below) |

## 3. Blocking findings

### 3.1 R5-M8-1: excluding the whole grid from row B3 drops evidence that cell evaluation never produces (Business safety, CRITICAL)

- **Location:** M8 §3.1 ("Add BOTH `old_grid.span` and `new_grid.span` to `exclude_spans`", line 86) with §2.3 (unchanged cells are never evaluated; each cell is extracted on its own).
- **Contract broken:** SHARED §3 S8 (M8 "grid-span exclusion" may not lower `review_priority` or clear `needs_review`). The M8 change log says exclusion is restricted to evaluated cells; the body excludes the whole grid.
- **Origin:** present since the earlier conditional-exclusion design. My Revision 4 review did not catch it.
- **Counterexamples** (VERIFIED by running the current pipeline, then the same pipeline with grid entities removed from row B3; cell extraction checked separately):

| Case | Today | Under M8 §3.1 |
|---|---|---|
| A. Unchanged cell `theo Điều 2`; that article is renumbered | `UNCHANGED HIGH`, review, `INTERNAL_CROSS_REFERENCE_RISK` | `LOW`, **review = false** |
| B. Unchanged cell `theo khoản nêu trên`; another cell edited | `HIGH`, review, `UNRESOLVED_CROSS_REFERENCE`, `AMBIGUOUS_ENTITY` | `MEDIUM`, **review = false** |
| C. TAB table, columns `Đơn giá` / `Tiền tệ`: `2.000.000` → `2.500.000` | `CRITICAL` | `MEDIUM` (`UNEXPLAINED_NUMBER_CHANGE` only) |
| D. TAB table, columns `Thời hạn` / `Đơn vị`: `30` → `90` | `HIGH`, `DATE_OR_DURATION_CHANGE` | `MEDIUM` |

  C and D happen because `2.500.000<TAB>đồng` is a `MONEY` entity on the line, while the cells `2.500.000` and `đồng` yield nothing. A also affects rows with no edit at all. Restricting exclusion to compared cells would not fix C or D.
- **Minimal fix:** let exclusion change only which budget is charged, not what the owning row can see. For each excluded grid:
  1. run the existing extraction, pairing and classification on each **changed grid line** as a whole (old line and new line), and take `max` with the cell results;
  2. on **every** grid line, changed or not, keep cross-reference and ambiguity detection, including the existing post-classification steps (unresolved reference, renumbered target);
  3. charge both to `table_entities`, and adjust the §2.3 "0 charge" sentence and §4 counts if needed.
- No locked spec needs to change: SHARED §3 states when a grid **may** be excluded, not that excluding is enough.
- **Test:** A–D keep today's priority, warnings and `needs_review` or higher.

### 3.2 R4-M8-4 (remaining): over-budget priority can fall below what SHARED requires (Business safety, HIGH)

- **Location:** M8 §3.1, `review_priority = max(assessed_max_priority, "HIGH")` (line 94). SHARED §3: an `INCOMPLETE_BUDGET` grid stays in row B3 "or enforces `>= max(P_base, HIGH)` + `needs_review = True`, NEVER dropping a price edit below `CRITICAL`". The M8 change log writes `max(assessed, P_base_or_HIGH)`; the body does not.
- **Why it matters:** "priority-first" order is by structural category (header, columns, modified cells, rows), not by risk, and entity overflow has no assessment of the remainder.
- **Counterexample (DERIVED):** 300 rows × 4 modified date columns = 2,400 entities > 2,048, plus one added row holding money. Rows are step (d), after modified cells (c), so the money row is never assessed. Table and owning row become `HIGH`. With 8 or more tables the per-table cap is 256, so a much smaller table reaches this.
- The mandated 300-row overflow test uses money columns, so it passes with the weak rule.
- **Minimal fix:** if any changed, added or deleted material is left unassessed, the table and owning row are `CRITICAL` with `CRITICAL_PRIORITY_CHANGE` (this applies only on overflow). Alternatively compute `P_base` for the remainder.
- **Test:** the date-columns-plus-money-row case gives `CRITICAL`.

### 3.3 R4-A-1 (remaining): epistemic tags (Documentation, MEDIUM)

- Line 191, Algorithm 8 (9) still reads "`[Proven]` S8 priority monotonicity & positional 1-to-1 entity matching". M7 is not implemented; axis (3) of the same algorithm was correctly changed to `[Design assumption]`. This is the statement R4-A-1 asked to relabel.
- Line 208, Algorithm 9 (3) ends "verified by M8 tests". No M8 tests exist.
- Algorithm 9 (3) also states price and modality safety that §3.1 and §3.2 above contradict.
- **Fix:** retag line 191 as `[Design assumption]`; write "to be verified by M8 tests"; align Algorithm 9 after the M8 edits.
- **Checked and acceptable:** VERIFIED 11 × 17 = 187 numbered axes present. Algorithm 7 (3) now states the conservative direction. Algorithm 11 (1) matches the M9 lexicographic pair key (N4-8 closed).

## 4. Mandatory implementation condition for M7

**I-M7-1: member rows must obey the same floor as the relation.**

- **Gap:** §3 step 3 (line 84) reclassifies a moved entity on a member row "if and only if" the positional test passes, with no condition about other edits. Step 6 sets only `relation.review_priority`.
- **Locked rule:** SHARED §3 permits this reclassification only with exact 1-to-1 verbatim spans **and zero net polarity/scope/number edit** in the surrounding clause; otherwise `max(P_sem, P_base)` is retained. M7 declares verbatim conformance to SHARED, so SHARED governs. This is why M7 is approved rather than returned.
- **Condition:**
  1. apply step 3 entity reclassification only when every step 5 condition holds for the relation;
  2. otherwise member rows keep their own `entity_deltas`, `review_priority` and warnings, never lower than before recovery.
- **Required test:** old `Bên B bồi thường … kho lạnh trung tâm. Phí bồi thường tối đa là 5 triệu đồng.`, split so part 1 gains `trừ lỗi bên thuê` and the money sentence becomes part 2. Both member rows stay `CRITICAL` (VERIFIED: both are `CRITICAL` today). Following step 3 alone, the base row would fall to `MEDIUM`.
- This text must be copied into the M7 implementation prompt.

## 5. Known limitations and optional improvements (not blocking)

- **N5-1 (M3, test design):** VERIFIED on a re-implementation of §1.2: with five unrelated filler clauses, the three party-name pairs miss the median-IDF condition (the equal-amount pair can still enter through the shared-entity alternative, which my re-implementation did not model). With four filler clauses that repeat wording, the party-name pairs are admitted. The §5 test must assert admission, as written, or it exercises nothing. Recall limitation remains as disclosed.
- **N5-2 (M7):** define "sentence punctuation" as an explicit set (for example `. , ; :`). `%` and `-` are punctuation in Unicode terms; the entity and number guards are a second line, not a definition. Moving a split point can change scope with no word change; the result stays `MEDIUM` with review, as SHARED accepts.
- **N5-3 (M7, schema):** `SPLIT_MOVED_UNCHANGED` is not a legal `pairing_status` (`PAIRED | ADDED | DELETED | AMBIGUOUS`, `alignment.py:204`). Implement it as omission of the delta plus `evidence_basis`; do not widen the enum outside SHARED.
- **N5-4 (M8, DERIVED):** a header currency change such as `(VND)` → `(USD)` without a number yields no money entity. This is no worse than flat extraction of bare numbers today.
- **N5-5 (research):** several axes, mostly (2), (4) and (13)–(17), carry no epistemic tag. Descriptive text; optional.

## 6. Readiness

- M3 is approved and, after its upstream code gates, unblocks M4 → M5 → M6 → M7 in DAG order. M7 carries I-M7-1.
- M8 needs two edits (§3.1 exclusion floor, §3.1 overflow priority) and their tests. No redesign of table alignment or diff projection.
- Algorithm Research needs two wording edits plus alignment with the M8 edits.

## 7. Verification run

| Check | Result |
|---|---|
| 13 spec hashes (4 Revision 5 specs, 9 locked) and ledger | match |
| M3 `P_base` snippet vs production unpaired rows | equal on 3 pairs |
| M3 gate re-implemented from spec text | N5-1 |
| M7 exception splits and moved-money split on current pipeline | §2, I-M7-1 |
| M8 grid exclusion simulated on current pipeline (4 cases) | R5-M8-1 |
| M8 per-row projection with real `validate_edits` | passes |
| M8 per-cell classification of modality, header percentage, money column | `CRITICAL` |
| Research axis count and tags | 11 × 17; §3.3 |

**Not verified:** no Revision 5 design is implemented; the test suite was not run; the M8 exclusion and the M3 gate were simulated from spec text, not run as product code; the over-budget counterexample is arithmetic on the spec; exact M7 composite scores, PDF-geometry parsing of real files and the frontend were not checked.

No source, test, frontend or specification file was edited; nothing was committed, merged or pushed; no external agent was called. The only file written in the repository is this report.

AEDD-DONE
