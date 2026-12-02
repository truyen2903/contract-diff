Implemented in the three allowed files. Nothing staged or committed; existing tests, limits, and thresholds remain unchanged. Independent review approved the changes.

User-visible changes:

- Numeric regexes consume whole tokens without retrying suffixes, including `1.234,5%`.
- Mixed separators and repeated grouping are validated before normalization.
- Zero-prefixed fractions remain decimal. Single-comma fractions follow the requested money/percentage/duration rules.
- Malformed numbers retain raw text and an ambiguity reason, with no normalized value.
- Ambiguous or unparsed numeric text cannot cancel against different raw numeric text.
- Scaled money preserves arbitrary precision.
- Both reproduced H2 differences now report value changes, `CRITICAL`, and `needs_review=True`.

Failing tests were observed before fixes at unit and structured-job levels. Final requested command, using a fresh `PYTEST_DEBUG_TEMPROOT`, returned:

```text
551 passed in 70.22s (0:01:10)
```

The initial run encountered 43 temp-directory permission errors. All twelve 100,000-character adversarial checks passed, taking approximately 0.5–1.0 seconds each.

Three quadratic patterns remain unchanged in [layout_cleaner.py](C:/Users/Admin/contract-diff-aedd/app/extractors/layout_cleaner.py:21):

| Pattern | 4,000 characters | 8,000 characters |
|---|---:|---:|
| `PROTECTED_CONTENT` | 0.546 s | 2.195 s |
| `PAGE_SUFFIX` | 0.223 s | 0.863 s |
| `TRAILING_PAGE_NUMBER` | 0.521 s | 2.161 s |

One specification interpretation: ordinary valid duration changes retain the existing `HIGH`/`needs_review=False` policy required by existing tests. Making every valid duration change require review would need an out-of-scope policy change. Space-separated numerals also remain unsupported.

Automatic approval review rejected pytest temp-folder deletion as “blocked by policy”; `.pytest-number-safety-77b33ea4595d4775a365cc26229cd246` remains.

Frontend checks were not run. The three unchanged layout regexes remain denial-of-service risks.
AEDD-DONE