Narrow fourth round of the number-safety fix. Read .orchestration/reviews/H-R2-agy.md.
Obey .orchestration/architecture.md. Edit only app/engines/entity_extractor.py,
app/engines/entity_delta.py, tests/test_number_safety.py. Do not commit or stage. Failing
test first, end to end through app.core.jobs.compare_structured_texts, asserting deltas.
Fix findings N1-N5 and correct one architect error:

- N6 was caused by the architect's rule 4. Corrected rule: a leading zero is ambiguous only
  when the number contains a separator or space grouping (00.025, 01.234, 00,000,000), or is
  all zeros with more than one digit. Plain "01".."09" (and "05 ngày làm việc", "05%") parse
  as before the change, unambiguous.
- N1: a sign is unary only at start of text, after whitespace or opening/delimiter
  punctuation with no space between sign and number. Never directly after a digit, letter,
  "%", closing bracket or a DATE/CROSS_REF span. "5%-8%" and "5% - 8%" must compare equal.
- N2: ranges also with U+2013, U+2014 and the word "tới".
- N3: never drop a leading space group when what follows starts with "000" or is non-ASCII.
  For mixed space plus several separator groups ("1 500.000.000") keep the whole raw text
  ambiguous when it follows no ordinal label.
- N4: node text before body_offset is a barrier. An ordinal label (đợt, lần, kỳ, mục, tháng,
  quý, năm, khoản, điểm, điều, giai đoạn, bước, phụ lục, số; case-insensitive) followed by a
  short integer is never merged into the following amount, neither by space grouping nor as a
  range.
- N5: use decimal digits only (str.isdecimal), not str.isdigit.
Also N7.1: for PERCENTAGE only, a single "." followed by three digits must be flagged
ambiguous (keep raw text), so "1.025%" never silently equals "1025%".

Run: C:/Users/Admin/contract-diff/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
with PYTEST_DEBUG_TEMPROOT outside this repository; report the real output.
