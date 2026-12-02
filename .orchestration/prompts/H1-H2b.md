Your previous H1/H2 change (see the current git diff) is REJECTED by the architect. Obey
.orchestration/architecture.md. Edit only: app/engines/entity_extractor.py,
app/engines/entity_delta.py, app/extractors/layout_cleaner.py, tests/test_number_safety.py.
Do not commit or stage. Do not change existing tests. Failing test first. Do not describe
any review of your own as independent; another agent reviews this.

1. Regression, silent loss of entities. The lookbehind `(?<![\w.,])` drops numbers that
   HEAD extracted. All of these must again yield the same entity and value as at HEAD:
   "Giá là100.000 đồng.", "Giá,100.000 đồng.", "Tổng:...100.000 đồng", "Mức phạt.5% giá trị",
   "giá USD100 USD", "chậm30 ngày", "từ.15/03/2026", "Giá 100.000. đồng" (value 100000).
   "Mục1.100% giá trị" must again be extracted (never silently dropped).
   A number may only be refused as a start position when it is the continuation of a
   numeric token (preceded by a digit, or by digit + one separator). Note that a body like
   `\d[\d.,]*+` with such a lookbehind is still quadratic on "1..1..1..": the body must not
   run across doubled separators. Add that family to the adversarial test.
   Then write a differential test: generate several thousand short strings with a fixed seed
   from digits, separators, spaces, Vietnamese words, units, currencies and brackets; compare
   with a copy of HEAD's patterns kept inside the test. Every difference must fall in an
   explicitly listed, justified category; no entity HEAD found may disappear.
2. Existing silent error you must now fix: "Giá 100 000 đồng." -> "Giá 200 000 đồng." both
   parse "000 đồng" = 0, so no change is reported. Space-grouped digits (including
   non-breaking space) before a unit or currency must not be normalised to the last group:
   keep the whole raw number, mark it ambiguous with a reason, and report a differing pair as
   a value change that needs review. Apply to money, percentage and duration.
3. H1 is incomplete: PROTECTED_CONTENT, PAGE_SUFFIX and TRAILING_PAGE_NUMBER in
   layout_cleaner.py are still quadratic. Make them linear with matching behaviour
   unchanged. Prove that with a seeded differential test against copies of the HEAD patterns
   (same match/no-match, same span, same groups) and adversarial timing tests (digit runs,
   "1." runs, space and tab runs, long non-matching lines) at 100,000 characters.
4. Review every other regular expression applied to document text in app/ for super-linear
   behaviour, measure the suspicious ones, and report the numbers (edit only allowed files).

Run: C:/Users/Admin/contract-diff/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
with PYTEST_DEBUG_TEMPROOT set to a new directory OUTSIDE this repository, and report the
real output.
