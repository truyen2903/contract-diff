"""Shared, order-sensitive OCR evidence for both review and second reading."""
import re
import unicodedata

# Include standalone operators: word spans can consist of a sign alone.
CRITICAL = re.compile(
    r"—(?=\s*\d)|\d+(?:[.,/:\-]\d+)*|[+−–﹣－%％‰±<>=≤≥()₫$€£¥₹₩฿₽-]|"
    r"(?<![^\W\d])(?:đồng|đ|vnđ|vnd|usd|eur|gbp|jpy|cny|aud|cad|chf|sgd|thb)(?![^\W\d])|"
    r"\b(?:không|chưa|chẳng|cấm|trừ|được|phải|miễn|not|without|void|never|no|ngày|tháng|năm|trăm)\b",
    re.IGNORECASE,
)


def critical_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).casefold()
    return CRITICAL.findall(text)
