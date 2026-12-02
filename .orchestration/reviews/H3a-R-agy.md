### Verification Scope & What Could Not Be Run

- **Ran directly (Python 3.12, read-only `python -B`):** `pytest` on [test_review_priority.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_review_priority.py), [test_semantic_stage.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_semantic_stage.py), [test_alignment_schema.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_alignment_schema.py), [test_entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_entity_extractor.py), and [test_entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_entity_delta.py) (all passed). Verified all concrete examples below end-to-end through `parse_contract_text` → `build_result` → `StructuredComparisonResponse.model_validate` (identical to `compare_structured_texts` in [jobs.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/core/jobs.py#L65-L78)), plus direct calls and 10k/100k timing benchmarks on [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py).
- **Could not run:**
  - `pytest tests/test_change_guard.py` (and other suites importing `app.core.jobs` / `pdf_extractor`) failed at collection because system Python lacks `pdfplumber` and the project venv (`C:/Users/Admin/contract-diff/.venv/Scripts/python.exe`) is outside this read-only sandbox; `tests/fixtures/` is also absent in this snapshot.
  - Frontend tests (`vitest`) could not run because `frontend/node_modules` is absent; frontend changes were verified by code inspection of [semanticStage.ts](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/frontend/src/semanticStage.ts#L13-L20), [semanticStage.test.tsx](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/frontend/src/semanticStage.test.tsx#L24-L29), [AnalysisPanel.tsx](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/frontend/src/components/AnalysisPanel.tsx#L8), and [report.ts](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/frontend/src/report.ts#L36).

---

### Findings

1. **BLOCKING — Negation signatures strip numeric tokens and `_TOKEN`'s `\b` drops letters next to digits/underscores, letting moved or attached negations pass silently.**
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L41-L43), `words = [token.group() for token in tokens if not token.group()[0].isdecimal()]` discards every numeric token before constructing `(prev, negation, next_two)`.
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L7), `_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|\b[^\W\d_]+\b")` uses `\b`, which fails at letter–digit and letter–`_` boundaries (since `\d` and `_` are `\w`), silently dropping words/negations adjacent to digits or underscores.
   - [test_change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py#L119) explicitly asserts `("không 17", "17 không", [])`, locking in the digit-stripping defect against H3a2 G1 ("word tokens being the guard's own tokens").
   - **Verified silent passes (`needs_review=False`, `warnings=[]`, `entity_deltas=[]`, wrapped in `TEMPLATE`):**
     - Old: `Đợt 1 không thanh toán, Đợt 2 thanh toán` → New: `Đợt 1 thanh toán, Đợt 2 không thanh toán` (`1`/`2` stripped; both yield `('đợt', 'không', ('thanh', 'toán'))`).
     - Old: `100 USD không được hoàn lại, 200 USD được hoàn lại` → New: `100 USD được hoàn lại, 200 USD không được hoàn lại` (unchanged entities produce no deltas; stripping `100`/`200` leaves `('usd', 'không', ('được', 'hoàn'))` on both sides).
     - Old: `Lô A1 không được giao, Lô B1 được giao` → New: `Lô A1 được giao, Lô B1 không được giao` (`A`/`B` dropped by `\b`, `1` stripped from `words`).
     - Old: `bên A không_được bán` → New: `bên A được bán`, and Old: `bên A không10 lần giao hàng` → New: `bên A 10 lần giao hàng` (`không` dropped completely by `\b`).
   - **Fix:** Compute negation signatures over the full `tokens` sequence (do not strip numeric tokens), replace `\b[^\W\d_]+\b` with `(?<![^\W\d_])[^\W\d_]+(?![^\W\d_])`, and update [test_change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py#L119).

2. **BLOCKING — Blanking `FORMATTING_ONLY` delta entities erases position and legal modality distinctions, hiding swapped values and prohibition-vs-exemption / negation-word changes.**
   - [compact_alignment.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/compact_alignment.py#L162-L167) passes every delta entity (including `FORMATTING_ONLY` pairs with `is_value_changed=False`) to [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L21-L37), which blanks them to spaces.
   - Because [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/entity_delta.py#L81-L92) cancels equal normalized values *regardless of position* and emits `FORMATTING_ONLY` (`review_priority="LOW"`, `needs_review=False`), swapping two values where even one changes format vanishes completely.
   - Because [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/entity_extractor.py#L41) and [entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/entity_delta.py#L33-L34) collapse prohibitions (`không được`, `không có quyền`) and exemptions/deferrals (`không phải`, `không cần phải`, `không có nghĩa vụ`, `chưa phải`, `được miễn`) into one `PROHIBITION_EXEMPTION` group, switching between them emits `FORMATTING_ONLY` (`LOW`, `needs_review=False`), and `change_guard` blanks both sides so the negation change is never caught.
   - **Verified silent passes (`review_priority="LOW"`, `needs_review=False`, `warnings=[]`):**
     - Swapped duration/money/date/percentage with formatting difference:
       - Old: `Bên A giao trong 05 ngày, Bên B giao trong 30 ngày` → New: `Bên A giao trong 30 ngày, Bên B giao trong 5 ngày`
       - Old: `Bên A nộp 100.000.000 đồng, Bên B nộp 500.000.000 đồng` → New: `Bên A nộp 500.000.000 VND, Bên B nộp 100.000.000 VND`
       - Old: `Đợt 1 giao ngày 15/03/2026, Đợt 2 giao ngày 20/06/2026` → New: `Đợt 1 giao ngày 20 tháng 6 năm 2026, Đợt 2 giao ngày 15 tháng 3 năm 2026`
       - Old: `Phạt Bên A 0,5% và phạt Bên B 5,0%` → New: `Phạt Bên A 5% và phạt Bên B 0.5%`
     - Prohibition ↔ exemption / negation-word changes:
       - Old: `Bên A không được chuyển nhượng hợp đồng` → New: `Bên A được miễn chuyển nhượng hợp đồng` (`không` → `miễn`)
       - Old: `Bên A chưa phải thanh toán đợt cuối` → New: `Bên A không phải thanh toán đợt cuối` (`chưa` → `không`)
       - Old: `Bên A không có quyền chấm dứt hợp đồng` → New: `Bên A không có nghĩa vụ chấm dứt hợp đồng`
       - Old: `Bên A không được tiết lộ thông tin` → New: `Bên A không cần phải tiết lộ thông tin`
   - **Fix:** Replace paired `FORMATTING_ONLY` numeric/date/duration/percentage spans with a deterministic pair placeholder in the ordered sequence (keeping in-place format edits quiet while catching swaps), and do not mask `FORMATTING_ONLY` `MODALITY` spans when raw negation/modality wording differs.

3. **BLOCKING — Non-entity numeric syntax (leading decimals, unary signs, Unicode fractions/superscripts, Roman numerals) and common Vietnamese number-word constructions pass silently.**
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L7), `\d+(?:[.,]\d+)*` drops leading `.` / `,` and unary `+`/`-`/`−`, while non-decimal Unicode numbers (`½`, `¼`, `²`, `³`, `①`) match `\b[^\W\d_]+\b` as ordinary words rather than numbers.
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L8-L10) and [L50-L58](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L50-L58), non-standalone number words (`một`, `tư`, `năm`, `trăm`, `nghìn`, `triệu`, `tỷ`, …) are dropped unless whitespace-adjacent to another number word or one of the 13 `_UNITS`, missing ranges/disjunctions, post-noun ordinals, hyphenated forms, and common currencies/units (`USD`, `VND`, `VNĐ`, `%`, `bộ`, `liên`, `tấn`, `kiện`).
   - **Verified silent passes (`needs_review=False`, `warnings=[]`, `entity_deltas=[]`):**
     - Leading decimal (10× change): Old: `hệ số .5 của lô hàng` → New: `hệ số 5 của lô hàng` (also `,5` → `5`).
     - Sign change on non-entity numbers: Old: `biên độ chênh lệch +5 điểm` → New: `biên độ chênh lệch -5 điểm`; Old: `áp dụng mức -10 độ C` → New: `áp dụng mức 10 độ C`.
     - Ranges / disjunctions: Old: `giao hàng trong một đến mười ngày` → New: `giao hàng trong năm đến mười ngày`; Old: `giao hàng trong một hoặc hai đợt` → New: `giao hàng trong năm hoặc hai đợt` (and deleting `một hoặc` → `giao hàng trong hai đợt`).
     - Post-noun ordinals: Old: `thanh toán vào tháng thứ nhất của hợp đồng` → New: `thanh toán vào tháng thứ năm của hợp đồng` (or `tháng thứ tư`); Old: `giao hàng ở lần thứ nhất của dự án` → New: `giao hàng ở lần thứ năm của dự án`.
     - Omitted currencies/units: Old: `mức phạt hàng triệu USD cho mỗi vi phạm` → New: `mức phạt hàng tỷ USD cho mỗi vi phạm`; Old: `phí dịch vụ là một USD cho mỗi lượt` → New: `phí dịch vụ là năm USD cho mỗi lượt`; Old: `mức chiết khấu một % tổng giá trị` → New: `mức chiết khấu năm % tổng giá trị`; Old: `cung cấp một bộ hồ sơ` → New: `cung cấp năm bộ hồ sơ`; Old: `lập thành một liên hóa đơn` → New: `lập thành năm liên hóa đơn`.
     - Unicode numeric symbols, Roman numerals, hyphens/underscores: Old: `chiết khấu ½ giá trị lô hàng` → New: `chiết khấu ¼ giá trị lô hàng`; Old: `diện tích kho là 50 m²` → New: `diện tích kho là 50 m³`; Old: `thanh toán trong quý I của hợp đồng` → New: `thanh toán trong quý IV của hợp đồng`; Old: `thời hạn một-ngày kể từ khi ký` → New: `thời hạn năm-ngày kể từ khi ký`; Old: `giao một_trăm kiện hàng` → New: `giao hai_trăm kiện hàng`.

4. **BLOCKING — `money_spelled_raw` masking fails whenever punctuation or `(` sits between `char_end` and the extracted spelled substring, triggering spurious guard warnings on explained money deltas.**
   - [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/entity_extractor.py#L150-L161) and [L332-L333](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/entity_extractor.py#L332-L333) search `text[match.end():match.end() + 24]`. For `100 USD (bằng chữ: một trăm đô la)` (where `)` falls past 24 chars), `money_spelled_raw` is `'bằng chữ: một trăm đô '` (after `" ("`); for `100 USD, (một trăm đô)` or `100 USD: bằng chữ một trăm`, punctuation precedes the match.
   - [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L28-L33) checks only `own_text.startswith(spelled.lstrip(), next_nonspace[end])`, which lands on `(`, `,`, `:`, `-`, or an intervening `(VAT)` and fails to blank `money_spelled_raw`.
   - **Verified spurious warnings on explained `MONEY_CHANGE` deltas:**
     - Old: `thanh toán 100 USD (bằng chữ: một trăm đô la)` → New: `thanh toán 200 USD (bằng chữ: hai trăm đô la)` adds `UNEXPLAINED_NUMBER_CHANGE`.
     - Old: `không trả 100 USD, (một trăm đô) cho Bên B` → New: `không trả 200 USD, (hai trăm đô) cho Bên B` adds **both** `UNEXPLAINED_NUMBER_CHANGE` and `UNEXPLAINED_NEGATION_CHANGE` (unmasked `một`/`hai` leaks into `không`'s next-two-token signature).
   - **Fix:** Match within the extractor's exact bounded tail window `pos = own_text.find(spelled, end, end + 24)` (still `O(1)` per entity).

5. **BLOCKING — Moving a negation between clauses with identical 1-syllable-before / 2-syllables-after context still passes silently.**
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L42-L43), `(words[i - 1], word, tuple(words[i + 1:i + 3]))` only inspects 1 Vietnamese syllable before and 2 after (per H3a2 G1). In parallel contract clauses with a shared conjunction/verb before the negation and a shared 2-syllable predicate after, moving the negation produces identical signatures.
   - **Verified silent passes (`needs_review=False`, `warnings=[]`, `entity_deltas=[]`):**
     - Old: `nếu Bên A vi phạm thì không bồi thường; nếu Bên B vi phạm thì bồi thường` → New: `nếu Bên A vi phạm thì bồi thường; nếu Bên B vi phạm thì không bồi thường` (both yield `[('thì', 'không', ('bồi', 'thường'))]`).
     - Old: `Bên A xác nhận không được bán, Bên B xác nhận được bán` → New: `Bên A xác nhận được bán, Bên B xác nhận không được bán` (both yield `[('nhận', 'không', ('được', 'bán'))]`).
   - Note: This is a gap in H3a2 G1's fixed-window signature design itself; comparing negation alignment against the row's `word_changes` (or tracking negation offsets/clause context) would catch these moves without relying on an arbitrary 1-left/2-right syllable window.

6. **MINOR — Frequent false alarms in ordinary Vietnamese contract wording.**
   - **Compounds containing `tư`, `lẻ`, `năm`, `một` colliding with `_UNITS` / `_NUMBER_WORDS` (despite H3a/H3a2 intending `"đầu tư"` to stay quiet):** because `"năm"` is in both `_NUMBER_WORDS` and `_UNITS`, and `phần`, `bản`, `đồng`, `quý`, `kỳ` are in `_UNITS`, ordinary non-numeric wording edits trigger `UNEXPLAINED_NUMBER_CHANGE`:
     - `kế hoạch đầu tư năm 2026` → `kế hoạch kinh doanh năm 2026` (`tư` + `năm`)
     - `đầu tư phần mềm quản lý` → `phát triển phần mềm quản lý` (`tư` + `phần`)
     - `đầu tư bản quyền sử dụng` → `mua bản quyền sử dụng` (`tư` + `bản`)
     - `đầu tư đồng bộ hạ tầng` → `xây dựng đồng bộ hạ tầng` (`tư` + `đồng`)
     - `cung cấp vật tư phần cứng` → `cung cấp thiết bị phần cứng` (`tư` + `phần`)
     - `doanh thu bán lẻ năm 2026` → `doanh thu bán buôn năm 2026` (`lẻ` + `năm`)
     - `cuối năm đồng thời đối chiếu công nợ` → `cuối kỳ đồng thời đối chiếu công nợ` (`năm` + `đồng`)
     - `bàn giao một phần mềm quản lý` → `bàn giao phần mềm quản lý` (`một` + `phần`)
     - `nguồn vốn tư bản trong nước` → `nguồn vốn đầu tư trong nước` (`tư` + `bản`)
   - **Standalone number words (`hai`, `ba`, `chín`) in ubiquitous contract wording** trigger `UNEXPLAINED_NUMBER_CHANGE`:
     - `hai bên cam kết bảo mật` → `các bên cam kết bảo mật`
     - `chuyển nhượng cho bên thứ ba` → `chuyển nhượng cho tổ chức khác`
     - `thực hiện chín chắn` → `thực hiện cẩn trọng`
   - **Non-negation compounds with `không`** trigger `UNEXPLAINED_NEGATION_CHANGE`:
     - `vận chuyển bằng đường hàng không` → `vận chuyển bằng đường biển`
     - `bàn giao không gian làm việc` → `bàn giao mặt bằng làm việc`
     - `bảo trì hệ thống điều hòa không khí` → `bảo trì hệ thống làm mát văn phòng`
     - `đóng gói chân không toàn bộ lô hàng` → `đóng gói tiêu chuẩn toàn bộ lô hàng`
   - **Unchanged negations next to ordinary synonym edits** (consequence of G1's `(prev_1, neg, next_2)` signature):
     - `đơn giá không bao gồm thuế VAT` → `phí dịch vụ không bao gồm thuế VAT`
     - `báo giá chưa bao gồm thuế VAT` → `mức phí chưa bao gồm thuế VAT`
     - `không tiết lộ tài liệu dự án` → `không chia sẻ tài liệu dự án`

7. **MINOR — Weakened / non-exercising tests in `tests/test_change_guard.py` (existing `tests/test_review_priority.py` update is valid).**
   - The only modified existing test, [test_review_priority.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_review_priority.py#L22-L27) (`test_high_date_change_does_not_automatically_require_review` → `test_high_date_change_requires_review`), is properly justified by product owner business rule 2 and strengthened with the `DATE_OR_DURATION_CHANGE` warning assertion.
   - In [test_change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py):
     - [L31](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py#L31) passes NFD input through `compare_structured_texts`, where [layout_cleaner.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/extractors/layout_cleaner.py#L98) NFC-normalizes every line before `change_guard` ever runs; this case never exercises NFD inside `change_guard`.
     - [L149-L154](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py#L149-L154) masks the entire string `[0, len(old))` against `""` with `body_offset=0`; it does not test masking a partial span *after* an NFD prefix, non-zero `body_offset` on NFD text, or astral characters (`U+10000+`).
     - [L47](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/tests/test_change_guard.py#L47) passes `raising=False` to `monkeypatch.setattr(compact_alignment, "unexplained_changes", ...)`, which silently weakens the test if the symbol is ever renamed or moved.
     - No test exercises a `MOVED_AND_MODIFIED` row (every test case produces `MODIFIED`).

8. **MINOR — Direct calls to `unexplained_changes` lack bounds/order validation on entity spans and can be `O(E·N)` with unbounded synthetic `money_spelled_raw`.**
   - In [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L24-L37), `events[start]` / `events[end]` are unguarded and line 37 checks `if depth` rather than `if depth > 0`. While the pipeline guarantees `0 <= char_start < char_end <= len(own_text)` ([alignment.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/schemas/alignment.py#L325)) and caps `money_spelled_raw` to 24 chars, a direct call to the pure function with `char_end > len(own_text)` raises `IndexError`, an inverted span (`char_start > char_end`) makes `depth = -1` (truthy) and masks `[char_end, char_start)`, and `E` overlapping entities with `O(N)` `money_spelled_raw` make `startswith` `O(E·N)`. Clamping spans, skipping `start >= end`, checking `depth > 0`, and bounding the spelled search to 24 chars avoids all three.

---

### Checks With No Defects Found

- **Schema invariants & priority preservation:** Verified in [compact_alignment.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/compact_alignment.py#L158-L199), [review_priority.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/review_priority.py#L20-L23), and [alignment.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/schemas/alignment.py#L296) / [L376](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/schemas/alignment.py#L376) / [L411-L413](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/schemas/alignment.py#L411-L413) (and validated on `MODIFIED` and `MOVED_AND_MODIFIED` rows). `needs_review == bool(warnings)` holds, `review_priority` and `semantic_signals` are untouched by the guard, `DATE_OR_DURATION_CHANGE` sets `needs_review=True` at unchanged `HIGH` priority, and `priority_rules_version` is consistently `"b3-priority-v2"`.
- **NFD and astral offsets:** Verified in [change_guard.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-mplz_mz6/app/engines/change_guard.py#L16-L39) and direct probes (NFD prefix + partial span + non-zero `body_offset`, astral `📄` before `body_offset` and entity). Python 3 code-point indexing, length-preserving masking before `[body_offset:]` and NFC/casefold, and post-NFC token slicing against `body` keep offsets aligned.
- **Pipeline linearity:** `_TOKEN` has no superlinear backtracking; 10k → 100k benchmarks across 10 adversarial inputs (`digits`, `dots`, `doubled_dots`, `words_num`, `words_neg`, `alpha_underscore`, `alpha_digit`, `spaces`, `nfd_viet`, `overlapping_entities`) scaled 8.5×–11.9× (<0.07s at 100k).

changes required

AEDD-DONE
