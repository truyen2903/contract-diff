"""Single, auditable B3 review-priority decision table."""

import re
import unicodedata
from bisect import bisect_right
from collections import Counter

from app.engines.entity_extractor import _mask_excluded_spans, _starts_sentence_boundary, named_headings

PRIORITY_RANK = {"UNASSESSED": -1, "LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
_ANTONYMS = (
    ("tối thiểu", "tối đa"),
    ("không quá", "không dưới"),
    ("trước", "sau"),
    ("bắt buộc", "tùy chọn"),
)
_ANTONYM_GROUPS = {word: str(index) for index, pair in enumerate(_ANTONYMS) for word in pair}
_ANTONYM_RE = re.compile(r"\b(?:" + "|".join(_ANTONYM_GROUPS) + r")\b")
_PARTY_RE = re.compile(r"\bbên ([a-z])\b")
_ROLE_SEPARATOR = re.compile(r"\S.+\b(?:cho|từ|đối với|thay mặt) $")
_NEGATION_RE = re.compile(
    r"\b(?:chân không|không (?:gian|khí))\b"
    r"|\b(?:đường|hãng|ngành|cảng|cước|vận tải|vận chuyển|dịch vụ) hàng không\b"
    r"|\bhàng không\b(?= (?:quốc tế|quốc gia|nội địa|dân dụng)\b|\s*$)"
    r"|\b(?P<negation>không|chưa|chẳng|chả|đừng|chớ|cấm|miễn)\b",
)
_CLAUSE_BREAK = re.compile(r"(?<!\d)[.,]|[.,](?!\d)|[;!?]|\b(?:và|nhưng|hoặc)\b")
_PRIORITY_WARNINGS = {"NEGATION_CHANGE", "ANTONYM_CHANGE", "PARTY_SWAP", "UNEXPLAINED_AMOUNT_CHANGE"}
_AMOUNT_CUE = re.compile(
    r"\b(?:giá|phí|tiền|thanh toán|(?<!hợp )(?<!hội )(?<!cộng )đồng(?! (?:ý|thời|nhất)\b))\b", re.I,
)
_CONTEXT_TOKEN = re.compile(r"[^\W\d_]+|\d+(?:[.,]\d+)*|[^\s]|[\r\n]", re.UNICODE)


def max_priority(*priorities: str) -> str:
    return max(priorities, key=lambda p: PRIORITY_RANK.get(p, -1))


def _negations(text):
    return [Counter(match["negation"] for match in _NEGATION_RE.finditer(clause) if match["negation"])
            for clause in _CLAUSE_BREAK.split(text)]


def _negation_changed(old, new):
    before, after = _negations(old), _negations(new)
    if len(before) == len(after):
        return before != after
    # Inserted punctuation can shift clause indices without changing polarity.
    return sum(before, Counter()) != sum(after, Counter())


def prose_risk_codes(old_text, old_offset, new_text, new_offset, changes, old_entities, new_entities):
    codes = []
    old = " ".join(unicodedata.normalize("NFC", old_text[old_offset:]).casefold().split())
    new = " ".join(unicodedata.normalize("NFC", new_text[new_offset:]).casefold().split())
    if old != new:
        if _negation_changed(old, new):
            codes.append("NEGATION_CHANGE")
        # Require the same surrounding text after replacing both sides of each antonym pair.
        def antonym_skeleton(text):
            return _ANTONYM_RE.sub(lambda match: "\x00" + _ANTONYM_GROUPS[match.group()] + "\x00", text)

        if antonym_skeleton(old) == antonym_skeleton(new):
            codes.append("ANTONYM_CHANGE")
        parties = list(_PARTY_RE.finditer(old))
        before = [match[1] for match in parties]
        if (len(before) == 2 and before[0] != before[1] and before[::-1] == _PARTY_RE.findall(new)
                and _PARTY_RE.sub("bên", old) == _PARTY_RE.sub("bên", new)
                and _ROLE_SEPARATOR.search(old[parties[0].end():parties[1].start()])):
            codes.append("PARTY_SWAP")

    old_numbers = _changed_numbers_near_amount_cue(old_text, old_offset, changes, "old_span", old_entities)
    new_numbers = _changed_numbers_near_amount_cue(new_text, new_offset, changes, "new_span", new_entities)
    if old_numbers != new_numbers:
        codes.append("UNEXPLAINED_AMOUNT_CHANGE")
    return codes


def _changed_numbers_near_amount_cue(text, body_offset, changes, side, entities):
    text = _mask_excluded_spans(text, [match.span("label") for match in named_headings(text)])
    tokens = list(_CONTEXT_TOKEN.finditer(text, body_offset))
    ends = [token.end() for token in tokens]
    boundaries = [_starts_sentence_boundary(text, token.start()) for token in tokens]
    direct = sorted((entity["char_start"], entity["char_end"]) for entity in entities
                    if entity.get("evidence_scope") != "INHERITED")
    entity_ends = [end for _, end in direct]
    numbers = {}
    for change_index, change in enumerate(changes):
        if not (span := change.get(side)):
            continue
        index = bisect_right(ends, span["start"])
        while index < len(tokens) and tokens[index].start() < span["end"]:
            token = tokens[index]
            entity_index = bisect_right(entity_ends, token.start())
            if (token.group()[0].isdecimal()
                    and (entity_index == len(direct) or direct[entity_index][0] >= token.end())):
                left = right = index
                while left > max(0, index - 5) and not boundaries[left - 1]:
                    left -= 1
                while right < min(len(tokens) - 1, index + 5) and not boundaries[right + 1]:
                    right += 1
                context_start = tokens[max(0, left - 1)].start()
                context_end = tokens[min(len(tokens) - 1, right + 1)].end()
                context = " ".join(text[context_start:context_end].split())
                start_at = len(" ".join(text[context_start:tokens[left].start()].split()))
                if start_at:
                    start_at += 1
                stop_at = len(" ".join(text[context_start:tokens[right].end()].split()))
                cue = _AMOUNT_CUE.search(context, start_at)
                if cue and cue.end() <= stop_at:
                    numbers.setdefault(change_index, []).append(token.group())
            index += 1
    return numbers


def classify_pair(category, node_type, parent_changed, warnings, deltas, old_entities, new_entities,
                  *, parent_status=None, body_format_only=None):
    signals = {delta["signal_type"] for delta in deltas}
    if any(not delta["is_value_changed"] for delta in deltas):
        signals.add("FORMATTING_ONLY")
    resulting_warnings = set(warnings)
    reasons = list(resulting_warnings & _PRIORITY_WARNINGS)
    critical = False
    high = bool(reasons)

    for delta in deltas:
        if delta["signal_type"] in {"MONEY_CHANGE", "PERCENTAGE_CHANGE", "MODALITY_SIGNAL_CHANGE"}:
            if delta["is_value_changed"] or any(
                    entity and entity.get("is_ambiguous") for entity in (delta.get("old_entity"), delta.get("new_entity"))):
                critical = True
                reasons.append(delta["signal_type"] + "_MATERIAL")
        elif delta["signal_type"] == "DATE_DURATION_CHANGE" and delta["is_value_changed"]:
            high = True
            reasons.append("DATE_OR_DURATION_CHANGE")
            resulting_warnings.add("DATE_OR_DURATION_CHANGE")
        elif delta["signal_type"] == "CROSS_REF_CHANGE" and delta["is_value_changed"]:
            high = True
            signals.add("INTERNAL_CROSS_REFERENCE_RISK")
            reasons.append("INTERNAL_CROSS_REFERENCE_RISK")
            resulting_warnings.add("INTERNAL_CROSS_REFERENCE_RISK")

    if category in ("ADDED", "DELETED") and node_type == "ARTICLE":
        critical = True
        reasons.append("ARTICLE_ADD_DELETE")
    elif category in ("ADDED", "DELETED") and node_type in ("CLAUSE", "TABLE"):
        high = True
        reasons.append("CLAUSE_OR_TABLE_ADD_DELETE")
    if category == "MOVED_AND_MODIFIED":
        high = True
        reasons.append("MOVED_AND_MODIFIED")
    if parent_changed or parent_status == "CHANGED":
        high = True
        reasons.append("PARENT_CHANGE_REQUIRES_REVIEW")
        resulting_warnings.add("PARENT_CHANGE_REQUIRES_REVIEW")
    if node_type == "TABLE":
        high = True
        reasons.append("TABLE_REQUIRES_MANUAL_REVIEW")
        resulting_warnings.add("TABLE_REQUIRES_MANUAL_REVIEW")
    direct_entities = [entity for entity in old_entities + new_entities if entity.get("evidence_scope") != "INHERITED"]
    if any(entity.get("is_ambiguous") for entity in direct_entities):
        high = True
        reasons.append("AMBIGUOUS_ENTITY")
        resulting_warnings.add("AMBIGUOUS_ENTITY")

    if critical:
        priority = "CRITICAL"
        resulting_warnings.add("CRITICAL_PRIORITY_CHANGE")
        reasons.append("CRITICAL_PRIORITY_CHANGE")
    elif high:
        priority = "HIGH"
    elif body_format_only or (deltas and all(not delta["is_value_changed"] for delta in deltas)
                              and body_format_only is not False):
        priority = "LOW"
    elif category in ("MODIFIED", "MOVED_AND_MODIFIED", "MOVED") and deltas:
        priority = "MEDIUM"
    elif category == "MODIFIED":
        priority = "MEDIUM"
        signals.add("TEXT_EDIT")
        reasons.append("TEXT_EDIT")
    else:
        priority = "LOW"

    if category == "MOVED" and not deltas:
        if not critical and not high:
            priority = "MEDIUM"
            signals.add("TEXT_EDIT")
        reasons.append("VERBATIM_MOVE")
    if category in ("MODIFIED", "MOVED_AND_MODIFIED") and not deltas:
        signals.add("TEXT_EDIT")
    needs_review = bool(resulting_warnings)
    return {"review_priority": priority, "needs_review": needs_review,
            "semantic_signals": sorted(signals), "review_reasons": sorted(set(reasons)),
            "warnings": sorted(resulting_warnings)}
