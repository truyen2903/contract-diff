"""Bounded, conservative semantic extraction for a compact alignment node."""

import re
from bisect import bisect_right
from datetime import date
from decimal import Decimal, InvalidOperation

from app.core import config
from app.engines.alignment_budget import AlignmentResultTooLargeError


_GROUP_SPACES = " \u00a0\u2007\u2009\u202f\t"
_NUMBER_SEPARATORS = ".,．，"
_ORDINAL_LABELS = {"đợt", "lần", "kỳ", "mục", "tháng", "quý", "năm", "khoản", "điểm", "điều",
                   "giai đoạn", "bước", "phụ lục", "số"}
_RANGE_SEPARATOR = re.compile(r"\s*(?:(?P<scale>tỷ|triệu|nghìn|ngàn)\s*)?(?:[-−–—]|đến|tới)\s*", re.I)
_CURRENCY_SUFFIX = r"(?:VNĐ|VND|đồng|đ|USD|EUR|JPY)\b"
_MONEY = re.compile(
    rf"(?:\s*+(?P<scale>tỷ|triệu|nghìn|ngàn))?\s*+(?P<currency>{_CURRENCY_SUFFIX})",
    re.I,
)
_BARE_SCALE = re.compile(r"\s*+(?P<scale>tỷ|triệu|nghìn|ngàn)\b", re.I)
_MONEY_PREFIX = re.compile(r"(?P<currency>\b(?:VNĐ|VND|đồng|USD|EUR|JPY)|\$)[^\S\r\n]*\Z", re.I)
_ADDITIONAL_MONEY_CONTEXT = re.compile(
    r"\b(?:giá(?:\s+trị)?|phí|tiền|mức|tổng(?:\s+cộng)?|trả|nộp|đóng|bồi\s+thường"
    r"|thanh\s+toán|chi\s+phí|số\s+dư|đặt\s+cọc|ngân\s+sách)"
    r"(?:\s+(?:là|khoảng|từ|đến|tới|bằng|tối\s+(?:đa|thiểu)))*\s*[:=]?\s+$", re.I,
)
_CURRENCY_START = re.compile(r"\s*(?:VNĐ|VND|đồng|USD|EUR|JPY|đ\b)", re.I)
_MONEY_END = re.compile(r"(?![^\S\r\n]+\d)(?=$|\s|[),.;!?](?!\w))")
_DATE_NUMERIC = re.compile(r"\b(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})\b")
_DATE_WORDS = re.compile(r"\bngày\s+(?P<day>\d{1,2})\s+tháng\s+(?P<month>\d{1,2})\s+năm\s+(?P<year>\d{4})\b", re.I)
_PERCENT = re.compile(
    r"\s*+(?:%|phần\s+trăm)"
    r"(?:\s*/\s*(?P<slash>ngày|tháng|năm))?"
    r"(?:\s*(?:mỗi|theo)\s+(?P<each>ngày|tháng|năm))?",
    re.I,
)
_DURATION = re.compile(
    r"\s*+(?P<unit>giờ|ngày|tuần|tháng|năm)"
    r"(?:\s+(?P<calendar>lịch|dương\s+lịch|theo\s+lịch|làm\s+việc|làm\s+các\s+ngày))?",
    re.I,
)
_NAMED_TARGET = r"(?:phụ[^\S\r\n]+lục|mục|bảng|chương|phần)\s+(?:\d+(?:\.\d+)*[a-z]?|[ivxlcdm]+|[a-z])\b"
_NAMED_HEADING = re.compile(
    rf"^[ \t]*(?P<label>{_NAMED_TARGET})(?P<rest>(?:[ \t]*[:.)–—-][ \t]*(?=\S)[^\n]*)?)[ \t]*$",
    re.I | re.M,
)
_HEADING_TAIL = re.compile(r"[ \t]*[:.)–—-][ \t]*[^\s]")
_REFERENCE_LEAD_IN = re.compile(
    r"(?:\b(?:theo|tại|ở|của|xem|như|áp\s+dụng|tham\s+chiếu|tuân\s+thủ|đối\s+chiếu)\s+|\(\s*)$", re.I,
)
_INLINE_REFERENCE_CONTEXT = re.compile(r"\b[^\W\d_]+[ \t]+[^\W\d_]+[ \t]+$")
_CROSS_REF = re.compile(
    r"\b(?:điểm\s+[a-zđ]\s+)?(?:khoản\s+\d+(?:\.\d+)?\s+)?điều\s+\d+(?:\.\d+)?|"
    r"\b(?:khoản|điểm|điều)\s+(?:nêu\s+trên|nói\s+trên|này|trên\s+đây)\b",
    re.I,
)
_NAMED_REFERENCE = re.compile(rf"\b{_NAMED_TARGET}", re.I)

_MODALITY = (
    ("PROHIBITION_EXEMPTION", re.compile(r"\bkhông\s+cần\s+phải\b|\bchưa\s+phải\b|\bkhông\s+được\b|\bkhông\s+có\s+quyền\b|\bkhông\s+có\s+nghĩa\s+vụ\b|\bkhông\s+phải\b|\bkhông\s+chịu\s+trách\s+nhiệm\b|\bđược\s+miễn\b", re.I)),
    ("OBLIGATION", re.compile(r"\bcó\s+nghĩa\s+vụ\b|\bphải\b|\bcam\s+kết\b|\bchịu\s+trách\s+nhiệm\b", re.I)),
    ("PERMISSION", re.compile(r"\bđược\s+quyền\b|\bđược\s+phép\b|\bcó\s+quyền\b", re.I)),
)
_CURRENCY = {"vnđ": "VND", "vnd": "VND", "đồng": "VND", "đ": "VND", "$": "USD",
             "usd": "USD", "eur": "EUR", "jpy": "JPY"}
_UNIT = {"giờ": "HOUR", "ngày": "DAY", "tuần": "WEEK", "tháng": "MONTH", "năm": "YEAR"}
_SCALE = {"nghìn": 3, "ngàn": 3, "triệu": 6, "tỷ": 9}
_NUMBER_WORD = re.compile(r"\b(?:một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|trăm|nghìn|triệu|tỷ)\b", re.I)
_SPELLED = re.compile(r"\bbằng\s++chữ\b[^.;\n]*+", re.I)
_SPELLED_PARENTHETICAL = re.compile(r"[ \t]*\([ \t]*bằng\s+chữ\b[^()\r\n]*\)", re.I)
_DIGIT_WORDS = dict(zip("một hai ba bốn năm sáu bảy tám chín".split(), range(1, 10)))
_DIGIT = "|".join(_DIGIT_WORDS)
_SPELLED_MONEY = re.compile(
    rf"\b(?=(?:{_DIGIT}|mười)\s)(?:(?P<hundreds>{_DIGIT})\s+trăm\s+)?"
    rf"(?:(?:(?P<tens>{_DIGIT})\s+mươi|(?P<teen>mười))(?:\s+(?P<units>{_DIGIT}|mốt|tư|lăm))?"
    rf"|(?P<single>{_DIGIT}))?\s*"
    rf"(?P<scale>tỷ|triệu|nghìn|ngàn)\s+(?P<currency>{_CURRENCY_SUFFIX})", re.I,
)
_SPELLED_AMOUNT_PREFIX = re.compile(r"\b(?:mươi|mười|trăm|linh|lẻ|triệu|tỷ|nghìn|ngàn)\s+$", re.I)
_NON_MONEY_SCALE = re.compile(r"\b(?:triệu\s+tập|tỷ\s+(?:lệ|số|trọng))\b", re.I)
_CONTACT_LABEL = re.compile(
    r"\b(?P<label>mã[ \t]+số[ \t]+thuế|mst|điện[ \t]+thoại|tel|hotline)\b[ \t]*[:=]?[ \t]*",
    re.I,
)
_CONTACT_FIRST_GROUP = re.compile(r"\+?[0-9]{3,13}(?!\d)")
_CONTACT_NEXT_GROUP = re.compile(r"[. -](?P<digits>[0-9]{3,4})(?!\d)")
_CONTACT_DURATION = re.compile(r"[ \t]+(?:giờ|ngày|tuần|tháng|năm)\b", re.I)
_CITATION_CODE_PREFIX = re.compile(r"\d/[a-zA-Z]{1,8}$")
_VI_ABBREVIATIONS = frozenset({
    "tp.", "q.", "p.", "tnhh.", "cp.", "v.v.", "stt.", "số.",
    "mr.", "ms.", "mrs.", "dr.", "qđ.", "nđ.", "tt.", "blds.",
})
_BASE_KW = re.compile(r"\btrên\s+", re.I)
_CAP_KW = re.compile(r"\b(?:tối\s+đa|không\s+quá)\s+", re.I)
_TRIGGER_KW = re.compile(r"\b(?:khi|sau\s+khi|trễ\s+hạn|quá\s+hạn)\s+", re.I)


def _normalize_wraps(text: str) -> str:
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def named_headings(text):
    for match in _NAMED_HEADING.finditer(text):
        if not _REFERENCE_LEAD_IN.search(text[max(0, match.start() - 40):match.start()]):
            yield match


def canonical_cross_ref(text):
    return " ".join(text.upper().split())


def _is_sentence_period(text: str, dot_idx: int) -> bool:
    if dot_idx > 0 and dot_idx + 1 < len(text) and text[dot_idx - 1].isdigit() and text[dot_idx + 1].isdigit():
        return False
    if dot_idx >= 1 and text[dot_idx - 1:dot_idx + 3].lower() == "v.v.":
        return False
    if dot_idx >= 3 and text[dot_idx - 3:dot_idx + 1].lower() == "v.v.":
        return False
    start = dot_idx
    while start > 0 and text[start - 1].isalpha():
        start -= 1
    if start < dot_idx and text[start:dot_idx + 1].lower() in _VI_ABBREVIATIONS:
        return False
    return True


def _starts_sentence_boundary(text, index):
    char = text[index]
    return char in "\r\n;!?" or (char == "." and _is_sentence_period(text, index))


def _contact_identifier_spans(text):
    for label in _CONTACT_LABEL.finditer(text):
        first = _CONTACT_FIRST_GROUP.match(text, label.end())
        if not first or _DATE_NUMERIC.match(text, label.end()):
            continue
        start, end = first.span()
        first_count = count = len(first[0].removeprefix("+"))
        name = label["label"].lower()
        is_tax_code = name == "mst" or name.startswith("mã")
        while count <= 10 and end < len(text) and text[end] in ". -":
            if _DATE_NUMERIC.match(text, end + 1):
                break
            group = _CONTACT_NEXT_GROUP.match(text, end)
            if not group:
                break
            digits = len(group["digits"])
            tax_suffix = is_tax_code and count == 10 and group[0][0] == "-" and digits == 3
            if not tax_suffix and first_count > 4:
                break
            if (not tax_suffix and (count >= 10 or name == "hotline" and count == 8)
                    and _CONTACT_DURATION.match(text, group.end())):
                break
            if count + digits > 13:
                break
            count += digits
            end = group.end()
        if 10 <= count <= 13:
            yield start, end


def _sentence_window_after(text: str, pos: int, width: int = 70) -> str:
    norm = _normalize_wraps(text[pos:min(len(text), pos + width)])
    for i, ch in enumerate(norm):
        if ch in "!?" or (ch == "." and _is_sentence_period(norm, i)):
            return norm[:i]
    return norm


def _sentence_window_before(text: str, pos: int, width: int = 70) -> str:
    norm = _normalize_wraps(text[max(0, pos - width):pos])
    for i in range(len(norm) - 1, -1, -1):
        ch = norm[i]
        if ch in "!?" or (ch == "." and _is_sentence_period(norm, i)):
            return norm[i + 1:]
    return norm


def _extract_clause_phrase(window_text: str, keyword_pattern: re.Pattern[str]) -> str | None:
    match = keyword_pattern.search(window_text)
    if not match:
        return None
    end = len(window_text)
    for i in range(match.end(), len(window_text)):
        ch = window_text[i]
        if ch in ",;!?" or (ch == "." and _is_sentence_period(window_text, i)):
            end = i
            break
    phrase = window_text[match.end():end].strip()
    return phrase or None


def extract_direct_modalities(node: dict) -> list[tuple[str, str, tuple[int, int]]]:
    """Extract direct modality spans on a node, preserving the 'bên phải' party-noun guard (F-10)."""
    text = node.get("own_text", "")
    found: list[tuple[str, str, tuple[int, int]]] = []
    spans: list[tuple[int, int]] = []
    for group, matcher in _MODALITY:
        for match in matcher.finditer(text):
            s, e = match.span()
            if any(s < ce and cs < e for cs, ce in spans):
                continue
            if group == "OBLIGATION" and text[max(0, s - 5):s].lower().endswith("bên "):
                continue
            spans.append((s, e))
            found.append((group, match.group(0), (s, e)))
    return found


def _number_parts(text, left, right):
    """Scan each character once, retaining malformed/Unicode neighbours as evidence."""
    index = left
    while index < right:
        if not (text[index].isdecimal() or text[index] in _NUMBER_SEPARATORS):
            index += 1
            continue
        start = index
        while index < right and text[index] in _NUMBER_SEPARATORS:
            index += 1
        digits_start = index
        while index < right and (text[index].isdecimal() or text[index] in _NUMBER_SEPARATORS):
            index += 1
        if digits_start == index:
            continue
        prefix = text[start:digits_start]
        if (prefix and set(prefix) == {"."} and len(prefix) >= 3 or
                len(prefix) == 1 and prefix in ".," and
                (start == left and left > 0 or start > left and
                 (text[start - 1].isalnum() or text[start - 1] == "_"))):
            start = digits_start
        if start > left and text[start - 1] in "-−+":
            # Unary signs attach only after whitespace or opening/delimiter punctuation.
            if start == 1 or text[start - 2].isspace() or text[start - 2] in "([{:;,=":
                start -= 1
        yield start, index


def _ordinal_number(text, start, end):
    raw = text[start:end].removesuffix(".")
    if not (1 <= len(raw) <= 4 and raw.isascii() and raw.isdecimal()):
        return False
    word_end, label = start, ""
    for _ in range(2):
        while word_end > 0 and text[word_end - 1].isspace():
            word_end -= 1
        word_start = word_end
        while word_start > 0 and text[word_start - 1].isalpha():
            word_start -= 1
        if word_start == word_end:
            return False
        label = text[word_start:word_end].lower() + (" " + label if label else "")
        if label in _ORDINAL_LABELS:
            return True
        word_end = word_start
    return False


def _numeric_tokens(text, barriers):
    left = 0
    for right, barrier_end in [*barriers, (len(text), len(text))]:
        pending = None
        can_group = False
        for start, end in _number_parts(text, left, right):
            raw = text[start:end]
            groups = raw.replace(",", ".").split(".")
            following = (not raw.startswith(("-", "−", "+")) and
                         (raw.startswith("000") or not raw.isascii()
                          or len(groups[0]) == 3 and all(group.isdecimal() for group in groups)))
            if (pending and can_group and start - pending[1] == 1
                    and text[pending[1]] in _GROUP_SPACES and following):
                pending = pending[0], end
                can_group = len(groups) == 1
                continue
            if pending:
                yield pending
            pending = start, end
            first = raw.lstrip("-−+")
            can_group = (first.isascii() and first.isdecimal() and 1 <= len(first) <= 3
                         and not first.startswith("0") and not _ordinal_number(text, start, end))
        if pending:
            yield pending
        left = barrier_end


def _number_matches(matcher, text, tokens):
    previous = None
    for start, end in tokens:
        match = matcher.match(text, end)
        if match:
            number = text[start:end]
            separator = _RANGE_SEPARATOR.fullmatch(text, previous[1], start) if previous else None
            if (separator and not _ordinal_number(text, *previous)
                    and (not separator["scale"] or matcher is _MONEY)):
                start = previous[0]
            yield start, number, match
        previous = start, end


def _number_ambiguity(number, value):
    if any(char in _GROUP_SPACES for char in number):
        return "SPACE_GROUPED_NUMBER"
    if number.startswith(("-", "−", "+")):
        return "SIGNED_NUMBER"
    return "INVALID_NUMBER_FORMAT" if value is None else None


def _additional_money_matches(text, tokens, reference_start):
    for start, end in tokens:
        suffix = _BARE_SCALE.match(text, end)
        if suffix and (_NON_MONEY_SCALE.match(text, suffix.start("scale"))
                       or _CURRENCY_START.match(text, suffix.end())):
            suffix = None
        prefix = _MONEY_PREFIX.search(text, max(reference_start, start - 24), start)
        if not (suffix or prefix):
            continue
        money_start = prefix.start() if prefix else start
        # These forms need a clean boundary and monetary context to distinguish them
        # from attached identifiers, dates, and quantities with an unspecified unit.
        context_start = max(reference_start, money_start - 80)
        for index in range(money_start - 1, context_start - 1, -1):
            if _starts_sentence_boundary(text, index):
                context_start = index + 1
                break
        before = text[context_start:money_start]
        if not (prefix and prefix["currency"] == "$") and not _ADDITIONAL_MONEY_CONTEXT.search(before):
            if money_start - len(before) != reference_start or before.strip():
                continue
            if ((prefix and prefix.end("currency") == start)
                    or (not prefix and suffix.start("scale") == end)):
                continue
        number_end = end
        if prefix and not suffix and text[end - 1] in ".," and text[end - 2].isdecimal():
            number_end -= 1
        money_end = suffix.end() if suffix else number_end
        if _MONEY_END.match(text, money_end):
            yield (money_start, money_end, text[start:number_end], suffix["scale"] if suffix else None,
                   prefix["currency"].strip() if prefix else None)


def _spelled_amount(tail):
    word_match = _SPELLED.search(tail)
    offset = 0
    # Scan disjoint closing-parenthesis segments, preserving nested opening text.
    for part in tail.split(")")[:-1]:
        opening = part.find("(")
        if opening >= 0 and _NUMBER_WORD.search(part, opening):
            start = len(part[:opening].rstrip())
            if word_match is None or offset + start < word_match.start():
                return part[start:] + ")"
        offset += len(part) + 1
    return word_match.group() if word_match else None


def _grouped_integer(raw, separator):
    groups = raw.split(separator)
    return (len(groups) > 1 and 1 <= len(groups[0]) <= 3 and not groups[0].startswith("0")
            and all(group.isascii() and group.isdecimal() for group in groups)
            and all(len(group) == 3 for group in groups[1:]))


def _decimal(raw, *, decimal_comma=False):
    # The public numeric fields accept unsigned values; preserve signed values as raw.
    if raw.startswith(("-", "−", "+")):
        return None
    # HEAD accepted a sentence dot following an already grouped integer.
    if not decimal_comma and raw.endswith(".") and raw.count(".") >= 2 and _grouped_integer(raw[:-1], "."):
        raw = raw[:-1]
    groups = raw.replace(",", ".").split(".")
    if (not all(group.isascii() and group.isdecimal() for group in groups)
            or len(groups[0]) > 1 and groups[0].startswith("0")
            and (len(groups) > 1 or not groups[0].strip("0"))):
        return None
    value = raw
    if "," in raw and "." in raw:
        decimal_mark = "," if raw.rfind(",") > raw.rfind(".") else "."
        grouping = "." if decimal_mark == "," else ","
        integer, fraction = raw.rsplit(decimal_mark, 1)
        if raw.count(decimal_mark) != 1 or not _grouped_integer(integer, grouping):
            return None
        value = integer.replace(grouping, "") + "." + fraction
    elif "," in raw or "." in raw:
        separator = "," if "," in raw else "."
        integer, fraction = raw.split(separator, 1)
        if raw.count(separator) > 1:
            if not _grouped_integer(raw, separator):
                return None
            value = raw.replace(separator, "")
        elif _grouped_integer(raw, separator) and not (separator == "," and decimal_comma):
            value = integer + fraction
        else:
            value = integer + "." + fraction
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def canonical_decimal(value):
    """Return a stable fixed-point Decimal representation for the JSON boundary."""
    decimal = value if isinstance(value, Decimal) else Decimal(str(value))
    rendered = format(decimal, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


def _calendar(value):
    if not value:
        return "UNSPECIFIED"
    return "WORKING" if value.lower().startswith("làm") else "CALENDAR"


def _evidence(node, start, end):
    segments = node.get("source_segments") or []
    evidence = []
    for segment in segments:
        if segment["own_end"] <= start or segment["own_start"] >= end:
            continue
        left = max(start, segment["own_start"]) - segment["own_start"]
        right = min(end, segment["own_end"]) - segment["own_start"]
        exact = segment.get("raw_exact", False)
        evidence.append({"page": segment["page"], "clean_start": segment["clean_start"] + left,
                         "clean_end": segment["clean_start"] + right, "raw_exact": exact,
                         "raw_start": segment["raw_start"] + left if exact else segment["raw_start"],
                         "raw_end": segment["raw_start"] + right if exact else segment["raw_end"],
                         "source_node_id": node.get("node_id")})
    if not evidence:
        evidence.append({"page": 1, "clean_start": start, "clean_end": end, "raw_start": start,
                         "raw_end": end, "raw_exact": False, "source_node_id": node.get("node_id")})
    return evidence


def _entity(node, signal_type, match, **values):
    start, end = match.span()
    return _entity_at(node, signal_type, start, end, **values)


def _entity_at(node, signal_type, start, end, **values):
    raw = node["own_text"][start:end]
    return {"entity_id": f"{signal_type.lower()}-{start}-{end}", "signal_type": signal_type,
            "raw_text": raw, "char_start": start, "char_end": end,
            "source_evidence": _evidence(node, start, end), **values}


def _money_entity(node, start, end, amount, currency, *, number=None, spelled=None, ambiguity=None):
    normalized = " ".join(part for part in (amount, currency) if part) if amount is not None else None
    return _entity_at(node, "MONEY", start, end, money_amount=amount, money_currency=currency,
                      money_numeric_raw=number, money_spelled_raw=spelled, normalized_value=normalized,
                      is_ambiguous=bool(ambiguity), ambiguity_reason=ambiguity)


def _overlaps(start, end, entities):
    return any(start < item["char_end"] and item["char_start"] < end for item in entities)


def _date_entity(node, match, claimed):
    day, month, year = (int(match.group(name)) for name in ("day", "month", "year"))
    try:
        iso = date(year, month, day).isoformat()
        ambiguous, reason = False, None
    except ValueError:
        iso, ambiguous, reason = None, True, "INVALID_DATE"
    item = _entity(node, "DATE", match, date_iso=iso, is_ambiguous=ambiguous, ambiguity_reason=reason,
                   normalized_value=iso)
    claimed.append(item)
    return item


def _mask_excluded_spans(text: str, exclude_spans) -> str:
    """Replace excluded spans with same-length spaces (preserving newlines) so char offsets remain exact."""
    if not exclude_spans:
        return text
    chars = list(text)
    n = len(chars)
    for start, end in exclude_spans:
        s = max(0, start)
        e = min(n, end)
        for i in range(s, e):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def extract_entities(
    node,
    parent=None,
    *,
    max_entities=None,
    parent_modalities=None,
    exclude_spans=None,
    include_extensions=True,
    required_named_targets=(),
    _premasked_text: str | None = None,
):
    """Extract explicit entities and optional inherited modality evidence.

    Returned values are plain dictionaries so the worker can serialize them before
    the parent process performs strict schema validation.
    """
    if max_entities is None:
        max_entities = config.MAX_B3_ENTITIES_PER_NODE
    raw_text_full = node.get("own_text", "")
    if _premasked_text is not None:
        text = _premasked_text
    else:
        text = _mask_excluded_spans(raw_text_full, exclude_spans) if exclude_spans else raw_text_full
    entities = []
    claimed = []
    identifier_spans = list(_contact_identifier_spans(text))
    identifier_ends = [end for _, end in identifier_spans]
    spelled_parentheticals = []

    def overlaps_identifier(start, end):
        index = bisect_right(identifier_ends, start)
        return index < len(identifier_spans) and identifier_spans[index][0] < end

    def add(item):
        if not _overlaps(item["char_start"], item["char_end"], claimed):
            claimed.append(item)
            entities.append(item)
            if len(entities) > max_entities:
                raise AlignmentResultTooLargeError("B3 entity limit exceeded")

    for matcher in (_DATE_WORDS, _DATE_NUMERIC):
        for match in matcher.finditer(text):
            if (not _overlaps(*match.span(), claimed)
                    and not overlaps_identifier(*match.span())):
                add(_date_entity(node, match, []))

    reference_start = node.get("body_offset", 0)
    for match in _CROSS_REF.finditer(text, reference_start):
        start, end = match.span()
        if _overlaps(start, end, claimed):
            continue
        raw = match.group(0)
        lowered = " ".join(raw.lower().split())
        unresolved = any(term in lowered for term in ("nêu trên", "nói trên", "này", "trên đây"))
        target = None if unresolved else canonical_cross_ref(raw)
        add(_entity_at(node, "CROSS_REF", start, end, cross_ref_target=target,
                    normalized_value=target, evidence_scope="UNRESOLVED" if unresolved else "EXPLICIT",
                    is_ambiguous=unresolved, ambiguity_reason="RELATIVE_REFERENCE" if unresolved else None))

    barriers = sorted((item["char_start"], item["char_end"]) for item in claimed)
    if reference_start:
        barriers = [(0, reference_start)] + [(max(start, reference_start), end)
                                           for start, end in barriers if end > reference_start]
    numeric_tokens = list(_numeric_tokens(text, barriers))

    def add_numeric_money(start, end, number, scale, raw_currency, *, is_range=False, has_prefix=False):
        value = _decimal(number)
        if scale and value is not None:
            # Shift exactly: Decimal multiplication can round long contract amounts.
            sign, digits, exponent = value.as_tuple()
            value = Decimal((sign, digits, exponent + _SCALE[scale.lower()]))
        currency = _CURRENCY[raw_currency.lower()] if raw_currency else None
        ambiguity = _number_ambiguity(number, value)
        grouping_number = number.lstrip("-−+")
        if grouping_number.endswith("."):
            grouping_number = grouping_number[:-1]
        if value is not None and ((not scale and grouping_number.count(".") == 1
                                  and _grouped_integer(grouping_number, "."))
                                 or (not (has_prefix and currency in {"USD", "JPY"}) and grouping_number.count(",") == 1
                                     and _grouped_integer(grouping_number, ","))):
            ambiguity = "GROUPING_SEPARATOR_AMBIGUOUS"
        if is_range:
            ambiguity = "RANGE_NUMBER"
        if _overlaps(start, end, claimed):
            return
        parenthetical = _SPELLED_PARENTHETICAL.match(text, end)
        if parenthetical and _NUMBER_WORD.search(parenthetical[0]):
            spelled = parenthetical[0]
            spelled_parentheticals.append(parenthetical.span())
        else:
            spelled = _spelled_amount(text[end:end + 24])
        amount = canonical_decimal(value) if value is not None else None
        add(_money_entity(node, start, end, amount, currency, number=number, spelled=spelled,
                          ambiguity=ambiguity or ("NUMERIC_SPELLED_CONFLICT" if spelled else None)))

    for start, number, match in _number_matches(_MONEY, text, numeric_tokens):
        add_numeric_money(start, match.end(), number, match["scale"], match["currency"],
                          is_range=start + len(number) != match.start())

    for start, number, match in _number_matches(_PERCENT, text, numeric_tokens):
        if _overlaps(start, match.end(), claimed):
            continue
        rate = _decimal(number, decimal_comma=True)
        ambiguity = _number_ambiguity(number, rate)
        # "1.025%" may mean 1025 or 1.025. A zero integer part or a comma settles it as a decimal.
        if (number.count(".") == 1 and "," not in number and len(number.rsplit(".", 1)[1]) == 3
                and number.split(".", 1)[0] != "0" and rate is not None):
            rate, ambiguity = None, "GROUPING_SEPARATOR_AMBIGUOUS"
        if text[start:match.start()] != number:
            ambiguity = "RANGE_NUMBER"
        rate_text = canonical_decimal(rate) if rate is not None else None
        period = {"ngày": "DAY", "tháng": "MONTH", "năm": "YEAR"}.get(
            (match.group("slash") or match.group("each") or "").lower(), "NONE")
        before = _sentence_window_before(text, start, 70)
        after = _sentence_window_after(text, match.end(), 70)
        pct_base = _extract_clause_phrase(after, _BASE_KW)
        pct_cap = _extract_clause_phrase(after, _CAP_KW) or _extract_clause_phrase(before, _CAP_KW)
        pct_trigger = _extract_clause_phrase(after, _TRIGGER_KW) or _extract_clause_phrase(before, _TRIGGER_KW)
        add(_entity_at(node, "PERCENTAGE", start, match.end(), percentage_rate=rate_text,
                    percentage_period=period, percentage_base=pct_base,
                    percentage_cap=pct_cap,
                    percentage_trigger=pct_trigger,
                    normalized_value=f"{rate_text} {period}" if rate_text is not None else None,
                    is_ambiguous=bool(ambiguity), ambiguity_reason=ambiguity))

    duration_tokens = numeric_tokens
    if identifier_spans:
        # An identifier must not become the first limb of a duration range
        # or group with a following three-digit duration.
        duration_barriers = list(barriers)
        for start, end in identifier_spans:
            if end > reference_start:
                duration_barriers.append((max(start, reference_start), end))
        duration_tokens = _numeric_tokens(text, sorted(duration_barriers))
    for start, number, match in _number_matches(_DURATION, text, duration_tokens):
        if (_overlaps(start, match.end(), claimed)
                or _CITATION_CODE_PREFIX.search(text, max(0, start - 24), start)
                or overlaps_identifier(start, match.start())):
            continue
        value = _decimal(number, decimal_comma=True)
        ambiguity = _number_ambiguity(number, value)
        if text[start:match.start()] != number:
            ambiguity = "RANGE_NUMBER"
        value_text = canonical_decimal(value) if value is not None else None
        unit = _UNIT[match.group("unit").lower()]
        add(_entity_at(node, "DURATION", start, match.end(), duration_value=value_text, duration_unit=unit,
                    calendar_type=_calendar(match.group("calendar")),
                    normalized_value=f"{value_text} {unit} {_calendar(match.group('calendar'))}" if value_text is not None else None,
                    is_ambiguous=bool(ambiguity), ambiguity_reason=ambiguity))

    for group, matcher in _MODALITY:
        for match in matcher.finditer(text):
            if _overlaps(*match.span(), claimed):
                continue
            # ``bên phải`` is a party noun, not a modality phrase.
            if group == "OBLIGATION" and text[max(0, match.start() - 5):match.start()].lower().endswith("bên "):
                continue
            add(_entity(node, "MODALITY", match, modality_group=group, normalized_value=group))

    # Extended patterns claim evidence only after the existing extractors finish.
    named_matches = (_NAMED_REFERENCE.finditer(text, reference_start)
                     if include_extensions or required_named_targets else ())
    for match in named_matches:
        start, end = match.span()
        target = canonical_cross_ref(match[0])
        if not include_extensions and target not in required_named_targets:
            continue
        context = text[max(0, start - 80):start]
        body_context = text[max(reference_start, start - 80):start]
        if (_REFERENCE_LEAD_IN.search(context)
                or (_INLINE_REFERENCE_CONTEXT.search(body_context) and not _HEADING_TAIL.match(text, end))):
            add(_entity_at(node, "CROSS_REF", start, end, cross_ref_target=target,
                           normalized_value=target, evidence_scope="EXPLICIT",
                           is_ambiguous=False, ambiguity_reason=None))

    extra_money = _additional_money_matches(text, numeric_tokens, reference_start) if include_extensions else ()
    for start, end, number, scale, currency in extra_money:
        if not _overlaps(start, end, claimed):
            add_numeric_money(start, end, number, scale, currency, has_prefix=currency is not None)

    spelled_matches = _SPELLED_MONEY.finditer(text, reference_start) if include_extensions else ()
    for match in spelled_matches:
        start, end = match.span()
        if any(left <= start and end <= right for left, right in spelled_parentheticals):
            continue
        if _SPELLED_AMOUNT_PREFIX.search(text[max(reference_start, start - 24):start]):
            continue
        if any(item.get("money_spelled_raw") and 0 <= start - item["char_end"] <= 24
               and match.group() in item["money_spelled_raw"] for item in claimed):
            continue
        parts = {key: value.lower() for key, value in match.groupdict().items() if value}
        units = {**_DIGIT_WORDS, "mốt": 1, "tư": 4, "lăm": 5}
        hundred = _DIGIT_WORDS.get(parts.get("hundreds"), 0)
        tens = _DIGIT_WORDS.get(parts.get("tens"), int("teen" in parts))
        value = hundred * 100 + tens * 10 + units.get(parts.get("units") or parts.get("single"), 0)
        amount = str(value * 10 ** _SCALE[parts["scale"]])
        add(_money_entity(node, start, end, amount, _CURRENCY[parts["currency"]]))

    if not any(item["signal_type"] == "MODALITY" for item in entities) and parent:
        inherited_pool = parent_modalities if parent_modalities is not None else extract_direct_modalities(parent)
        if inherited_pool:
            group, raw_text, span = inherited_pool[0]
            entities.append({"entity_id": f"inherited-{group.lower()}-{node.get('node_id', 'node')}",
                             "signal_type": "MODALITY", "raw_text": raw_text, "char_start": 0,
                             "char_end": 0, "normalized_value": group, "modality_group": group,
                             "evidence_scope": "INHERITED", "context_source_node_id": parent.get("node_id"),
                             "source_evidence": _evidence(parent, *span)})
    return sorted(entities, key=lambda item: (item["char_start"], item["char_end"], item["entity_id"]))
