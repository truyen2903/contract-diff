"""Phân đoạn hợp đồng tiếng Việt thành cây PREAMBLE / ARTICLE / CLAUSE / PARAGRAPH / SIGNATURE.

Máy trạng thái duyệt các dòng không trắng, không bị mask. Mỗi dòng thuộc đúng một node;
khi không chắc một dòng là đầu mục, giữ nó trong node đang mở và gắn cảnh báo.
Quy tắc: docs/implementation/reviews/phase-b1/round3-consensus.md.
"""

from bisect import bisect_left, bisect_right
import re
from statistics import median

from app.core import config
# Preserve the parser's existing import surface. Parsing reads the live configuration.
# NOTE: read-only alias kept for importers; the parser reads config.MAX_PARSE_TABLE_CELLS live, so patch app.core.config.
from app.core.config import MAX_PARSE_TABLE_CELLS as MAX_PARSE_TABLE_CELLS
from app.engines.similarity import body_start
from app.extractors.layout_cleaner import (EDGE_ZONE_RATIO, QUALITY_WARNINGS, REVIEW_PAGE_WARNINGS, clean_layout,
                                           recognition_text)


# Số hiệu dài hơn mức này không phải đầu mục (và không bao giờ được đổi sang int).
MAX_NUMBER_DIGITS = 6
INDENT_TOLERANCE = 4.0
MAX_PARAGRAPH_BOUNDARIES = 256
TABLE_PARSE_BUDGET_WARNING = "TABLE_PARSE_BUDGET_EXCEEDED"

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
HEADING_DANGLING_WORD = re.compile(
    r"\b(?:xem|trừ|trong|phù hợp|tại các|theo các)\s*$", re.IGNORECASE,
)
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
_SIGNATURE_PARTY_RE = re.compile(r"bên\s+(?:bán|mua|giao|nhận|cho\s+thuê|thuê)", re.I)
_FOOTER_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_TABLE_HEADER_LEXEMES = frozenset({
    "stt", "mã", "tên", "hạng mục", "mô tả", "miêu tả", "đơn vị", "đvt", "số lượng", "sl",
    "đơn giá", "thành tiền", "giá trị", "ghi chú", "thời gian", "tiến độ",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount", "total", "notes",
})

_GEOMETRY_HEADER_LEXEMES = _TABLE_HEADER_LEXEMES | {
    "tt", "vị trí", "khối lượng", "tỷ lệ", "tiền tệ", "hạn giao",
    "nội dung", "danh mục", "thông số", "tiêu chí", "mức độ", "tài liệu",
    "minh chứng", "bảo hành", "chiết khấu", "thuế", "xuất xứ", "địa điểm",
    "ngày", "tổng mức",
}
_COL_INDEX_CELL_RE = re.compile(r"^\(?\s*0*(?P<num>\d+)\s*\)?(?:\s*=\s*\S+)?$")
_SINGLE_COL_HEADING_BREAK_RE = re.compile(
    r"^(?:[A-Z][.)]\s+\S|[IVX]+[.)]\s+\S|(?:Phần|PHẦN|Mục|MỤC|Nhóm|NHÓM)\b)"
)
_GEOM_NUM_CELL_RE = re.compile(
    r"^(?:[+\-−–]?\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?|\(\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?\s*\))$"
)
_GROUP_HEADING_RE = re.compile(
    r"^(?:[A-Z][.)]\s+\S|[IVX]+[.)]\s+\S|\d+[.)]\s+[A-ZÀ-Ỹ]|"
    r"(?:Phần|PHẦN|Mục|MỤC|Nhóm|NHÓM|Tổng\s+cộng|TỔNG\s+CỘNG|Tổng|TỔNG|Cộng|CỘNG|Total|TOTAL|Subtotal|SUBTOTAL)(?:\b|:))"
)
_SHORT_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,7}$")
_TABLE_ORDINAL_RE = re.compile(r"^\d+[a-zA-Z]?[.)]?$")
_FORM_ROW_ORDINAL_RE = re.compile(r"(?:\d+(?:\.\d+)*[A-Za-z]?[.)]?|[IVXLCDM]+[.)]?)")
_TABLE_ORDINAL_HEADERS = {"stt", "tt", "no", "#", "số thứ tự"}
_TABLE_CODE_HEADERS = {"mã", "mã hàng", "mã số", "code", "id", "sku"}
_TABLE_CODE_RE = re.compile(r"^[^\W_][\w./-]*$")
_TABLE_STEP_RE = re.compile(r"^([0-9]{1,6})[.)]\s+\S")
_SUMMARY_ROW_PREFIX_RE = re.compile(r"^(?:tổng|cộng|total)\b", re.I)


def _matches_geometry_header(text: str) -> bool:
    s = " ".join(text.casefold().split())
    if not s:
        return False
    if s in _GEOMETRY_HEADER_LEXEMES:
        return True
    for lex in _GEOMETRY_HEADER_LEXEMES:
        if (
            s.startswith(lex + " ")
            or s.startswith(lex + "(")
            or s.startswith(lex + ".")
            or s.startswith(lex + "[")
            or s.startswith(lex + ":")
        ):
            return True
    return False


def _is_col_index_row_spans(row_obj: dict, own_text: str) -> bool:
    cells = row_obj.get("cells") or ()
    if len(cells) < 3:
        return False
    for idx, cell in enumerate(cells, start=1):
        spans = [cell["span"], *cell.get("continuation_spans", ())]
        txt = " ".join(own_text[sp["start"]:sp["end"]].strip() for sp in spans).strip()
        m = _COL_INDEX_CELL_RE.fullmatch(txt)
        if not m or int(m.group("num")) != idx:
            return False
    return True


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


def has_boundary(previous, *, after_table=False):
    # Ranh giới trước một Khoản đánh số: sau đầu mục, sau câu đã kết thúc, hoặc trong danh sách ngắn.
    if after_table or previous["kind"] in ("ARTICLE", "TITLE", "SECTION"):
        return True
    text = previous["text"].rstrip().rstrip(CLOSING_MARKS)
    if text.endswith(TERMINAL_MARKS):
        return True
    return previous["kind"] == "CLAUSE" and not DANGLING_WORD.search(text)


def heading_block_start(previous, line, *, after_table=False, in_preamble=False):
    if previous is None or after_table:
        return True
    text = previous["text"].rstrip().rstrip(CLOSING_MARKS).rstrip()
    stem = text.rstrip("".join(TERMINAL_MARKS)).rstrip()
    if DANGLING_WORD.search(stem) or HEADING_DANGLING_WORD.search(stem):
        return False
    follows_heading = previous["kind"] in ("ARTICLE", "TITLE", "SECTION", "SIGNATURE")
    follows_boundary = follows_heading or text.endswith(TERMINAL_MARKS)
    prior_line = previous["line"]
    new_page = prior_line["page_number"] != line["page_number"]
    blank_gap = not new_page and line["line_index"] > prior_line["line_index"] + 1
    before, current = prior_line["bbox"], line["bbox"]
    if before is None or current is None:
        return follows_boundary or (in_preamble and blank_gap)
    if not (in_preamble or follows_boundary):
        return False
    previous_height = before["bottom"] - before["top"]
    current_height = current["bottom"] - current["top"]
    height = min(previous_height, current_height)
    return (
        new_page or blank_gap
        or abs(current["x0"] - before["x0"]) > INDENT_TOLERANCE
        or (height > 0 and abs(current_height - previous_height) >= 0.2 * height)
        or current["top"] - before["bottom"] >= 0.45 * height > 0
    )


def count_prefixes(content, position, heading, table_ends, barriers=frozenset(), grid_rows=frozenset()):
    # Đếm tiền tố d1 của các Khoản d1.d2 qua đủ cổng nhận Khoản, trong phạm vi Điều hiện tại.
    # Đi lại các dòng với cùng cách phân loại TITLE/CLAUSE như build_nodes để ranh giới khớp nhau.
    counts = {}
    previous = {"kind": "ARTICLE", "text": recognition_text(content[position]["text"]), "line": content[position]}
    expecting_title = heading["title"] is None and not heading.get("has_inline_body", False)
    for index in range(position + 1, len(content)):
        if index in barriers:
            break
        line = content[index]
        text = recognition_text(line["text"])
        if index in grid_rows:
            # Hàng của lưới bảng quét (kể cả hàng chỉ có TAB): nội dung bảng, không phải đầu mục/khoản.
            expecting_title = False
            previous = {"kind": "TEXT", "text": text, "line": line}
            continue
        if not text:
            # Dòng chỉ có ký tự vô hình: không cắt quan hệ liền kề giữa đầu mục và tiêu đề.
            previous["line"] = line
            continue
        after_table = index in table_ends
        if SIGNATURE.match(text) or (
            (is_heading(read_heading(ARTICLE, text)) or is_heading(read_heading(SECTION, text)))
            and heading_block_start(previous, line, after_table=after_table)
        ):
            break
        if expecting_title:
            expecting_title = False
            if is_title_line(text, previous["line"], line):
                previous = {"kind": "TITLE", "text": text, "line": line}
                continue
        kind = "TEXT"
        if not POINT.match(text):
            candidate = None if line.get("_words") else numbered_clause(text)
            if is_heading(read_heading(EXPLICIT_CLAUSE, text)):
                kind = "CLAUSE"
            elif candidate and has_boundary(previous, after_table=after_table):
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


def match_clause(text, article, previous, owner, *, multi_col=False, after_table=False):
    """Trả (nhãn, số, cảnh báo của Khoản mới) nếu dòng mở Khoản; nếu không, gắn cảnh báo cho owner và trả None."""
    if POINT.match(text):
        return None
    explicit = read_heading(EXPLICIT_CLAUSE, text)
    if is_heading(explicit):
        return explicit["label"], int(explicit["number"]), []
    if multi_col:
        return None
    candidate = numbered_clause(text)
    if candidate is None:
        return None
    stale_prefix = candidate["prefix"] is not None and candidate["prefix"] != article["_number"]
    if stale_prefix and article["_prefix_counts"].get(candidate["prefix"], 0) < 2:
        add_warning(owner, "NUMBERING_PARENT_MISMATCH")
        return None
    if not has_boundary(previous, after_table=after_table):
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


def build_nodes(content, table_ends, barriers=frozenset(), orphan_mode=False, grid_rows=frozenset()):
    nodes = []
    article = clause_number = owner = expecting_title = previous = None
    section_context = None
    in_signature = after_signature = seen_article = False
    gap_open = False
    orphan_kind = last_orphan_number = None

    def open_unowned():
        # Nội dung không thuộc Điều/Khoản nào: sau rào cản phạm vi là đoạn tiếp nối cấp cao nhất,
        # còn lại là phần mở đầu như trước.
        nonlocal gap_open
        if gap_open:
            gap_open = False
            node = new_node(nodes, "PARAGRAPH")
            add_warning(node, "OCR_SCOPE_GAP_CONTINUATION")
            return node
        return new_node(nodes, "PREAMBLE")

    for position, line in enumerate(content):
        if position in barriers:
            # Gián đoạn do trang vật lý bị loại/không chọn: đóng quyền sở hữu Điều/Khoản đang mở,
            # tiêu đề chờ và dòng liền kề; không nối tiếp sang bên kia rào cản.
            if expecting_title and article is not None:
                add_warning(article, "ARTICLE_TITLE_UNRESOLVED")
            article = clause_number = owner = expecting_title = previous = None
            section_context = None
            in_signature = after_signature = False
            orphan_kind = last_orphan_number = None
            gap_open = True
        text = recognition_text(line["text"])
        if position in grid_rows:
            # Dòng thuộc lưới bảng hợp lệ trong trang quét (kể cả hàng chỉ có TAB): nội dung bảng.
            if expecting_title:
                expecting_title = False
                add_warning(article, "ARTICLE_TITLE_UNRESOLVED")
            if owner is None:
                owner = open_unowned()
            owner["_lines"].append(line)
            previous = {"kind": "TEXT", "text": text, "line": line}
            continue
        if not text:
            # Dòng chỉ có ký tự vô hình (BOM, khoảng trắng không ngắt): giữ trong node đang mở,
            # không đổi ranh giới, và không cắt quan hệ liền kề giữa đầu mục và tiêu đề.
            if owner is None:
                owner = open_unowned()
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
        after_table = position in table_ends
        if (opens_article or opens_section) and not heading_block_start(
            previous, line, after_table=after_table, in_preamble=owner is None or owner["node_type"] == "PREAMBLE",
        ):
            opens_article = opens_section = False

        if opens_article:
            if (
                article is not None
                and not article["children"]
                and article.get("title")
                and article_heading.get("title")
                and line["page_number"] > article["_lines"][-1]["page_number"]
                and _CONTINUATION_LINE.search(article_heading["title"].strip())
            ):
                base_new = _CONTINUATION_LINE.sub("", article_heading["title"].strip()).strip(" -–—:.")
                base_cur = _CONTINUATION_LINE.sub("", article["title"].strip()).strip(" -–—:.")
                if base_new and " ".join(base_new.casefold().split()) == " ".join(base_cur.casefold().split()):
                    owner = article
                    owner["_lines"].append(line)
                    previous = {"kind": "TEXT", "text": text, "line": line}
                    continue
            gap_open = False
            orphan_kind = last_orphan_number = None
            article = owner = new_node(
                nodes, "ARTICLE", number_label=article_heading["label"],
                title=article_heading["title"], section_context=section_context,
            )
            if after_signature:
                add_warning(article, "STRUCTURE_AFTER_SIGNATURE")
            article["_number"] = number_value(article_heading["number"])
            article["_prefix_counts"] = count_prefixes(content, position, article_heading, table_ends, barriers, grid_rows)
            article["_lines"].append(line)
            clause_number = None
            in_signature = after_signature = False
            seen_article = True
            expecting_title = article_heading["title"] is None and not article_heading.get("has_inline_body", False)
            previous = {"kind": "ARTICLE", "text": text, "line": line}
            continue

        if opens_section:
            gap_open = False
            section_context = text
            owner = new_node(nodes, "PARAGRAPH", title=text, section_context=section_context)
            if after_signature:
                add_warning(owner, "STRUCTURE_AFTER_SIGNATURE")
            owner["_lines"].append(line)
            article = None
            in_signature = False
            orphan_kind = last_orphan_number = None
            previous = {"kind": "SECTION", "text": text, "line": line}
            continue

        if seen_article and not in_signature and SIGNATURE.match(text):
            gap_open = False
            owner = new_node(nodes, "SIGNATURE")
            owner["_lines"].append(line)
            article = None
            in_signature = after_signature = True
            previous = {"kind": "SIGNATURE", "text": text, "line": line}
            continue

        if orphan_mode and article is None and not in_signature and not (article_heading or section_heading):
            # Phạm vi bắt đầu giữa một Điều: giữ từng khởi đầu rõ ràng (Khoản N, "N." đánh số, "a)") như một
            # khối đoạn có nhãn, không dựng Điều hay Khoản cha giả cho tới Điều kế tiếp.
            label = number = block_kind = None
            explicit = read_heading(EXPLICIT_CLAUSE, text)
            if is_heading(explicit):
                label, number, block_kind = explicit["label"], int(explicit["number"]), "NUMBERED"
            else:
                candidate = None if line.get("_words") else numbered_clause(text)
                if candidate and (
                    previous is None
                    or has_boundary(previous, after_table=after_table)
                    or (
                        last_orphan_number is not None and candidate["prefix"] is None
                        and candidate["number"] == last_orphan_number + 1
                    )
                ):
                    label, number, block_kind = candidate["label"], candidate["number"], "NUMBERED"
                elif POINT.match(text) and orphan_kind in (None, "POINT") and (
                    previous is None or has_boundary(previous, after_table=after_table)
                ):
                    label, block_kind = re.match(r"\S+", text).group(), "POINT"
            if block_kind:
                owner = new_node(nodes, "PARAGRAPH", number_label=label, section_context=section_context)
                add_warning(owner, "OCR_SCOPE_PARENT_UNAVAILABLE")
                if gap_open:
                    gap_open = False
                    add_warning(owner, "OCR_SCOPE_GAP_CONTINUATION")
                owner["_lines"].append(line)
                orphan_kind, last_orphan_number = block_kind, number
                previous = {"kind": "CLAUSE", "text": text, "line": line}
                continue

        kind = "TEXT"
        if article is not None:
            clause = match_clause(
                text, article, previous, owner, multi_col=bool(line.get("_words")), after_table=after_table,
            )
            if clause:
                label, number, warnings = clause
                owner = new_node(nodes, "CLAUSE", parent=article, number_label=label, section_context=section_context)
                for warning in warnings + numbering_warnings(clause_number, number):
                    add_warning(owner, warning)
                check_indent(article, owner, line)
                clause_number = number
                kind = "CLAUSE"

        if owner is None:
            owner = open_unowned()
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
    words_by_line = {
        idx: [_word_tuple(word) for word in line["_words"]]
        for idx, line in enumerate(node_lines)
        if idx not in claimed and line.get("_words")
    }
    gaps = sorted(b[1] - a[2] for words in words_by_line.values()
                  for a, b in zip(words, words[1:]) if b[1] - a[2] > 0.2)
    if not gaps:
        return []
    heights = [box["bottom"] - box["top"] for idx in words_by_line
               if (box := node_lines[idx]["bbox"]) and box["bottom"] > box["top"]]
    # In tables of short values, even the lower quartile can contain mostly
    # inter-column gaps. Bound the word-gap estimate by the local line height.
    typical_height = median(heights) if heights else 8.0
    gap_threshold = max(8.0, min(2.0 * gaps[len(gaps) // 4], 1.0 * typical_height))

    clusters = {}
    part_splits = {}
    for idx, words in words_by_line.items():
        groups = [[words[0]]]
        for word in words[1:]:
            if word[1] - groups[-1][-1][2] >= gap_threshold:
                groups.append([])
            groups[-1].append(word)
        cursor = 0
        line = node_lines[idx]["text"]
        parts = []
        for group in groups:
            start = None
            splits = []
            for w, (word, x0, _) in enumerate(group):
                pos = line.find(word, cursor)
                if pos < 0:
                    break
                if start is None:
                    start = pos
                if w and x0 - group[w - 1][2] >= 4.0:
                    splits.append((group[w - 1][2], cursor, x0, pos))
                cursor = pos + len(word)
            else:
                offset = line_starts[idx]
                parts.append((group[0][1], group[-1][2], {"start": offset + start, "end": offset + cursor}))
                if splits:
                    part_splits[offset + start] = [(x1, offset + end, x0, offset + pos) for x1, end, x0, pos in splits]
                continue
            break
        else:
            clusters[idx] = parts

    # The extractor supplies line boxes for single-column lines even when it
    # omits word boxes. These lines can extend a cell but cannot seed a table.
    for idx, line in enumerate(node_lines):
        box = line["bbox"]
        if box and idx not in claimed and idx not in words_by_line:
            start = line_starts[idx]
            clusters[idx] = [(box["x0"], box["x1"], {"start": start, "end": start + len(line["text"])})]

    # Merge staggered baselines for geometry only. The clusters retain their
    # original text offsets even when the physical column order interleaves.
    # Require cell evidence on both lines before column anchors are established.
    def staggered_parts(idx):
        a, b = node_lines[idx], node_lines[idx + 1]
        left, right = a["bbox"], b["bbox"]
        first, second = clusters.get(idx), clusters.get(idx + 1)
        if not first or not second or min(len(first), len(second)) < 2:
            return None
        if not left or not right or a["page_number"] != b["page_number"] or b["line_index"] != a["line_index"] + 1:
            return None
        overlap = min(left["bottom"], right["bottom"]) - max(left["top"], right["top"])
        height = max(left["bottom"] - left["top"], right["bottom"] - right["top"])
        if overlap <= 0 or overlap < 0.55 * height:
            return None
        parts = sorted([*first, *second], key=lambda part: part[0])
        if any(right[0] - left[1] < 2.0 for left, right in zip(parts, parts[1:])):
            return None
        return parts

    logical_lines, logical_starts, logical_ends, source_lines, logical_clusters = [], [], [], [], {}
    idx = 0
    while idx < len(node_lines):
        line = node_lines[idx]
        first = idx
        parts = staggered_parts(idx) if idx + 1 < len(node_lines) else None
        if parts:
            idx += 1
            other = node_lines[idx]
            a, b = line["bbox"], other["bbox"]
            line = {
                **line,
                "text": " ".join(own_text[part[2]["start"]:part[2]["end"]] for part in parts),
                "bbox": {"top": min(a["top"], b["top"]), "bottom": max(a["bottom"], b["bottom"]),
                         "x0": parts[0][0], "x1": parts[-1][1]},
            }
        else:
            parts = clusters.get(idx)
        if parts:
            logical_clusters[len(logical_lines)] = parts
        logical_lines.append(line)
        logical_starts.append(line_starts[first])
        logical_ends.append(line_starts[idx] + len(node_lines[idx]["text"]))
        source_lines.append((first, idx, node_lines[idx]["line_index"]))
        idx += 1

    node_lines, line_starts, clusters = logical_lines, logical_starts, logical_clusters

    def adjacent(left, right):
        a, b = node_lines[left], node_lines[right]
        return a["page_number"] == b["page_number"] and b["line_index"] == source_lines[left][2] + 1

    trusted_edges = None
    refined = {}

    def geometry_parts(idx, anchor_edges):
        parts = clusters.get(idx, ())
        if anchor_edges is not trusted_edges or not parts:
            return parts
        if idx not in refined:
            starts = anchor_edges[0][0]
            result = []
            for x0, x1, span in parts:
                start = span["start"]
                # A tight inter-column gap can look like a word space. Split
                # only at a leading edge supplied by the table header.
                for left, end, right, next_start in part_splits.get(start, ()):
                    lo = bisect_left(starts, right - 1.5)
                    hi = bisect_right(starts, right + 1.5)
                    if hi - lo == 1 and x0 < starts[lo] - 6:
                        result.append((x0, left, {"start": start, "end": end}))
                        x0, start = right, next_start
                result.append((x0, x1, {"start": start, "end": span["end"]}))
            refined[idx] = result
        return refined[idx]

    def project(idx, anchor_edges, anchors=None):
        cells = {}
        non_overlapping = (
            anchors is not None
            and all(anchors[c][1] < anchors[c + 1][0] for c in range(len(anchors) - 1))
        )
        for part in geometry_parts(idx, anchor_edges):
            for x, (edges, columns) in zip(part, anchor_edges):
                left = bisect_left(edges, x - 6)
                right = bisect_right(edges, x + 6)
                if right - left > 1:
                    return {}
                if right > left:
                    col = columns[left]
                    break
            else:
                if non_overlapping:
                    hits = [
                        c for c, anc in enumerate(anchors)
                        if part[0] <= anc[1] + 6 and part[1] >= anc[0] - 6
                        and (c == 0 or part[0] > anchors[c - 1][1] + 2)
                        and (c + 1 == len(anchors) or part[1] < anchors[c + 1][0] - 2)
                    ]
                    if len(hits) != 1:
                        return {}
                    col = hits[0]
                else:
                    return {}
            if cells and col <= next(reversed(cells)):
                return {}
            cells[col] = part[2]
        return cells

    def row(idx, cells, width):
        start = line_starts[idx]
        return {
            "span": {"start": start, "end": logical_ends[idx]},
            "cells": [{"col_index": c, "span": cells.get(c, {"start": start, "end": start})}
                      for c in range(width)],
        }

    def max_wrap_pitch(box):
        return 1.5 * (box["bottom"] - box["top"])

    def wrap_parts(idx, prev, anchors, anchor_edges, prev_cells, row_pitch=None):
        parts = geometry_parts(idx, anchor_edges)
        if not parts or len(parts) >= len(anchors):
            return None
        box, prev_box = node_lines[idx]["bbox"], node_lines[prev]["bbox"]
        if not box or not prev_box:
            return None
        prev_h = prev_box["bottom"] - prev_box["top"]
        dy = box["top"] - prev_box["top"]
        if not 0 < dy <= max_wrap_pitch(prev_box):
            return None
        if row_pitch is not None and row_pitch > 1.35 * prev_h and dy > 0.80 * row_pitch:
            return None
        projected = project(idx, anchor_edges, anchors)
        if not projected or len(projected) != len(parts):
            return None
        for (col, span), part in zip(projected.items(), parts):
            if col not in prev_cells:
                return None
            cand_text = own_text[span["start"]:span["end"]].strip()
            prev_span = prev_cells[col]
            prev_text = own_text[prev_span["start"]:prev_span["end"]].strip()
            # A second numeric value or a new row key starts its own row,
            # even when the baseline is close enough for a description wrap.
            if _GEOM_NUM_CELL_RE.fullmatch(prev_text) and _GEOM_NUM_CELL_RE.fullmatch(cand_text):
                return None
            if col == 0:
                anchor_span = anchors[0][2]
                label = own_text[anchor_span["start"]:anchor_span["end"]].strip().casefold().rstrip(".")
                if (_TABLE_ORDINAL_RE.fullmatch(cand_text)
                        and (label in _TABLE_ORDINAL_HEADERS or _TABLE_ORDINAL_RE.fullmatch(prev_text))):
                    return None
                if label in _TABLE_CODE_HEADERS and _TABLE_CODE_RE.fullmatch(cand_text):
                    return None
                if len(parts) == 1 and _GROUP_HEADING_RE.match(cand_text):
                    return None
                if (len(parts) == 1 and row_pitch is not None and row_pitch <= 1.35 * prev_h
                        and dy >= 0.85 * row_pitch and _SHORT_CODE_RE.fullmatch(prev_text)):
                    return None
            if col + 1 < len(anchors) and part[1] >= anchors[col + 1][0] - 2:
                allow_summary_colspan = (
                    (col + 1) not in prev_cells
                    and bool(_SUMMARY_ROW_PREFIX_RE.match(prev_text))
                    and all(part[1] < anchors[nc][0] - 2 for nc in prev_cells if nc > col)
                )
                if not allow_summary_colspan:
                    return None
        return projected

    def make_anchor_edges(anchors):
        return [tuple(zip(*sorted((part[edge], col) for col, part in enumerate(anchors))))
                for edge in (0, 1)]

    def min_body_cells(width):
        return max(2, (3 * width + 4) // 5)

    def split_fused_header(parts, *, grouped=False):
        def is_label(span):
            value = own_text[span["start"]:span["end"]]
            return _matches_geometry_header(value.replace(",", "") if grouped else value)

        if not grouped and sum(is_label(span) for _, _, span in parts) < 2:
            return parts
        result = []
        for part in parts:
            x0, x1, span = part
            start = span["start"]
            pieces = []
            for left, end, right, next_start in part_splits.get(start, ()):
                pieces.append((x0, left, {"start": start, "end": end}))
                x0, start = right, next_start
            pieces.append((x0, x1, {"start": start, "end": span["end"]}))
            if all(is_label(p) for _, _, p in pieces):
                result.extend(pieces)
            else:
                result.append(part)
        return result

    def part_text(part):
        span = part[2]
        return own_text[span["start"]:span["end"]].strip()

    def grouped_form_header(start, top):
        """Find leaf-column geometry before a numbered form's first body row."""
        if (len(top) < 2 or part_text(top[0]).casefold().rstrip(".") not in _TABLE_ORDINAL_HEADERS
                or sum(_matches_geometry_header(part_text(part)) for part in top) < 2):
            return None

        idx, leaf_start, numbering = start + 1, None, None
        leaf_anchors = []
        while idx < len(node_lines) and idx - start <= 8 and adjacent(idx - 1, idx):
            parts = clusters.get(idx, ())
            if not parts:
                break
            if abs(parts[0][0] - top[0][0]) <= 6:
                index_row = row(idx, {c: part[2] for c, part in enumerate(parts)}, len(parts))
                if _is_col_index_row_spans(index_row, own_text):
                    numbering = parts
                    idx += 1
                break
            box, previous = node_lines[idx]["bbox"], node_lines[idx - 1]["bbox"]
            if not box or not previous or box["top"] - previous["top"] > 2.5 * typical_height:
                break
            # A leaf line begins below the upper labels and exposes new
            # column starts. The intervening lines can wrap either level.
            labels = split_fused_header(parts, grouped=True)
            if leaf_start is None and len(labels) >= 2 and any(
                all(abs(part[0] - upper[0]) > 6 for upper in top) for part in labels
            ):
                leaf_start, leaf_anchors = idx, labels
            idx += 1

        if leaf_start is None or idx >= len(node_lines) or not adjacent(idx - 1, idx):
            return None
        if numbering is None:
            if sum(_matches_geometry_header(part_text(part)) for part in leaf_anchors) < 2:
                return None
            # The lower level supplies the starts of grouped columns. Keep
            # upper-level columns only where the leaf row does not cover them.
            inherited = [upper for upper in top if not any(
                leaf[0] - 6 <= upper[0] <= leaf[1] + 2 for leaf in leaf_anchors
            )]
            form_anchors = sorted([*inherited, *leaf_anchors], key=lambda part: part[0])
        else:
            form_anchors = numbering
        if len(form_anchors) <= len(top):
            return None
        starts = [part[0] for part in form_anchors]

        def header_level(begin, end):
            cells = {}
            current = row(begin, {}, len(starts))
            for line in range(begin, end):
                for x0, x1, span in clusters.get(line, ()):
                    left, offset = x0, span["start"]
                    pieces = []
                    for right, stop, next_x, next_start in part_splits.get(offset, ()):
                        col = bisect_left(starts, next_x - 1.5)
                        if col < len(starts) and abs(starts[col] - next_x) <= 1.5:
                            pieces.append((left, right, {"start": offset, "end": stop}))
                            left, offset = next_x, next_start
                    pieces.append((left, x1, {"start": offset, "end": span["end"]}))
                    for left, right, source_span in pieces:
                        # A centered group label belongs to its first leaf.
                        col = bisect_right(starts, left + 1.5) - 1
                        if col < 0 or (line, col) in cells:
                            return None
                        cells[line, col] = source_span
                        cell = current["cells"][col]
                        if cell["span"]["start"] == cell["span"]["end"]:
                            cell["span"] = source_span
                        else:
                            cell.setdefault("continuation_spans", []).append(source_span)
            current["span"]["end"] = logical_ends[end - 1]
            return current

        top_row = header_level(start, leaf_start)
        leaf_row = header_level(leaf_start, idx - int(numbering is not None))
        if top_row is None or leaf_row is None or any(
            all(r["cells"][c]["span"]["start"] == r["cells"][c]["span"]["end"]
                for r in (top_row, leaf_row)) for c in range(len(starts))
        ):
            return None
        rows = [top_row, leaf_row]
        if numbering is not None:
            rows.append(index_row)
        return form_anchors, rows, idx

    found = []
    floor = 0
    seed = 0
    while seed + 1 < len(node_lines):
        s = seed
        seed += 1
        anchors = split_fused_header(clusters.get(s, ()))
        form = grouped_form_header(s, anchors)
        if form:
            anchors, header_rows, body_start_idx = form
        width = len(anchors)
        if width < 2:
            continue
        anchor_edges = make_anchor_edges(anchors)
        seed_cells = {c: part[2] for c, part in enumerate(anchors)}

        seed_labels = [own_text[part[2]["start"]:part[2]["end"]].strip() for part in anchors]
        hdr_anchored = bool(form) or (
            sum(_matches_geometry_header(lbl) for lbl in seed_labels) >= 2
            and not any(_GEOM_NUM_CELL_RE.fullmatch(lbl) for lbl in seed_labels if lbl)
        )

        trusted_edges = anchor_edges if hdr_anchored else None
        refined.clear()

        # Look ahead past any tight wrapped continuation lines of row s to find
        # the next body row on the same page.
        k = body_start_idx if form else s + 1
        if not adjacent(k - 1, k):
            continue
        wrap_steps = 0
        while not form and k < len(node_lines) and adjacent(k - 1, k) and wrap_steps < 24:
            cand_proj = project(k, anchor_edges, anchors)
            if len(cand_proj) >= max(2, width - 1) and (0 in cand_proj or len(cand_proj) == width - 1):
                break
            if wrap_parts(k, k - 1, anchors, anchor_edges, seed_cells):
                k += 1
                wrap_steps += 1
            else:
                break
        if k >= len(node_lines) or not adjacent(k - 1, k):
            continue

        following = geometry_parts(k, anchor_edges)
        nxt_cells = project(k, anchor_edges, anchors)
        seed_ok = bool(form) or (
            len(nxt_cells) >= max(2, width - 1)
            and (0 in nxt_cells or len(nxt_cells) == width - 1)
        )
        if not seed_ok and len(following) > width:
            # Handle a 2-row table where the first row has a blank cell and the
            # second row has full width.
            rev_anchors = following
            rev_width = len(rev_anchors)
            rev_edges = make_anchor_edges(rev_anchors)
            rev_proj = project(s, rev_edges, rev_anchors)
            if len(rev_proj) >= max(2, rev_width - 1) and (0 in rev_proj or len(rev_proj) == rev_width - 1):
                anchors = rev_anchors
                width = rev_width
                anchor_edges = rev_edges
                hdr_anchored = False
                seed_ok = True
        if not seed_ok and hdr_anchored and following and len(nxt_cells) == len(following):
            nxt_is_grouped_leaf_hdr = (
                0 not in nxt_cells
                and sum(_matches_geometry_header(own_text[p[2]["start"]:p[2]["end"]]) for p in following) >= 2
            )
            if not nxt_is_grouped_leaf_hdr:
                seed_ok = True
        if not seed_ok:
            continue

        min_cells = min_body_cells(width)

        def body_cells(idx, prev_idx=None):
            cells = project(idx, anchor_edges, anchors)
            if not cells:
                return {}
            if form:
                # In a form, column geometry is already supported by the
                # header. A lone row ordinal still needs to be isolated in
                # column zero, and a prose line cannot seed a body row.
                parts = geometry_parts(idx, anchor_edges)
                key = part_text(parts[0]) if 0 in cells else ""
                if _FORM_ROW_ORDINAL_RE.fullmatch(key) and (len(parts) > 1 or len(key) > 1 or key.isdecimal()):
                    return cells
                if len(cells) < 2:
                    return {}
                if key.casefold() == "n" and all(
                    part_text(part) in {"...", "…"} for part in parts[1:]
                ):
                    return cells
                line_text = recognition_text(node_lines[idx]["text"])
                if (key or _TABLE_PANEL_NOTE_RE.match(line_text)
                        or _TABLE_PANEL_TITLE_RE.match(line_text)
                        or _CONTINUATION_LINE.search(line_text) or SIGNATURE.match(line_text)):
                    return {}
                labels = [part_text(part) for part in parts]
                if (any(_SIG_GRID_CUES.fullmatch(label.strip("() ")) for label in labels)
                        or all(_SIGNATURE_PARTY_RE.fullmatch(label) for label in labels)):
                    return {}
                # A location and standalone year in the far-right column
                # are a dateline when the ordinal and other columns are blank.
                place = labels[0].rstrip(",").split()
                if (len(labels) == 2 and width - 1 in cells and _FOOTER_YEAR_RE.fullmatch(labels[1])
                        and not _SUMMARY_ROW_PREFIX_RE.match(labels[0])
                        and 1 <= len(place) <= 4
                        and all(word.isalpha() and word[0].isupper() for word in place)):
                    return {}
                if any(_GEOM_NUM_CELL_RE.fullmatch(label) for label in labels[1:]):
                    return cells
                # Let the wrap check see text-only fragments before
                # accepting them as a new row in the outer loop.
                if prev_idx is not None and all(
                    abs(part[0] - anchors[col][0]) <= 1.5
                    and (col + 1 == width or part[1] < anchors[col + 1][0] - 2)
                    for col, part in zip(cells, parts)
                ):
                    return cells
                return {}
            if 0 in cells:
                if len(cells) >= min_cells:
                    return cells
                if len(cells) >= 2 and _SUMMARY_ROW_PREFIX_RE.match(
                    own_text[cells[0]["start"]:cells[0]["end"]].strip()
                ):
                    return cells
            elif len(cells) >= max(2, width - 1):
                # Allow a body row with a blank first column (e.g. col-0 rowspan)
                # when all remaining columns are occupied.
                return cells
            if hdr_anchored and prev_idx is not None:
                parts = geometry_parts(idx, anchor_edges)
                if not parts or len(cells) != len(parts):
                    return {}
                b_cur, b_prev = node_lines[idx]["bbox"], node_lines[prev_idx]["bbox"]
                if not b_cur or not b_prev or (b_cur["top"] - b_prev["bottom"]) > max(80.0, 8.0 * typical_height):
                    return {}
                line_txt = recognition_text(node_lines[idx]["text"])
                if (
                    is_heading(read_heading(ARTICLE, line_txt))
                    or is_heading(read_heading(SECTION, line_txt))
                    or is_heading(read_heading(EXPLICIT_CLAUSE, line_txt))
                    or _CONTINUATION_LINE.search(line_txt)
                    or SIGNATURE.match(line_txt)
                ):
                    return {}
                if len(parts) == 1:
                    col, span = next(iter(cells.items()))
                    cand_text = own_text[span["start"]:span["end"]].strip()
                    if col == 0 and _SINGLE_COL_HEADING_BREAK_RE.match(cand_text):
                        return {}
                    if col > 0 and _GEOM_NUM_CELL_RE.fullmatch(cand_text):
                        return {}
                    if col == 0 and cand_text.endswith((".", ";")) and any(ch.isalpha() for ch in cand_text):
                        return {}
                # A sparse line that only leads (through other sparse lines) into a new
                # header row is the caption of the next table, not a body row of this one.
                nxt, steps = idx + 1, 0
                while nxt < len(node_lines) and adjacent(nxt - 1, nxt) and steps < 24:
                    parts_n = clusters.get(nxt, ())
                    if len(parts_n) >= 2:
                        labels = [own_text[p[2]["start"]:p[2]["end"]].strip() for p in parts_n]
                        if (sum(_matches_geometry_header(lbl) for lbl in labels) >= 2
                                and not any(_GEOM_NUM_CELL_RE.fullmatch(lbl) for lbl in labels if lbl)):
                            return {}
                        if len(project(nxt, anchor_edges, anchors)) >= min_cells:
                            break
                    nxt += 1
                    steps += 1
                return cells
            return {}

        # Estimate normal inter-row pitch from adjacent non-wrap body rows near the seed.
        pitch_samples = []
        probe = s
        while probe + 1 < len(node_lines) and len(pitch_samples) < 6 and adjacent(probe, probe + 1):
            if body_cells(probe) and body_cells(probe + 1):
                b0, b1 = node_lines[probe]["bbox"], node_lines[probe + 1]["bbox"]
                if b0 and b1 and b1["top"] > b0["top"]:
                    pitch_samples.append(b1["top"] - b0["top"])
            probe += 1
        row_pitch = median(pitch_samples) if pitch_samples else None

        first = s
        while not hdr_anchored and first > floor and adjacent(first - 1, first):
            if body_cells(first - 1):
                first -= 1
                continue
            # Scan back past 1..24 continuation lines to see if a body row precedes them.
            back = first - 1
            while back > floor and adjacent(back - 1, back) and first - back <= 24:
                prev_body = body_cells(back - 1)
                if prev_body:
                    # Verify every intervening line is a valid continuation of prev_body.
                    ok = True
                    for cur_i in range(back, first):
                        if not wrap_parts(cur_i, cur_i - 1, anchors, anchor_edges, prev_body, row_pitch):
                            ok = False
                            break
                    if ok:
                        first = back - 1
                    break
                back -= 1
            else:
                break
            if first != back - 1:
                break

        rows = list(header_rows) if form else []
        idx = body_start_idx if form else first
        prev_accepted_idx = idx - 1 if form else None
        seed_label_text = " ".join(node_lines[s]["text"].casefold().split()) if hdr_anchored else None
        while idx < len(node_lines) and (idx == first or adjacent(idx - 1, idx)):
            if idx != first and seed_label_text and " ".join(node_lines[idx]["text"].casefold().split()) == seed_label_text:
                # Leave repeated headers to panel joining, which can check
                # whether the following rows begin a distinct table.
                break
            cells = seed_cells if (hdr_anchored and idx == first) else body_cells(idx, prev_accepted_idx)
            if not cells:
                break
            current = row(idx, cells, width)
            prev_line_idx = idx
            col_last_line = {c: idx for c in cells}
            while idx + 1 < len(node_lines) and adjacent(idx, idx + 1):
                nxt_box, prev_box = node_lines[idx + 1]["bbox"], node_lines[prev_line_idx]["bbox"]
                prev_h = (prev_box["bottom"] - prev_box["top"]) if prev_box else 0.0
                dy = (nxt_box["top"] - prev_box["top"]) if (nxt_box and prev_box) else 0.0
                tight_wrap = (
                    row_pitch is not None
                    and prev_h > 0
                    and row_pitch > 1.35 * prev_h
                    and 0 < dy <= 0.80 * row_pitch
                )
                # Only a fully evidenced body row pre-empts a wrapped continuation; sparse
                # rows are admitted by the outer loop after the wrap test fails.
                if not tight_wrap and body_cells(idx + 1):
                    break
                continuation = wrap_parts(idx + 1, prev_line_idx, anchors, anchor_edges, cells, row_pitch)
                if not continuation:
                    break
                # A wrapped fragment must sit directly under that column's previous
                # fragment; a line one row pitch below it starts a new physical row.
                if nxt_box and any(
                    (last_box := node_lines[col_last_line.get(c, prev_line_idx)]["bbox"]) is not None
                    and nxt_box["top"] - last_box["top"] > max_wrap_pitch(last_box)
                    for c in continuation
                ):
                    break
                for c, span in continuation.items():
                    current["cells"][c].setdefault("continuation_spans", []).append(span)
                    col_last_line[c] = idx + 1
                current["span"]["end"] = max(current["span"]["end"], *(sp["end"] for sp in continuation.values()))
                idx += 1
                prev_line_idx = idx
            rows.append(current)
            prev_accepted_idx = prev_line_idx
            idx += 1

        # A numbered column can have its own row baselines beside a vertically
        # merged label. Attach tightly spaced label fragments to their owner
        # even when the next numbered row has already started in another column.
        physical_rows = []
        owner = step_col = step = None
        for current in rows:
            occupied = {cell["col_index"]: cell for cell in current["cells"]
                        if cell["span"]["start"] < cell["span"]["end"]}
            steps = []
            for col, cell in occupied.items():
                span = cell["span"]
                match = _TABLE_STEP_RE.match(own_text[span["start"]:span["end"]])
                if match:
                    steps.append((col, int(match[1])))
            if len(steps) == 1 and steps[0][1] == 1 and any(c < steps[0][0] for c in occupied):
                step_col, step = steps[0]
                owner = current
            elif owner is not None and steps == [(step_col, step + 1)] and not any(c < step_col for c in occupied):
                step += 1
            elif owner is not None and step > 1 and not steps and len(occupied) == 1:
                col, cell = next(iter(occupied.items()))
                owner_cell = owner["cells"][col]
                original = owner_cell["span"]
                if col < step_col and original["start"] < original["end"]:
                    parts = owner_cell.get("continuation_spans") or [original]
                    prev_line = bisect_right(line_starts, parts[-1]["start"]) - 1
                    curr_line = bisect_right(line_starts, cell["span"]["start"]) - 1
                    continuation = wrap_parts(curr_line, prev_line, anchors, anchor_edges, {col: original})
                    if continuation:
                        owner_cell.setdefault("continuation_spans", []).extend(
                            [cell["span"], *cell.get("continuation_spans", ())]
                        )
                        owner["span"]["end"] = current["span"]["end"]
                        continue
                owner = None
            else:
                owner = None
            physical_rows.append(current)
        rows = physical_rows

        header_depth = len(header_rows) if form else 1
        if not form and hdr_anchored and len(rows) >= 2 and _is_col_index_row_spans(rows[1], own_text):
            header_depth = 2
        if len(rows) < (header_depth + 1 if hdr_anchored else 2):
            continue
        lower = first - 1
        while (lower > floor and adjacent(lower, lower + 1)
               and len(clusters.get(lower, ())) < width and first - lower <= 4):
            cand_top = project(lower - 1, anchor_edges, anchors)
            cand_bot = project(lower, anchor_edges, anchors)
            if cand_top and cand_bot and 0 in cand_top and 0 not in cand_bot and len(cand_top.keys() | cand_bot.keys()) == width:
                break
            lower -= 1
        upper = lower - 1
        if not form and upper >= floor and adjacent(upper, lower) and adjacent(lower, lower + 1):
            top = project(upper, anchor_edges, anchors)
            bottom = project(lower, anchor_edges, anchors)
            if 0 in top and 0 not in bottom and len(top.keys() | bottom.keys()) == width:
                header = row(lower, bottom, width)
                prev_h_idx = lower
                valid_cont = True
                for cont_idx in range(lower + 1, first):
                    if not adjacent(cont_idx - 1, cont_idx):
                        valid_cont = False
                        break
                    continuation = wrap_parts(cont_idx, prev_h_idx, anchors, anchor_edges, bottom, row_pitch)
                    if not continuation:
                        valid_cont = False
                        break
                    for col, span in continuation.items():
                        header["cells"][col].setdefault("continuation_spans", []).append(span)
                    header["span"]["end"] = max(header["span"]["end"], *(sp["end"] for sp in continuation.values()))
                    prev_h_idx = cont_idx
                if valid_cont and header["span"]["end"] >= line_starts[first - 1]:
                    top_labels = sum(
                        _matches_geometry_header(own_text[sp["start"]:sp["end"]])
                        for sp in top.values()
                    )
                    bottom_labels = sum(
                        _matches_geometry_header(" ".join(
                            own_text[sp["start"]:sp["end"]]
                            for sp in [cell["span"], *cell.get("continuation_spans", ())]
                        ))
                        for cell in header["cells"]
                        if cell["span"]["end"] > cell["span"]["start"]
                    )
                    if top_labels >= 1 and bottom_labels >= 2 and (top_labels + bottom_labels) >= 3:
                        rows[:0] = [row(upper, top, width), header]
                        first = upper
                        header_depth = 2
        for i, current in enumerate(rows):
            current["row_index"] = i
        found.append((list(range(source_lines[first][0], source_lines[idx - 1][1] + 1)), {
            "delimiter": "PDF_GEOMETRY",
            "span": {"start": rows[0]["span"]["start"], "end": max(r["span"]["end"] for r in rows)},
            "col_count": width,
            "rows": rows,
            "_header_depth": header_depth,
            "_col_anchors": [(a[0], a[1]) for a in anchors],
        }))
        floor = seed = idx
    return found


_CONTINUATION_LINE = re.compile(
    r"^(?:tiếp theo|tiếp tục|tiếp\b|continued|continuation|cont\.)|"
    r"(?:\(\s*(?:tiếp theo|tiếp tục|tiếp|continued|cont\.?)\b[^)]*\)|"
    r"[-–—:]\s*(?:tiếp theo|tiếp tục|tiếp|continued|cont\.?))\s*\.?$",
    re.I,
)
_TABLE_PANEL_TITLE_RE = re.compile(
    r"^(?:(?:bảng|phụ\s+lục|điều|mục|phần|chương|table|appendix|section)\b|"
    r"(?:[A-ZĐ]|[IVXLCDM]+)[.)]\s+\S)",
    re.I,
)
_TABLE_PANEL_NOTE_RE = re.compile(r"^\(?\s*(?:ghi\s+chú|chú\s+thích|lưu\s+ý|notes?)\b", re.I)
_PANEL_ROW_RESIDUE_RE = re.compile(r"^(?:\d+[a-z]?[.)]?|[IVXLCDM]+[.)]?)\s+(?P<label>\S.*)$")
_PANEL_PARTY_CLAUSE_RE = re.compile(r"^(?:bên\s+(?:[ab]|mua|bán|giao|nhận)|(?:hai|các)\s+bên)\s", re.I)


def _join_pdf_table_panels(
    grids, node_lines, line_starts, own_text, page_dims=None, continuation_pages=None, cell_budget=None,
):
    """Keep one logical row sequence for evidenced continuations in the same node."""
    continuation_pages = continuation_pages or set()

    def header(grid, depth):
        return tuple(
            tuple(" ".join(" ".join(own_text[sp["start"]:sp["end"]]
                                    for sp in [cell["span"], *cell.get("continuation_spans", ())]).casefold().split())
                  for cell in row["cells"])
            for row in grid["rows"][:depth]
        )

    def looks_like_header(sig):
        if not sig:
            return False
        if sum(_matches_geometry_header(label) for row in sig for label in row) >= 2:
            return True
        # Non-numeric label header (e.g. custom column headers) with >= 2 populated labels
        first_row = sig[0]
        non_empty = [c for c in first_row if c]
        return len(non_empty) >= 2 and not any(_GEOM_NUM_CELL_RE.fullmatch(c) for c in non_empty)

    def anchors_align(left, right):
        return (
            left is not None and right is not None and len(left) == len(right)
            and all(abs(a[0] - b[0]) <= 6.0 or abs(a[1] - b[1]) <= 6.0 for a, b in zip(left, right))
        )

    def anchor_mapping(previous, current):
        if not previous or not current or len(current) > len(previous):
            return None
        if anchors_align(previous, current):
            return list(range(len(current)))
        if len(previous) == len(current):
            return None
        mapping = []
        for x0, x1 in current:
            hits = [c for c, (left, right) in enumerate(previous)
                    if abs(left - x0) <= 6.0 or abs(right - x1) <= 6.0]
            if len(hits) != 1 or (mapping and hits[0] <= mapping[-1]):
                return None
            mapping.append(hits[0])
        return mapping

    def ordinal(row):
        span = row["cells"][0]["span"]
        return own_text[span["start"]:span["end"]].strip().rstrip(".)")

    def consecutive_ordinals(previous, current):
        if not previous.isdecimal() or not current.isdecimal():
            return False
        try:
            return int(current) == int(previous) + 1
        except ValueError:
            return False

    def is_row_residue(line, anchors):
        box = line.get("bbox")
        if not box or abs(box["x0"] - anchors[0][0]) > 1.5:
            return False
        match = _PANEL_ROW_RESIDUE_RE.fullmatch(line["text"].strip())
        if not match:
            return False
        label = match["label"]
        return (len(label.split()) <= 6 and not any(mark in label for mark in TERMINAL_MARKS)
                and not _PANEL_PARTY_CLAUSE_RE.match(label))

    def is_panel_caption(line):
        caption = line["text"].strip()
        if _CONTINUATION_LINE.search(caption) or _TABLE_PANEL_NOTE_RE.match(caption):
            return False
        _, paren, suffix = caption.rpartition("(")
        if paren and _CONTINUATION_LINE.fullmatch(paren + suffix):
            return False
        return bool(_TABLE_PANEL_TITLE_RE.match(caption)) or not caption.endswith((".", "!", "?", "…"))

    def append_panel(previous, grid, depth, mapping=None):
        extra = (previous["col_count"] - grid["col_count"]) * len(grid["rows"])
        cell_limit = cell_budget.get("limit", config.MAX_PARSE_TABLE_CELLS) if cell_budget is not None else config.MAX_PARSE_TABLE_CELLS
        if cell_budget is not None and cell_budget["used"] + extra > cell_limit:
            return False
        if extra and cell_budget is not None:
            cell_budget["used"] += extra
        previous.setdefault("panel_spans", [dict(previous["span"])]).append(dict(grid["span"]))
        previous["span"]["end"] = grid["span"]["end"]
        for row in grid["rows"][depth:]:
            if extra:
                start = row["span"]["start"]
                padded = [{"col_index": c, "span": {"start": start, "end": start}}
                          for c in range(previous["col_count"])]
                for col, cell in zip(mapping, row["cells"]):
                    padded[col] = {**cell, "col_index": col}
                row["cells"] = padded
            row["row_index"] = len(previous["rows"])
            previous["rows"].append(row)
        return True

    merged = []
    previous_header = None
    previous_anchors = None
    for grid in grids:
        depth = grid.pop("_header_depth", 0)
        col_anchors = grid.pop("_col_anchors", None)
        label_depth = (depth - 1 if depth > 1 and _is_col_index_row_spans(grid["rows"][depth - 1], own_text)
                       else depth)
        signature = header(grid, label_depth) if label_depth else ()
        if signature and not looks_like_header(signature):
            signature = ()
        if merged and previous_anchors and col_anchors:
            previous = merged[-1]
            end_line = bisect_left(line_starts, previous["span"]["end"]) - 1
            start_line = bisect_left(line_starts, grid["span"]["start"])
            gap = node_lines[end_line + 1:start_line]
            end_page = node_lines[end_line]["page_number"]
            start_page = node_lines[start_line]["page_number"]
            repeated = signature and signature == previous_header and len(grid["rows"]) > depth
            first_is_hdr = sum(_matches_geometry_header(lbl) for lbl in header(grid, 1)[0]) >= 2
            mapping = anchor_mapping(previous_anchors, col_anchors) if previous_header and not first_is_hdr else None
            end_box = node_lines[end_line].get("bbox")
            start_box = node_lines[start_line].get("bbox")
            prev_ord = ordinal(previous["rows"][-1])
            next_ord = ordinal(grid["rows"][depth if repeated else 0])
            sequential = consecutive_ordinals(prev_ord, next_ord)
            if start_page == end_page:
                physically_adjacent = (
                    end_box and start_box
                    and start_box["top"] - end_box["bottom"]
                    <= 2 * max(end_box["bottom"] - end_box["top"], start_box["bottom"] - start_box["top"])
                )
                key_label = previous_header[0][0].rstrip(".") if previous_header else ""
                numbering_restarts = (
                    key_label in _TABLE_ORDINAL_HEADERS
                    and next_ord == "1" and prev_ord.isdigit()
                    and (mapping is None or mapping[0] == 0)
                )
                # Ordinal values can repeat across numbered subsections.
                # Business identifiers repeating at a panel boundary signal a restart.
                next_key = next_ord.casefold()
                key_restarts = (
                    repeated and key_label in _TABLE_CODE_HEADERS and next_key and not sequential
                    and any(ordinal(row).casefold() == next_key for row in previous["rows"][1:])
                )
                if not numbering_restarts and not key_restarts:
                    if repeated and len(gap) <= 3 and (gap or physically_adjacent or sequential):
                        other_lines = [line for line in gap if not is_row_residue(line, previous_anchors)]
                        if (len(other_lines) <= 1 and not any(is_panel_caption(line) for line in other_lines)
                                and append_panel(previous, grid, depth)):
                            continue
                    # Consecutive text lines can still sit far apart on the page.
                    if not gap and mapping is not None and physically_adjacent and append_panel(previous, grid, 0, mapping):
                        continue
            elif start_page == end_page + 1:
                gap_on_start_page = all(line["page_number"] == start_page for line in gap)
                has_explicit_marker = gap_on_start_page and len(gap) <= 2 and (
                    any(_CONTINUATION_LINE.search(line["text"].strip()) for line in gap)
                    or start_page in continuation_pages
                )
                has_page_overflow = False
                if not gap:
                    if page_dims:
                        prev_h = page_dims.get(end_page)
                        start_h = page_dims.get(start_page)
                        if prev_h and start_h and end_box and start_box:
                            has_page_overflow = (
                                end_box["bottom"] >= 0.70 * prev_h
                                and start_box["top"] <= 0.25 * start_h
                            )
                    if not has_page_overflow and len(previous["rows"]) >= 2 and len(grid["rows"]) > depth:
                        has_page_overflow = sequential
                if has_explicit_marker or has_page_overflow:
                    if repeated and append_panel(previous, grid, depth):
                        continue
                    if mapping is not None and append_panel(previous, grid, 0, mapping):
                        continue
        merged.append(grid)
        previous_header = signature
        previous_anchors = col_anchors
    return merged


def _detect_table_grids(
    node: dict,
    node_lines: list[dict],
    line_starts: list[int],
    own_text: str,
    source_type: str,
    cell_budget: dict | None,
    *,
    page_local: bool = False,
    scan_grids: dict | None = None,
) -> tuple[list[dict], list[str]]:
    """Conservative PIPE / TAB / PDF_GEOMETRY grid detection with MAX_PARSE_TABLE_CELLS cap (M4 §3).

    page_local: quét OCR giữ ứng viên bảng TAB/PIPE trong từng trang; một dãy dòng bảng kéo qua
    ranh giới trang bị cắt tại đó (cảnh báo OCR_TABLE_PAGE_BOUNDARY do parse_contract gắn theo trang).
    """
    if node["node_type"] not in ("TABLE", "ARTICLE", "CLAUSE", "PARAGRAPH") or len(node_lines) < 2:
        return [], []
    claimed: set[int] = set()
    candidates: list[dict] = []
    n_lines = len(node_lines)

    def same_run_page(start, index):
        return not page_local or node_lines[index]["page_number"] == node_lines[start]["page_number"]

    scan_ambiguous = False
    if page_local:
        # Quét OCR: lưới đã được xác định MỘT lần ở scan_grid_layout (trạng thái cục bộ của lần phân tích,
        # khoá theo đối tượng dòng, không ghi lên layout); dựng lại đúng các lưới đó.
        scan_grids = scan_grids or {}
        ambiguous = scan_grids.get("ambiguous") or frozenset()
        idx = 0
        while idx < n_lines:
            tag = scan_grids.get(id(node_lines[idx]))
            if tag is None:
                idx += 1
                continue
            gid, delimiter = tag
            end = idx
            while end < n_lines and (scan_grids.get(id(node_lines[end])) or (None,))[0] == gid:
                end += 1
            rows_raw = []
            for r_idx in range(idx, end):
                text = node_lines[r_idx]["text"]
                if delimiter == "PIPE":
                    if _is_markdown_separator(text):
                        continue
                    cells = _parse_pipe_row_cells(text, line_starts[r_idx], own_text)
                else:
                    cells = _parse_tab_row_cells(text, line_starts[r_idx], own_text)
                rows_raw.append((r_idx, cells))
            if len(rows_raw) >= 2 and all(c is not None for _, c in rows_raw) and len({len(c) for _, c in rows_raw}) == 1:
                rows = [
                    {
                        "row_index": out_idx,
                        "span": {"start": line_starts[r_idx], "end": line_starts[r_idx] + len(node_lines[r_idx]["text"])},
                        "cells": cells,
                    }
                    for out_idx, (r_idx, cells) in enumerate(rows_raw)
                ]
                candidates.append({
                    "delimiter": delimiter,
                    "span": {"start": rows[0]["span"]["start"], "end": rows[-1]["span"]["end"]},
                    "col_count": len(rows_raw[0][1]),
                    "rows": rows,
                })
                if any(id(node_lines[r_idx]) in ambiguous for r_idx, _ in rows_raw):
                    scan_ambiguous = True
            idx = end

    # Pass 1: PIPE tables (skipping Markdown separator lines inside a pipe run)
    i = 0
    n = 0 if page_local else len(node_lines)
    while i < n:
        if i in claimed or not _UNESCAPED_PIPE.search(node_lines[i]["text"]):
            i += 1
            continue
        run_start = i
        j = i
        while (
            j < n and j not in claimed and _UNESCAPED_PIPE.search(node_lines[j]["text"])
            and same_run_page(run_start, j)
        ):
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
        while j < n and j not in claimed and "\t" in node_lines[j]["text"] and same_run_page(run_start, j):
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
    if source_type == "PDF_DIGITAL" and not page_local:
        for run_idxs, grid in _detect_pdf_geometry_runs(node_lines, line_starts, own_text, claimed):
            if not _is_refused_two_col_grid(grid["rows"], own_text):
                claimed.update(run_idxs)
                candidates.append(grid)

    candidates.sort(key=lambda g: g["span"]["start"])
    accepted: list[dict] = []
    # Lưới quét nằm cạnh dòng tiêu đề thụt TAB bị hạ cấp: ranh giới lưới không chắc chắn -> cần xem tay.
    extra_warnings: list[str] = ["TABLE_REQUIRES_MANUAL_REVIEW"] if scan_ambiguous else []
    prev_end = 0
    cell_limit = cell_budget.get("limit", config.MAX_PARSE_TABLE_CELLS) if cell_budget is not None else config.MAX_PARSE_TABLE_CELLS
    for grid in candidates:
        if grid["span"]["start"] < prev_end:
            continue
        grid_cells = len(grid["rows"]) * grid["col_count"]
        if cell_budget is not None and cell_budget["used"] + grid_cells > cell_limit:
            cell_budget["skipped"] = cell_budget.get("skipped", 0) + 1
            for w in ("TABLE_GRID_TOO_LARGE", "TABLE_REQUIRES_MANUAL_REVIEW"):
                if w not in extra_warnings:
                    extra_warnings.append(w)
            continue
        if cell_budget is not None:
            cell_budget["used"] += grid_cells
        accepted.append(grid)
        prev_end = grid["span"]["end"]
    return accepted, extra_warnings


def _aligned_row_after_page_break(grid, rows, starts):
    previous, last = rows[-2:]
    anchors = grid.get("_col_anchors")
    if (
        not anchors or not last.get("_words")
        or last["page_number"] != previous["page_number"] + 1
        or grid["span"]["end"] != starts[-1] - 1
    ):
        return False
    # A lone row at the start of a new page cannot seed a grid. Its words
    # still need to line up with every column of the preceding grid.
    words = [_word_tuple(word) for word in last["_words"]]
    lefts = sorted(word[1] for word in words)
    rights = sorted(word[2] for word in words)

    def has_edge(edges, x):
        index = bisect_left(edges, x - 1.5)
        return index < len(edges) and edges[index] <= x + 1.5

    return all(has_edge(lefts, x0) or has_edge(rights, x1) for x0, x1 in anchors)


def table_end_positions(content, source_type, *, page_local=False):
    """Find grid-to-prose transitions before assigning the prose to nodes.

    page_local (quét OCR): một dãy dòng bảng không kéo qua ranh giới trang; bảng kết thúc ở cuối
    trang và vị trí đầu trang kế được coi là sau bảng, để nhìn trước tiêu đề không vượt trang.
    """
    ends = set()
    run_start = 0
    last_geometry_row = None
    previous_was_row = False

    def run_is_grid(position):
        rows = content[run_start:position]
        starts = []
        offset = 0
        for row in rows:
            starts.append(offset)
            offset += len(row["text"]) + 1
        own_text = "\n".join(row["text"] for row in rows)
        # This prepass uses spans to find boundaries. The final grid
        # admission below applies the document-wide cell limit.
        grids, _ = _detect_table_grids(
            {"node_type": "CLAUSE"}, rows, starts, own_text, source_type, None,
        )
        return bool(grids and (
            grids[-1]["span"]["end"] == len(own_text)
            or _aligned_row_after_page_break(grids[-1], rows, starts)
        ))

    for position, line in enumerate(content):
        text = line["text"]
        is_row = bool(
            _UNESCAPED_PIPE.search(text) or "\t" in text
            or (source_type == "PDF_DIGITAL" and line.get("_words"))
        )
        if page_local and previous_was_row and line["page_number"] != content[position - 1]["page_number"]:
            # Bảng quét nằm gọn trong một trang: không dùng hàng của trang trước làm bằng chứng cho trang này.
            if position - run_start >= 2 and not is_row and run_is_grid(position):
                ends.add(position)
            run_start = position
        if is_row:
            last_geometry_row = line if source_type == "PDF_DIGITAL" and line.get("_words") else None
            previous_was_row = True
            continue
        previous_was_row = False
        if position - run_start >= 2:
            text = recognition_text(text)
            if numbered_clause(text) or ARTICLE.match(text) or SECTION.match(text):
                if run_is_grid(position):
                    ends.add(position)
            elif last_geometry_row is not None:
                # The extractor omits word boxes for wrapped text in a single cell.
                # Keep indented fragments available to the grid detector, which
                # validates column edges and row pitch before attaching them.
                prior = content[position - 1]
                row_box, box = last_geometry_row["bbox"], line["bbox"]
                if (row_box and box and line["page_number"] == prior["page_number"] == last_geometry_row["page_number"]
                        and line["line_index"] == prior["line_index"] + 1
                        and box["x0"] > row_box["x0"] + INDENT_TOLERANCE):
                    continue
        run_start = position + 1
        last_geometry_row = None
    return ends


def finalize_node(
    node, nodes_by_id, source_type, page_warnings,
    page_median_heights=None, cell_budget=None, page_dims=None, continuation_pages=None,
    page_local_tables=False, scan_grids=None,
):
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
    budget = cell_budget if cell_budget is not None else {"used": 0}
    grids, grid_warnings = _detect_table_grids(
        node, own_lines, line_starts, own_text, source_type, budget, page_local=page_local_tables,
        scan_grids=scan_grids,
    )
    table_grids = _join_pdf_table_panels(
        grids, own_lines, line_starts, own_text, cell_budget=budget,
        page_dims=page_dims,
        continuation_pages=continuation_pages,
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


def _scope_barriers(content, gap_pages) -> frozenset:
    """Vị trí dòng nội dung có trang vật lý bị loại/không chọn nằm giữa nó và dòng trước."""
    gaps = sorted(set(gap_pages or ()))
    if not gaps:
        return frozenset()
    barriers = set()
    for index in range(1, len(content)):
        before, current = content[index - 1]["page_number"], content[index]["page_number"]
        if current > before:
            nearest = bisect_right(gaps, before)
            if nearest < len(gaps) and gaps[nearest] < current:
                barriers.add(index)
    return frozenset(barriers)


def _is_table_row_text(text: str) -> bool:
    return bool(_UNESCAPED_PIPE.search(text) or "\t" in text)


def _is_invisible_only(text: str) -> bool:
    return not recognition_text(text) and "\t" not in text


def _is_markdown_separator(text: str) -> bool:
    return "|" in text and "-" in text and bool(_MD_TABLE_SEP.match(text))


def _is_indented_heading(text: str) -> bool:
    """Dòng thụt đầu dòng bằng TAB nhưng thực chất là Điều/Phần (không có TAB hay | bên trong)."""
    stripped = recognition_text(text)
    if not stripped or "\t" in stripped or _UNESCAPED_PIPE.search(stripped):
        return False
    return is_heading(read_heading(ARTICLE, stripped)) or is_heading(read_heading(SECTION, stripped))


def _run_grid_members(content, run, source_type):
    """Lưới hợp lệ trong một dãy hàng cùng trang theo ĐÚNG bộ phát hiện lưới: [(chỉ số dòng, phân cách)]."""
    rows = [content[i] for i in run]
    starts, offset = [], 0
    for row in rows:
        starts.append(offset)
        offset += len(row["text"]) + 1
    own_text = "\n".join(row["text"] for row in rows)
    grids, _ = _detect_table_grids({"node_type": "CLAUSE"}, rows, starts, own_text, source_type, None)
    spans = sorted(((g["span"]["start"], g["span"]["end"], g["delimiter"]) for g in grids))
    cursor = 0
    members: dict[int, list[int]] = {}
    for i, start in zip(run, starts):
        while cursor < len(spans) and spans[cursor][1] <= start:
            cursor += 1
        if cursor < len(spans) and spans[cursor][0] <= start < spans[cursor][1]:
            members.setdefault(cursor, []).append(i)
    return [(covered, spans[index][2]) for index, covered in members.items() if len(covered) >= 2]


def _build_scan_runs(content, is_row):
    runs, current = [], []
    for i, line in enumerate(content):
        if current and (not is_row[i] or content[current[-1]]["page_number"] != line["page_number"]):
            runs.append(current)
            current = []
        if is_row[i]:
            current.append(i)
    if current:
        runs.append(current)
    return runs


def scan_grid_layout(content, source_type):
    """Bảng quét theo từng trang, xác định MỘT lần trước khi gán node; mọi bước sau chỉ dùng kết quả này.

    Trả về (grid_rows, ends, boundary_pairs, scan_grids): vị trí các dòng thuộc lưới, vị trí dòng nhìn thấy
    đầu tiên sau từng lưới (kể cả đầu trang kế), các cặp (cuối trang p, đầu trang p+1) cùng là lưới hợp lệ
    cùng loại phân cách trên hai trang vật lý liền kề, và `scan_grids` = {id(dòng): (mã lưới, phân cách)}
    là trạng thái cục bộ của lần phân tích (không ghi lên layout của người gọi). Dòng chỉ có ký tự vô hình
    (không TAB) cắt dãy hàng. Một dòng thụt TAB mang dạng Điều/Phần là tiêu đề trừ khi chính bộ phát hiện
    lưới đặt nó cùng một lưới với cả hai dòng liền kề (phân cách và số cột do bộ phát hiện quyết định);
    việc này lặp trên các dãy có ứng viên tới khi ổn định (tối đa 8 lượt, sau đó mọi ứng viên còn lại là
    tiêu đề). Thời gian gần tuyến tính theo số dòng."""
    row_like = [
        _is_table_row_text(line["text"]) and not _is_invisible_only(line["text"]) for line in content
    ]
    candidates = {i for i, line in enumerate(content) if row_like[i] and _is_indented_heading(line["text"])}
    is_row = list(row_like)
    ambiguous: set[int] = set()
    for _ in range(8):
        pending = [run for run in _build_scan_runs(content, is_row) if any(i in candidates for i in run)]
        demoted = False
        for run in pending:
            where = {}
            if len(run) >= 2:
                for number, (covered, _delimiter) in enumerate(_run_grid_members(content, run, source_type)):
                    for i in covered:
                        where[i] = number
            position = {i: k for k, i in enumerate(run)}
            for i in run:
                if i in candidates and is_row[i]:
                    k = position[i]
                    group = where.get(i)
                    interior = (
                        group is not None and 0 < k < len(run) - 1
                        and where.get(run[k - 1]) == group and where.get(run[k + 1]) == group
                    )
                    if not interior:
                        is_row[i] = False
                        demoted = True
                        ambiguous.update(id(content[j]) for j in run)
        if not demoted:
            break
    else:
        for i in candidates:
            is_row[i] = False
            ambiguous.add(id(content[i]))
    runs = _build_scan_runs(content, is_row)
    visible = [i for i, line in enumerate(content) if not _is_invisible_only(line["text"])]
    next_visible = dict(zip(visible, visible[1:]))
    last_visible_on_page, first_visible_on_page = {}, {}
    for i in visible:
        page = content[i]["page_number"]
        first_visible_on_page.setdefault(page, i)
        last_visible_on_page[page] = i
    grid_rows, ends, scan_grids = set(), set(), {}
    first_row, last_row, kind_of = {}, {}, {}
    next_id = 0
    for run in runs:
        if len(run) < 2:
            continue
        position_in_run = {i: k for k, i in enumerate(run)}
        for covered, delimiter in _run_grid_members(content, run, source_type):
            if delimiter == "PIPE":
                # Dải phân cách Markdown (có `|`) ở mép lưới thuộc phạm vi lưới nhưng không phải hàng dữ liệu.
                lead, k = [], position_in_run[covered[0]] - 1
                while k >= 0 and _is_markdown_separator(content[run[k]]["text"]):
                    lead.append(run[k])
                    k -= 1
                k = position_in_run[covered[-1]] + 1
                while k < len(run) and _is_markdown_separator(content[run[k]]["text"]):
                    covered.append(run[k])
                    k += 1
                covered = lead[::-1] + covered
            gid = next_id
            next_id += 1
            for i in covered:
                scan_grids[id(content[i])] = (gid, delimiter)
            grid_rows.update(covered)
            first_row[covered[0]] = gid
            last_row[covered[-1]] = gid
            kind_of[gid] = delimiter
            following = next_visible.get(covered[-1])
            if following is not None:
                ends.add(following)
    pairs = []
    for last, gid in last_row.items():
        following = next_visible.get(last)
        if following is None:
            continue
        page = content[last]["page_number"]
        if content[following]["page_number"] != page + 1 or last_visible_on_page.get(page) != last:
            continue
        other = first_row.get(following)
        if other is not None and first_visible_on_page.get(page + 1) == following and kind_of[gid] == kind_of[other]:
            pairs.append((last, following))
    scan_grids["ambiguous"] = frozenset(ambiguous)
    return frozenset(grid_rows), ends, pairs, scan_grids


def _mark_table_page_boundaries(nodes, content, pairs) -> None:
    """OCR_TABLE_PAGE_BOUNDARY khi lưới cuối trang p và lưới đầu trang p+1 (liền kề vật lý, cùng loại)
    có thể là một bảng tiếp diễn; gắn cho node sở hữu cả hai dòng biên. Trang trống đã xác nhận nằm giữa
    làm hai trang không còn liền kề."""
    owner_of = {id(line): node for node in nodes for line in node["_lines"]}
    eligible = ("TABLE", "ARTICLE", "CLAUSE", "PARAGRAPH")  # same rule as grid emission
    for before, after in pairs:
        owners = [owner_of.get(id(content[position])) for position in (before, after)]
        if all(node is not None and node["node_type"] in eligible for node in owners):
            for node in owners:
                add_warning(node, "OCR_TABLE_PAGE_BOUNDARY")


def parse_contract(layout, page_dims: dict[int, float] | None = None, *, scope: dict | None = None) -> dict:
    # scope (chỉ cho chuyển giao có phạm vi): gap_pages = trang vật lý bị loại/không chọn,
    # scoped = chế độ khối mồ côi + thông báo phạm vi một phần, page_local_tables = bảng quét theo từng trang.
    scope = scope or {}
    scoped = bool(scope.get("scoped"))
    page_local = bool(scope.get("page_local_tables"))
    content = [
        line for line in layout["lines"]
        if not line["masked"] and (line["text"].strip() or (page_local and "\t" in line["text"]))
    ]
    barriers = _scope_barriers(content, scope.get("gap_pages"))
    continuation_pages = {
        line["page_number"]
        for line in layout["lines"]
        if line["text"].strip() and _CONTINUATION_LINE.search(line["text"].strip())
    }
    warnings = []
    nodes = []
    boundary_pairs = []
    scan_grids: dict = {}
    if scoped or any(is_heading(read_heading(ARTICLE, recognition_text(line["text"]))) for line in content):
        if page_local:
            grid_rows, table_ends, boundary_pairs, scan_grids = scan_grid_layout(content, layout["source_type"])
        else:
            grid_rows, boundary_pairs, scan_grids = frozenset(), [], {}
            table_ends = table_end_positions(content, layout["source_type"])
        nodes = build_nodes(content, table_ends, barriers, orphan_mode=scoped, grid_rows=grid_rows)
    structured = any(node["node_type"] == "ARTICLE" for node in nodes) or (
        scoped and any("OCR_SCOPE_PARENT_UNAVAILABLE" in node["warnings"] for node in nodes)
    )
    if not structured:
        nodes = []
        if content:
            cuts = [0, *sorted(barriers), len(content)]
            for number, (start, end) in enumerate(zip(cuts, cuts[1:])):
                paragraph = new_node(nodes, "PARAGRAPH")
                paragraph["_lines"] = content[start:end]
                if number:
                    add_warning(paragraph, "OCR_SCOPE_GAP_CONTINUATION")
            warnings.append("NO_STRUCTURE_DETECTED")
            if scoped:
                warnings.append("OCR_SCOPE_PARTIAL")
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

    from app.engines.budget_tier import resolve_parse_table_cell_budget

    if page_local and nodes:
        _mark_table_page_boundaries(nodes, content, boundary_pairs)
    page_warnings = {page["page_number"]: page["warnings"] for page in layout["page_warnings"]}
    nodes_by_id = {node["node_id"]: node for node in nodes}
    cell_limit = resolve_parse_table_cell_budget(layout["source_type"], layout["page_count"], content)
    cell_budget = {"used": 0, "skipped": 0, "limit": cell_limit}
    result_nodes = [
        finalize_node(
            node, nodes_by_id, layout["source_type"], page_warnings,
            page_median_heights, cell_budget, page_dims=page_dims,
            continuation_pages=continuation_pages, page_local_tables=page_local, scan_grids=scan_grids,
        )
        for node in nodes
    ]
    if cell_budget["skipped"]:
        warnings.append(f'{TABLE_PARSE_BUDGET_WARNING}:{cell_budget["skipped"]}')
    # Strip internal _words geometry helper before returning DocumentStructure.
    clean_lines = [
        {k: v for k, v in line.items() if k != "_words"} if "_words" in line else line
        for line in layout["lines"]
    ]
    needs_review = bool(warnings) or any(node["warnings"] for node in result_nodes) or any(
        warning in REVIEW_PAGE_WARNINGS for page in layout["page_warnings"] for warning in page["warnings"]
    )
    return {**layout, "lines": clean_lines, "nodes": result_nodes, "warnings": warnings, "needs_review": needs_review}


def parse_contract_pages(
    pages, source_type, enable_layout_cleaning=True, edge_zone_ratio=EDGE_ZONE_RATIO, *, scope: dict | None = None,
) -> dict:
    page_dims = {
        p["page_number"]: float(p["height"])
        for p in pages
        if p.get("height") is not None and float(p["height"]) > 0.0
    }
    return parse_contract(
        clean_layout(pages, source_type, enable_layout_cleaning, edge_zone_ratio), page_dims=page_dims, scope=scope,
    )


def parse_contract_text(text) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")
