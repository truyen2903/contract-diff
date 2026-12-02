# Focused Design Re-Challenge, Revision 3 (Claude Code)

- **Date:** 2026-12-01. Specs in `.orchestration/specs/`; code = `4cb6259` plus the uncommitted H3a7 working tree.
- **Scope:** delta review of the Package #02 design findings (`SEC-1`..`A-1`) and new problems introduced by Revision 3. **H3a7 code was not reviewed** (Codex, `DEC-REVIEWER-H3a7-20261201`); `H6-*` rows are not judged here.
- **Independence:** limited. Earlier Claude sessions orchestrated H3a work, wrote Packages #01/#02, and several Revision 3 designs follow my recommendations (`page.close()`, process memory cap, A/B split). One earlier recommendation of mine (compound exemption) was wrong. Design approval is not code approval.
- **Evidence labels:** **VERIFIED** = executed now (scripts in the session scratchpad only); **DERIVED** = from spec/code text; **ASSUMPTION** = claim without evidence.

## 1. Verdict matrix

| Item | SHA-256 (12) | Verdict | Blocking items | Readiness |
|---|---|---|---|---|
| SEC-F15.2-A | `c55d2bb3ed8b` | **APPROVED** | none | Can be implemented now, with note N-A1 in the test |
| SEC-F15.2-B | `b6487a440b32` | **CHANGES_REQUIRED** | R3-SB-1, R3-SB-2, R3-SB-3 | Redesign of two layers |
| SHARED-DATA-MODEL | `ac0315af8545` | **CHANGES_REQUIRED** | SDM-3, M2-2, R3-X1 (missing types) | Small table edit plus type definitions |
| M2 | `101735a7c8b1` | **CHANGES_REQUIRED** | M2-2 (and SDM-3 in the table M2 enforces) | Small edit |
| M3 | `c279fd325191` | **CHANGES_REQUIRED** | M3-2, R3-X1 | Priority rule plus restored text |
| M4 | `a9e36a1ce070` | **CHANGES_REQUIRED** | R3-X1 only | All three M4 findings closed; restore text |
| M5 | `410607be2a66` | **CHANGES_REQUIRED** | M5-1 | One condition plus `RoutingMetadata` type |
| M6 | `2024aecc737c` | **APPROVED** | none | Ready in sequence (after M5) |
| M7 | `347b807d111c` | **CHANGES_REQUIRED** | M7-1, M7-2, R3-X1 | Not implementable as written |
| M8 | `bf90fad63bcf` | **CHANGES_REQUIRED** | M8-1, R3-M8-1, R3-X1 | Not implementable as written |
| M9 | `e7f55118386e` | **APPROVED** | none | Ready in sequence; uses the `routing_metadata` type M5 must define |
| Cross-milestone architecture | n/a | **CHANGES_REQUIRED** | R3-X1, R3-X2 | DAG (X-2) and safety suite (X-1) closed |
| TRACEABILITY-MATRIX | `821945275506` | **APPROVED** | none | Notes only |
| ALGORITHM-RESEARCH | `74eb087e8415` | **CHANGES_REQUIRED** | A-1 | Document edit |
| Traceability and research completeness (combined) | both above | **CHANGES_REQUIRED** | A-1 | |

Ledger read: `REVISION-3-FINDING-LEDGER.md` `bb553dc909d7`. All hashes matched the package table.

## 2. Package #02 finding resolution

| Finding | Status | Basis |
|---|---|---|
| SEC-1 | **CLOSED** | VERIFIED: `page.close()` leaves textmap `currsize == 0`, later re-read of page 1 is identical; retained 0.18 MiB for 25 pages vs 87.9 MiB with `flush_cache()` |
| SEC-2 | **REMAINING** | R3-SB-1/2/3 |
| SEC-3 | **CLOSED** | DERIVED: counting `len(to_unichr(cid))` with `(cid:N)` fallback covers the 1→200 expansion |
| SEC-4 | **CLOSED** | Tests now measure resources (threshold note N-A1) |
| SDM-1 | **CLOSED** | DERIVED: the 8 invariants reject the contradictory-ownership cases |
| SDM-2 | **CLOSED** | VERIFIED: names match `alignment_budget.py:24-33`; FastAPI 0.143.3 sends a returned `Response` byte-for-byte despite `response_model` |
| SDM-3 | **REMAINING** | §3.1 |
| SDM-4 | **CLOSED** | Additive-optional rule plus frozen fixture gate |
| M2-1 | **CLOSED** | One rule in both documents |
| M2-2 | **REMAINING** | §3.2 |
| M2-3 | **CLOSED** | VERIFIED: `(5 triệu đồng)`, `1,5 → 15`, `1.2 → 12` all raise `UNEXPLAINED_NUMBER_CHANGE`, which blocks `FORMAT_CHANGED` |
| M3-1 | **CLOSED** | VERIFIED: 0 mismatches vs brute force on 60,000 random 2×2/3×3 matrices at α=0.25; both scenarios give the claimed result |
| M3-2 | **REMAINING** | §3.3 |
| M3-3 | **CLOSED** | VERIFIED for the stated cases (variant note N-M3-1) |
| M3-4 | **CLOSED** | One score table |
| M4-1 | **CLOSED** | DERIVED against `layout_cleaner.build_lines` / `finalize_node` (note N-M4-2) |
| M4-2 | **CLOSED** | Span-only cells, 4,000-cell cap |
| M4-3 | **CLOSED** | Ordered precedence, list of grids (new defect N-M4-1) |
| M5-1 | **REMAINING** | §3.4 |
| M5-2 | **CLOSED** | Only recorded boundaries are used |
| M6-1 | **CLOSED** | VERIFIED: 0 Counter mismatches on 100,000 random part tuples (empty, punctuation-only, NFD, Greek sigma, zero-width, separators) |
| M6-2 | **CLOSED** | DERIVED: `combine(lex, 1.0, pos)` bounds the score also when title is omitted; 3 strictly higher on both ends keeps top-2 |
| M7-1 | **REMAINING** | §3.5 |
| M7-2 | **REMAINING** | The new reclassification produces rows the truth table rejects (§3.1) |
| M7-3 | **CLOSED** | Unified IDF; `s_nbr = 0.0` defined |
| M8-1 | **REMAINING** | §3.6 |
| M8-2 | **CLOSED** | DERIVED: value columns excluded; swap case resolved |
| M8-3 | **CLOSED** | Added/deleted rows and columns flagged (propagation gap is R3-M8-1) |
| M9-1 | **CLOSED** | DERIVED: `approximated` unconditionally forces warning, review, `PARTIAL` |
| M9-2 | **CLOSED** | Product gate removal listed; calibrated trigger (note N-M9-1) |
| M9-3 | **CLOSED** | DERIVED: all cost terms are reversal-symmetric (note N-M9-2) |
| M9-4 | **CLOSED** | Sequenced after `page.close()`; valid-500k gate |
| X-1 | **CLOSED** | `test_safety_invariants.py` mandated at every milestone |
| X-2 | **CLOSED** | Sequential DAG; `FAILED` removed |
| T-1 | **CLOSED** | VERIFIED: 346 tests pass in the two named files, 1365 collected, fuzz figures `72/3423` = 63 + 9 = 49+14+4+5, `SPLIT`/`MERGED` row present |
| A-1 | **REMAINING** | §3.7 |

## 3. Blocking findings

### 3.1 SDM-3 / M7-2: the truth table rejects M7's normal split output (Architectural incompatibility, CRITICAL)
- **Location:** SHARED §1.3 rows `ADDED` and `DELETED` (lines 143-144); M7 §3.3 ("Add `SPLIT` (or `MERGED`) to every member row's `change_types`").
- **Evidence:** DERIVED.
- **Counterexample:** one old clause split into two, where Stage 1/2 left the old clause unmatched: rows are `DELETED` + 2×`ADDED`. M7 gives the `DELETED` row `["DELETED","SPLIT"]`. The table allows `DELETED` only plus `MERGED`. Symmetrically, an unmatched merge target is `ADDED` and receives `MERGED`, but `ADDED` allows only `SPLIT`. The validator in the parent would reject the result (HTTP 500 `PROCESSING_FAILED`). `MANY_TO_MANY_RESTRUCTURE` has no legal marker at all.
- **Minimal fix:** state per relation type which `change_types` each member role receives, and allow both `SPLIT` and `MERGED` on the corresponding `ADDED`/`DELETED` rows (including a rule for many-to-many).
- **Test:** schema-validate each of the three restructuring relations with paired and unpaired members.

### 3.2 M2-2: one paired shape still has no legal category (Correctness, HIGH)
- **Location:** SHARED §1.3; M2 §3 ("Specifically resolves both M2-2 counterexamples").
- **Evidence:** DERIVED.
- **Counterexample:** cross-type pair, identical body, not moved, old `number_label="1"`, new `None`. `UNCHANGED` requires `label_change` None "kappa equal", but §1.2 makes `label_change` mandatory when κ differ. `RENUMBERED` requires both κ. `MODIFIED` requires `CONTENT_MODIFIED` or `FORMAT_CHANGED`, and nothing in the body changed.
- **Minimal fix:** let `UNCHANGED` carry `label_change(kind="ADDED"|"DELETED")` when exactly one κ is `None` (state the `change_types`).
- Reachable only from M7, but the validator is written in M2.

### 3.3 M3-2: unrelated obligations are still paired and the warning level drops (Correctness, CRITICAL)
- **Location:** M3 §1.3 gate and severity floor.
- **Evidence:** VERIFIED with the repository `fit_lexical`/`lexical_similarity` and the gate re-implemented from §1.3. The spec does not enumerate `_VI_LEGAL_STOPWORDS`, so I used a deliberately generous list.

| Old → new (same article) | lex | distinctive cosine | shared "distinctive words" | result |
|---|---|---|---|---|
| `Bên A chịu trách nhiệm bảo mật…` → `…sửa chữa mái…` (spec case) | 0.422 | 0.000 | none | rejected |
| `Công ty Minh Long chịu trách nhiệm bảo mật dữ liệu khách hàng.` → `Công ty Minh Long chịu trách nhiệm sửa chữa mái nhà xưởng.` | 0.516 | 0.367 | công, ty, minh, long | **paired** |
| `Nhà thầu có trách nhiệm mua bảo hiểm cho công nhân.` → `Nhà thầu có trách nhiệm dọn vệ sinh công trường hằng ngày.` | 0.423 | 0.340 | nhà, thầu, công | **paired** |

- **Impact:** DERIVED from `review_priority.py`: `DELETED`+`ADDED` clauses are `HIGH`; a paired `MODIFIED` row with no entity delta is `MEDIUM`. The floor applies only when `lex < 0.50`, so the "Công ty" case drops `HIGH → MEDIUM`. A second path: two deleted/added clauses carrying the same amount are `CRITICAL` (money deleted/added) but, once paired, have no money delta and only reach the `HIGH` floor.
- **Root cause:** the gate counts syllables; party names are ordinary syllables, and the scaffold list names only "bên a/b".
- **Minimal fix (this is the closure criterion; a perfect gate is not required):**
  1. For every pair admitted through the gate (`lex < tau_orphan`): `review_priority >= max(classify(DELETED u), classify(ADDED v))`, and `AMBIGUOUS_CLAUSE_ALIGNMENT` with `needs_review=True`.
  2. Enumerate the stopword list in the spec.
  3. Disclose that the gate can pair unrelated clauses that share a party or subject name.
- **Test:** priority monotonicity property over the three rows above and the labelled set.
- `audit_p02 F-02` still passes the gate (cosine 0.470) and stays `CRITICAL` through the money delta.

### 3.4 M5-1: `CERTIFIED_SHORTCUT` is not identical on `warnings`/`needs_review` (Unproven claim, LOW; one-line fix)
- **Location:** M5 §1 table, §3.1(a); Algorithm 7.
- **Evidence:** VERIFIED. Identical documents: `Điều 1. Hồ sơ / 1. Bản gốc / 2. BẢN GỐC / 3. Bản Gốc`. Full pipeline: all three clauses get `AMBIGUOUS_CLAUSE_ALIGNMENT`, `needs_review=True` (gap 0.000). The shortcut checks only exact duplicate keys; these keys differ, so it reports no warning.
- **Root cause:** similarity lower-cases keys; the duplicate check does not. Short keys are not anchors.
- **Minimal fix:** certify only when every paired node would be an `EXACT_ANCHOR` (or an equal-key case the shortcut handles); otherwise run the full path. Define `RoutingMetadata`.

### 3.5 M7-1: the tail-conflict rule only sees a common *leading* run (Correctness, CRITICAL)
- **Location:** M7 §2.
- **Evidence:** VERIFIED for the content gate (generous stopword list as above).

| Pair | shared | distinctive cosine | leading run | gate |
|---|---|---|---|---|
| `Trong <long preamble> … bảo mật dữ liệu.` vs `Trong <same> … sửa chữa mái.` | 8 | 0.642 | 16/19 | rejected |
| same, first word of one side changed to `Suốt` | 8 | 0.607 | 0/19 | **passes** |
| `Công ty bảo mật dữ liệu <long suffix>` vs `Công ty sửa mái <same suffix>` | 11 | 0.814 | 2/17 | **passes** |

- The composite `S` cannot be evaluated (R3-X1). M7 states no priority floor for a recovered one-to-one pair.
- **Minimal fix:** same closure criterion as §3.3 (monotonic priority and mandatory review for every heuristic relation, plus honest disclosure). If the "0 false positives on shared-preamble negatives" test stays, add these two variants to it.

### 3.6 M8-1: the stated acceptance test cannot pass at M8 (Architectural incompatibility, HIGH)
- **Location:** M8 §1.3 and §4.1 ("300-row table exceeds only table budget … non-table clause STILL stays assessed").
- **Evidence:** VERIFIED. An article holding a 5-column table with **one changed cell** plus a separate `30 → 90 ngày` article: at 100 rows the whole request fails today with `ALIGNMENT_BUDGET_EXCEEDED` (diff product 2,005,056 > 2,000,000; 300 rows: 17.8 M). That gate (`compact_alignment.py:101-104`) runs before B3 and is removed only in M9, which comes after M8. `exclude_spans` does not affect it.
- **Minimal fix:** move the product-gate removal (with its `approximated` safety rule) ahead of or into M8, or define table-aware local diff for grid spans in M8; otherwise lower the acceptance size and disclose the limit.

### 3.7 A-1: coverage regression and one false equivalence (Documentation, MEDIUM)
- Algorithms 6-11 each compress the 17 axes into one "(1)–(17)" line. Package #02 had recorded "all entries address the 17 axes individually" as resolved.
- Algorithm 7 says `CERTIFIED_SHORTCUT` is "provably identical" on warnings (false, §3.4). Algorithm 3's statement that the floor prevents `HIGH → MEDIUM` is false (§3.3).
- **Fix:** restore per-axis entries; correct the two statements after §3.3/§3.4 are fixed.

### 3.8 R3-X1: Revision 3 dropped content that implementers are told to read verbatim (Architectural, HIGH)
- **Evidence:** VERIFIED by search. Package #02 cited M8 lines 97-98, M7 line 90, M3 line 128; the files now have 60, 61 and 97 lines. No Revision 2 copy is in the worktree (the specs are untracked).
- **Missing:**
  - **M7:** `s_body`, `s_sub`, `s_parent`, `s_head`, `c_m`, "overlap", "improvement" are never defined; "or reweighted" gives two formulas; candidate generation is absent.
  - **M8:** no table matching, column matching, key selection (`agree`, `K`, uniqueness), row alignment or refusal rules; no `TableDiffResult` type.
  - **M4:** no grid detection rules (`PIPE`/`TAB`/`PDF_GEOMETRY`) or refusal thresholds; no-space grammar is "Identical to Revision 2".
  - **M3:** F-19 uses undefined `M`, `x_i`, `y_j`; F-03A and F-10 are "Preserved verbatim from Revision 2".
  - **SHARED:** claims to be the single contract but defines none of `routing_metadata`, `table_diff`, `cross_type_match`, `new_node_type`.
- **Fix:** restore the full text (previously approved content unchanged) and add the types. This does not reopen any approved mathematics.
- M6's "E3 & E4 unchanged from Revision 2" is **not** blocking: both are optional optimisations and the differential test (including `alternatives`) guards them.

### 3.9 R3-M8-1: excluding grid spans removes table evidence from the owning row (Business safety, CRITICAL, new in Revision 3)
- **Location:** M8 §1.1 (`exclude_spans`), §1.2, §3.
- **Evidence:** VERIFIED baseline: today a changed price in an in-article table gives the owning row `CRITICAL MONEY_CHANGE`. DERIVED: after exclusion the row has no table entities, so no delta, so `MEDIUM`. M8 never says the table result feeds the row's `review_priority`, `warnings` or `needs_review` for **modified** cells. `REFUSED_IRREGULAR` grids are excluded from row B3 and not assessed by table diff either.
- **Minimal fix:** (1) owning row priority = max(row, its table results), warnings = union; (2) exclude a span only when both sides were fully assessed by table diff; unpaired, refused or over-budget grids stay in row B3 or force `HIGH` + review.
- **Test:** changed price → owning row `CRITICAL`; refused grid with a changed price is never below today's level.

### 3.10 R3-SB-1: V1 rejects legitimate PDFs (Correctness/regression, HIGH)
- **Location:** SEC-B §2.2 (all `/FlateDecode` streams, 64,000,000-byte total).
- **Evidence:** VERIFIED. Eight A4 pages each with a 2480×3508 grayscale Flate image and a text line: 69.6 MB inflated, over the total cap. Today all 8 pages extract in 0.05 s at baseline memory, because text extraction never decodes image data. A contract with scanned annex or signature pages hits this.
- **Fix:** apply the budget only to streams the parser will decode (content, form, font, CMap, object and xref streams), not image XObjects; add a legitimate image-heavy fixture.

### 3.11 R3-SB-2: V1 is bypassable (Security, HIGH)
- **Evidence:** VERIFIED, each in a fresh process (Windows peak working set; baseline 34 MiB).

| File | Size | Peak | Why V1 misses it |
|---|---|---|---|
| content stream with two Flate filters | **913 B** | 416 MiB | first layer inflates to 194 KB |
| `RunLengthDecode` content stream | 3.1 MB | **3,055 MiB** | not Flate |
| Flate xref stream | 292 KB | 606 MiB | inflated by `PDFDocument()` inside the existing `count_pdf_pages`, before any check |

- The claim "BEFORE pdfminer ever calls unbounded `zlib.decompress()`" is therefore false. Object streams and xref streams are decoded by the same library calls the helper uses to enumerate objects.
- **Fix:** bound the full filter chain at the decode point used by pdfminer (all filters), or state that V1 is a best-effort fast reject and that the process memory cap is the guarantee, listing these residuals. Run the cap before `count_pdf_pages`.

### 3.12 R3-SB-3: V3 and the deadline check never fire on non-painting work (Security, HIGH)
- **Evidence:** VERIFIED with a device counting exactly what §2.3 names.

| File | Size | Time / peak | Device callbacks |
|---|---|---|---|
| 2,000,000 × `re n` | 51 KB | 86.9 s in the pre-flight alone; plain extraction exceeded 90 s | **0** |
| 1,000,000 × `re`, never painted | 22 KB | 34 s / 598 MiB | **0** |
| Form XObject fan-out 10⁶ | **1.7 KB** | 52 s | **0** |

  Also: a 772-byte `/ToUnicode` `bfrange` costs 570 MiB and 6.5 s at font load, before any device callback.
- **Fix:** count operators and check the deadline in the interpreter loop (including `Do` invocations), not in device callbacks.
- **What still contains these:** the existing 30 s kill and, once implemented, the Layer A memory cap. List CMap loading as a residual.

**Smallest route to approval for SEC-B:** make Layer A the guarantee; fix R3-SB-1; either fix or restate V1/V3 as best-effort with the residuals above; choose one failure code (the spec says "500 … or 422").

### 3.13 R3-X2: cross-milestone rule on heuristic alignment (HIGH)
No document requires that a heuristic pairing or relation may not lower priority or remove review compared with leaving nodes unpaired. §3.3, §3.5 and §3.9 are three instances. Add it once to SHARED §3 and to the safety suite.

## 4. Non-blocking findings

- **N-A1 (A):** after `close()`, decoded content streams stay referenced by page objects (padded fixture: 9.6 MiB at 5 pages, 47.8 MiB at 25). "Bounded to 1 live page" and "only output text strings remain live" are overstated, and "does NOT scale linearly" has no threshold. Use an unpadded fixture and assert, for example, retained < 1 MiB at 25 pages (measured 0.18 MiB; 87.9 MiB with `flush_cache()`).
- **N-B1:** `RLIMIT_AS` limits address space while calibration measures RSS; `max(768 MiB, 2.5×peak)` and "default 1 GiB if peak < 400 MiB" give different numbers; calibrate over the heaviest valid job (structured), not extraction only.
- **N-B2:** the 200,000 decoded-char per-page ceiling rejects a single dense page that is within the 500,000 document limit. Disclose it.
- **N-B3:** on Windows declare `ctypes` `argtypes`/`restype` for handles, and handle the window between `start()` and `AssignProcessToJobObject`. Not prototyped here.
- **N-M3-1:** the abbreviation list is case-sensitive: `tại Tp. Hồ Chí Minh` captures `doanh thu tại Tp` (VERIFIED on a re-implementation).
- **N-M3-2:** limitation: two gate pairs can outscore one near-verbatim cross-parent move (0.62+0.62 vs 0.95, VERIFIED). Inherent in an additive objective; disclose.
- **N-M4-1:** heading Rule 2 splits at abbreviations: `Chi nhánh tại Q. Bình Thạnh …` becomes title `Chi nhánh tại Q` (current parser keeps the whole title; VERIFIED). Reuse the abbreviation list; fix during M4.
- **N-M4-2:** paragraph breaks that coincide with a page break are not recorded; the ledger says H6-7 is resolved while M4 only says boundaries "can be wired".
- **N-M7-1:** require the "identical counterpart" of a verbatim entity to be the positionally mapped one, consumed one-to-one. A verbatim split can still change the scope of a negation; do not call it "clean" without review (it keeps `needs_review=True`).
- **N-M9-1:** `diff_words_with_meta` returns `(changes, approximated)` but the caller must charge `steps_used`; return it too. Define the function-word list. Step-capped Myers needs the linear-space variant to meet O(n+m) space.
- **N-M9-2:** "lexicographically smallest key list" is not an additive Hungarian cost; specify the encoding.
- **N-SDM-1:** empty table cells give `start == end`, which §1.1 allows only for anchors. `serialize_structured_response` should validate dicts into the model first so worker and route emit the same bytes.
- **N-T-1:** items not yet implemented (`SEC-11A`, `GOV-8`) carry a status defined as "implemented … and locally verified"; add a spec-only status.

## 5. Verification run

| Check | Result |
|---|---|
| Spec hashes | match |
| `pytest tests/test_change_guard.py tests/test_safety_invariants.py` | 346 passed |
| `pytest --collect-only` | 1365 collected (full suite not re-run) |
| Installed `pdfplumber` / `pdfminer.six` source | `Page.close()`, filter decoding, interpreter, CMap ranges inspected |
| Generated adversarial and legitimate PDFs | §3.10-3.12, N-A1 |
| M3 objective vs brute force; gate on real similarity | §3.3 |
| M6 Counter identities | 100,000 tuples, 0 mismatches |
| M5 shortcut counterexample, M4 heading rule, guard cases, M8 budgets | §3.4, N-M4-1, §3.6, §3.9 |
| FastAPI raw `Response` behaviour | bytes unchanged |

**Not verified:** the single-pass recovery was not built into the aligner; M7 composite scores (undefined); Windows Job Object and `RLIMIT_AS` enforcement; H3a7 code; browser rendering.

No source, test, frontend or specification file was edited; nothing was committed; `C:\Users\Admin\contract-diff` was not modified; no external agent was called.

AEDD-DONE
