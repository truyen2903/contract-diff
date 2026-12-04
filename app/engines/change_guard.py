"""Conservative opcode-local safety net for unexplained number, sign, and negation changes."""

import re
import unicodedata

from app.engines.entity_extractor import _spelled_amount
from app.engines.text_diff import diff_words
from app.extractors.layout_cleaner import check_combining_mark_runs


_DIGITS = re.compile(r"[.,]?\d+(?:[.,]\d+)*")
_SIGN_DELIMITERS = set("([{:;,=≥≤<>\"'“‘«/~|")
_GLUED_SIGNS = set("+-−–±")
_SPACED_SIGNS = set("+−±")
_STANDALONE_NUMBER_WORDS = set("hai ba bốn sáu bảy tám chín mười mươi mốt lăm rưỡi nửa".split())
_NUMBER_WORDS = _STANDALONE_NUMBER_WORDS | set("một tư năm chục linh lẻ trăm nghìn ngàn vạn triệu tỷ tỉ nhất nhì".split())
_UNITS = set("ngày tháng năm tuần giờ phút đồng lần bản phần quý đợt kỳ usd vnd vnđ vnð eur % bộ liên tấn kiện".split())
_ROMAN_PREFIXES = set("quý đợt kỳ đoạn mức cấp hạng nhóm loại khu chương lục".split())
_NEGATIONS = set("không chưa chẳng chả đừng chớ cấm miễn".split())
_SCOPE_ADVERBS = set("chỉ nhất bao đơn hoàn tuyệt duy".split())
_MODAL_TAILS = sorted((tuple(tail.split()) for tail in (
    "được", "phải", "cần", "cần phải", "có quyền", "có nghĩa vụ",
    "được phép", "được quyền", "chịu trách nhiệm", "bắt buộc", "thể", "nên")), key=len, reverse=True)
_NUMERIC_COMPOUNDS = {tuple(pair.split()) for pair in (
    "đầu tư", "vật tư", "tư vấn", "tư bản", "bán lẻ", "chín chắn", "thống nhất", "tỷ lệ", "triệu tập")}
_CURRENCY_SYMBOLS = set("$€£¥₫")
_ACCOUNTING_PREFIX_WORDS = set("usd vnd vnđ vnð eur jpy gbp aud sgd cny rmb đ".split())
_ACCOUNTING_EXCLUDED_WORDS = set(
    "điều khoản mục chương trang phụ lục xem theo tại gồm nếu khi của và hoặc bên".split()
)
_MAX_ACCOUNTING_PAREN_SPAN = 80
_MAX_ACCOUNTING_TAIL_TOKENS = 6
_MAX_SYMMETRIC_DIFF_PRODUCT = 200_000


def _is_hspace(char):
    return char.isspace() and char not in "\r\n"


def _adjacent(text, left, right, paragraph_boundaries=()):
    for boundary in paragraph_boundaries:
        if left["end"] <= boundary <= right["start"]:
            return False
    gap = text[left["end"]:right["start"]]
    return gap.replace("\r\n", "\n").replace("\r", "\n").count("\n") < 2 and all(char.isspace() or char in "-_" for char in gap)


def _valid_span(span, length):
    if not span:
        return None
    start, end = max(0, span["start"]), min(length, span["end"])
    return (start, end) if start < end else None


def _read_alpha_word(text, pos, limit):
    start = pos
    while pos < limit and ((text[pos].isalpha() and not text[pos].isnumeric())
                           or "\u0300" <= text[pos] <= "\u036f"):
        pos += 1
    segment = text[start:pos]
    check_combining_mark_runs(segment)
    return pos, unicodedata.normalize("NFC", segment).casefold()


def _find_accounting_paren_close(text, start):
    """Return index of matching ')' if text[start:] is a bounded accounting-negative form.

    Recognises space/NBSP-grouped digits, currency symbols/prefixes, multi-word Vietnamese
    scale/currency tails (e.g. '(25 000)', '(5 nghìn tỷ đồng)', '(5 triệu đô la)'), and
    Unicode fractions, while rejecting non-numeric parentheticals such as '(xem Điều 5)'.
    """
    limit = min(len(text), start + _MAX_ACCOUNTING_PAREN_SPAN)
    close = -1
    for idx in range(start + 1, limit):
        ch = text[idx]
        if ch in "\r\n(":
            return None
        if ch == ")":
            close = idx
            break
    if close == -1:
        return None
    pos = start + 1
    while pos < close and _is_hspace(text[pos]):
        pos += 1
    if pos >= close:
        return None
    if text[pos] in _CURRENCY_SYMBOLS:
        pos += 1
        while pos < close and _is_hspace(text[pos]):
            pos += 1
    elif text[pos].isalpha() and not text[pos].isnumeric():
        word_end, word = _read_alpha_word(text, pos, close)
        if word in _ACCOUNTING_PREFIX_WORDS and word_end < close:
            ws = word_end
            while ws < close and _is_hspace(text[ws]):
                ws += 1
            if ws > word_end or (ws < close and (text[ws] in _GLUED_SIGNS or text[ws].isnumeric())):
                pos = ws
    if pos < close and text[pos] in _GLUED_SIGNS:
        pos += 1
        while pos < close and _is_hspace(text[pos]):
            pos += 1
    match = _DIGITS.match(text, pos)
    if match and match.end() <= close:
        pos = match.end()
        while pos < close:
            ws = pos
            while ws < close and _is_hspace(text[ws]):
                ws += 1
            if ws > pos and ws < close:
                nxt = _DIGITS.match(text, ws)
                if nxt and nxt.end() <= close:
                    pos = nxt.end()
                    continue
            break
    elif pos < close and text[pos].isnumeric():
        pos += 1
    else:
        return None
    while pos < close and _is_hspace(text[pos]):
        pos += 1
    tail_count = 0
    while pos < close and tail_count < _MAX_ACCOUNTING_TAIL_TOKENS:
        ch = text[pos]
        if ch in "%‰/" or ch in _CURRENCY_SYMBOLS or ch in _GLUED_SIGNS:
            pos += 1
            tail_count += 1
        elif ch.isalpha() and not ch.isnumeric():
            pos, word = _read_alpha_word(text, pos, close)
            if word in _ACCOUNTING_EXCLUDED_WORDS:
                return None
            tail_count += 1
        else:
            return None
        while pos < close and _is_hspace(text[pos]):
            pos += 1
    return close if pos == close else None


def _preceded_by_numeric(tokens, index, adjacent, pair, compounds):
    if index == 0 or (index - 1) in compounds or not adjacent(index - 1, index):
        return False
    prev = tokens[index - 1]
    if not (prev["kind"] == "NUMBER"
            or prev["value"] in _NUMBER_WORDS
            or prev["value"] in {"thứ", "quý", "hàng"}):
        return False
    if prev["value"] == "một" and pair in {("tỷ", "lệ"), ("tư", "vấn")}:
        prev_prev_numeric = (
            index >= 2
            and (index - 2) not in compounds
            and adjacent(index - 2, index - 1)
            and (tokens[index - 2]["kind"] == "NUMBER" or tokens[index - 2]["value"] in _NUMBER_WORDS)
        )
        next_word = (
            tokens[index + 2]["value"]
            if index + 2 < len(tokens) and adjacent(index + 1, index + 2)
            else None
        )
        if not prev_prev_numeric and not (pair == ("tỷ", "lệ") and next_word == "phí"):
            return False
    return True


def _tokens(text, body_offset, paragraph_boundaries=()):
    tokens = []
    accounting_closes = set()
    i = body_offset
    while i < len(text):
        start = i
        prev_ok = i == body_offset or text[i - 1].isspace() or text[i - 1] in _SIGN_DELIMITERS
        value = None
        if i in accounting_closes:
            i += 1
            value = "(-)"
            kind = "ACCOUNTING_PAREN"
        elif prev_ok and text[i] in _GLUED_SIGNS and (match := _DIGITS.match(text, i + 1)):
            i = match.end()
            sign = "-" if text[start] in "−–" else text[start]
            value = sign + match.group(0)
            kind = "NUMBER"
        elif prev_ok and text[i] in _GLUED_SIGNS and i + 1 < len(text) and text[i + 1].isnumeric():
            sign = "-" if text[start] in "−–" else text[start]
            value = sign + unicodedata.normalize("NFC", text[i + 1]).casefold()
            i += 2
            kind = "NUMBER"
        elif prev_ok and text[i] in _SPACED_SIGNS and i + 1 < len(text) and _is_hspace(text[i + 1]):
            space_end = i + 1
            while space_end < len(text) and _is_hspace(text[space_end]):
                space_end += 1
            match = _DIGITS.match(text, space_end)
            if match:
                i = match.end()
                sign = "-" if text[start] == "−" else text[start]
                value = sign + match.group(0)
                kind = "NUMBER"
            elif space_end < len(text) and text[space_end].isnumeric():
                sign = "-" if text[start] == "−" else text[start]
                value = sign + unicodedata.normalize("NFC", text[space_end]).casefold()
                i = space_end + 1
                kind = "NUMBER"
            else:
                i += 1
                continue
        elif prev_ok and text[i] == "(" and (close := _find_accounting_paren_close(text, i)) is not None:
            accounting_closes.add(close)
            i += 1
            value = "(-)"
            kind = "ACCOUNTING_PAREN"
        elif (match := _DIGITS.match(text, i)):
            i = match.end()
            kind = "NUMBER"
        elif text[i].isnumeric():
            i += 1
            kind = "NUMBER"
        elif text[i].isalpha():
            i += 1
            while i < len(text) and ((text[i].isalpha() and not text[i].isnumeric())
                                     or "\u0300" <= text[i] <= "\u036f"):
                i += 1
            kind = "WORD"
        else:
            i += 1
            if text[start] != "%":
                continue
            kind = "OTHER"
        if value is None:
            value = unicodedata.normalize("NFC", text[start:i]).casefold()
        tokens.append({"start": start, "end": i, "value": value,
                       "kind": kind, "is_word": kind == "WORD"})

    def adjacent(left, right):
        return _adjacent(text, tokens[left], tokens[right], paragraph_boundaries)

    compounds = set()
    for j in range(len(tokens) - 1):
        pair = (tokens[j]["value"], tokens[j + 1]["value"])
        if pair in _NUMERIC_COMPOUNDS and adjacent(j, j + 1):
            if tokens[j]["value"] in _NUMBER_WORDS and _preceded_by_numeric(tokens, j, adjacent, pair, compounds):
                continue
            compounds.update((j, j + 1))
    for j, token in enumerate(tokens):
        if j in compounds or not token["is_word"]:
            continue
        word = token["value"]
        previous = tokens[j - 1]["value"] if j and adjacent(j - 1, j) else None
        following = tokens[j + 1]["value"] if j + 1 < len(tokens) and adjacent(j, j + 1) else None
        number_neighbor = False
        for direction in (-1, 1):
            other = j + direction
            if 0 <= other < len(tokens) and adjacent(min(j, other), max(j, other)):
                if tokens[other]["value"] in {"đến", "hoặc"}:
                    other += direction
                    if not (0 <= other < len(tokens) and adjacent(min(other, other - direction), max(other, other - direction))):
                        continue
                if other not in compounds and (tokens[other]["kind"] == "NUMBER" or tokens[other]["value"] in _NUMBER_WORDS):
                    number_neighbor = True
        raw = text[token["start"]:token["end"]]
        if (word in _STANDALONE_NUMBER_WORDS
                or word in _NUMBER_WORDS and (number_neighbor or previous in {"thứ", "hàng"} or following in _UNITS)
                or previous in _ROMAN_PREFIXES and raw.isupper() and all(char in "IVXLCDM" for char in raw)):
            token["kind"] = "NUMBER"
        elif word in _NEGATIONS:
            # Conservative policy (DEC-SAFE-20261201): never suppress ambiguous negation compounds.
            token["kind"] = "NEGATION"
        elif word in _NUMBER_WORDS:
            token["ambiguous_number"] = True
    return tokens


def _valid_entity(entity, text):
    return (entity and entity.get("evidence_scope") != "INHERITED"
            and 0 <= entity["char_start"] < entity["char_end"] <= len(text))


def _opcode_lookup(text, changes, side):
    # Disjoint, ordered word_changes let both entity lookups and token walks stay linear.
    following, preceding = [-1] * (len(text) + 1), [-1] * (len(text) + 1)
    for index, change in enumerate(changes):
        bounds = _valid_span(change.get(side), len(text))
        if bounds is not None:
            for pos in range(bounds[0], bounds[1]):
                following[pos] = preceding[pos] = index
    last = -1
    for pos in range(len(text)):
        if preceding[pos] != -1:
            last = preceding[pos]
        preceding[pos] = last
    last = -1
    for pos in range(len(text) - 1, -1, -1):
        if following[pos] != -1:
            last = following[pos]
        following[pos] = last

    def containing_opcode(entity):
        if not _valid_entity(entity, text):
            return None
        first = following[entity["char_start"]]
        last = preceding[entity["char_end"] - 1]
        return first if first != -1 and first == last else None

    return containing_opcode


def _signatures(text, body_offset, changes, side, other_len, entities, paragraph_boundaries=()):
    tokens = _tokens(text, body_offset, paragraph_boundaries)
    events = [0] * (len(text) + 1)
    for entity in entities:
        if not _valid_entity(entity, text):
            continue
        start, end = entity["char_start"], entity["char_end"]
        events[start] += 1
        events[end] -= 1
        spelled = entity.get("money_spelled_raw")
        if entity["signal_type"] == "MONEY" and spelled:
            if len(spelled) > 24:
                # Keep the original guard coverage. The numeric entity still
                # records the full parenthetical for delta comparison.
                spelled = _spelled_amount(spelled[:24]) if text.startswith(spelled, end) else None
                if not spelled:
                    continue
            spelled = spelled.strip()
            start = text.find(spelled, end, end + 24 + len(spelled)) if spelled else -1
            if start != -1:
                events[start] += 1
                events[start + len(spelled)] -= 1
    masked = [0] * (len(text) + 1)
    depth = 0
    for pos in range(len(text)):
        depth += events[pos]
        masked[pos + 1] = masked[pos] + (depth > 0)
    for token in tokens:
        # Require full token coverage so partial entity overlaps never hide unmasked digits, signs, or parens.
        token["masked"] = (masked[token["end"]] - masked[token["start"]]) == (token["end"] - token["start"])
    for index, token in enumerate(tokens):
        if token["kind"] != "NEGATION" or token["masked"]:
            continue
        following_word = (tokens[index + 1]["value"]
                          if index + 1 < len(tokens) and tokens[index + 1]["is_word"]
                          and not tokens[index + 1]["masked"] and _adjacent(text, token, tokens[index + 1], paragraph_boundaries)
                          else None)
        phrase = (token["value"], following_word)
        members = [token]
        # Ordinary predicates stay context; only contiguous modal tails extend opcode membership.
        for tail in _MODAL_TAILS:
            candidates = tokens[index + 1:index + 1 + len(tail)]
            if (len(candidates) == len(tail)
                    and tuple(part["value"] for part in candidates) == tail
                    and all(part["is_word"] and not part["masked"] for part in candidates)
                    and all(_adjacent(text, tokens[index + step], tokens[index + step + 1], paragraph_boundaries)
                            for step in range(len(tail)))):
                phrase = (token["value"], *tail)
                members += candidates
                break
        for member in members:
            member["negation"] = (index, phrase)
    other_side = "new_span" if side == "old_span" else "old_span"
    result = []
    cursor = 0
    for change in changes:
        numbers, negations, ambiguous_numbers = [], [], []
        last_negation = -1
        bounds = _valid_span(change.get(side), len(text))
        one_sided = _valid_span(change.get(other_side), other_len) is None
        if bounds is not None:
            span_start, span_end = bounds
            while cursor < len(tokens) and tokens[cursor]["end"] <= span_start:
                cursor += 1
            scan = cursor
            while scan < len(tokens) and tokens[scan]["start"] < span_end:
                token = tokens[scan]
                if not token["masked"]:
                    if token["kind"] in {"NUMBER", "ACCOUNTING_PAREN"}:
                        numbers.append(token["value"])
                    elif token.get("ambiguous_number"):
                        ambiguous_numbers.append(token["value"])
                    negation = token.get("negation")
                    if negation and negation[0] != last_negation:
                        last_negation = negation[0]
                        negations.append(negation[1])
                    elif one_sided and scan > 0 and token["is_word"]:
                        preceding_neg = tokens[scan - 1].get("negation")
                        if (preceding_neg and preceding_neg[0] != last_negation
                                and _adjacent(text, tokens[scan - 1], token, paragraph_boundaries)):
                            last_negation = preceding_neg[0]
                            negations.append(preceding_neg[1])
                    elif scan > 0 and token["is_word"] and token["value"] in _SCOPE_ADVERBS:
                        preceding_neg = tokens[scan - 1].get("negation")
                        if (preceding_neg and preceding_neg[0] != last_negation
                                and _adjacent(text, tokens[scan - 1], token, paragraph_boundaries)):
                            last_negation = preceding_neg[0]
                            negations.append(("after_scope", preceding_neg[1], token["value"]))
                    if (scan + 1 < len(tokens) and token["is_word"] and token["value"] in _SCOPE_ADVERBS
                            and tokens[scan + 1]["kind"] == "NEGATION" and not tokens[scan + 1]["masked"]
                            and _adjacent(text, token, tokens[scan + 1], paragraph_boundaries)):
                        following_neg = tokens[scan + 1].get("negation")
                        if following_neg:
                            negations.append(("pre_scope", token["value"], following_neg[1]))
                scan += 1
            while cursor < len(tokens) and tokens[cursor]["end"] <= span_end:
                cursor += 1
        result.append((numbers, negations, ambiguous_numbers))
    return result


def unexplained_changes(
    old_text,
    old_body_offset,
    new_text,
    new_body_offset,
    word_changes,
    entity_deltas,
    *,
    old_paragraph_boundaries=(),
    new_paragraph_boundaries=(),
):
    """Compare each opcode independently, excluding only fully covered explained entity tokens."""
    old_opcode = _opcode_lookup(old_text, word_changes, "old_span")
    new_opcode = _opcode_lookup(new_text, word_changes, "new_span")
    old_entities, new_entities = [], []
    for delta in entity_deltas:
        old, new = delta.get("old_entity"), delta.get("new_entity")
        # Positional deltas explain the risk of a swap. Keep the changed number
        # tokens visible to the guard, as they were with value-based pairing.
        if (delta.get("pairing_status") == "ORDER_CHANGED"
                and delta["signal_type"] in {"MONEY_CHANGE", "PERCENTAGE_CHANGE"}):
            continue
        explained = delta["is_value_changed"]
        if not explained and old and new and old["signal_type"] != "MODALITY" and new["signal_type"] != "MODALITY":
            index = old_opcode(old)
            explained = index is not None and index == new_opcode(new)
        if explained:
            if old:
                old_entities.append(old)
            if new:
                new_entities.append(new)
    before = _signatures(
        old_text, old_body_offset, word_changes, "old_span", len(new_text), old_entities, old_paragraph_boundaries,
    )
    after = _signatures(
        new_text, new_body_offset, word_changes, "new_span", len(old_text), new_entities, new_paragraph_boundaries,
    )
    number_changed = negation_changed = False
    for old, new in zip(before, after):
        number_changed |= old[0] != new[0] or (bool(old[2]) and bool(new[2]) and old[2] != new[2])
        negation_changed |= old[1] != new[1]
    return [code for changed, code in ((number_changed, "UNEXPLAINED_NUMBER_CHANGE"),
                                       (negation_changed, "UNEXPLAINED_NEGATION_CHANGE")) if changed]


def _has_unflagged_candidates(
    old_text, old_body_offset, new_text, new_body_offset, current_codes,
    old_paragraph_boundaries=(), new_paragraph_boundaries=(),
):
    need_num = "UNEXPLAINED_NUMBER_CHANGE" not in current_codes
    need_neg = "UNEXPLAINED_NEGATION_CHANGE" not in current_codes
    if not need_num and not need_neg:
        return False
    for text, offset, bounds in (
        (old_text, old_body_offset, old_paragraph_boundaries),
        (new_text, new_body_offset, new_paragraph_boundaries),
    ):
        for token in _tokens(text, offset, bounds):
            if need_num and (token["kind"] in {"NUMBER", "ACCOUNTING_PAREN"} or token.get("ambiguous_number")):
                return True
            if need_neg and token["kind"] == "NEGATION":
                return True
    return False


def symmetric_unexplained_changes(
    old_text,
    old_body_offset,
    new_text,
    new_body_offset,
    word_changes,
    entity_deltas,
    *,
    diff_fn=diff_words,
    guard_fn=unexplained_changes,
    max_product=_MAX_SYMMETRIC_DIFF_PRODUCT,
    old_paragraph_boundaries=(),
    new_paragraph_boundaries=(),
):
    """Order-invariant warning-level verification (Invariant S7) over forward & reverse minimal diffs."""
    def _call_guard(t1, off1, t2, off2, changes, deltas, b1, b2):
        if guard_fn is unexplained_changes:
            return guard_fn(
                t1, off1, t2, off2, changes, deltas,
                old_paragraph_boundaries=b1, new_paragraph_boundaries=b2,
            )
        return guard_fn(t1, off1, t2, off2, changes, deltas)

    fwd = _call_guard(
        old_text, old_body_offset, new_text, new_body_offset, word_changes, entity_deltas,
        old_paragraph_boundaries, new_paragraph_boundaries,
    )
    if len(fwd) >= 2:
        return fwd
    old_body = old_text[old_body_offset:]
    new_body = new_text[new_body_offset:]
    if len(old_body.split()) * len(new_body.split()) > max_product:
        return fwd
    if not _has_unflagged_candidates(
        old_text, old_body_offset, new_text, new_body_offset, fwd,
        old_paragraph_boundaries, new_paragraph_boundaries,
    ):
        return fwd
    rev_raw = diff_fn(new_body, old_body)
    rev_changes = [
        {
            "type": item["type"],
            "old_span": {k: v + new_body_offset for k, v in item["old_span"].items()} if item["old_span"] else None,
            "new_span": {k: v + old_body_offset for k, v in item["new_span"].items()} if item["new_span"] else None,
        }
        for item in rev_raw
    ]
    swapped_deltas = [
        {**delta, "old_entity": delta.get("new_entity"), "new_entity": delta.get("old_entity")}
        for delta in entity_deltas
    ]
    rev = _call_guard(
        new_text, new_body_offset, old_text, old_body_offset, rev_changes, swapped_deltas,
        new_paragraph_boundaries, old_paragraph_boundaries,
    )
    combined = set(fwd) | set(rev)
    return [code for code in ("UNEXPLAINED_NUMBER_CHANGE", "UNEXPLAINED_NEGATION_CHANGE") if code in combined]
