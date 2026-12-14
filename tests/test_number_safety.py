"""Invented regression cases for bounded extraction and conservative number values.

Deferred by scope: compound scales, prefix currencies, bare scales without currency,
money billing periods (finding 13), the spelled-amount window (14), and remaining
direct-NFD/full-width-percent/VNÐ/layout-digit recognition issues (15).
"""

import random
import re
import subprocess
import sys
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest

from app.core.jobs import compare_structured_texts
from app.engines.entity_delta import _key, pair_entities
from app.engines.entity_extractor import extract_entities
from app.engines.review_priority import classify_pair
from app.extractors import layout_cleaner
from app.schemas.alignment import StructuredComparisonResponse


def extract(text):
    return extract_entities({"node_id": "number-test", "own_text": text})


@pytest.mark.parametrize("seed", ["1", "1.", "1,", "1 ", "widget ", "(một "])
@pytest.mark.parametrize("entry", ["unit", "job"])
def test_adversarial_100k_finishes_within_bound(seed, entry):
    # A child timeout kills a regressed regex instead of hanging the test suite.
    script = """
import sys
from app.core.jobs import compare_structured_texts
from app.engines.entity_extractor import extract_entities
seed, entry = sys.argv[1:]
text = (seed * (100_000 // len(seed) + 1))[:100_000]
if entry == 'unit':
    assert extract_entities({'own_text': text}) == []
else:
    result = compare_structured_texts(text, text)
    assert result['alignments']
    assert result['semantic_stage']['status'] in ('COMPLETE', 'INCOMPLETE_BUDGET')
"""
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-c", script, seed, entry],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
        encoding="utf-8", timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert time.perf_counter() - started < 10


@pytest.mark.parametrize("number", ["1.234,5", "1,234.5", "1.234.567,89", "1,234,567.89", "1..234"])
@pytest.mark.parametrize("unit,kind", [("%", "PERCENTAGE"), (" USD", "MONEY"), (" ngày", "DURATION")])
def test_whole_number_is_captured_without_a_suffix(number, unit, kind):
    text = "Mức áp dụng: " + number + unit
    found = [entity for entity in extract(text) if entity["signal_type"] == kind]
    assert len(found) == 1
    assert found[0]["raw_text"] == number + unit
    assert text[found[0]["char_start"]:found[0]["char_end"]] == number + unit


# old, new, material change (including uncertainty), normalized old value
NUMBER_PAIRS = [
    ("1,000.50 USD", "1.000,50 USD", False, "1000.5"),
    ("1,000.50 USD", "1000.50 USD", False, "1000.5"),
    ("1.000,5000 USD", "1000,5 USD", False, "1000.5"),
    ("1,234,567 USD", "1.234.567 USD", False, "1234567"),
    ("100.000 đồng", "100.000 VND", False, "100000"),
    ("1.234,5%", "1234,5%", False, "1234.5"),
    ("1,234,567%", "1234567%", False, "1234567"),
    ("0,025%/ngày", "0.025%/ngày", False, "0.025"),
    ("1,234 ngày", "1.2340 ngày", False, "1.234"),
    ("0.025 ngày", "0,025 ngày", False, "0.025"),
    ("1.234 ngày", "1234 ngày", False, "1234"),
    ("0,025 USD", "0.025 USD", False, "0.025"),
    ("1,000.50 USD", "100050 USD", True, "1000.5"),
    ("0,025%/ngày", "25%/ngày", True, "0.025"),
    ("0.025 USD", "25 USD", True, "0.025"),
    ("1,234%", "1234%", True, "1.234"),
    ("1,234 USD", "1234 USD", True, "1234"),
    ("1,234 triệu đồng", "1234 triệu đồng", True, "1234000000"),
    ("1..000 USD", "1000 USD", True, None),
    ("1,00,000 USD", "100000 USD", True, None),
    ("1,00.50 USD", "100.50 USD", True, None),
    ("1.000,5,0 USD", "1000.50 USD", True, None),
    ("1,00,000%", "100000%", True, None),
    ("1.00.000 ngày", "100000 ngày", True, None),
    ("1..2 ngày", "1..3 ngày", True, None),
    ("1..2%", "1..3%", True, None),
    ("123. USD", "123 USD", True, None),
    (".025%", "25%", True, None),
    (",025 USD", "25 USD", True, None),
    ("10000000000000000000000000001 triệu đồng", "10000000000000000000000000002 triệu đồng",
     True, "10000000000000000000000000001000000"),
]


@pytest.mark.parametrize("old,new", [("1,000.50 USD", "100050 USD"), ("0,025%/ngày", "25%/ngày")])
def test_reproduced_wrong_no_value_change_in_structured_job(old, new):
    template = "Điều 1: Thanh toán\n1. Các bên thống nhất mức {} áp dụng cho hợp đồng thử nghiệm này."
    result = compare_structured_texts(template.format(old), template.format(new))
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert any(delta["is_value_changed"] for delta in row["entity_deltas"])
    assert row["needs_review"] is True
    assert row["review_priority"] == "CRITICAL"


@pytest.mark.parametrize("old,new,changed,value", NUMBER_PAIRS)
def test_number_pairs_at_unit_and_structured_job_levels(old, new, changed, value):
    old_entities, new_entities = extract(old), extract(new)
    assert len(old_entities) == len(new_entities) == 1
    left = old_entities[0]
    field = {"MONEY": "money_amount", "PERCENTAGE": "percentage_rate", "DURATION": "duration_value"}[left["signal_type"]]
    assert left[field] == value
    if value is None:
        assert left["normalized_value"] is None
        assert left["is_ambiguous"] and left["ambiguity_reason"]
        assert left["raw_text"] == old
    changes = [{"type": "replace", "old_span": {"start": 0, "end": len(old)},
                "new_span": {"start": 0, "end": len(new)}}]
    deltas = pair_entities(old_entities, new_entities, changes)
    assert deltas and all(delta["is_value_changed"] is changed for delta in deltas)
    priority = classify_pair("MODIFIED", "CLAUSE", False, [], deltas, old_entities, new_entities)
    if changed:
        assert priority["needs_review"] is True

    template = "Điều 1: Mức áp dụng\n1. Các bên thống nhất áp dụng mức {} cho nghĩa vụ theo hợp đồng thử nghiệm này."
    checked = StructuredComparisonResponse.model_validate(compare_structured_texts(template.format(old), template.format(new)))
    assert checked.semantic_stage.status == "COMPLETE"
    row = next(row for row in checked.alignments if row.node_type == "CLAUSE")
    assert row.entity_deltas and all(delta.is_value_changed is changed for delta in row.entity_deltas)
    if changed:
        assert row.needs_review is True
        assert row.review_priority in ("HIGH", "CRITICAL")


@pytest.mark.parametrize("raw", ["1,,234", "1.23.456", "1,23.45", "1.234,5,6", "1,", "0,000,000", ".025", ",025"])
@pytest.mark.parametrize("unit", [" USD", "%", " ngày"])
def test_malformed_number_is_retained_as_ambiguous(raw, unit):
    entity, = extract(raw + unit)
    assert entity["raw_text"] == raw + unit
    assert entity["normalized_value"] is None
    assert entity["is_ambiguous"] is True
    assert entity["ambiguity_reason"]


@pytest.mark.parametrize("kind,field,unit", [("MONEY", "money_amount", " USD"),
                                           ("PERCENTAGE", "percentage_rate", "%"),
                                           ("DURATION", "duration_value", " ngày")])
@pytest.mark.parametrize("ambiguous,value", [(True, "1234"), (False, None)])
def test_key_does_not_cancel_uncertain_or_unparsed_numeric_text(kind, field, unit, ambiguous, value):
    left = {"signal_type": kind, field: value, "is_ambiguous": ambiguous, "raw_text": "1,234" + unit}
    right = {**left, "raw_text": "1234" + unit}
    assert _key(left) != _key(right)
    assert _key(left) == _key(dict(left))


@pytest.mark.parametrize("tail", [" (một (đô la))", " (một (abc))", " (abc) (một (abc))", " bằng chữ một trăm"])
def test_spelled_money_evidence_survives_nested_parentheses(tail):
    money, = extract("100 USD" + tail)
    assert money["is_ambiguous"] is True
    assert money["money_spelled_raw"] and "một" in money["money_spelled_raw"]
    template = "Điều 1: Thanh toán\n1. Các bên thống nhất mức {} áp dụng cho hợp đồng thử nghiệm này."
    result = compare_structured_texts(template.format("100 USD" + tail), template.format("100 USD"))
    row = next(row for row in result["alignments"] if row["node_type"] == "CLAUSE")
    assert row["old_entities"][0]["is_ambiguous"] is True
    assert row["needs_review"] is True


@pytest.mark.parametrize("text,kind,field,value", [
    ("Giá là100.000 đồng.", "MONEY", "money_amount", "100000"),
    ("Giá,100.000 đồng.", "MONEY", "money_amount", "100000"),
    ("Tổng:...100.000 đồng", "MONEY", "money_amount", "100000"),
    ("Mức phạt.5% giá trị", "PERCENTAGE", "percentage_rate", "5"),
    ("giá USD100 USD", "MONEY", "money_amount", "100"),
    ("chậm30 ngày", "DURATION", "duration_value", "30"),
    ("từ.15/03/2026", "DATE", "date_iso", "2026-03-15"),
    ("Giá 100.000. đồng", "MONEY", "money_amount", "100000"),
    ("Mục1.100% giá trị", "PERCENTAGE", "percentage_rate", None),
])
def test_head_boundary_entities_survive(text, kind, field, value):
    entity, = [item for item in extract(text) if item["signal_type"] == kind]
    assert entity[field] == value
    if value is None:
        assert entity["raw_text"] == "1.100%" and entity["is_ambiguous"]
        assert entity["ambiguity_reason"] == "GROUPING_SEPARATOR_AMBIGUOUS"


@pytest.mark.parametrize("space", [" ", "\u00a0", "\u2007", "\u2009", "\u202f", "\t"])
@pytest.mark.parametrize("unit,kind,field", [(" đồng", "MONEY", "money_amount"),
                                           ("%", "PERCENTAGE", "percentage_rate"),
                                           (" ngày", "DURATION", "duration_value")])
def test_space_grouped_numbers_preserve_raw_and_require_review(space, unit, kind, field):
    old, new = (f"Giá {value}{space}000{unit}." for value in (100, 200))
    old_entities, new_entities = extract(old), extract(new)
    left, = old_entities
    assert left["signal_type"] == kind
    assert left["raw_text"] == f"100{space}000{unit}"
    if kind == "MONEY":
        assert left["money_numeric_raw"] == f"100{space}000"
    assert left[field] is None
    assert left["is_ambiguous"] and left["ambiguity_reason"] == "SPACE_GROUPED_NUMBER"
    changes = [{"old_span": {"start": 0, "end": len(old)}, "new_span": {"start": 0, "end": len(new)}}]
    delta, = pair_entities(old_entities, new_entities, changes)
    assert delta["is_value_changed"] is True
    assert classify_pair("MODIFIED", "CLAUSE", False, [], [delta], old_entities, new_entities)["needs_review"]
    template = "Điều 1: Giá áp dụng\n1. Các bên thống nhất {} Theo hợp đồng thử nghiệm."
    result = StructuredComparisonResponse.model_validate(compare_structured_texts(template.format(old), template.format(new)))
    row = next(row for row in result.alignments if row.node_type == "CLAUSE")
    assert any(delta.is_value_changed for delta in row.entity_deltas)
    assert row.needs_review


# Frozen copies of HEAD patterns; do not derive the oracle from production regexes.
HEAD_NUMERIC_PATTERNS = [
    ("DATE", re.compile(r"\bngày\s+(?P<day>\d{1,2})\s+tháng\s+(?P<month>\d{1,2})\s+năm\s+(?P<year>\d{4})\b", re.I)),
    ("DATE", re.compile(r"\b(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})\b")),
    ("MONEY", re.compile(r"(?P<number>\d[\d.,]*)(?:\s*(?P<scale>tỷ|triệu|nghìn|ngàn))?\s*(?P<currency>VNĐ|VND|đồng|đ|USD|EUR|JPY)\b", re.I)),
    ("PERCENTAGE", re.compile(r"(?P<rate>\d+(?:[.,]\d+)?)\s*(?:%|phần\s+trăm)(?:\s*/\s*(?P<slash>ngày|tháng|năm))?(?:\s*(?:mỗi|theo)\s+(?P<each>ngày|tháng|năm))?", re.I)),
    ("DURATION", re.compile(r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>giờ|ngày|tuần|tháng|năm)(?:\s+(?P<calendar>lịch|dương\s+lịch|theo\s+lịch|làm\s+việc|làm\s+các\s+ngày))?", re.I)),
    ("CROSS_REF", re.compile(r"\b(?:điểm\s+[a-z]\s+)?(?:khoản\s+\d+\s+)?điều\s+\d+(?:\.\d+)?|\b(?:khoản|điểm|điều)\s+(?:nêu\s+trên|nói\s+trên|này|trên\s+đây)\b", re.I)),
]


def head_decimal(raw):
    value = raw.replace(" ", "")
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind(".") and len(value.rsplit(",", 1)[1]) <= 2:
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "").replace(".", "")
    elif "," in value:
        tail = value.rsplit(",", 1)[1]
        value = value.replace(",", ".") if len(tail) <= 2 else value.replace(",", "")
    elif value.count(".") > 1:
        value = value.replace(".", "")
    elif "." in value and len(value.rsplit(".", 1)[1]) == 3:
        value = value.replace(".", "")
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def head_numeric_entities(text):
    found = []
    for kind, pattern in HEAD_NUMERIC_PATTERNS:
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for _, start, end, _, _ in found):
                continue
            raw_number = None
            if kind == "DATE":
                try:
                    value = date(*(int(match[name]) for name in ("year", "month", "day"))).isoformat()
                except ValueError:
                    value = None
            elif kind == "CROSS_REF":
                raw = match.group().lower()
                value = None if any(word in raw for word in ("nêu trên", "nói trên", "này", "trên đây")) else " ".join(raw.split()).upper()
            else:
                raw_number = match[{"MONEY": "number", "PERCENTAGE": "rate", "DURATION": "value"}[kind]]
                value = head_decimal(raw_number)
                if value is None:
                    continue
                if kind == "MONEY" and match["scale"]:
                    value *= {"tỷ": Decimal("1e9"), "triệu": Decimal("1e6"),
                              "nghìn": Decimal("1e3"), "ngàn": Decimal("1e3")}[match["scale"].lower()]
            found.append((kind, *match.span(), raw_number, value))
    return found


def test_seeded_entity_differential_against_head():
    rng = random.Random(20261201)
    atoms = ["0", "1", "5", "15", "100", "000", "2026", ".", ",", "..", "/", "-",
             " ", "\u00a0", "\t", "Giá", "là", "chậm", "từ", "Mục", "ngày", "tháng", "năm",
             "đồng", "USD", "VND", "triệu", "%", "phần trăm", "(", ")", "[", "]",
             "Điều", "khoản", "điểm", "nêu trên"]
    numbers = ["100.000", "100.000.", "1.234,5", "1,234.5", "0,025", "1,234", "1..234",
               "1,00,000", "100 000", "100\u00a0000", "5", "15/03/2026", "31/02/2026"]
    texts = ["".join(rng.choices(atoms, k=rng.randint(1, 24))) for _ in range(4000)]
    texts += ["".join(rng.choices(atoms, k=rng.randint(0, 5))) + rng.choice(numbers)
              + rng.choice([" đồng", "USD", "%", " ngày", " triệu đồng", " phần trăm"])
              + "".join(rng.choices(atoms, k=rng.randint(0, 5))) for _ in range(4000)]
    prefixes = ["15/03/2026 ", "15/03/2026,", "15/03/2026. ", "ngày 15 tháng 3 năm 2026. ",
                "tại Điều 5, ", "theo Điều 2. ", "theo khoản 1 điều 2. ", "Điều 1. ",
                "1. ", "1.1. ", "Đợt 1 ", "Năm 2026, ", "1   ", "Giá,", "Tổng:...", "Mức phạt."]
    texts += [prefix + number + unit for prefix in prefixes
              for number in ("100.000", "500.000", "100", "5", "1,234.5", "100 000")
              for unit in (" USD", " đồng", "%", " ngày")]
    categories = set()
    field = {"MONEY": "money_amount", "PERCENTAGE": "percentage_rate", "DURATION": "duration_value",
             "DATE": "date_iso", "CROSS_REF": "cross_ref_target"}
    # Independent, explicit grammars: punctuation or arbitrary whitespace cannot widen spans.
    contiguous = r"[-−+]?[.,]*[0-9]+(?:[.,]+[0-9]+)*[.,]*"
    spaced = r"[-−+]?[1-9][0-9]{0,2}(?:[ \u00a0\u2007\u2009\u202f\t][0-9]{3})+(?:[.,][0-9]+)?"
    ranged = rf"(?:{contiguous}|{spaced})\s*(?:-|−|đến)\s*(?:{contiguous}|{spaced})"
    for text in texts:
        old = head_numeric_entities(text)
        new = [e for e in extract(text) if e["signal_type"] in field]
        for reference in HEAD_NUMERIC_PATTERNS[-1][1].finditer(text):
            if any(kind == "DATE" and reference.start() < end and start < reference.end()
                   for kind, start, end, _, _ in old):
                continue
            assert any(entity["signal_type"] == "CROSS_REF"
                       and (entity["char_start"], entity["char_end"]) == reference.span()
                       for entity in new), ("REFERENCE_DISAPPEARED", text, reference.group(), new)
        covered = set()
        for kind, start, end, raw, value in old:
            refs = [e for e in new if e["signal_type"] == "CROSS_REF"]
            if kind in ("MONEY", "PERCENTAGE", "DURATION") and any(
                    start < ref["char_end"] and ref["char_start"] < end for ref in refs):
                # HEAD's numeric-first order could read the article number as an amount.
                categories.add("REFERENCE_PROTECTED")
                continue
            candidates = [(i, e) for i, e in enumerate(new) if e["signal_type"] == kind
                          and e["char_start"] <= start and e["char_end"] >= end]
            # A wider whole-token entity must retain every entity HEAD found.
            assert candidates, ("HEAD_ENTITY_DISAPPEARED", text, (kind, start, end, raw, value), new)
            index, entity = candidates[0]
            covered.add(index)
            current = entity[field[kind]]
            current = Decimal(current) if current is not None and kind not in ("DATE", "CROSS_REF") else current
            if (start, end, value) == (entity["char_start"], entity["char_end"], current):
                continue
            if entity["char_start"] < start or entity["char_end"] > end:
                assert kind not in ("DATE", "CROSS_REF") and raw is not None
                assert entity["char_end"] == end, (text, entity)
                suffix = text[start + len(raw):end]
                whole = text[entity["char_start"]:end - len(suffix)]
                if re.fullmatch(spaced, whole):
                    assert entity["is_ambiguous"] and entity["normalized_value"] is None
                    categories.add("STRICT_SPACE_GROUP_RETAINED")
                elif re.fullmatch(ranged, whole):
                    assert entity["is_ambiguous"] and entity["ambiguity_reason"] == "RANGE_NUMBER"
                    categories.add("RANGE_RETAINED")
                else:
                    assert re.fullmatch(contiguous, whole), (text, whole, entity)
                    assert not any(char.isspace() for char in whole)
                    categories.add("CONTIGUOUS_NUMBER_RETAINED")
            elif current is None:
                assert entity["is_ambiguous"]
                if entity["ambiguity_reason"] == "GROUPING_SEPARATOR_AMBIGUOUS":
                    assert kind == "PERCENTAGE" and re.fullmatch(r"[0-9]+\.[0-9]{3}", raw)
                    categories.add("THREE_DECIMAL_PERCENTAGE_RETAINED")
                else:
                    assert entity["ambiguity_reason"] in ("INVALID_NUMBER_FORMAT", "SIGNED_NUMBER")
                    categories.add("MALFORMED_NUMBER_RETAINED")
            else:
                # HEAD erased mixed decimal marks, comma precision >2, or 0.xxx.
                assert raw is not None and ("," in raw or "." in raw and
                                           (raw.startswith("0") or len(raw.split(".")[0]) > 3))
                categories.add("DECIMAL_INTERPRETATION_CORRECTED")
        for index, entity in enumerate(new):
            if index not in covered:
                if entity["signal_type"] == "CROSS_REF":
                    assert HEAD_NUMERIC_PATTERNS[-1][1].fullmatch(entity["raw_text"])
                    assert any(start < entity["char_end"] and entity["char_start"] < end
                               for kind, start, end, _, _ in old if kind in ("MONEY", "PERCENTAGE", "DURATION"))
                    categories.add("REFERENCE_RECOVERED")
                    continue
                if entity["signal_type"] in ("MONEY", "PERCENTAGE", "DURATION"):
                    swallowed = [match for kind, pattern in HEAD_NUMERIC_PATTERNS
                                 if kind == entity["signal_type"] for match in pattern.finditer(text)
                                 if match.start() < entity["char_start"] and match.end() == entity["char_end"]
                                 and any(match.start() < end and start < entity["char_start"]
                                         for old_kind, start, end, _, _ in old
                                         if old_kind in ("DATE", "CROSS_REF"))]
                    if swallowed:
                        categories.add("NUMBER_RECOVERED_AT_BARRIER")
                        continue
                # Whole malformed tokens were sometimes entirely absent at HEAD.
                assert entity["is_ambiguous"] and entity["normalized_value"] is None, (text, old, entity)
                categories.add("MALFORMED_NUMBER_NEWLY_VISIBLE")
    assert categories == {"CONTIGUOUS_NUMBER_RETAINED", "STRICT_SPACE_GROUP_RETAINED", "RANGE_RETAINED",
                          "MALFORMED_NUMBER_RETAINED", "DECIMAL_INTERPRETATION_CORRECTED",
                          "MALFORMED_NUMBER_NEWLY_VISIBLE", "REFERENCE_PROTECTED", "REFERENCE_RECOVERED",
                          "NUMBER_RECOVERED_AT_BARRIER", "THREE_DECIMAL_PERCENTAGE_RETAINED"}


HEAD_LAYOUT_PATTERNS = {
    "PAGE_SUFFIX": re.compile(r"^(?P<prefix>.*?)[ \t]*(?:trang|page)[ \t]+(?P<page>[0-9]+)[ \t]*(?:/|trên|of)[ \t]*(?P<total>[0-9]+)$", re.I),
    "TRAILING_PAGE_NUMBER": re.compile(r"[ \t]*(?:(?:trang|page)[ \t]+[0-9]+(?:[ \t]*(?:/|trên|of)[ \t]*[0-9]+)?|(?<![0-9/])[0-9]+[ \t]*(?:/|trên|of)[ \t]*[0-9]+|-[ \t]*[0-9]+[ \t]*-)$", re.I),
    "PROTECTED_CONTENT": re.compile(r"[0-9][0-9.,]*[ \t]*(?:đồng|tỷ|triệu|nghìn)\b|(?<![^\W\d_])(?:vnđ|vnd|usd|eur)(?![^\W\d_])|%|[0-9]{1,2}[ \t]*[/.-][ \t]*[0-9]{1,2}[ \t]*[/.-][ \t]*[0-9]{2,4}|\b(?:phải|không được|có nghĩa vụ|có quyền|cam kết|chịu trách nhiệm)\b", re.I),
}


def match_signature(match):
    if match is None:
        return None
    return match.span(), match.group(), match.groups(), match.groupdict(), [match.span(i) for i in range(1, len(match.groups()) + 1)]


def test_seeded_layout_differential_against_head():
    rng = random.Random(4102026)
    atoms = ["1", "000", "15", "2026", ".", ",", "..", "/", "of", "trên", "trang", "PAGE", "-",
             " ", "\t", "\n", "\u00a0", "x", "đồng", "triệu", "phải", "USD", "%", "(", ")"]
    texts = ["".join(rng.choices(atoms, k=rng.randint(0, 30))) for _ in range(5000)]
    texts += ["".join(rng.choices(atoms, k=rng.randint(0, 8))) + suffix
              for suffix in ["  Trang 1 / 2", "\tpage 001 of 002\n", "1..2 đồng", "...123 triệu",
                             "1 / 2", "\t- 1 -", "15 . 03 . 2026", "1.1.1", "1" * 50]
              for _ in range(100)]
    for text in texts:
        for name, old in HEAD_LAYOUT_PATTERNS.items():
            new = getattr(layout_cleaner, name)
            method = "match" if name == "PAGE_SUFFIX" else "search"
            assert match_signature(getattr(new, method)(text)) == match_signature(getattr(old, method)(text)), (name, text)
            if name == "TRAILING_PAGE_NUMBER":
                assert new.sub("", text) == old.sub("", text)


@pytest.mark.parametrize("name", list(HEAD_LAYOUT_PATTERNS))
def test_layout_adversarial_100k(name):
    script = """
import sys, time
from app.extractors import layout_cleaner
pattern = getattr(layout_cleaner, sys.argv[1])
for seed in ('1', '1.', '1..', ' ', '\\t', 'long nonmatching line '):
    text = (seed * (100_000 // len(seed) + 1))[:100_000]
    started = time.perf_counter()
    result = pattern.match(text) if sys.argv[1] == 'PAGE_SUFFIX' else pattern.search(text)
    assert result is None
    if sys.argv[1] == 'TRAILING_PAGE_NUMBER':
        assert pattern.sub('', text) == text
    elapsed = time.perf_counter() - started
    print(sys.argv[1], repr(seed), f'{elapsed:.6f}s', flush=True)
    assert elapsed < 2
"""
    result = subprocess.run([sys.executable, "-c", script, name], capture_output=True,
                            text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("entry", ["unit", "job"])
def test_doubled_separator_adversarial_100k(entry):
    # Reuse the existing child-process guard without changing its parametrization.
    test_adversarial_100k_finishes_within_bound("1..", entry)


@pytest.mark.parametrize("unit", [" USD", "%", " ngày"])
def test_ambiguous_key_keeps_all_space_groups(unit):
    old, new = extract("100 000" + unit), extract("100 001" + unit)
    assert _key(old[0]) != _key(new[0])


@pytest.mark.parametrize("raw", ["100 000.123", "100\u00a0000,123", "100 000 000"])
def test_space_grouping_reason_survives_other_separators(raw):
    entity, = extract(raw + " USD")
    assert entity["money_numeric_raw"] == raw
    assert entity["money_amount"] is None
    assert entity["ambiguity_reason"] == "SPACE_GROUPED_NUMBER"


def structured_row(old, new):
    template = "Điều 1: Mức áp dụng\n1. Các bên thống nhất {} cho hợp đồng thử nghiệm này."
    checked = StructuredComparisonResponse.model_validate(
        compare_structured_texts(template.format(old), template.format(new)))
    assert checked.semantic_stage.status == "COMPLETE"
    return next(row for row in checked.alignments if row.node_type == "CLAUSE")


# Findings 1, 2 and 7: contextual numbers cannot eat a following value or reference.
@pytest.mark.parametrize("prefix,old,new,kind,raw", [
    ("Từ ngày 01/01/2026, ", "100.000.000 đồng sẽ được thanh toán.",
     "999.000.000 đồng sẽ được thanh toán.", "MONEY", "100.000.000 đồng"),
    *[(prefix, "100 USD", "999 USD", "MONEY", "100 USD") for prefix in
      ("15/03/2026 ", "15/03/2026. ", "15/03/2026,", "tại Điều 5, ")],
    ("ngày 15 tháng 3 năm 2026. ", "30 ngày", "60 ngày", "DURATION", "30 ngày"),
    ("15/03/2026, ", "5%", "6%", "PERCENTAGE", "5%"),
    ("theo Điều 2. ", "30 ngày", "60 ngày", "DURATION", "30 ngày"),
    ("theo khoản 1 điều 2. ", "5%", "6%", "PERCENTAGE", "5%"),
    *[(prefix, amount, amount.replace("100", "200").replace("500", "600"), "MONEY", amount)
      for prefix, amount in (("1. ", "100.000 đồng"), ("1.1. ", "500.000 đồng"),
                             ("Năm 2026, ", "100.000 đồng"), ("Đợt 1 ", "500.000 đồng"),
                             ("1   ", "500.000 đồng"))],
    ("Điều 1. ", "100% giá trị", "90% giá trị", "PERCENTAGE", "100%"),
])
def test_context_barriers_preserve_values_end_to_end(prefix, old, new, kind, raw):
    row = structured_row(prefix + old, prefix + new)
    values = [entity for entity in row.old_entities if entity.signal_type == kind]
    assert len(values) == 1 and values[0].raw_text == raw
    expected = [item for item in extract(prefix) if item["signal_type"] in ("DATE", "CROSS_REF")]
    for entity in expected:
        assert any(item.signal_type == entity["signal_type"] and item.raw_text == entity["raw_text"]
                   for item in row.old_entities)
        assert any(item.signal_type == entity["signal_type"] and item.raw_text == entity["raw_text"]
                   for item in row.new_entities)
    signal = {"MONEY": "MONEY_CHANGE", "DURATION": "DATE_DURATION_CHANGE",
              "PERCENTAGE": "PERCENTAGE_CHANGE"}[kind]
    deltas = [delta for delta in row.entity_deltas if delta.signal_type == signal]
    assert len(deltas) == 1 and deltas[0].is_value_changed
    assert deltas[0].old_entity.raw_text == raw
    assert deltas[0].pairing_status == "PAIRED"
    if kind == "DURATION":
        assert row.review_priority == "HIGH"
    else:
        assert row.needs_review and row.review_priority == "CRITICAL"


# Findings 3-6, 8, 11-13: assert actual value deltas through the worker entry point.
ROUND_THREE_PAIRS = [
    ("100 000 triệu đồng", "100 000 tỷ đồng"),
    ("1..5 đồng", "1..5 triệu đồng"),
    ("1,00,000 nghìn đồng", "1,00,000 tỷ đồng"),
    *[(raw + unit, "25" + unit) for raw in ("０.０２５", "00.025")
      for unit in ("%", " triệu đồng", " ngày")],
    ("０,０００,０００ USD", "0 USD"),
    ("00,000,000 USD", "0 USD"),
    ("00.000,50 USD", "0.50 USD"),
    ("1.234. USD", "1234 USD"),
    ("100.000. đồng", "100.000 đồng"),
    ("1000,500.25 USD", "1000500.25 USD"),
    ("1000.500%", "1000500%"),
    ("1000.500 triệu đồng", "1000500 triệu đồng"),
    ("1000.000 ngày", "1000000 ngày"),
    ("01.234%", "1234%"),
    ("01,234.50 USD", "1234.50 USD"),
    ("..025%", "25%"),
    (",,025 USD", "25 USD"),
    *[(f"100{space}000 USD", new) for space in ("\u2009", "\u202f", "\u2007", "\t")
      for new in (f"200{space}000 USD", "0 USD")],
    ("Phí điều chỉnh là -100 USD", "Phí điều chỉnh là 100 USD"),
    ("Đợt 2 +100 USD", "Đợt 2 100 USD"),
    ("-5%", "+5%"),
    ("−100.000 đồng", "100.000 đồng"),
    ("10-20%", "5-20%"),
    ("100-200 USD", "50-200 USD"),
    ("100 - 200 USD", "50 - 200 USD"),
    ("từ 100.000 đến 200.000 đồng", "từ 50.000 đến 200.000 đồng"),
    ("1．000 USD", "2．000 USD"),
    ("1，000 USD", "2，000 USD"),
    ("1０0 USD", "100 USD"),
]


@pytest.mark.parametrize("old,new", ROUND_THREE_PAIRS)
def test_round_three_value_changes_are_visible_end_to_end(old, new):
    row = structured_row(old, new)
    deltas = [delta for delta in row.entity_deltas if delta.is_value_changed]
    assert len(deltas) == 1, row.entity_deltas
    delta, = deltas
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity and delta.new_entity
    assert delta.signal_type in ("MONEY_CHANGE", "PERCENTAGE_CHANGE", "DATE_DURATION_CHANGE")
    if delta.signal_type == "DATE_DURATION_CHANGE":
        assert row.review_priority == "HIGH"
    else:
        assert row.needs_review and row.review_priority == "CRITICAL"


@pytest.mark.parametrize("raw", ["00", "00.025", "０.０２５", "０,０００,０００",
                                 "00,000,000", "00.000,50", "1000,500.25", "01,234.50",
                                 "..025", ",,025", "1．000", "1，000", "1０0"])
def test_unsafe_numeric_evidence_is_whole_and_unnormalised(raw):
    entity, = extract(raw + " USD")
    assert entity["raw_text"] == raw + " USD"
    assert entity["money_numeric_raw"] == raw
    assert entity["money_amount"] is None and entity["normalized_value"] is None
    assert entity["is_ambiguous"] and entity["ambiguity_reason"]


@pytest.mark.parametrize("raw", ["1.234", "100.000"])
def test_trailing_dot_keeps_grouping_ambiguity(raw):
    plain, = extract(raw + " USD")
    trailing, = extract(raw + ". USD")
    assert plain["is_ambiguous"] and trailing["is_ambiguous"]
    assert plain["ambiguity_reason"] == trailing["ambiguity_reason"] == "GROUPING_SEPARATOR_AMBIGUOUS"


@pytest.mark.parametrize("prefix", ["1. ", "1.1. ", "2026, ", "1   ", "0 ", "00 ", "01 ", "1000 "])
def test_disallowed_space_merge_keeps_last_token(prefix):
    entity, = extract(prefix + "500.000 USD")
    assert entity["raw_text"] == "500.000 USD"
    assert entity["money_amount"] == "500000"


@pytest.mark.parametrize("old,new", [("Mục 1. 100.000 đồng", "Mục 2. 100.000 đồng"),
                                     ("Đợt 1 500.000 đồng", "Đợt 2 500.000 đồng")])
def test_renumbering_before_amount_is_not_a_value_change(old, new):
    row = structured_row(old, new)
    assert not row.entity_deltas


@pytest.mark.parametrize("space", [" ", "\u00a0", "\u2007", "\u2009", "\u202f", "\t"])
@pytest.mark.parametrize("raw", ["1{0}234", "12{0}345{0}678", "100{0}000,123", "100{0}000.123",
                                 "100{0}500.123", "100{0}500,123"])
def test_valid_space_group_shapes_are_retained(space, raw):
    raw = raw.format(space)
    entity, = extract(raw + " USD")
    assert entity["money_numeric_raw"] == raw
    assert entity["money_amount"] is None and entity["is_ambiguous"]
    assert entity["ambiguity_reason"] == "SPACE_GROUPED_NUMBER"
    row = structured_row(raw + " USD", "2" + raw[1:] + " USD")
    delta, = row.entity_deltas
    assert delta.is_value_changed and delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == raw + " USD"


@pytest.mark.parametrize("spacing", [" " * 20, "\t" * 20, "\u00a0" * 20])
def test_installment_index_cannot_merge_after_long_whitespace(spacing):
    row = structured_row("Đợt" + spacing + "1 500.000 đồng", "Đợt" + spacing + "2 500.000 đồng")
    entity, = row.old_entities
    assert entity.raw_text == "500.000 đồng" and entity.money_amount == "500000"
    assert not row.entity_deltas


def test_reference_changes_beside_amount_are_visible():
    row = structured_row("theo khoản 1 điều 2. 5%", "theo khoản 1 điều 3. 5%")
    delta, = row.entity_deltas
    assert delta.signal_type == "CROSS_REF_CHANGE" and delta.is_value_changed
    assert delta.old_entity.raw_text == "khoản 1 điều 2"
    assert delta.new_entity.raw_text == "khoản 1 điều 3"


def test_plus_sign_after_item_number_is_part_of_the_value():
    entity, = extract("Đợt 2 +100 USD")
    assert entity["money_numeric_raw"] == "+100" and entity["raw_text"] == "+100 USD"
    row = structured_row("Đợt 2 +100 USD", "Đợt 2 100 USD")
    delta, = row.entity_deltas
    assert delta.is_value_changed and delta.old_entity.raw_text == "+100 USD"
    assert delta.new_entity.raw_text == "100 USD"


@pytest.mark.parametrize("shape", ["integer", "fraction", "zero_scale"])
def test_huge_valid_values_survive_extraction_and_structured_job(shape):
    script = """
import sys
from app.core.jobs import compare_structured_texts
from app.engines.entity_extractor import extract_entities
shape = sys.argv[1]
if shape == 'integer':
    text, field, expected = '1' * 100_000 + ' tỷ đồng', 'money_amount', '1' * 100_000 + '0' * 9
elif shape == 'fraction':
    text, field, expected = '0.' + '0' * 100_000 + '1%', 'percentage_rate', '0.' + '0' * 100_000 + '1'
else:
    text, field, expected = '0 triệu đồng', 'money_amount', '0'
entity, = extract_entities({'own_text': text})
assert entity[field] == expected and not entity['is_ambiguous']
result = compare_structured_texts(text, text)
assert result['semantic_stage']['status'] == 'COMPLETE'
entities = [e for row in result['alignments'] for e in row['old_entities'] if field in e]
assert len(entities) == 1 and entities[0][field] == expected
assert all(not row['entity_deltas'] for row in result['alignments'])
"""
    result = subprocess.run([sys.executable, "-c", script, shape], capture_output=True,
                            text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("family", ["digits", "dots", "commas", "doubled", "spaces", "words", "parentheses",
                                    "date_words", "date_slashes", "reference", "modality", "layout_date", "item_context"])
def test_adversarial_families_scale_linearly(family):
    script = """
import sys, time
from app.engines.entity_extractor import extract_entities
from app.extractors import layout_cleaner as layout
family = sys.argv[1]
def make(n):
    seeds = {'digits': '1', 'dots': '1.', 'commas': '1,', 'doubled': '1..',
             'spaces': '1 ', 'words': 'widget ', 'parentheses': '(một '}
    if family in seeds:
        seed = seeds[family]
        return (seed * (n // len(seed) + 1))[:n]
    if family == 'date_words':
        return 'ngày ' + ' ' * n + '1 tháng ' + ' ' * n + 'x'
    if family == 'date_slashes':
        return ('1/' * (n // 2)) + 'x'
    if family == 'reference':
        return 'khoản ' + '1' * n + ' x'
    if family == 'modality':
        return 'không ' + ' ' * n + 'có nghĩa ' + ' ' * n + 'x'
    if family == 'item_context':
        return 'Đợt' + ' ' * n + '1 500.000 đồng'
    return '1' + ' ' * (n // 2) + '/' + ' ' * (n // 2) + 'x'
def run(text):
    entities = extract_entities({'own_text': text})
    if family == 'date_words':
        assert len(entities) == 1 and entities[0]['duration_value'] == '1'
    elif family == 'item_context':
        assert len(entities) == 1 and entities[0]['money_amount'] == '500000'
        assert entities[0]['raw_text'] == '500.000 đồng'
    else:
        assert entities == []
    assert layout.PAGE_NUMBER.fullmatch(text) is None
    layout.STRUCTURE_START.match(text)
    assert bool(layout.PROTECTED_CONTENT.search(text)) == (family == 'item_context')
    assert layout.PAGE_SUFFIX.match(text) is None
    assert layout.TRAILING_PAGE_NUMBER.search(text) is None
    assert layout.TRAILING_PAGE_NUMBER.sub('', text) == text
times = []
for n in (10_000, 100_000):
    text = make(n)
    samples = []
    for _ in range(3):
        started = time.perf_counter()
        run(text)
        samples.append(time.perf_counter() - started)
    times.append(min(samples))
print(family, times, flush=True)
assert times[1] < 2, times
assert times[1] <= 16 * times[0] + 0.03, times
"""
    result = subprocess.run([sys.executable, "-c", script, family], capture_output=True,
                            text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


# Round four: exercise extraction and actual delta pairing through the structured job.
@pytest.mark.parametrize("old,new,raws", [
    ("5%-8%", "5% - 8%", ["5%", "8%"]),
    ("100 USD-200 USD", "100 USD - 200 USD", ["100 USD", "200 USD"]),
    ("100.000 đồng-200.000 đồng", "100.000 đồng - 200.000 đồng",
     ["100.000 đồng", "200.000 đồng"]),
    ("100.000đ-200.000đ", "100.000đ - 200.000đ", ["100.000đ", "200.000đ"]),
    ("30 ngày-60 ngày", "30 ngày - 60 ngày", ["30 ngày", "60 ngày"]),
])
def test_round_four_unit_range_spacing_is_equal(old, new, raws):
    row = structured_row(old, new)
    assert [entity.raw_text for entity in row.old_entities] == raws
    assert [entity.raw_text for entity in row.new_entities] == raws
    assert not row.entity_deltas
    assert all(entity.ambiguity_reason != "SIGNED_NUMBER" for entity in row.old_entities)


@pytest.mark.parametrize("prefix", ["", "Đợt 2 ", "Mục 1. ", "Năm 2026 ", "Gói 2 ",
                                    "(", "[", "{", ":", ";", ",", "="])
@pytest.mark.parametrize("sign", ["-", "−", "+"])
def test_round_four_unary_sign_is_preserved(prefix, sign):
    row = structured_row(prefix + sign + "100 USD", prefix + " 100 USD")
    delta, = row.entity_deltas
    assert delta.signal_type == "MONEY_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == sign + "100 USD"
    assert delta.old_entity.money_amount is None
    assert delta.old_entity.ambiguity_reason == "SIGNED_NUMBER"
    assert delta.new_entity.raw_text == "100 USD" and delta.new_entity.money_amount == "100"


@pytest.mark.parametrize("prefix", ["Gói A", "5%", ")", "]", "}", "01/01/2026", "tại Điều 1"])
@pytest.mark.parametrize("sign", ["-", "−", "+"])
def test_round_four_non_unary_sign_does_not_attach(prefix, sign):
    row = structured_row(prefix + sign + "100 USD", prefix + sign + "200 USD")
    delta, = row.entity_deltas
    assert delta.signal_type == "MONEY_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == "100 USD" and delta.old_entity.money_amount == "100"
    assert delta.new_entity.raw_text == "200 USD" and delta.new_entity.money_amount == "200"


@pytest.mark.parametrize("separator", ["-", "−", "–", "—", " đến ", " tới "])
@pytest.mark.parametrize("unit,signal", [("%", "PERCENTAGE_CHANGE"), (" USD", "MONEY_CHANGE"),
                                       (" ngày", "DATE_DURATION_CHANGE"), (" triệu đồng", "MONEY_CHANGE")])
def test_round_four_range_lower_bound_change_is_visible(separator, unit, signal):
    old, new = "100" + separator + "200" + unit, "50" + separator + "200" + unit
    row = structured_row(old, new)
    delta, = row.entity_deltas
    assert delta.signal_type == signal and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == old and delta.new_entity.raw_text == new
    assert delta.old_entity.ambiguity_reason == delta.new_entity.ambiguity_reason == "RANGE_NUMBER"


@pytest.mark.parametrize("tail", ["000.", "000 000.", "０00", "0٠0", "000．50", "500，50",
                                  "000.000,50", "500.000.000"])
@pytest.mark.parametrize("unit", [" USD", "%", " ngày"])
def test_round_four_malformed_space_group_keeps_leading_evidence(tail, unit):
    old, new = "100 " + tail + unit, "200 " + tail + unit
    row = structured_row(old, new)
    delta, = row.entity_deltas
    assert delta.is_value_changed and delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == old and delta.new_entity.raw_text == new
    assert delta.old_entity.normalized_value is None and delta.new_entity.normalized_value is None
    assert delta.old_entity.ambiguity_reason == delta.new_entity.ambiguity_reason == "SPACE_GROUPED_NUMBER"


ORDINAL_LABELS = ["đợt", "lần", "kỳ", "mục", "tháng", "quý", "năm", "khoản", "điểm", "điều",
                  "giai đoạn", "bước", "phụ lục", "số"]


@pytest.mark.parametrize("label", ORDINAL_LABELS + [label.upper() for label in ORDINAL_LABELS])
@pytest.mark.parametrize("separator", [" ", " - ", " – ", " tới "])
def test_round_four_ordinal_renumbering_does_not_change_amount(label, separator):
    row = structured_row(label + " 1" + separator + "500.000.000 đồng",
                         label + " 2" + separator + "500.000.000 đồng")
    for entities in (row.old_entities, row.new_entities):
        money, = [entity for entity in entities if entity.signal_type == "MONEY"]
        assert money.raw_text == "500.000.000 đồng" and money.money_amount == "500000000"
        assert not money.is_ambiguous
    assert all(delta.signal_type == "CROSS_REF_CHANGE" for delta in row.entity_deltas)


@pytest.mark.parametrize("heading,node_type", [("Điều 1 - ", "ARTICLE"), ("Khoản 1 - ", "CLAUSE"),
                                               ("1. Mức ", "CLAUSE"), ("ĐIỀU 1 ", "ARTICLE")])
def test_round_four_body_offset_is_a_numeric_barrier(heading, node_type):
    prefix = "Điều 1: Thanh toán\n" if node_type == "CLAUSE" else ""
    old = heading + "100.000.000 đồng được áp dụng cho hợp đồng thử nghiệm này."
    new = heading + "200.000.000 đồng được áp dụng cho hợp đồng thử nghiệm này."
    if heading.isupper():
        old, new = old.upper(), new.upper()
    result = StructuredComparisonResponse.model_validate(compare_structured_texts(prefix + old, prefix + new))
    assert result.semantic_stage.status == "COMPLETE"
    row, = [row for row in result.alignments if row.node_type == node_type and row.entity_deltas]
    delta, = row.entity_deltas
    assert delta.signal_type == "MONEY_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text.lower() == "100.000.000 đồng" and not delta.old_entity.is_ambiguous
    assert delta.new_entity.raw_text.lower() == "200.000.000 đồng" and not delta.new_entity.is_ambiguous
    assert delta.old_entity.char_start == delta.new_entity.char_start == len(heading)


@pytest.mark.parametrize("symbol", ["²", "³", "¹", "①"])
@pytest.mark.parametrize("tail", [" tháng đầu tiên", " năm đầu", " ngày bàn giao", " đồng loạt tăng"])
def test_round_four_non_decimal_digits_do_not_create_entities(symbol, tail):
    row = structured_row("Giá thuê 10 USD/m" + symbol + tail, "Giá thuê 20 USD/m" + symbol + tail)
    assert [entity.raw_text for entity in row.old_entities] == ["10 USD"]
    assert [entity.raw_text for entity in row.new_entities] == ["20 USD"]
    delta, = row.entity_deltas
    assert delta.signal_type == "MONEY_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"


@pytest.mark.parametrize("raw", [f"0{digit}" for digit in range(1, 10)])
@pytest.mark.parametrize("unit,field", [(" USD", "money_amount"), ("%", "percentage_rate"),
                                      (" ngày làm việc", "duration_value")])
def test_round_four_plain_zero_padding_is_unambiguous(raw, unit, field):
    row = structured_row(raw + unit, raw[1:] + unit)
    entity, = row.old_entities
    assert getattr(entity, field) == raw[1:] and not entity.is_ambiguous
    delta, = row.entity_deltas
    assert delta.pairing_status == "PAIRED" and not delta.is_value_changed
    assert not row.needs_review


@pytest.mark.parametrize("raw", ["1.025", "1.125", "1000.025"])
@pytest.mark.parametrize("unit", ["%", "%/ngày", " phần trăm"])
def test_round_four_three_decimal_dot_percentage_is_ambiguous(raw, unit):
    row = structured_row(raw + unit, raw.replace(".", "") + unit)
    delta, = row.entity_deltas
    assert delta.signal_type == "PERCENTAGE_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == raw + unit and delta.old_entity.is_ambiguous
    assert delta.old_entity.percentage_rate is None and delta.old_entity.normalized_value is None
    assert row.needs_review and row.review_priority == "CRITICAL"


@pytest.mark.parametrize("separator", ["-", " – ", "—", " tới "])
def test_round_four_scaled_range_lower_bound_change_is_visible(separator):
    old = "100 triệu" + separator + "200 triệu đồng"
    new = "50 triệu" + separator + "200 triệu đồng"
    row = structured_row(old, new)
    delta, = row.entity_deltas
    assert delta.signal_type == "MONEY_CHANGE" and delta.is_value_changed
    assert delta.pairing_status == "PAIRED"
    assert delta.old_entity.raw_text == old and delta.new_entity.raw_text == new
    assert delta.old_entity.ambiguity_reason == delta.new_entity.ambiguity_reason == "RANGE_NUMBER"


@pytest.mark.parametrize("old,new", [
    ("0.025%/ngày", "0.025%/ngày"),
    ("0,050%/ngày", "0.05%/ngày"),
    ("1,000.025%", "1000,025%"),
    ("100.000.000 đồng (bằng chữ: một trăm triệu đồng)", "100,000,000 đồng (bằng chữ: một trăm triệu đồng)"),
    ("100.000.000 đồng (một trăm triệu đồng)", "100 triệu đồng (một trăm triệu đồng)"),
])
def test_equal_values_written_differently_are_not_a_value_change(old, new):
    row = structured_row("Mức áp dụng là " + old + ".", "Mức áp dụng là " + new + ".")
    assert not [delta for delta in row.entity_deltas if delta.is_value_changed]
    if old == new:
        assert not any(e.is_ambiguous for e in row.old_entities + row.new_entities)


@pytest.mark.parametrize("old,new", [
    ("100.000.000 đồng (một trăm triệu đồng)", "100.000.000 đồng (hai trăm triệu đồng)"),
    ("100.000.000 đồng (một trăm triệu đồng)", "200.000.000 đồng (một trăm triệu đồng)"),
    ("1.025%", "1025%"),
])
def test_spelled_or_numeric_changes_stay_visible(old, new):
    row = structured_row("Mức áp dụng là " + old + ".", "Mức áp dụng là " + new + ".")
    assert any(delta.is_value_changed for delta in row.entity_deltas)


def test_review_critical_spans_bare_numbers_negation_tables_and_unicode():
    from app.schemas.scan_ocr import Line, Recognition, ReviewWrite, Warning, Word
    from app.services.scan_ocr_review import build_review, extract_critical_spans

    text = (
        "😀 42 không được miễn\n"
        "Item\t1.500.000 VNĐ\t10%\t01/02/2025\tnot\n"
        "Row | (500) | 250.000đ | without | chưa\n"
        "Ngày 15 tháng 03 năm 2026: void, 0."
    )
    spans = extract_critical_spans(text)
    extracted = [(text[s.span[0]:s.span[1]], s.kind) for s in spans]

    # Bare numbers and standalone negation are covered independently of AEDD entity extraction.
    assert ("42", "number") in extracted
    assert ("không", "negation") in extracted
    assert ("miễn", "negation") in extracted
    assert ("1.500.000", "money") in extracted
    assert ("VNĐ", "money") in extracted
    assert ("10%", "percent") in extracted
    assert ("01/02/2025", "date") in extracted
    assert ("not", "negation") in extracted
    assert ("(500)", "number") in extracted
    assert ("250.000đ", "money") in extracted
    assert ("without", "negation") in extracted
    assert ("chưa", "negation") in extracted
    assert ("15", "date") in extracted
    assert ("03", "date") in extracted
    assert ("2026", "date") in extracted
    assert ("void", "negation") in extracted
    assert ("0", "number") in extracted

    # Sorted, deduplicated, non-empty, exact code-point bounds.
    keys = [(s.span[0], s.span[1], s.kind) for s in spans]
    assert keys == sorted(set(keys))
    assert all(0 <= s.span[0] < s.span[1] <= len(text) for s in spans)

    # Original critical warnings survive even when the user removes every critical value.
    rec = Recognition(
        page=1,
        recognition_revision="rec-crit-1",
        status="COMPLETE",
        requested_language="vie+eng",
        effective_language="vie+eng",
        source="OCR",
        text="Giá 500.000 VNĐ",
        lines=[
            Line(
                line_id="1",
                span=(0, 15),
                source="OCR",
                box=None,
                words=[
                    Word(word_id="1.1", span=(0, 3), box=None, confidence=90.0, critical=None, readings=[]),
                    Word(word_id="1.2", span=(4, 11), box=None, confidence=80.0, critical="money", readings=[]),
                    Word(word_id="1.3", span=(12, 15), box=None, confidence=85.0, critical="money", readings=[]),
                ],
            )
        ],
        tables=[],
        warnings=[Warning(code="OCR_CONTENT_UNVERIFIED", detail="Cần đối chiếu")],
        blank_suggested=False,
        wall_ms=1,
    )
    removed, _ = build_review(
        ReviewWrite(
            recognition_revision="rec-crit-1",
            expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE",
            text="Không còn số liệu",
            excluded_line_ids=[],
        ),
        review_revision="rev-crit-1",
        recognition=rec,
        retained_warning_codes=("OCR_CONTENT_UNVERIFIED",),
        failed_attempt_warning_codes=[],
    )
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in removed.warning_codes
    assert "OCR_CONTENT_UNVERIFIED" in removed.warning_codes
    assert "OCR_USER_EDITED" in removed.warning_codes
    assert [(removed.text[s.span[0]:s.span[1]], s.kind) for s in removed.critical_spans] == [("Không", "negation")]


def test_review_critical_spans_coalesce_beyond_4096_cap():
    from app.schemas.scan_ocr import Recognition, ReviewWrite
    from app.services.scan_ocr_review import REVIEW_BYTES, REVIEW_CRITICAL_SPAN_LIMIT, build_review

    # 4,500 bare single-digit numbers ("1 2 1 2 ...") = 8,999 code points <= 20,000, but > 4,096 critical spans!
    many_numbers = " ".join("1" for _ in range(4_500))
    assert len(many_numbers) <= 20_000
    rec = Recognition(
        page=1,
        recognition_revision="rec-cap-1",
        status="FAILED",
        requested_language="vie+eng",
        effective_language=None,
        source=None,
        text="",
        lines=[],
        tables=[],
        warnings=[],
        blank_suggested=False,
        wall_ms=0,
    )
    review, raw = build_review(
        ReviewWrite(
            recognition_revision="rec-cap-1",
            expected_review_revision=None,
            disposition="CHECKED_AGAINST_IMAGE",
            text=many_numbers,
            excluded_line_ids=[],
        ),
        review_revision="rev-cap-1",
        recognition=rec,
        retained_warning_codes=(),
        failed_attempt_warning_codes=["PROCESSING_TIMEOUT"],
    )
    assert len(raw) <= REVIEW_BYTES
    assert len(review.critical_spans) <= REVIEW_CRITICAL_SPAN_LIMIT
    assert "OCR_WARNING_DETAILS_TRUNCATED" in review.warning_codes
    assert "OCR_CRITICAL_TOKEN_UNVERIFIED" in review.warning_codes
    assert "OCR_USER_EDITED" in review.warning_codes
    assert review.failed_attempt_warning_codes == ["PROCESSING_TIMEOUT"]
    # Every retained critical span still has an exact, valid position; omitted values have no asserted position.
    for s in review.critical_spans:
        assert review.text[s.span[0]:s.span[1]] == "1" and s.kind == "number"
