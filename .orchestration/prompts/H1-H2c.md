Round three of the number-safety fix. Two rounds of patching regexes each introduced new
silent losses, so the architect changes the design. Obey .orchestration/architecture.md.
Read .orchestration/reviews/H-R-agy.md (the independent review that rejected round two).
Edit only: app/engines/entity_extractor.py, app/engines/entity_delta.py,
app/extractors/layout_cleaner.py, tests/test_number_safety.py. Do not commit or stage. Do
not change other existing tests. Failing test first.

Design to implement:
1. Recognise DATE and CROSS_REF spans first. Numeric scanning for money, percentage and
   duration treats those spans as hard barriers: a number token never starts inside one,
   never merges across one, and an amount next to one is never dropped, nor is the
   cross-reference.
2. One explicit linear tokenizer produces number tokens: ASCII digit groups joined by single
   "." or ",". No regex stacking.
3. Space grouping (space, U+00A0, U+2007, U+2009, U+202F, tab: exactly one) merges only when
   the first group is 1-3 digits without separator and without leading zero and every
   following group is exactly three digits, optionally ending in one "," or "." fraction.
   Never merge across punctuation or two or more spaces. A merged token is ambiguous, keeps
   raw text and is not normalised. Where merging is not allowed, extract the last token as
   before; never drop it.
4. Grouping validity: leading group 1-3 digits without leading zero; "0", "00", "01" are
   never grouped (an integer part with a redundant leading zero is ambiguous). A trailing
   separator before the unit ("1.234. USD") keeps the same ambiguity flag as without it.
   Doubled separators before digits (other than an ellipsis of three or more dots) are
   ambiguous. Non-ASCII digits or full-width punctuation adjacent to a number: keep the raw
   text, ambiguous, never normalised.
5. The comparison key of an unnormalised or ambiguous amount includes the whole raw number
   AND the scale word, currency/unit and sign. Two such entities are equal only if all match.
6. A sign ("-", "−", "+") directly before a number and not part of a range or list marker is
   part of the value; "-100" and "100" differ. For a range "a-b" or "a - b" with one unit,
   keep today's extraction of b and additionally make a change of a visible: either extract
   it or include the range raw text in b's comparison key.
7. Linear time on all adversarial families already tested, plus valid huge amounts
   ("1"*100000 + " tỷ đồng") without exception.

Tests: every concrete input in findings 1-8, 11 and 12 and the range part of 13, end to end
through app.core.jobs.compare_structured_texts, asserting the deltas (not only
needs_review). Extend the differential test: include CROSS_REF, put dates, cross-references,
item numbers, years and punctuation before amounts, and do not accept span widening as a
category by default. Also fix test weaknesses listed in finding 10 where they concern this.

Out of scope (record, do not fix): compound scales ("1 tỷ 500 triệu"), prefix currencies,
bare scales without currency, spelled-amount window (finding 14), finding 15.

Run: C:/Users/Admin/contract-diff/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
with PYTEST_DEBUG_TEMPROOT set to a new directory outside this repository; report the real
output and any behaviour you could not satisfy.
