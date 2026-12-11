"""Đặc trưng thuần Python, fit chung hai phía của cùng tầng đối sánh."""

import math
import re
import unicodedata
from collections import Counter
from itertools import repeat
from operator import mul


_LABEL_PREFIX = re.compile(r"^(?:điều|khoản|mục|phần|chương|phụ\s+lục)\s+", re.I)
_LABEL_TRAIL_PUNCT = re.compile(r"[.):–—\-]+$")
MAX_TITLE_LEVENSHTEIN_WORK = 65_536

# Closed enumerated stopword & scaffold sets shared identically between M3 (F-02) and M7 (Stage 3).
_VI_LEGAL_STOPWORDS = frozenset({
    "bên", "hợp", "đồng", "của", "và", "các", "theo", "quy", "định", "trong",
    "tại", "với", "cho", "về", "là", "có", "này", "đó", "được", "phải", "sẽ",
    "nếu", "khi", "hoặc", "hay", "từ", "đến", "kể", "ngày", "như", "sau",
    "trên", "dưới", "để", "do", "bởi", "một", "những", "mọi", "toàn", "bộ",
    "nội", "dung", "điều", "khoản", "việc", "thực",
})
_VI_LEGAL_SCAFFOLD_PHRASES = (
    "bên a", "bên b", "bên mua", "bên bán", "các bên",
    "chịu trách nhiệm", "có trách nhiệm", "có nghĩa vụ", "có quyền và nghĩa vụ",
    "có quyền", "thực hiện", "cam kết", "bảo đảm", "đảm bảo", "tuân thủ",
    "thỏa thuận", "thống nhất", "liên quan đến", "trong trường hợp",
    "theo quy định", "của hợp đồng", "nội dung hợp đồng",
)
_VI_SCAFFOLD_TOKEN_SEQS = tuple(
    sorted((tuple(phrase.split()) for phrase in _VI_LEGAL_SCAFFOLD_PHRASES), key=len, reverse=True)
)


def distinctive_tokens(text: str) -> list[str]:
    """Strip enumerated legal scaffold phrases on token boundaries and legal stopwords."""
    words = re.findall(r"\w+", content_key(text).lower())
    stripped: list[str] = []
    i = 0
    n = len(words)
    while i < n:
        matched_len = 0
        for seq in _VI_SCAFFOLD_TOKEN_SEQS:
            seq_len = len(seq)
            if i + seq_len <= n and tuple(words[i:i + seq_len]) == seq:
                matched_len = seq_len
                break
        if matched_len:
            i += matched_len
            continue
        if words[i] not in _VI_LEGAL_STOPWORDS:
            stripped.append(words[i])
        i += 1
    return stripped


def fit_distinctive_idf(texts: list[str]) -> tuple[list[dict[str, float]], dict[str, float], float]:
    """Fit distinctive-word TF-IDF vectors, per-word IDF table, and corpus median IDF."""
    token_lists = [distinctive_tokens(t) for t in texts]
    counts = [Counter(toks) for toks in token_lists]
    frequencies: Counter[str] = Counter()
    for row in counts:
        frequencies.update(row.keys())
    n_docs = len(texts)
    idf = {term: 1.0 + math.log((1 + n_docs) / (1 + count)) for term, count in frequencies.items()}
    if idf:
        sorted_idfs = sorted(idf.values())
        mid = len(sorted_idfs) // 2
        median_idf = (
            sorted_idfs[mid]
            if len(sorted_idfs) % 2 == 1
            else (sorted_idfs[mid - 1] + sorted_idfs[mid]) / 2.0
        )
    else:
        median_idf = 0.0
    vectors: list[dict[str, float]] = []
    for row in counts:
        weights = {term: count * idf[term] for term, count in row.items()}
        norm = math.sqrt(math.fsum(value * value for value in weights.values()))
        vectors.append({term: value / norm for term, value in weights.items()} if norm > 0 else {})
    return vectors, idf, median_idf


def content_key(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def canonical_label_key(label: str | None) -> str | None:
    """Canonical label equivalence key kappa(l) (M2-1, SHARED-DATA-MODEL §1.3)."""
    if label is None:
        return None
    cleaned = " ".join(unicodedata.normalize("NFC", label).split()).strip()
    if not cleaned:
        return None
    cleaned = _LABEL_TRAIL_PUNCT.sub("", cleaned).strip()
    token = _LABEL_PREFIX.sub("", cleaned).strip()
    token = _LABEL_TRAIL_PUNCT.sub("", token).strip()
    if not token:
        return None
    return unicodedata.normalize("NFC", token).casefold()


def extract_number_span(own_text: str, number_label: str | None, body_offset: int) -> dict | None:
    """Locate the exact number token nu(label) strictly inside own_text[0:body_offset]."""
    if not number_label or body_offset <= 0:
        return None
    cleaned = " ".join(unicodedata.normalize("NFC", number_label).split()).strip()
    cleaned = _LABEL_TRAIL_PUNCT.sub("", cleaned).strip()
    number_token = _LABEL_PREFIX.sub("", cleaned).strip()
    number_token = _LABEL_TRAIL_PUNCT.sub("", number_token).strip()
    if not number_token:
        return None
    prefix_raw = own_text[:body_offset]
    indices = [i for i, ch in enumerate(prefix_raw) if ch != "\ufeff"]
    if not indices:
        return None
    visible = "".join(prefix_raw[i] for i in indices)
    # Match the full label first so we pick the number token belonging to the label, not a stray char.
    label_words = number_label.split()
    if len(label_words) >= 2:
        label_pat = r"^\s*" + r"\s+".join(re.escape(w) for w in label_words[:-1]) + r"\s+(" + re.escape(number_token) + r")(?![\w]|\.\d)"
        m = re.match(label_pat, visible, re.I)
        if m:
            s_vis, e_vis = m.span(1)
            start = indices[s_vis]
            end = indices[e_vis - 1] + 1
            if 0 <= start < end <= body_offset:
                return {"start": start, "end": end}
    # Fallback: match number token directly inside visible prefix.
    tok_pat = r"(?<!\w)(" + re.escape(number_token) + r")(?![\w]|\.\d)"
    m = re.search(tok_pat, visible, re.I)
    if not m:
        return None
    s_vis, e_vis = m.span(1)
    start = indices[s_vis]
    end = indices[e_vis - 1] + 1
    if 0 <= start < end <= body_offset:
        return {"start": start, "end": end}
    return None


def body_start(text, label):
    if not label:
        return 0, None
    line = text.partition("\n")[0]
    # B1 ignores BOM for recognition. Retain its original index in own_text.
    indices = [i for i, char in enumerate(line) if char != "\ufeff"]
    visible = "".join(line[i] for i in indices)
    pattern = r"^\s*" + r"\s+".join(re.escape(word) for word in label.split())
    match = re.match(pattern + r"(?![\w]|\.\d)\s*(?:[.):–—-]\s*)?", visible)
    if not match or not match.end():
        return 0, "LABEL_NOT_AT_START"
    end = match.end()
    return (indices[end] if end < len(indices) else len(line)), None


def unique_anchors(old_keys, new_keys):
    counts = Counter(old_keys)
    other = Counter(new_keys)
    positions = {key: j for j, key in enumerate(new_keys)}
    def key_length(key):
        return len(" ".join(key).strip()) if isinstance(key, tuple) else len(key)
    return [(i, positions[key]) for i, key in enumerate(old_keys)
            if key_length(key) >= 20 and counts[key] == other[key] == 1]


def word_features(text):
    words = re.findall(r"\w+", text)
    counts = Counter(words)
    counts.update(zip(words, words[1:]))
    return counts


def char_features(text):
    counts = Counter()
    for word in text.split():
        padded = " " + word + " "
        for size in (3, 4):
            for start in range(max(1, len(padded) - size + 1)):
                counts[padded[start:start + size]] += 1
            if len(padded) <= size:
                break
    return counts


def word_features_and_edges(text: str) -> tuple[Counter, str | None, str | None]:
    """Return (word_features Counter, first_word, last_word) for exact subtree summation (M6-1)."""
    words = re.findall(r"\w+", text)
    counts = Counter(words)
    counts.update(zip(words, words[1:]))
    return counts, (words[0] if words else None), (words[-1] if words else None)


def combine_part_word_features(part_infos: list[tuple[Counter, str | None, str | None]]) -> Counter:
    """Bit-exact word_features(joined) from parts, adding boundary bigrams across word-bearing parts ONLY (M6-1)."""
    total: Counter = Counter()
    prev_last: str | None = None
    for counts, first_w, last_w in part_infos:
        total.update(counts)
        if first_w is not None:
            if prev_last is not None:
                total[(prev_last, first_w)] += 1
            prev_last = last_w
    return total


def combine_part_char_features(part_counters: list[Counter]) -> Counter:
    """Bit-exact char_features(joined) as exact plain sum of part char_features (M6-1)."""
    total: Counter = Counter()
    for counts in part_counters:
        total.update(counts)
    return total


def _tfidf_from_counts(counts: list[Counter]) -> tuple[list[dict], dict]:
    frequencies: Counter = Counter()
    for row in counts:
        frequencies.update(row.keys())
    n_docs = len(counts)
    idf = {term: 1 + math.log((1 + n_docs) / (1 + count))
           for term, count in frequencies.items()}
    vectors = []
    for row in counts:
        weights = {term: count * idf[term] for term, count in row.items()}
        norm = math.sqrt(math.fsum(value * value for value in weights.values()))
        vectors.append({term: value / norm for term, value in weights.items()} if norm > 0 else {})
    return vectors, idf


def tfidf(texts, features):
    counts = [features(text) for text in texts]
    vectors, _ = _tfidf_from_counts(counts)
    return vectors


def fit_lexical_with_idf(texts):
    """Fit lexical vectors returning (vectors, word_idf, char_idf) for M6 pruning & M7 unified corpus."""
    keys = [content_key(text).lower() for text in texts]
    w_vecs, w_idf = _tfidf_from_counts([word_features(k) for k in keys])
    c_vecs, c_idf = _tfidf_from_counts([char_features(k) for k in keys])
    return list(zip(keys, w_vecs, c_vecs)), w_idf, c_idf


def project_lexical(text: str, word_idf: dict, char_idf: dict):
    """Project a single text onto pre-fitted (word_idf, char_idf) without refitting (M7 Stage 3)."""
    key = content_key(text).lower()
    w_counts = word_features(key)
    w_weights = {t: c * word_idf[t] for t, c in w_counts.items() if t in word_idf}
    w_norm = math.sqrt(math.fsum(v * v for v in w_weights.values()))
    w_vec = {t: v / w_norm for t, v in w_weights.items()} if w_norm > 0 else {}

    c_counts = char_features(key)
    c_weights = {g: c * char_idf[g] for g, c in c_counts.items() if g in char_idf}
    c_norm = math.sqrt(math.fsum(v * v for v in c_weights.values()))
    c_vec = {g: v / c_norm for g, v in c_weights.items()} if c_norm > 0 else {}
    return key, w_vec, c_vec


def fit_lexical_from_counts(keys: list[str], w_counts: list[Counter], c_counts: list[Counter]):
    """Build exact fit_lexical tuples from precomputed/summed Counters (M6-1)."""
    w_vecs, _ = _tfidf_from_counts(w_counts)
    c_vecs, _ = _tfidf_from_counts(c_counts)
    return list(zip(keys, w_vecs, c_vecs))


def fit_lexical(texts):
    keys = [content_key(text).lower() for text in texts]
    return list(zip(keys, tfidf(keys, word_features), tfidf(keys, char_features)))


def cosine(left, right):
    if len(left) > len(right):
        left, right = right, left
    # These dictionaries already hold unit-normalized sparse vectors. Walk the
    # smaller support, preserving individually rounded products and fsum.
    return min(1.0, math.fsum(map(mul, left.values(), map(right.get, left, repeat(0.0)))))


def lexical_similarity(left, right):
    if left[0] == right[0]:
        return 1.0
    return .60 * cosine(left[1], right[1]) + .40 * cosine(left[2], right[2])


def title_similarity(left, right, one_sided="omit"):
    left, right = (content_key(value or "").lower() for value in (left, right))
    return normalized_title_similarity(left, right, one_sided)


def normalized_title_similarity(left, right, one_sided):
    if not left or not right:
        return {"omit": None, "half": .5, "zero": 0.0}[one_sided] if left or right else None
    if left == right:
        return 1.0
    words, others = set(left.split()), set(right.split())
    jaccard = len(words & others) / len(words | others)
    if len(left) * len(right) > MAX_TITLE_LEVENSHTEIN_WORK:
        return jaccard
    if len(left) > len(right):
        left, right = right, left
    return .5 * jaccard + .5 * (1 - _levenshtein(left, right) / len(right))


def _levenshtein(left, right):
    """Myers bit-vector edit distance. Each bit is a cell in the short dimension."""
    masks = {}
    for index, char in enumerate(left):
        masks[char] = masks.get(char, 0) | (1 << index)
    last = 1 << (len(left) - 1)
    width = (last << 1) - 1
    vertical_up, vertical_down = width, 0
    distance = len(left)
    for char in right:
        equal = masks.get(char, 0)
        vertical = equal | vertical_down
        horizontal = (((equal & vertical_up) + vertical_up) ^ vertical_up) | equal
        horizontal_down = vertical_down | ~(horizontal | vertical_up)
        horizontal_up = vertical_up & horizontal
        distance += bool(horizontal_down & last) - bool(horizontal_up & last)
        horizontal_down = (horizontal_down << 1) | 1
        horizontal_up <<= 1
        vertical_up = (horizontal_up | ~(vertical | horizontal_down)) & width
        vertical_down = horizontal_down & vertical
    return distance


def position_similarity(i, m, j, n):
    a, b = max(m - 1, 1), max(n - 1, 1)
    return 1.0 - abs(i * b - j * a) / (a * b)


def combine_scores(lexical, title, position):
    if title is None:
        if position is None:
            return lexical
        return math.fsum((.65 * lexical, .10 * position)) / .75
    if position is None:
        return math.fsum((.65 * lexical, .25 * title)) / .90
    return math.fsum((.65 * lexical, .25 * title, .10 * position))


# Benign sentence punctuation ONLY — NEVER strip () [] or sign/polarity chars +-−–± (M2-3 / M2-B1).
BENIGN_FORMAT_PUNCT = frozenset(".,;:!?“”‘’\"'")
CHANGE_GUARD_WARNING_CODES = frozenset({
    "UNEXPLAINED_NUMBER_CHANGE",
    "UNEXPLAINED_NEGATION_CHANGE",
})


def _get_field(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def is_polarity_safe_format_only(old_node, new_node, word_changes, deltas, guard_codes) -> bool:
    """Canonical M2-3 / M2-B1 / F-03C predicate shared verbatim by producer and b3-v2 schema validator.

    Body edit is FORMAT_CHANGED iff:
      1. Paired old/new nodes and non-empty word_changes exist,
      2. Non-empty entity_deltas exist and ALL have is_value_changed == False,
      3. Zero change-guard warnings exist,
      4. Every char inside every word_changes span is covered by a non-INHERITED delta entity span
         (including bounded unambiguous money_spelled_raw immediately following char_end per F-03C),
         whitespace, or BENIGN_FORMAT_PUNCT (never stripping parens/brackets/signs).
    """
    if not old_node or not new_node or not word_changes:
        return False
    if not deltas or not all(not _get_field(d, "is_value_changed") for d in deltas):
        return False
    if guard_codes:
        return False
    covered: dict[str, list[tuple[int, int]]] = {"old": [], "new": []}
    for d in deltas:
        for side, node, key in (("old", old_node, "old_entity"), ("new", new_node, "new_entity")):
            ent = _get_field(d, key)
            if ent is not None and _get_field(ent, "evidence_scope") != "INHERITED":
                c_start = _get_field(ent, "char_start")
                c_end = _get_field(ent, "char_end")
                covered[side].append((c_start, c_end))
                spelled = _get_field(ent, "money_spelled_raw")
                if spelled and len(spelled) <= 32 and not _get_field(ent, "is_ambiguous"):
                    node_text = _get_field(node, "own_text", "")
                    idx = node_text.find(spelled, c_end, c_end + 32)
                    if idx >= 0:
                        covered[side].append((idx, idx + len(spelled)))
    for side, node, span_key in (("old", old_node, "old_span"), ("new", new_node, "new_span")):
        text = _get_field(node, "own_text", "")
        spans = covered[side]
        for wc in word_changes:
            sp = _get_field(wc, span_key)
            if sp is None:
                continue
            start = _get_field(sp, "start")
            end = _get_field(sp, "end")
            for idx in range(start, end):
                if any(s <= idx < e for s, e in spans):
                    continue
                ch = text[idx]
                if ch.isspace() or ch in BENIGN_FORMAT_PUNCT:
                    continue
                return False
    return True
