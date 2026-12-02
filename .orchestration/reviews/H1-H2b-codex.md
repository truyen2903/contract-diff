Fixed all requested regressions in the four permitted files. Existing tests remain unchanged; nothing was staged or committed.

- Restored all nine specified HEAD cases.
- Space-grouped money, percentages and durations retain the whole raw number, remain ambiguous, and report differing pairs as value changes requiring review.
- Added seeded differential tests: **8,000 entity strings** and **5,900 layout strings**, with explicit difference categories and no lost HEAD entities.
- Added 100,000-character adversarial tests, including doubled separators.
- Confirmed failures before fixes: **15 regression failures** and a **PAGE_SUFFIX timeout**.

Audited all **57 regex definition/call sites** under `app/`. Measured maximum times at 100,000 characters:

| Check | Seconds |
|---|---:|
| PAGE_SUFFIX | 0.005279 |
| TRAILING_PAGE_NUMBER, search + substitution | 0.021117 |
| PROTECTED_CONTENT | 0.047467 |
| PAGE_NUMBER | 0.009800 |
| STRUCTURE_START | 0.001795 |
| Legal tokenizer regex | 0.052635 |
| Six heading/clause/point patterns | 0.002387–0.012996 |
| DELIMITED_REST, single line | 0.000554 |
| Dynamic label matching | 0.023180 |
| Date and cross-reference patterns | 0.005258–0.015877 |
| Ambiguous entity key | 0.003281 |
| Complete entity extraction | 0.070286 |

Each HEAD layout worst case exceeded the isolated **2-second cutoff**.

Ran the exact requested pytest command with:
`PYTEST_DEBUG_TEMPROOT=C:\Users\Admin\AppData\Local\Temp\aedd-final-4a23ed34e4634c6790396e85b128cd45`

Actual output, exit code 0:

```text
579 passed in 70.70s (0:01:10)
```

`git diff --check` passed. Review is left to the other agent.

Remaining caveat: unchanged `DELIMITED_REST` is quadratic on multiline input—2k/4k/8k spaces took 0.026/0.095/0.394 seconds. Its current caller supplies a single-line capture; the file is outside the permitted edit scope.

AEDD-DONE