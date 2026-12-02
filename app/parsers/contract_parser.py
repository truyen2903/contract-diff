"""Phân đoạn hợp đồng tiếng Việt thành cây PREAMBLE / ARTICLE / CLAUSE / PARAGRAPH / SIGNATURE.

Máy trạng thái duyệt các dòng không trắng, không bị mask. Mỗi dòng thuộc đúng một node;
khi không chắc một dòng là đầu mục, giữ nó trong node đang mở và gắn cảnh báo.
Quy tắc: docs/implementation/reviews/phase-b1/round3-consensus.md.
"""

import re
from statistics import median

from app.engines.similarity import body_start
from app.extractors.layout_cleaner import (EDGE_ZONE_RATIO, QUALITY_WARNINGS, REVIEW_PAGE_WARNINGS, clean_layout,
                                           recognition_text)


# Số hiệu dài hơn mức này không phải đầu mục (và không bao giờ được đổi sang int).
MAX_NUMBER_DIGITS = 6
INDENT_TOLERANCE = 4.0
MAX_PARSE_TABLE_CELLS = 4_000
MAX_PARAGRAPH_BOUNDARIES = 256

ARTICLE = re.compile(r"^(?P<word>Điều|ĐIỀU)[ \t]+(?P<number>[0-9]+[a-zA-Z]?|[IVXLCDM]+)(?!\w|\.[0-9])(?P<rest>.*)$")
EXPLICIT_CLAUSE = re.compile(r"^(?P<word>Khoản|KHOẢN)[ \t]+(?P<number>[0-9]+)(?!\w|\.[0-9])(?P<rest>.*)$")
SECTION = re.compile(
    r"^(?P<word>PHẦN|Phần|CHƯƠNG|Chương|PHỤ LỤC|Phụ lục)[ \t]+(?P<number>[0-9]+|[IVXLCDM]+)(?!\w|\.[0-9])(?P<rest>.*)$"
)
SIMPLE_CLAUSE = re.compile(r"^(?P<number>[0-9]+)(?P<delim>[.)])(?P<sep>[ \t]*)(?P<body>\S.*)$")
DOTTED_CLAUSE = re.compile(r"^(?P<prefix>[0-9]+)\.(?P<number>[0-9]+)(?![0-9]|\.[0-9])(?P<delim>\.?)(?P<sep>[ \t]*)(?P<body>\S.*)$")
POINT = re.compile(r"^(?:[a-zđ][.)]|[0-9]+(?:\.[0-9]+){2,}\.?)[ \t]")
SIGNATURE = re.compile(r"^ĐẠI DIỆN\b")
ROMAN = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
# Possessive quantifiers eliminate ReDoS backtracking on adversarial whitespace runs (M4 §1.1).
DELIMITED_REST = re.compile(r"^[ \t]*+[.:\-–—][ \t]*+(?P<title>.*)$")
CURRENCY_START = re.compile(r"^(?:USD|VND|VNĐ|VNÐ|EUR|JPY|GBP|AUD|SGD|CNY|RMB)\b|^%")
NO_SPACE_CURRENCY_START = re.compile(r"^(?:USD|VND|VNĐ|VNÐ|EUR|JPY|GBP|AUD|SGD|CNY|RMB|Đồng|đồng)(?![\w])|^%")
NO_SPACE_FILE_EXT = re.compile(r"^(?:PDF|DOC|DOCX|XLS|XLSX|JPG|PNG|TXT|XML|CSV|ZIP)(?:$|[\s.,;:!?)\]}'\"/-])")
DANGLING_WORD = re.compile(r"\b(?:khoản|điều|mục|phần|chương|điểm|tại|theo|của|và|hoặc)$", re.IGNORECASE)
ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
OPENING_MARKS = "([\"'“‘«"
CLOSING_MARKS = ")]\"'”’»"
TERMINAL_MARKS = (".", ";", ":", "!", "?", "…")

_VI_ABBREVIATIONS = frozenset({
    "tp.", "q.", "p.", "tnhh.", "cp.", "v.v.", "stt.", "số.",
    "mr.", "ms.", "mrs.", "dr.", "qđ.", "nđ.", "tt.", "blds.",
})
_INLINE_HEADING_DELIMS = (": ", " — ", " – ", ". ")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_MD_TABLE_SEP = re.compile(r"^[\s|:-]+$")
_SIG_GRID_CUES = re.compile(
    r"(?:đại\s+diện\s+bên|\bbên\s+[ab]\b|ký,\s*ghi\s+rõ\s+họ\s+tên|tổng\s+giám\s+đốc|\bgiám\s+đốc\b)",
    re.I,
)
_TABLE_HEADER_LEXEMES = frozenset({
    "stt", "mã", "tên", "hạng mục", "mô tả", "đơn vị", "đvt", "số lượng", "sl",
    "đơn giá", "thành tiền", "giá trị", "ghi chú", "thời gian", "tiến độ",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount", "total", "notes",
})


def is_all_caps(text):
    return any(char.isalpha() for char in text) and not any(char.islower() for char in text)


def roman_value(numeral):
    total = 0
    for char, following in zip(numeral, numeral[1:] + " "):
        value = ROMAN_VALUES[char]
        total += -value if following != " " and ROMAN_VALUES[following] > value else value
    return total


def number_value(number):
    digits = re.match(r"[0-9]+", number)
    return int(digits.group()) if digits else roman_value(number)


def _is_abbrev_or_decimal_before_dot(tail: str, dot_pos: int) -> bool:
    if dot_pos > 0 and tail[dot_pos - 1].isdigit():
        return True
    if dot_pos >= 1 and tail[dot_pos - 1:dot_pos + 3].lower() == "v.v.":
        return True
    if dot_pos >= 3 and tail[dot_pos - 3:dot_pos + 1].lower() == "v.v.":
        return True
    start = dot_pos
    while start > 0 and tail[start - 1].isalpha():
        start -= 1
    return start < dot_pos and tail[start:dot_pos + 1].lower() in _VI_ABBREVIATIONS


def _split_article_inline_tail(tail: str) -> tuple[str | None, bool]:
    """Strictly ordered 4-rule inline article heading precedence (M4 §1.2, M4-3, N-M4-1)."""
    # Rule 1: Empty tail
    if not tail:
        return None, False
    # Rule 2: Concise heading + explicit body delimiter, left-to-right, abbreviation-safe
    best_pos = None
    best_delim = None
    for delim in _INLINE_HEADING_DELIMS:
        search_from = 0
        while True:
            pos = tail.find(delim, search_from)
            if pos == -1:
                break
            head = tail[:pos].strip()
            body = tail[pos + len(delim):].strip()
            valid = (1 <= len(head) <= 80) and (len(body) >= 10)
            if valid and delim == ". " and _is_abbrev_or_decimal_before_dot(tail, pos):
                valid = False
            if valid and (best_pos is None or pos < best_pos):
                best_pos = pos
                best_delim = delim
                break
            search_from = pos + 1
    if best_pos is not None and best_delim is not None:
        return tail[:best_pos].strip(), True
    # Rule 3: Concise standalone title
    if len(tail) <= 120:
        return tail, False
    # Rule 4: Long inline prose body
    return None, True


def read_heading(pattern, text):
    """None nếu không phải đầu mục; {"uncertain": True} nếu giống đầu mục nhưng phần đuôi không đủ chắc."""
    match = pattern.match(text)
    if not match:
        return None
    number = match["number"]
    if number.isalpha() and not ROMAN.fullmatch(number):
        return None
    digits = re.match(r"[0-9]+", number)
    if digits and len(digits.group()) > MAX_NUMBER_DIGITS:
        return None
    rest = match["rest"]
    heading = {
        "label": f"{match['word']} {number}",
        "number": number,
        "strict": True,
        "title": None,
        "has_inline_body": False,
    }
    if not rest.strip():
        return heading
    delimited = DELIMITED_REST.match(rest)
    if delimited:
        tail = delimited["title"].strip()
        if pattern is ARTICLE:
            title, has_inline = _split_article_inline_tail(tail)
            heading["title"] = title
            heading["has_inline_body"] = has_inline
        else:
            heading["title"] = tail or None
        return heading
    tail = rest.strip()
    # Chỉ cách bằng khoảng trắng: nhận khi đuôi viết hoa toàn bộ (ĐIỀU 1 ĐỐI TƯỢNG HỢP ĐỒNG).
    if rest[0] in " \t" and is_all_caps(tail):
        heading["strict"] = False
        if pattern is ARTICLE:
            title, has_inline = _split_article_inline_tail(tail)
            heading["title"] = title
            heading["has_inline_body"] = has_inline
        else:
            heading["title"] = tail
        return heading
    return {"uncertain": True}


def is_heading(heading):
    return heading is not None and not heading.get("uncertain")


def is_strict_heading(heading):
    return is_heading(heading) and heading["strict"]


def numbered_clause(text):
    match = DOTTED_CLAUSE.match(text) or SIMPLE_CLAUSE.match(text)
    if not match:
        return None
    prefix = match.groupdict().get("prefix")
    if len(match["number"]) > MAX_NUMBER_DIGITS or (prefix and len(prefix) > MAX_NUMBER_DIGITS):
        return None
    sep = match["sep"]
    delim = match["delim"]
    raw_body = match["body"]
    if sep == "":
        # Strict P1-NOSPACE guards (M4 §1.1)
        if prefix is not None and delim not in (".", ")"):
            return None
        if not raw_body or not (raw_body[0].isalpha() and raw_body[0].isupper()):
            return None
        if NO_SPACE_CURRENCY_START.match(raw_body) or NO_SPACE_FILE_EXT.match(raw_body):
            return None
    else:
        body = raw_body.lstrip(OPENING_MARKS)
        if not body or not body[0].isupper() or CURRENCY_START.match(body):
            return None
    return {
        "label": f"{prefix}.{match['number']}" if prefix else match["number"],
        "prefix": int(prefix) if prefix else None,
        "number": int(match["number"]),
    }


def has_boundary(previous):
    # Ranh giới trước một Khoản đánh số: sau đầu mục, sau câu đã kết thúc, hoặc trong danh sách ngắn.
    if previous["kind"] in ("ARTICLE", "TITLE", "SECTION"):
        return True
    text = previous["text"].rstrip().rstrip(CLOSING_MARKS)
    if text.endswith(TERMINAL_MARKS):
        return True
    return previous["kind"] == "CLAUSE" and not DANGLING_WORD.search(text)


def ends_article_scope(text):
    return is_heading(read_heading(ARTICLE, text)) or is_heading(read_heading(SECTION, text)) or SIGNATURE.match(text)


def count_prefixes(content, position, heading):
    # Đếm tiền tố d1 của các Khoản d1.d2 qua đủ cổng nhận Khoản, trong phạm vi Điều hiện tại.
    # Đi lại các dòng với cùng cách phân loại TITLE/CLAUSE như build_nodes để ranh giới khớp nhau.
    counts = {}
    previous = {"kind": "ARTICLE", "text": recognition_text(content[position]["text"]), "line": content[position]}
    expecting_title = heading["title"] is None and not heading.get("has_inline_body", False)
    for index in range(position + 1, len(content)):
        line = content[index]
        text = recognition_text(line["text"])
        if not text:
            # Dòng chỉ có ký tự vô hình: không cắt quan hệ liền kề giữa đầu mục và tiêu đề.
            previous["line"] = line
            continue
        if ends_article_scope(text):
            break
        if expecting_title:
            expecting_title = False
            if is_title_line(text, previous["line"], line):
                previous = {"kind": "TITLE", "text": text, "line": line}
                continue
        kind = "TEXT"
        if not POINT.match(text):
            candidate = numbered_clause(text)
            if is_heading(read_heading(EXPLICIT_CLAUSE, text)):
                kind = "CLAUSE"
            elif candidate and has_boundary(previous):
                kind = "CLAUSE"
                if candidate["prefix"] is not None:
                    counts[candidate["prefix"]] = counts.get(candidate["prefix"], 0) + 1
        previous = {"kind": kind, "text": text, "line": line}
    return counts


def numbering_warnings(previous_number, number):
    if previous_number is None:
        return [] if number == 1 else ["NON_CONSECUTIVE_CLAUSE_NUMBER"]
    if number == previous_number:
        return ["DUPLICATE_CLAUSE_NUMBER"]
    if number != previous_number + 1:
        return ["NON_CONSECUTIVE_CLAUSE_NUMBER"]
    return []


def is_title_line(text, previous_line, line):
    adjacent = previous_line["page_number"] == line["page_number"] and previous_line["line_index"] + 1 == line["line_index"]
    return (
        adjacent
        and is_all_caps(text)
        and len(text) <= 120
        and read_heading(ARTICLE, text) is None
        and read_heading(SECTION, text) is None
        and read_heading(EXPLICIT_CLAUSE, text) is None
        and numbered_clause(text) is None
        and not POINT.match(text)
        and not SIGNATURE.match(text)
    )


def match_clause(text, article, previous, owner):
    """Trả (nhãn, số, cảnh báo của Khoản mới) nếu dòng mở Khoản; nếu không, gắn cảnh báo cho owner và trả None."""
    if POINT.match(text):
        return None
    explicit = read_heading(EXPLICIT_CLAUSE, text)
    if is_heading(explicit):
        return explicit["label"], int(explicit["number"]), []
    candidate = numbered_clause(text)
    if candidate is None:
        return None
    stale_prefix = candidate["prefix"] is not None and candidate["prefix"] != article["_number"]
    if stale_prefix and article["_prefix_counts"].get(candidate["prefix"], 0) < 2:
        add_warning(owner, "NUMBERING_PARENT_MISMATCH")
        return None
    if not has_boundary(previous):
        add_warning(owner, "AMBIGUOUS_CLAUSE_CANDIDATE")
        return None
    return candidate["label"], candidate["number"], ["NUMBERING_PARENT_MISMATCH"] if stale_prefix else []


def new_node(nodes, node_type, parent=None, number_label=None, title=None, section_context=None):
    node = {
        "node_id": f"n{len(nodes) + 1:04d}",
        "node_type": node_type,
        "parent_id": parent["node_id"] if parent else None,
        "children": [],
        "section_context": section_context,
        "number_label": number_label,
        "title": title,
        "warnings": [],
        "_lines": [],
    }
    if parent:
        parent["children"].append(node["node_id"])
    nodes.append(node)
    return node


def add_warning(node, warning):
    if warning not in node["warnings"]:
        node["warnings"].append(warning)


def check_indent(article, clause, line):
    # Khoản lệch lề so với Khoản đầu tiên có tọa độ của cùng Điều trên cùng trang: chỉ cảnh báo.
    bbox = line["bbox"]
    if bbox is None:
        return
    anchors = article.setdefault("_indent", {})
    anchor = anchors.setdefault(line["page_number"], bbox["x0"])
    if abs(bbox["x0"] - anchor) > INDENT_TOLERANCE:
        add_warning(clause, "CLAUSE_INDENT_MISMATCH")


def build_nodes(content):
    nodes = []
    article = clause_number = owner = expecting_title = previous = None
    section_context = None
    in_signature = after_signature = seen_article = False

    for position, line in enumerate(content):
        text = recognition_text(line["text"])
        if not text:
            # Dòng chỉ có ký tự vô hình (BOM, khoảng trắng không ngắt): giữ trong node đang mở,
            # không đổi ranh giới, và không cắt quan hệ liền kề giữa đầu mục và tiêu đề.
            if owner is None:
                owner = new_node(nodes, "PREAMBLE")
            owner["_lines"].append(line)
            if previous:
                previous["line"] = line
            continue
        article_heading = read_heading(ARTICLE, text)
        section_heading = read_heading(SECTION, text)

        if expecting_title:
            expecting_title = False
            if is_title_line(text, previous["line"], line):
                article["title"] = text
                article["_lines"].append(line)
                previous = {"kind": "TITLE", "text": text, "line": line}
                continue
            add_warning(article, "ARTICLE_TITLE_UNRESOLVED")

        # Sau khối ký chỉ đầu mục dạng chặt mới mở lại cấu trúc.
        opens_article = is_strict_heading(article_heading) if after_signature else is_heading(article_heading)
        opens_section = is_strict_heading(section_heading) if after_signature else is_heading(section_heading)

        if opens_article:
            article = owner = new_node(
                nodes, "ARTICLE", number_label=article_heading["label"],
                title=article_heading["title"], section_context=section_context,
            )
            if after_signature:
                add_warning(article, "STRUCTURE_AFTER_SIGNATURE")
            article["_number"] = number_value(article_heading["number"])
            article["_prefix_counts"] = count_prefixes(content, position, article_heading)
            article["_lines"].append(line)
            clause_number = None
            in_signature = after_signature = False
            seen_article = True
            expecting_title = article_heading["title"] is None and not article_heading.get("has_inline_body", False)
            previous = {"kind": "ARTICLE", "text": text, "line": line}
            continue

        if opens_section:
            section_context = text
            owner = new_node(nodes, "PARAGRAPH", title=text, section_context=section_context)
            if after_signature:
                add_warning(owner, "STRUCTURE_AFTER_SIGNATURE")
            owner["_lines"].append(line)
            article = None
            in_signature = False
            previous = {"kind": "SECTION", "text": text, "line": line}
            continue

        if seen_article and not in_signature and SIGNATURE.match(text):
            owner = new_node(nodes, "SIGNATURE")
            owner["_lines"].append(line)
            article = None
            in_signature = after_signature = True
            previous = {"kind": "TEXT", "text": text, "line": line}
            continue

        kind = "TEXT"
        if article is not None:
            clause = match_clause(text, article, previous, owner)
            if clause:
                label, number, warnings = clause
                owner = new_node(nodes, "CLAUSE", parent=article, number_label=label, section_context=section_context)
                for warning in warnings + numbering_warnings(clause_number, number):
                    add_warning(owner, warning)
                check_indent(article, owner, line)
                clause_number = number
                kind = "CLAUSE"

        if owner is None:
            owner = new_node(nodes, "PREAMBLE")
        if kind == "TEXT" and (article_heading or section_heading or read_heading(EXPLICIT_CLAUSE, text)):
            add_warning(owner, "UNCERTAIN_HEADING")
        owner["_lines"].append(line)
        previous = {"kind": kind, "text": text, "line": line}

    if expecting_title:
        add_warning(article, "ARTICLE_TITLE_UNRESOLVED")
    return nodes


def line_runs(lines):
    # Các dải dòng liên tiếp trên cùng một trang.
    runs = []
    for line in lines:
        last = runs[-1][-1] if runs else None
        if last and last["page_number"] == line["page_number"] and last["line_index"] + 1 == line["line_index"]:
            runs[-1].append(line)
        else:
            runs.append([line])
    return runs


def union_box(lines):
    boxes = [line["bbox"] for line in lines]
    if any(box is None for box in boxes):
        return None
    return {
        "page": boxes[0]["page"],
        "x0": min(box["x0"] for box in boxes),
        "top": min(box["top"] for box in boxes),
        "x1": max(box["x1"] for box in boxes),
        "bottom": max(box["bottom"] for box in boxes),
    }


def _compute_label_span(own_text: str, number_label: str | None, body_offset: int) -> dict | None:
    if not number_label or body_offset <= 0:
        return None
    start = 0
    end = body_offset
    while start < end and (own_text[start].isspace() or own_text[start] == "\ufeff"):
        start += 1
    while end > start and (own_text[end - 1].isspace() or own_text[end - 1] == "\ufeff"):
        end -= 1
    return {"start": start, "end": end} if start < end else None


def _compute_heading_span(own_text: str, title: str | None, body_offset: int) -> dict | None:
    """Locate exact heading_span in own_text so recognition_text(slice).strip() == title (NBSP/BOM-safe)."""
    if not title:
        return None
    target = recognition_text(title)
    if not target:
        return None
    for search_start in (body_offset, 0) if body_offset > 0 else (0,):
        indices: list[int] = []
        chars: list[str] = []
        for idx in range(search_start, len(own_text)):
            ch = own_text[idx]
            if ch == "\ufeff":
                continue
            indices.append(idx)
            chars.append(" " if ch == "\u00a0" else ch)
        visible = "".join(chars)
        pos = visible.find(target)
        if pos != -1:
            s = indices[pos]
            e = indices[pos + len(target) - 1] + 1
            if 0 <= s < e <= len(own_text) and recognition_text(own_text[s:e]).strip() == title:
                return {"start": s, "end": e}
    return None


def _compute_paragraph_boundaries(
    node_lines: list[dict],
    line_starts: list[int],
    own_text_len: int,
    body_offset: int,
    page_median_heights: dict[int, float],
) -> list[int]:
    """Derive pre-filter line_index-gap & PDF vertical-gap paragraph boundaries (M4 §2.2, N-M4-2)."""
    boundaries: list[int] = []
    for idx in range(1, len(node_lines)):
        if len(boundaries) >= MAX_PARAGRAPH_BOUNDARIES:
            break
        prev_line = node_lines[idx - 1]
        cur_line = node_lines[idx]
        cur_start = line_starts[idx]
        if cur_start < body_offset or cur_start >= own_text_len:
            continue
        if cur_line["page_number"] != prev_line["page_number"]:
            continue
        blank_gap = cur_line["line_index"] > prev_line["line_index"] + 1
        pdf_gap = False
        prev_box = prev_line.get("bbox")
        cur_box = cur_line.get("bbox")
        if prev_box is not None and cur_box is not None:
            med_h = page_median_heights.get(cur_line["page_number"], 0.0)
            if med_h > 0.0 and (cur_box["top"] - prev_box["bottom"]) > 1.5 * med_h:
                pdf_gap = True
        if blank_gap or pdf_gap:
            boundaries.append(cur_start)
    return boundaries


def _trim_cell_span(own_text: str, raw_start: int, raw_end: int) -> dict:
    s, e = raw_start, raw_end
    while s < e and own_text[s].isspace():
        s += 1
    while e > s and own_text[e - 1].isspace():
        e -= 1
    if s == e:
        mid = raw_start
        return {"start": mid, "end": mid}
    return {"start": s, "end": e}


def _parse_pipe_row_cells(line_text: str, line_start: int, own_text: str) -> list[dict] | None:
    pipes = [m.start() for m in _UNESCAPED_PIPE.finditer(line_text)]
    if not pipes:
        return None
    stripped = line_text.strip()
    lead_idx = line_text.find(stripped[0]) if stripped else 0
    trail_idx = line_text.rfind(stripped[-1]) if stripped else len(line_text) - 1
    # Strip optional outer leading/trailing border pipes.
    start_bound = 0
    end_bound = len(line_text)
    inner_pipes = list(pipes)
    if inner_pipes and inner_pipes[0] == lead_idx:
        start_bound = inner_pipes.pop(0) + 1
    if inner_pipes and inner_pipes[-1] == trail_idx:
        end_bound = inner_pipes.pop()
    if not inner_pipes:
        return None
    bounds = [start_bound, *inner_pipes, end_bound]
    cells = []
    for col_idx in range(len(bounds) - 1):
        c_start = bounds[col_idx] + (1 if col_idx > 0 else 0)
        c_end = bounds[col_idx + 1]
        cells.append({"col_index": col_idx, "span": _trim_cell_span(own_text, line_start + c_start, line_start + c_end)})
    return cells if len(cells) >= 2 else None


def _parse_tab_row_cells(line_text: str, line_start: int, own_text: str) -> list[dict] | None:
    if "\t" not in line_text:
        return None
    tabs = [i for i, ch in enumerate(line_text) if ch == "\t"]
    bounds = [0, *tabs, len(line_text)]
    cells = []
    for col_idx in range(len(bounds) - 1):
        c_start = bounds[col_idx] + (1 if col_idx > 0 else 0)
        c_end = bounds[col_idx + 1]
        cells.append({"col_index": col_idx, "span": _trim_cell_span(own_text, line_start + c_start, line_start + c_end)})
    return cells if len(cells) >= 2 else None


def _has_vi_diacritics(text: str) -> bool:
    return any(ord(ch) > 127 and ch.isalpha() for ch in text)


def _is_refused_two_col_grid(rows: list[dict], own_text: str) -> bool:
    """Explicit 2-column signature block & bilingual parallel-prose refusal rules (M4 §3.2)."""
    if not rows or len(rows[0]["cells"]) != 2:
        return False
    row0_texts = [own_text[c["span"]["start"]:c["span"]["end"]].strip() for c in rows[0]["cells"]]
    has_header_cue = any(t.lower() in _TABLE_HEADER_LEXEMES for t in row0_texts)
    # Rule A: 2-column signature block refusal
    if not has_header_cue:
        for r in rows:
            for c in r["cells"]:
                cell_text = own_text[c["span"]["start"]:c["span"]["end"]]
                if _SIG_GRID_CUES.search(cell_text):
                    return True
    # Rule B: Bilingual parallel-prose refusal
    if max(len(t) for t in row0_texts) > 40:
        all_lens = [
            c["span"]["end"] - c["span"]["start"]
            for r in rows
            for c in r["cells"]
        ]
        if all_lens and median(all_lens) > 60:
            col0_vi = sum(1 for r in rows if _has_vi_diacritics(own_text[r["cells"][0]["span"]["start"]:r["cells"][0]["span"]["end"]]))
            col1_vi = sum(1 for r in rows if _has_vi_diacritics(own_text[r["cells"][1]["span"]["start"]:r["cells"][1]["span"]["end"]]))
            col0_ascii = sum(1 for r in rows if own_text[r["cells"][0]["span"]["start"]:r["cells"][0]["span"]["end"]].isascii())
            col1_ascii = sum(1 for r in rows if own_text[r["cells"][1]["span"]["start"]:r["cells"][1]["span"]["end"]].isascii())
            if (col0_vi > 0 and col1_vi == 0 and col1_ascii == len(rows)) or (
                col1_vi > 0 and col0_vi == 0 and col0_ascii == len(rows)
            ):
                return True
    return False


def _word_tuple(item) -> tuple[str, float, float]:
    if isinstance(item, dict):
        return item["text"], float(item["x0"]), float(item["x1"])
    return item[0], float(item[1]), float(item[2])


def _detect_pdf_geometry_runs(
    node_lines: list[dict],
    line_starts: list[int],
    own_text: str,
    claimed: set[int],
) -> list[tuple[list[int], dict]]:
    """Detect column-aligned PDF_GEOMETRY grids from per-line word x-coordinates (N4-4, M4 §3.1)."""
    # Compute median positive word gap across candidate lines on this node.
    gaps: list[float] = []
    norm_words: dict[int, list[tuple[str, float, float]]] = {}
    for idx, line in enumerate(node_lines):
        if idx in claimed:
            continue
        raw_words = line.get("_words") or []
        if len(raw_words) < 2:
            continue
        words = [_word_tuple(w) for w in raw_words]
        norm_words[idx] = words
        for a, b in zip(words, words[1:]):
            g = b[1] - a[2]
            if g > 0.2:
                gaps.append(g)
    if not gaps:
        return []
    # Use lower quartile / median of small inter-word spaces to separate spaces from column gaps.
    sorted_gaps = sorted(gaps)
    med_space = sorted_gaps[len(sorted_gaps) // 4] if len(sorted_gaps) >= 4 else median(sorted_gaps)
    col_gap_threshold = max(2.0 * med_space, 8.0)

    clusters_by_line: dict[int, list[tuple[float, float, str]]] = {}
    for idx, words in norm_words.items():
        clusters: list[list[tuple[str, float, float]]] = [[words[0]]]
        for w in words[1:]:
            if w[1] - clusters[-1][-1][2] >= col_gap_threshold:
                clusters.append([w])
            else:
                clusters[-1].append(w)
        if len(clusters) >= 2:
            clusters_by_line[idx] = [
                (cl[0][1], cl[-1][2], " ".join(w[0] for w in cl))
                for cl in clusters
            ]

    found: list[tuple[list[int], dict]] = []
    idx = 0
    n = len(node_lines)
    while idx < n:
        if idx not in clusters_by_line:
            idx += 1
            continue
        col_count = len(clusters_by_line[idx])
        run_idxs = [idx]
        j = idx + 1
        while (
            j < n
            and j in clusters_by_line
            and len(clusters_by_line[j]) == col_count
            and node_lines[j]["page_number"] == node_lines[idx]["page_number"]
            and node_lines[j]["line_index"] == node_lines[j - 1]["line_index"] + 1
        ):
            run_idxs.append(j)
            j += 1
        idx = j
        if len(run_idxs) < 2:
            continue
        # Verify column horizontal alignment within +/- 6.0 pt (either left x0 or right x1 aligned).
        aligned = True
        for c in range(col_count):
            x0s = [clusters_by_line[r][c][0] for r in run_idxs]
            x1s = [clusters_by_line[r][c][1] for r in run_idxs]
            if (max(x0s) - min(x0s) > 6.0) and (max(x1s) - min(x1s) > 6.0):
                aligned = False
                break
        if not aligned:
            continue
        # Map cluster texts sequentially to exact spans inside each line.
        rows = []
        mapping_ok = True
        for row_idx, r in enumerate(run_idxs):
            l_text = node_lines[r]["text"]
            l_start = line_starts[r]
            cursor = 0
            cells = []
            for c_idx, (_, _, c_text) in enumerate(clusters_by_line[r]):
                tokens = c_text.split()
                first_pos = l_text.find(tokens[0], cursor) if tokens else -1
                if first_pos == -1:
                    mapping_ok = False
                    break
                cur = first_pos + len(tokens[0])
                for tok in tokens[1:]:
                    nxt = l_text.find(tok, cur)
                    if nxt == -1:
                        mapping_ok = False
                        break
                    cur = nxt + len(tok)
                if not mapping_ok:
                    break
                cells.append({"col_index": c_idx, "span": {"start": l_start + first_pos, "end": l_start + cur}})
                cursor = cur
            if not mapping_ok:
                break
            rows.append({
                "row_index": row_idx,
                "span": {"start": l_start, "end": l_start + len(l_text)},
                "cells": cells,
            })
        if mapping_ok and len(rows) >= 2:
            grid = {
                "delimiter": "PDF_GEOMETRY",
                "span": {"start": rows[0]["span"]["start"], "end": rows[-1]["span"]["end"]},
                "col_count": col_count,
                "rows": rows,
            }
            found.append((run_idxs, grid))
    return found


def _detect_table_grids(
    node: dict,
    node_lines: list[dict],
    line_starts: list[int],
    own_text: str,
    source_type: str,
    cell_budget: dict,
) -> tuple[list[dict], list[str]]:
    """Conservative PIPE / TAB / PDF_GEOMETRY grid detection with MAX_PARSE_TABLE_CELLS cap (M4 §3)."""
    if node["node_type"] not in ("TABLE", "ARTICLE", "CLAUSE") or len(node_lines) < 2:
        return [], []
    claimed: set[int] = set()
    candidates: list[dict] = []

    # Pass 1: PIPE tables (skipping Markdown separator lines inside a pipe run)
    i = 0
    n = len(node_lines)
    while i < n:
        if i in claimed or not _UNESCAPED_PIPE.search(node_lines[i]["text"]):
            i += 1
            continue
        run_start = i
        j = i
        while j < n and j not in claimed and _UNESCAPED_PIPE.search(node_lines[j]["text"]):
            j += 1
        i = j
        data_rows = []
        run_indices = list(range(run_start, j))
        col_counts = set()
        valid_run = True
        for r_idx in run_indices:
            l_text = node_lines[r_idx]["text"]
            if _MD_TABLE_SEP.match(l_text) and "-" in l_text:
                continue
            cells = _parse_pipe_row_cells(l_text, line_starts[r_idx], own_text)
            if cells is None:
                valid_run = False
                break
            col_counts.add(len(cells))
            data_rows.append((r_idx, cells))
        if valid_run and len(data_rows) >= 2 and len(col_counts) == 1:
            col_count = next(iter(col_counts))
            rows = [
                {
                    "row_index": out_idx,
                    "span": {"start": line_starts[r_idx], "end": line_starts[r_idx] + len(node_lines[r_idx]["text"])},
                    "cells": cells,
                }
                for out_idx, (r_idx, cells) in enumerate(data_rows)
            ]
            if not _is_refused_two_col_grid(rows, own_text):
                claimed.update(run_indices)
                candidates.append({
                    "delimiter": "PIPE",
                    "span": {"start": rows[0]["span"]["start"], "end": rows[-1]["span"]["end"]},
                    "col_count": col_count,
                    "rows": rows,
                })

    # Pass 2: TAB tables (unclaimed lines only)
    i = 0
    while i < n:
        if i in claimed or "\t" not in node_lines[i]["text"]:
            i += 1
            continue
        run_start = i
        j = i
        while j < n and j not in claimed and "\t" in node_lines[j]["text"]:
            j += 1
        i = j
        run_indices = list(range(run_start, j))
        data_rows = []
        col_counts = set()
        valid_run = True
        for r_idx in run_indices:
            cells = _parse_tab_row_cells(node_lines[r_idx]["text"], line_starts[r_idx], own_text)
            if cells is None:
                valid_run = False
                break
            col_counts.add(len(cells))
            data_rows.append((r_idx, cells))
        if valid_run and len(data_rows) >= 2 and len(col_counts) == 1:
            col_count = next(iter(col_counts))
            rows = [
                {
                    "row_index": out_idx,
                    "span": {"start": line_starts[r_idx], "end": line_starts[r_idx] + len(node_lines[r_idx]["text"])},
                    "cells": cells,
                }
                for out_idx, (r_idx, cells) in enumerate(data_rows)
            ]
            if not _is_refused_two_col_grid(rows, own_text):
                claimed.update(run_indices)
                candidates.append({
                    "delimiter": "TAB",
                    "span": {"start": rows[0]["span"]["start"], "end": rows[-1]["span"]["end"]},
                    "col_count": col_count,
                    "rows": rows,
                })

    # Pass 3: PDF_GEOMETRY tables (unclaimed lines only on PDF_DIGITAL)
    if source_type == "PDF_DIGITAL":
        for run_idxs, grid in _detect_pdf_geometry_runs(node_lines, line_starts, own_text, claimed):
            if not _is_refused_two_col_grid(grid["rows"], own_text):
                claimed.update(run_idxs)
                candidates.append(grid)

    candidates.sort(key=lambda g: g["span"]["start"])
    accepted: list[dict] = []
    extra_warnings: list[str] = []
    prev_end = 0
    for grid in candidates:
        if grid["span"]["start"] < prev_end:
            continue
        grid_cells = len(grid["rows"]) * grid["col_count"]
        if cell_budget["used"] + grid_cells > MAX_PARSE_TABLE_CELLS:
            for w in ("TABLE_GRID_TOO_LARGE", "TABLE_REQUIRES_MANUAL_REVIEW"):
                if w not in extra_warnings:
                    extra_warnings.append(w)
            continue
        cell_budget["used"] += grid_cells
        accepted.append(grid)
        prev_end = grid["span"]["end"]
    return accepted, extra_warnings


def finalize_node(node, nodes_by_id, source_type, page_warnings, page_median_heights=None, cell_budget=None):
    spans = []
    for run in line_runs(node["_lines"]):
        spans.append({
            "page_number": run[0]["page_number"],
            "raw_char_start": run[0]["raw_start"],
            "raw_char_end": run[-1]["raw_end"],
            "clean_char_start": run[0]["clean_start"],
            "clean_char_end": run[-1]["clean_end"],
            "bbox": union_box(run),
            "source_type": source_type,
        })
    # Cây chỉ sâu hai cấp (ARTICLE > CLAUSE), nên cây con là node và các con trực tiếp.
    subtree = [node] + [nodes_by_id[child] for child in node["children"]]
    subtree_lines = [line for member in subtree for line in member["_lines"]]
    page_numbers = sorted({line["page_number"] for line in subtree_lines})
    bboxes = []
    for page_number in page_numbers:
        box = union_box([line for line in subtree_lines if line["page_number"] == page_number])
        if box:
            bboxes.append(box)
    own_lines = node["_lines"]
    own_text = "\n".join(line["text"] for line in own_lines)
    line_starts: list[int] = []
    cursor = 0
    for line in own_lines:
        line_starts.append(cursor)
        cursor += len(line["text"]) + 1

    body_offset, _ = body_start(own_text, node["number_label"])
    label_span = _compute_label_span(own_text, node["number_label"], body_offset)
    heading_span = _compute_heading_span(own_text, node["title"], body_offset)
    body_span = {"start": body_offset, "end": len(own_text)} if body_offset < len(own_text) else None

    layout_bbox = None
    if source_type == "PDF_DIGITAL" and own_lines:
        primary_page = own_lines[0]["page_number"]
        if "LINE_GEOMETRY_UNAVAILABLE" not in page_warnings.get(primary_page, []):
            layout_bbox = union_box([line for line in own_lines if line["page_number"] == primary_page])

    paragraph_boundaries = _compute_paragraph_boundaries(
        own_lines, line_starts, len(own_text), body_offset, page_median_heights or {},
    )
    table_grids, grid_warnings = _detect_table_grids(
        node, own_lines, line_starts, own_text, source_type,
        cell_budget if cell_budget is not None else {"used": 0},
    )

    warnings = list(node["warnings"])
    for w in grid_warnings:
        if w not in warnings:
            warnings.append(w)
    for page_number in page_numbers:
        for warning in page_warnings.get(page_number, []):
            if warning in QUALITY_WARNINGS and warning not in warnings:
                warnings.append(warning)
    return {
        "node_id": node["node_id"],
        "node_type": node["node_type"],
        "parent_id": node["parent_id"],
        "children": node["children"],
        "section_context": node["section_context"],
        "number_label": node["number_label"],
        "title": node["title"],
        "own_text": own_text,
        "subtree_text": "\n".join(line["text"] for line in subtree_lines),
        "page_numbers": page_numbers,
        "bboxes": bboxes,
        "source_spans": spans,
        "warnings": warnings,
        "label_span": label_span,
        "heading_span": heading_span,
        "body_span": body_span,
        "layout_bbox": layout_bbox,
        "paragraph_boundaries": paragraph_boundaries,
        "table_grids": table_grids,
    }


def parse_contract(layout) -> dict:
    content = [line for line in layout["lines"] if not line["masked"] and line["text"].strip()]
    warnings = []
    if any(is_heading(read_heading(ARTICLE, recognition_text(line["text"]))) for line in content):
        nodes = build_nodes(content)
    else:
        nodes = []
        if content:
            paragraph = new_node(nodes, "PARAGRAPH")
            paragraph["_lines"] = content
            warnings.append("NO_STRUCTURE_DETECTED")
        elif any(line["masked"] for line in layout["lines"]):
            warnings.append("ALL_CONTENT_MASKED")

    page_heights: dict[int, list[float]] = {}
    for line in layout["lines"]:
        box = line.get("bbox")
        if box is not None:
            h = float(box["bottom"]) - float(box["top"])
            if h > 0.0:
                page_heights.setdefault(line["page_number"], []).append(h)
    page_median_heights = {p: median(hs) for p, hs in page_heights.items() if hs}

    page_warnings = {page["page_number"]: page["warnings"] for page in layout["page_warnings"]}
    nodes_by_id = {node["node_id"]: node for node in nodes}
    cell_budget = {"used": 0}
    result_nodes = [
        finalize_node(node, nodes_by_id, layout["source_type"], page_warnings, page_median_heights, cell_budget)
        for node in nodes
    ]
    # Strip internal _words geometry helper before returning DocumentStructure.
    clean_lines = [
        {k: v for k, v in line.items() if k != "_words"} if "_words" in line else line
        for line in layout["lines"]
    ]
    needs_review = bool(warnings) or any(node["warnings"] for node in result_nodes) or any(
        warning in REVIEW_PAGE_WARNINGS for page in layout["page_warnings"] for warning in page["warnings"]
    )
    return {**layout, "lines": clean_lines, "nodes": result_nodes, "warnings": warnings, "needs_review": needs_review}


def parse_contract_pages(pages, source_type, enable_layout_cleaning=True, edge_zone_ratio=EDGE_ZONE_RATIO) -> dict:
    return parse_contract(clean_layout(pages, source_type, enable_layout_cleaning, edge_zone_ratio))


def parse_contract_text(text) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")
