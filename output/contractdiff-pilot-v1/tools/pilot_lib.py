"""Independent text-difference preparation and fail-closed human review gate.

This module does not import the ContractDiff parser, aligner or semantic detector.
Offsets are zero-based half-open indices into canonical paragraph lines.
"""
import difflib
from datetime import datetime
import hashlib
import json
import re
import unicodedata
from pathlib import Path

LABELS = ["MODIFIED", "ADDED", "DELETED", "MOVED", "RENUMBERED", "SPLIT", "MERGED",
          "FORMAT_ONLY", "EXTRACTION_ARTIFACT", "UNCHANGED", "MONEY_CHANGE",
          "DATE_DURATION_CHANGE", "PERCENTAGE_CHANGE", "MODALITY_SIGNAL_CHANGE",
          "CROSS_REF_CHANGE", "TABLE_CELL", "TABLE_ROW_ADDED", "TABLE_ROW_DELETED",
          "TABLE_ROW_MOVED", "OTHER"]
START = re.compile(r"^(?:Điều\s+\d+|PHẦN\s|PHỤ LỤC\s|CHƯƠNG\s|\d+(?:\.\d+)*[.)]\s|[a-zđ][.)]\s|[-+•]\s)")
TEXT_SCHEMA = "text-change-v1"
STRUCTURAL_TEXT_CHANGES = {"MOVED", "RENUMBERED", "SPLIT", "MERGED", "TABLE_ROW_MOVED", "FORMAT_ONLY"}


def normalize_text_event(original):
    """Upgrade old semantic booleans without interpreting them as text booleans."""
    import copy
    event = copy.deepcopy(original)
    legacy = "text_changed" not in event
    reference = event.get("semantic_review") or {}
    if not isinstance(reference, dict):
        raise ValueError("Nhận xét ngữ nghĩa tham khảo phải là object")
    reference.setdefault("meaning_changed", event.get("meaning_changed") if type(event.get("meaning_changed")) is bool else None)
    if legacy:
        reference.setdefault("description", event.get("description", ""))
    reference["scored"] = False
    event["semantic_review"] = reference
    event.pop("meaning_changed", None)
    if legacy:
        event["text_changed"] = (event.get("old_quote") != event.get("new_quote") or
                                 bool(set(event.get("labels", [])) & STRUCTURAL_TEXT_CHANGES))
        event["text_changed_origin"] = "derived_from_text_or_structure"
    return event


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def clean_page(text, page_number):
    """Remove only recorded running headers; preserve text and paragraph evidence."""
    units, removed, pending = [], [], []

    def flush():
        if pending:
            units.append({"text": " ".join(x["text"] for x in pending), "pages": [page_number],
                          "source_lines": list(pending)})
            pending.clear()

    lines = text.splitlines()
    for index, raw in enumerate(lines):
        line = unicodedata.normalize("NFC", re.sub(r"\s+", " ", raw).strip())
        if "CÔNG BÁO/Số" in line or (line.isdigit() and (index < 3 or index >= len(lines) - 2)):
            removed.append({"page": page_number, "line_index": index, "text": raw, "reason": "RUNNING_HEADER"})
            continue
        if not line:
            flush()
            continue
        if START.match(line):
            flush()
        pending.append({"page": page_number, "line_index": index, "text": line})
    flush()
    return units, removed


def proposal(old, new, opcode):
    label = {"insert": "ADDED", "delete": "DELETED", "replace": "MODIFIED"}.get(opcode, "UNCHANGED")
    norm = lambda text: re.sub(r"\s+", "", text).casefold()
    meaning = norm(old) != norm(new)
    if old != new and not meaning:
        label = "FORMAT_ONLY"
    return {"labels": [label], "meaning_changed": meaning,
            "description": "Khác biệt văn bản cần người duyệt xác nhận loại và ý nghĩa.",
            "old_quote": old, "new_quote": new}


def make_changes(pair_id, old_units, new_units):
    old, new = ([u["text"] for u in units] for units in (old_units, new_units))
    changes = []
    for op, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        left, right = "\n".join(old[a:b]), "\n".join(new[c:d])
        changes.append({"change_id": f"{pair_id}-C{len(changes) + 1:03d}", "opcode": op,
                        "old_range": [a, b], "new_range": [c, d], "old_text": left, "new_text": right,
                        "old_pages": sorted({p for u in old_units[a:b] for p in u["pages"]}),
                        "new_pages": sorted({p for u in new_units[c:d] for p in u["pages"]}),
                        "old_context": old[max(0, a - 1):min(len(old), b + 1)],
                        "new_context": new[max(0, c - 1):min(len(new), d + 1)],
                        "proposal": proposal(left, right, op)})
    return changes


def load_verified(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    raw = (root / "dataset.json").read_bytes()
    digest = sha256(raw)
    if digest != manifest["dataset_sha256"]:
        raise ValueError("dataset.json khác hash đã khóa")
    dataset = json.loads(raw)
    for relative, expected in dataset["artifacts"].items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file() or sha256(path.read_bytes()) != expected:
            raise ValueError(f"Tệp thiếu hoặc khác hash: {relative}")
    return dataset, digest


def validate_review(dataset, digest, review):
    if not isinstance(review, dict):
        raise ValueError("Quyết định phải là một JSON object")
    if review.get("dataset_id") != dataset["dataset_id"] or review.get("dataset_sha256") != digest:
        raise ValueError("Quyết định thuộc bộ dữ liệu/hash khác")
    if not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip():
        raise ValueError("Cần tên người duyệt")
    decisions = review.get("decisions")
    if not isinstance(decisions, dict):
        raise ValueError("Thiếu decisions")
    expected = {c["change_id"] for p in dataset["pairs"] for c in p["changes"]}
    if set(decisions) - expected:
        raise ValueError("Có ID thay đổi lạ")
    missing = expected - decisions.keys()
    if missing:
        raise ValueError(f"Còn {len(missing)} thay đổi chưa duyệt")
    output = []
    event_ids = set()
    for pair in dataset["pairs"]:
        records, include = [], True
        for change in pair["changes"]:
            cid = change["change_id"]
            item = decisions[cid]
            if not isinstance(item, dict):
                raise ValueError(f"{cid}: quyết định không hợp lệ")
            decision = item.get("decision")
            origin = item.get("review_origin", review.get("review_origin", "human"))
            if origin not in ("ai", "human"):
                raise ValueError(f"{cid}: nguồn duyệt phải là ai hoặc human")
            if decision not in ("accept", "fix", "exclude") or not item.get("reviewed_at"):
                raise ValueError(f"{cid}: chưa duyệt xong")
            try:
                timestamp = datetime.fromisoformat(item["reviewed_at"].replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    raise ValueError("missing timezone")
            except (AttributeError, TypeError, ValueError):
                raise ValueError(f"{cid}: thời điểm duyệt phải là ISO 8601 kèm múi giờ") from None
            note = item.get("note", "")
            if not isinstance(note, str) or (decision in ("fix", "exclude") and not note.strip()):
                raise ValueError(f"{cid}: cần ghi chú khi sửa/loại")
            events = item.get("events") if decision == "fix" else [change["proposal"]]
            if decision == "exclude":
                include, events = False, []
            elif not isinstance(events, list) or not events:
                raise ValueError(f"{cid}: thiếu sự kiện đã sửa")
            normalized_events = []
            for event in events:
                if not isinstance(event, dict):
                    raise ValueError(f"{cid}: sự kiện không hợp lệ")
                if review.get("annotation_schema") == TEXT_SCHEMA and "text_changed" not in event:
                    raise ValueError(f"{cid}: cần xác nhận thay đổi văn bản")
                event = normalize_text_event(event)
                if "event_id" in event:
                    event_id = event["event_id"]
                    if not isinstance(event_id, str) or not event_id.strip() or event_id in event_ids:
                        raise ValueError(f"{cid}: ID sự kiện trống hoặc trùng")
                    event_ids.add(event_id)
                labels = event.get("labels", [])
                if not labels or not isinstance(labels, list) or any(x not in LABELS for x in labels):
                    raise ValueError(f"{cid}: loại nhãn không hợp lệ")
                if type(event.get("text_changed")) is not bool:
                    raise ValueError(f"{cid}: cần xác nhận thay đổi văn bản")
                if set(labels) == {"UNCHANGED"} and event["text_changed"]:
                    raise ValueError(f"{cid}: UNCHANGED không được đồng thời có thay đổi văn bản")
                reference = event["semantic_review"]
                if reference.get("meaning_changed") is not None and type(reference["meaning_changed"]) is not bool:
                    raise ValueError(f"{cid}: nhận xét ngữ nghĩa tham khảo không hợp lệ")
                for side in ("old", "new"):
                    quote = event.get(side + "_quote")
                    source = pair.get(side + "_text", change.get(side + "_text", quote))
                    if not isinstance(quote, str) or quote not in source:
                        raise ValueError(f"{cid}: trích dẫn {side} không thuộc văn bản đầu vào")
                    location = event.get(side + "_location")
                    if location is not None:
                        if (not isinstance(location, dict) or
                            type(location.get("start")) is not int or type(location.get("end")) is not int or
                            not 0 <= location["start"] < location["end"] <= len(source) or
                            source[location["start"]:location["end"]] != quote or
                            location.get("source_id") != pair.get(side + "_source") or
                            not isinstance(location.get("pages"), list) or
                            not location["pages"] or any(type(p) is not int or p < 1 for p in location["pages"])):
                            raise ValueError(f"{cid}: vị trí nguồn {side} không khớp trích dẫn")
                    coverage = event.get("coverage")
                    if coverage is not None:
                        if not isinstance(coverage, dict) or not isinstance(coverage.get(side), list):
                            raise ValueError(f"{cid}: vị trí bao phủ {side} không hợp lệ")
                        for span in coverage[side]:
                            if (not isinstance(span, dict) or location is None or
                                type(span.get("start")) is not int or type(span.get("end")) is not int or
                                not location["start"] <= span["start"] < span["end"] <= location["end"] or
                                span.get("change_id") not in {c["change_id"] for c in pair["changes"]}):
                                raise ValueError(f"{cid}: vị trí bao phủ {side} không khớp nguồn")
                if not isinstance(event.get("description"), str) or not event["description"].strip():
                    raise ValueError(f"{cid}: cần mô tả sự kiện")
                normalized_events.append(event)
            records.append({"change_id": cid, "decision": decision, "note": note,
                            "review_origin": origin, "reviewed_by": item.get("reviewed_by") or review["reviewer"].strip(),
                            "review_scope": item.get("review_scope", "textual_region"),
                            "confidence": item.get("confidence"),
                            "source_pages": item.get("source_pages"),
                            "needs_atomic_decomposition": item.get("needs_atomic_decomposition", False),
                            "table_coordinate": change.get("table_coordinate"),
                            "text_review": item.get("text_review"),
                            "annotation_revision": item.get("annotation_revision"),
                            "annotation_history": item.get("annotation_history"),
                            "reviewed_at": item["reviewed_at"], "events": normalized_events})
        output.append({"pair_id": pair["pair_id"], "include_in_evaluation": include, "reviewed_changes": records})
    return output


def review_provenance(pairs):
    records = [item for pair in pairs for item in pair["reviewed_changes"]]
    ai = sum(item["review_origin"] == "ai" for item in records)
    human = len(records) - ai
    status = ("AI_REVIEWED_DELEGATED_BY_AUTHOR" if not human else
              "MIXED_HUMAN_AI_REVIEW" if ai else "MACHINE_PROPOSED_HUMAN_VERIFIED_SINGLE_REVIEWER")
    return {"label_status": status, "ai_reviewed_items": ai, "human_reviewed_items": human,
            "compound_review_items": [item["change_id"] for item in records if item["needs_atomic_decomposition"]]}
