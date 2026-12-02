# Diff under review (git diff app/)

```diff
diff --git a/app/engines/entity_delta.py b/app/engines/entity_delta.py
index acfe566..2131b66 100644
--- a/app/engines/entity_delta.py
+++ b/app/engines/entity_delta.py
@@ -1,7 +1,5 @@
 """Bounded, deterministic pairing of semantic entities across one alignment edge."""
 
-from decimal import Decimal
-
 from app.core import config
 from app.engines.alignment_budget import AlignmentResultTooLargeError
 
@@ -12,14 +10,26 @@ _SIGNAL = {"MONEY": "MONEY_CHANGE", "DATE": "DATE_DURATION_CHANGE", "DURATION":
 
 def _key(entity):
     kind = entity["signal_type"]
+    value_field = {"MONEY": "money_amount", "DURATION": "duration_value", "PERCENTAGE": "percentage_rate"}.get(kind)
+    raw_number = None
+    # A spelled-out amount is already part of the key; it does not make the digits uncertain.
+    uncertain = entity.get("is_ambiguous") and entity.get("ambiguity_reason") != "NUMERIC_SPELLED_CONFLICT"
+    if value_field and (uncertain or entity.get(value_field) is None):
+        raw_number = entity["raw_text"]
+        if kind == "MONEY":
+            # Keep the entire number, sign, range and scale; currency aliases share a key.
+            for currency in ("đồng", "vnđ", "vnd", "usd", "eur", "jpy", "đ"):
+                if raw_number.lower().endswith(currency):
+                    raw_number = raw_number[:-len(currency)].rstrip()
+                    break
     if kind == "MONEY":
-        return kind, entity.get("money_amount"), entity.get("money_currency"), entity.get("money_spelled_raw")
+        return kind, entity.get("money_amount"), entity.get("money_currency"), entity.get("money_spelled_raw"), raw_number
     if kind == "DATE":
         return kind, entity.get("date_iso") if not entity.get("is_ambiguous") else entity.get("raw_text"), entity.get("is_ambiguous")
     if kind == "DURATION":
-        return kind, entity.get("duration_value"), entity.get("duration_unit"), entity.get("calendar_type")
+        return kind, entity.get("duration_value"), entity.get("duration_unit"), entity.get("calendar_type"), raw_number
     if kind == "PERCENTAGE":
-        return kind, entity.get("percentage_rate"), entity.get("percentage_period"), entity.get("percentage_base"), entity.get("percentage_cap"), entity.get("percentage_trigger")
+        return kind, entity.get("percentage_rate"), entity.get("percentage_period"), entity.get("percentage_base"), entity.get("percentage_cap"), entity.get("percentage_trigger"), raw_number
     if kind == "MODALITY":
         return kind, entity.get("modality_group")
     return kind, entity.get("cross_ref_target"), entity.get("is_ambiguous")
diff --git a/app/engines/entity_extractor.py b/app/engines/entity_extractor.py
index 1a24263..75222bf 100644
--- a/app/engines/entity_extractor.py
+++ b/app/engines/entity_extractor.py
@@ -8,21 +8,26 @@ from app.core import config
 from app.engines.alignment_budget import AlignmentResultTooLargeError
 
 
+_GROUP_SPACES = " \u00a0\u2007\u2009\u202f\t"
+_NUMBER_SEPARATORS = ".,．，"
+_ORDINAL_LABELS = {"đợt", "lần", "kỳ", "mục", "tháng", "quý", "năm", "khoản", "điểm", "điều",
+                   "giai đoạn", "bước", "phụ lục", "số"}
+_RANGE_SEPARATOR = re.compile(r"\s*(?:(?P<scale>tỷ|triệu|nghìn|ngàn)\s*)?(?:[-−–—]|đến|tới)\s*", re.I)
 _MONEY = re.compile(
-    r"(?P<number>\d[\d.,]*)(?:\s*(?P<scale>tỷ|triệu|nghìn|ngàn))?\s*"
+    r"(?:\s*+(?P<scale>tỷ|triệu|nghìn|ngàn))?\s*+"
     r"(?P<currency>VNĐ|VND|đồng|đ|USD|EUR|JPY)\b",
     re.IGNORECASE,
 )
 _DATE_NUMERIC = re.compile(r"\b(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})\b")
 _DATE_WORDS = re.compile(r"\bngày\s+(?P<day>\d{1,2})\s+tháng\s+(?P<month>\d{1,2})\s+năm\s+(?P<year>\d{4})\b", re.I)
 _PERCENT = re.compile(
-    r"(?P<rate>\d+(?:[.,]\d+)?)\s*(?:%|phần\s+trăm)"
+    r"\s*+(?:%|phần\s+trăm)"
     r"(?:\s*/\s*(?P<slash>ngày|tháng|năm))?"
     r"(?:\s*(?:mỗi|theo)\s+(?P<each>ngày|tháng|năm))?",
     re.I,
 )
 _DURATION = re.compile(
-    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>giờ|ngày|tuần|tháng|năm)"
+    r"\s*+(?P<unit>giờ|ngày|tuần|tháng|năm)"
     r"(?:\s+(?P<calendar>lịch|dương\s+lịch|theo\s+lịch|làm\s+việc|làm\s+các\s+ngày))?",
     re.I,
 )
@@ -40,24 +45,160 @@ _MODALITY = (
 _CURRENCY = {"vnđ": "VND", "vnd": "VND", "đồng": "VND", "đ": "VND",
              "usd": "USD", "eur": "EUR", "jpy": "JPY"}
 _UNIT = {"giờ": "HOUR", "ngày": "DAY", "tuần": "WEEK", "tháng": "MONTH", "năm": "YEAR"}
-_SCALE = {"nghìn": Decimal("1000"), "ngàn": Decimal("1000"), "triệu": Decimal("1000000"), "tỷ": Decimal("1000000000")}
+_SCALE = {"nghìn": 3, "ngàn": 3, "triệu": 6, "tỷ": 9}
 _NUMBER_WORD = re.compile(r"\b(?:một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|trăm|nghìn|triệu|tỷ)\b", re.I)
+_SPELLED = re.compile(r"\bbằng\s++chữ\b[^.;\n]*+", re.I)
 
 
-def _decimal(raw):
-    value = raw.replace(" ", "")
-    if "," in value and "." in value:
-        if value.rfind(",") > value.rfind(".") and len(value.rsplit(",", 1)[1]) <= 2:
-            value = value.replace(".", "").replace(",", ".")
+def _number_parts(text, left, right):
+    """Scan each character once, retaining malformed/Unicode neighbours as evidence."""
+    index = left
+    while index < right:
+        if not (text[index].isdecimal() or text[index] in _NUMBER_SEPARATORS):
+            index += 1
+            continue
+        start = index
+        while index < right and text[index] in _NUMBER_SEPARATORS:
+            index += 1
+        digits_start = index
+        while index < right and (text[index].isdecimal() or text[index] in _NUMBER_SEPARATORS):
+            index += 1
+        if digits_start == index:
+            continue
+        prefix = text[start:digits_start]
+        if (prefix and set(prefix) == {"."} and len(prefix) >= 3 or
+                len(prefix) == 1 and prefix in ".," and
+                (start == left and left > 0 or start > left and
+                 (text[start - 1].isalnum() or text[start - 1] == "_"))):
+            start = digits_start
+        if start > left and text[start - 1] in "-−+":
+            # Unary signs attach only after whitespace or opening/delimiter punctuation.
+            if start == 1 or text[start - 2].isspace() or text[start - 2] in "([{:;,=":
+                start -= 1
+        yield start, index
+
+
+def _ordinal_number(text, start, end):
+    raw = text[start:end].removesuffix(".")
+    if not (1 <= len(raw) <= 4 and raw.isascii() and raw.isdecimal()):
+        return False
+    word_end, label = start, ""
+    for _ in range(2):
+        while word_end > 0 and text[word_end - 1].isspace():
+            word_end -= 1
+        word_start = word_end
+        while word_start > 0 and text[word_start - 1].isalpha():
+            word_start -= 1
+        if word_start == word_end:
+            return False
+        label = text[word_start:word_end].lower() + (" " + label if label else "")
+        if label in _ORDINAL_LABELS:
+            return True
+        word_end = word_start
+    return False
+
+
+def _numeric_tokens(text, barriers):
+    left = 0
+    for right, barrier_end in [*barriers, (len(text), len(text))]:
+        pending = None
+        can_group = False
+        for start, end in _number_parts(text, left, right):
+            raw = text[start:end]
+            groups = raw.replace(",", ".").split(".")
+            following = (not raw.startswith(("-", "−", "+")) and
+                         (raw.startswith("000") or not raw.isascii()
+                          or len(groups[0]) == 3 and all(group.isdecimal() for group in groups)))
+            if (pending and can_group and start - pending[1] == 1
+                    and text[pending[1]] in _GROUP_SPACES and following):
+                pending = pending[0], end
+                can_group = len(groups) == 1
+                continue
+            if pending:
+                yield pending
+            pending = start, end
+            first = raw.lstrip("-−+")
+            can_group = (first.isascii() and first.isdecimal() and 1 <= len(first) <= 3
+                         and not first.startswith("0") and not _ordinal_number(text, start, end))
+        if pending:
+            yield pending
+        left = barrier_end
+
+
+def _number_matches(matcher, text, tokens):
+    previous = None
+    for start, end in tokens:
+        match = matcher.match(text, end)
+        if match:
+            number = text[start:end]
+            separator = _RANGE_SEPARATOR.fullmatch(text, previous[1], start) if previous else None
+            if (separator and not _ordinal_number(text, *previous)
+                    and (not separator["scale"] or matcher is _MONEY)):
+                start = previous[0]
+            yield start, number, match
+        previous = start, end
+
+
+def _number_ambiguity(number, value):
+    if any(char in _GROUP_SPACES for char in number):
+        return "SPACE_GROUPED_NUMBER"
+    if number.startswith(("-", "−", "+")):
+        return "SIGNED_NUMBER"
+    return "INVALID_NUMBER_FORMAT" if value is None else None
+
+
+def _spelled_amount(tail):
+    word_match = _SPELLED.search(tail)
+    offset = 0
+    # Scan disjoint closing-parenthesis segments, preserving nested opening text.
+    for part in tail.split(")")[:-1]:
+        opening = part.find("(")
+        if opening >= 0 and _NUMBER_WORD.search(part, opening):
+            start = len(part[:opening].rstrip())
+            if word_match is None or offset + start < word_match.start():
+                return part[start:] + ")"
+        offset += len(part) + 1
+    return word_match.group() if word_match else None
+
+
+def _grouped_integer(raw, separator):
+    groups = raw.split(separator)
+    return (len(groups) > 1 and 1 <= len(groups[0]) <= 3 and not groups[0].startswith("0")
+            and all(group.isascii() and group.isdecimal() for group in groups)
+            and all(len(group) == 3 for group in groups[1:]))
+
+
+def _decimal(raw, *, decimal_comma=False):
+    # The public numeric fields accept unsigned values; preserve signed values as raw.
+    if raw.startswith(("-", "−", "+")):
+        return None
+    # HEAD accepted a sentence dot following an already grouped integer.
+    if not decimal_comma and raw.endswith(".") and raw.count(".") >= 2 and _grouped_integer(raw[:-1], "."):
+        raw = raw[:-1]
+    groups = raw.replace(",", ".").split(".")
+    if (not all(group.isascii() and group.isdecimal() for group in groups)
+            or len(groups[0]) > 1 and groups[0].startswith("0")
+            and (len(groups) > 1 or not groups[0].strip("0"))):
+        return None
+    value = raw
+    if "," in raw and "." in raw:
+        decimal_mark = "," if raw.rfind(",") > raw.rfind(".") else "."
+        grouping = "." if decimal_mark == "," else ","
+        integer, fraction = raw.rsplit(decimal_mark, 1)
+        if raw.count(decimal_mark) != 1 or not _grouped_integer(integer, grouping):
+            return None
+        value = integer.replace(grouping, "") + "." + fraction
+    elif "," in raw or "." in raw:
+        separator = "," if "," in raw else "."
+        integer, fraction = raw.split(separator, 1)
+        if raw.count(separator) > 1:
+            if not _grouped_integer(raw, separator):
+                return None
+            value = raw.replace(separator, "")
+        elif _grouped_integer(raw, separator) and not (separator == "," and decimal_comma):
+            value = integer + fraction
         else:
-            value = value.replace(",", "").replace(".", "")
-    elif "," in value:
-        tail = value.rsplit(",", 1)[1]
-        value = value.replace(",", ".") if len(tail) <= 2 else value.replace(",", "")
-    elif value.count(".") > 1:
-        value = value.replace(".", "")
-    elif "." in value and len(value.rsplit(".", 1)[1]) == 3:
-        value = value.replace(".", "")
+            value = integer + "." + fraction
     try:
         return Decimal(value)
     except InvalidOperation:
@@ -150,61 +291,96 @@ def extract_entities(node, parent=None, *, max_entities=config.MAX_B3_ENTITIES_P
             if not _overlaps(*match.span(), claimed):
                 add(_date_entity(node, match, []))
 
-    for match in _MONEY.finditer(text):
-        number = match.group("number")
-        value = _decimal(number)
-        if value is None:
+    reference_start = node.get("body_offset", 0)
+    for match in _CROSS_REF.finditer(text, reference_start):
+        start, end = match.span()
+        if _overlaps(start, end, claimed):
             continue
+        raw = match.group(0)
+        lowered = raw.lower()
+        unresolved = any(term in lowered for term in ("nêu trên", "nói trên", "này", "trên đây"))
+        target = None if unresolved else " ".join(raw.split()).upper()
+        add(_entity_at(node, "CROSS_REF", start, end, cross_ref_target=target,
+                    normalized_value=target, evidence_scope="UNRESOLVED" if unresolved else "EXPLICIT",
+                    is_ambiguous=unresolved, ambiguity_reason="RELATIVE_REFERENCE" if unresolved else None))
+
+    barriers = sorted((item["char_start"], item["char_end"]) for item in claimed)
+    if reference_start:
+        barriers = [(0, reference_start)] + [(max(start, reference_start), end)
+                                           for start, end in barriers if end > reference_start]
+    numeric_tokens = list(_numeric_tokens(text, barriers))
+
+    for start, number, match in _number_matches(_MONEY, text, numeric_tokens):
+        value = _decimal(number)
         scale = match.group("scale")
-        if scale:
-            value *= _SCALE[scale.lower()]
+        if scale and value is not None:
+            # Shift exactly: Decimal multiplication can round long contract amounts.
+            sign, digits, exponent = value.as_tuple()
+            value = Decimal((sign, digits, exponent + _SCALE[scale.lower()]))
         raw_currency = match.group("currency")
-        ambiguity = None
-        if not scale and ((number.count(".") == 1 and "," not in number and len(number.rsplit(".", 1)[1]) == 3)
-                          or (number.count(",") == 1 and "." not in number and len(number.rsplit(",", 1)[1]) == 3)):
+        ambiguity = _number_ambiguity(number, value)
+        grouping_number = number.lstrip("-−+")
+        if grouping_number.endswith("."):
+            grouping_number = grouping_number[:-1]
+        if value is not None and ((not scale and grouping_number.count(".") == 1
+                                  and _grouped_integer(grouping_number, "."))
+                                 or (grouping_number.count(",") == 1
+                                     and _grouped_integer(grouping_number, ","))):
             ambiguity = "GROUPING_SEPARATOR_AMBIGUOUS"
+        if text[start:match.start()] != number:
+            ambiguity = "RANGE_NUMBER"
         tail = text[match.end():match.end() + 24]
-        spelled_match = re.search(r"\s*\([^)]*(?:\b(?:một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|trăm|nghìn|triệu|tỷ)\b)[^)]*\)|\bbằng\s+chữ\b[^.;\n]*", tail, re.I)
-        spelled = spelled_match.group(0) if spelled_match else None
-        item = _entity(node, "MONEY", match, money_amount=canonical_decimal(value),
+        spelled = _spelled_amount(tail)
+        amount = canonical_decimal(value) if value is not None else None
+        item = _entity_at(node, "MONEY", start, match.end(), money_amount=amount,
                        money_currency=_CURRENCY[raw_currency.lower()], money_numeric_raw=number,
                        money_spelled_raw=spelled,
-                       normalized_value=f"{canonical_decimal(value)} {_CURRENCY[raw_currency.lower()]}",
+                       normalized_value=f"{amount} {_CURRENCY[raw_currency.lower()]}" if amount is not None else None,
                        is_ambiguous=bool(ambiguity or spelled),
                        ambiguity_reason=ambiguity or ("NUMERIC_SPELLED_CONFLICT" if spelled else None))
         add(item)
 
-    for match in _PERCENT.finditer(text):
-        if _overlaps(*match.span(), claimed):
-            continue
-        rate = _decimal(match.group("rate"))
-        if rate is None:
+    for start, number, match in _number_matches(_PERCENT, text, numeric_tokens):
+        if _overlaps(start, match.end(), claimed):
             continue
+        rate = _decimal(number, decimal_comma=True)
+        ambiguity = _number_ambiguity(number, rate)
+        # "1.025%" may mean 1025 or 1.025. A zero integer part or a comma settles it as a decimal.
+        if (number.count(".") == 1 and "," not in number and len(number.rsplit(".", 1)[1]) == 3
+                and number.split(".", 1)[0] != "0" and rate is not None):
+            rate, ambiguity = None, "GROUPING_SEPARATOR_AMBIGUOUS"
+        if text[start:match.start()] != number:
+            ambiguity = "RANGE_NUMBER"
+        rate_text = canonical_decimal(rate) if rate is not None else None
         period = {"ngày": "DAY", "tháng": "MONTH", "năm": "YEAR"}.get(
             (match.group("slash") or match.group("each") or "").lower(), "NONE")
-        before = text[max(0, match.start() - 70):match.start()]
+        before = text[max(0, start - 70):start]
         after = text[match.end():min(len(text), match.end() + 70)]
         base_match = re.search(r"\btrên\s+([^,.;]+)", after, re.I)
         cap_match = re.search(r"\b(?:tối đa|không quá)\s+([^,.;]+)", after, re.I) or re.search(
             r"\b(?:tối đa|không quá)\s+([^,.;]+)", before, re.I)
         trigger_match = re.search(r"\b(?:khi|sau khi|trễ hạn|quá hạn)\s+([^,.;]+)", after, re.I) or re.search(
             r"\b(?:khi|sau khi|trễ hạn|quá hạn)\s+([^,.;]+)", before, re.I)
-        add(_entity(node, "PERCENTAGE", match, percentage_rate=canonical_decimal(rate),
+        add(_entity_at(node, "PERCENTAGE", start, match.end(), percentage_rate=rate_text,
                     percentage_period=period, percentage_base=base_match.group(1).strip() if base_match else None,
                     percentage_cap=cap_match.group(1).strip() if cap_match else None,
                     percentage_trigger=trigger_match.group(1).strip() if trigger_match else None,
-                    normalized_value=f"{canonical_decimal(rate)} {period}"))
+                    normalized_value=f"{rate_text} {period}" if rate_text is not None else None,
+                    is_ambiguous=bool(ambiguity), ambiguity_reason=ambiguity))
 
-    for match in _DURATION.finditer(text):
-        if _overlaps(*match.span(), claimed):
-            continue
-        value = _decimal(match.group("value"))
-        if value is None:
+    for start, number, match in _number_matches(_DURATION, text, numeric_tokens):
+        if _overlaps(start, match.end(), claimed):
             continue
+        value = _decimal(number, decimal_comma=True)
+        ambiguity = _number_ambiguity(number, value)
+        if text[start:match.start()] != number:
+            ambiguity = "RANGE_NUMBER"
+        value_text = canonical_decimal(value) if value is not None else None
         unit = _UNIT[match.group("unit").lower()]
-        add(_entity(node, "DURATION", match, duration_value=canonical_decimal(value), duration_unit=unit,
+        add(_entity_at(node, "DURATION", start, match.end(), duration_value=value_text, duration_unit=unit,
                     calendar_type=_calendar(match.group("calendar")),
-                    normalized_value=f"{canonical_decimal(value)} {unit} {_calendar(match.group('calendar'))}"))
+                    normalized_value=f"{value_text} {unit} {_calendar(match.group('calendar'))}" if value_text is not None else None,
+                    is_ambiguous=bool(ambiguity), ambiguity_reason=ambiguity))
 
     for group, matcher in _MODALITY:
         for match in matcher.finditer(text):
@@ -215,19 +391,6 @@ def extract_entities(node, parent=None, *, max_entities=config.MAX_B3_ENTITIES_P
                 continue
             add(_entity(node, "MODALITY", match, modality_group=group, normalized_value=group))
 
-    reference_start = node.get("body_offset", 0)
-    for match in _CROSS_REF.finditer(text[reference_start:]):
-        start, end = match.start() + reference_start, match.end() + reference_start
-        if _overlaps(start, end, claimed):
-            continue
-        raw = match.group(0)
-        lowered = raw.lower()
-        unresolved = any(term in lowered for term in ("nêu trên", "nói trên", "này", "trên đây"))
-        target = None if unresolved else " ".join(raw.split()).upper()
-        add(_entity_at(node, "CROSS_REF", start, end, cross_ref_target=target,
-                    normalized_value=target, evidence_scope="UNRESOLVED" if unresolved else "EXPLICIT",
-                    is_ambiguous=unresolved, ambiguity_reason="RELATIVE_REFERENCE" if unresolved else None))
-
     if not any(item["signal_type"] == "MODALITY" for item in entities) and parent:
         for group, matcher in _MODALITY:
             match = matcher.search(parent.get("own_text", ""))
diff --git a/app/extractors/layout_cleaner.py b/app/extractors/layout_cleaner.py
index b0632ba..f8ff219 100644
--- a/app/extractors/layout_cleaner.py
+++ b/app/extractors/layout_cleaner.py
@@ -19,19 +19,38 @@ REVIEW_PAGE_WARNINGS = QUALITY_WARNINGS + ("LINE_GEOMETRY_UNAVAILABLE", "LAYOUT_
 
 LINE_BREAK = re.compile(r"\r\n|\r|\n")
 PAGE_NUMBER = re.compile(r"(?:(?:trang|page)[ \t]+[0-9]+(?:[ \t]*(?:/|trên|of)[ \t]*[0-9]+)?|-[ \t]*[0-9]+[ \t]*-)", re.IGNORECASE)
-PAGE_SUFFIX = re.compile(r"^(?P<prefix>.*?)[ \t]*(?:trang|page)[ \t]+(?P<page>[0-9]+)[ \t]*(?:/|trên|of)[ \t]*(?P<total>[0-9]+)$", re.IGNORECASE)
+# Try a whitespace run only at its first character, preserving the lazy prefix.
+PAGE_SUFFIX = re.compile(r"^(?P<prefix>.*?)(?<![ \t])[ \t]*+(?:trang|page)[ \t]++(?P<page>[0-9]++)[ \t]*+(?:/|trên|of)[ \t]*+(?P<total>[0-9]++)$", re.IGNORECASE)
 # Chỉ số trang tường minh ở cuối dòng; số trần ("đợt 3") không bị coi là số trang.
 TRAILING_PAGE_NUMBER = re.compile(
-    r"[ \t]*(?:(?:trang|page)[ \t]+[0-9]+(?:[ \t]*(?:/|trên|of)[ \t]*[0-9]+)?|(?<![0-9/])[0-9]+[ \t]*(?:/|trên|of)[ \t]*[0-9]+|-[ \t]*[0-9]+[ \t]*-)$",
+    r"(?<![ \t])[ \t]*+(?:(?:trang|page)[ \t]++[0-9]++(?:[ \t]*+(?:/|trên|of)[ \t]*+[0-9]++)?|(?<![0-9/])[0-9]++[ \t]*+(?:/|trên|of)[ \t]*+[0-9]++|-[ \t]*+[0-9]++[ \t]*+-)$",
     re.IGNORECASE,
 )
 STRUCTURE_START = re.compile(r"^(?:Điều|ĐIỀU|Khoản|KHOẢN|PHẦN|Phần|CHƯƠNG|Chương|PHỤ LỤC|Phụ lục|[0-9]+[.)]|[0-9]+\.[0-9]+|[a-zđ][.)])")
-PROTECTED_CONTENT = re.compile(
-    r"[0-9][0-9.,]*[ \t]*(?:đồng|tỷ|triệu|nghìn)\b|(?<![^\W\d_])(?:vnđ|vnd|usd|eur)(?![^\W\d_])|%"
+_PROTECTED_RUN = re.compile(r"[0-9][0-9.,]*+")
+_PROTECTED_AMOUNT = re.compile(r"[0-9][0-9.,]*+[ \t]*+(?:đồng|tỷ|triệu|nghìn)\b", re.I)
+_PROTECTED_OTHER = re.compile(
+    r"(?<![^\W\d_])(?:vnđ|vnd|usd|eur)(?![^\W\d_])|%"
     r"|[0-9]{1,2}[ \t]*[/.-][ \t]*[0-9]{1,2}[ \t]*[/.-][ \t]*[0-9]{2,4}"
     r"|\b(?:phải|không được|có nghĩa vụ|có quyền|cam kết|chịu trách nhiệm)\b",
     re.IGNORECASE,
 )
+
+
+class _ProtectedContent:
+    def search(self, text):
+        first = _PROTECTED_OTHER.search(text)
+        # A failed amount consumes its entire digit/separator run once, even 1..1...
+        for token in _PROTECTED_RUN.finditer(text):
+            if first is not None and token.start() > first.start():
+                break
+            amount = _PROTECTED_AMOUNT.match(text, token.start())
+            if amount is not None:
+                return amount
+        return first
+
+
+PROTECTED_CONTENT = _ProtectedContent()
 # Dấu hiệu khối ký (M7: dòng mở khối ký bắt đầu bằng "ĐẠI DIỆN"): không mask, không coi là trang quét.
 SIGNATURE_KEYWORDS = ("ĐẠI DIỆN", "KÝ TÊN", "GIÁM ĐỐC")
 GARBLED = re.compile(r"\x00|\ufffd|[\ue000-\uf8ff]|\(cid:[0-9]+\)")
```
