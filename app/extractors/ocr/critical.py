"""Critical legal token classification and confusable/diacritic doubt tagging (money, number, date, percent, negation)."""

from __future__ import annotations

import re
import unicodedata

from app.extractors.ocr.models import CriticalKind, OCRWord


_PUNCT_STRIP = " \t\r\n.,;:!?()[]{}<>\"'“”‘’«»`~"

_DATE_TOKEN_RE = re.compile(
    r"^(?:[0-9OoIl]{1,2}[/-][0-9OoIl]{1,2}[/-][0-9OoIl]{2,4}"
    r"|[0-9OoIl]{4}[/-][0-9OoIl]{1,2}[/-][0-9OoIl]{1,2}"
    r"|[0-9OoIl]{1,2}\.[0-9OoIl]{1,2}\.[0-9OoIl]{4})$"
)
_PERCENT_TOKEN_RE = re.compile(r"^[+\-−–]?[0-9OoIl|SB]+(?:[.,][0-9OoIl|SB]+)*[%‰]$")
_PERCENT_CORRUPT_RE = re.compile(r"^[+\-−–]?\d+(?:[.,]\d+)*(?:0/0|o/o|/0)$", re.IGNORECASE)

_CURRENCY_CODES = r"(?:vnđ|vnd|vnð|vnÐ|usd|eur|jpy|gbp|sgd|cny|rmb|aud|cad|chf|hkd|krw|thb)"
_INLINE_MONEY_RE = re.compile(
    rf"^[+\-−–]?(?:[$€£¥₫]\s*[0-9OoIl|SB][0-9OoIl|SB.,]*"
    rf"|[0-9OoIl][0-9OoIl.,]*\s*(?:[$€£¥₫]|{_CURRENCY_CODES}|đồng|dong|đông|dồng|đ|d)"
    rf"|{_CURRENCY_CODES}\s*[0-9OoIl][0-9OoIl.,]*)$",
    re.IGNORECASE,
)
_CORRUPT_DOLLAR_RE = re.compile(r"^[SCE]\d{1,3}(?:,\d{3})+(?:\.\d{2})?$")
_DATE_SLASH_AS_DIGIT_RE = re.compile(
    r"^(?:\d{1,2}[/-]\d{2}[17](?:19|20)\d{2}|\d{1,2}[17]\d{2}[/-](?:19|20)\d{2}|[0-3]\d[17][01]\d[17](?:19|20)\d{2})$"
)
_BARE_INTEGER_RE = re.compile(r"^\d+$")
_NUMERIC_LIKE_RE = re.compile(r"^[+\-−–]?\d+(?:[.,/\-]\d+)*$")
_HAS_DIGIT_RE = re.compile(r"\d")
_THREE_DIGIT_GROUP_RE = re.compile(r"^\d{3}$")

_MIXED_CONFUSABLE_RE = re.compile(
    r"^(?=[0-9OoIl|SB.,+\-−/]+$)(?=.*[0-9])(?=.*[OoIl|SB])[0-9OoIl|SB][0-9OoIl|SB.,/\-]*$"
)
_BAR_CONFUSABLE_RE = re.compile(r"^(?=.*[Il|])[1Il|]{2,5}$")
_ZERO_BAR_CONFUSABLE_RE = re.compile(r"^(?=.*[OoIl|])[0-9OoIl|]{2,6}$")
_SINGLE_DIGIT_CONFUSABLES = frozenset({"O", "o", "l", "|"})
_CONTEXT_CONFUSABLE_RE = re.compile(r"^[0-9OoIl|SB]+(?:[.,][0-9OoIl|SB]+)*$")

_CURRENCY_WORDS = frozenset({
    "vnđ", "vnd", "vnð", "vnÐ", "vn0", "vnb",
    "usd", "eur", "jpy", "gbp", "sgd", "cny", "rmb", "aud", "cad", "chf", "hkd", "krw", "thb",
    "$", "€", "£", "¥", "₫",
})
_AMBIGUOUS_VN_CURRENCY = frozenset({"đồng", "dong", "đông", "dồng", "đ", "d"})
_SCALE_WORDS = frozenset({"nghìn", "ngàn", "triệu", "tỷ", "tỉ"})

_MONEY_CONTEXT_WORDS = frozenset({
    "giá", "phí", "tiền", "tổng", "cọc", "lương", "thưởng", "phạt", "thuế", "cước",
    "amount", "price", "total", "fee", "cost", "payment", "sum", "value", "deposit",
})
_PERCENT_CONTEXT_WORDS = frozenset({
    "suất", "thuế", "gtgt", "vat", "khấu", "lệ", "phạt", "quá", "đa", "ứng",
    "interest", "tax", "discount", "penalty",
})
_NUMERIC_LABEL_WORDS = frozenset({
    "số", "so", "điều", "dieu", "khoản", "khoan", "mục", "muc", "đợt", "dot",
    "section", "article", "clause", "item", "part", "page",
})

# Exact negations and ALL diacritic/tone variants (no hardcoded neighbor whitelist)
_VI_NEGATIONS = frozenset({"không", "chưa", "chẳng", "chả", "đừng", "chớ", "cấm", "miễn"})
_VI_NEGATION_SKELETONS = frozenset({"khong", "chua", "chang", "cha", "dung", "cho", "cam", "mien"})
_VI_NEGATION_TYPOS = frozenset({"khôg", "kh0ng", "knông", "khôn", "khog"})
_EN_NEGATIONS = frozenset({"not", "never", "neither", "nor", "none", "without", "unless", "void"})

_EN_MONTHS = frozenset({
    "jan", "january", "feb", "february", "mar", "march", "apr", "april", "may",
    "jun", "june", "jul", "july", "aug", "august", "sep", "sept", "september",
    "oct", "october", "nov", "november", "dec", "december",
})


def _clean_token(raw: str) -> str:
    return unicodedata.normalize("NFC", raw).strip(_PUNCT_STRIP)


def _ascii_skeleton(token: str) -> str:
    decomp = unicodedata.normalize("NFD", token.casefold().replace("đ", "d"))
    return "".join(ch for ch in decomp if not unicodedata.combining(ch))


def _is_numeric_amount_token(cleaned: str) -> bool:
    if not cleaned:
        return False
    return bool(
        _NUMERIC_LIKE_RE.match(cleaned)
        or _MIXED_CONFUSABLE_RE.match(cleaned)
        or _BAR_CONFUSABLE_RE.match(cleaned)
        or _ZERO_BAR_CONFUSABLE_RE.match(cleaned)
        or cleaned in _SINGLE_DIGIT_CONFUSABLES
    )


def has_mixed_glyph_confusable(raw: str) -> str | None:
    """Return specific confusable reason if token exhibits 1/I/l/|, 0/O, 5/S, 8/B, or letter-in-digit ambiguity."""
    cleaned = _clean_token(raw)
    if not cleaned:
        return None
    if _CORRUPT_DOLLAR_RE.match(cleaned):
        return "confusable_currency_dollar_S"
    if _BAR_CONFUSABLE_RE.match(cleaned):
        return "confusable_glyph_1_I_l"
    if _MIXED_CONFUSABLE_RE.match(cleaned):
        return "confusable_glyph_digit_letter"
    if cleaned in ("O", "o"):
        return "confusable_letter_O_for_zero"
    if cleaned in _SINGLE_DIGIT_CONFUSABLES or _ZERO_BAR_CONFUSABLE_RE.match(cleaned):
        return "confusable_glyph_for_digit"
    # Letters directly mixed with digits inside the same unhyphenated sub-token (e.g. "12a", "1,O00")
    for part in cleaned.split("-"):
        if _HAS_DIGIT_RE.search(part) and any(ch.isalpha() for ch in part):
            return "letters_in_digit_token"
    if ".." in cleaned or ",," in cleaned or ".," in cleaned or ",." in cleaned:
        return "malformed_number_separator"
    if "." in cleaned and "," in cleaned:
        last_sep = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        tail = cleaned.rsplit(last_sep, 1)[1]
        if len(tail) == 3 and tail.isdigit():
            return "ambiguous_thousand_decimal_separator"
    return None


def has_ambiguous_currency(raw: str, critical: CriticalKind | None) -> str | None:
    """Detect dong sign read as letter đ/d, corrupted VND codes, or $ read as S."""
    if critical != "money":
        return None
    norm = unicodedata.normalize("NFC", raw).strip()
    cleaned = _clean_token(norm)
    low = cleaned.casefold()
    if _CORRUPT_DOLLAR_RE.match(cleaned):
        return "confusable_currency_dollar_S"
    if low in ("đ", "d", "dong", "đông", "dồng", "vnð", "vnÐ", "vn0", "vnb"):
        return "ambiguous_currency_dong_sign"
    if re.search(r"[0-9OoIl]\s*[đd]$", cleaned, re.IGNORECASE):
        return "ambiguous_currency_dong_sign"
    return None


def classify_single_token(raw: str) -> tuple[CriticalKind | None, str | None]:
    """Return (critical_kind, structural_doubt_reason) for an isolated token."""
    norm_raw = unicodedata.normalize("NFC", raw).strip()
    if not norm_raw:
        return None, None
    cleaned = _clean_token(norm_raw)
    if not cleaned:
        return None, None
    low = cleaned.casefold()

    conf_reason = has_mixed_glyph_confusable(norm_raw)

    if norm_raw.startswith("(") and norm_raw.endswith(")") and (_HAS_DIGIT_RE.search(cleaned) or conf_reason):
        if _INLINE_MONEY_RE.match(cleaned) or _CORRUPT_DOLLAR_RE.match(cleaned):
            amb_c = has_ambiguous_currency(cleaned, "money")
            return "money", amb_c or conf_reason
        if _PERCENT_TOKEN_RE.match(cleaned):
            return "percent", conf_reason
        return "number", conf_reason

    if _DATE_SLASH_AS_DIGIT_RE.match(cleaned):
        return "date", "suspected_date_slash_read_as_digit"
    if _DATE_TOKEN_RE.match(cleaned) and (_HAS_DIGIT_RE.search(cleaned) or cleaned.count("/") + cleaned.count("-") >= 2):
        date_doubt = "confusable_glyph_in_date" if re.search(r"[OoIl]", cleaned) else None
        return "date", date_doubt

    if _PERCENT_CORRUPT_RE.match(cleaned):
        return "percent", "percent_read_as_digits"
    if _PERCENT_TOKEN_RE.match(cleaned) or (cleaned.endswith(("%", "‰")) and _HAS_DIGIT_RE.search(cleaned)):
        p_doubt = "confusable_glyph_in_percent" if re.search(r"[OoIl|SB]", cleaned) else conf_reason
        return "percent", p_doubt

    if _CORRUPT_DOLLAR_RE.match(cleaned):
        return "money", "confusable_currency_dollar_S"
    if _INLINE_MONEY_RE.match(cleaned) or low in _CURRENCY_WORDS:
        amb_c = has_ambiguous_currency(norm_raw, "money")
        m_doubt = "confusable_glyph_in_money" if (not _HAS_DIGIT_RE.search(cleaned) and low not in _CURRENCY_WORDS) else None
        return "money", amb_c or m_doubt or conf_reason

    if low in _VI_NEGATIONS or low in _EN_NEGATIONS or low == "no":
        return "negation", None
    if _ascii_skeleton(low) in _VI_NEGATION_SKELETONS or low in _VI_NEGATION_TYPOS:
        return "negation", "dropped_vietnamese_tone_on_negation"

    if cleaned in ("O", "o"):
        return "number", "confusable_letter_O_for_zero"
    if _BAR_CONFUSABLE_RE.match(cleaned):
        return "number", "confusable_glyph_1_I_l"
    if cleaned in _SINGLE_DIGIT_CONFUSABLES or _ZERO_BAR_CONFUSABLE_RE.match(cleaned):
        return "number", "confusable_glyph_for_digit"
    if _MIXED_CONFUSABLE_RE.match(cleaned):
        return "number", "confusable_glyph_digit_letter"
    if _HAS_DIGIT_RE.search(cleaned):
        return "number", conf_reason

    return None, None


def classify_line_words(words: list[OCRWord]) -> None:
    """Classify all words in a line in-place and populate structural `doubt_reason` when ambiguous."""
    n = len(words)
    if n == 0:
        return

    cleaned = [_clean_token(w.text) for w in words]
    lowered = [c.casefold() for c in cleaned]
    labels: list[CriticalKind | None] = []
    reasons: list[str | None] = []

    for w in words:
        lbl, rsn = classify_single_token(w.text)
        labels.append(lbl)
        reasons.append(rsn)

    # 1. Confusable letters inside numeric/currency/label contexts (e.g. "$ O", "SO USD", "Section I")
    for i in range(n):
        if labels[i] is not None or not cleaned[i] or not _CONTEXT_CONFUSABLE_RE.match(cleaned[i]):
            continue
        prev_num_ctx = i >= 1 and (lowered[i - 1] in _CURRENCY_WORDS or lowered[i - 1] in _NUMERIC_LABEL_WORDS)
        next_num_ctx = i + 1 < n and (
            cleaned[i + 1] in ("%", "‰")
            or lowered[i + 1] in _CURRENCY_WORDS
            or lowered[i + 1] in _SCALE_WORDS
        )
        if prev_num_ctx or next_num_ctx:
            labels[i] = "number"
            reasons[i] = "confusable_glyph_in_numeric_context"

    # 2. Vietnamese & English multi-word dates
    for i in range(n):
        if lowered[i] in ("ngày", "ngay") and i + 3 < n and lowered[i + 2] in ("tháng", "thang"):
            if _is_numeric_amount_token(cleaned[i + 1]) and _is_numeric_amount_token(cleaned[i + 3]):
                labels[i + 1] = "date"
                labels[i + 3] = "date"
                if i + 5 < n and lowered[i + 4] in ("năm", "nam") and _is_numeric_amount_token(cleaned[i + 5]):
                    labels[i + 5] = "date"
        elif lowered[i] in ("năm", "nam") and i + 1 < n and re.fullmatch(r"(?:19|20)[0-9OoIl]{2}", cleaned[i + 1]):
            if i >= 2 and lowered[i - 2] in ("tháng", "thang") and _is_numeric_amount_token(cleaned[i - 1]):
                labels[i - 1] = "date"
                labels[i + 1] = "date"
        elif lowered[i] in _EN_MONTHS:
            if i >= 1 and re.fullmatch(r"[0-9OoIl]{1,2}", cleaned[i - 1]):
                labels[i - 1] = "date"
            if i + 1 < n and re.fullmatch(r"[0-9OoIl]{1,4}", cleaned[i + 1]):
                labels[i + 1] = "date"
            if i + 2 < n and re.fullmatch(r"(?:19|20)[0-9OoIl]{2}", cleaned[i + 2]):
                labels[i + 2] = "date"

    # 3. Explicit split percent ("<num> %", "<num> phần trăm", "<num> percent")
    for i in range(n):
        if _is_numeric_amount_token(cleaned[i]) and labels[i] != "date":
            if i + 1 < n and cleaned[i + 1] in ("%", "‰"):
                labels[i] = "percent"
                labels[i + 1] = "percent"
            elif i + 2 < n and lowered[i + 1] in ("phần", "phan") and lowered[i + 2] in ("trăm", "tram"):
                labels[i] = "percent"
            elif i + 1 < n and lowered[i + 1] in ("percent", "pct"):
                labels[i] = "percent"

    # 4. Split numbers where '.' or ',' separator was dropped ("1 850 000")
    i = 0
    while i < n:
        if _NUMERIC_LIKE_RE.match(cleaned[i]) and len(cleaned[i]) <= 3 and labels[i] not in ("date",):
            j = i + 1
            while j < n and _THREE_DIGIT_GROUP_RE.match(cleaned[j]):
                gap = words[j].bbox[0] - words[j - 1].bbox[2]
                char_h = max(4.0, words[j].bbox[3] - words[j].bbox[1])
                if gap > 1.8 * char_h:
                    break
                j += 1
            if j >= i + 2:
                for k in range(i, j):
                    reasons[k] = reasons[k] or "split_number_possible_dropped_separator"
                i = j
                continue
        i += 1

    # 5. Contextual money patterns
    # group_end[k]: first index >= k whose token is not a bare three-digit group (computed once, O(n)).
    group_end = [n] * (n + 1)
    for k in range(n - 1, -1, -1):
        group_end[k] = group_end[k + 1] if _THREE_DIGIT_GROUP_RE.match(cleaned[k]) else k
    # scale_end[k]: end of the scale-word run starting at k, honouring the "tỷ lệ/số/trọng" and
    # "triệu tập" exceptions, so the per-start scan below is O(1) instead of re-walking the run.
    scale_end = [n] * (n + 1)
    for k in range(n - 1, -1, -1):
        if lowered[k] not in _SCALE_WORDS:
            scale_end[k] = k
        elif lowered[k] == "tỷ" and k + 1 < n and lowered[k + 1] in ("lệ", "số", "trọng"):
            scale_end[k] = k
        elif lowered[k] == "triệu" and k + 1 < n and lowered[k + 1] == "tập":
            scale_end[k] = k
        else:
            scale_end[k] = scale_end[k + 1]
    covered_until = 0  # a later start inside an already labelled money run cannot add anything new
    for i in range(n):
        if i < covered_until:
            continue
        if not _is_numeric_amount_token(cleaned[i]) or labels[i] in ("date", "percent"):
            continue

        j = group_end[i + 1]

        scale_start = j
        j = scale_end[j]
        has_scale = j > scale_start

        has_following_currency = j < n and (
            lowered[j] in _CURRENCY_WORDS or lowered[j] in _AMBIGUOUS_VN_CURRENCY
        )
        if has_following_currency:
            curr_doubt = has_ambiguous_currency(words[j].text, "money")
            for k in range(i, j + 1):
                labels[k] = "money"
                if curr_doubt and k == j:
                    reasons[k] = reasons[k] or curr_doubt
                elif curr_doubt and k < scale_start:
                    reasons[k] = reasons[k] or curr_doubt
            covered_until = j + 1
            continue

        if has_scale:
            ctx_window = set(lowered[max(0, i - 6) : i])
            if ctx_window & _MONEY_CONTEXT_WORDS:
                for k in range(i, j):
                    labels[k] = "money"
                    reasons[k] = reasons[k] or "missing_explicit_currency_after_scale"
                covered_until = j
                continue

        if i >= 1 and lowered[i - 1] in _CURRENCY_WORDS:
            curr_doubt = has_ambiguous_currency(words[i - 1].text, "money")
            labels[i - 1] = "money"
            labels[i] = "money"
            if curr_doubt:
                reasons[i - 1] = reasons[i - 1] or curr_doubt
                reasons[i] = reasons[i] or curr_doubt
            continue

    # 5b. Suspected '%' read as '96'/'89' inside explicit percentage clauses
    if set(lowered) & _PERCENT_CONTEXT_WORDS:
        for i in range(n):
            if labels[i] == "number" and re.fullmatch(r"\d{0,2}(?:[.,]\d{1,2})?(?:96|89)", cleaned[i]):
                labels[i] = "percent"
                reasons[i] = reasons[i] or "suspected_percent_read_as_digits"

    # 6. "No" followed by a bare integer may be ordinal or negation
    for i in range(n):
        if labels[i] == "negation" and lowered[i] == "no":
            if i + 1 < n and _BARE_INTEGER_RE.match(cleaned[i + 1]):
                reasons[i] = reasons[i] or "ambiguous_negation_or_ordinal_number"

    for w, lbl, rsn in zip(words, labels, reasons):
        w.critical = lbl
        if rsn and not w.doubt_reason:
            w.doubt_reason = rsn
