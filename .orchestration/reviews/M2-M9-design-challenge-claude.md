# Design Challenge M2–M9 + Cross-Milestone Architecture Review (Claude Code)

- **Date:** 2026-12-01 — against the specs in `.orchestration/specs/` and code at `4cb6259` + uncommitted H3a5.
- **Evidence labels:** **VERIFIED** = executed in this session (scratch copies for any patched code; the worktree was not modified). **DERIVED** = follows from the cited code/spec text, not executed. **NOT_VERIFIED** = unchecked claim.
- Verdict vocabulary follows the owner's instruction (`CHANGES_REQUIRED` = the package file's `REVISE`).

| Item | Verdict | Main reason |
|---|---|---|
| M2 | **CHANGES_REQUIRED** | New `UNCHANGED` rule is rejected by the existing schema validator |
| M3 | **BLOCKED** | F-02 fix contradicts intentional existing tests (owner decision); F-02 and F-19 fixes interfere |
| M4 | **CHANGES_REQUIRED** | Proposed span invariant fails on NBSP titles; TABLE nodes break tree rules; heading change adds false warnings |
| M5 | **CHANGES_REQUIRED** | Paragraph MOVED rows are forbidden by the schema; fast path drops review warnings |
| M6 | **CHANGES_REQUIRED** | E2 prunes eligible empty-body pairs; subtree vectorization contradicts the exactness rule |
| M7 | **CHANGES_REQUIRED** | Score formula undefined; no evidence schema; incompatible with current validators |
| M8 | **CHANGES_REQUIRED** | Key selection picks the ordinal column and inverts row moves |
| M9 | **CHANGES_REQUIRED** | F-16 cap neither bounds the blow-up nor preserves valid inputs; F-09 corrupts offsets |
| CROSS_MILESTONE | **CHANGES_REQUIRED** | Multi-node relations, spans, budgets and safety invariant not reconciled |

Severity: CRITICAL (silent wrong result or unimplementable core), HIGH (blocks acceptance criteria or breaks behaviour), MEDIUM, LOW. CRITICAL and HIGH are blocking.

---

## M2 — Multi-dimensional change evidence: CHANGES_REQUIRED

**M2-1 (HIGH, DERIVED) — Case-only `UNCHANGED` is rejected by the schema.**
- Where: spec §2.2.2 (`category` change); `app/schemas/alignment.py:316-317`.
- Counterexample: `Điều 2` → `ĐIỀU 2`, same body. Engine emits `UNCHANGED`; validator tests `(old.number_label == new.number_label) != (category == "UNCHANGED")` on raw labels → `category inconsistent with numbering` → HTTP 500.
- Root cause: spec changes the producer, not the validator.
- Revision: validator compares κ(label). Tests: case-only heading through `compare_structured_texts` **and** `StructuredComparisonResponse.model_validate`.

**M2-2 (HIGH, DERIVED) — `category` and `change_types` can contradict.**
- Where: §2.1.2 vs §2.2.2; `clause_aligner.py:259`.
- Counterexample: `Khoản 1` → `1.` (format only): raw labels differ, so `category=RENUMBERED`; κ equal, so `change_types=[]` and `label_change` must be `None`.
- Root cause: two different equality relations for one concept. Revision: derive `category` from κ too; add a validator linking `category` ↔ `change_types`. Tests: that pair; all category values.

**M2-3 (HIGH, DERIVED) — "Backward compatible" is false for the backend validator.**
- Where: §2.2.1 and §2.2.3 invariants; `alignment.py` `StructuredComparisonResponse`.
- Counterexample: a stored v1 response with a renumbered pair has no `label_change`, and an insert opcode has no `old_anchor`; both new "MUST be non-null" invariants reject it.
- Root cause: defaults make fields optional, invariants make them mandatory. Revision: version-gate the invariants (bump a schema version) or state that stored responses are never revalidated. Tests: validate a frozen v1 JSON.

**M2-4 (MEDIUM, DERIVED) — Anchors are not part of the shared evidence.**
- Where: §2.4 `EvidenceSegment.kind`. Counterexample: an insert gives the old side an anchor that neither `DiffPane` nor export renders; Master Phase 2 asks for zero-length anchors and one evidence source.
- Root cause: segment model covers non-empty ranges only. Revision: add an `anchor` segment. Test: identical anchor markup in pane and export, including position 0 and end of text.

**M2-5 (MEDIUM, DERIVED) — `FORMAT_CHANGED` undefined.**
- Where: §2.2.2 ("if specified"). Counterexample: `100 VND` → `100 đồng` has no defined `change_types`. Root cause: requirement deferred without owner. Revision: define it or mark it explicitly out of scope in the matrix. Test: formatting-only pair.

**M2-6 (MEDIUM, DERIVED) — Additive bytes can push results over the cap.**
- Where: §2.2.3; `config.MAX_COMPACT_BYTES = 8 MiB`, `MAX_CHANGE_OPCODES = 50,000`.
- Counterexample: 50,000 opcodes × `"old_anchor":null,"new_anchor":null` is about 1.7 MB extra; a result near 7 MB becomes `RESULT_TOO_LARGE`.
- Root cause: null fields serialized. Revision: omit nulls or measure. Test: near-limit differential.

**M2-7 (LOW, DERIVED)** — Dotted clause labels (`2.1`) produce target `KHOẢN 2.1 ĐIỀU 2`, which `_CROSS_REF` (`khoản\s+\d+`) can never emit (`entity_extractor.py:34-38`), so F-07.3 stays silent for dotted clauses. Unresolved-reference keys need NFC + whitespace collapse, not `casefold` alone, or `khoản  này` ≠ `khoản này`. Tests for both.

Checked and sound: number-only span strictly inside `[0, body_offset)` with "return None, never guess"; `điểm đ` regex fix; removing self-mappings; preceding token of a non-equal opcode is always an equal token.

---

## M3 — Alignment correctness: BLOCKED

I applied F-02, F-19 (`t₂`) and the F-22 length cap to a scratch copy and ran the eight alignment/parser/schema test files: **4 failed, 166 passed** (VERIFIED). All five repros were run before and after.

**M3-1 (CRITICAL, VERIFIED) — F-02 fix contradicts an intentional tested contract.**
- Where: spec §1.1; `tests/test_clause_aligner.py:222` (`test_weak_local_edge_is_not_resurrected_below_orphan_threshold[0.55, 0.59]`), `:206` (`test_orphan_component_overflow_and_local_fallback`).
- Counterexample: patched code leaves `{'u': ('v', 0.59, 'STAGE1_INTRA_CLAUSE')}`; the test asserts `{}`.
- Root cause: the suite specifies exactly the behaviour F-02 calls a bug. Spec §2 also requires "zero weakened assertions". Both cannot hold.
- **Needs the owner:** change that contract (and these tests) or keep it and accept F-02. The fix does resolve the F-02 repro (`DELETED+ADDED` → `MODIFIED`).
- Tests after decision: F-02 repro; a cross-parent candidate beating a weak local one; two weak locals (0.40+0.40) versus one stronger cross-parent move (0.70), since sum maximisation now lets the weak pair win.

**M3-2 (CRITICAL, VERIFIED) — F-02 and F-19 fixes interfere; crossing survives.**
- Where: spec §1.1 + §1.2; `clause_aligner.py:164-166`, `similarity.py:108-120`, `assignment.py:140-146`.
- Measurement: 370 article layouts with two identical-edit duplicates, count of crossed matchings: current code **56**, `t₂` alone **0**, `t₂` + F-02 fix **30**. Example with both fixes: n=3, old duplicates at 1,2, new at 2,3 → `(1→3, 2→2)`.
- Matrix level: 636 position/score combinations whose primary sums are equal in real arithmetic differ by about 1e-16 in floats; the proposed `t₂` returns the crossed matching in **all 636** (e.g. m=4, lex=0.9, old (0,1), new (1,2), difference 1.1e-16).
- Root cause: `position_similarity` puts a float L1 term in the **primary** weight. The exact dyadic objective treats rounding noise as a real preference, so no tie-breaker is consulted. F-02 keeps these position-bearing LOCAL scores into recovery.
- Consequence: Corollary 1 holds only for exactly equal binary values, not for "equal similarity". The research doc's "unique order-preserving optimum on every equal-similarity tie" is false.
- Revision: quantise primary scores (e.g. integer multiples of 1e-12) before the exact objective, or compute position in rationals, or keep position out of the primary weight. Specify `uncross` for equal primary weights regardless of keys.
- Tests: the 370-layout sweep asserting zero crossings; the 636 matrices; run with **both** fixes applied.

**M3-3 (HIGH, VERIFIED) — `t₂` requires a test-oracle change the spec does not mention.**
- Where: `tests/test_assignment.py:23-35`. Counterexample: `assert 32 == 40` on the tie objective (the oracle encodes L1). Root cause: tie rule is a tested contract. Revision: state the approved oracle change. The proof algebra itself (`2·Δx·Δy > 0`, `base = size·M² + 1`) is correct.

**M3-4 (HIGH, VERIFIED) — F-22 `title=None` adds a false review warning.**
- Where: spec §1.3.1; `contract_parser.py:279` (`expecting_title = article_heading["title"] is None`), `:253-260`, `:121-123`.
- Counterexample: inline article > 120 chars followed by a clause now carries `ARTICLE_TITLE_UNRESOLVED` (was `[]`), and `count_prefixes` also changes mode.
- Root cause: `title is None` means both "title on next line" and "no title". Revision: separate flag (body already inline). Tests: long inline article has no new warning; next ALL-CAPS line is not swallowed.

**M3-5 (HIGH, VERIFIED span / DERIVED rule) — F-03C coverage rule misclassifies pure formatting edits.**
- Where: §1.4.2. Counterexample: `Giá là 100.000 đồng.` → `… VND.`: money entity ends at offset 22, opcode `đồng.` ends at 23. "Fully covered" is false, so every sentence-final currency alias change becomes MEDIUM/`TEXT_EDIT`.
- Root cause: opcodes are whitespace tokens including punctuation. Revision: compare non-covered residue after stripping punctuation, on both sides. Tests: sentence-final, comma-final, parenthesised.

**M3-6 (HIGH, DERIVED; wrap behaviour VERIFIED) — F-08 treats `\n` as a sentence end.**
- Where: §1.4.3; `entity_extractor.py:357-363`. `own_text` has `\n` at every physical PDF line.
- Counterexample: `Phạt 8% trên phần\nvi phạm` truncates to base `phần`; the unwrapped version gives `phần vi phạm` → false CRITICAL `PERCENTAGE_CHANGE` on any modified row that merely re-wrapped. (Already today the bases differ: `'phần vi phạm'` vs `'phần\nvi phạm'`.) `TP.` and `v.v.` also truncate.
- Root cause: physical line treated as sentence. Revision: collapse whitespace first; terminate on punctuation with an abbreviation list. Tests: re-wrap + unrelated edit; `TP. Hồ Chí Minh`.

**M3-7 (MEDIUM, DERIVED)** — F-10 by re-running parent extraction costs O(children × parent length) and counts against per-node caps; cache per parent. F-22's token-level fallback changes title scores, so M6's "dense reference" must be post-M3. F-03A is sound and `test_verbatim_move_is_medium` stays valid.

---

## M4 — Unified document representation: CHANGES_REQUIRED

**M4-1 (HIGH, VERIFIED) — Invariant 2 rejects ordinary PDF titles.**
- Where: §3.1 invariant `own_text[heading_span].strip() == title`; `layout_cleaner.recognition_text`.
- Counterexample: `Điều 1. Phạm vi áp dụng`: `title` = `'Phạm vi áp dụng'` (NBSP replaced), `own_text` keeps NBSP; no slice equals the title → HTTP 500. BOM behaves the same.
- Root cause: title is derived from recognition text, span from source text. Revision: compare after the same normalisation. Tests: NBSP and BOM inside and around titles.

**M4-2 (HIGH, DERIVED) — Emitting `TABLE` nodes inside articles breaks the tree.**
- Where: §3.2; `alignment.py:113-129` (only CLAUSE may have a parent, parent must be ARTICLE).
- Counterexample: `dev_table_reorder`: the table must be a root node; the article loses those lines from `own_text`/`anchor_key`, a table inside a clause splits the clause, and the new `table_grid` field is not declared although models are `extra="forbid"`.
- Root cause: two-level tree has no place for a nested block. Revision: keep text ownership and add `table_grid` metadata on the owning node, or define a new parent rule and update both validators. Tests: table in article, in clause, between clauses.

**M4-3 (HIGH, DERIVED, same cause as M3-4)** — §2.2 sets `title=None` for long tails without separating "body inline" from "title on next line".

**M4-4 (MEDIUM, DERIVED) — Sentence splitter conflates physical lines with sentences and can overflow results.**
- Where: §3.1 invariant 5.
- Counterexample: PDF-wrapped sentence → two "sentences", which M5/M7 then match or move as units. 500,000 characters of short lines → on the order of 250,000 spans ≈ 5 MB+ of JSON in an 8 MiB cap → new `RESULT_TOO_LARGE`. The `\d+\.` exception also suppresses splits after `… Điều 5. Bên B …`.
- Root cause: `\n` as terminator; unbounded list in the response. Revision: join wrapped lines before splitting; bound or keep spans internal. Tests: wrap invariance; near-limit document.

**M4-5 (MEDIUM, DERIVED)** — `body_span` is defined two ways (§3.1: `[body_offset, len)` "or after heading"). Master Phase 1 asks for bounding boxes and paragraph boundaries; no field carries either. `CURRENCY_START` omits `JPY`, `VNÐ`, `Đồng`, so `1.JPY`/`2.Đồng` open clauses under the zero-space rule; the `PDF/DOCX` list is ad hoc. Pipe/geometry detection has no refusal rule for two-column signature or bilingual layouts.

Checked: numeric non-headings (`2.75`, `07.11.2034`, `6.240.000`) are rejected by the uppercase guard; `body_start("2.Tên…","2")` returns 2.

---

## M5 — Adaptive router: CHANGES_REQUIRED

**M5-1 (CRITICAL, DERIVED) — Paragraph moves are illegal in the current schema.**
- Where: §4; `alignment.py:277-278` (`block outside move convention`: only ARTICLE/CLAUSE may be `MOVED*`); `clause_aligner.py:301-303` computes moves for those two only.
- Counterexample: `dev_moved_paragraph` emitting a `PARAGRAPH MOVED` row fails validation. Paragraph units also have no legal `parent_id`.
- Root cause: spec adds a unit without defining its node/relation type. Revision: represent paragraph moves as sub-node evidence (spans) or extend `Kind`, parent rule and move convention explicitly. Tests: acceptance case through schema validation.

**M5-2 (HIGH, VERIFIED) — `EXACT_MATCH` would suppress review warnings.**
- Where: §2 row 1; `clause_aligner.py:268-270`.
- Counterexample: a document with two identical clauses compared with itself today returns `needs_review=True`, `AMBIGUOUS_CLAUSE_ALIGNMENT`. A fast path emitting `UNCHANGED`, confidence 1.0, drops it (also alternatives, cross-reference and ambiguous-entity warnings).
- Root cause: equality of text is treated as certainty of alignment. Revision: fast path may skip scoring only; it must produce identical rows. Tests: differential fast vs full on duplicates, unresolved references, parser warnings.

**M5-3 (HIGH, DERIVED) — Routing conditions are circular and unordered.**
- Where: §2 `GLOBAL_ALIGNMENT` ("`moved` non-empty") and `RECOVERY` (low-confidence pairs) are alignment **outputs**. Conditions overlap with no precedence. `PARTIAL`/`FAILED` appear in the table but not in the `strategy` Literal or any response field.
- Counterexample: a structured document with one moved article matches `STRUCTURED_DIFF` and `GLOBAL_ALIGNMENT`.
- Root cause: pre-routing and post-processing mixed. Revision: two stages with explicit precedence; define where status lives. Tests: determinism and one-strategy-per-scope.

**M5-4 (MEDIUM, DERIVED)** — Decomposing a document because the **other** version reordered lines makes node structure depend on the pair; node IDs and parse output are no longer per-document. State this and test that unrelated edits do not change decomposition. Hash equality must include labels, titles and `section_context`.

---

## M6 — Exact pruning and scalability: CHANGES_REQUIRED

**M6-1 (CRITICAL, VERIFIED) — E2 is not exact for empty bodies.**
- Where: §2.3 theorem; `similarity.py:84-85` (`if left[0] == right[0]: return 1.0`).
- Counterexample: `Điều 5` with no title/body on both sides: key `''`, **0** word and 0 char features, lex = 1.0. Today it pairs (`Điều 5`→`Điều 7`: `RENUMBERED`, similarity 1.0). It appears in no posting list, so pruning yields `DELETED`+`ADDED`.
- Root cause: the proof covers `0.6cos_w + 0.4cos_c`, not the equality short-circuit. Revision: add all equal-key pairs to the candidate set (hash join) before prefix filtering. Tests: empty and punctuation-only bodies; short identical keys below anchor length 20.

**M6-2 (HIGH, DERIVED) — Counter summation is not bit-exact.**
- Where: §2.1 admits "boundary bigrams differ"; §1 demands bit-for-bit; `clause_aligner.py:66-68` joins parts with spaces.
- Counterexample: parts `"bên a"`, `"giao hàng"`: joined text contains bigram `(a, giao)`; summed counters do not → different norm and IDF → scores differ above 1e-12.
- Root cause: contradiction inside the spec. Revision: add the one boundary bigram per join (cheap, then exact) and delete the "or" branch. Tests: article vectors equal key by key.

**M6-3 (HIGH, DERIVED) — F-15 mechanism is incomplete, and F-15.2 is scheduled too late.**
- Where: §2.6; `app/core/jobs.py:17-19` (`extract_pdf_file` has no length check, VERIFIED by reading); `:31`, `:67` check only after full extraction; `app/services/document_service.py` passes no limit.
- Counterexample: one page with millions of glyphs: "abort on the first page that exceeds" runs after `extract_text()` has materialised that page. The "per-page object cap" has no mechanism. pdfplumber page caches must also be released or memory still accumulates.
- Root cause: limit applied to output, not to parsing. Revision: (a) split F-15.2 out as an immediate hotfix: pass `MAX_TEXT_CHARS` to `/documents/extract`, count the same `\n\n` separators as `build_document_text`, return the existing 422 `TEXT_TOO_LONG`; (b) for bombs, specify a pdfminer-level counter or an OS memory limit on the worker. Tests: exactly 500,000 and 500,001 characters across page joins; one-giant-page file; peak memory bound.

**M6-4 (MEDIUM, DERIVED)** — "`pairs` charged only for survivors" redefines what `MAX_ALIGNMENT_PAIRS` bounds; record it as an owner-visible budget semantic change. `assign()` reads `self.scores[u][v]` for all free pairs (`clause_aligner.py:175`), so missing pruned entries raise `KeyError`; specify the default. E5 must recompute titles lazily after a scope change (ORPHAN uses a different formula). Fenwick tie rule must be written: successor ties keep the **smallest** index (`clause_aligner.py:80-83` uses strict `>`), start ties the smallest `r` (`:86`). The "<2 ms at K=3000" claim is NOT_VERIFIED.

**Claim checked and upheld (VERIFIED):** I implemented the §2.3 filter on `dev_over_budget`: **4,003** candidate pairs (budget 50,000), `score_work` ≈ 467k including vectorisation (budget 5M), 0 eligible pairs missed (526 of 52,900 are eligible). The acceptance criterion is feasible. It is not "O(N)" (about 17 candidates per node), and title work was not included.

Required tests beyond the spec: differential suite must include empty bodies, `tau_lex_floor=0`, equal scores, and run against the **post-M3** reference.

---

## M7 — Relationship recovery: CHANGES_REQUIRED

**M7-1 (CRITICAL, DERIVED) — No computable acceptance score.**
- Where: §3 lists six signals; §4 uses "composite multi-signal score ≥ 0.55/0.75/0.80". No weights, no combination function, no tie order between competing groups; "meaningful content tokens ≥ 3" has no definition.
- Counterexample: two unrelated Vietnamese clauses share `bên`, `hợp`, `đồng` (3 tokens), so the guard against forced matches rests entirely on an undefined score.
- Root cause: design stops before the decision rule. Revision: formula, weights, thresholds with dev-set justification, deterministic group selection (set packing order). Tests: unrelated pairs with shared boilerplate; permutation determinism.

**M7-2 (CRITICAL, DERIVED) — No schema for the evidence the acceptance criteria require.**
- Where: §5 adds only `relation_type` and related IDs; §4 promises "subspan move/content evidence".
- Counterexample: `dev_split` needs a MOVE span inside old clause 1 paired with a span in new clause 2. `word_changes` holds one `Span` per side of one pair (`alignment.py:153-156`), replayed over full bodies (`validate_edits`).
- Root cause: one-row-one-pair model unchanged. Revision: define a relation object with `(node_id, span)` pairs and its validator. Tests: split, merge, 2×2, astral offsets.

**M7-3 (HIGH, DERIVED) — Rejected by current validators.**
- `alignment.py:298-301` has no `STAGE3_RECOVERY` stage; `:401-402` rejects a node whose type differs from the row (cross-type) and any second use of a node; `cross_type_match` is not a declared field. "Appears in **at least** one record" weakens today's exactly-once coverage without a replacement rule.
- Revision: spec the new coverage invariant (exactly one owning row, others referenced). Tests: validator negative cases (double ownership, dangling ID).

**M7-4 (HIGH, DERIVED) — Split label evidence conflicts with M2.**
- M2 requires `label_change = None` on unpaired rows; `dev_split` expects `LABEL None→"2"` on a new clause. Revision: define label evidence on relation members. Test: `dev_split` LABEL through the schema.

**M7-5 (MEDIUM, DERIVED)** — `+0.15` gain rule rejects a split where the first fragment already holds ~95% of the source; concatenated texts are not in the fitted IDF corpus, so scores are not comparable to alignment scores; unmatched×unmatched `ONE_TO_ONE` is O(U²), not O(U·C); the trigger `similarity < 0.65` can release pairs M3 just preserved.

---

## M8 — Table diff: CHANGES_REQUIRED

**M8-1 (CRITICAL, DERIVED) — Leftmost unique column is usually the ordinal.**
- Where: §2.3.1.
- Counterexample (`STT | Mã | SL`): old `1|K7|14`, `2|K9|28`; new `1|K9|28`, `2|K7|14` (pure reorder, renumbered). `STT` is non-empty, unique, intersecting → join by 1 and 2 → two "modified" rows, **zero** moves, swapped codes reported as edits.
- Root cause: positional numbering treated as identity. Revision: exclude monotone 1..n columns; choose the key maximising agreement of other cells; if none, content matching. Tests: this case; STT only; duplicate keys.

**M8-2 (HIGH, DERIVED) — No response schema or budget for cell evidence.**
- Where: §2.4 record is not on `AlignedPair` (`extra="forbid"`); `MAX_B3_ENTITIES_TOTAL = 512`.
- Counterexample: a 200-row × 3 money-column table needs 1,200 entities → semantic stage `INCOMPLETE_BUDGET` for the **whole document**.
- Root cause: per-cell analysis added to a global cap. Revision: define the model and a separate bounded table budget. Tests: large table; non-table rows still assessed.

**M8-3 (MEDIUM, DERIVED)** — Header detection ("predominantly non-numeric … or ≥50% shared") is undefined for all-text tables; duplicate headers are ambiguous; positional fallback can pair a renamed column with the wrong one while others are reordered. Merged cells are not detectable from pipe/tab/plain PDF text (an empty cell keeps the count): state the refusal rule precisely. Row moves need span evidence (same gap as M7-2). The guard used on cells inherits H3a5 finding A-B1.

---

## M9 — Hardening: CHANGES_REQUIRED

**M9-1 (CRITICAL, VERIFIED) — F-16: a token-product cap does not bound `diff_words`.**
- Where: §1.1; `app/engines/text_diff.py:22-28`; `config.MAX_DIFF_PAIR_WORK = 2,000,000`.
- Measured (`a 0 a 1 …` vs `a x0 a x1 …`):

| tokens/side | product | seconds |
|---|---|---|
| 200 | 40,000 | 0.06 |
| 400 | 160,000 | 0.52 |
| 800 | 640,000 | 4.13 |
| 1,400 | 1,960,000 (**under the cap**) | **22.16** |

- The same exposure exists today in the structured path (`compact_alignment.py:101-104`); `MAX_DIFF_TOTAL_WORK` admits five such pairs, far beyond the 30 s timeout.
- **Opposite failure:** a normal 20,000-token document with one edit has product 4×10⁸ and diffs in **0.2 s** today. Applying the cap to Phase A would reject it with 422; any Phase A input above about 1,400 tokens per side would break. 14/14 compat uses tiny inputs and would not notice.
- Root cause: `SequenceMatcher` cost depends on repetition structure (roughly cubic here), not on `n·m`.
- Revision: bound the algorithm, not the product: anchor-guided splitting on unique tokens (Master Phase 4 lists it) or a diff with an explicit step/edit-distance budget; alternatively a deterministic work counter inside the matching. "Pre-splitting" changes opcodes, so require a differential test on real-size documents, not only compat.
- Tests: the four rows above with a time bound; 20k-token single edit succeeds; opcode equality on a corpus; both Phase A routes and structured.
- Interaction: no milestone may make this worse; M2's token index for anchors must reuse the existing opcodes, not add a second diff.

**M9-2 (CRITICAL, DERIVED) — F-09 NFC normalisation corrupts source offsets.**
- Where: §1.7; Phase A returns spans into the submitted strings.
- Counterexample: NFD `Điề` is 5 code points, NFC 3; every later span shifts relative to the client's text and PDF page ranges.
- Root cause: normalising without an offset map. "No compat case uses NFD" means compat cannot detect it, not that it is safe. Revision: compare normalised tokens while reporting original spans. Tests: NFD/NFC mix asserting `original[span]`.

**M9-3 (HIGH, DERIVED) — Startup sweep may delete foreign or live data.**
- Where: §1.2; `worker.py:147` prefix `contractdiff-`.
- Counterexample: any directory in `%TEMP%` starting `contractdiff-` older than 60 s (a developer's `contractdiff-export`, or a junction) is removed; a second API process or a reaper-held directory is judged by mtime only.
- Root cause: name prefix as proof of ownership. Revision: marker file with owner PID and creation time, no link following, delete known file names only. Tests: foreign directory survives; junction not followed; live worker survives.

**M9-4 (MEDIUM, DERIVED)** — F-20: the exact-key DP needs "maximum cardinality, then minimum distance" and a reversal-invariant tie rule (a=[0,2], b=[1] has two optima). The later changed-entity loop (`entity_delta.py:96-117`, tie `(i, j)`) is also order-based and is not addressed. Asymmetry confirmed: forward `['DELETED']`, reverse `['ADDED','PAIRED']` (VERIFIED). Property test required.
**M9-5 (MEDIUM, DERIVED)** — Missing from Phase 7: dependency vulnerability and secret scans (Master §11), combining-mark run cap (H3a5 A-N7), worker memory limit (`worker.py:3` states RAM is unbounded), how client cancellation is detected by synchronous endpoints. Removing the parent-side validation under F-23.3 would remove the trust-boundary check in `structured_comparison_service.py`; keep exactly one validation there.

Sound: F-18 reuse of `safe_filename` (`app/api/routes/structured.py:16`), F-13 `parent_id` mapping.

---

## Part C — Cross-milestone architecture: CHANGES_REQUIRED

**C-1 (CRITICAL) — One row = one node pair is assumed everywhere.** M5 (paragraph units), M7 (split/merge), M8 (cells/rows) each need sub-node or multi-node evidence; none shares a model. Define one `Evidence{side, node_id, span, kind}` + `Relation{type, members}` contract **in M2**, before three incompatible ones appear. `evidence.ts` `buildEvidenceSegments(row, node, side)` cannot highlight related nodes or cells.

**C-2 (HIGH) — The safety invariant is not preserved.** Proposed global invariant: *every number, sign or negation change reaches `needs_review=True` or an explicit limitation.* Today it fails for H3a5 A-B1 and for unpaired HIGH rows (A-N5). M7 relations and M8 cells bypass `compact_alignment.py:162` (paired MODIFIED only): a number moved into a split sibling is either unchecked or flagged spuriously. State the invariant and test it after every milestone.

**C-3 (HIGH) — Schema evolution has no versioning.** Additive fields are claimed, but new invariants (M2), new stages and coverage (M7), new node rules (M4, M5) change what is valid. `b3_schema_version` stays `b3-v1`. `api.ts` validates only the envelope, so stored/old responses fail only on the backend. No field-name collision found; semantics collide:

| Concept | Spec A | Spec B | Resolution |
|---|---|---|---|
| Label span | M2 `label_change`: number only | M4 `label_span`: whole label | Node-level `number_span` computed once (M2 helper); `label_span` contains it; `label_change` references it |
| Inline title | M3 F-22 cap in `read_heading` | M4 §2.2 split in `read_heading` | M3 keeps only the defensive `title_similarity` bound; parser change lands once in M4 |
| Move | M2 `change_types` | M5 paragraph move, M8 row move | One relation model (C-1) |
| Label on new node | M2: `None` if unpaired | M7: inserted label | Relation-member evidence |

**C-4 (HIGH) — Budgets are not shared coherently.** `AlignmentBudget.charge` needs a `max_<resource>` field (`alignment_budget.py:28-30`). M5 skips charges, M6 redefines `pairs`/`score_work`, M7 names no resource for concatenated-text scoring, M8 consumes global B3 caps. Specify per stage: resource, formula, failure behaviour.

**C-5 (MEDIUM) — Order and reference.** M6's differential reference must be post-M3 and post-M5. `architecture.md` says P2.a is independent while M3 declares a dependency on it. F-15.2 and F-16 (HIGH, reproduced or code-verified) wait until M6/M9; schedule both as early hotfixes.

---

## Traceability matrix challenge (`TRACEABILITY-MATRIX.md`)

| ID | Severity | Problem | Correction |
|---|---|---|---|
| T-1 | HIGH | F-04/F-05/F-06 listed as "flagged by guard"; false for subjects ending in `hàng` (H3a5 A-B1) | `CHANGES_REQUESTED` |
| T-2 | MEDIUM | H3-SN verification cites a "1000-case fuzz (0 asym)" with no script in the repo; symmetry is only for mirrored opcodes | Commit the script or mark REPORTED |
| T-3 | HIGH | No rows for Master §5 (baseline integrity, holdout rules), §8 (support matrix), §11 (dependency audit, secrets, command injection, worker isolation), §12 (ten test categories), §13 (quality gates), §6 "input quality validation / result validation / limitations" | Add rows with owners and evidence |
| T-4 | HIGH | Phase 4 items "Sparse Bipartite Matching", "Connected Component Assignment", "Anchor-guided Local Diff" absent from matrix and M6; the last is the natural F-16 fix | Add or mark already-satisfied with evidence (`components()` exists in `assignment.py`) |
| T-5 | MEDIUM | Phase 1 bbox and paragraph boundaries, Phase 2 `FORMAT_CHANGED` and context spans have no field | Add rows |
| T-6 | MEDIUM | Known gaps in `known-issues.md` (compound scales `1 tỷ 500 triệu`, prefix currencies, full-width punctuation, money period) and N02 semantic-budget incompleteness have no ID | Add as open items |
| T-7 | LOW | F-12 "fixed" at UI/export only; `result.warnings` still omits page warnings for API consumers | Say so |

Agreed: closing F-07.6 is consistent with `review_priority.py:48-50` (ambiguous reference already sets HIGH). Root cause of T-1..T-7: status derives from milestone reports rather than per-requirement evidence. Required check: every status links to a named test or command.

---

## Algorithm research challenge (`ALGORITHM-RESEARCH.md`)

The document says every algorithm is evaluated on all 17 axes. It is not. Axes: 1 math, 2 I/O, 3 invariants, 4 preconditions, 5 postconditions, 6 time, 7 space, 8 worst case, 9 correctness, 10 determinism, 11 scalability, 12 FP, 13 FN, 14 failure modes, 15 fallback, 16 security, 17 maintainability.

| Algorithm | Substantively covered | Missing or asserted in one phrase |
|---|---|---|
| 1 Guard | 1–15, 17 | 16 (combining-mark cost ignored) |
| 2 L2² assignment | 1, 3–8, 10, 17 | 2, 9, 11, 12, 13, 14, 15, 16 |
| 3 Prefix filtering | 1, 3–8, 10, 15 | 2, 11 (index memory), 14, 16, 17; 9/12/13 asserted "zero" |
| 4 Fenwick LIS | 1, 3, 6–8, 10 | 2, 4, 5, 12, 13, 14, 15, 16 |
| 5 (P1, P2.a, P3, P5, P6 in one table) | 1, 3, 6–8, part of 15 | 2, 4, 5, 9–14, 16, 17 and any alternative/baseline comparison, for all five |

False or unsupported statements to fix (severity HIGH where an implementer would rely on them):

| Claim | Status |
|---|---|
| Alg 1 FN scope is only "subject swap" | **False** (VERIFIED): A-B1, A-N1..A-N4 |
| Alg 1 FPs "`hàng không` stop-list is accepted" | It is a **false-negative** source (VERIFIED) |
| Alg 1 symmetric under reversal | Only for mirrored opcodes (VERIFIED) |
| Alg 1 "milliseconds at 500 KB" | Extrapolation from my timing gives seconds (≈1 s per 120k characters on dense changes) |
| Alg 2 "unique order-preserving optimum on every equal-similarity tie" | **False** for float ties (VERIFIED, M3-2) |
| Alg 3 "zero FP/FN difference" | **False** for empty keys (VERIFIED, M6-1) |
| Alg 3 worst case "collapsed by E4 to O(U²L)" | U = number of distinct texts; unique-but-similar clauses give no collapse |
| Alg 4 "< 2 ms for K=3000" | NOT_VERIFIED |
| P2.a "never falsely triggers RENUMBERED" | `category` still would (M2-2) |
| P6 "any merged table refuses safely" | No detection method (M8-3) |

Benchmarks and differential samples are evidence, not proof: exactness claims need the proof to cover **every** code branch (M6-1 is the example), and "0 mismatches in 200 cases" does not substitute.

---

## Required order before implementation

1. Fix H3a5 A-B1 and re-review (see `H3a5-R-claude.md`).
2. Owner decision for M3-1 (existing local-fallback contract).
3. Hotfix F-15.2; design the F-16 fix.
4. Define the shared evidence/relation schema (C-1, C-3) in M2.
5. Revise M2–M9 specs and send the changed sections for re-challenge.

No milestone is approved.

AEDD-DONE
