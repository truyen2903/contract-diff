## Verdict: Changes Requested

This change introduces several critical and high-severity regressions — including **silently dropped `MONEY`/`PERCENTAGE`/`DURATION` and `CROSS_REF` entities**, **scale-word loss in `entity_delta._key`**, **1000x silent normalization errors on leading-zero and full-width-zero numbers**, and **bypassed ambiguity detection on trailing-dot amounts** — and therefore cannot merge as-is.

---

## Findings: Introduced by This Change

### 1. [Critical] `DATE` followed by `MONEY`/`PERCENTAGE`/`DURATION` silently drops the amount/rate/duration
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L12), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L51-L65), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L206-L273)
- **Basis:** Traced
- **Concrete inputs:**
  - `"Từ ngày 01/01/2026, 100.000.000 đồng sẽ được thanh toán."`
  - `"15/03/2026 100 USD"` / `"15/03/2026. 100 USD"` / `"15/03/2026,100 USD"`
  - `"ngày 15 tháng 3 năm 2026. 30 ngày"` / `"15/03/2026, 5%"`
- **Expected:** Both `DATE` and `MONEY` (`"100.000.000 đồng"`, `"100 USD"`), `DURATION` (`"30 ngày"`), or `PERCENTAGE` (`"5%"`) are extracted (as in the previous version). Changing `"Từ ngày 01/01/2026, 100.000.000 đồng"` to `"Từ ngày 01/01/2026, 999.000.000 đồng"` emits a `CRITICAL` `MONEY_CHANGE` with `needs_review=True`.
- **Actual:** `_NUMBER_PART` matches `"2026,"` / `"2026."` / `"2026"` (or `"2026,100"` as a single part), and `_numeric_tokens` merges it across space/NBSP with the following number (`"2026, 100.000.000"`). Because `DATE` claims `(8, 18)` first and the merged `MONEY`/`PERCENTAGE`/`DURATION` span starts inside the date's year (`char_start=14`), `_overlaps` in `add()` (L207) and lines 244/265 **silently drops the entire numeric entity**. Comparing `100.000.000 đồng` vs `999.000.000 đồng` after the date produces zero `MONEY_CHANGE` deltas, `review_priority="MEDIUM"`, and `needs_review=False`.

### 2. [Critical] `MONEY`/`PERCENTAGE`/`DURATION` after a `CROSS_REF` silently drops the cross-reference and corrupts the amount
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L12), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L51-L65), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L218-L295)
- **Basis:** Traced
- **Concrete inputs:**
  - `"tại Điều 5, 100 USD"`
  - `"theo Điều 2. 30 ngày"`
  - `"theo khoản 1 điều 2. 5%"`
- **Expected:** Both `CROSS_REF` (`"Điều 5"`, `"Điều 2"`, `"khoản 1 điều 2"`) and the normalized `MONEY`/`DURATION`/`PERCENTAGE` entity are extracted (as in the previous version).
- **Actual:** `_numeric_tokens` merges the article number and punctuation (`"5,"`, `"2."`) with the following number into `"5, 100"` / `"2. 30"` / `"2. 5"`. Because `MONEY`/`PERCENTAGE`/`DURATION` run before `_CROSS_REF`, they claim a span starting inside `"Điều 5"` / `"Điều 2"` (and degrade the amount to `SPACE_GROUPED_NUMBER`, `value=None`), causing `_overlaps` at L287 to **silently drop the `CROSS_REF`**.

### 3. [Critical] Scale words are dropped from `entity_delta._key()` when `money_amount` is `None`
- **Location:** [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_delta.py#L18-L23), [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_delta.py#L79-L90)
- **Basis:** Traced
- **Concrete inputs:**
  - Old: `"100 000 triệu đồng"` vs New: `"100 000 tỷ đồng"` (1,000x change)
  - Old: `"1..5 đồng"` vs New: `"1..5 triệu đồng"` (1,000,000x change)
  - Old: `"1,00,000 nghìn đồng"` vs New: `"1,00,000 tỷ đồng"`
- **Expected:** `_key(old) != _key(new)`, producing a `CHANGED` delta with `is_value_changed=True`.
- **Actual:** Both entities have `money_amount=None`, `money_currency="VND"`, `money_spelled_raw=None`, and `money_numeric_raw="100 000"` (scale word is not stored on the entity dict and stripped by using `money_numeric_raw`). `_key(old) == _key(new) == ("MONEY", None, "VND", None, "100 000")`, so `pair_entities` cancels them in the exact-match loop as `FORMATTING_ONLY` with **`is_value_changed=False`** (`"FORMATTING_ONLY: 100 000 triệu đồng -> 100 000 tỷ đồng"`). In clauses containing two unparsed amounts at different scales (e.g., `"100 000 đồng"` and `"100 000 triệu đồng"`), exact cancellation can also mispair across scales.

### 4. [Critical] Leading zeroes (`"00"`) and full-width Unicode zero (`"０"`) bypass the new `!= "0"` guard
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L97), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L121), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L228-L230)
- **Basis:** Traced
- **Concrete inputs:**
  - Full-width zero (survives `unicodedata.normalize("NFC", ...)` in [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py#L98)):
    - Old: `"０.０２５%"` (`"\uff10.\uff10\uff12\uff15%"`) vs New: `"25%"`
    - Old: `"０.０２５ triệu đồng"` vs New: `"25 triệu đồng"`
    - Old: `"０.０２５ ngày"` vs New: `"25 ngày"`
    - `"０,０００,０００ USD"`
  - ASCII multi-zero integer part:
    - Old: `"00.025%"` vs New: `"25%"`
    - Old: `"00.025 triệu đồng"` vs New: `"25 triệu đồng"`
    - Old: `"00.025 ngày"` vs New: `"25 ngày"`
    - `"00,000,000 USD"` / `"00.000,50 USD"`
- **Expected:** Integer part zero is never treated as thousands grouping (H2): `"０.０２５%"` / `"00.025%"` normalize to `"0.025"` (or are marked ambiguous) and report `is_value_changed=True` against `"25%"`; `"０,０００,０００ USD"` / `"00,000,000 USD"` are rejected as malformed (`None`, `is_ambiguous=True`).
- **Actual:** `\d` matches Unicode `Nd` digits and `Decimal("００２５")` parses to `Decimal("25")`, while the new guard checks literal ASCII `!= "0"`. Both `"０"` and `"00"` pass `!= "0"`, so `"０.０２５%"`, `"00.025%"`, `"０.０２５ triệu đồng"`, and `"00.025 triệu đồng"` silently normalize to **1000x the value** (`"25"` / `"25000000"`) with `is_ambiguous=False`, and compare equal to `"25%"` / `"25 triệu đồng"` as **`FORMATTING_ONLY` (`is_value_changed=False`, `needs_review=False`, `review_priority="LOW"`)**. `"０,０００,０００ USD"` and `"00,000,000 USD"` normalize to `"0"` with `is_ambiguous=False`. *(Note: HEAD also misparsed `0.025`/`00.025`/`０.０２５`, but this change introduced the `!= "0"` guard specifically to enforce "Integer part '0' is never grouped" and left these cases broken.)*

### 5. [High] Trailing dot on single-grouped `MONEY` bypasses `GROUPING_SEPARATOR_AMBIGUOUS`
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L102-L103), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L227-L231)
- **Basis:** Traced
- **Concrete input:** Old: `"1.234. USD"` vs New: `"1234 USD"` (also `"100.000. đồng"` vs `"100.000 đồng"`).
- **Expected:** Either rejected as malformed (`money_amount=None`, `is_ambiguous=True`, consistent with `"123. USD"`, `"100.000.%"`, `"100.000. ngày"`), or at minimum flagged `GROUPING_SEPARATOR_AMBIGUOUS` just like `"1.234 USD"`, so `"1.234. USD"` does not silently equal `"1234 USD"` without review.
- **Actual:** `_decimal("1.234.")` strips the trailing dot (`raw.count(".") >= 2` is `True` and `_grouped_integer("1.234", ".")` is `True`) and returns `Decimal("1234")`. Line 227 then tests `number.count(".") == 1` against the unstripped `number` (`"1.234."`, count `2`), so `ambiguity` stays `None` and `is_ambiguous=False`. Comparing `"1.234. USD"` to `"1234 USD"` produces `FORMATTING_ONLY` (`is_value_changed=False`, `needs_review=False`, `review_priority="LOW"`), bypassing the ambiguity check applied to `"1.234 USD"`.

### 6. [High] `_grouped_integer` and single-`.` grouping allow >3-digit leading groups and leading zeroes like `"01"`
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L95-L97), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L111), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L121)
- **Basis:** Traced
- **Concrete inputs:**
  - `"1000,500.25 USD"` vs `"1000500.25 USD"`
  - `"1000.500%"` vs `"1000500%"` / `"1000.500 triệu đồng"` vs `"1000500 triệu đồng"` / `"1000.000 ngày"` vs `"1000000 ngày"`
  - `"01.234%"` vs `"1234%"` / `"01,234.50 USD"` vs `"1234.50 USD"`
- **Expected:** A leading group of 4+ digits (`"1000"`) or with a leading zero (`"01"`) is not valid thousands grouping (H2: "the other forms groups of three"): `"1000,500.25 USD"` should be malformed (`None`, `is_ambiguous=True`), and `"1000.500%"` / `"1000.500 triệu đồng"` / `"01.234%"` should not be silently multiplied by 1,000 and treated as unambiguous integers.
- **Actual:** `_grouped_integer` only checks `groups[0] != "0"` and `all(len(g) == 3 for g in groups[1:])`, and L121 only checks `integer != "0" and len(fraction) == 3`. All of the above normalize without ambiguity (`"1000500.25"`, `"1000500"`, `"1000500000000"`, `"1234"`) and compare equal (`FORMATTING_ONLY`, `is_value_changed=False`, `needs_review=False`).

### 7. [Medium] Unrelated preceding numbers with `.`/`,` or multiple spaces merge into following amounts
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L12), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L51-L56)
- **Basis:** Traced
- **Concrete inputs:** `"1. 100.000 đồng"`, `"1.1. 500.000 đồng"`, `"Năm 2026, 100.000 đồng"`, `"Đợt 1 500.000 đồng"`, `"1   500.000 đồng"` (PDF table row with index column), `"Điều 1. 100% giá trị"`.
- **Expected:** Extracts `"100.000 đồng"` (`money_amount="100000"`) / `"100%"` (`percentage_rate="100"`, `is_ambiguous=False`), without absorbing a preceding item number, sentence-ending number, or year.
- **Actual:** `_NUMBER_PART` consumes trailing `[.,]*+` (`"1."`, `"2026,"`) and `_numeric_tokens` merges across any run of `" "`/`"\u00a0"`. The entity becomes `raw_text="1. 100.000 đồng"`, `money_amount=None`, `ambiguity_reason="SPACE_GROUPED_NUMBER"`, losing normalization and producing spurious `MONEY_CHANGE` deltas on clause renumbering (`"1. 100.000 đồng"` -> `"2. 100.000 đồng"`).

### 8. [Medium] Doubled leading punctuation (`"..025%"`, `",,025 USD"`) bypasses leading-separator retention
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L61-L63)
- **Basis:** Traced
- **Concrete input:** Old: `"..025%"` vs New: `"25%"` (or `",,025 USD"` vs `"25 USD"`).
- **Expected:** Treated as malformed/ambiguous (or not silently equal to `"25%"`), consistent with `".025%"` -> `None`.
- **Actual:** Because `text[start - 2] in "_.,"` is `True`, `start -= 1` is skipped, extracting `"025%"` -> `percentage_rate="25"`, `is_ambiguous=False`, which compares equal to `"25%"` (`FORMATTING_ONLY`, `needs_review=False`). *(Tradeoff with excluding ellipses like `"Tổng:...100.000 đồng"` at [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/tests/test_number_safety.py#L174); rejecting leading-zero integers or special-casing `...` avoids this.)*

### 9. [Low] `PROTECTED_CONTENT` and `TRAILING_PAGE_NUMBER` `re.Pattern` API/pos compatibility narrowed
- **Location:** [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py#L25-L28), [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py#L40-L53)
- **Basis:** Traced
- **Concrete inputs:**
  - `layout_cleaner.PROTECTED_CONTENT.search("100 đồng", 0)` (or accessing `.match`/`.findall`/`.pattern`).
  - `layout_cleaner.TRAILING_PAGE_NUMBER.search("   Trang 1", 1)`.
- **Expected:** Behaves identically to the previous `re.Pattern` objects for `search(string[, pos[, endpos]])`.
- **Actual:**
  - `_ProtectedContent.search(self, text)` only accepts 1 argument (passing `pos`/`endpos` raises `TypeError`), and other `re.Pattern` methods/attributes are absent. For 1-argument `search(text)`, `_ProtectedContent.search(text)` is equivalent to the old regex and strictly O(n).
  - `TRAILING_PAGE_NUMBER`'s `(?<![ \t])` lookbehind checks behind `pos`, so `search("   Trang 1", 1)` returns `None` instead of matching `"  Trang 1"` at `(1, 10)`. For `pos=0` (`search(text)` and `sub("", text)`, which is how `layout_cleaner.py` calls it), both `PAGE_SUFFIX` and `TRAILING_PAGE_NUMBER` match identically to HEAD and are strictly O(n).

### 10. [Medium] Weak test coverage in `tests/test_number_safety.py`
- **Location:** [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/tests/test_number_safety.py#L26-L50), [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/tests/test_number_safety.py#L64-L185), [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/tests/test_number_safety.py#L266-L372)
- **Basis:** Traced
- **Concrete gaps:**
  - `test_seeded_entity_differential_against_head` (L266–313) only checks `{"MONEY", "PERCENTAGE", "DURATION", "DATE"}` (L278), ignoring `CROSS_REF` (misses Finding 2); its structured generator (L274–276) only emits one number+unit per string instead of `DATE` followed by `MONEY`/`PERCENTAGE`/`DURATION` (misses Finding 1); and L294–299 accepts *any* span widening whenever `., \u00a0` appears, blessing corrupted merges like `"1. 100.000 đồng"` (Finding 7).
  - `NUMBER_PAIRS` (L64–96) and `test_key_does_not_cancel_uncertain_or_unparsed_numeric_text` (L148–156) never test unparsed/space-grouped `MONEY` with differing scale words (`"100 000 triệu đồng"` vs `"100 000 tỷ đồng"` — misses Finding 3), `"1.234. USD"` vs `"1234 USD"` (misses Finding 5; L179 checks `"Giá 100.000. đồng"` without checking `is_ambiguous`), `"00.025%"` / `"０.０２５%"` (misses Finding 4), `"1000.500%"` / `"1000,500.25 USD"` (misses Finding 6), or thin/narrow-NBSP spaces (`\u2009`, `\u202f`).
  - `test_adversarial_100k_finishes_within_bound` (L26–50) only tests inputs that produce `extract_entities == []` and uses a loose 10s wall-clock cap without scaling checks; it never exercises huge valid `Decimal` inputs (`"1" * 100_000 + " tỷ đồng"`, `"0." + "0" * 100_000 + "1%"`) or adversarial shapes for `_DATE_WORDS`, `_CROSS_REF`, `_MODALITY`, or `layout_cleaner.PAGE_NUMBER` / `STRUCTURE_START` / `_PROTECTED_OTHER`'s date branch (`"1" + " " * 50_000 + "/" + " " * 50_000 + "x"`).
  - `test_spelled_money_evidence_survives_nested_parentheses` (L159–168) only uses tails `<= 18` chars and does not differentially compare `_spelled_amount` against the old regex or test realistic >24-char Vietnamese spelled amounts.

---

## Findings: Existed Before (and Incomplete Coverage of H2)

### 11. [High] Unicode thin space (`\u2009`), narrow NBSP (`\u202f`), figure space (`\u2007`), and tab (`\t`) space-grouped numbers silently compare equal
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L54), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L76), [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_delta.py#L20)
- **Basis:** Traced *(existed in HEAD; this change's H2 space-grouping fix only added `" "` and `"\u00a0"`)*
- **Concrete input:** Old: `"100\u2009000 USD"` vs New: `"200\u2009000 USD"` (or `"\u202f"`, `"\u2007"`, `"\t"`), or `"100\u2009000 USD"` vs `"0 USD"`.
- **Expected:** Space-grouped number preserves raw text, is ambiguous, not normalized, and flags a value change.
- **Actual:** `_numeric_tokens` only merges across `" \u00a0"`, splitting `"100"` and `"000"`. Both sides extract only `"000 USD"` with `money_amount="0"`, `is_ambiguous=False`, producing **zero deltas and `needs_review=False`** (or `FORMATTING_ONLY` against `"0 USD"`).

### 12. [Critical] Signs (`-` / `+` / `−`) are ignored, so sign flips silently compare equal
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L12), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L51-L65)
- **Basis:** Traced
- **Concrete input:** Old: `"Phí điều chỉnh là -100 USD"` vs New: `"Phí điều chỉnh là 100 USD"` (same for `"-5%"` vs `"+5%"`, `"−100.000 đồng"` vs `"100.000 đồng"`).
- **Expected:** `MONEY_CHANGE` / `PERCENTAGE_CHANGE` (`is_value_changed=True`, `CRITICAL`, `needs_review=True`).
- **Actual:** Both sides extract identical `"100 USD"` (`money_amount="100"`, `is_ambiguous=False`) -> zero entity deltas, `review_priority="MEDIUM"`, `needs_review=False`.

### 13. [High] Range lower bounds and upper parts of compound Vietnamese scale amounts are silently dropped
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L13-L30), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L68-L72)
- **Basis:** Traced
- **Concrete inputs:**
  - Ranges: Old `"10-20%"` vs New `"5-20%"`, `"100-200 USD"` vs `"50-200 USD"`, `"từ 100.000 đến 200.000 đồng"` vs `"từ 50.000 đến 200.000 đồng"`.
  - Compound scale: Old `"1 tỷ 500 triệu đồng"` vs New `"2 tỷ 500 triệu đồng"`.
  - Money period / prefix currencies / bare scales: `"100 USD/tháng"` vs `"100 USD/năm"`, `"$100"` vs `"$200"`, `"USD 100"` vs `"USD 200"`, `"500 triệu"` vs `"600 triệu"`.
- **Expected:** Value change detected and flagged for review.
- **Actual:** Only the trailing bound/component adjacent to the currency/unit (`"20%"`, `"200 USD"`, `"500 triệu đồng"`, `"100 USD"`) is extracted (or nothing at all for `"$100"`, `"USD 100"`, `"500 triệu"`), producing zero semantic deltas and `needs_review=False`.

### 14. [High] Spelled-amount window is truncated at 24 characters and omits `"ngàn"`/`"tỉ"`
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L46), [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L232)
- **Basis:** Traced
- **Concrete inputs:**
  - Old: `"100.000.000 đồng (Một trăm triệu đồng chẵn)"` vs New: `"100.000.000 đồng (Hai trăm triệu đồng chẵn)"` (parenthetical is 27 chars, so the 24-char slice has no `)` -> `money_spelled_raw=None`, `is_ambiguous=False` on both -> zero deltas, `needs_review=False`).
  - Old: `"100.000.000 đồng (bằng chữ: một trăm năm mươi triệu đồng)"` vs New: `"100.000.000 đồng (bằng chữ: một trăm năm mươi tỷ đồng)"` (first 24 chars of tail are identical -> identical `money_spelled_raw` -> zero `MONEY_CHANGE` deltas, downgraded from `CRITICAL` to `HIGH`).
  - `"1000 đồng (ngàn đồng)"` / `"1000000000 đồng (tỉ đồng)"` (`_NUMBER_WORD` omits `"ngàn"` and `"tỉ"`).
- **Expected:** Spelled-amount text is captured completely so numeric/spelled conflicts and spelled-amount changes produce `MONEY_CHANGE`.
- **Actual:** Truncated at 24 chars, silently dropping parenthetical spelled amounts longer than ~22 chars or making differing `"bằng chữ"` strings compare equal.

### 15. [Medium] Direct-call NFD diacritics, full-width punctuation, `VNÐ` (U+00D0), and full-width digits in `layout_cleaner`
- **Location:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L13-L48), [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py#L30-L37)
- **Basis:** Traced
- **Concrete inputs:**
  - Direct `extract_entities` / `PROTECTED_CONTENT.search` with NFD `"100.000 đo\u0302\u0300ng"` fails to match (mitigated in full jobs by NFC in [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py#L98)).
  - Survives NFC end-to-end: `"1．000 USD"` vs `"2．000 USD"` (full-width period U+FF0E -> both extract `"000 USD"` = `"0"`, zero deltas, `needs_review=False`), `"100％"` (U+FF05 -> not extracted), `"100 VNÐ"` (U+00D0 Eth -> not extracted), `"１００ đồng"` in `layout_cleaner.PROTECTED_CONTENT` (`[0-9]` only matches ASCII digits, so not protected from masking).

---

## Verified Clean / Notes

- **Regex linearity (H1):** Traced all regexes in [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py), [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_delta.py), and [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/extractors/layout_cleaner.py) (including `PAGE_SUFFIX`, `TRAILING_PAGE_NUMBER` lookbehinds, `_ProtectedContent`, `_PROTECTED_OTHER`, `PAGE_NUMBER`, `_NUMBER_PART`, `_MONEY`, `_PERCENT`, `_DURATION`, `_CROSS_REF`, `_spelled_amount`). All are linear O(n) on adversarial input.
- **`Decimal` on huge inputs:** Traced `_decimal` ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L125-L128)), exact scale shifting via `as_tuple()` ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L221-L224)), and `canonical_decimal` ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mty80d9c/app/engines/entity_extractor.py#L131-L137)). Under `MAX_TEXT_CHARS = 500_000`, `Decimal` construction, `as_tuple()`, `Decimal((sign, digits, exp + shift))`, and `format(decimal, "f")` avoid `context.prec`/`context.Emax` traps and `sys.int_max_str_digits` on 64-bit Python. *(Suspect/Low note: L224 `Decimal((sign, digits, ...))` is not wrapped in `try/except InvalidOperation` and `as_tuple()` allocates an O(n)-element Python tuple on direct calls with huge scaled numbers; adding a regression test with `"1" * 100_000 + " tỷ đồng"` and `"0 triệu đồng"` is recommended.)*

AEDD-DONE
