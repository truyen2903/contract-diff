Implemented the linear review guard, date/duration warnings, Vietnamese labels, and `b3-priority-v2`. Guard flags preserve priority and semantic signals.

Test-first verification completed. Full backend pytest output:
```text
1053 passed in 79.69s (0:01:19)
```
Used an external temporary root and `-p no:cacheprovider`.

Only existing expectation changed: `tests/test_review_priority.py` date-change test, `needs_review: False → True`, justified by business rule 2. Added the date-warning assertion; priority remains `HIGH`.

Nothing staged or committed. Frontend test added but npm checks left to the architect as requested; frontend validation and independent approval remain pending.

AEDD-DONE