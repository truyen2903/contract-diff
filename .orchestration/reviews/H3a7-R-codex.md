# Independent Safety Audit H3a7 — OpenAI Codex

VERDICT: CHANGES_REQUIRED

- Date: 2026-12-01, Asia/Bangkok. Reviewer: **OpenAI Codex**, independent of the H3a5/H3a6/H3a7 implementation in this audit.
- Workspace: `C:\Users\Admin\contract-diff-aedd`, branch `aedd/integration`.
- Base commit: `4cb6259f7116b9858e21bc49198f229ffd08da11`.
- Scope: the **entire accumulated working-tree change**, including the ten modified tracked files, untracked `change_guard.py`, both untracked safety test files, governing decisions/specifications, repro scripts and benchmark artifacts. This is not a review of only the last H3a7 edit. Historical orchestration logs/future design packages are inventoried/fingerprinted, not approved as implemented features.
- Authority: `CODEX-H3a7-REVIEW-PACKAGE.md`, `H3a7-safety-redesign-spec.md`, `H3a6-R-claude.md`, and `DEC-SAFE-20261201` were read. The six authorized expectation changes and the prior approved date/duration policy are retained.
- **Three blocking HIGH defects:** numeric compound suppression still loses real quantities; accounting-negative detection silently fails on additional ordinary numeric forms; the empty-alignment UI hides PDF review warnings. One additional LOW false-positive defect is non-blocking.
- No production code, official tests, specifications, frozen output or Git history was edited. No agent was spawned; no commit, merge, push or staging command was performed. Official write: this report only. Probes, frontend copy and generated reports are under `%TEMP%\codex-h3a7-independent`.

Evidence vocabulary: **VERIFIED** = independently executed or directly checked against the current bytes; **REPORTED** = an author's prior result, not sufficient by itself; **NOT_VERIFIED** = no independent evidence. Source-derived complexity arguments are explicitly identified as such, not presented as measured proofs.

## 1. Reviewed identity and integrity

All eleven package SHA-256 prefixes matched before execution. Full hashes:

| File | SHA-256 |
|---|---|
| `app/engines/change_guard.py` | `87a414bd47db47e17976607c99fc12dee345390b8f019d6aa488cc49463dc03e` |
| `app/engines/compact_alignment.py` | `1d24e5f79bb342b283a74dd309747a75babe4e7916428912aa5b28c5c9c12b49` |
| `app/engines/review_priority.py` | `0dbf12bb6019b9a653109369c5f89bc9ce6957b9ffaad76d573d963e8b8baedd` |
| `app/schemas/alignment.py` | `21d7ae598ad8ca39827fd72ec4faf91eac0957a59684def8e582eaf4a65a63b4` |
| `frontend/src/semanticStage.ts` | `a90cb3c108150904bb9397c5a06e440bb9d6a6a92ca97a5cb724253185693c0f` |
| `frontend/src/semanticStage.test.tsx` | `987d323b9c844854a201697eb000e98762b7ec82a781d500c55dcc386ad998a2` |
| `tests/test_change_guard.py` | `efbf759c63b13a11920a7f397589863f45a1b7685043985e81db5563bb02e0f5` |
| `tests/test_safety_invariants.py` | `94d7ec93fd190fb9738718fe1fb092c3fd75b7bb9d635c8d90fdb01ef9baecf4` |
| `.orchestration/specs/H3a7-safety-redesign-spec.md` | `108bbcf511bba0dcd78b1108b096ca05ea1dbc220ffcdb19d41cc9dd0c741a9c` |
| `.orchestration/repro/eval_h3a7_corpus.py` | `62daf3d09d15ad1a13ef6a5e0d48a3e0080e41c6d362de0694e5bcff75e3c163` |
| `.orchestration/repro/fuzz_change_guard.py` | `90132f2966eb8fccf0f4e436f12e9a4dde88044ce87bdb5e7cbb6a3f49ecc09c` |

Fingerprints use SHA-256. The manifest encoding is UTF-8, one sorted entry `relative_path + NUL + file_sha256 + LF`. It includes all Git-tracked files and Git-visible untracked files; it excludes ignored caches and this report, preventing a self-referential report hash.

| Fingerprint | SHA-256 |
|---|---|
| Complete tracked diff | `f1b4387622bd3f5101628a740ada89bd43559c7fd67f33c5a150949a040ab178` |
| Initial untracked manifest | `8308a1226d39f6bd7795d405dfd31e21060f8bea306458f5c5fb750341fd423b` |
| Initial entire source/metadata manifest | `191d6e58f43d14bb2b8129c3a5b790ccbc1d3a0396a63df58b6f939af21be103` |
| Final entire non-report manifest (includes concurrent design review) | `e61521f3c7241bc4913644761b5ac1373f62337f409768d29f0b1e51784e08a5` |

Concurrent added review SHA-256: `573a1e84cc0271192f78877de5a70fa701400ad86f731af781fa6fd5aef01bef`.

The initial manifest has 326 files, including 154 untracked files. All 326 original file hashes remained unchanged. During the audit, an unrelated `REV3-design-challenge-claude.md` appeared from concurrent work; this auditor did not create it. Its header explicitly excludes H3a7 code approval. The final non-report manifest includes that addition (327 files). Its future-milestone verdicts do not determine this verdict.

`git diff --binary HEAD --` fingerprints the complete tracked diff, not only `app/`. `git diff --cached --name-only` is empty. The untracked implementation/test files are covered separately by the manifest and the hashes above; ordinary `git diff` alone would omit them.

## 2. Blocking findings

### H7-B1 — Numeric-compound exemptions still erase quantity changes (HIGH, BLOCKING)

**Locations:** `app/engines/change_guard.py:80`–86, `:153`–160; number promotion occurs later at `:176`–184. `H3a7-safety-redesign-spec.md:49`–50 supplies S1/S2.

**Minimal pairs, VERIFIED in both directions, NFC/NFD and astral-prefix variants:**

| Old body | New body | Business change |
|---|---|---|
| `giao năm triệu tập hồ sơ` | `giao năm tập hồ sơ` | Five million volumes to five volumes |
| `giao một triệu tập hồ sơ` | `giao một tập hồ sơ` | One million volumes to one volume |
| `giao một trăm tư bản sao` | `giao một trăm bản sao` | 104 copies to 100 copies |
| `giao một nghìn tư bản sao` | `giao một nghìn bản sao` | 1004 copies to 1000 copies |

Also verified directly: `nộp năm tỷ lệ phí → nộp năm lệ phí`, and `giao một trăm chín chắn cửa → giao một trăm chắn cửa`, both return no guard codes. In contrast, `hai triệu tập`, `7 triệu tập` and `hai mươi tư bản` edits flag, confirming a context-dependent hole rather than a general failure of the test setup.

For the first four pairs, the symmetric direct guard returns `[]` in **both** directions. The structured pipeline returns a paired `MODIFIED` row with `warnings=[]`, `review_reasons=['TEXT_EDIT']`, `semantic_signals=['TEXT_EDIT']`, `review_priority='MEDIUM'`, `needs_review=false`, and no entity delta. The real HTTP endpoint also returns **200, semantic_stage=COMPLETE**, and `needs_review=false` for `giao năm triệu tập hồ sơ → giao năm tập hồ sơ` and its reverse.

**Root cause:** compound classification precedes numeric promotion. `_preceded_by_numeric` accepts a raw digit, a restricted standalone number word, or `thứ/quý/hàng`; it does not recognize `một/năm/trăm/nghìn` in numeric context at that point. Consequently `triệu tập` or `tư bản` is exempted, and the later promotion loop skips it. In `giao năm triệu tập hồ sơ`, even `năm` remains WORD because the numeric neighbor was already exempted. In the 104-copy case, `trăm` eventually becomes NUMBER, but `tư` remains exempted.

**Violated contract:** S1's unexplained number-change guarantee and the conservative numeric-boundary intent of S2/DEC-SAFE. This is **not H6-6**: the changed token is `triệu` or the contextual numeric `tư`; it is not deletion of an isolated ambiguous `một/năm` without numeric context. The documented quiet `một tỷ lệ nhỏ` exception does not authorize suppressing a million-volume quantity.

**Required correction:** establish numeric context before permanently exempting a compound, including already numeric multiword phrases. Preserve the explicitly benign `một tỷ lệ nhỏ`, `triệu tập cuộc họp`, `đầu tư`, `vật tư` controls. Do not restore any `không` exemptions.

**Required regression tests:** each pair above, both directions, NFC and NFD; direct guard and structured API; add `một trăm chín chắn cửa`. Assert a guard or material warning, `needs_review=true`, unchanged priority/signals relative to a guard-disabled run, and retain the quiet controls. Add these mutations to the metamorphic oracle, which currently changes a digit while retaining the scale and therefore misses this class.

### H7-B2 — Accounting polarity disappears when the parenthesized numeric form is not one digit run plus at most two recognized words (HIGH, BLOCKING)

**Locations:** `app/engines/change_guard.py:43`–77, particularly `:48`, `:61`, `:68`; fallback at `:124`–132. S1 at `H3a7-safety-redesign-spec.md:49` does not list these as valid exceptions.

**Minimal pairs, VERIFIED both directions:**

| Old body | New body |
|---|---|
| `số dư (25 000) điểm` | `số dư 25 000 điểm` |
| `số dư (25\u00a0000) điểm` | `số dư 25\u00a0000 điểm` |
| `số dư (5 nghìn tỷ đồng)` | `số dư 5 nghìn tỷ đồng` |
| `số dư (5 triệu đô la)` | `số dư 5 triệu đô la` |

Here `\u00a0` denotes an actual NBSP. The independent dataset uses additional values 73 and 7, so the observation is not tied to these literals.

Direct symmetric guard: `[]` in both directions. Structured result: `MODIFIED`, `MEDIUM`, no warnings, no entity delta, `needs_review=false`. A real HTTP comparison of `(7 nghìn tỷ đồng) → 7 nghìn tỷ đồng` also returns **200 + COMPLETE + no review**, both directions.

**Root cause:** `_match_parenthesised_number` consumes only `_DIGITS` followed by `%` or up to two words from `_NUMBER_WORDS | _UNITS`. Space/NBSP-grouped digits, three-word scale/currency suffixes and `đô la` fail that recognizer. Tokenization then discards the parentheses and sees the same positive digit/word sequence on both sides. This failure is present **without any entity masking**; a union of two empty warning sets cannot repair it. `(73.000)`, `(73,5%)` and `(7 triệu đồng)` controls do flag.

**Violated contract:** S1's sign/accounting-negative preservation; H6-3's correction is only partial under the published broader contract. Ordinary space grouping and multiscale Vietnamese quantities have no documented H3a7 accounting exclusion. A silent complete result for these cases cannot be deferred as an M4/M9 feature.

**Required correction:** retain evidence of edited accounting delimiters around numeric content even when the amount parser cannot fully understand that content. Keep the recognition/search bounded and preserve ordinary nonnumeric-parenthesis controls; parsing every possible monetary value is not required to raise a conservative review warning.

**Required regression tests:** the four forms above in both directions, NFC/NFD, ASCII space/NBSP, with no entities and with formatting-only/overlapping entity spans inside the parentheses. Assert the negative marker cannot be fully masked by an interior entity, `needs_review=true`, and no guard-driven priority/signal changes. Keep `( 5.000 )`, `(5%)`, `(5 triệu đồng)` and benign punctuation tests.

### H7-B3 — Empty alignment hides actual PDF safety warnings and removes export access (HIGH, BLOCKING)

**Location:** `frontend/src/App.tsx:37` returns before `SummaryBar`, semantic/document/page warning rendering and the export toolbar at `:38`. API aggregation remains correct at `app/engines/compact_alignment.py:224`.

**Minimal repro, VERIFIED through a real browser upload and real HTTP worker:** construct two valid PDFs, each with one blank page (`tests/conftest.py::build_pdf([''])`, in memory), and submit them to `/api/v1/comparisons/structured/pdf` through the UI.

API result (200):

```json
{
  "alignments": [],
  "warnings": [],
  "needs_review": true,
  "semantic_stage": {"status":"COMPLETE","error":null},
  "old_document": {
    "nodes": [], "needs_review": true,
    "page_warnings": [{"page_number":1,"warnings":["EMPTY_TEXT","EMPTY_OR_SCANNED_PAGE"]}]
  }
}
```

The new document has the same warnings. UI main content is exactly:

```text
Chưa có kết quả
Không có bản ghi alignment để hiển thị.
So sánh tài liệu
```

There is **no visible scan/empty-page warning, no needs-review indication and no export button**. `buildHtmlReport` called programmatically preserves the page warnings, but the ordinary user cannot reach it from this result. Screenshot: TEMP `empty-pdf-ui.png`; executable probe and JSON evidence are fingerprinted below.

**Violated contract:** S5 applies to all `needs_review` and page warnings, not only results with rows. The task explicitly requires fallback/UNCHANGED/LOW states not to hide review. This is present in the accumulated code, even though the early-return shape predates the latest H3a7 edit; the audit is explicitly cumulative.

**Required correction:** preserve document/page warning presentation and the review state when `alignments` is empty. The empty comparison workspace may remain, but it must not bypass warning handling and an appropriate report/export path.

**Required regression tests:** real structured-PDF response with two blank PDFs; render an empty-row result with `needs_review=true` and page warnings; assert localized warnings and manual-review status are visible and export retains them. Include one-sided empty/scanned document and empty-row top-level warning controls. Keep the warning-free empty-result behavior.

## 3. Non-blocking finding

### H7-N1 — Currency alias inside unchanged accounting parentheses creates an unexplained-number warning (LOW, NON-BLOCKING)

**Locations:** `app/engines/change_guard.py:67`–76 includes suffix words in the composite NUMBER value; `:245`–246 requires full coverage; `:338` compares the complete values.

**VERIFIED repro:** `số dư là (7 triệu đồng) → số dư là (7 triệu VND)`. Both directions, NFC/NFD/astral variants, produce `UNEXPLAINED_NUMBER_CHANGE`, `LOW`, `needs_review=true`, despite an unchanged amount, currency and accounting polarity. The entity delta is formatting-only. The six executions of this independent base pair all flag. A currency alias outside parentheses stays quiet.

**Cause:** interior entity coverage cannot mask the composite token's unchanged parentheses, and its value includes `đồng` versus `vnd`. This is a quiet-formatting intent violation, not a hard safety blocker: it sends an unnecessary review without hiding a real risk or raising priority. DEC-SAFE's six `không` tests are not evidence that this particular amount changed.

**Improvement/regression:** preserve the accounting sign while allowing an explained interior currency alias to cancel. Test the pair both ways with `needs_review=false`/no guard warning, while `(7 triệu đồng) → 7 triệu VND` must still flag. This is optional for this gate; do not weaken accounting safety to remove the false positive.

## 4. H6-1 through H6-10 closure

| Finding | Status | Independent evidence / remaining boundary |
|---|---|---|
| H6-1 | CLOSED | `change_guard.py:17`, `:180`–182: all eight listed negations classify conservatively; no nominal-`không` exemption helper/tables remain. Original counterexamples and six revised tests pass; new negation dataset has 48/48 review outcomes. |
| H6-2 | **OPEN** | Original `hai`/digit examples pass, but `:80`–86 and `:153`–160 still suppress contextual quantities: H7-B1. The word `universal` overstates the actual preceding-context coverage. |
| H6-3 | **OPEN** | Original NBSP, delimiters, Unicode fraction signs and three accounting fixtures pass. Ordinary additional accounting forms fail: H7-B2. |
| H6-4 | CLOSED | `_SPACED_SIGNS` at `:12` is `+−±`; spaced ASCII hyphen/en dash range/list controls are quiet, explicit plus transitions flag. Documented spaced-ASCII-minus removal tradeoff retained. |
| H6-5 | CLOSED within stated adjacent-token scope | `:293`–310 handles replace/pre-negation scope tokens; original examples pass and 24 new modal-scope executions flag. Ordinary predicate synonyms remain quiet. This does not prove arbitrary syntactic scope analysis. |
| H6-6 | DOCUMENTED_LIMITATION | Spec `:49`, `:85`, known-issues `:112`. Standalone `năm` deletion remains quiet in six independent variants. This accepted limitation does not encompass H7-B1's scale/context edits. |
| H6-7 | DOCUMENTED_LIMITATION | Parser `:385`, `:395` removes blank lines before `own_text`; spec `:86`, known-issues `:113` defer paragraph provenance to M4. Direct blank-line guard is quiet while the paired pipeline modal-tail replacement conservatively flags. See qualification below. |
| H6-8 | CLOSED as reproducibility/evidence repair | Rerun: correct denominator 3423, all 72 raw asymmetries saved, computed categories, 600 narrow oracle mutations, seven profiles/three repeats. Classification is heuristic, and the benchmark times the raw guard only (`fuzz_change_guard.py:281`); neither proves end-to-end correctness or complexity. |
| H6-9 | CLOSED within S7's explicit domain | `change_guard.py:358`–395; call site `compact_alignment.py:163` passes `guard_fn=unexplained_changes`. Mirrored tests, monkeypatch controls and 5000-case symmetric rerun pass. Product cap and upstream entity pairing remain explicit exceptions. |
| H6-10 | CLOSED for current code-label synchronization | `semanticStage.ts:47` labels `LABEL_NOT_AT_START`; S5 test reads backend source. It still uses a selected-file/regex catalogue and three dynamic literals (`test_safety_invariants.py:119`–139), not an exhaustive future-code discoverer. Full integration S5 remains OPEN because of H7-B3. |

H6-7 qualification: replacing a modal tail across a retained blank-line gap is an observed conservative false positive. Removing only a blank paragraph gap can normalize to `UNCHANGED` with no review (`không\n\nđược hoàn phí → không được hoàn phí`). That lies outside S1's paired-modified lexical-edit domain. Thus `never missing` in the H6-7 note must not be generalized to paragraph semantics. M4 remains a future requirement; it is **not** being made a current blocking fix here.

## 5. DEC-SAFE test-integrity audit

**VERIFIED:** tracked `git diff -- tests/` changes only `test_review_priority.py`: the old HIGH date-change/no-review expectation becomes HIGH + review + `DATE_OR_DURATION_CHANGE`. This has the earlier approved date/duration business basis in `decisions.md`, independent of the six quiet-compound changes. The 30-to-90-day outcome remains HIGH + review, including real HTTP in both directions.

The guard tests are untracked at HEAD, so Git alone cannot establish their H3a6 history. I found an existing prior-review scratch copy `.../claude/7a81e431fe1166c9/6f4fb8b1-4ea6-4a9d-92f6-a0b24f9880e1/scratchpad/m3r2`. Its guard SHA-256 is `93fcc31054146f5e7b14ec9afa8bce3bcd814c9b78572b55fcd888ce8d890c7b`, exactly the H3a6 target described by Claude; its test file SHA-256 is `41f12e397302e13e184e0e944dec8b2c89eb9b30fc604604b9057ba0cd619d40`. This is corroborating historical evidence, not a signed Git checkpoint.

AST/text comparison against that copy shows:

1. No existing test function deleted; bodies/assertions of existing functions are unchanged.
2. Exactly four cases move from `test_review_quiet_cases_end_to_end` and two from `test_h3a6_quiet_contextual_compounds_and_non_numeric_homonyms` to the new conservative-review test.
3. Exact moved cases: `đường hàng không`, `không gian làm việc`, `điều hòa không khí`, `đóng gói chân không`, `hãng hàng không`, `túi chân không`, with the exact old/new sentences in DEC-SAFE. Their new assertions require the negation warning in warnings/reasons, review=true, MEDIUM and `['TEXT_EDIT']`.
4. New quiet controls and regression cases are added; no other old quiet/positive case changes expectation. No added skip, xfail or deleted assertion was found. Other existing backend test files in that H3a6 copy are byte-identical.
5. Frontend test diffs only add cases/imports; no legacy assertion is weakened. `tests/test_safety_invariants.py` is additive and untracked.

Conclusion: **zero unauthorized expectation weakening found**, with the explicit provenance limitation that the untracked H3a6 history is corroborated by the prior scratch snapshot rather than Git history. No compound exception should be restored.

## 6. Independent dataset and invariant assessment

The independent dataset contains **60 new base pairs, 360 executions**: each pair forward/reverse under NFC, NFD and an astral-prefixed NFD form. It is separate from the author's 68-case corpus and uses a fresh stable clause context:

```text
Điều 1: Phạm vi lưu ký
1. Trong quá trình thực hiện, {body}; quy trình lưu hồ sơ được duy trì.
```

Each execution validates the response schema, verifies a paired MODIFIED clause, repeats the result for determinism, checks row review/warning consistency, compares guard-enabled versus guard-disabled priority/signals, compares symmetric guard codes in both directions, and checks exact source-segment slices against the input where `raw_exact=true`.

| Group | Executions | FN | FP | Observed review=true |
|---|---:|---:|---:|---:|
| negation | 48 | 0 | 0 | 48 |
| modal | 24 | 0 | 0 | 24 |
| scope | 24 | 0 | 0 | 24 |
| numbers | 30 | 0 | 0 | 30 |
| compound_magnitude | 36 | 24 | 0 | 12 |
| accounting | 42 | 24 | 0 | 18 |
| signs | 48 | 0 | 0 | 48 |
| benign_controls | 54 | 0 | 0 | 0 |
| accounting_alias | 6 | 0 | 6 | 6 |
| h6_6 | 6 | 0 | 0 | 0 |
| out_of_scope | 24 | n/a | n/a | 6 |
| unsupported | 18 | n/a | n/a | 0 |

The 48 false-negative executions represent **eight distinct base pairs** expanded by six transformations, not 48 independent business scenarios. The six false positives likewise represent one base pair. Documented-limit/unsupported rows are not silently counted as successes or failures of a claimed general semantic oracle. **No overall accuracy estimate is warranted.** All six variants of each base have identical warning/priority/review outcomes; all repeat/non-interference/source-slice assertions pass.

| Invariant | Domain, preconditions and actual verification | Assessment |
|---|---|---|
| S1 | Paired MODIFIED/MOVED_AND_MODIFIED, ordered disjoint own-text opcodes; supported numeric/negation classes; only justified entity masking. New quantity and accounting mutations exercise that domain. | **Fails H7-B1/B2.** Eighteen passing invariant tests are finite fixtures/generators, not a universal proof. |
| S2 | Eight `_NEGATIONS` and contextually numeric compound syllables; accepted lexical-number exceptions remain. | Negation redesign holds on tested cases; numeric suppression still fails H7-B1. |
| S3 | Known B3 token/entity/pair-budget failures; B2 refusal rather than a misleading complete result. | VERIFIED current paths: UNASSESSED, explicit incomplete warning, review=true. Coarse full-body replacement still flags a removed negation. M7/M8/M9 degradation mechanisms are **NOT_VERIFIED/unimplemented here**, not current implementation coverage. |
| S4 | Paired rows; guard only adds warnings/reasons. | VERIFIED across all 360 executions and official tests. Priority/signals unchanged by disabling the guard; version v2 and 30→90 HIGH + review preserved. Top-level page-only review intentionally need not equal `bool(result.warnings)` under F-12; the row invariant does. |
| S5 | All current warning/reason labels, rows including LOW/UNCHANGED/UNASSESSED, document/page warnings, escaped HTML. | Working paths VERIFIED in browser/export/PDF; **fails empty-row H7-B3**. Source-scan test is selected regex coverage, not exhaustive discovery of arbitrary future emissions. |
| S6 | Original code-point offsets, per-token NFC, source segments; JavaScript UTF-16 conversion. | VERIFIED sample schema/source slices for 360 cases plus real browser astral/NFD highlights. Official S6 test merely asserts warnings; it does not itself assert exact spans. No universal proof, and long pathological combining runs remain known A-N7/M9 work. |
| S7 | Same paired texts/body offsets, actual forward/reverse diff scripts, symmetrically swapped deltas, token product ≤200000. | VERIFIED within domain; warning-set union is symmetric by construction. It does **not** imply either direction is semantically correct. B1/B2 are symmetric false negatives. |

Additional boundaries independently probed:

- `không/chưa/chẳng/chả/đừng/chớ/cấm/miễn` deletion/insertion, modal reversal and adjacent `chỉ/bao/đơn` changes flag; benign unchanged predicates/compounds remain quiet.
- `đếch`, `trừ/ngoại trừ`, standalone units/comparators, `hoặc↔và` without a changed numeric/negation token, and arbitrary subject/scope interpretation are not covered as general semantic rules by this guard. A-N3/subject-swap limits are not new release blockers.
- Signs separated from digits by U+200B or U+FEFF (`-\u200b73 → +\u200b73`, `-\ufeff73 → +\ufeff73`) are silent. These are unsupported sign-tokenization forms, not NFC/NFD equivalences. Record as a known boundary; no claim of detecting every visually equivalent Unicode sign string is justified.
- Partial/duplicate/overlapping masks over interior accounting digits still leave the sign/negation visible on recognized accounting forms. Invalid/inherited spans and the exact `4 * count` visit-count test pass. Fully explained material entities legitimately suppress duplicate guard warnings while their semantic warnings remain.

## 7. Symmetric warnings: correctness, provenance and cost

`symmetric_unexplained_changes` first evaluates forward codes; if both categories already exist, returning immediately is safe at the **code-set** level. The threshold uses a symmetric whitespace-token product. Otherwise, if an unflagged candidate category exists, it runs the reverse diff, shifts spans into the corresponding original own-text coordinates, swaps old/new entities, and returns a canonical union. Sets prevent duplicate codes; the pipeline and frontend review-item helper also deduplicate codes.

Under the stated preconditions, swapping inputs simply exchanges the two sets in the union. The missing-category token check does not discard an attainable category when neither side has its necessary candidate. This is a source-derived symmetry argument, **not an argument that either set contains every business risk**. It depends on the incoming forward opcodes actually being the corresponding `diff_words` result and on swapping the same deltas. Arbitrary externally supplied coarse/partial scripts have a weaker contract.

**Provenance:** reverse-only warnings retain the row's existing forward `word_changes` and both node/source-segment maps. The reverse script is not persisted and there is no per-warning token-span/direction field. Existing diff spans still describe edited source text, including NFD/astral examples; schema validation and independent source-slice checks passed. Thus row-level evidence is retained, while a claim of exact per-warning causal provenance would exceed the implementation. Adding that evidence is an optional future interface improvement, not a new current schema requirement.

**Masking/FP/FN:** explained entities are reconsidered against each direction's opcode partition; a formatting pair may qualify for masking in one partition and not the other, so union can amplify conservative false positives. Duplicate codes are bounded to two, but false-positive frequency is not bounded by that fact. H7-N1 is an observed formatting false positive. H7-B1/B2 show that two identically silent directions remain wrong. Upstream `pair_entities` directionality F-20 is not repaired: the wrapper swaps the already chosen deltas rather than independently re-pairing entities.

**Cap:** above 200000, the wrapper returns the forward result without a special symmetry-skipped warning. This is an explicit S7 exception, not an undisclosed proof of global symmetry. The 5000 fuzz cases are small and do not establish coverage around that cap. Independent boundary measurements below exercise both branches.

## 8. Resource scaling and algorithmic limits

Definitions: N = total characters processed, T = guard tokens (T_old/T_new denote whitespace diff tokens where used below), E = entity endpoints/deltas examined, K = opcodes, M = masking intervals including bounded spelled-money spans. For valid ordered disjoint opcodes:

- `_opcode_lookup` visits each changed character at most once per side plus full prefix/suffix passes: O(N+K).
- Entity intervals use event increments/decrements and a prefix sum, not one pass per entity span: O(N+E+M); overlap increases depth, not the asymptotic scan cost.
- Token classification and adjacency checks have bounded local neighborhoods; the opcode cursor is monotone. Signature collection is O(N+T+K), apart from Unicode normalization's pathological combining-mark cost U.
- Thus the **raw guard**, with bounded normalization, is O(N+T+E+K+M) time and auxiliary space. M is O(E) here. Unordered/overlapping opcodes are outside this linear argument; the malformed suite proves only no exceptions on its samples.
- The wrapper adds candidate re-tokenization, body splitting, optional reverse `diff_words`, swapped-delta storage and a second guard run. Its time includes **D(T_old,T_new,N)**, the upstream diff cost. Reading the local Python `SequenceMatcher.get_matching_blocks` confirms repeated longest-match subproblems; a conservative loose bound is O(N + T_old*T_new*min(T_old,T_new)), cubic for balanced adversarial families. No linear bound for the full wrapper/pipeline follows from the raw guard bound.
- The per-row product cap limits the reverse branch's domain; it is not a wall-time bound or an N limit. `compact_alignment.py:104` charges forward diff work; the reverse at `change_guard.py:380` is not charged to `diff_total`. This adds cost not reflected by that counter. Existing request worker deadline/refusal paths remain; no timeout/worker-control bypass was found. F-16 and A-N7 remain explicitly scheduled M9 work, not newly demanded wholesale fixes.

The author's seven profiles were rerun exactly, 5k/10k/25k/50k/100k, three repeats each. They use constructed entity dictionaries and precomputed opcodes, timing **`unexplained_changes` only**, not extraction/pairing, reverse diff, HTTP or the full wrapper. They include dense/overlapping entities, many opcodes, repeated text and NFD/oversized-spelled input; the last does not mean a long adversarial combining run.

| Raw-guard profile | 5k median seconds | 100k median seconds | Character ratio | Time ratio |
|---|---:|---:|---:|---:|
| no_entities | 0.032414 | 0.491284 | 20.056 | 15.157 |
| sparse_entities | 0.021516 | 0.525107 | 20.056 | 24.405 |
| dense_entities | 0.030987 | 0.593269 | 20.056 | 19.146 |
| overlapping_entities | 0.024164 | 0.566154 | 20.056 | 23.43 |
| many_opcodes | 0.025426 | 0.652985 | 20.056 | 25.682 |
| long_repeated_sequences | 0.025443 | 0.607653 | 20.14 | 23.883 |
| pathological_nfd_and_oversized_spelled | 0.020413 | 0.513992 | 20.15 | 25.18 |

Maximum fixture counts: 3570 deltas, 5355 opcodes. These experiments support approximate linear raw-guard scaling for these shapes, with normal measurement noise, not a mathematical worst-case proof or a production per-node entity-cap claim.

Independent repeated-token experiment: old = `'73 ' + 'a b '*n`, new = `'73 ' + 'a c '*n`. An unchanged numeric candidate triggers a reverse diff even though all edits are ordinary letters:

| n | Token product | Forward diff seconds | Added symmetric-stage seconds | Reverse calls |
|---:|---:|---:|---:|---:|
| 50 | 10201 | 0.009888 | 0.012751 | 1 |
| 100 | 40401 | 0.063057 | 0.077034 | 1 |
| 150 | 90601 | 0.205160 | 0.225777 | 1 |
| 200 | 160801 | 0.514585 | 0.525565 | 1 |
| 223 | 199809 | 0.712677 | 0.736346 | 1 |
| 224 | 201601 | 0.721716 | 0.010407 | 0 |

At n=223, reverse diff itself took 0.716593s. This empirically exposes nearly doubled repeated-token diff cost and the abrupt cap branch. It does not prove the asymptotic bound. A separate raw-guard tracemalloc probe with N=150000, E=M=8000 duplicate/overlapping endpoints and K=1 returned both warnings, peak traced allocation 12.106 MiB, 3.710s **with tracing enabled**; this is not RSS or an uninstrumented latency claim.

Future M9 work should account for reverse diff/budgets, exercise the cap and preserve already emitted warnings under bounded diff fallback. The current acceptance blockers remain the concrete safety defects B1–B3, not an instruction to implement all M9 performance work now.

## 9. Executed verification

Runtime: existing project virtualenv, Python 3.14; Node/npm and copied installed frontend dependencies. No dependency install/upgrade. Before the full backend run, observed free physical memory was 11.28 GB. Heavy suites ran sequentially, with no repo-local pytest temp/cache.

PowerShell setup used throughout Python test/probe work:

```powershell
$P = 'C:/Users/Admin/contract-diff/.venv/Scripts/python.exe'
$A = "$env:TEMP/codex-h3a7-independent"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTEST_DEBUG_TEMPROOT = "$env:TEMP\pytest-codex-h3a7"
```

| Status | Executed command/check | Exit/result | Timing |
|---|---|---|---|
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider tests/test_change_guard.py tests/test_safety_invariants.py tests/test_review_priority.py tests/test_number_safety.py` | 0; **913 passed** | 33.01s |
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider` | 0; **1365 passed** | 95.97s |
| VERIFIED | `& $P -m pytest -q -p no:cacheprovider tests/test_safety_invariants.py` | 0; **18 passed** | 1.21s |
| VERIFIED | `& $P .orchestration/repro/eval_h3a7_corpus.py --output "$A/corpus.json"` | 0; **68 cases**, 14 subcategories, author's labels: 0 FN / 0 FP | ~1.36s command wall time |
| VERIFIED | `& $P .orchestration/repro/fuzz_change_guard.py --seed 20261201 --cases 5000 --output "$A/fuzz.json"` | 0; **5000 + 500**, 0 exceptions/nondeterminism, 0/5000 Mode A, 0/5000 symmetric Mode B, **72/3423 raw** | 34.496s script time |
| VERIFIED | Same fuzz command's metamorphic oracle | **600** mutations, 0 violations (negation deletion/digit mutation only) | Included above |
| VERIFIED | `& $P -m experiments.aedd.harness --repeat 3 --output "$A/harness.json"` | 0; **27/27 deterministic**, 26 ok + expected `ALIGNMENT_BUDGET_EXCEEDED`; current app hashes and all result hashes equal author's H3a7 artifact | ~8.15s command wall time; largest case median 0.668197s |
| VERIFIED | Phase A `experiments/check_phase_a_compat.py --snapshot` in fresh base/current processes, base extracted by `git archive --format=zip 4cb6259 app` into **external TEMP** | 0; **14/14** status/body SHA-256 matches | Not separately instrumented |
| VERIFIED | In TEMP frontend copy: `npm test`, `npm run typecheck`, `npm run lint -- src`, `npm run build` | All exit 0; **27 tests / 7 files**; TypeScript/lint/build pass | Vitest 8.66s; Vite 1.99s |
| VERIFIED | `& $P "$A/independent_dataset.py"` | 0 for integrity assertions; records the 48 FN/6 FP executions described above rather than concealing them | Dataset 4.666s |
| VERIFIED | Uvicorn `app.main:app --host 127.0.0.1 --port 8767`; HTTP text/PDF probes | Real worker/API 200 for positive controls, both blockers, incomplete semantic budget and empty/scanned PDF cases | Not a latency benchmark |
| VERIFIED | TEMP Vite `npm run dev -- --host 127.0.0.1 --port 5179 --strictPort`; `& $P "$A/browser_e2e.py"` | 0; real HTTP LOW warning path; replay of real API JSON for incomplete/page-warning/XSS/UNCHANGED/Unicode; six HTML downloads, PDFs generated | Final run ~10s command session |
| VERIFIED | `& $P "$A/empty_pdf_probe.py"` | 0 confirms **failure** B3 through actual PDF upload; HTML function retains warnings but button is absent | ~4.44s command wall time |
| VERIFIED | `git -C C:/Users/Admin/contract-diff diff 6dd3d8c -- output` | Empty diff | — |
| VERIFIED | Main-repo tracked worktree/index status | 0 modified tracked files; pre-existing untracked material is present | — |
| VERIFIED | Recompute all `output/contractdiff-pilot-v1/CHECKSUMS.sha256` entries | **176/176 match** | — |
| VERIFIED | `git diff --check`; pre/post source/test hash and HEAD checks | Exit 0; original 326 files unchanged, HEAD unchanged, no staged changes | — |

The compatibility helper's normal `compare()` creates a temporary directory under the repository. I did **not** run that write path; the two snapshot subprocesses used an external archive directory, `PYTHONPATH` set per snapshot, `cwd` set per snapshot, and `PYTHONDONTWRITEBYTECODE=1`.

Initial tooling failures were not product-test failures: system Python 3.12 lacked `pdfplumber` (collection exit 1); the project's existing virtualenv resolved it. An initial Unicode print used a Windows cp1252 stream; UTF-8 fixed the probe output. The TEMP browser probe initially had a route-handler argument error and an overly literal contiguous-PDF-text assertion; those probe defects were corrected and the final runs above completed. No official assertion was changed to obtain a pass.

### Author corpus and fuzz evidence limits

The rerun corpus JSON is byte-identical to the author's artifact (SHA-256 `02c66c54f9026971341469d401738eb91c9a5202de6ef01255a84f7ec3f1bc64`). All categories have zero errors **against those labels**:

| Author category | Cases | FN | FP |
|---|---:|---:|---:|
| real_negations | 5 | 0 | 0 |
| real_nominal_compounds_edited | 5 | 0 | 0 |
| real_nominal_compounds_unedited | 3 | 0 | 0 |
| ambiguous_contexts | 5 | 0 | 0 |
| negation_near_compounds | 5 | 0 | 0 |
| modal_verbs_and_scope | 7 | 0 | 0 |
| numeric_compounds | 6 | 0 | 0 |
| numbers_before_compounds | 5 | 0 | 0 |
| spelled_numbers | 5 | 0 | 0 |
| reordered_tokens | 4 | 0 | 0 |
| unicode_and_signs | 8 | 0 | 0 |
| entity_overlap | 5 | 0 | 0 |
| multiple_simultaneous | 2 | 0 | 0 |
| long_repeated_content | 3 | 0 | 0 |

The fuzzer independently reproduces all 72 stored raw asymmetry records and the same property counts: 63 one-sided silent, 9 both flagging with different code sets; computed breakdown 49 number tie-break, 14 token-reclassification, 4 negation-context, 5 mixed. There are 3423 delta-free pairs and 1577 with random entity deltas, 1736 NFD-containing and 519 astral-containing cases. Mode B's 5000-case wrapper test swaps **supplied** deltas; it does not test actual upstream entity pairing symmetry.

The root-cause labels are computed, not hardcoded. They are still heuristic: e.g. raw case 696 has a fresh substantially different clause but is tagged `token_reclassification_on_reorder` simply because classified counters differ. The stored records permit investigation; those category names are not independent causal proofs. Neither crash fuzzing nor the narrow 600-case oracle covers B1/B2's mutations.

### UI, security and export checks

VERIFIED in headless Chrome with isolated temporary browser state: LOW does not hide a true guard review flag; real unchanged cross-reference-risk row is visible/exported; UNASSESSED renders localized incomplete status; page warnings display and survive HTML/PDF; astral/NFD highlights use correct text; no page JavaScript errors in the successful flows. The empty-row exception is B3.

Contract-controlled `<img src=x onerror=alert(7)>` remains literal text in UI and escaped report HTML; no injected `img`/`script` element or alert executes. Quotes/apostrophes, unknown warning text and string page-number injection tests pass. `escapeHtml` covers all report interpolation contexts inspected; report CSP remains `default-src 'none'; style-src 'unsafe-inline'`. Existing intended download-confirm dialogs are not XSS alerts. Labels/review reasons are deduplicated consistently.

The actual exported HTML was printed by Chrome to PDF. Text extraction confirms the localized LOW-review warning, incomplete warning, page warning and literal XSS payload fragments. UI screenshot and rendered PDF pages for LOW and both incomplete pages were visually inspected; warning text is legible and retained. This verifies the HTML/print-PDF path, not a nonexistent separate server PDF exporter or all printer/viewport combinations.

NOT_VERIFIED / outside this gate: future M2–M9 implementations, exhaustive Vietnamese legal semantics, arbitrary PDF resource bombs, production deployment/security hardening, dependency advisory freshness, all browser/printer combinations, and universal worst-case performance. Existing F-16/A-N7/F-20 and unit/comparator/exception-word scope limits are not concealed as solved.

## 10. Independent evidence artifacts and reproducible base cases

All artifacts below are temporary supporting evidence, not additional official repo writes. They may be cleaned by the OS; the base cases, observations and minimal reproducer are preserved in this report.

Root: `C:/Users/Admin/AppData/Local/Temp/codex-h3a7-independent`.

| Evidence | SHA-256 |
|---|---|
| `baseline.json` | `a2576d7a55501704007d2e98679742640dc7558ae9e7734a44a9ed6433c678b5` |
| `browser.json` | `9e7c29dbbfa50310459b3ca9b4aeca6a08d65b341a4b554dfed71e62e5042d5c` |
| `browser_e2e.py` | `9de6d088bba6d0653cf4332b53146e825a3368e6217c0ed881ca381592387d61` |
| `corpus.json` | `02c66c54f9026971341469d401738eb91c9a5202de6ef01255a84f7ec3f1bc64` |
| `empty-pdf.json` | `ba3ffa6036b82d94d3da80362fa008e31bce49b3774294198b22b84f9355da5c` |
| `empty_pdf_probe.py` | `c3f358a6972429b383664e4a5fa0e6749279205c30ad13a18e37abaddcc9c88b` |
| `fuzz.json` | `50f6a2dcbeee43870da0a98c7db1d98c09edfa2e4793add31984ae3b42ad7431` |
| `harness.json` | `744551990c5e2ee48080d7f84cee1db5cd17c5624b643345028da5b29528b3f4` |
| `http.json` | `1ab4bb7e2ff93a319afa58d2ec8a96db5c74f70f3be9e862349a1eebd2308629` |
| `independent.json` | `2e7a93d7dad25a1681b2ec298a469bebea0a56007de106bfa44d08184ab136a8` |
| `independent_dataset.py` | `57c194e582f74f4051c03a6814364004dc6c4ebcfc139d4f95730cebbb3dfc4d` |
| `review-fingerprint.json` | `4cc052c38a34f4e494ba5c6abe0fe47a774c6c3d7388300267f8e5b396c7771e` |

Self-contained reproducer for the two silent business-change defects (run from the reviewed workspace using the existing virtualenv):

```python
from app.core.jobs import compare_structured_texts
from app.engines.change_guard import symmetric_unexplained_changes
from app.engines.text_diff import diff_words

template = 'Điều 1: Điều kiện lưu ký\n1. Các bên xác nhận {} theo quy trình nội bộ.'
pairs = [
    ('giao năm triệu tập hồ sơ', 'giao năm tập hồ sơ'),
    ('số dư (7 nghìn tỷ đồng)', 'số dư 7 nghìn tỷ đồng'),
]
for a, b in pairs:
    for old, new in ((a, b), (b, a)):
        codes = symmetric_unexplained_changes(old, 0, new, 0, diff_words(old, new), ())
        result = compare_structured_texts(template.format(old), template.format(new))
        row = next(r for r in result['alignments'] if r['node_type'] == 'CLAUSE')
        print(codes, row['category'], row['warnings'], row['needs_review'])
        # Observed in this reviewed version, not desired regression expectations:
        assert codes == [] and row['category'] == 'MODIFIED'
        assert row['warnings'] == [] and row['needs_review'] is False
```

For B3 the complete executable probe uses `runpy.run_path('tests/conftest.py')['build_pdf']([''])`, uploads its bytes to each file input and inspects the actual response/visible UI. No PDF fixture was modified.

The following table preserves all 60 independently selected base pairs. Apply the clause template in §6 and both directions under NFC/NFD/astral-NFD. `?` means assessed as a documented/unsupported boundary, not a scored release-contract expectation. Observed fields are identical in all six variants per base. Abbreviations: NUM=`UNEXPLAINED_NUMBER_CHANGE`, NEG=`UNEXPLAINED_NEGATION_CHANGE`, CRIT=`CRITICAL_PRIORITY_CHANGE`, DATE=`DATE_OR_DURATION_CHANGE`.

| # | Group | Old body | New body | Expected | Observed |
|---:|---|---|---|---|---|
| 1 | negation | `tổ lưu ký không tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 2 | negation | `tổ lưu ký chưa tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 3 | negation | `tổ lưu ký chẳng tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 4 | negation | `tổ lưu ký chả tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 5 | negation | `tổ lưu ký đừng tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 6 | negation | `tổ lưu ký chớ tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 7 | negation | `tổ lưu ký cấm tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 8 | negation | `tổ lưu ký miễn tiết lộ mã truy cập` | `tổ lưu ký tiết lộ mã truy cập` | review | review / MEDIUM / NEG |
| 9 | modal | `đại lý không được tất toán tài khoản` | `đại lý không phải tất toán tài khoản` | review | review / LOW / NEG |
| 10 | modal | `đại lý không có quyền tất toán tài khoản` | `đại lý không có nghĩa vụ tất toán tài khoản` | review | review / LOW / NEG |
| 11 | modal | `đại lý không cần tất toán tài khoản` | `đại lý không nên tất toán tài khoản` | review | review / MEDIUM / NEG |
| 12 | modal | `đại lý không thể tất toán tài khoản` | `đại lý không nên tất toán tài khoản` | review | review / MEDIUM / NEG |
| 13 | scope | `ngân quỹ không được chi trả khoản ký quỹ` | `ngân quỹ chỉ không được chi trả khoản ký quỹ` | review | review / MEDIUM / NEG |
| 14 | scope | `ngân quỹ không niêm yết khoản ký quỹ` | `ngân quỹ không chỉ công bố khoản ký quỹ` | review | review / MEDIUM / NEG |
| 15 | scope | `ngân quỹ không có quyền phát hành khoản ký quỹ` | `ngân quỹ không có quyền đơn phương phát hành khoản ký quỹ` | review | review / MEDIUM / NEG |
| 16 | scope | `ngân quỹ không ghi nợ khoản ký quỹ` | `ngân quỹ không bao giờ ghi nợ khoản ký quỹ` | review | review / MEDIUM / NEG |
| 17 | numbers | `hội đồng lưu 46 bản` | `hội đồng lưu 64 bản` | review | review / MEDIUM / NUM |
| 18 | numbers | `hội đồng lưu hai trăm nghìn bản` | `hội đồng lưu hai nghìn bản` | review | review / MEDIUM / NUM |
| 19 | numbers | `hội đồng lưu mười lăm bản` | `hội đồng lưu mười sáu bản` | review | review / MEDIUM / NUM |
| 20 | numbers | `hội đồng lưu ba triệu bản` | `hội đồng lưu bảy triệu bản` | review | review / MEDIUM / NUM |
| 21 | numbers | `hội đồng lưu một bản` | `hội đồng lưu năm bản` | review | review / MEDIUM / NUM |
| 22 | compound_magnitude | `nhà xuất bản bàn giao năm triệu tập sách` | `nhà xuất bản bàn giao năm tập sách` | review | quiet / MEDIUM / [] |
| 23 | compound_magnitude | `nhà xuất bản bàn giao một triệu tập sách` | `nhà xuất bản bàn giao một tập sách` | review | quiet / MEDIUM / [] |
| 24 | compound_magnitude | `nhà xuất bản bàn giao một nghìn tư bản sách` | `nhà xuất bản bàn giao một nghìn bản sách` | review | quiet / MEDIUM / [] |
| 25 | compound_magnitude | `nhà xuất bản bàn giao một trăm tư bản sách` | `nhà xuất bản bàn giao một trăm bản sách` | review | quiet / MEDIUM / [] |
| 26 | compound_magnitude | `nhà xuất bản bàn giao hai triệu tập sách` | `nhà xuất bản bàn giao hai tập sách` | review | review / MEDIUM / NUM |
| 27 | compound_magnitude | `nhà xuất bản bàn giao 7 triệu tập sách` | `nhà xuất bản bàn giao 7 tập sách` | review | review / MEDIUM / NUM |
| 28 | accounting | `chênh lệch đối soát là (73,5%)` | `chênh lệch đối soát là 73,5%` | review | review / MEDIUM / NUM |
| 29 | accounting | `chênh lệch đối soát là (73.000)` | `chênh lệch đối soát là 73.000` | review | review / MEDIUM / NUM |
| 30 | accounting | `chênh lệch đối soát là (73 000)` | `chênh lệch đối soát là 73 000` | review | quiet / MEDIUM / [] |
| 31 | accounting | `chênh lệch đối soát là (73\u00a0000)` | `chênh lệch đối soát là 73\u00a0000` | review | quiet / MEDIUM / [] |
| 32 | accounting | `chênh lệch đối soát là (7 nghìn tỷ đồng)` | `chênh lệch đối soát là 7 nghìn tỷ đồng` | review | quiet / MEDIUM / [] |
| 33 | accounting | `chênh lệch đối soát là (7 triệu đô la)` | `chênh lệch đối soát là 7 triệu đô la` | review | quiet / MEDIUM / [] |
| 34 | accounting | `chênh lệch đối soát là (7 triệu đồng)` | `chênh lệch đối soát là 7 triệu đồng` | review | review / MEDIUM / NUM |
| 35 | signs | `hệ số quy đổi -73 điểm` | `hệ số quy đổi +73 điểm` | review | review / MEDIUM / NUM |
| 36 | signs | `hệ số quy đổi −73 điểm` | `hệ số quy đổi 73 điểm` | review | review / MEDIUM / NUM |
| 37 | signs | `hệ số quy đổi –73 điểm` | `hệ số quy đổi 73 điểm` | review | review / MEDIUM / NUM |
| 38 | signs | `hệ số quy đổi ±73 điểm` | `hệ số quy đổi 73 điểm` | review | review / MEDIUM / NUM |
| 39 | signs | `hệ số quy đổi −\u00a073 điểm` | `hệ số quy đổi +\u00a073 điểm` | review | review / MEDIUM / NUM |
| 40 | signs | `hệ số quy đổi -½ điểm` | `hệ số quy đổi +½ điểm` | review | review / MEDIUM / NUM |
| 41 | signs | `hệ số quy đổi ~-73 điểm` | `hệ số quy đổi ~+73 điểm` | review | review / MEDIUM / NUM |
| 42 | signs | `hệ số quy đổi \|-73\| điểm` | `hệ số quy đổi \|+73\| điểm` | review | review / MEDIUM / NUM |
| 43 | benign_controls | `quy trình ghi nhận kho trung tâm` | `quy trình ghi nhận kho chi nhánh` | quiet | quiet / MEDIUM / [] |
| 44 | benign_controls | `quy trình ghi nhận dịch vụ tư vấn` | `quy trình ghi nhận dịch vụ quản trị` | quiet | quiet / MEDIUM / [] |
| 45 | benign_controls | `quy trình ghi nhận kế hoạch đầu tư` | `quy trình ghi nhận kế hoạch xây dựng` | quiet | quiet / MEDIUM / [] |
| 46 | benign_controls | `quy trình ghi nhận chín chắn` | `quy trình ghi nhận cẩn trọng` | quiet | quiet / MEDIUM / [] |
| 47 | benign_controls | `quy trình ghi nhận một tỷ lệ nhỏ` | `quy trình ghi nhận một phần nhỏ` | quiet | quiet / MEDIUM / [] |
| 48 | benign_controls | `quy trình ghi nhận giữ một phiếu thu` | `quy trình ghi nhận giữ phiếu thu` | quiet | quiet / MEDIUM / [] |
| 49 | benign_controls | `quy trình ghi nhận không nộp trực tiếp` | `quy trình ghi nhận không gửi trực tiếp` | quiet | quiet / MEDIUM / [] |
| 50 | benign_controls | `quy trình ghi nhận từ 7 - 15 kiện` | `quy trình ghi nhận từ 7 – 15 kiện` | quiet | quiet / MEDIUM / [] |
| 51 | benign_controls | `quy trình ghi nhận 73.000.000 đồng` | `quy trình ghi nhận 73.000.000 VND` | quiet | quiet / LOW / [] |
| 52 | accounting_alias | `số dư là (7 triệu đồng)` | `số dư là (7 triệu VND)` | quiet | review / LOW / NUM |
| 53 | h6_6 | `bộ phận lưu năm phiếu thu` | `bộ phận lưu phiếu thu` | quiet | quiet / MEDIUM / [] |
| 54 | out_of_scope | `ngoại trừ hàng lưu kho` | `bao gồm hàng lưu kho` | ? | quiet / MEDIUM / [] |
| 55 | out_of_scope | `ba tuần` | `ba tháng` | ? | quiet / MEDIUM / [] |
| 56 | out_of_scope | `>73 tấn` | `<73 tấn` | ? | quiet / MEDIUM / [] |
| 57 | out_of_scope | `bên chuyển không nhận phí` | `bên nhận không chuyển phí` | ? | review / MEDIUM / NEG |
| 58 | unsupported | `công ty -\u200b73 điểm` | `công ty +\u200b73 điểm` | ? | quiet / MEDIUM / [] |
| 59 | unsupported | `công ty -\ufeff73 điểm` | `công ty +\ufeff73 điểm` | ? | quiet / MEDIUM / [] |
| 60 | unsupported | `công ty đếch ghi nợ` | `công ty ghi nợ` | ? | quiet / MEDIUM / [] |

## 11. Gate disposition and write-boundary verification

Fix **H7-B1, H7-B2 and H7-B3** with the specified regressions, then rerun the gate. The six DEC-SAFE expectation changes stay; `30 → 90 ngày` stays HIGH + needs_review=true; guard priority/signal non-interference stays. H7-N1 is non-blocking. H6-6/H6-7 and the explicit future-milestone limits are not being converted into new mandatory work.

The green official tests, author corpus, symmetric fuzz and deterministic harness are reproducible. They are insufficient for acceptance because independent counterexamples violate the current release contract. No production/test fix was attempted by this auditor.

Final integrity check: all 326 baseline file hashes unchanged; reviewed HEAD unchanged; index unchanged/empty diff; frontend TEMP copy source/config is byte-identical; frozen pilot 176 checksums valid and main-repo tracked worktree/index clean. The sole audit-authored repository addition is this report. The concurrent REV3 report is separately identified above. Final post-write check is recorded by the audit tool transcript.

AEDD-DONE
