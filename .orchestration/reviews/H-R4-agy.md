FIXED.

1. **[entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-dbq_hzre/app/engines/entity_extractor.py#L349-L351):** The three-decimal `.` check now requires `"," not in number` and `number.split(".", 1)[0] != "0"` (with `rate is not None`), so `"0.025%/ngày"` and `"1,000.025%"` parse cleanly without ambiguity while `"1.025%"` still clears `rate` and is flagged `GROUPING_SEPARATOR_AMBIGUOUS`.
2. **[entity_delta.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-dbq_hzre/app/engines/entity_delta.py#L16-L26) & [entity_extractor.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-dbq_hzre/app/engines/entity_extractor.py#L321-L340):** `_key` excludes `NUMERIC_SPELLED_CONFLICT` from `uncertain` (while still falling back to `raw_number` if the parsed value is `None`), so equal amounts with identical `money_spelled_raw` match and changed numbers or spelled words still differ. In `extract_entities`, `ambiguity_reason=ambiguity or ("NUMERIC_SPELLED_CONFLICT" if spelled else None)` ensures `NUMERIC_SPELLED_CONFLICT` can never overwrite `SPACE_GROUPED_NUMBER`, `SIGNED_NUMBER`, `INVALID_NUMBER_FORMAT`, `GROUPING_SEPARATOR_AMBIGUOUS`, or `RANGE_NUMBER`.

Regression coverage in [test_number_safety.py](file:///C:/Users/Admin/AppData/Local/Temp/aedd-dbq_hzre/tests/test_number_safety.py#L863-L884) exercises both fixes.

approved

AEDD-DONE
