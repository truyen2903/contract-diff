# Focused Delta Re-Challenge, Revision 4 (Claude Code)

- **Date:** 2026-12-01. Specs in `.orchestration/specs/`; code = `4cb6259` plus the uncommitted working tree of this worktree.
- **Scope:** closure of my Revision 3 blockers and new contradictions introduced by Revision 4. **H3a8 and SEC-F15.2-A code were not reviewed** (Codex).
- **Independence:** limited. Earlier Claude sessions wrote Packages #01/#02 and the Revision 3 review; several Revision 4 designs follow my recommendations. Design approval is not code approval.
- **Evidence labels:** **VERIFIED** = executed now (scripts in the session scratchpad only); **DERIVED** = from spec/code text; **ASSUMPTION** = not checked.
- **Locked approvals:** SEC-F15.2-A `c55d2bb3ed8b`, M6 `2024aecc737c`, M9 `e7f55118386e`, TRACEABILITY-MATRIX `821945275506` are byte-identical and stay **APPROVED** (one note: N4-9).
- All ten Revision 4 hashes matched the package table.

## 1. Per-document verdicts

| Document | SHA-256 (12) | Verdict | Open items |
|---|---|---|---|
| SEC-F15.2-B | `e7c052d74c80` | **APPROVED** | 3 mandatory implementation conditions (I-SB-1..3) |
| SHARED-DATA-MODEL | `7e3308682434` | **APPROVED** | notes N4-1..3 |
| M2 | `e25406e79bf5` | **APPROVED** | note N4-2 |
| M3 | `0636c12116bf` | **CHANGES_REQUIRED** | R4-M3-1 |
| M4 | `d1e8d4406abb` | **APPROVED** | note N4-4 |
| M5 | `43bd509c3bbd` | **APPROVED** | note N4-5 |
| M7 | `b49b9a0bfffc` | **CHANGES_REQUIRED** | R4-M7-1, R4-M7-2 |
| M8 | `c2cd94647e7a` | **CHANGES_REQUIRED** | R4-M8-1..4 |
| ALGORITHM-RESEARCH | `e6b9974257e6` | **CHANGES_REQUIRED** | R4-A-1 (follows M7/M8) |

## 2. Revision 3 finding closure

| Finding | Status | Basis |
|---|---|---|
| R3-SB-1 | **CLOSED** | DERIVED: image XObjects are skipped; image-heavy control is mandated |
| R3-SB-2 | **CLOSED** | Memory cap is now the stated guarantee, wraps `count_pdf_pages`, residuals listed. Status-code mechanism is wrong: I-SB-1 |
| R3-SB-3 | **CLOSED** | Counting moved to the interpreter loop. Counter sharing must be stated: I-SB-2 |
| SDM-3 | **CLOSED** | DERIVED: all three markers legal on paired and unpaired members |
| M2-2 | **CLOSED** | `UNCHANGED` + `LABEL_CHANGED` + `LabelChange(ADDED/DELETED)` (see N4-2) |
| M3-2 | **REMAINING** (narrow) | The floor rule and lists are there; its worked example and test allow `CRITICAL → HIGH` (R4-M3-1) |
| M5-1 | **CLOSED** | VERIFIED: the counterexample gets `AMBIGUOUS_CLAUSE_ALIGNMENT` on both paths (see N4-5) |
| M7-1 | **CLOSED** | Priority floor + mandatory review + disclosure meet the Revision 3 closure criterion |
| M7-2 | **CLOSED** | Schema-legal split/merge/restructure rows |
| M8-1 | **REMAINING** | Design works for `a \| b` tables only; acceptance test cannot pass (R4-M8-3, R4-M8-4) |
| R3-M8-1 | **REMAINING** | R4-M8-1, R4-M8-2 |
| R3-X1 | **CLOSED** | DERIVED: shared types defined; M3/M4/M7/M8 text self-contained |
| R3-X2 | **CLOSED** | S8 stated centrally with a test mandate; instances still open are listed above |
| A-1 | **CLOSED** | VERIFIED: 11 algorithms × 17 numbered axes; Algorithms 3 and 7 rewritten |

Counts match the package: M3 stopwords 47, scaffold phrases 22.

## 3. Blocking findings

### 3.1 R4-M8-1: header cells and added/deleted columns lose their evidence (Business safety, CRITICAL)
- **Location:** M8 §2.3 (entity extraction only for `MODIFIED` cells and `ADDED`/`DELETED` rows), §3.1 (whole grid span excluded when `COMPLETE`); SHARED §3 S8.
- **Counterexamples** (in-article tables):

| Edit | Today (VERIFIED) | Under M8 as written (DERIVED) |
|---|---|---|
| Delete the column `Đơn giá` holding `5.000.000 đồng`, `7.000.000 đồng` | `CRITICAL` | `HIGH` (rows unchanged, column rule gives only `>= HIGH`) |
| Header `Giá sau giảm 5%` → `Giá sau giảm 15%` | `CRITICAL` | `MEDIUM` (header is not a data row; table result `LOW`) |

- In the second case the row-level guard still emits `UNEXPLAINED_NUMBER_CHANGE` (VERIFIED), so review stays on but priority drops.
- **Minimal fix:** exclude from row B3 only the spans of data cells that table diff actually compared. Header cells and added/deleted columns either stay in row B3 or are assessed like added/deleted rows (escalating to `CRITICAL` for money, percentage, modality).
- **Test:** both rows above stay `CRITICAL`.

### 3.2 R4-M8-2: warnings and review are not aggregated from cell to table (Correctness, HIGH)
- **Location:** M8 §2.3 step 3 defines only **priority** aggregation cell → row → table; §3.1 takes `row.warnings` from `t.warnings` and sets `needs_review = bool(warnings)`.
- **Counterexample:** in-article table, cell `được từ chối` → `phải từ chối`. Today `CRITICAL`; with the grid excluded the row guard returns `[]` (VERIFIED). If `TableDiffResult.warnings` does not collect the cell warnings, the row is `CRITICAL` with no warning, and the existing validator raises `critical priority requires review` (`alignment.py`), giving HTTP 500.
- **Minimal fix:** `TableRowDiff.warnings` = union of cell and own warnings; `TableDiffResult.warnings` = union of row, column and own warnings; `needs_review = bool(warnings)` at each level.
- **Test:** modality-only cell change returns HTTP 200, `CRITICAL`, `needs_review=True`.

### 3.3 R4-M8-3: cell-level opcodes are rejected for tables without spaces around `|` (Correctness, HIGH)
- **Location:** M8 §3.2 step 2-3; M4 §3.1 allows `PIPE` grids with no spaces.
- **VERIFIED** with the real `validate_edits`: rows `M2|2.000.000|kg` → `M2|2.500.000|kg` with an exact cell-span `replace` raise `mismatched unchanged opcode prefix`. The same edit written `M2 | 2.000.000 | kg` is accepted. `validate_edits` works on whitespace tokens, so a cell inside a larger token cannot be addressed.
- **Minimal fix:** widen each projected opcode to whole whitespace tokens (or diff per grid line by whitespace tokens and keep exact cell spans only in `TableCellDiff`).
- **Test:** pipe table without spaces, tab table, and PDF-geometry table pass response validation.

### 3.4 R4-M8-4: the 300-row acceptance test and the over-budget rule contradict the rest (Spec contradiction, HIGH)
- §4 expects `1,500` cells with `4` money columns to charge `2,400 > 2,048` `table_entities` and become `INCOMPLETE_BUDGET`. Under §2.3 only changed cells and added/deleted rows are extracted, so one changed cell charges about 2 entities. The test cannot pass as written (DERIVED).
- If all cells are meant to be charged, the one changed cell may fall beyond the cap, and §3.1 then gives `max(assessed, HIGH)`. SHARED §3 requires `>= max(P_base, HIGH)` and "NEVER dropping a price edit below CRITICAL".
- **Minimal fix:** state which cells are charged; assess changed, added and deleted cells first; for an over-budget grid either keep it in row B3 or use `max(P_base, HIGH)` as SHARED says; correct the test numbers.

### 3.5 R4-M7-1: split/merge can lower `HIGH → MEDIUM` for a changed clause (Business safety, CRITICAL)
- **Location:** M7 §3 rule 5 ("zero residual entities/negations/numbers changed" → `review_priority = "MEDIUM"`). SHARED §3 requires zero net polarity, **scope** or number edit; M7 drops "scope" and nothing detects it.
- **Counterexample:** old clause `Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm. Bên B bàn giao chứng từ vận chuyển cho bên A.` Split in two, and the first part gains an exception: `… tại kho lạnh trung tâm trừ lỗi bên thuê.`
- **VERIFIED:** residual opcode is the new exception text; guard returns `[]`; no entities; fragment coverage `0.80`/`1.00` (limit `0.70`); `s_body(u, concat) = 0.896` vs `s_body(u, v1) = 0.716`. Today the added row is `HIGH`. Under rule 5 the relation is `MEDIUM` with `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"`, although the content is not verbatim. (Composite `S` estimated above `0.75`, not computed exactly.)
- `trừ trường hợp bất khả kháng` behaves the same (coverage `0.706`).
- **Minimal fix:** rule 5 applies only when the residual consists of labels, numbering and punctuation. Any other added, removed or replaced word keeps `max(P_sem, P_base)`.
- **Test:** the two exception variants are not below `HIGH`; the clean verbatim split stays `MEDIUM`.

### 3.6 R4-M7-2: a mandated rejection test cannot pass (Test contradiction, MEDIUM)
- **Location:** M7 §2.4(3) and §4 ("all 3 rejected by common-run residue check").
- **VERIFIED:** on the shared-suffix pair (`Công ty bảo mật dữ liệu …` / `Công ty sửa mái …`) the common run is 13/17 and the check fires, but the residue cosine is `0.322 >= 0.25`, so it is not rejected. Both residues keep `công ty`. In a two-text corpus the value is about `0.29`, still above the limit; only a larger corpus where those words are common could change it.
- **Minimal fix:** change the expectation to "either rejected, or recovered with `>= max(P_base)` and `needs_review`" (S8 already makes this safe). No change to the gate is required.

### 3.7 R4-M3-1: the floor's worked example and test permit `CRITICAL → HIGH` (Business safety, HIGH; two-line fix)
- **Location:** M3 §1.3 step 1-2 and §5 ("NEVER drop below `HIGH`").
- **VERIFIED:** today the `Công ty Minh Long … bảo mật …` / `… sửa chữa mái …` rows are **`CRITICAL`** `DELETED` and `ADDED`, not `HIGH`. `classify_pair` raises `CRITICAL` only through `deltas`; called with entities but `deltas=[]` it returns `HIGH` (VERIFIED with a money entity). The spec says to call it "over `old_entities`", states `P_base = HIGH` for this case, and tests only `>= HIGH`. An implementation that passes no deltas satisfies the spec's test and still downgrades.
- **Correction of my own report:** Revision 3 §3.3 said these unpaired rows are `HIGH`. That was derived, not run, and was wrong.
- **Minimal fix:** define `P_base` as the priority the unpaired row gets from the production path: `classify_pair` with `deltas = pair_entities(old_entities, [], [])` (and mirrored for `ADDED`). Correct the example, and test `paired.priority >= priority of the same rows produced unpaired by the pipeline`, on a corpus where the pair is actually admitted.
- **Note:** in a two-clause corpus the `Công ty` pair fails the median-IDF condition and is not admitted at all (VERIFIED on a re-implementation of §1.2), so such a test would not exercise the floor.

### 3.8 R4-A-1: research statements that the above disprove (Documentation, MEDIUM)
- Algorithm 9 marks as `[Proven]` that the owning row never drops below `CRITICAL` on price/modality edits and that projected opcodes satisfy `validate_edits()` (false: §3.1, §3.3). Algorithm 8 marks zero downgrade on heuristic relations as guaranteed (false: §3.5).
- Algorithm 7 says "provably identical" (false in the conservative direction: N4-5).
- **Fix:** correct after M7/M8; relabel as design assumptions until tests exist.

## 4. SEC-F15.2-B implementation conditions

The containment design is sound and the acceptance tests check outcomes, so these do not block approval. They must reach the implementation prompt, because following the text literally fails the tests.

- **I-SB-1 (HTTP 422 mapping).** Two stated mechanisms do not work.
  - VERIFIED: a `MemoryError` inside pdfplumber arrives as `PdfminerException`, which is neither `MemoryError` nor `ValueError`; the current `raise_invalid_pdf` re-raises the wrapper, so `worker_main` reports `failed` (HTTP 500). Map a `MemoryError` cause to `PDFResourceLimitError` in the extractor.
  - VERIFIED on Windows 11 with a 256 MiB process limit: the process is **not killed**; the allocation raises `MemoryError`, and `PeakProcessMemoryUsed` was 110 MiB, so `peak >= limit` is false. Do not use that test to classify crashes. A native crash after a refused allocation would still be 500; say so.
- **I-SB-2 (shared counters).** DERIVED from `pdfminer.pdfinterp`: Form XObjects run in `subinterp()` → `self.__class__(...)`, a new instance. Per-instance `page_ops`, `xobject_calls` and `xobject_depth` would reset at every level, and the fan-out bomb passes. Share one counter object across sub-interpreters.
- **I-SB-3 (operator ceiling calibration).** `100,000`/page and `400,000` total now cover every operator. The two repository fixtures use 0.32 operators per character (VERIFIED), so 500k characters is about 160k. ASSUMPTION: generators that position each glyph separately use several operators per character and could be rejected within the document limit. Calibrate these like the memory limit and add such a fixture. Also: the preflight deadline raises `PDFResourceLimitError` (422) although timeout is specified as 504; use the timeout error.

VERIFIED: worker baseline after imports is 35 MiB, so the `< 128 MiB` assertions are plausible.

## 5. Non-blocking notes (backlog)

- **N4-1 (SHARED/M9):** SHARED §3 adds a `>= HIGH` floor for approximate diffs that the locked M9 text does not contain. M9 implementers must apply SHARED.
- **N4-2 (SHARED/M2):** state `parent_status` for cross-type rows. The existing rule would give `CHANGED` for an old clause paired with a new root paragraph, which requires a move category and would conflict with the `M2-2` `UNCHANGED` row. Suggested: `None` when `cross_type_match`.
- **N4-3 (SHARED):** "Any non-verbatim / altered / unmatched entity or guard warning" should say "any non-verbatim text" to match R4-M7-1.
- **N4-4 (M4):** `PDF_GEOMETRY` needs word x-coordinates; the current layout keeps only line boxes. Capturing words is part of M4 work.
- **N4-5 (M5):** condition (b) certifies the case-variant example that the same row says falls through, and it warns where the full path does not (VERIFIED: two articles with the same title give no warnings today). The error is on the safe side. Deleting condition (b) makes the equivalence claim true. Define "body" for articles with children (the code anchors on `anchor_key`).
- **N4-6 (M8):** the gap-spanning `replace` in §3.2 is an approximate diff before M9; consider setting `DIFF_SEGMENT_APPROXIMATED`.
- **N4-7 (M3):** in small corpora no shared word reaches the median IDF; `audit_p02 F-02` is admitted only through the shared-entity alternative (VERIFIED on a re-implementation). Recall limitation.
- **N4-8 (research):** Algorithm 11 describes a tie-break (additive per-edge) different from the locked M9 text (lexicographic key list).
- **N4-9 (locked artifacts):** hashes unchanged; M9 still names SHARED Revision 3. No locked approval is withdrawn.

## 6. Readiness

- Approved and implementable in DAG order after their upstream code gates: SEC-F15.2-B (with I-SB-1..3), M2.
- M3 needs a two-line change and then unblocks M4 and M5 in sequence.
- M7 needs one rule and one test expectation. M8 needs four edits. None requires a redesign.

## 7. Verification run

| Check | Result |
|---|---|
| Spec hashes (Rev 4 and locked) | match |
| Current pipeline on in-article table edits, duplicates, splits | §3.1, §3.5, N4-5 |
| `validate_edits` with projected cell opcodes | §3.3 |
| M3 gate and M7 residue check re-implemented from spec text | §3.6, §3.7, N4-7 |
| 30/100/300-row sizes | diff products 165,649 / 1,734,489 / 15,342,889; B3 token operations 5,436 at 300 rows, under 20,000 |
| Windows Job Object memory limit; pdfplumber exception wrapping | I-SB-1 |
| Operator counts on repository PDF fixtures; worker baseline memory | I-SB-3 |
| Research axis count | 11 × 17 |

**Not verified:** no Revision 4 design was implemented; the full test suite was not run; POSIX `RLIMIT_AS` and the RSS watchdog; PDF bombs were not re-measured (Revision 3 measurements stand); exact M7 composite score; frontend behaviour. R3-X1 restoration was checked by reading, not by a line-by-line diff against every snapshot.

No source, test, frontend or specification file was edited; nothing was committed; `C:\Users\Admin\contract-diff` was not modified; no external agent was called.

AEDD-DONE
