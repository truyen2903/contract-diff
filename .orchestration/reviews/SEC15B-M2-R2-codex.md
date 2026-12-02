# Focused R2 delta review — SEC-F15.2-B and M2 (P2.a)

Review finalized: 2026-12-02. Reviewer: OpenAI Codex.

VERDICT_SEC15B: CHANGES_REQUIRED
VERDICT_M2: APPROVED

SEC-B2 remains OPEN: R2 introduces a verified false rejection of a valid PDF. SEC-B1 and M2-B1/B2/B3 are CLOSED within the focused delta scope. M2 approval is independent of SEC15B and is not authorization to ship the blocked SEC15B implementation.

## Scope and evidence provenance

This finalization resumes the existing review; it does not repeat cybersecurity experiments, change resource limits, or bypass safety controls, permissions or quota. No production code, tests, locked specifications, or Git state was edited in this finalization. The sole requested output is this report.

Authority: CODEX-SEC15B-M2-DELTA-REVIEW-PACKAGE.md; locked SEC-F15-2B-pdf-dos-hardening-spec.md, SHARED-DATA-MODEL.md, and M2-P2a-spec.md; I-SB-1/2/3, N4-2, and DEC-M2-LABEL-SPAN-20261201. Previously passed R1 criteria remain inherited unless affected by reproduced regression.

SEC worktree: C:\Users\Admin\contract-diff-aedd. M2 worktree: C:\Users\Admin\contract-diff-m2. Reviewed base: 07d9d2d2d7b6b5b1e3d467c5208dbfc512603553.

Independent execution results below were recovered read-only from the existing review session, rollout-2026-12-02T12-23-03-01a23534-cee3-7f12-b4d7-e9e92a47bd60.jsonl, completed command events 399–517. These are retained earlier observations, not newly run tests. Package assertions and calibration artifacts are explicitly distinguished from those observations.

## Artifact identity — VERIFIED, 35/35

All 35 package SHA-256 bindings were checked against current bytes during finalization: 11 SEC bindings and 24 M2 bindings; zero mismatches. The M2 harness JSON is physically stored under the aedd .orchestration/runs directory, not the M2 checkout. The roots below identify the code package; all .orchestration artifacts use the aedd root. Equality of bytes establishes identity, not correctness.

| Package | File | Actual SHA-256 (matches package) |
|---|---|---|
| SEC15B | `app/core/config.py` | `5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27` |
| SEC15B | `app/core/jobs.py` | `13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064` |
| SEC15B | `app/core/worker.py` | `76c862df5c4fc64847f2546ad2cb2470c8672648923c39fe1e73c0a2f1b756bf` |
| SEC15B | `app/extractors/pdf_extractor.py` | `cb6fba10ee9377edcd0c33e80aaeda6ea5a77ab9f71d5259f0dbbcfa62926d5e` |
| SEC15B | `app/services/comparison_service.py` | `aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746` |
| SEC15B | `app/services/document_service.py` | `7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425` |
| SEC15B | `app/services/structured_comparison_service.py` | `8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147` |
| SEC15B | `tests/test_pdf_dos_hardening.py` | `9cdb5dcc554501dc014ee907fe02fb9408d61d0418fa81cdeee016316bd7f864` |
| SEC15B | `.orchestration/repro/calibrate_sec15b_memory.py` | `733c0b333246c007909fdd9570a272411ba8902921fcdd1abeb5ccdff0cf9007` |
| SEC15B | `.orchestration/runs/sec-f15-2b-calibration.json` | `c321dd4ecac1fe170d43255c8552cfa94b80e9aca290ed0398c852a9edb25fb4` |
| SEC15B | `.orchestration/runs/after-sec15b-r2-verify.json` | `2bf0682badd1ae9898455381b591297e8ebcd9387ff45d8a7eef274df412daf1` |
| M2 | `app/api/routes/structured.py` | `1aa178acd64357266c335316a0a904339bd94f32eaf9dd2c1c064d81ab27962d` |
| M2 | `app/core/jobs.py` | `b367a76eafaf76e8123dc9be2f1d47de36c732c8e2f0b97bf9bf64142a3be070` |
| M2 | `app/engines/clause_aligner.py` | `eb636c17d4d5907f23dc1d6273d6d6dba4a6af833f2dc792f197275ae2e30f6a` |
| M2 | `app/engines/compact_alignment.py` | `ab27edc6269d511481550af33afed1abe7c05074fd722b72f55270a9807f180f` |
| M2 | `app/engines/entity_delta.py` | `cc27cc57de9f5df65a2b88960c5f3aded32836551e97b1daea3299787fd06009` |
| M2 | `app/engines/entity_extractor.py` | `5215eaedcf75ac565a57e7548d4d015a95b4acd6cb5ac9a2ddca115a9c0c2480` |
| M2 | `app/engines/similarity.py` | `57d68516a4c89b7ec7d150223d6118a90972f18f4f18ce1e564198164c93ab0b` |
| M2 | `app/engines/text_diff.py` | `f82c004ed6b6edb06c67a516d6e49300aac58accc92aa70eb6906ab5543c1cab` |
| M2 | `app/schemas/alignment.py` | `65c0c93f8bc5fade9b42be43b52114d00ae904e0b50f93f936357f3315bf703e` |
| M2 | `frontend/src/App.tsx` | `f5a3c74608cc70fd496fdc3c6ac23ce1ce812ac6812db6f7ccded8b389f09ab9` |
| M2 | `frontend/src/api.ts` | `5dc247100ee45678f08e81e58c58f531dcc98322d8984418465e095a41993256` |
| M2 | `frontend/src/components/DiffPane.tsx` | `c84dd6805da83ae4702294c02ccb985d6e76932a53d8f931ff31b3c442016346` |
| M2 | `frontend/src/evidence.ts` | `41b5ef608cdca606767c5537058438f092a6e307730bec09969f3fd0c7888c2c` |
| M2 | `frontend/src/evidence.test.ts` | `81f598c59271b230a1f96ba25700fdb34a63301f766a35174f9ddaae937af493` |
| M2 | `frontend/src/index.css` | `2bc33aac8f14c9d1fa090708a2c4f4cf63f7dd01f33574b61f1c1caa8440b950` |
| M2 | `frontend/src/report.ts` | `258285b28113626be0c611eddff92e14570f53bc96850bbbe12abc71f7583d7f` |
| M2 | `frontend/src/report.test.ts` | `70e7893de4669f5c63a636dcb49c7617ee0e1ba4a5d655cb6848abcaa4d152ef` |
| M2 | `frontend/src/semanticStage.test.tsx` | `c0a404de4eb9737980f856f71b76f6507fd0af1256b5ffe30b391ba09d0ae057` |
| M2 | `frontend/src/types.ts` | `9d07049a870da67c8e240d8354e28e710a45b75ab295ffe844b36c96f5a921d7` |
| M2 | `tests/fixtures/b3_v2_m2_frozen.json` | `cd46d486eb8d3235815adb5ac757e507b9a69be326df47ca96f2d8fb9b71ea14` |
| M2 | `tests/test_change_evidence.py` | `49254c3206867e0c4649f8b3d229ece1457bf5409f0dcac76cca72517ea45ceb` |
| M2 | `tests/test_comparisons_api.py` | `35c3d6c0b5dd9e6ae8f212b626263745541326b96e582aa087d8d8286678afc3` |
| M2 | `tests/test_structured_jobs.py` | `50162647ab082a5844e66f80bd66b63a80233dd3c85b46b07a87d70193d675f2` |
| M2 | `.orchestration/runs/after-m2-r2-verify.json` | `c0fd5eed2b9e06da1701a0547233f4b39d6f27d1e78db348de9281b4030eebda` |

## Finding closure

| Finding | Status | Decision |
|---|---|---|
| SEC-B1 | CLOSED | Fail-closed lifecycle demonstrated with controlled transport/process checks; native POSIX enforcement remains NOT_VERIFIED. |
| SEC-B2 | OPEN — HIGH, blocking | Production near-limit acceptance improved, but valid PDF false rejection contradicts correctness/acceptance contract. |
| M2-B1 | CLOSED | Producer and validator share the predicate and reject forbidden format-only claims. |
| M2-B2 | CLOSED | Real equal-kappa label-format edit is visible in report/projection and counts as a change. |
| M2-B3 | CLOSED | Zero-width cell evidence requires a resolved genuinely empty cell and a contained anchor. |

### SEC-B1 — worker lifecycle

Existing event 420 verifies create failure returns WorkerCrashedError before START; assignment failure returns WorkerCrashedError after START/ASSIGN and then KILL/JOIN/CLOSE_JOB/cleanup/CLOSE_PROCESS. Worker slots were restored in both failure paths and the successful control. No ready authorization proceeds after failed assignment.

Event 497 verifies the POSIX control flow for OSError, ValueError and ImportError from limit setup: each returns ("failed", None) before OPEN_JOB. The positive control uses the minimum of the requested and existing hard cap; timeout and EOF readiness aborts also stop before job open.

Event 461 records all workers reaped and slots restored for the existing bounded checks, with no production limit changes. This closes the R1 fail-open setup/lifecycle defect. Controlled simulations establish ordering and cleanup; they do not establish native POSIX kernel enforcement on this Windows host.

### SEC-B2 — valid PDF rejection, correctness and business impact

Existing events 399, 461 and 479 demonstrate a valid one-page PDF is rejected by the default R2 extractor with PDFResourceLimitError and by HTTP with 422 / PDF_RESOURCE_LIMIT_EXCEEDED. The exact interpreter control accepts it and extracts the expected text; the actual interpreted operation count is only 7, below the configured 100,000 per-page limit. Default rejection took 0.170s; the exact interpreter control completed in 0.989s.

Cause: the fast lexical pre-scan is not equivalent to the PDF parser's token semantics for valid name punctuation. It counts portions of valid operand/name syntax as operations and can falsely decide the operation budget has been exceeded. This invalidates the package's zero-false-positive claim. This report intentionally omits the fixture construction, payload and reproduction instructions.

Business impact: an in-contract digital PDF can be denied before extraction/comparison, producing a misleading resource-limit error for a legitimate customer document. Successful acceptance of one near-limit calibration pair does not close this regression.

Required closure: make pre-scan acceptance/rejection consistent with exact parsing for valid lexical syntax, or safely defer ambiguous syntax to the bounded exact parser; retain resource controls and add a benign validity regression. No such fix was made in this review. SEC15B cannot be approved while this defect remains.

### Fast extraction equivalence — VERIFIED for the exercised corpus

Event 479 compares the fast and existing extraction paths across 12 cases / 25 pages: contract_old (2), contract_new (2), image control (8), positioned glyphs (5), Unicode ligature (1), owner-encrypted PDF (1), four page rotations (4), nonzero MediaBox (1), and CropBox (1). Text, lines and coverage matched exactly in every case.

This supports the extraction optimization for the observed corpus. It is not a universal equivalence proof and does not cure the separate lexical pre-scan false rejection.

### Production-limit calibration

The bound sec-f15-2b-calibration.json records unchanged production settings: 30s deadline, 768 MiB worker cap, 100 pages and 500,000 text characters, plus configured stream/operation/XObject budgets.

| Observation | Result | Provenance |
|---|---|---|
| Near-limit extraction, 94 pages / 497,908 chars | HTTP 200, 10.336s | Bound calibration artifact |
| Structured pair, 94 pages / 497,908 chars each, production cap | OK, 18.445s, 110.66 MiB | Bound calibration artifact |
| Structured HTTP pair | HTTP 200, 21.425s | Bound calibration artifact |
| Same near-limit structured HTTP acceptance | HTTP 200, 24.391s, 1,060,936 response bytes; 94/94 pages, 22 alignments | Existing independent event 461 |
| Configured memory meets calibration formula | Recommended 768 MiB = configured 768 MiB | Bound calibration artifact |

The 2048 MiB headroom probe (18.075s / 111.05 MiB) is exploratory calibration evidence, not proof under the production cap. The production-cap result is separately recorded above. Historical JSON keys containing 493k/246k are stale names; fixture provenance reports 497,908 chars on each side.

Near-limit responses have semantic_stage INCOMPLETE_BUDGET. HTTP 200 establishes extraction/structural acceptance within limits, not complete semantic analysis. The recorded independent peak of 81.53 MiB belongs to that review's measurement setup and must not be silently equated to the artifact's private-byte peak.

Existing bounded observations in event 461 recorded the image control at 0.624s, and the tested resource-limit rejections at 0.656–1.293s except the bfrange case, which returned PDFResourceLimitError at 2.131s. That last result proves observed rejection but does not prove a sub-2s bound. No safety-limited experiment was repeated during finalization; universal timing/containment claims remain NOT_VERIFIED.

### M2-B1 — format-only truth table

Event 470 verifies producer/schema equivalence for 121 pairs, shared predicate identity, and explicit rejection of a guarded format-only claim. Classification counts: 11 with no change marker, 2 FORMAT_CHANGED, 62 CONTENT_MODIFIED, 46 DELETED.

The shared predicate covers both producer and b3-v2 schema validation, including MODIFIED and MOVED_AND_MODIFIED. The targeted suite includes the R1 changed-value, accounting polarity, missing-delta and mixed-prose counterexamples. This closes the validator/producer mismatch without changing the inherited b3-v1 contract.

### M2-B2 — label-format visibility

Event 490 verifies the real Điều 2 → ĐIỀU 2 case: one article and one visible change in the report/projection while label_change stays null, as required for equal-kappa formatting. Body-only formatting does not invent label-format evidence. The same checks passed mixed polarity/label-change risk preservation (CRITICAL with AMBIGUOUS_ENTITY and CRITICAL_PRIORITY_CHANGE), astral-anchor handling, tooltip escaping and export CSP.

Live UI caller wiring was inspected in source. The row visibility predicate is used by report counts and UI summary; opposite-node context reaches both projection callers. This closes the hidden-change defect. Browser rendering itself was NOT_VERIFIED in this resumed review; there is no new visual/browser approval claim.

### M2-B3 — zero-width table evidence

Event 470 verifies a positive empty-cell case with noncontiguous row/column identifiers; rejects invalid table, row and column references; and rejects anchors outside the empty-cell span. The regression suite additionally rejects zero-width evidence on non-empty cells and missing references. This enforces the SDM-1 invariant-4 exception rather than accepting an arbitrary empty span.

## Targeted regressions and release conditions

| Check | Evidence status | Result |
|---|---|---|
| M2 targeted backend regressions | Existing independent event 429 | 502 passed, 1 deselected, 6.65s; no denied filesystem mutations |
| SEC streaming/comparison/Windows ABI subset | Existing independent event 443 | 32 passed, 12 deselected, 10.88s; no denied filesystem mutations |
| Harness app bindings | Existing independent event 508 | 32 app-file bindings per SEC/M2 artifact; no mismatch |
| M2 harness result replay | Existing independent event 508 | 27 expected outcomes, 27 deterministic results, 27 artifact-result hash matches |
| Complete M2 patch compatibility on SEC R2 | Existing independent event 517 | apply-check exit 0, 23 files; patch SHA-256 c40cb3d5bc059a27fd962e0f6965d2b091ddfc2c3fafd1e072b4fc54a6df3c5a |
| Full backend suites | REPORTED by R2 package; not independently rerun here | SEC 1,514 passed; M2 1,522 passed |
| Frontend full suite/build/lint/typecheck | REPORTED by R2 package; not independently rerun here | 38 Vitest tests, tsc/oxlint/vite success |
| Phase A compatibility | REPORTED by R2 package | 14/14 exact hashes per package |
| SEC harness repeat-3 | REPORTED / bound artifact | 27/27 PASS |

The targeted results do not imply the deselected tests ran. Existing event 508 also contains a later subprocess PermissionError: filesystem mutation was denied by the review guard. The successful hash/replay observations before that error remain valid; the failed later subprocess is not counted as a pass. Patch compatibility was subsequently recorded separately in event 517.

M2-P2a-spec.md names H3a8 and SEC-F15.2-A as dependencies; both were already Gate-6 approved at the reviewed base. SEC-F15.2-B approval is not an additional M2 contract prerequisite. M2's three blocking R1 findings are closed by focused evidence and no independent M2 blocker was reproduced. Therefore M2 is APPROVED for the reviewed scope. Applying/deploying a combined stack that contains the blocked SEC15B delta remains subject to that delta's separate gate; patch applicability alone is not combined runtime approval.

## Verification limitations and effect on verdicts

- NOT_VERIFIED: additional cybersecurity experiments restricted by safety controls. They were not retried or reformulated to evade restrictions. No broad security/containment certification is inferred. SEC15B is already CHANGES_REQUIRED on the verified correctness blocker.
- NOT_VERIFIED: native POSIX RLIMIT_AS behavior on a real POSIX kernel. Only fail-closed branch ordering was exercised on this Windows host; cross-platform kernel enforcement remains an explicit evidence gap.
- NOT_VERIFIED: a full independently rerun backend/frontend/build/browser matrix in this finalization. Reported full-suite numbers remain attributed to the implementation package. Existing targeted evidence and inherited R1 passes support the limited M2 delta approval.
- NOT_VERIFIED: universal fast-path equivalence or every adversarial/timing boundary. The finite 25-page equivalence corpus and recorded calibration establish only their observed outcomes.
- Combined stack end-to-end release behavior is NOT_VERIFIED by a clean patch check. No merge, deployment or release was performed or authorized by this report.

The report is complete for the requested delta review. SEC-B2 remains a required change, and none of the verification gaps is represented as a passing test.

VERDICT_SEC15B: CHANGES_REQUIRED
VERDICT_M2: APPROVED

AEDD-DONE
