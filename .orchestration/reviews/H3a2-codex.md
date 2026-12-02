Fixed G1 and G2 in the two allowed files. Negation signatures and standalone number words now trigger review; delta masking, linear complexity, priority, and `semantic_signals` are preserved.

End-to-end test-first results:
```text
18 failed, 38 passed in 0.88s
56 passed in 0.71s
```

Full backend suite, using the specified Python, `-p no:cacheprovider`, and an external `PYTEST_DEBUG_TEMPROOT`:
```text
1075 passed in 79.05s (0:01:19)
```

Existing expectation changed: `"một, hai" → "ba, bốn"` now expects `[NUMBER]` instead of `[]`, as required by G2.

Nothing staged or committed. Frontend checks skipped; independent architect review remains pending.

AEDD-DONE