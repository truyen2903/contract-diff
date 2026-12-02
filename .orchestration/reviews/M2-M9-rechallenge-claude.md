# Design Re-Challenge, Revision 2: SEC-F15.2, Shared Model, M2–M9 (Claude Code)

- **Date:** 2026-12-01. Specs in `.orchestration/specs/`, code at `4cb6259` + uncommitted H3a6.
- **Independence:** limited. An earlier Claude session orchestrated H3a work, and several Revision 2 designs follow my Package 01 recommendations (score quantisation, equal-key join, boundary bigram, bounded diff). Where Revision 2 follows my advice, I tested it as hard as the rest; the compound rule I recommended in the H3a5 review was wrong (see `H3a6-R-claude.md`).
- **Labels:** **VERIFIED** = executed (patched code only in scratch copies); **DERIVED** = from spec/code text; **ASSUMPTION** = design claim with no evidence yet.
- **Severity:** CRITICAL and HIGH are blocking. A design approval would not be a code approval.

## Verdicts

| Item | Verdict | Blocking findings |
|---|---|---|
| SEC-F15.2 | **CHANGES_REQUIRED** | SEC-1, SEC-2, SEC-3, SEC-4 |
| SHARED-DATA-MODEL | **CHANGES_REQUIRED** | SDM-1, SDM-2, SDM-3 |
| M2 | **CHANGES_REQUIRED** | M2-1, M2-2 |
| M3 | **CHANGES_REQUIRED** | M3-1, M3-2, M3-3 |
| M4 | **CHANGES_REQUIRED** | M4-1, M4-2 |
| M5 | **CHANGES_REQUIRED** | M5-1 |
| M6 | **CHANGES_REQUIRED** | M6-1 |
| M7 | **CHANGES_REQUIRED** | M7-1, M7-2, M7-3 |
| M8 | **CHANGES_REQUIRED** | M8-1 |
| M9 | **CHANGES_REQUIRED** | M9-1, M9-2 |
| Cross-milestone architecture | **CHANGES_REQUIRED** | X-1, X-2 |
| TRACEABILITY-MATRIX | **CHANGES_REQUIRED** | T-1 |
| ALGORITHM-RESEARCH | **CHANGES_REQUIRED** | A-1 |

## Resolved since Package 01 (do not rework)

| Earlier finding | Result |
|---|---|
| F-19 tie-breaking (M3-2) | **VERIFIED**: implemented as written in scratch, 0/370 layouts and 0 crossings in 194,040 matrices (2–4 duplicates, m,n ≤ 8) |
| F-22 scorer bound, F-03A | DERIVED sound |
| M2-1 validator for case-only labels | Resolved by κ in producer and validator |
| M4-1 NBSP heading invariant | Resolved |
| M4-3 `has_inline_body` | Resolved |
| M5-1 illegal paragraph MOVED category | Resolved via relations |
| M6-1 empty keys | Resolved by equal-key join (DERIVED) |
| M6 Fenwick tie rules | **VERIFIED**: 0 mismatches vs reference on 20,000 permutations |
| M6 over-budget feasibility | VERIFIED earlier (4,003 pairs, 0 missed) |
| M8-1 STT chosen as key | Resolved by ordinal exclusion |
| M9-2 raw-span NFC | Resolved in design |
| M9-3 temp sweep | Resolved (marker, liveness, no link following) |
| Label span ownership, M3/M4 parser duplication | Resolved |

---

## SEC-F15.2: CHANGES_REQUIRED

Versions inspected: `pdfplumber 0.11.10`, `pdfminer.six 20260107`. Layer 1 (streaming count with `\n\n` accounting), the exception hierarchy and route wiring are sound.

### SEC-1 — `flush_cache()` does not release the text cache (HIGH)
- **Location:** spec §2.4; `pdfplumber/page.py:233-238`, `container.py:28`.
- **Evidence:** VERIFIED. 40k-character page: live 76 MiB after `extract_text`, **57 MiB after `flush_cache()`**, 0 after `close()`; `get_textmap.cache_info().currsize == 1` after flush.
- **Counterexample:** a multi-page document accumulates one TextMap per page.
- **Root cause:** `get_textmap` is a per-instance `lru_cache`; only `Page.close()` clears it.
- **Contract violated:** spec §3 "memory-safe", Layer 3.
- **Correction:** call `page.close()` in `finally`.
- **Tests:** after N pages, retained memory does not grow with N; `currsize == 0`.
- **Re-review:** spec section.

### SEC-2 — The glyph device cannot bound memory; "O(1) memory" is false (CRITICAL)
- **Location:** spec §2.3, §3 row "text bomb"; `pdfminer/pdftypes.py:328` (`zlib.decompress(data)`).
- **Evidence:** VERIFIED. A **299 KiB** file with **one** glyph reaches **602 MiB** peak before any budget can fire (stream is inflated whole). A **3 KiB** file with 100,000 rectangle operators and **0** glyphs reaches **398 MiB** and **51.7s** under pdfplumber.
- **Counterexample:** a 15 MiB upload (the limit) scales the first by about 50×; vector operators scale the second linearly past the 30s timeout.
- **Root cause:** limits are applied to text operators; decompression and non-text objects precede or bypass them.
- **Contract violated:** F-15.2c, spec §3.
- **Correction:** rename the layer a glyph limit and drop the memory claim. Real bounding needs a process memory limit (move the Windows Job Object / `RLIMIT_AS` work from M9 into this hotfix) and a decompressed-size check; otherwise record both bombs as open.
- **Tests:** both generated files terminate within memory and time bounds.
- **Re-review:** full spec.

### SEC-3 — Glyph count is not character count; limits allow gigabytes (CRITICAL)
- **Location:** spec §2.3 (`total_glyph_limit = 2*remaining + 131_072`).
- **Evidence:** VERIFIED. A ToUnicode map turned **8,000 glyphs into 1,600,099 characters** (200×, 141 MiB). pdfplumber costs **1,985 bytes and about 0.12 ms per character**.
- **Counterexample:** a page at the limit, 1,131,072 glyphs, passes the pre-scan and needs about **2.1 GiB and 130s** (extrapolated).
- **Root cause:** the pre-scan counts CIDs, not decoded Unicode length, and its margin is far above what the worker can hold.
- **Contract violated:** "aborts 1-page glyph bombs immediately".
- **Correction:** count `len(to_unichr(cid))` (including `(cid:N)` fallbacks); set the glyph ceiling from a measured memory budget.
- **Tests:** ligature-map file; page just under and over the ceiling with peak memory asserted.
- **Re-review:** spec section.

### SEC-4 — Acceptance tests cannot detect SEC-1…3 (HIGH)
- **Location:** spec §5.
- **Evidence:** DERIVED.
- **Counterexample:** "`flush_cache` called" passes while 75% of memory is retained; the bomb test uses plain glyphs only.
- **Root cause:** tests assert calls, not resources.
- **Contract violated:** evidence requirement of the hotfix.
- **Correction:** assert retained and peak memory in a worker process; add compressed, ToUnicode and vector cases.
- **Tests:** as stated.
- **Re-review:** spec section.

**Suggested split:** Layer 1 + `page.close()` + route wiring is a safe, approvable hotfix on its own; resource-bomb defence is a second item.

---

## SHARED-DATA-MODEL: CHANGES_REQUIRED

### SDM-1 — Relation validators allow contradictory ownership and dangling references (HIGH)
- **Location:** §1.2 (`NodeRelation`), §1.3 invariants.
- **Evidence:** DERIVED from the listed invariants.
- **Counterexample:** all accepted: `SPLIT(old1 → new1,new2)` **and** `MERGE(old1,old2 → new2)` claiming the same spans; a "split" with two `SOURCE` members; duplicate members; `EvidenceRef.node_id` that is no member; `paired_with_index` out of range or one-way; a member whose owning row omits the relation id; A→B and B→A paragraph moves.
- **Root cause:** only existence is checked: no per-type cardinality, no span-claim uniqueness, no converse link.
- **Contract violated:** §1.3 "exactly-once ownership", C-1.
- **Correction:** per-type role cardinalities; members unique; evidence ⊆ members; bidirectional row links; a span claimed by at most one structural relation; define which types may compose (split+move, merge+renumber).
- **Tests:** one negative case per item.
- **Re-review:** full document.

### SDM-2 — Declared budget names do not exist and null omission does not reach the wire (HIGH)
- **Location:** §4 table; §2.2; `app/engines/alignment_budget.py:24-38`; `app/api/routes/structured.py:22-25`.
- **Evidence:** VERIFIED. `charge()` uses `getattr(self, "max_" + resource)`; existing names are `pairs, score_work, dimension, cubic, lis, diff_total, b3_*`. A FastAPI `response_model` route returned `{"old_anchor": null, "relation_ids": []}` for a dict that omitted both.
- **Counterexample:** `charge("assignment_cubic", …)` or `("lis_work", …)` raises `AttributeError`; "0 extra bytes" is false for HTTP clients, and `check_compact_size` measures a different payload than the one sent.
- **Root cause:** table written without checking the implementation.
- **Contract violated:** §4 first sentence; M2-6.
- **Correction:** use real names or specify the rename; define the serializer on the route (without dropping required `null` keys such as `old_node_id`) and measure that output.
- **Tests:** every resource chargeable; HTTP body assertion.
- **Re-review:** §2.2, §4.

### SDM-3 — Split recovery cannot be "quiet", and `change_types` lost SPLIT/MERGED (HIGH)
- **Location:** §1.3 (split targets own `ADDED` rows), §2.3 `change_types`, §3.2 M7.
- **Evidence:** VERIFIED: moving `Phí giữ là 5 triệu đồng.` verbatim into a new clause yields `MODIFIED CRITICAL` and `ADDED CRITICAL`, both `needs_review`.
- **Counterexample:** §3.2 promises "a number moved verbatim into a split child produces zero false alarm"; existing per-row classification has already flagged both rows.
- **Root cause:** relations are layered over rows whose categories and entity deltas still describe add/delete.
- **Contract violated:** §3.2; Master Phase 2 requires coexisting `SPLIT` / `MERGED`, which `change_types` no longer lists.
- **Correction:** specify how a relation re-evaluates member rows' deltas, priority and warnings (or drop the quiet promise); restore `SPLIT`/`MERGED`.
- **Tests:** verbatim and altered money in split and merge.
- **Re-review:** §1.3, §3.2, with M7.

### SDM-4 — One version string for four different contracts (MEDIUM)
- **Location:** §2.1.
- **Evidence:** DERIVED.
- **Counterexample:** a `b3-v2` response stored after M2 meets a mandatory invariant added by M4/M7 under the same version.
- **Root cause:** `b3-v2` is "extended additively" while also gaining invariants.
- **Contract violated:** C-3.
- **Correction:** state that later milestones add only optional, unenforced-when-absent rules, or bump again.
- **Tests:** frozen M2-era `b3-v2` fixture validates after each milestone.
- **Re-review:** §2.1.

---

## M2: CHANGES_REQUIRED

### M2-1 — Spec contradicts the shared model on format-only labels (HIGH)
- **Location:** M2 §2.1 (`label_change` "strictly None" when κ equal, line 55) vs SHARED §2.3 line 171 ("non-null … (`RENUMBERED` / `FORMAT_ONLY`)"); `LabelChange.kind` includes `FORMAT_ONLY`.
- **Evidence:** DERIVED.
- **Counterexample:** `Điều 2` → `ĐIỀU 2`: one document requires `None`, the other an object.
- **Root cause:** two sources of truth.
- **Contract violated:** SHARED "no milestone may fork".
- **Correction:** choose one.
- **Tests:** that pair through the validator.
- **Re-review:** both sections.

### M2-2 — `category` ↔ `change_types` matrix is referenced but does not exist; the two still disagree (HIGH)
- **Location:** M2 line 63 ("per SHARED-DATA-MODEL.md"); no matrix there; M2 §2.1.4.
- **Evidence:** DERIVED.
- **Counterexample:** κ `None` on one side (cross-type pair, M7): `category = RENUMBERED` (`kappa_old != kappa_new`) but `RENUMBERED ∉ change_types` (requires both non-null). Also `100 đồng → VND`: `category=MODIFIED`, `change_types=["FORMAT_CHANGED"]`, with no stated legality.
- **Root cause:** the rule is described, not specified.
- **Contract violated:** earlier M2-2.
- **Correction:** write the full table; one definition of `renumbered`.
- **Tests:** every cell, including `None` κ.
- **Re-review:** §2.1, §2.2.

### M2-3 — `FORMAT_CHANGED` can hide a polarity change and depends on the semantic stage (MEDIUM)
- **Location:** M2 line 40; M3 line 120 (residue strips `()[]-–`).
- **Evidence:** VERIFIED current behaviour: `Số dư (5 triệu đồng)` → `5 triệu VND` is LOW, no review.
- **Counterexample:** under the spec it becomes `FORMAT_CHANGED` only, although parentheses may mark a negative amount.
- **Root cause:** punctuation is assumed meaningless; also `change_types` would differ when the semantic stage is `INCOMPLETE_BUDGET`.
- **Contract violated:** SHARED §3.1.
- **Correction:** do not strip parentheses or dashes adjacent to digits; define the value when semantics are incomplete.
- **Tests:** parenthesised and signed amounts; incomplete stage.
- **Re-review:** with M3-3.

Sound: κ extraction and "never guess" spans, cross-reference fixes, anchor semantics, `anchor` segment.

---

## M3: CHANGES_REQUIRED

F-19, F-22 bound, F-03A: **approved as designed**. F-10 caching sound. I implemented the two-pass design in scratch (Gate B's first branch only; Pass 2 solved without intra-article positions; Gate C warnings omitted): suite 1296 passed, 2 failed (the authorised L1 oracle and a harness test needing git).

### M3-1 — Pass 1 commits greedily and strands better solutions (CRITICAL)
- **Location:** M3 §1.2, line 24.
- **Evidence:** VERIFIED with injected scores (same method as the existing unit tests).
- **Counterexample:** lex `u1v1=.59, u2v2=.59, u1v2=.61, u2v1=.05`. Pass 1 takes `u1→v2` (only edge ≥ .60). Pass 2 cannot pair `u2` with `v1`. Result: one crossed pair, one DELETED, one ADDED, although `u1→v1, u2→v2` matches all four.
- **Root cause:** a hard threshold pass fixes assignments before competing local evidence is considered; DEC-F02 requires weighing the competition margin.
- **Contract violated:** DEC-F02-20261201 item 3 ("never ignore competing candidates"); F-19 monotonicity across passes.
- **Correction:** one assignment over both candidate sets with an explicit objective (e.g. cross-parent edges eligible only ≥ .60, local evidenced edges eligible, a lexicographic priority for strong cross moves only when they exceed the local alternative by the margin).
- **Tests:** this matrix; exhaustive 2×2 and 3×3 score grids around .55–.65 against a brute-force oracle of the stated objective.
- **Re-review:** §1.

### M3-2 — Gate B pairs unrelated clauses and lowers their priority (CRITICAL)
- **Location:** M3 line 34-38 (Gate B).
- **Evidence:** VERIFIED. `Bên A chịu trách nhiệm bảo mật dữ liệu khách hàng.` vs `Bên A chịu trách nhiệm sửa chữa mái nhà xưởng.`: today DELETED+ADDED **CRITICAL**; revised: `MODIFIED` **MEDIUM**, similarity 0.42 (still `needs_review` via ambiguity).
- **Counterexample:** as above.
- **Root cause:** "tokens" are whitespace syllables, so one compound (`trách nhiệm`, `thanh toán`) already supplies two "shared content tokens".
- **Contract violated:** DEC-F02 item 3 ("never force alignment without sufficient evidence").
- **Correction:** require shared evidence beyond boilerplate phrases (multi-syllable unit counting, or IDF-weighted overlap above a validated threshold); pairing must never reduce review priority relative to DELETED+ADDED.
- **Tests:** a labelled set of related and unrelated same-article pairs; priority monotonicity.
- **Re-review:** §1.

### M3-3 — F-08 acceptance case fails under the spec's own change (HIGH)
- **Location:** M3 line 128-129; `entity_extractor.py:359-363`.
- **Evidence:** VERIFIED: `Phạt 8% trên doanh thu tại TP. Hồ Chí Minh.` → base `'doanh thu tại TP'`; `Q. 1` → `'… Q'`.
- **Counterexample:** spec test "keeps full location".
- **Root cause:** only the window is truncated; the capture `[^,.;]+` still stops at every period.
- **Contract violated:** spec §4 acceptance.
- **Correction:** capture up to the computed sentence boundary; add `Q.`, `P.` to abbreviations.
- **Tests:** both strings.
- **Re-review:** §4.

### M3-4 — Remaining detail (LOW)
- **Location:** §1.2 Gate C; §3.
- **Evidence:** DERIVED.
- **Counterexample:** `alternatives()` reads `scores` (ORPHAN formula) while a Pass 2 partner is scored with the LOCAL formula, so `second_best_gap` compares different scales.
- **Root cause:** separate score maps.
- **Contract violated:** confidence semantics.
- **Correction:** define the gap on one scale.
- **Tests:** gap value for a Pass 2 pair.
- **Re-review:** with M3-1.

---

## M4: CHANGES_REQUIRED

### M4-1 — Paragraph boundaries cannot be recovered: blank lines are discarded (HIGH)
- **Location:** M4 §3.1, §3.2; `contract_parser.py:395`; `finalize_node` joins surviving lines.
- **Evidence:** VERIFIED: `own_text` never contains the blank line.
- **Counterexample:** `Đoạn một\n\nĐoạn hai` gives no boundary; "`\n\n` terminates sentences" never applies; M5 falls back to physical PDF lines.
- **Root cause:** the spec assumes information the line filter removes.
- **Contract violated:** Master Phase 1 paragraph boundaries.
- **Correction:** derive boundaries from the line ledger (`line_index` gaps) before filtering.
- **Tests:** text and PDF with blank lines.
- **Re-review:** §3.

### M4-2 — `table_grid` can push valid documents over the 8 MiB cap (HIGH)
- **Location:** M4 §3.1 (`TableGridCell.text` duplicates `own_text`); `config.MAX_COMPACT_BYTES`.
- **Evidence:** DERIVED estimate: 500k characters of 3-character cells is about 125k cells at ≥80 bytes of JSON each, about 10 MB, on top of the text.
- **Counterexample:** a large table that compares today returns `RESULT_TOO_LARGE`.
- **Root cause:** duplicated cell text and no parser-side cell cap (the 4,000 budget is in M8's diff).
- **Contract violated:** M2-6/M4-4 intent.
- **Correction:** spans only; cap grid size at parse time and set `table_grid=None` above it.
- **Tests:** near-limit table document still succeeds.
- **Re-review:** §3.

### M4-3 — Heading cases overlap; one grid per node (MEDIUM)
- **Location:** M4 lines 40-41; §3.1.
- **Evidence:** DERIVED.
- **Counterexample:** `Điều 1. Thanh toán: 30 ngày` satisfies both Case 2 and Case 3; an article with two tables has one `table_grid` field.
- **Root cause:** no precedence; scalar field.
- **Contract violated:** determinism.
- **Correction:** order the cases and list Case 3 delimiters; use a list or refuse multiple tables explicitly.
- **Tests:** both inputs.
- **Re-review:** spec sections.

---

## M5: CHANGES_REQUIRED

### M5-1 — `EXACT_MATCH` cannot be identical to the full pipeline without scoring (CRITICAL)
- **Location:** M5 line 28 (skip vectorisation, `score_work = 0`) vs line 86 (assert identical rows, alternatives).
- **Evidence:** VERIFIED: an identical document with two similar clauses today yields `alternative_candidates` with score 0.676 and `second_best_gap` 0.324.
- **Counterexample:** the fast path has no way to produce 0.676.
- **Root cause:** alternatives and gap are products of scoring.
- **Contract violated:** M5-2 and the spec's own test; the `score_work == 0` criterion.
- **Correction:** either keep scoring, or declare alternatives/gap empty on `EXACT_MATCH` as an approved contract change and exclude them from the differential (warnings and `needs_review` must still match).
- **Tests:** similar-but-distinct clauses, duplicates, unresolved references.
- **Re-review:** §2, §4.

### M5-2 — Paragraph fallback depends on physical lines (MEDIUM)
- **Location:** M5 line 70.
- **Evidence:** DERIVED, given M4-1.
- **Counterexample:** the same paragraph wrapped differently in two PDFs yields spurious or missed `PARAGRAPH_MOVE`.
- **Root cause:** physical lines used as paragraph units.
- **Contract violated:** wrap invariance (M4-4).
- **Correction:** require real boundaries.
- **Tests:** re-wrap produces no move.
- **Re-review:** with M4-1.

---

## M6: CHANGES_REQUIRED

### M6-1 — The boundary construction is wrong, so the exactness proof is false (CRITICAL)
- **Location:** M6 lines 24-30; `app/engines/similarity.py:45-54`.
- **Evidence:** VERIFIED. `char_features` pads **each whitespace word separately**; `char_features("bên a") + char_features("giao hàng") == char_features("bên a giao hàng")`. For parts `["bên a","...","giao"]` the joined word bigrams include `("a","giao")`, spanning a part with no words.
- **Counterexample:** adding the specified "boundary char 3/4-grams" creates features that do not exist in the reference, changing norms and IDF; "one bigram per adjacent pair" misses or invents bigrams around word-less or empty parts.
- **Root cause:** proof written from an assumed tokenizer.
- **Contract violated:** §1 bit-exactness.
- **Correction:** char counters are a plain sum (no boundary term); word bigrams join the last and first words of consecutive parts **that contain words**.
- **Tests:** Counter equality over random parts including punctuation-only, empty, one-character.
- **Re-review:** §2.1.

### M6-2 — E5's skip condition is no longer stated; `pairs` changes meaning (MEDIUM)
- **Location:** M6 §2.3 item 3; §2 has no E5 condition.
- **Evidence:** DERIVED.
- **Counterexample:** an implementer cannot derive when to skip a title.
- **Root cause:** only the lazy recomputation survived the revision.
- **Contract violated:** exact specification.
- **Correction:** restate the condition (three strictly better confirmed candidates on both endpoints and below threshold); keep the budget-semantics change visible to the owner.
- **Tests:** differential with and without E5.
- **Re-review:** §2.

Sound: equal-key join, E2 proof for unequal keys, missing-entry default, Fenwick rules.

---

## M7: CHANGES_REQUIRED

### M7-1 — The gates accept unrelated clauses (CRITICAL)
- **Location:** M7 line 34 (content tokens), line 66 (`ONE_TO_ONE`).
- **Evidence:** VERIFIED. `… về việc bảo mật dữ liệu.` vs `… về việc sửa chữa mái.` after the same long preamble: 7 shared "content tokens", `s_body` 0.657, `s_sub` 0.70, S = **0.674** ≥ 0.55 (with a small test corpus and neighbour term 0).
- **Counterexample:** as above.
- **Root cause:** syllable tokens and shared boilerplate dominate; weights and thresholds have no validation set.
- **Contract violated:** "never force a match"; spec's `dev_unrelated` intent.
- **Correction:** discriminative (IDF-weighted) overlap; justify thresholds on a labelled set.
- **Tests:** shared-preamble negatives.
- **Re-review:** §3, §4.

### M7-2 — "Verbatim number moved into split child = quiet" is impossible (HIGH)
- **Location:** M7 line 90 and §4 representation.
- **Evidence:** VERIFIED (see SDM-3).
- **Counterexample:** both rows are CRITICAL before any relation logic runs.
- **Root cause:** row-level analysis is untouched; "net unmoved diff" and "verbatim moved span" are undefined.
- **Contract violated:** spec acceptance, C-2.
- **Correction:** define the span matching and how it supersedes row deltas.
- **Tests:** verbatim vs altered.
- **Re-review:** §4.

### M7-3 — Undefined quantities in the score (HIGH)
- **Location:** M7 line 38 ("existing fitted vocabulary"), §3.2 `s_nbr`.
- **Evidence:** DERIVED; `clause_aligner.py` fits a separate corpus per node type and `fit_lexical` returns vectors, not IDF.
- **Counterexample:** `PARAGRAPH ↔ CLAUSE` has two different IDF tables; with no exact anchors `s_nbr` is Jaccard of two empty sets.
- **Root cause:** cross-type scoring assumed one corpus.
- **Contract violated:** determinism, computability.
- **Correction:** name the corpus (or fit one for recovery) and define empty-set values.
- **Tests:** no-anchor split; cross-type score.
- **Re-review:** §3.

---

## M8: CHANGES_REQUIRED

### M8-1 — Table budget isolation does not isolate (CRITICAL)
- **Location:** M8 line 97; M4 keeps table lines in the owning node's `own_text`; `config.MAX_B3_ENTITIES_PER_NODE = 64`.
- **Evidence:** VERIFIED: an article holding a 30-row table with 3 money columns, plus an unrelated 30→90 day edit elsewhere, gives `semantic_stage = INCOMPLETE_BUDGET` ("B3 entity limit exceeded"), **every row `UNASSESSED`**.
- **Counterexample:** spec acceptance "200-row table: non-table clauses remain COMPLETE".
- **Root cause:** row-level B3 still extracts entities from the whole owning text.
- **Contract violated:** M8-2.
- **Correction:** exclude `table_grid.span` from row-level extraction when the table budget handles it (and keep the guard coverage).
- **Tests:** the case above must be `COMPLETE`.
- **Re-review:** with M4.

### M8-2 — A monetary column can become the identity key (MEDIUM)
- **Location:** M8 §2.2 (line 44).
- **Evidence:** DERIVED from the stated tie-break.
- **Counterexample:** `Đơn giá | Hạng mục`, prices swapped between two items: both keys give `agree = 0`, `-K` picks column 0 (price), so the swap is reported as items renamed/moved, not as price changes.
- **Root cause:** values under review are eligible identities.
- **Contract violated:** stable business key.
- **Correction:** exclude numeric/money/percentage/date columns unless headed as an identifier; refuse when ambiguous.
- **Tests:** swapped prices in both column orders.
- **Re-review:** §2.2.

### M8-3 — Added/deleted rows and review flag (MEDIUM)
- **Location:** M8 line 98; `review_priority.py:42-45` (flag only for `node_type == "TABLE"`).
- **Evidence:** DERIVED.
- **Counterexample:** a grid inside an ARTICLE: added row with new amounts runs no cell guard and gets no `TABLE_REQUIRES_MANUAL_REVIEW`.
- **Root cause:** only `MODIFIED` cells are specified.
- **Contract violated:** SHARED §3.1.
- **Correction:** set review for added/deleted rows and columns; the guard used must be the corrected one (H6-1, H6-2).
- **Tests:** added row in an in-article table.
- **Re-review:** §2.

---

## M9: CHANGES_REQUIRED

### M9-1 — Coarse fallback silently defeats the safety net (CRITICAL)
- **Location:** M9 line 24; claim in ALGORITHM-RESEARCH Alg 10 ("never drops … guard still inspects"); `change_guard.py:297-299`.
- **Evidence:** VERIFIED. `A không được bán còn B được thuê` → `A được bán còn B không được thuê`: fine diff flags `UNEXPLAINED_NEGATION_CHANGE`; one coarse `replace` flags **nothing**.
- **Counterexample:** as above.
- **Root cause:** the guard compares ordered lists per opcode; a wide opcode keeps the list equal while reassigning its members.
- **Contract violated:** SHARED §3.1; SHARED §4 mentions `DIFF_SEGMENT_APPROXIMATED` but M9 never sets it, `diff_words` returns only a list, and Phase A has no warning field.
- **Correction:** return an approximation flag with the opcodes; any approximated row forces `needs_review`; define Phase A signalling.
- **Tests:** the pair above forced through the fallback.
- **Re-review:** §1.1.

### M9-2 — The bounds are unproven and leave the structured gate in place (HIGH)
- **Location:** M9 lines 23-24; `compact_alignment.py:101-104`.
- **Evidence:** DERIVED. The existing structured path rejects `product > MAX_DIFF_PAIR_WORK` **before** calling `diff_words`; M9 does not list that file or remove the gate. For the alternating case there are no common unique anchors and `max_freq > 16`; Myers needs on the order of `(N+M)·D` ≈ 3.9M steps at 1,400 tokens, above the 200,000 cap, so the "< 0.5s" result would be a whole-gap coarse replace. `max_freq > 16` is true of almost any Vietnamese gap of a few hundred tokens.
- **Counterexample:** a 3,000-token clause with one edit still returns 422 on the structured path; a legitimately rewritten section above the step cap loses all fine evidence.
- **Root cause:** time bound achieved by discarding quality, plus an overlooked product gate.
- **Contract violated:** M9-1 requirement "never reject valid large documents".
- **Correction:** remove the product gate in favour of the step budget; measure coarse-hunk frequency on real documents and set an acceptance limit; verify patience-anchor opcodes against `SequenceMatcher` beyond the 14 tiny compat cases.
- **Tests:** large structured clause; quality differential; time bound.
- **Re-review:** §1.1.

### M9-3 — F-20 tie rule and pairing criteria incomplete (MEDIUM)
- **Location:** M9 lines 50-56; `entity_delta.py:96-117`.
- **Evidence:** DERIVED.
- **Counterexample:** how `(min,max)` aggregates over several matched pairs is unstated; replacing the changed-entity loop with absolute-position distance drops today's same-opcode preference and `signal_type` constraint, so a long insertion before two amounts can cross them.
- **Root cause:** criterion specified for one pair only.
- **Contract violated:** deterministic reversal invariance.
- **Correction:** lexicographic sorted list of pair keys; keep type constraint and opcode co-location as the primary key.
- **Tests:** property test plus long-prefix insertion.
- **Re-review:** §1.4.

### M9-4 — The 1 GiB worker cap depends on SEC-1 (MEDIUM)
- **Location:** M9 line 61.
- **Evidence:** VERIFIED rate (1,985 B/char) → a legitimate 500k-character PDF needs about 946 MiB if page data is retained.
- **Counterexample:** a maximum-size valid document fails with 500.
- **Root cause:** cap chosen without a measurement.
- **Contract violated:** "must not reject normal large documents".
- **Correction:** require `page.close()` first; measure the largest accepted fixture; set the cap with margin.
- **Tests:** maximum-size PDF succeeds under the cap.
- **Re-review:** §1.5.

---

## Cross-milestone architecture: CHANGES_REQUIRED

### X-1 — The global safety invariant is false at the baseline and not preserved downstream (CRITICAL)
- **Location:** SHARED §3.1-3.2.
- **Evidence:** VERIFIED: H6-1/H6-2 (baseline), H6-3 (signs), M9-1 (coarse opcodes); DERIVED: M2-3, M8-3. Split children are `ADDED` rows, which fall under the A-N5 exemption.
- **Counterexample:** see those items.
- **Root cause:** the invariant is declared, not enforced by one shared check.
- **Contract violated:** its own "MUST".
- **Correction:** restate it with the true exceptions; add one invariant test suite that every milestone runs (metamorphic: delete/alter each number, sign, negation).
- **Tests:** that suite.
- **Re-review:** every milestone.

### X-2 — Dependency graph contradicts the M8 gate (HIGH)
- **Location:** SHARED §5 (`M6 --> M8`, parallel to M7) vs M8 line 3 and `architecture.md` ("only after P5"/M7).
- **Evidence:** DERIVED.
- **Counterexample:** the orchestrator may start M8 before M7 passes.
- **Root cause:** diagram not updated.
- **Contract violated:** Master Phase 6 gate.
- **Correction:** `M7 --> M8`.
- **Tests:** `task-board.json` dependency check.
- **Re-review:** §5.

Offsets (code-point), determinism of tie rules, and failure propagation through `processing_status` are otherwise consistent, except that `FAILED` has no field in the 422 error envelope (LOW, DERIVED; add it or drop the value).

---

## TRACEABILITY-MATRIX: CHANGES_REQUIRED

### T-1 — Statuses and evidence overstate (HIGH)
- **Location:** rows H3-SN, A-B1, A-N1/…, A-N6, F-03B…, SEC-F15.2, P4-2.
- **Evidence:** VERIFIED where cited.
- **Counterexample:** A-B1 "fixed!" (H6-1); "93/5000" (93/3,428); "5-point linear scaling" without entities; "278" tests (279); SEC row requires `flush_cache`, which does not release memory; P4-2 `PASSED (enhanced in M3)` though M3 is not implemented; no row for `SPLIT`/`MERGED` change types.
- **Root cause:** status copied from implementer reports.
- **Contract violated:** the matrix's own status vocabulary.
- **Correction:** set H3 rows to changes requested; fix numbers; add the missing row.
- **Tests:** each status links to a command that was run.
- **Re-review:** document.

Earlier T-3…T-6 (missing §5/§11/§12/§13 rows, Phase 4 items, fields, known gaps) are **resolved**.

---

## ALGORITHM-RESEARCH: CHANGES_REQUIRED

All ten entries now address the 17 axes individually (some grouped, e.g. 6/7/8); the earlier coverage finding is **resolved**. Entry 10 merges two unrelated algorithms (diff and entity pairing) and should be split.

### A-1 — Claims presented as proven are false or only intended (HIGH)
- **Location:** as tabled.
- **Evidence:** as tabled.
- **Counterexample:** the table.
- **Root cause:** postconditions of unimplemented designs written as facts.
- **Contract violated:** the document's own revision note.
- **Correction:** mark each claim **Proven**, **Measured** or **Design assumption**.
- **Tests:** each "Measured" cites a command.
- **Re-review:** document.

| Claim | Assessment |
|---|---|
| Alg 1: uncertain compounds keep NEGATION | False (H6-1), VERIFIED |
| Alg 1: linear scaling verified | Measured without entities |
| Alg 2: zero crossings | **Upheld**, VERIFIED |
| Alg 3: boilerplate-only pairs stay DELETED+ADDED; strong moves never blocked / local evidence respected | First false (M3-2); two-pass loses solutions (M3-1) |
| Alg 4: boundary-exact Counters | False (M6-1) |
| Alg 5: bit-identical LIS | Upheld on 20,000 permutations (sampling, plus a sound tie argument) |
| Alg 7: `EXACT_MATCH` identical to full pipeline | Contradictory (M5-1) |
| Alg 8: false positives blocked by stop-words | False (M7-1) |
| Alg 9: table isolation keeps clauses COMPLETE | False (M8-1) |
| Alg 10: `<0.5s`, `<0.2s`, "never drops changed evidence", 0/1000 asymmetry | Design assumptions; evidence claim false for the guard (M9-1) |

---

## Recommended order

1. H3a6: fix H6-1 and H6-2 (record the quiet-test decision).
2. SEC-F15.2: approve a narrow hotfix (Layer 1 + `page.close()`); specify bomb defence separately with a process memory limit.
3. Shared model: SDM-1…3 and X-2 before M2 code.
4. M2 after M2-1/2. M3's F-19, F-22 bound and F-03A can proceed as a separate change; redesign F-02 (M3-1/2).
5. Revise M4–M9 against the items above; re-challenge only the changed sections.

No item in this package is approved.

AEDD-DONE
