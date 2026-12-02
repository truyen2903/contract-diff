# Independent Final Gate 6 Review — AEDD Staged Milestones M3–M9 (`aedd/staging-m3-m9` @ `b7e892d`)

VERDICT_M3: APPROVED
VERDICT_M4: CHANGES_REQUIRED
VERDICT_M5: APPROVED
VERDICT_M6: APPROVED
VERDICT_M7: APPROVED
VERDICT_M8: APPROVED
VERDICT_M9: CHANGES_REQUIRED
VERDICT_CROSS_MILESTONE_INTEGRATION: CHANGES_REQUIRED

Review date: 2026-12-02. Reviewer: Claude Code (Anthropic), strictly independent of Antigravity (implementer).
Package: `prompts/CODEX-CLAUDE-M3-M9-STAGING-REVIEW-PACKAGE.md`. Worktree: `C:\Users\Admin\contract-diff-staging`, HEAD `b7e892d4e58c0b4e862a264282e432785eed79db` (verified, working tree clean before and after review).

Verdict semantics. `APPROVED` = no blocking defect found in that milestone's own contract, bound to the commit/hash set below, **and conditional on the prerequisite gate in §2**. No verdict here authorises merge into `aedd/integration`: the prerequisite review (`SEC15B-M2-R-codex.md`) is `CHANGES_REQUIRED` for both `SEC-F15.2-B` and `M2`, and the staged tree inherits those defects (§2, §6-I1). I did not treat any prerequisite as approved.

---

## 0. Independence declaration

- I did not write, edit, stage or commit any production file, test, locked spec, frozen artifact or Git object. All scratch scripts, a `git archive` of base `07d9d2d`, and a copy of `frontend/` (with a junction to the main repo's existing `node_modules`) lived under the session scratchpad. `git status` of the staging worktree was empty before and after (only pre-existing ignored `__pycache__`; my runs used `-B`/`dont_write_bytecode`).
- No external agent/model was called; no security control was bypassed. The only prior review artifact I read was `reviews/SEC15B-M2-R-codex.md` (prerequisite gate), which appeared at 12:43 during this session; I used it only to establish dependency state and re-checked its inherited items myself (§2).
- I read the 8 locked specs for M3–M9 in full and verified their hashes (§3). I did not use the implementer's reports as evidence of correctness; where I cite them it is marked REPORTED.
- ~35 independent probe scripts (oracles, differentials, counter-examples) were written by me; the ones that produced findings are described with exact inputs so they can be replayed.

## 1. Evidence legend

- **VERIFIED** = I executed it myself on `b7e892d` bytes (or against base `07d9d2d` where stated).
- **REPORTED** = taken from implementer artifacts only; I inspected but did not (or could not) reproduce.
- **NOT_VERIFIED** = not independently checked.

| Claim | Status | My evidence |
|---|---|---|
| 51 cumulative M3–M9 file SHA-256 (package §2) | VERIFIED | `git diff --name-only 7dfa69d..HEAD` = 51 files; sha256 of each equals the package table (diff empty). |
| 8 locked spec hashes / rev6 snapshot | VERIFIED | live == `snapshots/rev6` for SDM `7e3308682434`, M3 `8308f7398724`, M4 `d1e8d4406abb`, M5 `43bd509c3bbd`, M6 `2024aecc737c`, M7 `cc72d4ecb1ff`, M8 `0b4b4576a13b`, M9 `e7f55118386e`. |
| 1602 backend tests | VERIFIED | `.venv python -B -m pytest -q` in staging: **1602 passed in 217.94 s**. |
| 40 frontend tests + tsc/lint/build | VERIFIED | in a scratchpad copy of `frontend/` at `b7e892d`: vitest **8 files / 40 tests passed**; `tsc -b` exit 0; `vite build` OK (270.99 kB js). oxlint printed no diagnostics (exit not captured separately). |
| 14/14 Phase A compatibility | VERIFIED (stronger than shipped tool) | `experiments/check_phase_a_compat.py` defaults to `--revision HEAD`, i.e. compares HEAD with itself (vacuous). I archived `07d9d2d:app` and ran `--snapshot` in fresh processes for base and staging: **14 keys, byte-for-byte identical status+body hashes**. |
| 27/27 deterministic harness | VERIFIED | `python -m experiments.aedd.harness --repeat 1`: 27 cases, all `status=ok`, all `deterministic=True`; `dev_over_budget` ok, `pairs=4003`, `cubic=230`, 0.78 s (1 repeat, includes warm-up). |
| CONTENT 242/242 | VERIFIED | harness `quality.by_kind.CONTENT.typed` summed over cases = **242/242** (touched both-sides 240/240, same-row 240/240). |
| MOVE/LABEL "typed 1/1" | PARTIALLY VERIFIED | Exact relation spans reproduced (below), but the harness `typed` metric reports MOVE typed 0/1 for `dev_moved_paragraph`, `dev_split`, `dev_merge`, `dev_table_reorder` because `typed_hit` only credits row categories `MOVED/MOVED_AND_MODIFIED`, not `NodeRelation`s (finding N-3). |
| 23/23 adversarial probes | NOT_VERIFIED as a set | The implementer's probe list is not in the package. I ran my own ≈40 probes (this report); I cannot attest the 23. |
| Responsive browser E2E (390/768/1024/1440) | REPORTED / NOT_VERIFIED | `runs/m9-responsive-e2e-chrome.json` inspected: 0 overflow all widths; `export_html_verified` is `null` at 390/768/1024 (only `true` at 1440) and the 390 px run logged an unexplained `404` console error. I did not re-run a browser. |
| Security / frozen baseline integrity | VERIFIED (scoped) | pilot-v1 `CHECKSUMS.sha256` verifies fully; tracked `output/contractdiff-pilot-v1/**` unchanged vs `HEAD` of main repo; staging sparse checkout excludes `/output/`; M3–M9 diff touches no `output/`/`data/`. No new `subprocess/os.system/eval/exec/yaml.load/shell=True`; only pre-existing `pickle` parent↔child channel; no secrets. `runs/security-audit-m9-staging.json` REPORTED; consistent with my greps. |
| `runs/after-m9-staging-verify.json` | REPORTED | its `app_sha256` (36 files) all match `b7e892d` bytes (VERIFIED), but its `git.commit` is `7ded9f6` `dirty:true` (stale; N-4). |

---

## 2. Prerequisite / dependency state (not self-approved)

`SEC-F15.2-B` (`29003cc`) and `M2` (`7dfa69d`) are in the staged history as **unapproved snapshots**. `reviews/SEC15B-M2-R-codex.md` (sha256 `75367e3b…f66a4`) gives `VERDICT_SEC15B: CHANGES_REQUIRED`, `VERDICT_M2: CHANGES_REQUIRED` (SEC-B1, SEC-B2, M2-B1, M2-B2, M2-B3). I re-checked that two of those are present, unchanged, in the cumulative M3–M9 tree:

- **SEC-B1 (fail-open OS memory cap) is inherited.** `app/core/worker.py:543` `job_handle = _create_windows_job(...)` may return `None`; `:563` `_assign_windows_job(job_handle, process.pid)` result is ignored; `:565` `ready_write.send_bytes(b"1")` follows unconditionally.
- **M2-B1 (validator accepts forged `FORMAT_CHANGED`) is inherited.** Replay: `compare_structured_texts("…10 triệu đồng.","…20 triệu đồng.")`, set the CLAUSE row `change_types=["FORMAT_CHANGED"]`, `StructuredComparisonResponse.model_validate` + `serialize_structured_response` → **accepted**.

Consequences: (a) every `APPROVED` below is *code-level and conditional*; (b) M9's dependency on `SEC-F15.2-B` (SDM §5) is unsatisfied, so M9 cannot merge regardless of finding F-M9-1; (c) nothing from `aedd/staging-m3-m9` may be merged until SEC-B1/SEC-B2/M2-B1..B3 are corrected and re-reviewed, and the staged commits re-based accordingly. Per-milestone review below did not depend on those items (M3–M8 do not touch the containment code).

---

## 3. Reviewed identities

Commit DAG (verified `git log`): `29003cc` (SEC-F15.2-B base) → `7dfa69d` (M2 base) → M3 `f1df8bb` → M4 `416a333` → M5 `7779a82` → M6 `4dbd6c9` → M7 `4cb7ae5` → M8 `7ded9f6` → M9 `b7e892d`. Clean integrated base `07d9d2d` (= `git rev-parse 29003cc^`; Phase A compat baseline).

Verdicts bind to the following SHA-256 (all 51 verified equal to package §2):

```
1bae79423b65d0e5a573c2121b1f46b71fc1991fe08dc29562460aaebd220c14  README.md
be1c5036685ccdbaf897ef777276cb141b2b2fd6bf18fc21963b5b3c9015364f  app/api/routes/comparisons.py
50b0cbd20c29acd32e877138d03ee9aa8a3538f172be7343e28b58ad77348f6e  app/api/routes/documents.py
9c43c64a793811b03572c1af1945c9e563732fc07e7a130077a2732b1eb58df7  app/api/routes/structured.py
e5c55bca2624a84631c10d49ff0e1a1c716472d430cc18b51d5c0ba6816585d8  app/core/config.py
dc5398871ce90998a3d24ce938e26033e5ef0f2129841f5eeffe0991f27522a6  app/core/jobs.py
d814ed8924423869ba53c9cdcbd9d2273fff2eadd99aa252e2e9f4a2e70bdae1  app/core/worker.py
0586047c52316473c46acd7b8c5d74b01e7d341c35f36a53a91a0db9e154b4d8  app/engines/alignment_budget.py
536d65a2f5e3981757bc38675548fe137adbb8183424036b1671bbb93784e7d9  app/engines/assignment.py
362af53f352290d34d0b62bf668b812ff87fd14c756bb941539fb057fa4d0478  app/engines/change_guard.py
2ae9743e5b6c43c47fc3253ab8940761e7d31958a6282af63236e0400a8b1d6d  app/engines/clause_aligner.py
30e65137bbb239a90f3e43415b34ca944fae7e4789ad1b104a75b51984349cd0  app/engines/compact_alignment.py
8d4bb96f6def1ce10497cd083b7486277406f50e72eb946b247e3502bf450a79  app/engines/diff_router.py
cf2b92f60e8e16ac9a0380bf19cd19bef63068ba23e5092512b03d768a1c5956  app/engines/entity_delta.py
6783271d45000f78a4a941cf999d19de468d053bdbc2dd1146e0a2c45c534dc9  app/engines/entity_extractor.py
552458440a883ab14fee6a2222e916057b63247bb215e0ae4f12d2d03272766d  app/engines/relationship_recovery.py
faafc411ea2ae3815239c6efb827f2e2b2af5a7d87302ea1cac0f137e4d87142  app/engines/review_priority.py
57cee350235ca7ac00a0a3258a635d7bddb6e985484482563f32e7d2e932f02d  app/engines/similarity.py
ed34a5554d96276b448aceaa0580dd9319b0c90ec1a634dac36c3693e354aea2  app/engines/table_diff.py
c701697b2744bee32a48c3c44d9301c47c9b5068074329456a84028b9d784455  app/engines/text_diff.py
2a54ecb2f447d82b080f1a92b67f27fea3b29b6ae6a2589b0357f6ba618fd40b  app/extractors/layout_cleaner.py
6dab257976d24a999d860d78354f41201b3a22085db4301f94c2e12fc6cde576  app/extractors/pdf_extractor.py
bb7d7799d6e26dfb526331da5299409f7f37bcc5a6045fcc9eb65c757eebe2de  app/main.py
78d2c5a065a1be0d10347a3e53b7d4350c557fef9a0defa837561da8b4d07de5  app/parsers/contract_parser.py
b2ba01a10ab20c25c9b4c679de58979e6d7e77a99cd668bd7ecbeab1aafb3641  app/parsers/sentence_splitter.py
075f24f661f204abe5dd6fa0e53baf5952305a09563dfd6b59bd1a39b749e9f6  app/schemas/alignment.py
db450b1be67675bc4f7db1e69da23e9bed5f5e8145afa4e4b2274d5f7d32e7f1  app/schemas/comparison.py
914b3ddab362e266697e0cc452f2ce705a762d58d289d04757af9c397d2b4c5f  app/schemas/structure.py
cc5a4b3f4ad6866a07ead863655a9eff8e7711aace68bfaa74e16d4d344df58e  app/services/comparison_service.py
a40b6c219a90daa7cfbea023f62aa491649697afc3c629e6e2782067a27c53a2  app/services/document_service.py
01f4f83e957b4da91fd7814585f9d3e91a091db3d74aab55dc1ecbfaf6e58465  app/services/structured_comparison_service.py
c57a762f0a5d070884e3dbda0837cf0ac2dc9e40a0e3ecb083d42b2bb2c4df43  experiments/reference_labels.py
a026784c6b2d47816bcd06579721ab811467726a27feafc646ba053cd7573342  frontend/src/components/DiffPane.tsx
c4665b3b28115a23badd0fac19284f89ee6d37d155ebe6d7df2b79600e9ce596  frontend/src/components/StructuralTree.test.tsx
6521ca3772c46a487ca9787a506265b1528b564dfed395b2d2d7ae5201983730  frontend/src/components/StructuralTree.tsx
24120cd926c2e9bfb183d60bc7cf2eb9149406bf560f1366a38540a12bf0a10b  frontend/src/report.test.ts
d4e07eeed6dffc1c2e2f3709fab3ad0d83a7157ae80ff56df2862f8af78d20f2  frontend/src/report.ts
b1bc9f0dd021110ab15175940d6b997743b97cbeac84a1a550514354bf85ee87  frontend/src/semanticStage.ts
39a1ca7f10d1920dcff68100d9c2486af7705f36b07b7aa76fb5da4ec7a1708b  frontend/src/types.ts
53b22fad5a7e73bac9c42fb3baa40e0ddff596e48f1af9b98aa26826943689f7  tests/test_alignment_correctness.py
406b4f6fc1fc9c0b990ca4684ec7268e07aa70d7d6307626cf1174effac3c52b  tests/test_clause_aligner.py
69ffc7b52cfdc105469f04639da9427a0ce4e53162d5b1aed27679436d2ce138  tests/test_diff_router.py
2bb51181006500ec73315954f6ed9a074636757ce9066321bdd014e20ec2e7c6  tests/test_process_isolation.py
9887664a3fca4bcf0245368abfd5fff984b6f605aed7b046b8c29e9316657306  tests/test_production_hardening.py
0d141c3312411ea7a414ecb88fd526179efda02820be0e94f02b862fbfac9e23  tests/test_pruning_differential.py
a269676822c54d5d5bb9b160c185eae42f9662f490503dc415786610b5130d67  tests/test_relationship_recovery.py
4c5a101c1f8f81adee85f5e9c1f6f6561225ba7a2b8fc187172294cd6f2cf28d  tests/test_safety_invariants.py
db1120786d21984e255607e4c2979a6471a95f5ed78dd8e4400f69db75552f6a  tests/test_structured_jobs.py
6003018cb6cb3578b637f606fcca1c22714baf29a421b735c750cbdcec5255b2  tests/test_table_diff.py
8558da03d0feb7c5a17fbe2a0be50f2af754c18cba2d14e965595a3885e76d71  tests/test_text_diff.py
80d0d6d72e3eaabbb0e500b2da19962fda5a25e5d1671cbe9218ca8b30bf851a  tests/test_unified_document.py
```

Locked specs (12-char prefixes verified live == `snapshots/rev6/`): SHARED-DATA-MODEL `7e3308682434`, M3 `8308f7398724`, M4 `d1e8d4406abb`, M5 `43bd509c3bbd`, M6 `2024aecc737c`, M7 `cc72d4ecb1ff`, M8 `0b4b4576a13b`, M9 `e7f55118386e`.

---

## 4. Blocking findings

### F-M9-1 — MEDIUM (blocking M9; cross-milestone M8↔M9 seam): residual pre-diff `MAX_DIFF_PAIR_WORK` product gate in the table-aware path

- **Location:** `app/engines/table_diff.py:1268-1301` (`_diff_chunk_shifted`; gate at `:1286-1289`, product-charge at `:1301`), reached from `build_table_aware_word_changes` for the prose chunks before/after a grid (`allow_gap_fallback=False`, `:1340`, `:1398`).
- **Violated contract:** M9 §1.2(3) "**Remove** the pre-diff `product > config.MAX_DIFF_PAIR_WORK` rejection … and charge actual diff steps" and §4 "3,000-token structured clause with 1 edit → HTTP 200, `approximated=False`"; M8 §3.2(4) "Honest boundary: … remain subject to `MAX_DIFF_PAIR_WORK` **until M9 removes the legacy product gate**". M9 removed it only in `compact_alignment.py:137-150`; the identical gate was left in `table_diff.py`.
- **Counterexample (EXECUTED, `compare_structured_texts`):** `H = "Điều 1. Nội dung\n"`; prose = N distinct whitespace tokens `từ{i%97}x{i}`; table = `| Hạng mục | Đơn giá |\n| A | 5.000.000 đồng |\n| B | 7.000.000 đồng |`.

  | input (old vs new differ by 1 prose token) | result |
  |---|---|
  | 3000-token prose, **no table** | COMPLETE, 0.73 s, row MEDIUM (spec-compliant) |
  | 3000-token prose **+ paired PIPE table** (prose before table) | `AlignmentBudgetError: local diff: 9012004 > 2000000` (→ HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED`) |
  | PIPE table **then** 3000-token prose | `AlignmentBudgetError: local diff: 9000000 > 2000000` |
  | 1500-token prose + paired table | `AlignmentBudgetError: local diff: 2256004 > 2000000` |
  | 3000-token prose + table, only a table cell edited | COMPLETE, row CRITICAL (identical-chunk short-circuit) |

  So the M9-2 guarantee holds only for nodes without a structured grid; any Article/Clause that contains a recognised table plus ≳1,415 tokens of prose on a side now hard-fails (fail-closed, not silent — S3 is not violated; the defect is non-compliance with a locked mandatory M9 change and a regression of the "no product gate" acceptance).
- **Regression requirements:** (1) route the non-grid prose chunks through `diff_words_with_anchors_and_meta` (budget charged with actual `steps_used`, not `product`); when `approximated` is true, set `DIFF_SEGMENT_APPROXIMATED` + `TABLE_REQUIRES_MANUAL_REVIEW` + `needs_review=True` + `review_priority>=HIGH` + `processing_status="PARTIAL"` exactly as the non-table path; (2) tests: 3000-token prose + paired grid with 1 prose edit → HTTP 200, `approximated=False`, and the same with `diff_max_gap_steps=1` → approximated safety fields; (3) re-run `validate_edits` on projected `word_changes` for no-space PIPE, spaced PIPE, TAB, PDF-geometry.

### F-M4-1 — MEDIUM (blocking M4): `page_line_words` is O(words × lines) — CPU amplification on valid dense PDFs, regression vs base

- **Location:** `app/extractors/pdf_extractor.py:547-593` (`for w in words: … for idx, box in box_entries:` at `:562`), invoked per page at `:653` after the extra `page.extract_words()` at `:637` (introduced in M4 `416a333`, N4-4). Consumed only by `extract_pdf_lines` → structured PDF route.
- **Violated contract:** SEC-F15.2 resource-bounded extraction posture and M4's "memory/CPU-safe (N-A1)" intent for the PDF_GEOMETRY word coordinates; no cap on page dimensions means lines/page is attacker-controlled within the documented caps (15 MiB, 100 pages, 500k chars, 200k decoded chars/page).
- **Evidence (EXECUTED):**
  - Micro-benchmark `page_line_words` with synthetic boxes/words: 300 lines/3.6k words 0.12 s; 1,200/9.6k 1.22 s; **2,500 lines/32.5k words 8.69 s** (quadratic).
  - Real PDF built by me (one page, MediaBox 14400², 4 pt Helvetica, N lines × 16 words, ≤ 223 KB, ≤ 144k chars): `read_page_layouts` in-process — base `07d9d2d`: 0.47 / 2.37 / 4.98 s for 300 / 1500 / 3000 lines; staging: 0.70 / 7.38 / **28.04 s**.
  - End-to-end `POST /api/v1/comparisons/structured/pdf`, old == new == 2,400-line page (179,107 bytes, 115k chars, 38,400 words — within every documented cap): **base → 200 in 9.9 s; staging → 504 `PROCESSING_TIMEOUT` at 30.3 s.** With a one-word edit: staging 1500 lines → 200 in 16.4 s; 2400 lines → 504; base → 422 in 6–9 s.
  - Phase A `/documents/extract` and `/comparisons/pdf` do not go through this function (verified by grep; their 14/14 compat is intact).
- **Impact:** an attacker-chosen valid PDF holds a worker slot for the full 30 s (≈3× base), and a valid, previously successful comparison now times out. Bounded by the existing timeout/slot caps, hence MEDIUM, not HIGH.
- **Regression requirements:** make the word→line assignment sub-quadratic (lines are monotone in `top`: bisect / two-pointer over sorted boxes), keep the "retain tuples only on candidate multi-column lines" memory rule; add a test with a ≥2,500-line single page asserting extraction ≤ ~1.5× the pre-M4 time and an N-doubling check (time ratio ≤ ~2.5, not ~4); keep `LINE_GEOMETRY_UNAVAILABLE` semantics and `PDF_GEOMETRY` grid results byte-identical on `contract_old.pdf`/`contract_new.pdf`.

(No blocking findings in M3, M5, M6, M7, M8 own scope after the independent checks in §5.)

---

## 5. Per-milestone audit (what I actually tried)

### M3 — Alignment Correctness — APPROVED
- **Exact assignment (F-19).** Brute-force lexicographic oracle (primary = Σ quantised `(q_val − q_alpha)`, secondary = Σ `M² − (x_i − y_j)²`) vs `solve_assignment` on 1,500 random partial matrices (m,n ≤ 4, ties, `None`, scope > size, α ∈ {0, .25}): **0 mismatches**. Strict-supermodularity/`base = size·M²+1` bound (`assignment.py:153`) matches spec §2; `position_similarity` is exact-numerator.
- **Joint F-02+F-19.** 800 random 2–7 duplicate-heavy layouts via `align_documents`: **0 avoidable crossings** (matched pairs crossing although swap targets/sources are textually identical). `DEC-M3-F19-SUPERMODULAR`: position-free `score_orphan` when `lex ≥ τ_orphan`, concave `min(s_local, τ_orphan)` for gate-admitted pairs — implemented as stated (`clause_aligner.py:753-768`).
- **S8.** Floor applied from the exact production unpaired path (`pair_entities(old,[],del_op)` / `pair_entities([],new,add_op)` + `classify_pair`, `compact_alignment.py:469-496`), adds `CRITICAL_PRIORITY_CHANGE` / `AMBIGUOUS_CLAUSE_ALIGNMENT` and `needs_review=True`. The closed stopword (47) and scaffold (22) sets equal the spec text exactly (programmatic set-equality). Repo S8 test confirmed to assert gate admission.
- **Semantics.** F-03C probes: trailing `.` removal stays MEDIUM; `-5`/`+5 triệu` CRITICAL; `đồng→VND` conservative CRITICAL/AMBIGUOUS_ENTITY; polarity flip `không được→được` CRITICAL; sign/paren never stripped (`_BENIGN_SENTENCE_PUNCT` = spec set). F-08 abbreviation handling reviewed (`_is_sentence_period`); F-22 bound present.
- *Observation (non-blocking):* a lexical verb flip with an unchanged percentage (`giảm giá 5%` → `tăng giá 5%`) is MEDIUM/no warning — pre-existing baseline behaviour, outside M3 scope.

### M4 — Unified Document IR — CHANGES_REQUIRED (F-M4-1 only)
- P1-NOSPACE: `1.Bên A…`, `2.Bên B…` parse as CLAUSEs; `2.75 triệu`, `07.11.2034`, `1.JPY`, `2.Đồng`, `3.VNÐ`, `1.PDF`, `2.DOCX file` are rejected. `body_start("2.Tên người nhận","2")==(2,None)`, `("1.2.Nội dung","1.2")==(4,None)`.
- 4-rule heading precedence: `Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày` (Rule 2), `…: 30 ngày` (Rule 3), `Chi nhánh tại Q. Bình Thạnh TP. HCM` (abbreviation excluded → Rule 3), `Điều\u00a01.\u00a0Thanh toán` NBSP OK. A >120-char tail whose first `". "` head ≤ 80 chars matches Rule 2 first, as the spec's strict top-down ordering requires.
- ReDoS: 200 kB space/`. ` adversarial payloads parse in ≤ 0.11 s. PIPE/TAB grids detected (2 grids in one Article); 480 KB dense table → `TABLE_GRID_TOO_LARGE` + `TABLE_REQUIRES_MANUAL_REVIEW`, 0.65 s, doc UNASSESSED+PARTIAL (S3-honest); 2-col signature block refused; empty-cell PIPE cell kept.
- Wrap-invariant `PARAGRAPH_MOVE` input boundaries verified under M5. **Defect:** F-M4-1.

### M5 — Adaptive Router — APPROVED
- 150 random identical documents (short case-variant keys `Bản gốc/BẢN GỐC/Bản Gốc`, exact duplicates, `≥20`-char anchors, cross-refs): `build_result(default)` vs `force_full_structured=True` — **0 differences** in every row field except `alternative_candidates`/`second_best_gap` (62 documents actually used `CERTIFIED_SHORTCUT`). The M5-1 counter-example document falls through to `FULL_STRUCTURED`.
- `second_best_gap` is not identical (e.g. shortcut 1.0 vs full 0.686 on a unique anchor): permitted by the spec (alternatives omitted) but see N-1.
- Wrap invariance: 60 random multi-sentence paragraphs re-wrapped at random word boundaries (abbreviations `TP.`, `Q.`, decimals `3.5`) → **0 false `PARAGRAPH_MOVE`**; 60 genuine first/last-sentence swaps (k≥3) → **0 missed**. `dev_moved_paragraph` relation spans exactly `(25,56)→(118,149)`.
- `processing_status` ∈ {COMPLETE, PARTIAL} everywhere observed; every response validated by `StructuredComparisonResponse.model_validate`.

### M6 — Exact Candidate Pruning — APPROVED
- **No limit raised:** `git diff 07d9d2d..b7e892d -- app/core/config.py` is purely additive (only new `MAX_INDEX_POSTINGS`, `MAX_RECOVERY_WORK`, table caps, SEC/M9 caps); no existing constant changed.
- **Soundness:** 530 + 180 random documents (duplicates, near-threshold edits, punctuation-only/empty keys `...`, `---`, `Bản gốc` case variants, NFD variants, article shuffles, up to 3×25 clauses) comparing `align_documents` with {pruning+E5, dense, pruning without E5}: **0 divergences** in the complete serialized result (pairings, scores, confidence, gap, alternatives, moved).
- **Fenwick LIS:** vs the base-commit `07d9d2d` `weighted_lis` source (exec'd verbatim) on 20,000 random edge sets with weight ties: **0 mismatches**; brute-force subset oracle on 3,000 small cases: 0 non-optimal; empirical O(K log K): K=2k/20k/200k → 0.006/0.089/1.82 s.
- Scale: 247 KB/2,000-clause edited document now COMPLETE-ish (PARTIAL: semantic budget) in 2.3 s where base hard-failed (`local diff 6,848,464 > 2,000,000`).
- Harness `dev_over_budget` status ok, `CONTENT 230/230` (VERIFIED).

### M7 — Relationship Recovery — APPROVED
- `dev_split`/`dev_merge`: exact `ONE_TO_MANY_SPLIT`/`MANY_TO_ONE_MERGE`, `VERBATIM_POSITIONAL_SPLIT_MATCH`, `LABEL` evidence.
- **Rule 5 narrowness.** Clean verbatim split of `…5 triệu đồng…` → MEDIUM `VERBATIM_POSITIONAL_SPLIT_MATCH`; same split with `5→8 triệu` → member row CRITICAL + relation CRITICAL; added exceptions `trừ lỗi bên thuê` / `trừ trường hợp bất khả kháng` → relation HIGH, `evidence_basis=None`; added negation `không bàn giao` → relation CRITICAL; duplicate amount with one copy dropped → CRITICAL `UNEXPLAINED_NUMBER_CHANGE` (no entity reuse).
- **I-M7-1.** The repo test (`test_mandatory_i_m7_1_…`) passes. I additionally replayed the pairing with Stage 3 disabled (monkeypatching `recover_relationships`) and against base `07d9d2d`: member-row priorities after M7 are **never lower** than before (my variant where the paired row is the money sentence itself keeps MEDIUM/HIGH pre- and post-recovery with a CRITICAL relation — no downgrade). Non-Rule-5 branch leaves rows untouched except marker/warnings (`relationship_recovery.py:1515-1535`).
- Shared-preamble / altered-first-word / shared-suffix / equal-amount-different-subject probes: pairs are either unpaired or Stage-1-paired with existing behaviour; no downgrade vs base; every recovered pair carries `AMBIGUOUS_CLAUSE_ALIGNMENT`+`needs_review`.
- Budget: 600-clause unrelated corpora complete COMPLETE in ≤ 1.6 s; larger inputs fail with explicit `AlignmentBudgetError` (no silent truncation).

### M8 — Structure-aware Table Diff — APPROVED
All EXECUTED through `compare_structured_texts` + `model_validate`:
- Case C (TAB `2.000.000\tđồng → 2.500.000\tđồng`): CRITICAL + `CRITICAL_PRIORITY_CHANGE`; Case D (`30\tngày → 90\tngày`): HIGH + `DATE_OR_DURATION_CHANGE`; **Case E (deleted `Tiền tệ` column): CRITICAL** (I-M8-1 Part 1); header `Giá sau giảm 5% → 15%`: CRITICAL; modality-only cell `được từ chối → phải từ chối` and `không được` insertion: HTTP-200-equivalent, CRITICAL; swapped prices: CRITICAL; `STT|Mã|SL` row reorder → `TABLE_ROW_MOVE`; Case A (unchanged `theo Điều 2` with renumbered target): `UNCHANGED HIGH INTERNAL_CROSS_REFERENCE_RISK`.
- **I-M8-1 Part 2:** a cell with 70 amounts (>64 entities) and a cell with 17×17 candidates (>256) both become `INCOMPLETE_BUDGET` + CRITICAL + `TABLE_BUDGET_EXCEEDED`, process `PARTIAL`, while the unrelated clause `30→90 ngày` stays `COMPLETE`/HIGH.
- Budget isolation: 450×5 (4,500 cells) → table CRITICAL/INCOMPLETE, clause HIGH COMPLETE; 300×5 single-edit → COMPLETE CRITICAL (0.28 s) with clause HIGH; 30×3-money → COMPLETE; 300×4 modified date columns + added money row → INCOMPLETE_BUDGET CRITICAL, clause HIGH. A grid made `REFUSED_IRREGULAR` by one sparse row is *not* excluded from global B3 (spec rule) and the whole document ends UNASSESSED/PARTIAL — conservative and spec-conformant (honest-boundary note N-5).
- Exact spans: `dev_table_reorder` relation `(48,66)→(87,105)`.
- The prose-chunk product gate is **not** an M8 defect (M8 §3.2(4) assigns removal to M9) — see F-M9-1.

### M9 — Production Hardening — CHANGES_REQUIRED (F-M9-1, plus dependency gate §2)
- **F-16 fallback safety.** `diff_words_with_anchors_and_meta` replay-validity: 3,000 random token sequences (alphabets 3/6/30/500, caps 1/5/50/500k): 0 invalid opcode sets (applying opcodes reconstructs the new token sequence); forced `max_gap_steps=1` on `A không được bán còn B được thuê → A được bán còn B không được thuê` → `DIFF_SEGMENT_APPROXIMATED`, `needs_review=True`, `review_priority=HIGH`, `processing_status=PARTIAL`; benign approximated row without entities still ≥ HIGH (N4-1/S8). 20,000-token single edit 0.045 s (not approximated); 100k binary-random tokens 0.65 s (approximated, bounded). Alternating-token timings in `m9-hardening-benchmarks.json` are REPORTED; note the 1,400-token row is `approximated:true`.
- **F-20.** Mirror-symmetry property (`pair_entities(old,new,ops)` vs `pair_entities(new,old,mirror(ops))` with identical amounts, durations, percents): **0 asymmetries / 6,000**; long-prefix insertion before two amounts does not cross them. (Note: reversal symmetry is only guaranteed for *mirrored* opcodes — `diff_words(old,new)` and `diff_words(new,old)` themselves differ — as the spec states.)
- **F-09:** NFD vs NFC identical ⇒ `[]`; NFC/NFD/NFKC document pairs ⇒ all rows UNCHANGED/LOW; an NFD-old/NFC-new real edit reports consistent spans. **A-N7:** 40,000 marks → HTTP 422 `INVALID_TEXT_COMBINING_RUN` in 0.20 s; 16 marks OK, 17 → 422; 48k–480k chars of 15-mark runs processed in the ~2.3 s worker-spawn baseline (linear).
- **F-17:** read `_remove_worker_temp_dir_safe`/`sweep_stale_worker_temp_dirs` (reparse/symlink refusal on dir, entries, marker; known-file-only unlink; 3× retry; foreign/live skip). Fail-safe; `owner_start_time` is written but not compared (PID reuse only causes a leak — N-6).
- **F-18/N4-9:** `safe_filename` is applied in all three upload routes (`documents.py`, `comparisons.py`, `structured.py`); strips path segments for `/` and `\`, control chars, empty/`.`/`..`, 128-char cap. (Unicode bidi controls are not stripped; filenames are only echoed in JSON — non-blocking.)
- **Phase A additive field:** `diff_approximated` omitted when false (14/14 verified), PDF `needs_review=True` when true.
- **F-13, F-23.3, `MAX_B3_HTML_BYTES`/deferred `revokeObjectURL`:** covered by frontend tests (VERIFIED 40/40) and `report.ts` source review (`escapeHtml` on every table-diff field, CSP meta, 4 MiB cap, 60 s deferred revoke).
- **M9-4:** a 168k-char one-page PDF extracts/compares 200 under the worker cap; a 3-page 504k-char PDF correctly returns 422 `TEXT_TOO_LONG`. The exact 500,000-char production case is covered by the repo test suite (passes) — not separately reproduced.
- **Defects:** F-M9-1; dependency state §2 (SEC-B1 fail-open path is part of M9's tree).

### Cross-milestone integration — CHANGES_REQUIRED
- Phase A 14/14 vs true base: VERIFIED. All ~120 structured responses I generated validated against `StructuredComparisonResponse`; relation/alignment `relation_ids`, `change_types`, `needs_review == bool(warnings)` invariants held.
- Processing completeness: every budget/limit path I forced ended in an explicit 422/504 or `PARTIAL` + `UNASSESSED`/`TABLE_BUDGET_EXCEEDED`/`DIFF_SEGMENT_APPROXIMATED` — no silent drop observed.
- Open integration items: F-M9-1 (M8 table path ↔ M9 diff contract), F-M4-1 (M4 geometry ↔ SEC resource posture), inherited prerequisite defects (§2).

---

## 6. Non-blocking observations (no action required for approval)

- **N-1** `CERTIFIED_SHORTCUT` reports `second_best_gap=1.0` for exact anchors (full pipeline may be < 1.0, e.g. 0.686). Spec-permitted; consider documenting so consumers do not treat it as a measured margin.
- **N-2** `DEC-M5-SENTENCE-FALLBACK-20261202` extends locked M5 §3 (which requires strictly `paragraph_boundaries`) with an M4 `segment_sentences` fallback on clause-free nodes. The locked acceptance target (`dev_moved_paragraph` exact `(25,56)→(118,149)`) is unreachable otherwise, and I verified wrap-invariance empirically (0/60 false, 0/60 missed), but the deviation is self-ratified by the implementer; the spec owner should ratify it into M5.
- **N-3** Harness `typed_hit` does not credit `NodeRelation`-based MOVE/SPLIT/MERGE/TABLE_ROW_MOVE, so `MOVE typed` shows 0/1 for those dev cases even though relation spans are exact; "MOVE typed 1/1" in the package should be re-stated as relation-evidence 1/1 or the harness extended.
- **N-4** `runs/after-m9-staging-verify.json` carries `git.commit=7ded9f6, dirty=true` (stale) although its `app_sha256` equals the `b7e892d` tree; re-record at the final commit.
- **N-5** One irregular row (>40% empty cells) turns a large table into `REFUSED_IRREGULAR`, which is correctly kept in global B3 but then can exhaust the 512-entity/20,000-token global caps and mark the whole document `UNASSESSED`/PARTIAL. Safe (S3), but a user-visible cliff.
- **N-6** `check_phase_a_compat.py` defaults to comparing `HEAD` with `HEAD` (vacuous unless `--revision` is given); F-17 sweep ignores `owner_start_time` (PID reuse can only cause a leaked dir, never a wrong delete); `Điều` heading Rule-2 precedence follows the spec literally for >120-char tails.
- **N-7** M3 F-08 `_is_sentence_period` walks back with `str.isalpha()`, so NFD text (combining marks) may stop the abbreviation match early and truncate a phrase one clause too soon — conservative direction.

---

## 7. Mathematical and complexity claims checked against the implementation

| Claim | Result |
|---|---|
| F-19 `t₂` strict supermodularity & lexicographic dominance (`base = size·M²+1`) | proof re-derived; 1,500-case oracle 0 mismatch |
| `uncross` termination/complexity | each swap removes ≥1 inversion; O(k²) per pass, k ≤ 256 (≤ 0.4 s on adversarial 256×256 tie matrices) |
| M6 exact pruning (E1–E5, equal-key join, lazy `recover`) | 710 random + 27 dev case differentials, 0 divergences |
| Fenwick `weighted_lis` O(K log K) with Phase A tie-break | 0/20,000 vs original; empirical growth ≈ K log K |
| F-16 anchored diff bounded by `max_total_steps=2M` | enforced by `cap=min(max_gap, remaining)`; 100k adversarial tokens 0.65 s |
| F-20 reversal invariance | 0/6,000 under mirrored opcodes |
| M8 per-row projection O(R) with per-row `diff_words` | correct; but prose chunks still product-gated (F-M9-1) |
| PDF word-coordinate assignment (M4 N4-4) | **O(W·L), quadratic — F-M4-1** |

---

## 8. Required next actions (ordered)

1. Prerequisite gate: correct and re-review SEC-B1/SEC-B2/M2-B1..B3 (per `SEC15B-M2-R-codex.md`); re-base the staged chain on the approved results. (Blocking for every merge.)
2. Fix F-M4-1 in `pdf_extractor.py` (bounded change); focused re-review of M4 only (files: `pdf_extractor.py`, `test_unified_document.py`/new perf test). M5–M8 approvals stand if the fix touches no other file.
3. Fix F-M9-1 in `table_diff.py` (+ `compact_alignment.py` call site if signature changes); focused re-review of M9 and the M8×M9 seam; re-run full pytest, 14/14 (vs `07d9d2d`), 27/27, 40 Vitest.
4. Optional: N-1…N-7.

## 9. Final verification of this report (performed after writing)

The report file was re-read from disk; it contains the eight verdict lines, the 51-row hash table, the independence declaration, per-milestone evidence, and the closing sentinel.

AEDD-DONE
