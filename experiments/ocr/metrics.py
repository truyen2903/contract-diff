"""Reference scoring in top-left, unrotated PDF points."""

from dataclasses import dataclass
import math
import re
import unicodedata


KINDS = ("number", "money", "date", "percent", "negation")
NUMBER = re.compile(r"[+−-]?[0-9]+(?:[.,][0-9]+)*")
DATE = re.compile(r"(?:[0-9]{1,4}([/.-])[0-9]{1,2}\1[0-9]{1,4})")
CURRENCY = r"(?:USD|VND|EUR|GBP|₫|đ|\$|€|£)"
MONEY = re.compile(rf"(?:[+−-]?{CURRENCY}{NUMBER.pattern}|{NUMBER.pattern}{CURRENCY})", re.I)
PERCENT = re.compile(rf"{NUMBER.pattern}%")
CURRENCY_WORD = re.compile(CURRENCY, re.I)
NEGATIONS = {"không", "chẳng", "chưa", "cấm", "chớ", "no", "not", "never",
             "neither", "nor", "without", "cannot"}
MONTHS = set(("jan january feb february mar march apr april may jun june jul july "
              "aug august sep sept september oct october nov november dec december").split())
DAY = re.compile(r"[0-9]{1,2}(?:st|nd|rd|th)?")
YEAR = re.compile(r"[0-9]{4}")
MONTH_NUMBER = re.compile(r"[0-9]{1,2}")


def date_length(values, i):
    start = values[i]
    if DATE.fullmatch(start):
        return 1
    if i + 2 < len(values):
        middle, end = values[i + 1:i + 3]
        if YEAR.fullmatch(end) and (
            (start.lower() in MONTHS and DAY.fullmatch(middle))
            or (DAY.fullmatch(start) and middle.lower() in MONTHS)
        ):
            return 3
    if i + 4 < len(values):
        month_label, month, year_label, year = values[i + 1:i + 5]
        if (DAY.fullmatch(start) and month_label.casefold() == "tháng"
                and MONTH_NUMBER.fullmatch(month) and year_label.casefold() == "năm"
                and YEAR.fullmatch(year)):
            return 5
    return 0


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def critical_value(text):
    # Keep formatting, decimal separators, signs and internal whitespace exact.
    return normalize(text).strip('()[]{}"“”‘’«»,;:!?。.')


def critical_spans(words):
    """Recognize common contract literals. A corpus can annotate additional spans."""
    values = [critical_value(word) for word in words]
    spans = []
    i = 0
    while i < len(values):
        value = values[i]
        lower = value.casefold().replace("’", "'")
        following = values[i + 1] if i + 1 < len(values) else ""
        end = i + 1
        if lower == "no" and words[i].lower() == "no." and NUMBER.fullmatch(following):
            i += 1
            continue
        if lower in NEGATIONS or lower.endswith("n't"):
            kind = "negation"
        elif date_size := date_length(values, i):
            kind, end = "date", i + date_size
        elif MONEY.fullmatch(value):
            kind = "money"
        elif PERCENT.fullmatch(value):
            kind = "percent"
        elif NUMBER.fullmatch(value):
            kind = "number"
            if CURRENCY_WORD.fullmatch(following):
                kind, end = "money", i + 2
            elif following.casefold() in {"%", "percent"}:
                kind, end = "percent", i + 2
            elif (following.casefold() == "per" and i + 2 < len(values)
                  and values[i + 2].casefold() == "cent"):
                kind, end = "percent", i + 3
        elif CURRENCY_WORD.fullmatch(value) and NUMBER.fullmatch(following):
            kind, end = "money", i + 2
        else:
            i += 1
            continue
        spans.append({"kind": kind, "text": critical_value(" ".join(words[i:end])),
                      "start": i, "end": end})
        i = end
    return spans


def distance(reference, actual):
    if len(actual) > len(reference):
        reference, actual = actual, reference
    previous = list(range(len(actual) + 1))
    for i, ref in enumerate(reference, 1):
        row = [i]
        for j, got in enumerate(actual, 1):
            row.append(min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (ref != got)))
        previous = row
    return previous[-1]


def valid_box(box):
    return (isinstance(box, (list, tuple)) and len(box) == 4
            and all(type(v) in (int, float) and math.isfinite(v) for v in box)
            and box[0] < box[2] and box[1] < box[3])


def center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def contains(box, point):
    return box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3]


def union(boxes):
    boxes = [box for box in boxes if valid_box(box)]
    if boxes:
        return [min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)]
    return None


def iou(a, b):
    if not valid_box(a) or not valid_box(b):
        return 0.0
    intersection = (max(0, min(a[2], b[2]) - max(a[0], b[0]))
                    * max(0, min(a[3], b[3]) - max(a[1], b[1])))
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area_a + area_b - intersection)


@dataclass
class Alignment:
    matches: list
    insertions: dict

    def between(self, start, end):
        indices = []
        for i in range(start, end):
            if i > start:
                indices.extend(self.insertions.get(i, []))
            if self.matches[i] is not None:
                indices.append(self.matches[i])
        return indices


def box_pairs(reference, evidence):
    """Collect nonzero overlaps once for text alignment and geometric scoring."""
    boxes = [(j, word["bbox"]) for j, word in enumerate(evidence)
             if valid_box(word.get("bbox"))]
    pairs = {}
    for i, ref in enumerate(reference):
        a = ref.get("bbox")
        if not valid_box(a):
            continue
        for j, b in boxes:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                pairs[i, j] = iou(a, b)
    return pairs


def geometric_matches(pairs):
    """Match geometry independently of reading order or recognized spelling."""
    matched = {}
    used = set()
    for (i, j), overlap in sorted(pairs.items(), key=lambda pair: (-pair[1], pair[0])):
        if i not in matched and j not in used:
            matched[i] = (j, overlap)
            used.add(j)
    return matched


def align(reference, actual, pairs=None):
    """One-to-one edit alignment. Use box overlap to break equal-cost ties."""
    overlaps = pairs or {}
    # Keep scores in two rows and one byte of traceback per pair.
    reference_keys = [critical_value(word["text"]).casefold() for word in reference]
    actual_keys = [critical_value(word["text"]).casefold() for word in actual]
    width = len(actual) + 1
    trace = [bytearray([2]) * width]
    previous = [(j, 0.0) for j in range(width)]
    for i, ref in enumerate(reference_keys, 1):
        row = [(i, 0.0)]
        operations = bytearray([1])
        for j, got in enumerate(actual_keys, 1):
            edits, overlap = previous[j - 1]
            options = (
                (edits + (ref != got),
                 overlap - overlaps.get((i - 1, j - 1), 0), 0),
                (previous[j][0] + 1, previous[j][1], 1),
                (row[-1][0] + 1, row[-1][1], 2),
            )
            score = min(options)
            row.append(score[:2])
            operations.append(score[2])
        previous = row
        trace.append(operations)

    matches = [None] * len(reference)
    insertions = {}
    i, j = len(reference), len(actual)
    while i or j:
        operation = trace[i][j]
        if operation == 0:
            i, j = i - 1, j - 1
            matches[i] = j
        elif operation == 1:
            i -= 1
        else:
            j -= 1
            insertions.setdefault(i, []).append(j)
    return Alignment(matches, {i: list(reversed(js)) for i, js in insertions.items()})


def positions(indices, words, field):
    return [words[i].get(field) for i in indices]


def warning_matches(warnings, ref_box, tokens):
    """Credit an explicit location-scoped warning, using the interface's string list."""
    for warning in warnings:
        if bbox_match := re.match(
            r"^OCR_UNVERIFIED bbox=\[([^\]]+)\](?:\s|$)", warning
        ):
            try:
                box = [float(v) for v in bbox_match[1].split(",")]
            except ValueError:
                continue
            # A whole-page box must not excuse an individual critical error.
            if valid_box(box) and iou(box, ref_box) >= 0.25:
                return warning
        if loc := re.match(r"^OCR_UNVERIFIED line=(\d+) word=(\d+)(?:\s|$)", warning):
            if any(token.get("location") == (int(loc[1]), int(loc[2])) for token in tokens):
                return warning
    return None


def detected_spans(words):
    spans = critical_spans([word["text"] for word in words])
    covered = {i for span in spans for i in range(span["start"], span["end"])}
    spans.extend({"kind": word["critical"], "text": critical_value(word["text"]),
                  "start": i, "end": i + 1}
                 for i, word in enumerate(words)
                 if word.get("critical") in KINDS and i not in covered)
    return spans


def comparison_value(kind, text):
    value = critical_value(text)
    return value.casefold().replace("’", "'") if kind == "negation" else value


def critical_events(reference, evidence, transcript, spans, warnings, pairs):
    """Score the exported page text and its evidence independently at each slot."""
    expected = [word["text"] for word in reference]
    evidence_alignment = align(reference, evidence, pairs)
    evidence_text = [word["text"] for word in evidence]
    transcript_text = [word["text"] for word in transcript]
    transcript_alignment = (evidence_alignment if evidence_text == transcript_text
                            else align(reference, transcript))
    reference_values = [critical_value(" ".join(expected[s["start"]:s["end"]])) for s in spans]
    totals = {kind: {"correct": 0, "total": 0, "unexpected": 0} for kind in KINDS}
    errors = []
    covered_evidence, covered_transcript = set(), set()
    evidence_spans, transcript_spans = detected_spans(evidence), detected_spans(transcript)

    def polarity_map(detected):
        return {i: span["kind"] == "negation"
                for span in detected for i in range(span["start"], span["end"])}

    evidence_polarity, transcript_polarity = map(polarity_map, (evidence_spans, transcript_spans))

    def covered_slot(ids, polarity, kind):
        # An inserted negation can otherwise be swallowed by a missing
        # numerical field (and the reverse), with only one error reported.
        expects_negation = kind == "negation"
        return (i for i in ids if polarity.get(i, expects_negation) == expects_negation)

    def record(kind, error, expected_value, evidence_ids, transcript_ids, box, span=None):
        attached = [evidence[i] for i in evidence_ids]
        verified = any(word.get("verified") is True for word in attached)
        scoped = warning_matches(warnings, box, attached)
        # A unique, absent token on an unboxed transcript can be named verbatim.
        if not scoped and span and box is None and not attached:
            if reference_values.count(expected_value) == 1:
                named = f"OCR_UNVERIFIED token={expected_value}"
                if named in warnings:
                    scoped = named
        errors.append({
            "kind": kind, "error": error, "expected": expected_value, "span": span,
            "evidence": [evidence[i] for i in evidence_ids],
            "page_text": " ".join(positions(transcript_ids, transcript, "text")),
            "bbox": box, "verified": verified, "warning": scoped,
            "silent": verified or scoped is None,
        })

    for span in spans:
        start, end, kind = span["start"], span["end"], span["kind"]
        target = critical_value(" ".join(expected[start:end]))
        evidence_ids = evidence_alignment.between(start, end)
        transcript_ids = transcript_alignment.between(start, end)
        box = union(positions(range(start, end), reference, "bbox"))
        covered_evidence.update(covered_slot(evidence_ids, evidence_polarity, kind))
        covered_transcript.update(covered_slot(transcript_ids, transcript_polarity, kind))
        evidence_value = comparison_value(kind, " ".join(positions(evidence_ids, evidence, "text")))
        transcript_value = comparison_value(kind, " ".join(positions(transcript_ids, transcript, "text")))
        totals[kind]["total"] += 1
        target_value = comparison_value(kind, target)
        if evidence_value == transcript_value == target_value:
            totals[kind]["correct"] += 1
        else:
            error = "wrong" if any(value and value != target_value for value in
                                   (evidence_value, transcript_value)) else "missing"
            record(kind, error, target, evidence_ids, transcript_ids, box, [start, end])

    # Match unexpected exports by their reference position and literal. Either
    # scoring surface can introduce a critical token absent from ground truth.
    extras = {}
    for surface, alignment, covered, candidates in (
        ("evidence", evidence_alignment, covered_evidence, evidence_spans),
        ("transcript", transcript_alignment, covered_transcript, transcript_spans),
    ):
        anchors = {j: i for i, j in enumerate(alignment.matches) if j is not None}
        anchors.update({j: i for i, js in alignment.insertions.items() for j in js})
        occurrences = {}
        for span in candidates:
            ids = list(range(span["start"], span["end"]))
            if covered.intersection(ids):
                continue
            key = (anchors[ids[0]], span["kind"], comparison_value(span["kind"], span["text"]))
            count = occurrences.get(key, 0)
            occurrences[key] = count + 1
            extras.setdefault((*key, count), {})[surface] = ids
    for (_, kind, _, _), surfaces in extras.items():
        evidence_ids = surfaces.get("evidence", [])
        transcript_ids = surfaces.get("transcript", [])
        totals[kind]["unexpected"] += 1
        record(kind, "unexpected", None, evidence_ids, transcript_ids,
               union(positions(evidence_ids, evidence, "bbox")))
    return totals, errors


def table_scores(cells, evidence, matches):
    """Project observed words into reference cells using their box centers."""
    counts = {"cell": [0, 0], "row_structure": [0, 0], "column_structure": [0, 0]}
    rows, columns = {}, {}
    failures = []
    for cell in cells:
        inside = {i for i, word in enumerate(evidence) if valid_box(word.get("bbox"))
                  and contains(cell["bbox"], center(word["bbox"]))}
        start, end = cell["start"], cell["end"]
        observed = " ".join(evidence[i]["text"] for i in sorted(inside))
        expected = normalize(cell["text"])
        assigned = {matches[i][0] for i in range(start, end)
                    if i in matches and matches[i][1] >= 0.25}
        structure = len(assigned) == end - start and inside == assigned
        accurate = observed == expected
        counts["cell"][0] += accurate
        counts["cell"][1] += 1
        rows.setdefault((cell["table"], cell["row"]), []).append(structure)
        columns.setdefault((cell["table"], cell["column"]), []).append(structure)
        if not accurate or not structure:
            failures.append({**cell, "observed": observed, "membership_correct": structure})
    for name, groups in (("row_structure", rows), ("column_structure", columns)):
        counts[name] = [sum(map(all, groups.values())), len(groups)]
    return counts, failures


def score_page(gold, text, evidence, warnings):
    expected_text, observed_text = normalize(gold["text"]), normalize(text)
    reference = gold.get("words", [{"text": word} for word in expected_text.split()])
    transcript = [{"text": word} for word in observed_text.split()]
    spans = gold.get("critical")
    if spans is None:
        spans = critical_spans([word["text"] for word in reference])
    pairs = box_pairs(reference, evidence)
    critical, errors = critical_events(reference, evidence, transcript, spans, warnings, pairs)
    matches = geometric_matches(pairs)
    overlaps = [matches.get(i, (None, 0))[1] for i, ref in enumerate(reference)
                if valid_box(ref.get("bbox"))]
    tables, failures = table_scores(gold.get("cells", []), evidence, matches)
    return {
        "characters": [distance(expected_text, observed_text), len(expected_text)],
        "words": [distance(expected_text.split(), observed_text.split()), len(reference)],
        "critical": critical, "critical_errors": errors,
        "coordinate_iou": [sum(overlaps), len(overlaps)],
        "coordinate_iou_at_0_5": [sum(overlap >= 0.5 for overlap in overlaps), len(overlaps)],
        "tables": tables, "table_failures": failures,
    }


def aggregate(pages):
    def metric(pairs):
        numerator = sum(count for count, _ in pairs)
        denominator = sum(count for _, count in pairs)
        return {"numerator": numerator, "denominator": denominator,
                "value": numerator / denominator if denominator else None}

    result = {name: metric([page[name] for page in pages]) for name in
              ("characters", "words", "coordinate_iou", "coordinate_iou_at_0_5")}
    result["cer"] = result.pop("characters")
    result["wer"] = result.pop("words")
    result["critical"] = {}
    for kind in KINDS:
        scores = [page["critical"][kind] for page in pages]
        result["critical"][kind] = {
            **metric([(item["correct"], item["total"]) for item in scores]),
            "unexpected": sum(item["unexpected"] for item in scores),
        }
    result["tables"] = {name: metric([page["tables"][name] for page in pages])
                        for name in ("cell", "row_structure", "column_structure")}
    errors = [error for page in pages for error in page["critical_errors"]]
    result["critical_error_count"] = len(errors)
    result["silent_errors"] = sum(error["silent"] for error in errors)
    result["silent_by_kind"] = {
        kind: sum(error["silent"] for error in errors if error["kind"] == kind)
        for kind in KINDS
    }
    return result
