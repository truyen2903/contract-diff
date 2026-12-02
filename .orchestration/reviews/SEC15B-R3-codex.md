# SEC-F15.2-B R3 micro-delta review

Date: 2026-12-02. Scope: SEC-B2 and direct regressions of app/extractors/pdf_extractor.py and tests/test_pdf_dos_hardening.py.

VERDICT_SEC15B: APPROVED

SEC-B2: CLOSED for the focused R3 correctness delta. SEC-B1 remains CLOSED and M2 remains APPROVED from R2. This is focused code-review approval; the deferred combined full regression remains a separate pre-demo integration gate. No full-suite execution or unconditional production release approval is claimed.

## Authority and method

Reviewed CODEX-SEC15B-R3-MICRO-DELTA-PACKAGE.md, the R3 implementation and regressions, relevant installed pdfminer parser methods, bound harness artifact, and the inherited R2 review. No external agents were invoked. No production source, official tests, locked specification or Git state was edited. Only this report was written.

Available physical RAM measured independently at 5.342 GiB, below 8 GiB. No heavy task, full backend suite, full calibration or resource-exhaustion experiment was run. Independent checks used small in-memory inputs and a six-test streaming subset. Previously limited cybersecurity content was not recreated.

## Hashes and identity

All 11 package SHA-256 bindings match current file bytes. Actual hashes appear below. Six unchanged production files, the unchanged calibration script and R2 calibration JSON retain their R2 bindings; two source/test files changed; the R3 harness JSON is new.

Package wording “9 files unchanged vs R2” is inaccurate: the eleven rows comprise eight pre-existing unchanged artifacts, two changed files and one new artifact. This accounting issue is informational, not a source identity failure.

| File | Actual SHA-256 | Result |
|---|---|---|
| app/core/config.py | 5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27 | MATCH |
| app/core/jobs.py | 13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064 | MATCH |
| app/core/worker.py | 76c862df5c4fc64847f2546ad2cb2470c8672648923c39fe1e73c0a2f1b756bf | MATCH |
| app/extractors/pdf_extractor.py | a9e19e982fe8a70268f57eb2a1457a5cb6bd7cb31b1b62c8442a81ba11600d5e | MATCH |
| app/services/comparison_service.py | aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746 | MATCH |
| app/services/document_service.py | 7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425 | MATCH |
| app/services/structured_comparison_service.py | 8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147 | MATCH |
| tests/test_pdf_dos_hardening.py | 50907650ecc2fce9bb3871218019b065f2af021946cffe006dba8523f250392d | MATCH |
| .orchestration/repro/calibrate_sec15b_memory.py | 733c0b333246c007909fdd9570a272411ba8902921fcdd1abeb5ccdff0cf9007 | MATCH |
| .orchestration/runs/sec-f15-2b-calibration.json | c321dd4ecac1fe170d43255c8552cfa94b80e9aca290ed0398c852a9edb25fb4 | MATCH |
| .orchestration/runs/after-sec15b-r3-verify.json | a63a01da4f4250c1c1470fae8c22713f45dfe874759f0c09d6e9aeddf03e0d65 | MATCH |

SEC-B1 worker.py is byte-identical to the approved R2 version. M2 implementation was not reopened. Hash identity alone does not prove runtime correctness.

## Findings

No blocking correctness regression was reproduced in the focused R3 delta.

1. SEC-B2 CLOSED: punctuated Name handling now consumes the complete Name lexical unit rather than incorrectly counting punctuation-separated portions as operators. Independent small-input parser comparisons and valid-PDF extraction support the correction. The package additionally reports acceptance of the original long-Name regression at extractor and both HTTP boundaries.
2. Informational: the helper's “unclosed delimiters immediately return None” description is stronger than its code. The final return does not check whether stack is empty; a small unfinished-array input returned a partial count, matching the reference count in the exercised case. The production exact parser still runs after a non-rejecting scan. This observation on incomplete syntax is not evidence of a valid-PDF regression or a containment bypass, and does not reopen SEC-B2. A future cleanup can make the documentation and conservative fallback agree.
3. Verification conditions: full R3 regression/calibration and combined-stack release validation remain deferred. Preserve the RAM gate and complete the required combined run at >=8 GiB before demo fast-forward, as the package requires.

## Lexical correctness and parser equivalence

Read PSBaseParser._parse_main/_parse_keyword/_parse_literal/_parse_number, PSStackParser.nextobject and PDFContentParser.do_keyword/fillfp in the installed parser.

The new matcher covers Names up to the reference delimiters, including punctuation and hex-escape spelling. Whitespace, comments, simple strings, hex strings and numbers are consumed as operands rather than counted as operators. A delimiter stack suppresses counting within arrays, dictionaries and procedures. Inline-image markers, unsupported bytes and mismatched closers defer to the exact parser; unsafe non-final stream boundaries also defer. A catch-all byte alternative ensures finditer does not silently skip an unmatched byte.

The scanner only rejects when its count exceeds the remaining page or total budget. It does not replace authoritative interpreter accounting: _BudgetedPageInterpreter.execute still increments page_ops and total_ops for every top-level PSKeyword returned by PDFContentParser and enforces the same limits and deadline polling. A deferred scan therefore retains the exact bounded path. No memory or time setting was relaxed by the two-file correction.

Independent benign differential check: 2,000 short cases, fixed seed 20261202, alternating one/two streams; ordinary operators, numeric and Boolean operands, punctuated/escaped Names, strings, hex strings and complete containers. All 2,000 non-deferred counts matched PDFContentParser; zero mismatches. Seven additional small boundary/control examples also matched. This is finite corpus evidence, not a universal equivalence proof.

The official new regression adds 1,536 byte-position cases plus 1,000 randomized cases, and the package reports a standalone 15,000-case run with 10,006 non-deferred cases plus 1,536 byte-position checks, with zero mismatches. These larger runs were inspected as reported evidence, not independently rerun. The official differential test skips deferred scans and reference-parser exceptions; its equality claim must be read with those exclusions.

## Valid PDF acceptance and direct regressions

Independent in-memory extraction of a minimal one-page PDF with ordinary punctuated and hex-escaped Names returned one page with exact text “Hello valid PDF” under the supplied 100-page / 500,000-character limits. No worker or service bypass was used to claim HTTP success: this check exercises the extractor directly. The file is smaller than the production prescan threshold, so acceptance alone is not presented as proof of long-stream behavior; the independent helper comparisons cover Name classification.

The package reports that the original large valid-Name case now succeeds through extract_pdf, /api/v1/documents/extract and /api/v1/comparisons/structured/pdf. The official test asserts both HTTP 200 statuses and the extracted text. r3-delta-benchmarks.json separately records punctuated-Name extraction HTTP 200 at 1.931s, but that JSON is not among the package's eleven SHA-bound artifacts; it is supporting reported evidence only.

The near-limit builder is now local to the official test file. Its acceptance test no longer imports a calibration builder from another checkout and no longer skips when that external file is absent. It requests two 94-page PDFs, checks HTTP 200 within COMPARISON_TIMEOUT_SECONDS, both page counts and >=20 alignments. It does not independently assert extracted character count; the ~497,908-character claim remains fixture/calibration provenance.

Independent targeted run:
tests/test_pdf_streaming_limit.py, excluding all_three_pdf_routes and error_contract_non_regression: 6 passed, 2 deselected in 10.57s. Bytecode, pytest cache and logging were disabled; a filesystem audit guard rejected writes. The selected tests passed without a write failure. This checks exact text boundaries/joining, early stop, error propagation and page-cache cleanup against the R3 extractor.

A first benign extraction invocation omitted required max_pages and failed with TypeError; the corrected invocation above passed. The differential results printed before that invocation were successful and are not conflated with extraction success.

## Containment, compatibility and deterministic evidence

| Check | Result | Evidence classification |
|---|---|---|
| R3 targeted SEC/PDF/isolation/safety suite | 114 passed, 0 failed, 0 skipped, 100.50s | REPORTED by package; not rerun |
| Official PDF-hardening file | 20/20, including near-limit HTTP acceptance and timing assertions | REPORTED by package; assertions inspected |
| Operation-limit containment | Exact interpreter budgets retained; package reports tightened operator tests pass | Static mechanism VERIFIED; R3 runtime/timing NOT_VERIFIED independently |
| Phase A compatibility vs 07d9d2d | 14/14 exact SHA matches | REPORTED; no independent compatibility rerun |
| R3 harness artifact | repeat field and 27 cases inspected; all 27 deterministic=true; 26 ok, one expected ALIGNMENT_BUDGET_EXCEEDED | Artifact content independently VERIFIED; repeat executions not rerun |
| Harness app bindings | 32/32 match current bytes, zero mismatches | Independently VERIFIED |
| Approved M2 patch applicability | git apply --check exit 0 | REPORTED by package; independent check incomplete |
| Heavy backend suite / full calibration | Deferred by RAM gate | NOT_RUN, not a pass |

The package attributes the 114 targeted results to 20 PDF-hardening, 8 streaming, 37 comparison-service, 33 isolation and 16 safety tests. Those totals sum to 114. Their execution under the author's disclosed 4.67–4.79 GiB host availability does not authorize repeating heavy checks below the gate.

An attempted independent read-only patch compatibility check did not reach apply-check: Git launched from Python returned “Could not access '07d9d2d'”. No patch was applied and no Git mutation occurred. A shell read could display the 23-file approved M2 delta, but that is not an independent applicability pass. Compatibility remains REPORTED / NOT_VERIFIED independently, and M2's existing approval is preserved.

The bound R2 calibration retains the unchanged 30s / 768 MiB production settings and prior near-limit acceptance evidence. It is explicitly R2 evidence, not a new R3 calibration. The new helper does not alter those settings. R2 finite fast-extraction equivalence evidence is inherited; that extraction path is outside this lexical correction.

## Verification limitations and verdict rationale

- NOT_VERIFIED independently: R3 operator-exhaustion runtime tests, memory-containment experiments and sub-2s timing. They were not recreated because of the safety scope and RAM gate. Their reported results and the unchanged authoritative budget loop support the focused review, but do not constitute fresh independent runtime certification.
- NOT_VERIFIED independently: full R3 differential/fuzz suite, 114-test suite, 14/14 HTTP compatibility comparison, repeat-3 harness execution and approved-M2 patch applicability. Current checks establish the artifact bytes, all app bindings, recorded deterministic outcomes, and a separate finite benign equivalence corpus.
- NOT_RUN: full backend suite and full calibration under current low RAM. They remain mandatory follow-up integration evidence before the package's demo fast-forward condition is met.
- Native POSIX kernel containment remains outside this Windows-host micro-delta review; the inherited SEC-B1 approval is not expanded.
- No universal parser equivalence, whole-product security certification, combined release readiness, merge or deployment is claimed.

The original valid-Name counting defect is corrected in the reviewed source, the revised regression exercises the acceptance boundary, independent benign lexical checks agree with the reference, direct streaming tests pass, and authoritative resource controls remain in place. No new blocking defect was established. These findings support focused SEC-B2 closure and SEC15B review approval while keeping the deferred release checks explicit. Verification gaps are not represented as executed passes and do not revoke unrelated SEC-B1/M2 approvals.

VERDICT_SEC15B: APPROVED

AEDD-DONE
