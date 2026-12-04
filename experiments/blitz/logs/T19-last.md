Fixed F1 and F3–F8. F2 is partially fixed and remains blocked for both `pp.py` repro sizes.

| Finding | Result |
|---|---|
| F1 | Phone and tax IDs preserve following dates and durations. Edits to those dates and durations are `HIGH`. [entity_extractor.py](/home/truien/contract-diff-table-diff/app/engines/entity_extractor.py:134) |
| F2 | Distant unchanged clauses skip new entity classes while retaining references to renumbered targets. Both `pp.py` cases still exceed the 512-entity cap. [compact_alignment.py](/home/truien/contract-diff-table-diff/app/engines/compact_alignment.py:352) · [BLOCKERS-T19.md](/home/truien/contract-diff-table-diff/BLOCKERS-T19.md:3) |
| F3 | Pure heading renumbering stays `MEDIUM`. Referenced targets still reach `HIGH`, and D6 passes. [compact_alignment.py](/home/truien/contract-diff-table-diff/app/engines/compact_alignment.py:541) |
| F4 | Amount cues stop at body, newline, and sentence boundaries. The contract ID, phone formatting, and headcount examples stay `MEDIUM`. Direct money edits remain `CRITICAL`. [review_priority.py](/home/truien/contract-diff-table-diff/app/engines/review_priority.py:79) · [entity_extractor.py](/home/truien/contract-diff-table-diff/app/engines/entity_extractor.py:309) |
| F5 | Reorders that preserve labeled values stay `MEDIUM`. True swaps remain `CRITICAL` and retain `UNEXPLAINED_NUMBER_CHANGE`. [entity_delta.py](/home/truien/contract-diff-table-diff/app/engines/entity_delta.py:84) |
| F6 | `hàng không` uses context to distinguish aviation from negation. The six existing ambiguous-compound cases pass at `MEDIUM`. [review_priority.py](/home/truien/contract-diff-table-diff/app/engines/review_priority.py:21) |
| F7 | The numeric `MONEY` entity retains the full attached spelled amount and reports edits to it as a single money delta. [entity_extractor.py](/home/truien/contract-diff-table-diff/app/engines/entity_extractor.py:565) |
| F8 | Added exact-priority D3–D5 coverage and three HTML truncation cases for late `CRITICAL` rows, stable ties, and omission counts. Existing expectations were preserved. [test_modes_p2_review.py](/home/truien/contract-diff-table-diff/tests/test_modes_p2_review.py:83) · [report.test.ts](/home/truien/contract-diff-table-diff/frontend/src/report.test.ts:343) |

**Differential against `71e7137`.** The 65,000-sentence fuzz run found **zero losses outside identifiers**. All 18 removed duration matches used digits belonging to phone or tax IDs. Across 1,500 generated comparisons, the highest changed-row priority rose in 230, fell in 2, and stayed the same in 1,268. Both downgrades were equivalent decimal formatting. The hand-built `scen.py` and `scen2.py` runs recorded 16 upgrades and 3 downgrades, and 21 upgrades and 1 downgrade, respectively.

**Budget evidence.** `pp.py` completed pre-T15 with 340 entities at N=34 and 400 at N=40. The current extractor requires 544 and 640, all on modified clauses. At the production cap, both cases return `INCOMPLETE_BUDGET` and mark every changed row `UNASSESSED`. Completing either case while retaining all changed-clause entities requires a budget or fallback decision.

**Tests.** Targeted Python suite **1,193 passed**, with the requested HTTP test deselected. Frontend Vitest **53 passed**. `git diff --check` passed.