"""Shared, order-sensitive OCR evidence for both review and second reading."""
import re
import unicodedata

# Unicode Sc (including full-width and supplementary symbols), plus the
# Currency Symbols block for signs newer than the runtime Unicode database.
CURRENCIES = (
    r"$¢£¤¥֏؋߾߿৲৳৻૱௹฿៛\u20a0-\u20cf꠸﷼﹩＄￠￡￥￦"
    r"\U00011fdd-\U00011fe0\U0001e2ff\U0001ecb0"
)

# Include standalone operators: word spans can consist of a sign alone.
CRITICAL = re.compile(
    r"\d+(?:[.,/:\-]\d+)*|[+−‐‑‒–—―﹘﹣－＋%％‰±<>=≤≥()-]|"
    rf"[{CURRENCIES}]|"
    r"(?<![^\W\d])(?:đồng|đ|vnđ|vnd|usd|eur|gbp|jpy|cny|aud|cad|chf|sgd|thb)(?![^\W\d])|"
    # Diff spans may contain just the month, even when the full date has digits.
    r"(?<![^\W\d])(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![^\W\d])|"
    r"\b(?:neither|nor|none|nobody|nothing|nowhere|cannot|unless|except|non|"
    r"[a-z]+n['’]t|không|chưa|chẳng|chả|đừng|cấm|trừ|được|phải|miễn|not|without|void|never|no|ngày|tháng|năm|trăm)\b",
    re.IGNORECASE,
)


def critical_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).casefold()
    return CRITICAL.findall(text)
