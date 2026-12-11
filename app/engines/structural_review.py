"""Review evidence that depends on aligned provision identities and document structure."""

from collections import defaultdict
import re
import unicodedata

from app.engines.entity_extractor import named_headings
from app.engines.review_priority import max_priority
from app.engines.similarity import canonical_label_key

_NUMBERED_REFERENCE = re.compile(
    r"(?:(?:ĐIỂM (?P<point>[A-ZĐ]) )?(?:KHOẢN (?P<clause>\d+(?:\.\d+)*) ))?"
    r"ĐIỀU (?P<article>\d+(?:\.\d+)*)"
)
_SENSITIVE_LOCATOR = re.compile(
    r"\b(?:tranh chấp|tài phán|tòa án|trọng tài|luật áp dụng|chấm dứt|"
    r"giới hạn trách nhiệm|bồi thường|phạt vi phạm|bảo mật|giữ bí mật)\b"
)
_SCOPE = re.compile(
    r"\b(?:ngoại lệ|trừ trường hợp|điều kiện|định nghĩa|giải thích từ ngữ|thanh toán|"
    r"nghĩa vụ|trách nhiệm|miễn trừ|tranh chấp|tài phán|tòa án|trọng tài|chấm dứt|luật áp dụng)\b"
)
_ORDER = re.compile(
    r"\b(?:ưu tiên|thứ tự|trước tiên|sau đó|tiếp theo|chỉ sau khi|trước khi|sau khi|"
    r"thực hiện|quy trình|trình tự|nghiệm thu|bàn giao)\b"
)
_GLOSSARY = re.compile(r"\b(?:định nghĩa|giải thích từ ngữ|giải thích thuật ngữ|chú giải|bảng thuật ngữ)\b")
_DEFINITION_ENTRY = re.compile(
    r"""^(?:(?:"[^"]+"|“[^”]+”|«[^»]+»|‘[^’]+’|'[^']+') (?:được hiểu )?là\b"""
    r"""|(?P<unquoted_term>[^.!?;:,"“”«»‘’']{1,80}?) được hiểu là\b)"""
)
_DEFINITION_TERM_CLAUSE_CUE = re.compile(r"[\d%]|\b(?:phải|sẽ|có trách nhiệm|không được|và|khi|sau|trước)\b")
_LETTERED_APPENDIX = re.compile(r"phụ lục [a-z]")
_OPERATIVE = frozenset({"OBLIGATION", "PROHIBITION_EXEMPTION"})
_MOVED = frozenset({"MOVED", "MOVED_AND_MODIFIED"})
_REFERENCE_REASON = "STRUCTURAL_REFERENCE_TARGET_CHANGED"


def _normalized(text):
    return " ".join(unicodedata.normalize("NFC", text or "").casefold().split())


def _is_definition_entry(body, original_body):
    match = _DEFINITION_ENTRY.match(body)
    if match is None:
        return False
    term = match["unquoted_term"]
    # A bare term starts with a capital. Check only the text before "được hiểu là" for clause cues.
    return term is None or (
        original_body.lstrip()[:1].isupper() and not _DEFINITION_TERM_CLAUSE_CUE.search(term)
    )


def _section_owners(nodes):
    sections, appendices = {}, {}
    section = appendix = None
    for node_id, node in nodes.items():
        context = node["section_context"]
        if node["node_type"] == "PARAGRAPH" and context and node["title"] == context:
            section, appendix = node_id, None
        sections[node_id], appendices[node_id] = section, appendix
        # The parser can leave a lettered appendix heading inside the preceding
        # node. Start a new order group for provisions following that line.
        for heading in named_headings(node["own_text"]):
            if _LETTERED_APPENDIX.fullmatch(_normalized(heading["label"])):
                if section != node_id or _normalized(context) != _normalized(heading[0]):
                    appendix = (node_id, heading.start())
    return sections, appendices


def _has_direct_modality(entities):
    return any(e.get("evidence_scope") != "INHERITED" and e.get("modality_group") in _OPERATIVE
               for e in entities)


def _numbered_index(nodes):
    labels = {node_id: canonical_label_key(node["number_label"]) for node_id, node in nodes.items()}
    index = {}
    for node_id, node in nodes.items():
        label = labels[node_id]
        if not label:
            continue
        if node["node_type"] == "ARTICLE":
            keys = [(label, None)]
        elif node["node_type"] == "CLAUSE" and (article := labels.get(node["parent_id"])):
            # Both “khoản 2 Điều 4” and “khoản 4.2 Điều 4” can cite a dotted clause.
            keys = [(article, label)]
            if label.startswith(article + "."):
                keys.append((article, label[len(article) + 1:]))
                keys.append((label, None))
        else:
            continue
        for key in keys:
            # Duplicate locators cannot establish identity across versions.
            index[key] = None if key in index else node_id
    return index


class NumberedReferences:
    def __init__(self, records, old, new):
        self.targets = (_numbered_index(old), _numbered_index(new))
        self.paired = {row["old_node_id"]: row["new_node_id"] for row in records
                       if row["old_node_id"] is not None and row["new_node_id"] is not None}

    def resolve(self, entity, side):
        label = entity.get("cross_ref_target") if entity else None
        match = _NUMBERED_REFERENCE.fullmatch(label) if label else None
        if not match:
            return None, None
        key = match["article"], match["clause"]
        return self.targets[side].get(key), match["point"]

    def same_destination(self, before, after):
        old_id, old_point = self.resolve(before, 0)
        new_id, new_point = self.resolve(after, 1)
        return new_id is not None and self.paired.get(old_id) == new_id and old_point == new_point


def is_numbered_reference(entity):
    return bool(entity and _NUMBERED_REFERENCE.fullmatch(entity.get("cross_ref_target") or ""))


def contextual_reference_pairs(row, old_node, new_node, references):
    """Return numbered citation pairs and whether their surrounding prose matches."""
    entities = []
    contexts = []
    for side, node in (("old", old_node), ("new", new_node)):
        refs = [e for e in row[f"{side}_entities"] if is_numbered_reference(e)]
        if not refs or (entities and len(refs) != len(entities[0])):
            return [], False
        refs.sort(key=lambda e: e["char_start"])
        text, start = node["own_text"], node["body_offset"]
        prose = []
        for ref in refs:
            prose.append(_normalized(text[start:ref["char_start"]]))
            start = ref["char_end"]
        prose.append(_normalized(text[start:]))
        entities.append(refs)
        contexts.append(prose)
    pairs = list(zip(*entities))
    same_prose = contexts[0] == contexts[1]
    # An unrelated prose edit need not break pairing. Require every slot to
    # keep its aligned destination in order before accepting the relaxed match.
    if same_prose or all(references.same_destination(before, after) for before, after in pairs):
        return pairs, same_prose
    return [], False


def _reference_pairs(row, old_node, new_node, references):
    positional, _ = contextual_reference_pairs(row, old_node, new_node, references)
    if positional:
        yield from positional
    used_old, used_new = set(), set()
    for before, after in positional:
        used_old.add(before["entity_id"])
        used_new.add(after["entity_id"])
    for delta in row["entity_deltas"]:
        if delta["signal_type"] == "CROSS_REF_CHANGE":
            before, after = delta["old_entity"], delta["new_entity"]
            if ((before and before["entity_id"] in used_old)
                    or (after and after["entity_id"] in used_new)):
                continue
            if before:
                used_old.add(before["entity_id"])
            if after:
                used_new.add(after["entity_id"])
            yield before, after
    # Verbatim references do not create a delta, even if the same label now points elsewhere.
    old_refs = {e["cross_ref_target"]: e for e in row["old_entities"]
                if e.get("cross_ref_target") and e["entity_id"] not in used_old}
    new_refs = {e["cross_ref_target"]: e for e in row["new_entities"]
                if e.get("cross_ref_target") and e["entity_id"] not in used_new}
    for label in old_refs.keys() & new_refs.keys():
        yield old_refs[label], new_refs[label]


def _raise_review(row, reason, *, renumbered_target=False):
    codes = {reason}
    if reason == _REFERENCE_REASON:
        codes.add("INTERNAL_CROSS_REFERENCE_RISK")
        row["semantic_signals"] = sorted(set(row["semantic_signals"]) | {"INTERNAL_CROSS_REFERENCE_RISK"})
        if renumbered_target:
            codes.add("CROSS_REFERENCE_TARGET_RENUMBERED")
    row["warnings"] = sorted(set(row["warnings"]) | codes)
    row["review_reasons"] = sorted(set(row["review_reasons"]) | codes)
    row["review_priority"] = max_priority(row["review_priority"], "HIGH")
    row["needs_review"] = True


def _raise_order_reversals(groups):
    # A prefix maximum or suffix minimum proves that at least one operative peer
    # crossed this provision. Insertions and deletions alone cannot cause an inversion.
    for entries in groups.values():
        entries.sort(key=lambda entry: entry[0])
        for ordered in (entries, reversed(entries)):
            forward = ordered is entries
            furthest = -1 if forward else float("inf")
            for _, position, row, structural in ordered:
                crossed = position < furthest if forward else position > furthest
                if crossed and structural:
                    _raise_review(row, "STRUCTURAL_OPERATIVE_ORDER_CHANGED")
                furthest = max(furthest, position) if forward else min(furthest, position)


def apply_structural_review(records, old, new):
    """Use final pairs, including Stage 3 recovery, before aggregating document warnings."""
    paired = [r for r in records if r["old_node_id"] is not None and r["new_node_id"] is not None]
    old_rows = {r["old_node_id"]: r for r in records if r["old_node_id"] is not None}
    new_rows = {r["new_node_id"]: r for r in records if r["new_node_id"] is not None}
    old_sections, old_appendices = _section_owners(old)
    new_sections, new_appendices = _section_owners(new)
    aligned_sections = {
        old_id: new_id for old_id, pair in old_rows.items()
        if (new_id := pair["new_node_id"]) is not None
        and old_sections[old_id] == old_id and new_sections[new_id] == new_id
    }
    aligned_new_sections = set(aligned_sections.values())
    scope_changes = set()
    section_moves = set()
    for row in paired:
        if row["node_type"] not in ("ARTICLE", "CLAUSE") or row.get("cross_type_match"):
            continue
        old_id, new_id = row["old_node_id"], row["new_node_id"]
        old_section, new_section = old_sections[old_id], new_sections[new_id]
        if old_section is not None and aligned_sections.get(old_section) == new_section and new_section is not None:
            if "SECTION_CONTEXT_CHANGED" in row["warnings"]:
                row["warnings"].remove("SECTION_CONTEXT_CHANGED")
                row["needs_review"] = bool(row["warnings"])
        if ((old_section is None or old_section in aligned_sections)
                and (new_section is None or new_section in aligned_new_sections)
                and aligned_sections.get(old_section) != new_section):
            section_moves.add(old_id)
        if row["parent_changed"] or (old_id in section_moves and (
            _SCOPE.search(_normalized(old[old_id]["section_context"]))
            or _SCOPE.search(_normalized(new[new_id]["section_context"]))
        )):
            scope_changes.add(old_id)

    structural = {
        r["old_node_id"] for r in paired
        if r["category"] in _MOVED or "RENUMBERED" in r["change_types"]
    } | scope_changes
    deleted = {old_id for old_id, row in old_rows.items() if row["category"] == "DELETED"}
    if not structural and not deleted:
        return

    refs = NumberedReferences(paired, old, new)
    for row in paired:
        source_id = row["old_node_id"]
        for before, after in _reference_pairs(row, old[source_id], new[row["new_node_id"]], refs):
            old_id, old_point = refs.resolve(before, 0)
            new_id, new_point = refs.resolve(after, 1)
            if old_id is None and new_id is None:
                continue
            # A moved article also changes the locator of its child when the article label changes.
            old_owner = old[old_id]["parent_id"] if old_id else None
            new_owner = new[new_id]["parent_id"] if new_id else None
            if refs.paired.get(old_id) == new_id and new_id is not None and old_point == new_point:
                continue
            affected = [r for r in (old_rows.get(old_id), new_rows.get(new_id),
                                    old_rows.get(old_owner), new_rows.get(new_owner))
                        if r and r["old_node_id"] in structural]
            if affected or source_id in structural or (old_id in deleted and after is not None):
                _raise_review(row, _REFERENCE_REASON, renumbered_target=any(
                    "RENUMBERED" in target["change_types"] for target in affected
                ))
                for target_row in affected:
                    _raise_review(target_row, _REFERENCE_REASON)

    positions = [{node_id: i for i, node_id in enumerate(nodes)} for nodes in (old, new)]
    article_positions = [
        {node_id: i for i, node_id in enumerate(n["node_id"] for n in nodes.values()
                                               if n["node_type"] == "ARTICLE")}
        for nodes in (old, new)
    ]
    groups = defaultdict(list)
    glossary_articles = {
        node_id for node_id, node in old.items() if node["node_type"] == "ARTICLE"
        and _GLOSSARY.search(_normalized(node["title"]))
    }
    direct_operative = {row["old_node_id"] for row in paired if _has_direct_modality(row["old_entities"])}
    operative_parents = {old[node_id]["parent_id"] for node_id in direct_operative}
    sensitive_children = {
        node["parent_id"] for node in old.values() if node["node_type"] == "CLAUSE"
        and _SENSITIVE_LOCATOR.search(_normalized(node["own_text"][node["body_offset"]:]))
    }

    for row in paired:
        kind = row["node_type"]
        if kind not in ("ARTICLE", "CLAUSE") or row.get("cross_type_match"):
            continue
        old_id, new_id = row["old_node_id"], row["new_node_id"]
        before = old[old_id]
        if old_id in scope_changes:
            _raise_review(row, "STRUCTURAL_SCOPE_CHANGED")

        original_body = before["own_text"][before["body_offset"]:]
        body = _normalized(original_body)
        if (kind == "ARTICLE" and row["category"] == "RENUMBERED"
                and article_positions[0][old_id] == article_positions[1][new_id]
                and (old_id in sensitive_children or _SENSITIVE_LOCATOR.search(body)
                     or _SENSITIVE_LOCATOR.search(_normalized(before["title"])))):
            # An in-place reassignment changes how external documents can locate this provision.
            _raise_review(row, "SENSITIVE_PROVISION_RENUMBERED")

        parent = before["parent_id"]
        if (row["parent_status"] in ("CHANGED", "UNKNOWN") or old_id in section_moves
                or old_id in glossary_articles or parent in glossary_articles
                or (kind == "CLAUSE" and _is_definition_entry(body, original_body))):
            continue
        cue_text = body if kind == "CLAUSE" else _normalized(before["title"])
        if (old_id in direct_operative or (kind == "ARTICLE" and old_id in operative_parents)
                or _ORDER.search(cue_text) or _SCOPE.search(cue_text)):
            group = (kind, parent, old_sections[old_id], new_sections[new_id],
                     old_appendices[old_id], new_appendices[new_id])
            groups[group].append((positions[0][old_id], positions[1][new_id], row, old_id in structural))
    _raise_order_reversals(groups)
