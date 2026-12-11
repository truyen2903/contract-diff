"""Bounded, deterministic pairing of semantic entities across one alignment edge."""

from bisect import bisect_right
from collections import Counter
import re
import unicodedata

from app.core import config
from app.engines.alignment_budget import AlignmentResultTooLargeError
from app.engines.entity_extractor import _starts_sentence_boundary


_SIGNAL = {"MONEY": "MONEY_CHANGE", "DATE": "DATE_DURATION_CHANGE", "DURATION": "DATE_DURATION_CHANGE",
           "PERCENTAGE": "PERCENTAGE_CHANGE", "MODALITY": "MODALITY_SIGNAL_CHANGE", "CROSS_REF": "CROSS_REF_CHANGE"}
_UNIT_SEPARATOR = re.compile(r"[.;!?\r\n]|(?<!\d),|,(?!\d)|\bvà\b", re.I)


def _norm_ref_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _key(entity):
    kind = entity["signal_type"]
    value_field = {"MONEY": "money_amount", "DURATION": "duration_value", "PERCENTAGE": "percentage_rate"}.get(kind)
    raw_number = None
    # A spelled-out amount is already part of the key; it does not make the digits uncertain.
    uncertain = entity.get("is_ambiguous") and entity.get("ambiguity_reason") != "NUMERIC_SPELLED_CONFLICT"
    if value_field and (uncertain or entity.get(value_field) is None):
        raw_number = entity["raw_text"]
        if kind == "MONEY":
            # Keep the entire number, sign, range and scale; currency aliases share a key.
            for currency in ("đồng", "vnđ", "vnd", "usd", "eur", "jpy", "đ"):
                if raw_number.lower().endswith(currency):
                    raw_number = raw_number[:-len(currency)].rstrip()
                    break
    if kind == "MONEY":
        return kind, entity.get("money_amount"), entity.get("money_currency"), entity.get("money_spelled_raw"), raw_number
    if kind == "DATE":
        return kind, entity.get("date_iso") if not entity.get("is_ambiguous") else entity.get("raw_text"), entity.get("is_ambiguous")
    if kind == "DURATION":
        return kind, entity.get("duration_value"), entity.get("duration_unit"), entity.get("calendar_type"), raw_number
    if kind == "PERCENTAGE":
        return kind, entity.get("percentage_rate"), entity.get("percentage_period"), entity.get("percentage_base"), entity.get("percentage_cap"), entity.get("percentage_trigger"), raw_number
    if kind == "MODALITY":
        return kind, entity.get("modality_group")
    # F-07.2: normalize unresolved cross-references with NFC + casefold + collapsed whitespace
    # so identical relative references differing only in line wrap or case pair as unchanged.
    if entity.get("evidence_scope") == "UNRESOLVED" or entity.get("cross_ref_target") is None:
        return kind, "UNRESOLVED", _norm_ref_text(entity.get("raw_text"))
    return kind, "EXPLICIT", _norm_ref_text(entity.get("cross_ref_target")), entity.get("is_ambiguous")


def _intersects(entity, span):
    if not span or entity["char_start"] == entity["char_end"]:
        return False
    return entity["char_start"] < span["end"] and span["start"] < entity["char_end"]


def _change_index(entity, changes, side):
    field = side + "_span"
    for index, change in enumerate(changes):
        if _intersects(entity, change.get(field)):
            return index
    return None


def _summary(old, new, status):
    left = old["raw_text"] if old else "<deleted>"
    right = new["raw_text"] if new else "<added>"
    return f"{status}: {left} -> {right}"


def _delta(old, new, status):
    kind = (old or new)["signal_type"]
    value_changed = status != "FORMATTING_ONLY"
    pairing = {"FORMATTING_ONLY": "PAIRED", "CHANGED": "PAIRED"}.get(status, status)
    return {"signal_type": _SIGNAL[kind], "old_entity": old, "new_entity": new,
            "is_value_changed": value_changed, "summary": _summary(old, new, status),
            "pairing_status": pairing}


def _reordered_labeled_units(old_body, new_body, old_entities, new_entities):
    def normalize(text):
        return " ".join(unicodedata.normalize("NFC", text).casefold().split())

    def units_and_context(body, entities):
        text, offset = body
        starts = [offset]
        ends = []
        for separator in _UNIT_SEPARATOR.finditer(text, offset):
            if separator[0] == "." and not _starts_sentence_boundary(text, separator.start()):
                continue
            ends.append(separator.start())
            starts.append(separator.end())
        ends.append(len(text))
        units = [normalize(text[start:end]) for start, end in zip(starts, ends)]
        labels, tails, positions = [], [], []
        previous_end = offset
        for entity in entities:
            start, end = entity["char_start"], entity["char_end"]
            unit = bisect_right(starts, start) - 1
            if unit < 0 or end > ends[unit]:
                return [], [], [], []
            labels.append(normalize(text[max(starts[unit], previous_end):start]))
            tails.append(normalize(text[end:ends[unit]]))
            positions.append(unit)
            previous_end = end
        return units, labels, tails, positions

    before, old_labels, old_tails, old_positions = units_and_context(old_body, old_entities)
    after, new_labels, new_tails, new_positions = units_and_context(new_body, new_entities)
    if not before or not after:
        return False
    if (old_labels != new_labels and Counter(old_labels) == Counter(new_labels)
            and all(any(char.isalpha() for char in label) for label in old_labels)):
        return before != after and Counter(before) == Counter(after)

    # A shared introduction can stay at the front of a reordered list. In
    # that case each value needs its own following context within the unit.
    lead = old_labels[0]
    if (old_labels == new_labels and any(char.isalpha() for char in lead) and not any(old_labels[1:])
            and len(set(old_positions)) == len(old_positions) and len(set(new_positions)) == len(new_positions)
            and len(set(old_tails)) > 1 and Counter(old_tails) == Counter(new_tails)
            and all(any(char.isalpha() for char in tail) for tail in old_tails)):
        before[old_positions[0]] = before[old_positions[0]].removeprefix(lead).lstrip()
        after[new_positions[0]] = after[new_positions[0]].removeprefix(lead).lstrip()
        return before != after and Counter(before) == Counter(after)
    return False


def _ordered_value_changes(old, new, bodies):
    """Find permutations by entity position, ignoring contextual percentage qualifiers."""
    for kind in ("MONEY", "PERCENTAGE", "CROSS_REF"):
        left = sorted((i for i, entity in enumerate(old)
                       if entity["signal_type"] == kind and entity.get("evidence_scope") != "UNRESOLVED"),
                      key=lambda i: old[i]["char_start"])
        right = sorted((j for j, entity in enumerate(new)
                        if entity["signal_type"] == kind and entity.get("evidence_scope") != "UNRESOLVED"),
                       key=lambda j: new[j]["char_start"])
        if len(left) < 2 or len(left) != len(right):
            continue
        before = [_key(old[i]) for i in left]
        after = [_key(new[j]) for j in right]
        if kind == "PERCENTAGE":
            before = [key[:3] + key[-1:] for key in before]
            after = [key[:3] + key[-1:] for key in after]
        if before != after and Counter(before) == Counter(after):
            if (bodies and kind != "CROSS_REF"
                    and _reordered_labeled_units(*bodies, [old[i] for i in left], [new[j] for j in right])):
                continue
            for i, j, a, b in zip(left, right, before, after):
                if a != b:
                    yield i, j


def _hungarian_min_int(cost: list[list[int]]) -> list[tuple[int, int]]:
    """Exact arbitrary-precision integer Hungarian algorithm for m x n matrix with m <= n."""
    m = len(cost)
    if m == 0:
        return []
    n = len(cost[0])
    # 1-indexed Kuhn-Munkres / Jonker-Volgenant potential algorithm
    u = [0] * (m + 1)
    v = [0] * (n + 1)
    p = [0] * (n + 1)
    way = [0] * (n + 1)
    inf = 1 + sum(max(row) for row in cost) * 2
    for i in range(1, m + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            row_i0 = cost[i0 - 1]
            for j in range(1, n + 1):
                if not used[j]:
                    cur = row_i0[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    out: list[tuple[int, int]] = []
    for j in range(1, n + 1):
        if p[j] != 0:
            out.append((p[j] - 1, j - 1))
    out.sort()
    return out


_MAX_SUBPROBLEM_CELLS = 1_024


def _symmetric_optimal_pairs(
    left_idxs: list[int],
    right_idxs: list[int],
    old: list[dict],
    new: list[dict],
    primary_cost_fn,
) -> list[tuple[int, int]]:
    """M9-3 (F-20): Exact reversal-invariant max-cardinality min-cost matching with exact symmetric tie-breaking."""
    if not left_idxs or not right_idxs:
        return []
    m, n = len(left_idxs), len(right_idxs)
    if m == 1 and n == 1:
        return [(left_idxs[0], right_idxs[0])]
    if m * n > _MAX_SUBPROBLEM_CELLS:
        raise AlignmentResultTooLargeError("B3 entity pairing limit exceeded")
    swapped = m > n
    rows_idx = right_idxs if swapped else left_idxs
    cols_idx = left_idxs if swapped else right_idxs
    rows_ent = new if swapped else old
    cols_ent = old if swapped else new
    rm, cn = len(rows_idx), len(cols_idx)

    # Build symmetric pair keys (strictly invariant under (old, new) <-> (new, old))
    sym_keys: list[list[tuple]] = []
    uniq_keys: set[tuple] = set()
    primaries: list[list[int]] = []
    for r in range(rm):
        ea = rows_ent[rows_idx[r]]
        sk_row = []
        pr_row = []
        for c in range(cn):
            eb = cols_ent[cols_idx[c]]
            oi, ni = (cols_idx[c], rows_idx[r]) if swapped else (rows_idx[r], cols_idx[c])
            p_a, p_b = ea["char_start"], eb["char_start"]
            raw_a, raw_b = ea["raw_text"], eb["raw_text"]
            sk = (min(p_a, p_b), max(p_a, p_b), min(raw_a, raw_b), max(raw_a, raw_b))
            sk_row.append(sk)
            uniq_keys.add(sk)
            pr_row.append(primary_cost_fn(oi, ni))
        sym_keys.append(sk_row)
        primaries.append(pr_row)

    sorted_sk = sorted(uniq_keys)
    u_cnt = len(sorted_sk)
    rank = {sk: idx for idx, sk in enumerate(sorted_sk)}
    # Weight tb(r) = (1 << u_cnt) - (1 << (u_cnt - 1 - r)): minimizing sum(tb) is mathematically isomorphic
    # to choosing the lexicographically smallest sorted list of symmetric pair keys!
    tb_base = (rm + 1) * (1 << u_cnt) + 1
    cost_matrix: list[list[int]] = []
    for r in range(rm):
        row_c = []
        for c in range(cn):
            tb = (1 << u_cnt) - (1 << (u_cnt - 1 - rank[sym_keys[r][c]]))
            row_c.append(primaries[r][c] * tb_base + tb)
        cost_matrix.append(row_c)

    matched = _hungarian_min_int(cost_matrix)
    pairs: list[tuple[int, int]] = []
    for r, c in matched:
        if swapped:
            pairs.append((cols_idx[c], rows_idx[r]))
        else:
            pairs.append((rows_idx[r], cols_idx[c]))
    return pairs


def pair_entities(old_entities, new_entities, changes, *, max_candidates=None,
                  bodies=None):
    """Pair entities with reversal-invariant exact cancellation and changed-span matching (M9 F-20)."""
    if max_candidates is None:
        max_candidates = config.MAX_B3_PAIR_CANDIDATES
    old = [e for e in old_entities if e.get("evidence_scope") != "INHERITED"]
    new = [e for e in new_entities if e.get("evidence_scope") != "INHERITED"]
    if not changes:
        return []
    if len(old) * len(new) > max_candidates:
        raise AlignmentResultTooLargeError("B3 entity pairing limit exceeded")
    used_old, used_new, result = set(), set(), []

    for i, j in _ordered_value_changes(old, new, bodies):
        used_old.add(i)
        used_new.add(j)
        result.append(_delta(old[i], new[j], "ORDER_CHANGED"))

    # Step 1: Reversal-invariant exact-key group matching (minimizes sum |p_i - q_j| + symmetric tie-break)
    old_by_key: dict[tuple, list[int]] = {}
    new_by_key: dict[tuple, list[int]] = {}
    for i, ent in enumerate(old):
        if i not in used_old:
            old_by_key.setdefault(_key(ent), []).append(i)
    for j, ent in enumerate(new):
        if j not in used_new:
            new_by_key.setdefault(_key(ent), []).append(j)
    for key, o_idxs in old_by_key.items():
        n_idxs = new_by_key.get(key)
        if not n_idxs:
            continue
        pairs = _symmetric_optimal_pairs(
            o_idxs, n_idxs, old, new,
            lambda oi, ni: abs(old[oi]["char_start"] - new[ni]["char_start"]),
        )
        for i, j in pairs:
            used_old.add(i)
            used_new.add(j)
            if old[i]["raw_text"] != new[j]["raw_text"]:
                result.append(_delta(old[i], new[j], "FORMATTING_ONLY"))

    # Step 2: Reversal-invariant changed-entity matching partitioned strictly by signal_type (M9-3)
    rem_old_by_type: dict[str, list[int]] = {}
    rem_new_by_type: dict[str, list[int]] = {}
    for i in range(len(old)):
        if i not in used_old:
            rem_old_by_type.setdefault(old[i]["signal_type"], []).append(i)
    for j in range(len(new)):
        if j not in used_new:
            rem_new_by_type.setdefault(new[j]["signal_type"], []).append(j)

    num_changes = len(changes)
    old_cidx = {i: _change_index(old[i], changes, "old") for i in range(len(old)) if i not in used_old}
    new_cidx = {j: _change_index(new[j], changes, "new") for j in range(len(new)) if j not in used_new}

    for sig_type, o_idxs in rem_old_by_type.items():
        n_idxs = rem_new_by_type.get(sig_type)
        if not n_idxs:
            continue
        k_match = min(len(o_idxs), len(n_idxs))
        max_cd = max(
            (abs(old[i]["char_start"] - new[j]["char_start"]) for i in o_idxs for j in n_idxs),
            default=0,
        )
        max_od = max(
            (
                abs(
                    (old_cidx[i] if old_cidx[i] is not None else num_changes)
                    - (new_cidx[j] if new_cidx[j] is not None else num_changes)
                )
                for i in o_idxs for j in n_idxs
            ),
            default=0,
        )
        cd_base = k_match * max_cd + 1
        od_base = (k_match * max_od + 1) * cd_base

        def changed_cost(oi: int, ni: int, _cd_base=cd_base, _od_base=od_base) -> int:
            oci = old_cidx[oi]
            nci = new_cidx[ni]
            same_pen = 0 if (oci is not None and oci == nci) else 1
            op_dist = abs((oci if oci is not None else num_changes) - (nci if nci is not None else num_changes))
            ch_dist = abs(old[oi]["char_start"] - new[ni]["char_start"])
            return same_pen * _od_base + op_dist * _cd_base + ch_dist

        pairs = _symmetric_optimal_pairs(o_idxs, n_idxs, old, new, changed_cost)
        for i, j in pairs:
            used_old.add(i)
            used_new.add(j)
            result.append(_delta(old[i], new[j], "CHANGED"))

    for i in range(len(old)):
        if i not in used_old:
            result.append(_delta(old[i], None, "DELETED"))
    for j in range(len(new)):
        if j not in used_new:
            result.append(_delta(None, new[j], "ADDED"))
    return sorted(result, key=lambda item: ((item["old_entity"] or item["new_entity"])["signal_type"],
                                             (item["old_entity"] or {"char_start": -1})["char_start"],
                                             (item["new_entity"] or {"char_start": -1})["char_start"]))
