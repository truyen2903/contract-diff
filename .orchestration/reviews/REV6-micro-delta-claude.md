# Focused Micro-Delta Design Review, Revision 6 (Claude Code)

- **Date:** 2026-12-01.
- **Scope:** closure of `R5-M8-1`, `R4-M8-4` (remaining part) and `R4-A-1` (remaining part) in M8 and Algorithm Research, regressions introduced by those edits, and a quick check of `I-M7-1` propagation. The 11 locked specs were not re-reviewed.
- **Code baseline for experiments:** this worktree at `07d9d2d` plus its uncommitted changes (`app/engines` and `app/schemas` unmodified).
- **Independence:** limited. Revision 6 follows fixes proposed by an earlier Claude session. Design approval is not code approval.
- **Evidence labels:** **VERIFIED** = executed now (scripts in the session scratchpad only); **DERIVED** = from spec or code text.

## 0. Revision hashes (VERIFIED, SHA-256 first 12)

| Revision 6 file | Hash | Matches package |
|---|---|---|
| `M8-Phase6-table-diff-spec.md` | `0b4b4576a13b` | yes |
| `ALGORITHM-RESEARCH.md` | `cb9fb190d5fd` | yes |
| `REVISION-6-FINDING-LEDGER.md` | `14483ca902a4` | yes |

All 14 files listed in `snapshots/rev6/MANIFEST.json` match their recorded SHA-256.

Locked, unchanged, **approvals preserved** (11): SEC-F15.2-A `c55d2bb3ed8b`, SEC-F15.2-B `e7c052d74c80`, SHARED-DATA-MODEL `7e3308682434`, M2 `e25406e79bf5`, M3 `8308f7398724`, M4 `d1e8d4406abb`, M5 `43bd509c3bbd`, M6 `2024aecc737c`, M7 `cc72d4ecb1ff`, M9 `e7f55118386e`, TRACEABILITY-MATRIX `821945275506`.

## 1. Per-document verdicts

| Document | Verdict | Conditions |
|---|---|---|
| M8 | **APPROVED**, with mandatory implementation condition **I-M8-1** (two parts) | notes N6-1..6 |
| ALGORITHM-RESEARCH | **APPROVED** | note N6-7 |

Nothing is BLOCKED or CHANGES_REQUIRED. The M8 approval holds only if I-M8-1 is copied into `prompts/P6-tables.md`; that prompt does not contain it yet.

## 2. Finding closure

| Finding | Status | Basis |
|---|---|---|
| R5-M8-1 | **CLOSED** | §2.3(e) whole-line floor and §2.3(f) cross-reference/ambiguity retention; §3.1 keeps exclusion budget-only; §4 mandates Cases A–D. VERIFIED by prototype below |
| R4-M8-4 | **CLOSED** | DERIVED: any unassessed changed/added/deleted material or cross-ref scan gives `CRITICAL`, `CRITICAL_PRIORITY_CHANGE`, `TABLE_BUDGET_EXCEEDED`, manual review on table and owning row. Satisfies SHARED §3 `>= max(P_base, HIGH)`. The date-columns-plus-money-row test is mandated |
| R4-A-1 | **CLOSED** | VERIFIED: Algorithm 8 (9) is `[Design assumption]` with I-M7-1; Algorithm 9 (3) and (9) say "to be verified"; 11 × 17 = 187 numbered axes, none empty |

### Prototype of §2.3(e)/(f) on the current pipeline (VERIFIED)

Production functions applied per grid line, combined with the row result after removing grid entities from row B3.

| Case | Today | Exclusion only (Rev 5) | With (e)/(f) |
|---|---|---|---|
| B, unresolved reference in unchanged line | `HIGH`, review | `MEDIUM`, no review | `HIGH`, review, both warnings |
| C, TAB amount / currency columns | `CRITICAL` | `MEDIUM` | `CRITICAL` |
| D, TAB duration / unit columns | `HIGH` | `MEDIUM` | `HIGH`, `DATE_OR_DURATION_CHANGE` |
| E, currency column deleted (lines differ, aligned cells identical) | `CRITICAL` | `MEDIUM`, no review | `CRITICAL`, only under I-M8-1 part 1 |

Case A: VERIFIED that line-level extraction yields the `ĐIỀU 2` cross-reference target needed by the existing renumbered-target check; the full renumbering path was not prototyped.

`I-M7-1`: **faithfully propagated** into `prompts/P5-recovery.md` (both rules and the required test; N5-2 and N5-3 also present).

## 3. Mandatory implementation condition I-M8-1

**Part 1: define "changed grid line" by line text.**

- §2.3(e) lists "`MODIFIED` data row line". A row whose aligned cells are identical but whose line lost or gained a column could be read as `UNCHANGED` and skipped. §3.2 already defines a modified line as `old_row_line != new_row_line`, and the change log says every changed grid line, so this is a clarification.
- **Condition:** apply §2.3(e) to every matched line pair whose text differs, whatever `TableRowDiff.status` is, including lines changed only because a column was added, deleted or moved.
- **Why mandatory:** per-column evaluation of a deleted currency column yields no entity (VERIFIED for `đồng` and its header), so under the status reading Case E gives `HIGH` instead of `CRITICAL` (DERIVED).
- **Test:** TAB table `Hạng mục / Đơn giá / Tiền tệ`; delete `Tiền tệ`; the owning row is `CRITICAL`.

**Part 2: extraction limit errors inside table diff are unassessed material.**

- VERIFIED: a line with 17 money values per side raises `AlignmentResultTooLargeError` (`B3 entity pairing limit exceeded`, 256 candidates); 16 passes. §3.1 covers only `table_cells` and `table_entities` overflow.
- **Condition:** catch the per-cell and per-line limits (64 entities, 256 pair candidates) inside `table_diff`, and treat that material as unassessed: `INCOMPLETE_BUDGET` with the §3.1 `CRITICAL` floor. The error must not become an HTTP error or blank non-table clauses.
- **Test:** one changed row with 17 money columns plus an unrelated `30 → 90 ngày` clause: table `CRITICAL`, the clause stays `COMPLETE HIGH`.

## 4. Known limitations and optional improvements (not blocking)

- **N6-1 (evidence home, recommended):** whole-line entity deltas have no field: `TableRowDiff` has none, and the grid is excluded from row B3. In Cases C and D priority and warnings survive, but the response may carry no money or duration delta or signal, which it does today. At least union the signal types into the owning row. Any entity stored must use offsets shifted into `own_text`.
- **N6-2:** §2.3 does not state the `classify_pair` arguments for cells and lines. VERIFIED: an added line classified with node type `ARTICLE` is `CRITICAL`, with `CLAUSE` it is `HIGH`. Use the latter to match step (d).
- **N6-3 (DERIVED):** the 30-row test text says 4 entities. With three money columns the whole line yields 6 plus 2 from the cell. The `<= 2,048` assertion still holds; do not assert 4.
- **N6-4:** an over-budget grid whose cross-reference scan cannot finish is `CRITICAL` even when nothing changed. Conservative; applies only on overflow.
- **N6-5:** on overflow, specific warnings from the unassessed part (duration, cross-reference) are replaced by the overflow set plus `CRITICAL` and review. This complies with SHARED §3.
- **N6-6 (DERIVED):** heuristic row matching is not floored at the unpaired baseline. The locked SHARED §3 matrix for M8 requires priority aggregation and exclusion rules only.
- **N6-7 (research):** Algorithm 3 (3) and (9) tag the S8 floor `[Proven]` although M3 is not implemented. It follows from the `max` formula of the approved M3 spec, so it is defensible as a design property; wording could say so. Earlier Claude reviews did not raise it.

## 5. Readiness

- All 13 specifications now have design approval. Implementation conditions still apply: I-SB-1..3 (SEC-F15.2-B), I-M7-1 (M7), I-M8-1 (M8).
- M8 remains behind the sequential gate: M7 implemented, committed and through Gate 6 first.

## 6. Verification run

| Check | Result |
|---|---|
| Spec, ledger and manifest hashes | match |
| Research axis count | 11 × 17 = 187 |
| `I-M7-1` text in `prompts/P5-recovery.md` | present |
| §2.3(e)/(f) prototype, Cases B–E | table in §2 |
| Per-line pairing limit, 16 vs 17 values | I-M8-1 part 2 |
| `classify_pair` on added line | N6-2 |

**Not verified:** no Revision 6 design is implemented; the test suite was not run; table diff, budgets and the overflow floor were not executed as product code; §4 acceptance tests, serialized result size for 300-row tables, PDF-geometry parsing and the frontend were not checked.

No source, test, frontend or specification file was edited; nothing was committed, merged or pushed; no external agent was called. The only file written in the repository is this report.

AEDD-DONE
