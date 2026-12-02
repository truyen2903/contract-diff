# Independent Gate 6 Code Review Package — Staged Milestones `M3`–`M9` (`aedd/staging-m3-m9`)

- **Status:** `READY_FOR_INDEPENDENT_GATE6_REVIEW` (staged sequentially in canonical DAG order in isolated worktree `C:\Users\Admin\contract-diff-staging` under User Directive §8 Non-Blocking Task Scheduler & `DEC-STAGING-NONBLOCKING-20261202`; **ZERO** unapproved code integrated into `aedd/integration` or demo `phase-a-hardening`).
- **Date:** `2026-12-02`
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF`
- **Prerequisite Dependency Gate:** `SEC-F15.2-B` and `M2` (`P2.a`) remain independently frozen in `C:\Users\Admin\contract-diff-aedd` (`aedd/sec-f15-2b`) and `C:\Users\Admin\contract-diff-m2` (`aedd/m2-p2a`) under `prompts/CODEX-SEC15B-M2-REVIEW-PACKAGE.md` → `reviews/SEC15B-M2-R-codex.md`. Nothing from `aedd/staging-m3-m9` may be merged onto `aedd/integration` until BOTH `SEC-F15.2-B`/`M2` AND each corresponding `M3`–`M9` milestone pass independent Gate 6 review.

---

## 0. Scope, Reviewer Independence & Strict Write Boundary
- **Reviewer:** OpenAI Codex and/or Claude Code (strictly independent of Antigravity, who implemented `M3`–`M9` on `aedd/staging-m3-m9`).
- **Isolated Worktree Under Review:** `C:\Users\Admin\contract-diff-staging`, branch `aedd/staging-m3-m9`, `HEAD = b7e892d4e58c0b4e862a264282e432785eed79db` (sparse checkout excluding `/output/`).
- **Verified Clean Integrated Base:** `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553` (`H3a8 + SEC-F15.2-A`, Gate 6 APPROVED).
- **Authoritative Locked Specifications (`13/13 DESIGN_APPROVED_AND_LOCKED`, `specs/snapshots/rev6/MANIFEST.json` — 14/14 verified byte-identical):**
  - `SHARED-DATA-MODEL.md` (`7e3308682434`, Rev 4 + `DEC-M2-LABEL-SPAN-20261201`)
  - `M3-alignment-correctness-spec.md` (`8308f7398724`, Rev 5 + `N5-1` + `DEC-M3-F19-SUPERMODULAR-20261202`)
  - `M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`, Rev 4 + `N4-4`)
  - `M5-Phase3-router-spec.md` (`43bd509c3bbd`, Rev 4 + `N4-5` + `DEC-M5-SENTENCE-FALLBACK-20261202`)
  - `M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`, Rev 3)
  - `M7-Phase5-relationship-recovery-spec.md` (`cc72d4ecb1ff`, Rev 5 + **mandatory `I-M7-1`** + `N5-2`/`N5-3`)
  - `M8-Phase6-table-diff-spec.md` (`0b4b4576a13b`, Rev 6 + **mandatory `I-M8-1` Parts 1 & 2** + `N5-4`/`N6-1..6`)
  - `M9-Phase7-hardening-spec.md` (`e7f55118386e`, Rev 3 + `N4-1`/`N4-9`)
- **STRICT WRITE BOUNDARY:** Do **NOT** edit any source file, test file, spec, git index, or commit. Write **ONLY**:
  `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M3-M9-STAGING-R-independent.md`
  Never touch `C:\Users\Admin\contract-diff`, `C:\Users\Admin\contract-diff-aedd` source files, `C:\Users\Admin\contract-diff-m2`, or frozen pilot `output/`.

---

## 1. Exact Commit DAG & Per-Milestone Staging Identity (`aedd/staging-m3-m9`)

| Order | Milestone | Full Commit SHA | Files | Status | Local Verification Evidence |
|---|---|---|---|---|---|
| Base A | `SEC-F15.2-B` snapshot | `29003ccc7023d2d8b4a641f7154fca75d6759138` | 8 | Unapproved snapshot (see `CODEX-SEC15B-M2-REVIEW-PACKAGE.md`) | `1,510/1,510` pytest, `runs/sec-f15-2b-calibration.json` |
| Base B | `M2` (`P2.a`) snapshot | `7dfa69dd1219f91751cc0287dcc60bda4eafdcf0` | 22 | Unapproved snapshot (see `CODEX-SEC15B-M2-REVIEW-PACKAGE.md`) | `1,520/1,520` pytest, `36/36` Vitest, `runs/after-m2-verify.json` |
| 1 | **`M3`** (`M3-ALIGN`) | `f1df8bb4df7b5c782247ca95b816c79e50de88dc` | 10 | `STAGED_PENDING_GATE6_REVIEW` | `1,549/1,549` pytest, `14/14` compat, `runs/after-m3-staging-verify.json` |
| 2 | **`M4`** (`P1`) | `416a3336b8f817ac7346573cdcac58425990e678` | 10 | `STAGED_PENDING_GATE6_REVIEW` | `1,556/1,556` pytest, `14/14` compat, `runs/after-m4-staging-verify.json` |
| 3 | **`M5`** (`P3-ROUTER`) | `7779a822d3f4a88ec4479fab2ca5d3898ec2b223` | 5 | `STAGED_PENDING_GATE6_REVIEW` | `1,562/1,562` pytest, `14/14` compat, `runs/after-m5-staging-verify.json` |
| 4 | **`M6`** (`P4-PRUNING`) | `4dbd6c94efd0a2ac18f0f90496a2ddc7af79e87c` | 6 | `STAGED_PENDING_GATE6_REVIEW` | `1,570/1,570` pytest, `14/14` compat, `27/27 ok` (`dev_over_budget` `0.536s`, `230/230`), `runs/after-m6-staging-verify.json` |
| 5 | **`M7`** (`P5-RECOVERY`) | `4cb7ae5eadf418d13feec7433855ac8acf020491` | 7 | `STAGED_PENDING_GATE6_REVIEW` | `1,584/1,584` pytest, `14/14` compat, `27/27 ok`, `runs/after-m7-staging-verify.json` |
| 6 | **`M8`** (`P6-TABLES`) | `7ded9f629a366952e4bae1858dbedfc575e5e68b` | 13 | `STAGED_PENDING_GATE6_REVIEW` | `1,592/1,592` pytest, `37/37` Vitest + `tsc`/`oxlint`/`vite`, `14/14` compat, `runs/after-m8-staging-verify.json` |
| 7 | **`M9`** (`P7-HARDENING`) | `b7e892d4e58c0b4e862a264282e432785eed79db` | 26 | `STAGED_PENDING_GATE6_REVIEW` | **`1,602/1,602` pytest (`176.81s`)**, **`40/40` Vitest + `tsc`/`oxlint`/`vite`**, `14/14` compat, `27/27 ok & det`, `runs/after-m9-staging-verify.json`, `runs/m9-hardening-benchmarks.json`, `runs/security-audit-m9-staging.json` |

---

## 2. Exact Artifact Identity — All 51 Cumulative `M3`–`M9` Files at `b7e892d` (`git diff --name-only 7dfa69d..HEAD`)

| File | SHA-256 at `b7e892d` |
|---|---|
| `README.md` | `1bae79423b65d0e5a573c2121b1f46b71fc1991fe08dc29562460aaebd220c14` |
| `app/api/routes/comparisons.py` | `be1c5036685ccdbaf897ef777276cb141b2b2fd6bf18fc21963b5b3c9015364f` |
| `app/api/routes/documents.py` | `50b0cbd20c29acd32e877138d03ee9aa8a3538f172be7343e28b58ad77348f6e` |
| `app/api/routes/structured.py` | `9c43c64a793811b03572c1af1945c9e563732fc07e7a130077a2732b1eb58df7` |
| `app/core/config.py` | `e5c55bca2624a84631c10d49ff0e1a1c716472d430cc18b51d5c0ba6816585d8` |
| `app/core/jobs.py` | `dc5398871ce90998a3d24ce938e26033e5ef0f2129841f5eeffe0991f27522a6` |
| `app/core/worker.py` | `d814ed8924423869ba53c9cdcbd9d2273fff2eadd99aa252e2e9f4a2e70bdae1` |
| `app/engines/alignment_budget.py` | `0586047c52316473c46acd7b8c5d74b01e7d341c35f36a53a91a0db9e154b4d8` |
| `app/engines/assignment.py` | `536d65a2f5e3981757bc38675548fe137adbb8183424036b1671bbb93784e7d9` |
| `app/engines/change_guard.py` | `362af53f352290d34d0b62bf668b812ff87fd14c756bb941539fb057fa4d0478` |
| `app/engines/clause_aligner.py` | `2ae9743e5b6c43c47fc3253ab8940761e7d31958a6282af63236e0400a8b1d6d` |
| `app/engines/compact_alignment.py` | `30e65137bbb239a90f3e43415b34ca944fae7e4789ad1b104a75b51984349cd0` |
| `app/engines/diff_router.py` | `8d4bb96f6def1ce10497cd083b7486277406f50e72eb946b247e3502bf450a79` |
| `app/engines/entity_delta.py` | `cf2b92f60e8e16ac9a0380bf19cd19bef63068ba23e5092512b03d768a1c5956` |
| `app/engines/entity_extractor.py` | `6783271d45000f78a4a941cf999d19de468d053bdbc2dd1146e0a2c45c534dc9` |
| `app/engines/relationship_recovery.py` | `552458440a883ab14fee6a2222e916057b63247bb215e0ae4f12d2d03272766d` |
| `app/engines/review_priority.py` | `faafc411ea2ae3815239c6efb827f2e2b2af5a7d87302ea1cac0f137e4d87142` |
| `app/engines/similarity.py` | `57cee350235ca7ac00a0a3258a635d7bddb6e985484482563f32e7d2e932f02d` |
| `app/engines/table_diff.py` | `ed34a5554d96276b448aceaa0580dd9319b0c90ec1a634dac36c3693e354aea2` |
| `app/engines/text_diff.py` | `c701697b2744bee32a48c3c44d9301c47c9b5068074329456a84028b9d784455` |
| `app/extractors/layout_cleaner.py` | `2a54ecb2f447d82b080f1a92b67f27fea3b29b6ae6a2589b0357f6ba618fd40b` |
| `app/extractors/pdf_extractor.py` | `6dab257976d24a999d860d78354f41201b3a22085db4301f94c2e12fc6cde576` |
| `app/main.py` | `bb7d7799d6e26dfb526331da5299409f7f37bcc5a6045fcc9eb65c757eebe2de` |
| `app/parsers/contract_parser.py` | `78d2c5a065a1be0d10347a3e53b7d4350c557fef9a0defa837561da8b4d07de5` |
| `app/parsers/sentence_splitter.py` | `b2ba01a10ab20c25c9b4c679de58979e6d7e77a99cd668bd7ecbeab1aafb3641` |
| `app/schemas/alignment.py` | `075f24f661f204abe5dd6fa0e53baf5952305a09563dfd6b59bd1a39b749e9f6` |
| `app/schemas/comparison.py` | `db450b1be67675bc4f7db1e69da23e9bed5f5e8145afa4e4b2274d5f7d32e7f1` |
| `app/schemas/structure.py` | `914b3ddab362e266697e0cc452f2ce705a762d58d289d04757af9c397d2b4c5f` |
| `app/services/comparison_service.py` | `cc5a4b3f4ad6866a07ead863655a9eff8e7711aace68bfaa74e16d4d344df58e` |
| `app/services/document_service.py` | `a40b6c219a90daa7cfbea023f62aa491649697afc3c629e6e2782067a27c53a2` |
| `app/services/structured_comparison_service.py` | `01f4f83e957b4da91fd7814585f9d3e91a091db3d74aab55dc1ecbfaf6e58465` |
| `experiments/reference_labels.py` | `c57a762f0a5d070884e3dbda0837cf0ac2dc9e40a0e3ecb083d42b2bb2c4df43` |
| `frontend/src/components/DiffPane.tsx` | `a026784c6b2d47816bcd06579721ab811467726a27feafc646ba053cd7573342` |
| `frontend/src/components/StructuralTree.test.tsx` | `c4665b3b28115a23badd0fac19284f89ee6d37d155ebe6d7df2b79600e9ce596` |
| `frontend/src/components/StructuralTree.tsx` | `6521ca3772c46a487ca9787a506265b1528b564dfed395b2d2d7ae5201983730` |
| `frontend/src/report.test.ts` | `24120cd926c2e9bfb183d60bc7cf2eb9149406bf560f1366a38540a12bf0a10b` |
| `frontend/src/report.ts` | `d4e07eeed6dffc1c2e2f3709fab3ad0d83a7157ae80ff56df2862f8af78d20f2` |
| `frontend/src/semanticStage.ts` | `b1bc9f0dd021110ab15175940d6b997743b97cbeac84a1a550514354bf85ee87` |
| `frontend/src/types.ts` | `39a1ca7f10d1920dcff68100d9c2486af7705f36b07b7aa76fb5da4ec7a1708b` |
| `tests/test_alignment_correctness.py` | `53b22fad5a7e73bac9c42fb3baa40e0ddff596e48f1af9b98aa26826943689f7` |
| `tests/test_clause_aligner.py` | `406b4f6fc1fc9c0b990ca4684ec7268e07aa70d7d6307626cf1174effac3c52b` |
| `tests/test_diff_router.py` | `69ffc7b52cfdc105469f04639da9427a0ce4e53162d5b1aed27679436d2ce138` |
| `tests/test_process_isolation.py` | `2bb51181006500ec73315954f6ed9a074636757ce9066321bdd014e20ec2e7c6` |
| `tests/test_production_hardening.py` | `9887664a3fca4bcf0245368abfd5fff984b6f605aed7b046b8c29e9316657306` |
| `tests/test_pruning_differential.py` | `0d141c3312411ea7a414ecb88fd526179efda02820be0e94f02b862fbfac9e23` |
| `tests/test_relationship_recovery.py` | `a269676822c54d5d5bb9b160c185eae42f9662f490503dc415786610b5130d67` |
| `tests/test_safety_invariants.py` | `4c5a101c1f8f81adee85f5e9c1f6f6561225ba7a2b8fc187172294cd6f2cf28d` |
| `tests/test_structured_jobs.py` | `db1120786d21984e255607e4c2979a6471a95f5ed78dd8e4400f69db75552f6a` |
| `tests/test_table_diff.py` | `6003018cb6cb3578b637f606fcca1c22714baf29a421b735c750cbdcec5255b2` |
| `tests/test_text_diff.py` | `8558da03d0feb7c5a17fbe2a0be50f2af754c18cba2d14e965595a3885e76d71` |
| `tests/test_unified_document.py` | `80d0d6d72e3eaabbb0e500b2da19962fda5a25e5d1671cbe9218ca8b30bf851a` |

---

## 3. Transparently Disclosed Decisions & Legacy Test Updates for Independent Audit

1. **`DEC-M3-F19-SUPERMODULAR-20261202` (`M3`):** On `audit_p02.py` 3-clause shifted duplicates (`lex = 0.67615 >= tau_orphan`), `max(lex, s_local)` is convex in `position_similarity` and caused a false crossed match (`1.39548 > 1.35230`). `MatchingLevel.recover()` uses position-free `score_orphan` when `lex >= tau_orphan`, and concave `min(s_local, tau_orphan)` when `lex < tau_orphan` and the §1.2 gate passes (Karamata-supermodular proof; `0/370` shifted crossings, `0/636+` float-tie crossings, `audit_p02 F-02` preserved).
2. **`DEC-M5-SENTENCE-FALLBACK-20261202` (`M5`):** `diff_router.detect_paragraph_moves()` uses M4's `paragraph_boundaries` primarily, falling back ONLY to M4's wrap-invariant `segment_sentences()` (treating single `\n` as whitespace, never physical wraps) when `paragraph_boundaries` is empty on clause-free nodes (`>= 2` sentences of `>= 20` chars) so single-newline `dev_moved_paragraph` emits exact `PARAGRAPH_MOVE` (`(25,56) -> (118,149)`) while preserving strict wrap invariance (`0` false moves on re-wrapped paragraphs).
3. **Explicit Legacy Test Updates Directly Mandated by Locked Specs (ZERO test weakening):**
   - `M3` (`DEC-F02-20261201`): Updated the 2 explicitly authorized tests in `tests/test_clause_aligner.py` (`test_weak_local_edge_is_not_resurrected_below_orphan_threshold`, `test_orphan_component_overflow_and_local_fallback`).
   - `M9` (`M9-Phase7-hardening-spec.md` Locked Rev 3 `e7f55118386e`):
     - `tests/test_text_diff.py::test_unicode_normalization_forms_are_different_tokens` — pre-M9 test locking non-NFC diff behavior updated for locked `F-09` (`diff_words("Điều 1", "Điều 1") == []` + raw span preservation when content differs).
     - `tests/test_structured_jobs.py::test_local_diff_limit_precedes_matcher` — preserved `max_diff_total=1` budget rejection; updated the `MAX_DIFF_PAIR_WORK=1` assertion per locked `M9-2` (*"Remove the pre-diff `product > config.MAX_DIFF_PAIR_WORK` rejection"*).
     - `tests/test_process_isolation.py::test_pathological_text_diff_times_out` — pre-M9 test relied on `F-16` cubic hang on `"a x " * 120_000`; now asserts BOTH that `PATHOLOGICAL_OLD/NEW` completes bounded HTTP 200 with `diff_approximated=True` AND that real worker stalls on `/api/v1/comparisons/text` (`stalled_startup(TIMEOUT + 1)`) still enforce HTTP 504 `PROCESSING_TIMEOUT`.

---

## 4. Independent Audit Checklist Per Milestone

1. **`M3` (`f1df8bb`):** Single-pass `alpha_rec=0.25` unified recovery, boilerplate-stripped distinctive IDF, Karamata-supermodular F-19 quantized `L2^2` (`0/370` & `0/194,040`), S8 severity floor (`N5-1` repeated-wording filler test), `F-22`, `F-03A/C`, `F-08` (`TP.`/`Q.`), `F-10` (`"bên phải"` guard).
2. **`M4` (`416a333`):** `P1-NOSPACE` (`dev_heading_no_space` & `dev_numeric_non_headings` `2/2`), 4-rule heading precedence + `has_inline_body`, NBSP/BOM `heading_span`, `line_index`-gap `paragraph_boundaries` (resolving `H6-7`), wrap-invariant `sentence_splitter.py`, span-only capped `table_grids` (`MAX_PARSE_TABLE_CELLS=4000`), `N4-4` word x-coords for `PDF_GEOMETRY`, M2 frozen `b3-v2` compat.
3. **`M5` (`7779a82`):** 5-class route taxonomy (`EXACT_FAST_PATH`, `CERTIFIED_SHORTCUT`, `FULL_STRUCTURED`, `HEURISTIC_ROUTE`, `BUDGET_LIMITED`), `N4-5`, `processing_status` strictly `COMPLETE|PARTIAL`, wrap-invariant `PARAGRAPH_MOVE` (`dev_moved_paragraph` exact `(25,56) -> (118,149)`).
4. **`M6` (`4dbd6c9`):** ZERO raised existing limits (`MAX_INDEX_POSTINGS = 2_000_000` new), single-pass subtree vectorization (`500`-part exact Counter match), Equal-Key Hash Join + E1–E5 exact pruning + lazy `recover()` (`100%` bit-exact 3-way differential parity across 200 random + 26 dev cases), exact Fenwick LIS (`20,000` perms), `F-21A` under `MAX_SCORE_WORK`, `dev_over_budget` `status=ok` (`pairs=4003`, `CONTENT 230/230`, `~0.54–0.65s`).
5. **`M7` (`4cb7ae5`):** **Mandatory `I-M7-1`** (member rows preserve full `entity_deltas`/`review_priority`/`warnings` unless ALL §3 step 5 conditions hold; moved money sentence + exception-edited part 1 keeps BOTH member rows `CRITICAL`), unified Stage 3 IDF, explicit `s_nbr=0.0`, residue conflict `< 0.25`, closed sentence-punct `{.,;:}` (`N5-2`), unchanged `pairing_status` enum (`N5-3`), `dev_split`/`dev_merge` exact `ONE_TO_MANY_SPLIT`/`MANY_TO_ONE_MERGE` + `label_change`, all 8 `SDM-1` invariants.
6. **`M8` (`7ded9f6`):** **Mandatory `I-M8-1` Part 1** (whole-line safety floor on every matched line with `old_line != new_line` regardless of `TableRowDiff.status` → Case E deleted `Tiền tệ` column stays `CRITICAL`), **Mandatory `I-M8-1` Part 2** (catch 64-entity / 256-candidate `AlignmentResultTooLargeError` inside `table_diff` as `INCOMPLETE_BUDGET` + unconditional `CRITICAL` floor while unrelated `30 -> 90 ngày` stays `COMPLETE HIGH`), conservative `REFUSED_IRREGULAR` exclusion guard, ordinal+value key exclusion (`M8-2`), `dev_table_reorder` exact `TABLE_ROW_MOVE` `(48,66)->(87,105)`, `N6-1..6`, `R4-M8-3` whitespace-safe per-row `diff_words` projection, XSS/CSP-safe frontend `table_diffs` rendering.
7. **`M9` (`b7e892d`):** `F-16` fallback-safe diff (`M9-1` forced coarse fallback on swapped negation enforces `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + **`review_priority >= HIGH` (`N4-1`/S8)** + `processing_status="PARTIAL"`; benign short fast-path preserves `SequenceMatcher` phrase deletions; `3k` structured & `20k` Phase A `0%` approx; `200..1400` alternating tokens `0.011s..0.309s`), complete `F-20` exact integer Hungarian with symmetric-key tie-breaker (`1,000/1,000` reversal symmetry + long-prefix non-crossing), `F-09` raw-span NFC, `F-17` owner-marker temp sweep refusing junctions/symlinks, `A-N7` combining-mark cap (`16`, `40k` marks HTTP 422 `<0.5s`), `F-18` `safe_filename` (`N4-9`) on all 3 upload routes, `F-23.3` single parent-side validation, `F-13` `StructuralTree` parent map, `MAX_B3_HTML_BYTES = 4 MiB` + deferred `URL.revokeObjectURL`, `M9-4` valid PDF under Windows Job Object cap, `14/14` exact Phase A compat, `README.md` support matrix.

---

## 5. Required Output Format (`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\M3-M9-STAGING-R-independent.md`)

- Audit each milestone (`M3` through `M9`) independently so an issue in a later milestone does not block approval of earlier milestones.
- Emit seven explicit per-milestone verdict lines:
  - `VERDICT_M3: APPROVED` or `VERDICT_M3: CHANGES_REQUIRED`
  - `VERDICT_M4: APPROVED` or `VERDICT_M4: CHANGES_REQUIRED`
  - `VERDICT_M5: APPROVED` or `VERDICT_M5: CHANGES_REQUIRED`
  - `VERDICT_M6: APPROVED` or `VERDICT_M6: CHANGES_REQUIRED`
  - `VERDICT_M7: APPROVED` or `VERDICT_M7: CHANGES_REQUIRED`
  - `VERDICT_M8: APPROVED` or `VERDICT_M8: CHANGES_REQUIRED`
  - `VERDICT_M9: APPROVED` or `VERDICT_M9: CHANGES_REQUIRED`
- Bind verdicts to the commit SHAs & SHA-256 hashes verified above, list any blocking/non-blocking findings with `file:line` and concrete reproduction, and end with exact sentinel line:
  `AEDD-DONE`
