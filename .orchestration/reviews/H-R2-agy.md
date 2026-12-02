Waiting for the workspace file finder subagent to report the files under `.orchestration/`, `app/`, and `tests/`.
## Verdict: **REJECTED — changes required**

The new architecture (barrier-first `DATE`/`CROSS_REF` extraction, explicit linear scanner, fixed-point exponent scaling, expanded `_key`, linear `layout_cleaner.py` patterns) resolves most round-two defects and introduces no exceptions, super-linear blowups, or `own_text` offset mismatches. However, several correctness bugs remain — including silent "no change" gaps on en-dash/`tới` ranges and malformed space-grouped tails, a bidirectional sign/range-hyphen bug (including the `"5%-8%"` item), heading/label merging, and Unicode superscript false positives.

> **Workspace note:** `.orchestration/reviews/H-R-agy.md` is not present in this review workspace (`C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il`), so earlier finding numbers below are mapped from [H1-H2c.md](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/.orchestration/prompts/H1-H2c.md) and the finding annotations in [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/tests/test_number_safety.py#L459-L530).

---

## 1. Status of Earlier Findings (1–8, 11, 12, Range Part of 13)

| Earlier finding | Status | Notes |
|---|---|---|
| **1 & 2** — `DATE` / `CROSS_REF` barriers before amounts | **MOSTLY FIXED** | `DATE` and `CROSS_REF` now run first and form hard barriers ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L272-L291)). **Remains:** (a) heading/clause prefixes before `body_offset` are not barriers (Finding N4 below); (b) a hyphen directly after a barrier (`"01/01/2026-100 USD"`, `"Điều 1-100 USD"`) is read as a negative sign (Finding N1). |
| **3** — Ambiguous/unparsed `_key` drops scale word | **FIXED** | [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_delta.py#L15-L30) keeps the full raw number, sign, range, and scale word in `_key` while still folding currency aliases. |
| **4** — Non-ASCII digits & redundant leading zeros (`０.０２５`, `00.025`, `00,000,000`) | **MOSTLY FIXED** | [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L162-L165) keeps them unnormalised and ambiguous. **Remains:** (a) non-ASCII/full-width chars inside the second group of a space-grouped number drop the leading group (Finding N3); (b) `.isdigit()` misfires on superscripts like `m²` (Finding N5); (c) ungrouped `"01 năm"` / `"05 ngày"` now triggers widespread `needs_review` (Finding N6). |
| **5** — Trailing separator loses grouping ambiguity (`"1.234. USD"`) | **MOSTLY FIXED** | [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L160-L161) and [L302-L309](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L302-L309) preserve `GROUPING_SEPARATOR_AMBIGUOUS` on dot-grouped integers with a trailing dot. **Remains:** a trailing dot after a *space*-grouped integer (`"100 000. USD"`) breaks grouping and drops the leading group (Finding N3). |
| **6** — Invalid grouping widths (`1000,500.25`, `1000.500`), leading zero (`01.234`), doubled leading separators (`..025`, `,,025`) | **FIXED** | Handled by `_grouped_integer` ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L148-L152)), `_decimal` ([L162-L184](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L162-L184)), and prefix stripping ([L66-L70](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L66-L70)). (Trade-off noted in Section 3 for `"1000.000 đồng"`.) |
| **7** — Space grouping merging across punctuation, 2+ spaces, years, item numbers | **PARTIALLY FIXED** | Punctuation, 2+ spaces, years (`2026,`), `0`/`00`/`01`/`1000`, and `"Đợt 1 "` are fixed. **Remains:** [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L106) hardcodes only `"đợt"`, so `"Lần 1 500.000 đồng"`, `"Kỳ 1 500.000 đồng"`, `"Mục 1 500.000 đồng"`, `"Tháng 1 500.000 đồng"`, `"Khoản 1 500.000 đồng"`, `"ĐIỀU 1 500.000 ĐỒNG"` still merge (Finding N4). |
| **8** — Unicode grouping spaces (`\u2009`, `\u202f`, `\u2007`, `\t`) | **FIXED** | `_GROUP_SPACES` ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L11)) includes all six spaces. |
| **11 & 12** — Signs (`-`, `−`, `+`), full-width `．，` / non-ASCII digits, huge valid amounts | **PARTIALLY FIXED** | Huge valid amounts (`"1"*100000 + " tỷ đồng"`) via exponent shift ([entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L298-L299)) and standalone full-width `1．000` / `1，000` / `1０0` are **FIXED**. **Remains:** sign attachment ([L71-L75](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L71-L75)) fails in both directions (Finding N1), and space-grouped + full-width/non-ASCII drops the first group (Finding N3). |
| **13 (range part)** — `"a-b"`, `"a - b"`, `"a đến b"` | **PARTIALLY FIXED** | ASCII `-`, `−`, and `đến` with one unit now detect changes to `a`. **Remains:** en-dash `–` (`U+2013`) and `"tới"` silently report no change (Finding N2); tight two-unit ranges like `"5%-8%"` misread `b` as negative (Finding N1); item/heading dashes (`"Đợt 1 - 500.000 đồng"`, `"Điều 1 - 100.000 đồng"`) falsely widen into ranges (Finding N4). |
| *(10 — test weaknesses)* | **MOSTLY FIXED** | End-to-end `compare_structured_texts` tests now assert actual deltas and schema validity, and differential/scaling tests were strengthened; remaining blind spots are noted in Finding N7. |

---

## 2. New and Remaining Defects (Must-Fix & Common-Noise Findings)

### N1. Bidirectional sign/range-hyphen bug — including the known `"5%-8%"` item (**HIGH**)
- **Location:** [app/engines/entity_extractor.py:71-75](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L71-L75) and [app/engines/entity_extractor.py:120-121](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L120-L121)
- **Root cause:** Line 74 attaches `"-"` / `"−"` whenever `previous_end == left or between.strip()`, without checking what character immediately precedes the hyphen, and refuses to attach `"-"` whenever `between` is whitespace-only. This fails in both directions:
  1. **Range/separator hyphen misread as a negative sign (judgment on `"5%-8%"`: must fix):**
     - **Inputs:** `"5%-8%"`, `"100 USD-200 USD"`, `"100.000 đồng-200.000 đồng"`, `"100.000đ-200.000đ"`, `"30 ngày-60 ngày"`, `"01/01/2026-100 USD"`, `"Điều 1-100 USD"`, `"Gói A-100 USD"`.
     - **Behavior:** Because `between` contains `"%"`, `" USD"`, `" đồng"`, `" ngày"`, `"Gói A"` (truthy `.strip()`), or `previous_end == left` right after a `DATE`/`CROSS_REF` barrier, the second value absorbs `"-"` and becomes `raw_text="-8%"`, `"-200 USD"`, `"-60 ngày"`, `"-100 USD"` with `value=None`, `is_ambiguous=True`, `ambiguity_reason="SIGNED_NUMBER"`.
     - **Impact:** Directly violates rule 6 of [H1-H2c.md](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/.orchestration/prompts/H1-H2c.md#L29); flags unchanged clauses containing tight hyphenated ranges with `AMBIGUOUS_ENTITY` / `HIGH` / `needs_review=True`; and turns a whitespace-only edit (`"5%-8%"` → `"5% - 8%"`, or `"100 USD-200 USD"` → `"100 USD - 200 USD"`) into a **false `CRITICAL` value change** (`-8%` → `8%`).
     - Also affects `"100 triệu-200 triệu đồng"` vs `"50 triệu-200 triệu đồng"`: `"100 triệu"` has no currency (bare scale is out of scope), and `"-200 triệu đồng"` is misread as `SIGNED_NUMBER`, leaving identical entities on both sides (zero `MONEY_CHANGE` delta).
  2. **True unary minus after a preceding number misread as a range hyphen (loses the minus sign):**
     - **Inputs:** `"Đợt 2 -100 USD"`, `"Mục 1. -100 USD"`, `"1. -100.000 đồng"`, `"Năm 2026 -5%"`.
     - **Behavior:** `between` is `" "` (`between.strip() == ""`), so line 74 skips `start -= 1`; then line 120 sees `text[previous[1]:start].strip() == "-"` and widens `start` to the preceding item/clause/year number.
     - **Impact:** Produces `raw_text="2 -100 USD"`, `money_amount="100"` (**positive**, unlike `"Đợt 2 +100 USD"` which gives `money_amount=None`, `SIGNED_NUMBER`), `ambiguity_reason="RANGE_NUMBER"`. Renumbering `"1. -100.000 đồng"` → `"2. -100.000 đồng"` alongside any body edit also triggers a false `CRITICAL` `MONEY_CHANGE`.
- **Fix direction:** Determine unary sign from the character immediately preceding the sign (start of text, whitespace, or opening/delimiter punctuation like `([{:;,=`), never immediately after `%`, alphanumerics, closing brackets, or a barrier; and distinguish `"a - b"` / `"a-b"` from `"item -b"` (space before `-` with no space after `-`).

---

### N2. Silent "no change" on en-dash (`–`, `U+2013`) and `"tới"` ranges (**CRITICAL**)
- **Location:** [app/engines/entity_extractor.py:120](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L120)
- **Concrete inputs:**
  - `"10–20%"` vs `"5–20%"` (en-dash `U+2013`)
  - `"100 – 200 USD"` vs `"50 – 200 USD"` (en-dash `U+2013`, routinely auto-inserted by MS Word in Vietnamese contracts)
  - `"từ 100 tới 200 USD"` vs `"từ 50 tới 200 USD"`
- **Behavior:** Line 120 checks only `("-", "−", "đến")`. Only the upper bound (`"20%"`, `"200 USD"`) is extracted on both sides, unambiguous and identical. `pair_entities` returns `[]` (no `PERCENTAGE_CHANGE` / `MONEY_CHANGE` delta) and `classify_pair` returns `MEDIUM` / `TEXT_EDIT` with **`needs_review=False`**.
- **Impact:** Silent "no change" on a changed contract range bound — worst-case failure under the overriding rule.

---

### N3. Leading group silently dropped when a space-grouped number ends in trailing punctuation or contains non-ASCII/full-width characters (**HIGH**)
- **Location:** [app/engines/entity_extractor.py:87-94](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L87-L94)
- **Concrete inputs:**
  - `"100 000. USD"` vs `"200 000. USD"` (intersection of rules 3 & 4)
  - `"100 000 000. USD"` vs `"200 000 000. USD"`
  - `"100 ０00 USD"` vs `"200 ０00 USD"` (full-width digit in second group)
  - `"100 000．50 USD"` vs `"200 000．50 USD"` (full-width dot in second group)
  - `"100 000.000,50 đồng"` vs `"200 000.000,50 đồng"` (PDF/OCR space replacing one dot in a Vietnamese amount)
  - `"1 500.000.000 đồng"` vs `"2 500.000.000 đồng"` (mixed space + multi-dot grouping)
- **Behavior:** Because `following` rejects trailing dots (`"".isdigit()` is `False`), non-ASCII digits/separators (`isascii()` is `False`), and `len(groups) > 2`, the leading `"100"` / `"200"` (or `"1"` / `"2"`) is yielded without a unit and discarded.
  - For the first five pairs, both sides extract identical `raw_text` (`"000. USD"`, `"０00 USD"`, `"000．50 USD"`, `"000.000,50 đồng"`) with `money_amount=None` → **`pair_entities` emits zero `MONEY_CHANGE` deltas** (only `HIGH` via `AMBIGUOUS_ENTITY`, never `CRITICAL` and no delta shown).
  - For `"1 500.000.000 đồng"` vs `"2 500.000.000 đồng"`, both sides extract unambiguous `"500.000.000 đồng"` (`500000000 VND`) → **zero `MONEY_CHANGE` deltas and `needs_review=False`** (note: fixing mixed space+multi-dot requires care not to re-introduce ordinal merging like `"Lần 1 500.000.000 đồng"`, whereas `"000."`, `"０00"`, `"000．50"`, and `"000.000,50"` all start with `"000"` or non-ASCII and cannot be standalone amounts after an item number).

---

### N4. Heading/clause numbers before `body_offset` and non-`"đợt"` Vietnamese labels merge into following amounts (**HIGH**)
- **Location:** [app/engines/entity_extractor.py:106](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L106), [L120-L121](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L120-L121), [L277](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L277), [L290-L291](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L290-L291)
- **Concrete inputs:**
  1. **Before `body_offset` (structural labels):**
     - Article node `"Điều 1 - 100.000 đồng"` (`body_offset=9`) → `_CROSS_REF` skips `"Điều 1"`, `_numeric_tokens` still starts at `0`, so `_number_matches` extracts `raw_text="1 - 100.000 đồng"` (`char_start=5 < body_offset`, `RANGE_NUMBER`, `is_ambiguous=True`).
     - Clause node `"Khoản 1 - 30 ngày"` (`body_offset=10`) → `raw_text="1 - 30 ngày"` (`char_start=6`, `RANGE_NUMBER`).
     - Clause node `"1. - 100.000 đồng"` (`body_offset=3`) → `raw_text="1. - 100.000 đồng"` (`char_start=0`, `RANGE_NUMBER`).
     - All-caps article node `"ĐIỀU 1 500.000 ĐỒNG"` (`body_offset=7`) → `raw_text="1 500.000 ĐỒNG"` (`char_start=5`, `SPACE_GROUPED_NUMBER`, `money_amount=None`).
  2. **Common Vietnamese labels inside clause bodies:**
     - `"Lần 1 500.000 đồng"`, `"Kỳ 1 500.000 đồng"`, `"Mục 1 500.000 đồng"`, `"Tháng 1 500.000 đồng"`, `"Quý 1 500.000 đồng"`, `"Khoản 1 500.000 đồng"`, `"Giai đoạn 1 500.000 đồng"` → because line 106 only exempts `"đợt"`, all merge into `"1 500.000 đồng"` (`SPACE_GROUPED_NUMBER`, `money_amount=None`, `is_ambiguous=True`).
     - `"Đợt 1 - 500.000 đồng"`, `"Giai đoạn 1 - 30 ngày"`, `"Lần 1 - 30%"` → line 120 merges them into `"1 - 500.000 đồng"`, `"1 - 30 ngày"`, `"1 - 30%"` (`RANGE_NUMBER`, `is_ambiguous=True`).
- **Impact:** Common in normal Vietnamese contracts. Causes spurious `AMBIGUOUS_ENTITY` / `HIGH` / `needs_review=True` on unchanged clauses, and **false `CRITICAL` `MONEY_CHANGE` / `PERCENTAGE_CHANGE` (`is_value_changed=True`)** on renumbering (`"Lần 1 500.000 đồng"` → `"Lần 2 500.000 đồng"`, `"Đợt 1 - 500.000 đồng"` → `"Đợt 2 - 500.000 đồng"`, `"Điều 1 - 100.000 đồng ..."` → `"Điều 2 - 100.000 đồng ..."` with any body edit) or synonym changes (`"Đợt 1 500.000 đồng"` → `"Lần 1 500.000 đồng"`).
- **Fix direction:** Treat `(0, body_offset)` as a barrier for `_numeric_tokens` (just as `_CROSS_REF` already starts at `body_offset`), and generalize the ordinal-label guard beyond `"đợt"` (and apply it to both space-grouping and range-widening).

---

### N5. `.isdigit()` matches Unicode superscripts/circled digits (`m²`, `m³`, `¹`, `①`) (**MEDIUM**)
- **Location:** [app/engines/entity_extractor.py:54](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L54) and [app/engines/entity_extractor.py:61](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L61)
- **Concrete inputs:**
  - `"Giá thuê 10 USD/m² tháng đầu tiên"` → extracts bogus `DURATION` (`raw_text="² tháng"`, `duration_value=None`, `is_ambiguous=True`, `INVALID_NUMBER_FORMAT`)
  - `"100.000 đồng/m² năm đầu"` → bogus `DURATION` (`raw_text="² năm"`)
  - `"diện tích 500 m² ngày bàn giao"` → bogus `DURATION` (`raw_text="² ngày"`)
  - `"tính theo m² đồng loạt tăng"` → bogus `MONEY` (`raw_text="² đồng"`)
- **Root cause:** Python's `str.isdigit()` returns `True` for Unicode category `No` (superscripts `²³¹⁰`, circled `①`), whereas regex `\d` and `str.isdecimal()` match only Unicode `Nd` decimal digits (ASCII `0-9`, full-width `０-９`, Arabic-Indic `٠-٩`, etc.).
- **Impact:** Lease, real-estate, and construction contracts frequently use `m²`/`m³` before time words (`đồng/m² tháng`, `USD/m² năm`, `m² ngày`). Each occurrence produces a phantom ambiguous entity and flags even unchanged clauses as `HIGH` / `needs_review=True`. Switching `.isdigit()` to `.isdecimal()` in `_number_parts` fixes this cleanly while keeping full-width and non-ASCII decimal digits (`０-９`, etc.) covered.

---

### N6. Common Vietnamese contract noise: ungrouped zero-padded numbers (`"01 năm"`, `"05 ngày làm việc"`) (**MEDIUM — spec trade-off to report**)
- **Location:** [app/engines/entity_extractor.py:164](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L164)
- **Concrete inputs:** `"01 năm"`, `"03 tháng"`, `"05 ngày làm việc"`, `"07 ngày"`, `"02 giờ"`, `"05%"`.
- **Behavior:** Follows [H1-H2c.md](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/.orchestration/prompts/H1-H2c.md#L21-L22) rule 4 literally ("an integer part with a redundant leading zero is ambiguous"), returning `value=None`, `is_ambiguous=True`, `INVALID_NUMBER_FORMAT`.
- **Impact:** Zero-padding single-digit durations (`01`–`09`) is ubiquitous in normal Vietnamese legal drafting. Compared to HEAD (which parsed `"05 ngày làm việc"` cleanly as `5 DAY`), every unchanged clause with `"01 năm"` / `"05 ngày làm việc"` / `"03 tháng"` now loses its normalized duration value and triggers `AMBIGUOUS_ENTITY` / `HIGH` / `needs_review=True`. Worth confirming whether the architect wants redundant leading zeros restricted to separated/grouped numbers (`00.025`, `01.234`, `00,000,000`) and all-zero multi-digit integers (`00`), rather than plain `01`–`09`.

---

### N7. Minor issues & test blind spots (**LOW**)
1. **3-decimal dot percentages (`"1.025%/ngày"` vs `"1025%/ngày"`):** [entity_extractor.py:181](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L181) and [L326-L329](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L326-L329) parse `"1.025%/ngày"` as `1025` with `is_ambiguous=False` (inherited from HEAD's Vietnamese dot-grouping rule), so `"1.025%/ngày"` vs `"1025%/ngày"` silently reports `FORMATTING_ONLY` / `needs_review=False`. Worth noting for `PERCENTAGE` specifically, where 3-decimal interest rates (`1.025%`, `1.125%`) occur far more often than 1000%+ rates.
2. **4+ leading digits with `.000` (`"1000.000 đồng"` vs `"1000 đồng"`):** Under rule 4 (`1 <= len(groups[0]) <= 3`), [entity_extractor.py:181-184](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L181-L184) and [L305-L309](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L305-L309) parse `"1000.000 đồng"` as unambiguous `1000 VND`, silently equating it to `"1000 đồng"` (`needs_review=False`) even though `"1000.000 đồng"` in a Vietnamese contract is commonly a missing-dot typo for `1.000.000 đồng`.
3. **Direct `body_offset` boundary for `CROSS_REF`:** [entity_extractor.py:278](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/app/engines/entity_extractor.py#L278) changed `_CROSS_REF.finditer(text[reference_start:])` to `_CROSS_REF.finditer(text, reference_start)`. For `CompactNode` objects built via `body_start()`, `text[reference_start - 1]` cannot be `\w` when `text[reference_start]` is `\w`, so production nodes are unaffected, but a direct `extract_entities({"own_text": "abcĐiều 2", "body_offset": 3})` call now drops `"Điều 2"` because `\b` sees `'c'`.
4. **Differential test blind spots ([test_number_safety.py:277-300](file:///C:/Users/Admin/AppData/Local/Temp/aedd-ym32m4il/tests/test_number_safety.py#L277-L300)):** `contiguous` allows leading `[-−+]?` without verifying the hyphen wasn't a range hyphen after a unit, so the differential test silently passes `"5%-8%"` as `CONTIGUOUS_NUMBER_RETAINED`. The generator also omits `"–"`, `"đến"`, `"tới"`, non-`"đợt"` labels (`"Lần 1 "`, `"Kỳ 1 "`), `"Đợt 1 - "`, `m²`, and `body_offset > 0` nodes.

---

## 3. Verification of Required Checklist Items

- **Missing amounts / cross-references vs original code:** No unintended complete drop of amounts or `CROSS_REF`s in production nodes, *except* the leading-group drops in Finding N3 (`"100 000. USD"`, `"100 ０00 USD"`, `"100 000．50 USD"`, `"1 500.000.000 đồng"`) and the minor non-`body_start` `CROSS_REF` `\b` edge case in N7.3.
- **Two different amounts comparing equal:** **Yes** — Findings N2 (`"10–20%"` vs `"5–20%"`, `"100 – 200 USD"` vs `"50 – 200 USD"`, `"từ 100 tới 200 USD"` vs `"từ 50 tới 200 USD"`), N3 (`"100 000. USD"` vs `"200 000. USD"`, `"100 ０00 USD"` vs `"200 ０00 USD"`, `"1 500.000.000 đồng"` vs `"2 500.000.000 đồng"`), plus N7.1/N7.2.
- **False "value changed" between identical text:** None on strictly identical text `compare_structured_texts(X, X)`; **yes** on whitespace-only / renumbering / label-synonym edits around unchanged amounts in Findings N1 (`"5%-8%"` → `"5% - 8%"`) and N4 (`"Lần 1 500.000 đồng"` → `"Lần 2 500.000 đồng"`, `"Đợt 1 - 500.000 đồng"` → `"Đợt 2 - 500.000 đồng"`, `"Điều 1 - 100.000 đồng ..."` → `"Điều 2 - 100.000 đồng ..."`).
- **Exceptions:** None found (checked index bounds, `Decimal` exponent shifts on 100k-digit numbers and `0 triệu đồng`, `canonical_decimal` vs `^\d+(?:\.\d+)?$`, dict lookups, and multi-segment `_evidence`).
- **Super-linear behaviour:** None found across `entity_extractor.py`, `entity_delta.py`, and `layout_cleaner.py` (including `_number_parts`, `_numeric_tokens` backward word scan, `_number_matches`, `_spelled_amount`, `PAGE_SUFFIX`, `TRAILING_PAGE_NUMBER`, and `_ProtectedContent`).
- **Offsets matching `own_text`:** `entity.raw_text == own_text[char_start:char_end]` and `0 <= char_start < char_end <= len(own_text)` hold everywhere; however, Finding N4 allows `char_start` to reach backwards before `node["body_offset"]` into heading/clause numbering.

AEDD-DONE
