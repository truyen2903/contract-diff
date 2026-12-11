"""Hierarchical alignment. Node IDs are local to their respective document."""

from collections import Counter, defaultdict
import math

from app.core.config import MAX_STRUCTURE_NODES
from app.engines.alignment_budget import AlignmentBudget, AlignmentResultTooLargeError, StructureTooLargeError
from app.engines.assignment import solve_assignment
from app.engines.entity_extractor import extract_entities
from app.engines.similarity import (
    MAX_TITLE_LEVENSHTEIN_WORK,
    body_start,
    canonical_label_key,
    char_features,
    combine_part_char_features,
    combine_part_word_features,
    combine_scores,
    content_key,
    cosine,
    fit_distinctive_idf,
    fit_lexical,
    fit_lexical_from_counts,
    lexical_similarity,
    normalized_title_similarity,
    position_similarity,
    title_similarity,
    unique_anchors,
    word_features_and_edges,
)
from app.engines.text_diff import tokenize_with_spans

_ORIG_LEXICAL_SIMILARITY = lexical_similarity
_ORIG_FIT_LEXICAL = fit_lexical
_ORIG_TITLE_SIMILARITY = title_similarity
_PRUNE_EPS = 1e-12

RECOVERY_ALPHA = 0.25
RECOVERY_LEX_FLOOR = 0.30
RECOVERY_DIST_COSINE_MIN = 0.25
_RECOVERY_ENTITY_TYPES = frozenset({"MONEY", "DURATION", "DATE", "PERCENTAGE"})


ALIGNMENT_CONFIG = {
    "tau_min": .40, "tau_lex_floor": .15, "tau_orphan": .60, "tau_high": .65,
    "delta_margin": .08, "edge_penalty_alpha": 0.0, "one_sided_title": "omit",
    "move_convention": "v2-4.3-zero-based-v1",
}
ARTICLE = "STAGE1_ARTICLE"
LOCAL = "STAGE1_INTRA_CLAUSE"
ORPHAN = "STAGE2_ORPHAN_CLAUSE"
BLOCK = "STAGE1_BLOCK"
ANCHOR = "EXACT_ANCHOR"
BLOCK_TYPES = ("PREAMBLE", "PARAGRAPH", "SIGNATURE", "TABLE")


def validate_config(config):
    if config.keys() != ALIGNMENT_CONFIG.keys():
        raise ValueError("unknown alignment configuration")
    if not (0 <= config["edge_penalty_alpha"] < min(config["tau_min"], config["tau_orphan"])
            and max(config["tau_min"], config["tau_orphan"]) <= 1
            and config["tau_min"] <= config["tau_high"] <= 1
            and 0 <= config["delta_margin"] <= 1 and 0 <= config["tau_lex_floor"] <= 1
            and config["one_sided_title"] in ("omit", "half", "zero")
            and config["move_convention"] == ALIGNMENT_CONFIG["move_convention"]):
        raise ValueError("invalid alignment configuration")


def prepare(nodes, side):
    if len(nodes) > MAX_STRUCTURE_NODES:
        error = StructureTooLargeError(f"{len(nodes)} > {MAX_STRUCTURE_NODES}")
        error.side = side
        raise error
    by_id = {}
    children = defaultdict(list)
    for node in nodes:
        key = node["node_id"]
        kind = node["node_type"]
        if not isinstance(key, str) or not key or key in by_id or kind not in ("ARTICLE", "CLAUSE", *BLOCK_TYPES):
            raise ValueError(f"{side}: invalid node {key}")
        if (kind == "CLAUSE") != (node["parent_id"] is not None):
            raise ValueError(f"{side}: invalid parent of {key}")
        if kind == "CLAUSE":
            children[node["parent_id"]].append(key)
        offset, warning = body_start(node["own_text"], node["number_label"])
        body = node["own_text"][offset:]
        own_key = content_key(body)
        own_key_lower = own_key.lower()
        by_id[key] = {**node, "key": own_key, "own_key": own_key, "own_key_lower": own_key_lower,
                      "key_lower": own_key_lower, "body_offset": offset, "body_warning": warning,
                      "tokens": [t["text"] for t in tokenize_with_spans(body)]}
    for key, node in by_id.items():
        if node["children"] != children.get(key, []):
            raise ValueError(f"{side}: inconsistent children of {key}")
        if node["node_type"] == "CLAUSE":
            parent = by_id.get(node["parent_id"])
            if parent is None or parent["node_type"] != "ARTICLE":
                raise ValueError(f"{side}: dangling clause parent")
        elif node["children"]:
            parts = (node["key"], *(by_id[c]["key"] for c in node["children"]))
            node["anchor_key"] = parts
            node["key"] = content_key(" ".join(parts))
            node["key_lower"] = node["key"].lower()
    return by_id


def weighted_lis(edges, m, n):
    """Exact O(K log K) suffix-max Fenwick Tree weighted LIS bit-identical to O(K^2) DP (M6 §2)."""
    if not edges:
        return set()
    edges = sorted(edges)
    k = len(edges)
    unique_j = sorted({j for _, j, _ in edges})
    num_j = len(unique_j)
    j_to_idx = {j: idx for idx, j in enumerate(unique_j)}
    bit: list[tuple[tuple[int, int, int], int] | None] = [None] * (num_j + 1)
    following: list[int | None] = [None] * k
    best_key = None
    best_r = None
    for r in range(k - 1, -1, -1):
        i, j, weight = edges[r]
        rev_pos = num_j - j_to_idx[j]  # 1-based reversed index; strict suffix j' > j maps to [1 .. rev_pos - 1]
        best_tail = None
        idx = rev_pos - 1
        while idx > 0:
            cand = bit[idx]
            if cand is not None and (best_tail is None or cand > best_tail):
                best_tail = cand
            idx -= idx & -idx
        if best_tail is not None:
            tail_obj, neg_s = best_tail
            following[r] = -neg_s
        else:
            tail_obj = (0, 0, 0)
        obj = (weight + tail_obj[0], 1 + tail_obj[1], tail_obj[2] - abs(i * n - j * m))
        # -r breaks exact objective ties toward the smallest r (earliest old start), matching O(K^2) DP.
        entry = (obj, -r)
        if best_key is None or entry > best_key:
            best_key = entry
            best_r = r
        idx = rev_pos
        while idx <= num_j:
            if bit[idx] is None or entry > bit[idx]:
                bit[idx] = entry
            idx += idx & -idx
    stable = set()
    cur = best_r
    while cur is not None:
        stable.add(edges[cur][:2])
        cur = following[cur]
    return stable


def _push_top3(store: dict[str, list[float]], key: str, value: float) -> None:
    arr = store.setdefault(key, [])
    arr.append(value)
    arr.sort(reverse=True)
    if len(arr) > 3:
        arr.pop()


def _push_top2(store: dict[str, list[float]], key: str, value: float) -> None:
    arr = store.get(key)
    if arr is None:
        store[key] = [value]
    elif len(arr) == 1:
        if value >= arr[0]:
            arr.insert(0, value)
        else:
            arr.append(value)
    elif value > arr[1]:
        if value >= arr[0]:
            arr[1] = arr[0]
            arr[0] = value
        else:
            arr[1] = value


def _rare_term_bounds(left_ids, right_ids, old_vecs, new_vecs):
    """For each channel, bound cosine by common-weight norms when rare supports are disjoint."""
    right_bits = {v: 1 << j for j, v in enumerate(right_ids)}
    left_bounds = {u: [] for u in left_ids}
    right_bounds = {v: [] for v in right_ids}
    for channel in (1, 2):
        counts = Counter()
        for v in right_ids:
            counts.update(new_vecs[v][channel].keys())
        common = {term for term, count in counts.items() if count * 20 > len(right_ids)}
        rare_postings = defaultdict(int)
        for v, bit in right_bits.items():
            vec = new_vecs[v][channel]
            squares = []
            for term, weight in vec.items():
                if term in common:
                    squares.append(weight * weight)
                else:
                    rare_postings[term] |= bit
            right_bounds[v].append(math.sqrt(math.fsum(squares)))
        for u in left_ids:
            vec = old_vecs[u][channel]
            mask = 0
            squares = []
            for term, weight in vec.items():
                if term in common:
                    squares.append(weight * weight)
                elif term in rare_postings:
                    mask |= rare_postings[term]
            left_bounds[u].append((mask, math.sqrt(math.fsum(squares))))
    return left_bounds, right_bounds, right_bits


def prune_candidate_pairs(
    left_ids: list[str],
    right_ids: list[str],
    old_vecs: dict[str, tuple],
    new_vecs: dict[str, tuple],
    tau_lex_floor: float,
    budget: AlignmentBudget,
    stage: str,
    *,
    skip_pairs: set[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """Exact Equal-Key Hash Join + E1/E2 dual-channel Cauchy-Schwarz & U(t) prefix filtering (M6 §2)."""
    skip = skip_pairs or set()
    if not left_ids or not right_ids:
        return []
    if tau_lex_floor <= 0.0:
        return [(u, v) for u in left_ids for v in right_ids if (u, v) not in skip]

    # Step 1: Equal-Key Hash Join BEFORE E2 (guarantees key == "", short keys, and exact copies).
    left_by_key: dict[str, list[str]] = defaultdict(list)
    right_by_key: dict[str, list[str]] = defaultdict(list)
    for u in left_ids:
        left_by_key[old_vecs[u][0]].append(u)
    for v in right_ids:
        right_by_key[new_vecs[v][0]].append(v)

    eq_pair_count = 0
    for k, l_list in left_by_key.items():
        r_list = right_by_key.get(k)
        if r_list:
            eq_pair_count += len(l_list) * len(r_list)
    if skip:
        for u, v in skip:
            if u in old_vecs and v in new_vecs and old_vecs[u][0] == new_vecs[v][0]:
                eq_pair_count = max(0, eq_pair_count - 1)
    remaining_pairs = budget.max_pairs - budget.used.get("pairs", 0)
    if eq_pair_count > remaining_pairs:
        budget.charge("pairs", eq_pair_count, stage)

    # Step 2: Build inverted indices and per-term max weights U_w(t), U_c(g) over right_ids.
    postings_w: dict[object, list[str]] = defaultdict(list)
    max_w: dict[object, float] = {}
    postings_c: dict[str, list[str]] = defaultdict(list)
    max_c: dict[str, float] = {}
    for v in right_ids:
        _, w_v, c_v = new_vecs[v]
        for t, val in w_v.items():
            postings_w[t].append(v)
            prev = max_w.get(t, 0.0)
            if val > prev:
                max_w[t] = val
        for g, val in c_v.items():
            postings_c[g].append(v)
            prev = max_c.get(g, 0.0)
            if val > prev:
                max_c[g] = val

    # Step 3: For each query u, greedily maximize skipped postings in suffix (S_w, S_c)
    # subject to 0.60 * min(||w_u|Sw||_2, sum w_u*U_w) + 0.40 * min(||c_u|Sc||_2, sum c_u*U_c) < tau_lex_floor - eps.
    limit = tau_lex_floor - _PRUNE_EPS
    num_right = len(right_ids)
    right_order = {v: j for j, v in enumerate(right_ids)}
    survivors: list[tuple[str, str]] = []
    cand_by_key: dict[str, list[str]] = {}
    for u in left_ids:
        key_u, w_u, c_u = old_vecs[u]
        cached_ordered = cand_by_key.get(key_u)
        if cached_ordered is not None:
            ordered = cached_ordered
        else:
            cand_u = set(right_by_key.get(key_u, ()))
            if len(cand_u) < num_right:
                w_items = [(len(postings_w[t]), t, wu, max_w[t]) for t, wu in w_u.items() if t in max_w]
                c_items = [(len(postings_c[g]), g, cu, max_c[g]) for g, cu in c_u.items() if g in max_c]
                w_items.sort(key=lambda item: item[0], reverse=True)
                c_items.sort(key=lambda item: item[0], reverse=True)

                sq_w = ub_w = 0.0
                sq_c = ub_c = 0.0
                wi = ci = 0
                nw, nc = len(w_items), len(c_items)
                while wi < nw or ci < nc:
                    # Prefer skipping whichever channel currently has the larger posting list.
                    pick_w = wi < nw and (ci >= nc or w_items[wi][0] >= c_items[ci][0])
                    if pick_w:
                        _, _, wu, uw = w_items[wi]
                        nsq_w = sq_w + wu * wu
                        nub_w = ub_w + wu * uw
                        bound = 0.60 * min(math.sqrt(nsq_w), nub_w) + 0.40 * min(math.sqrt(sq_c), ub_c)
                        if bound < limit:
                            sq_w, ub_w = nsq_w, nub_w
                            wi += 1
                            continue
                        if ci < nc:
                            _, _, cu, uc = c_items[ci]
                            nsq_c = sq_c + cu * cu
                            nub_c = ub_c + cu * uc
                            bound_c = 0.60 * min(math.sqrt(sq_w), ub_w) + 0.40 * min(math.sqrt(nsq_c), nub_c)
                            if bound_c < limit:
                                sq_c, ub_c = nsq_c, nub_c
                                ci += 1
                                continue
                        break
                    else:
                        _, _, cu, uc = c_items[ci]
                        nsq_c = sq_c + cu * cu
                        nub_c = ub_c + cu * uc
                        bound = 0.60 * min(math.sqrt(sq_w), ub_w) + 0.40 * min(math.sqrt(nsq_c), nub_c)
                        if bound < limit:
                            sq_c, ub_c = nsq_c, nub_c
                            ci += 1
                            continue
                        if wi < nw:
                            _, _, wu, uw = w_items[wi]
                            nsq_w = sq_w + wu * wu
                            nub_w = ub_w + wu * uw
                            bound_w = 0.60 * min(math.sqrt(nsq_w), nub_w) + 0.40 * min(math.sqrt(sq_c), ub_c)
                            if bound_w < limit:
                                sq_w, ub_w = nsq_w, nub_w
                                wi += 1
                                continue
                        break

                for k_idx in range(wi, nw):
                    if len(cand_u) == num_right:
                        break
                    plist = postings_w[w_items[k_idx][1]]
                    budget.charge("index_postings", len(plist), stage)
                    cand_u.update(plist)
                for k_idx in range(ci, nc):
                    if len(cand_u) == num_right:
                        break
                    plist = postings_c[c_items[k_idx][1]]
                    budget.charge("index_postings", len(plist), stage)
                    cand_u.update(plist)
            ordered = right_ids if len(cand_u) == num_right else sorted(cand_u, key=right_order.__getitem__)
            if len(left_by_key[key_u]) > 1:
                cand_by_key[key_u] = ordered

        if skip:
            survivors.extend((u, v) for v in ordered if (u, v) not in skip)
        else:
            survivors.extend((u, v) for v in ordered)
    return survivors


class MatchingLevel:
    """One shared corpus per node type. Scores retain the scope in which they were computed."""

    def __init__(self, old, new, config, budget, observe=None, *,
                 leaf_cache=None, all_old=None, all_new=None,
                 enable_pruning=True, enable_e5=True, enable_retained_skip=True):
        self.old, self.new = old, new
        self.config, self.budget = config, budget
        self.observe = observe
        self.leaf_cache = leaf_cache
        self.all_old = all_old if all_old is not None else old
        self.all_new = all_new if all_new is not None else new
        self.enable_pruning = enable_pruning
        self.enable_e5 = enable_e5
        self.enable_retained_skip = enable_retained_skip
        self.old_keys, self.new_keys = list(old), list(new)
        self.left_counts = Counter(n["key"] for n in old.values())
        self.right_counts = Counter(n["key"] for n in new.values())
        self.matches = {}
        self.scores = defaultdict(dict)
        self.reverse = defaultdict(dict)
        self.local_scores = defaultdict(dict)
        self.recovery_gate_pairs = set()
        self.title_pending = set()
        self._lex_by_key_pair = defaultdict(dict)
        self._repeated_keys = None
        self._normalized_titles = {}
        self._title_by_pair = {}
        self.vectors = None
        self.distinctive_cache = None
        self._entity_cats = {}
        self.similarities = {}
        anchors = unique_anchors([n.get("anchor_key", n["key"]) for n in old.values()],
                                 [n.get("anchor_key", n["key"]) for n in new.values()])
        for i, j in anchors:
            u, v = self.old_keys[i], self.new_keys[j]
            self.matches[u] = (v, 1.0, ANCHOR)
            if observe:
                observe("anchor", [u], [v], None)

    def _get_leaf_features(self, side: str, node_id: str, node: dict):
        """Compute per-leaf (word_features, first_w, last_w, char_features) once per unique node (M6-1)."""
        own_key = node.get("own_key", node["key"])
        cache = self.leaf_cache
        cache_key = (side, node_id)
        if cache is not None and cache_key in cache["leaves"]:
            return cache["leaves"][cache_key]
        self.budget.charge("score_work", 4 * len(own_key), "vectorization")
        lowered = node["own_key_lower"] if "own_key_lower" in node else content_key(own_key).lower()
        w_cnt, first_w, last_w = word_features_and_edges(lowered)
        c_cnt = char_features(lowered)
        entry = (w_cnt, first_w, last_w, c_cnt)
        if cache is not None:
            cache["leaves"][cache_key] = entry
        return entry

    def _ensure_vectors(self):
        if self.vectors is not None:
            return
        both_items = [("old", u, n) for u, n in self.old.items()] + [("new", v, n) for v, n in self.new.items()]
        if fit_lexical is not _ORIG_FIT_LEXICAL or self.leaf_cache is None:
            self.budget.charge("score_work", sum(4 * len(n["key"]) for _, _, n in both_items), "vectorization")
            vectors = fit_lexical([n["key"] for _, _, n in both_items])
        else:
            vectors = self._fit_subtree_vectors(both_items)
        split = len(self.old)
        self.vectors = (dict(zip(self.old, vectors[:split])), dict(zip(self.new, vectors[split:])))
        self._repeated_keys = tuple(
            {key for key, count in Counter(vec[0] for vec in side.values()).items() if count > 1}
            for side in self.vectors
        )

    def _fit_subtree_vectors(self, both_items):
        # M6-1 single-pass bit-exact subtree vectorization: charge each leaf body once.
        keys, w_counts, c_counts = [], [], []
        for side, nid, node in both_items:
            keys.append(node["key_lower"] if "key_lower" in node else content_key(node["key"]).lower())
            children = node.get("children") or []
            all_side = self.all_old if side == "old" else self.all_new
            w_cnt, first, last, c_cnt = self._get_leaf_features(side, nid, node)
            if children and node.get("anchor_key") is not None:
                parts = [(w_cnt, first, last, c_cnt)]
                parts.extend(self._get_leaf_features(side, cid, all_side[cid]) for cid in children)
                self.budget.charge("score_work", len(children), "vectorization")
                w_cnt = combine_part_word_features([(w, fw, lw) for w, fw, lw, _ in parts])
                c_cnt = combine_part_char_features([c for _, _, _, c in parts])
            w_counts.append(w_cnt)
            c_counts.append(c_cnt)
        return fit_lexical_from_counts(keys, w_counts, c_counts)

    def _compute_lex(self, u: str, v: str, stage: str, word_cosine: float | None = None) -> float:
        if self.vectors is None:
            self._ensure_vectors()
        key = (u, v)
        cached = self.similarities.get(key)
        if cached is not None:
            return cached[0]
        x, y = self.vectors[0][u], self.vectors[1][v]
        # Node-pair components already cache a score whose keys are both unique.
        # Reserve the second cache for scores reusable by another node pair.
        repeated_left, repeated_right = self._repeated_keys
        cache = None
        if lexical_similarity is _ORIG_LEXICAL_SIMILARITY and (x[0] in repeated_left or y[0] in repeated_right):
            cache = self._lex_by_key_pair[x[0]]
            lex = cache.get(y[0])
            if lex is not None:
                return lex
        work = min(len(x[2]), len(y[2])) + min(len(x[1]), len(y[1]))
        self.budget.charge("score_work", work, stage)
        lex = lexical_similarity(x, y) if word_cosine is None else .60 * word_cosine + .40 * cosine(x[2], y[2])
        if cache is not None:
            cache[y[0]] = lex
        return lex

    def _title_key(self, title):
        try:
            return self._normalized_titles[title]
        except KeyError:
            norm = content_key(title or "").lower()
            self._normalized_titles[title] = norm
            return norm

    def _compute_title(self, u: str, v: str, stage: str, *, charge_work=True):
        a, b = self.old[u]["title"], self.new[v]["title"]
        a_norm, b_norm = self._title_key(a), self._title_key(b)
        if a and b and a != b:
            prod = len(a_norm) * len(b_norm)
            title_work = prod if prod <= MAX_TITLE_LEVENSHTEIN_WORK else (len(a_norm) + len(b_norm))
        else:
            title_work = 0
        if charge_work:
            self.budget.charge("score_work", title_work, stage)
        if title_similarity is not _ORIG_TITLE_SIMILARITY:
            return title_similarity(a, b, self.config["one_sided_title"])
        return self._normalized_title_score(a_norm, b_norm)

    def _normalized_title_score(self, a, b):
        if not a or not b or a == b:
            return normalized_title_similarity(a, b, self.config["one_sided_title"])
        key = (a, b)
        try:
            return self._title_by_pair[key]
        except KeyError:
            value = normalized_title_similarity(a, b, self.config["one_sided_title"])
            self._title_by_pair[key] = value
            return value

    def score(self, u, v, position, stage):
        self._ensure_vectors()
        key = u, v
        if key not in self.similarities or key in self.title_pending:
            lex = self._compute_lex(u, v, stage)
            title = None
            # Below the lexical floor, neither assignment nor confidence uses this pair.
            if lex >= self.config["tau_lex_floor"]:
                title = self._compute_title(u, v, stage)
            self.similarities[key] = lex, title
            self.title_pending.discard(key)
        lex, title = self.similarities[key]
        # Position/threshold scope changes during recovery; cached components do not.
        return combine_scores(lex, title, position), lex

    def _can_prune(self) -> bool:
        return (
            self.enable_pruning
            and self.config["tau_lex_floor"] > 0
            and lexical_similarity is _ORIG_LEXICAL_SIMILARITY
            and "score" not in self.__dict__
        )

    def _block_article_candidates(self, candidates, left, right, old_pos, new_pos, threshold):
        """Score seeds, then yield the residual pairs that still need full lexical scores."""
        left_titles = {u: self._title_key(self.old[u]["title"]) for u in left}
        right_titles = {v: self._title_key(self.new[v]["title"]) for v in right}
        title_counts = Counter(right_titles.values())
        n_left, n_right = len(left), len(right)
        band = max(4, min(16, n_right // 20))
        anchor_left = set(self.matches)
        anchor_right = {v for v, _, _ in self.matches.values()}
        top_left, top_right = {}, {}
        seeds, residue = [], []
        floor = self.config["tau_lex_floor"]
        mode = self.config["one_sided_title"]
        old_vecs, new_vecs = self.vectors
        repeated_left, repeated_right = self._repeated_keys

        # Admit the optional pass against an estimate of avoidable character
        # scoring. Repeated/equal keys receive no credit for cached/no-op work.
        savings_limit = 0
        for pair in candidates:
            u, v = pair
            i, j = old_pos[u], new_pos[v]
            title = left_titles[u]
            same_rare_title = title and title == right_titles[v] and title_counts[title] <= band
            if same_rare_title or abs(i * (n_right - 1) - j * (n_left - 1)) <= band * (n_left - 1):
                seeds.append(pair)
            else:
                residue.append(pair)
                a, _, x = old_vecs[u]
                b, _, y = new_vecs[v]
                if a != b and a not in repeated_left and b not in repeated_right:
                    savings_limit += min(len(x), len(y))

        titles = set(left_titles.values()).union(right_titles.values())
        work = len(candidates)
        bound_work = sum(map(len, titles)) + 6 * len(residue)
        bound_work += sum(len(old_vecs[u][1]) + len(old_vecs[u][2]) for u in left)
        bound_work += 2 * sum(len(new_vecs[v][1]) + len(new_vecs[v][2]) for v in right)
        if not seeds or not residue or work + bound_work > savings_limit:
            yield from ((u, v, None) for u, v in candidates)
            return

        for u, v in seeds:
            lex = self._compute_lex(u, v, ARTICLE)
            a, b = left_titles[u], right_titles[v]
            self.similarities[u, v] = lex, None
            if lex < floor:
                continue
            old_title, new_title = self.old[u]["title"], self.new[v]["title"]
            if old_title and new_title and old_title != new_title:
                # E5 still decides whether this pair incurs a title charge,
                # including when the optional pass falls back at this seed.
                self.title_pending.add((u, v))
            if a and b and a != b and (a, b) not in self._title_by_pair:
                cost = len(a) + len(b)
                if work + cost + bound_work > savings_limit:
                    self.budget.prune_work += work
                    yield from ((u, v, None) for u, v in candidates)
                    return
                work += cost
            title = self._normalized_title_score(a, b)
            if (u, v) not in self.title_pending:
                self.similarities[u, v] = lex, title
            pos = position_similarity(old_pos[u], n_left, new_pos[v], n_right)
            score = combine_scores(lex, title, pos)
            self.scores[u][v] = self.reverse[v][u] = (score, True, threshold, ARTICLE)
            _push_top3(top_left, u, score)
            _push_top3(top_right, v, score)

        work += bound_work
        left_bounds, right_bounds, right_bits = _rare_term_bounds(left, right, old_vecs, new_vecs)
        title_words = {title: set(title.split()) for title in titles}
        unresolved = []
        omitted = []
        refined_omissions = []
        for pair in residue:
            u, v = pair
            old_key, old_word, _ = old_vecs[u]
            new_key, new_word, _ = new_vecs[v]
            # Equal keys bypass vector cosine. For other pairs with disjoint rare
            # support, only common terms contribute and Cauchy–Schwarz applies.
            word_cosine = None
            word_upper = char_upper = 1.0
            lex = 1.0
            if old_key != new_key:
                (word_mask, word_norm), (char_mask, char_norm) = left_bounds[u]
                right_word_norm, right_char_norm = right_bounds[v]
                bit = right_bits[v]
                word_upper = 1.0 if word_mask & bit else word_norm * right_word_norm
                char_upper = 1.0 if char_mask & bit else char_norm * right_char_norm
                lex = .60 * word_upper + .40 * char_upper
            if lex + _PRUNE_EPS < floor:
                omitted.append(pair)
                continue

            fixed_u, fixed_v = u in anchor_left, v in anchor_right
            # A free endpoint may lose one alternative to its chosen partner.
            # Anchor diagonals were excluded before seeding, so two suffice there.
            left_scores, right_scores = top_left.get(u, ()), top_right.get(v, ())
            left_needed, right_needed = 2 if fixed_u else 3, 2 if fixed_v else 3
            if len(left_scores) >= left_needed and len(right_scores) >= right_needed:
                a, b = left_titles[u], right_titles[v]
                if a == b or not a or not b:
                    title = normalized_title_similarity(a, b, mode)
                else:
                    title = self._title_by_pair.get((a, b))
                    if title is None:
                        words, other = title_words[a], title_words[b]
                        cost = min(len(words), len(other))
                        if work + cost > savings_limit:
                            unresolved.append((u, v, None))
                            continue
                        work += cost
                        shared = len(words & other)
                        title = shared / (len(words) + len(other) - shared)
                        if len(a) * len(b) <= MAX_TITLE_LEVENSHTEIN_WORK:
                            # Edit distance is at least the difference in length.
                            title = .5 * title + .5 * min(len(a), len(b)) / max(len(a), len(b))
                pos = position_similarity(old_pos[u], n_left, new_pos[v], n_right)
                cutoff = min(left_scores[left_needed - 1], right_scores[right_needed - 1])
                if not fixed_u and not fixed_v:
                    cutoff = min(cutoff, threshold)
                if combine_scores(lex, title, pos) + _PRUNE_EPS < cutoff:
                    omitted.append(pair)
                    continue
                # For unique key pairs the reference always pays for this
                # cosine. Reuse it for full scoring, even if the plan falls back.
                if (
                    old_key != new_key
                    and old_key not in repeated_left and new_key not in repeated_right
                    and combine_scores(.40 * char_upper, title, pos) < cutoff
                ):
                    word_cosine = cosine(old_word, new_word)
                    lex = .60 * word_cosine + .40 * char_upper
                    if lex + _PRUNE_EPS < floor or combine_scores(lex, title, pos) + _PRUNE_EPS < cutoff:
                        omitted.append(pair)
                        refined_omissions.append((pair, word_cosine))
                        continue
            unresolved.append((u, v, word_cosine))

        self.budget.prune_work += work
        saved = 0
        for u, v in omitted:
            a, _, x = old_vecs[u]
            b, _, y = new_vecs[v]
            if a != b and a not in repeated_left and b not in repeated_right:
                saved += min(len(x), len(y))
        if saved < work:
            word_scores = dict(refined_omissions)
            word_scores.update(((u, v), word) for u, v, word in unresolved if word is not None)
            yield from ((u, v, word_scores.get((u, v))) for u, v in candidates)
            return

        yield from ((u, v, None) for u, v in seeds)
        yield from unresolved

        # Charge the lexical work the pre-T13 scorer would book for these pairs.
        # A repeated key pair shares one charge with any evaluated occurrence.
        skipped_work = 0
        charged_keys = set()
        for u, v in omitted:
            a, xw, xc = old_vecs[u]
            b, yw, yc = new_vecs[v]
            if a in repeated_left or b in repeated_right:
                if b in self._lex_by_key_pair.get(a, ()) or (a, b) in charged_keys:
                    continue
                charged_keys.add((a, b))
            skipped_work += min(len(xw), len(yw)) + min(len(xc), len(yc))
        self.budget.charge("score_work", skipped_work, ARTICLE)

    def assign(self, left, right, stage):
        if not left or not right:
            return
        fixed_new = {v for v, _, _ in self.matches.values()}
        free_left = [u for u in left if u not in self.matches]
        free_right = [v for v in right if v not in fixed_new]
        if self.observe:
            self.observe("structure", free_left, free_right, None)
        cfg = self.config
        old_pos = {u: i for i, u in enumerate(left)}
        new_pos = {v: j for j, v in enumerate(right)}
        threshold = cfg["tau_orphan"] if stage == ORPHAN else cfg["tau_min"]

        use_pruning = self._can_prune()
        blocked_candidates = None
        if use_pruning:
            # Preflight dense equal-key check before vectorization only when huge duplicate sets exist
            left_by_raw = Counter(
                self.old[u]["key_lower"] if "key_lower" in self.old[u] else self.old[u]["key"].lower()
                for u in left
            )
            right_by_raw = Counter(
                self.new[v]["key_lower"] if "key_lower" in self.new[v] else self.new[v]["key"].lower()
                for v in right
            )
            raw_eq = sum(c * right_by_raw[k] for k, c in left_by_raw.items() if k in right_by_raw)
            if raw_eq > self.budget.max_pairs - self.budget.used.get("pairs", 0):
                self.budget.charge("pairs", raw_eq, stage)
            self._ensure_vectors()
            # E3: skip self-matched exact anchor diagonal (alternatives() excludes partner anyway).
            skip_self = {(u, self.matches[u][0]) for u in left if u in self.matches and self.matches[u][2] == ANCHOR}
            candidate_pairs = prune_candidate_pairs(
                left, right, self.vectors[0], self.vectors[1],
                cfg["tau_lex_floor"], self.budget, stage, skip_pairs=skip_self,
            )
            uncached = [
                pair for pair in candidate_pairs
                if not (pair[1] in self.scores[pair[0]]
                        and (stage != ORPHAN or self.scores[pair[0]][pair[1]][3] == ORPHAN))
            ]
            del candidate_pairs
            # Article assignment has one positional scope and no later recovery
            # pass that needs its local scores on another scale.
            self.budget.charge("pairs", len(uncached), stage)
            if (stage == ARTICLE and min(len(left), len(right)) >= 64 and self.enable_e5
                    and self.observe is None and title_similarity is _ORIG_TITLE_SIMILARITY
                    and fit_lexical is _ORIG_FIT_LEXICAL
                    and all(match[2] == ANCHOR for match in self.matches.values())
                    and not any(self.scores[u] for u in left)):
                blocked_candidates = self._block_article_candidates(uncached, left, right, old_pos, new_pos, threshold)
        else:
            right_ids = set(right)
            cached = sum(
                sum(1 for v in right_ids.intersection(self.scores[u])
                    if self.scores[u][v][3] == stage)
                for u in left
            )
            self.budget.charge("pairs", len(left) * len(right) - cached, stage)
            uncached = [
                (u, v) for u in left for v in right
                if not (v in self.scores[u] and (stage != ORPHAN or self.scores[u][v][3] == ORPHAN))
            ]

        if use_pruning and self.enable_e5 and uncached:
            # E5 restated 3-condition exact title skip (M6-2): evaluate in descending UB order.
            anchor_left = {u for u in left if u in self.matches and self.matches[u][2] == ANCHOR}
            anchor_right = {self.matches[u][0] for u in anchor_left}
            pending_scored = []
            scoring = blocked_candidates if blocked_candidates is not None else ((u, v, None) for u, v in uncached)
            for u, v, word_cosine in scoring:
                i, j = old_pos[u], new_pos[v]
                pos = None if stage == ORPHAN else position_similarity(i, len(left), j, len(right))
                lex = self._compute_lex(u, v, stage, word_cosine)
                if lex < cfg["tau_lex_floor"]:
                    self.similarities.setdefault((u, v), (lex, None))
                    score = combine_scores(lex, None, pos)
                    entry = (score, False, threshold, stage)
                    self.scores[u][v] = self.reverse[v][u] = entry
                    if stage == LOCAL:
                        self.local_scores[u][v] = (score, lex)
                    continue
                a, b = self.old[u]["title"], self.new[v]["title"]
                needs_heavy_title = bool(a and b and a != b) and (
                    (u, v) not in self.similarities or (u, v) in self.title_pending
                )
                if needs_heavy_title:
                    ub = combine_scores(lex, 1.0, pos)
                else:
                    t_val = (
                        self.similarities[(u, v)][1]
                        if (u, v) in self.similarities and (u, v) not in self.title_pending
                        else title_similarity(a, b, cfg["one_sided_title"])
                    )
                    ub = combine_scores(lex, t_val, pos)
                pending_scored.append((ub, u, v, pos, lex, needs_heavy_title))
            pending_scored.sort(key=lambda item: (-item[0], item[1], item[2]))
            top3_u: dict[str, list[float]] = {}
            top3_v: dict[str, list[float]] = {}
            for u in left:
                for v_existing, (sc, elig, _, _) in self.scores[u].items():
                    if elig:
                        sim = self.similarities.get((u, v_existing))
                        sc_min = sc
                        if blocked_candidates is None and sim is not None:
                            sc_min = min(sc, combine_scores(sim[0], sim[1], None))
                        _push_top3(top3_u, u, sc_min)
                        _push_top3(top3_v, v_existing, sc_min)
            for ub, u, v, pos, lex, needs_heavy_title in pending_scored:
                tu = top3_u.get(u, ())
                tv = top3_v.get(v, ())
                cannot_match = (ub < threshold) or (u in anchor_left) or (v in anchor_right)
                need_u = 2 if u in anchor_left else 3
                need_v = 2 if v in anchor_right else 3
                if (
                    needs_heavy_title
                    and cannot_match
                    and len(tu) >= need_u and tu[need_u - 1] > ub
                    and len(tv) >= need_v and tv[need_v - 1] > ub
                ):
                    self.title_pending.add((u, v))
                    self.similarities[(u, v)] = (lex, None)
                    continue
                if (u, v) not in self.similarities or (u, v) in self.title_pending:
                    # The old E5 implementation could use the higher of two
                    # anchor witnesses as its cutoff. An exact title required
                    # by the corrected cutoff may therefore have been free
                    # in the reference. Charge only when even that cutoff
                    # could not have skipped this pair.
                    reference_could_skip = (
                        needs_heavy_title and cannot_match
                        and len(tu) >= need_u and tu[0 if need_u == 2 else 2] > ub
                        and len(tv) >= need_v and tv[0 if need_v == 2 else 2] > ub
                    )
                    title = self._compute_title(u, v, stage, charge_work=not reference_could_skip)
                    self.similarities[(u, v)] = (lex, title)
                    self.title_pending.discard((u, v))
                else:
                    title = self.similarities[(u, v)][1]
                score = combine_scores(lex, title, pos)
                entry = (score, True, threshold, stage)
                seeded = blocked_candidates is not None and v in self.scores[u]
                self.scores[u][v] = self.reverse[v][u] = entry
                if stage == LOCAL:
                    self.local_scores[u][v] = (score, lex)
                if seeded:
                    continue
                sc_min = min(score, combine_scores(lex, title, None)) if stage == LOCAL else score
                _push_top3(top3_u, u, sc_min)
                _push_top3(top3_v, v, sc_min)
        else:
            for u, v in uncached:
                i, j = old_pos[u], new_pos[v]
                position = None if stage == ORPHAN else position_similarity(i, len(left), j, len(right))
                score, lex = self.score(u, v, position, stage)
                entry = (score, lex >= cfg["tau_lex_floor"], threshold, stage)
                self.scores[u][v] = self.reverse[v][u] = entry
                if stage == LOCAL:
                    self.local_scores[u][v] = (score, lex)

        matrix = []
        for u in free_left:
            row = []
            u_scores = self.scores[u]
            for v in free_right:
                entry = u_scores.get(v)
                if entry is None:
                    row.append(None)
                else:
                    score, eligible, thr, _ = entry
                    row.append(score if eligible and score >= thr else None)
            matrix.append(row)
        if stage == ORPHAN:
            old_pos = {u: i for i, u in enumerate(self.old_keys)}
            new_pos = {v: j for j, v in enumerate(self.new_keys)}
        pairs = solve_assignment(matrix, min(cfg["tau_min"], cfg["tau_orphan"]), cfg["edge_penalty_alpha"],
                                 old_pos=[old_pos[u] for u in free_left], new_pos=[new_pos[v] for v in free_right],
                                 scope=(len(old_pos), len(new_pos)), old_keys=[self.old[u]["key"] for u in free_left],
                                 new_keys=[self.new[v]["key"] for v in free_right], budget=self.budget, stage=stage)
        if self.observe:
            self.observe("scored", free_left, free_right, self.scores)
        for i, j in pairs:
            u, v = free_left[i], free_right[j]
            score, _, _, selected_stage = self.scores[u][v]
            self.matches[u] = (v, score, selected_stage)

    def recover_numbered_forms(self):
        # Local import because table row alignment uses this module's LIS.
        from app.engines.table_diff import _pair_grids, numbered_form_caption

        def by_caption(nodes):
            captions = defaultdict(list)
            for idx, node in nodes.items():
                caption = numbered_form_caption(node, self.budget)
                if caption:
                    captions[caption].append(idx)
            return captions

        used_new = {v for v, _, _ in self.matches.values()}
        old_by_caption = by_caption(self.old)
        if not old_by_caption:
            return
        new_by_caption = by_caption(self.new)
        for caption, old_ids in old_by_caption.items():
            new_ids = new_by_caption.get(caption, ())
            if len(old_ids) == len(new_ids) == 1:
                u, v = old_ids[0], new_ids[0]
                if u not in self.matches and v not in used_new and _pair_grids(self.old[u], self.new[v], self.budget):
                    score, _ = self.score(u, v, None, BLOCK)
                    self.matches[u] = (v, score, BLOCK)
                    self.recovery_gate_pairs.add((u, v))

    def alternatives(self, u, v):
        candidates = []
        for side, options, partner in (("new", self.scores.get(u, {}), v),
                                       ("old", self.reverse.get(v, {}), u)):
            for other, (score, eligible, threshold, _) in options.items():
                if other == partner or not eligible:
                    continue
                if (u is None or v is None) and score < threshold - self.config["delta_margin"]:
                    continue
                candidates.append({"candidate_side": side, "node_id": other, "score": score})
        return sorted(candidates, key=lambda c: (-c["score"], c["candidate_side"], c["node_id"]))[:2]

    def _distinctive_data(self):
        if self.distinctive_cache is None:
            both = [*self.old.values(), *self.new.values()]
            vectors, idf, median_idf = fit_distinctive_idf([n["key"] for n in both])
            split = len(self.old)
            self.distinctive_cache = (
                dict(zip(self.old, vectors[:split])),
                dict(zip(self.new, vectors[split:])),
                idf,
                median_idf,
            )
        return self.distinctive_cache

    def _node_entity_categories(self, side: str, node_id: str) -> set[str]:
        cache_key = (side, node_id)
        if cache_key not in self._entity_cats:
            node = self.old[node_id] if side == "old" else self.new[node_id]
            text = node.get("own_text")
            if text is None:
                text = node["key"]
            stub = {
                "node_id": node_id,
                "own_text": text,
                "body_offset": node.get("body_offset", 0),
                "source_segments": [],
            }
            try:
                ents = extract_entities(stub, None)
            except AlignmentResultTooLargeError:
                ents = []
            self._entity_cats[cache_key] = {
                e["signal_type"] for e in ents if e.get("signal_type") in _RECOVERY_ENTITY_TYPES
            }
        return self._entity_cats[cache_key]

    def _passes_recovery_gate(self, u: str, v: str, s_local: float, lex: float) -> bool:
        """M3 §1.2 Discriminative Multi-Evidence Gate for same-parent pairs with lex < tau_orphan."""
        if s_local < self.config["tau_min"] or lex < RECOVERY_LEX_FLOOR:
            return False
        old_vecs, new_vecs, idf, median_idf = self._distinctive_data()
        vec_u = old_vecs[u]
        vec_v = new_vecs[v]
        shared = set(vec_u.keys()) & set(vec_v.keys())
        if len(shared) < 2:
            return False
        if cosine(vec_u, vec_v) < RECOVERY_DIST_COSINE_MIN:
            return False
        if any(idf[w] >= median_idf for w in shared):
            return True
        return bool(self._node_entity_categories("old", u) & self._node_entity_categories("new", v))

    def _is_same_parent(self, u: str, v: str, parents: dict[str, str] | None) -> bool:
        if parents is not None:
            pu = self.old[u].get("parent_id")
            pv = self.new[v].get("parent_id")
            return pu is not None and parents.get(pu) == pv and v in self.local_scores.get(u, {})
        return v in self.local_scores.get(u, {})

    def _score_retained_competition(self, left_ids: list[str], right_ids: list[str]) -> None:
        if not left_ids or not right_ids:
            return
        cfg = self.config
        use_pruning = self._can_prune()
        if use_pruning:
            self._ensure_vectors()
            candidates = prune_candidate_pairs(
                left_ids, right_ids, self.vectors[0], self.vectors[1],
                cfg["tau_lex_floor"], self.budget, ORPHAN,
            )
            uncached = [
                (u, v) for u, v in candidates
                if not (v in self.scores[u] and self.scores[u][v][3] == ORPHAN)
            ]
            self.budget.charge("pairs", len(uncached), ORPHAN)
        else:
            right_set = set(right_ids)
            cached = sum(
                sum(1 for v in right_set.intersection(self.scores[u]) if self.scores[u][v][3] == ORPHAN)
                for u in left_ids
            )
            self.budget.charge("pairs", len(left_ids) * len(right_ids) - cached, ORPHAN)
            uncached = [
                (u, v) for u in left_ids for v in right_ids
                if not (v in self.scores[u] and self.scores[u][v][3] == ORPHAN)
            ]
        if (
            use_pruning
            and self.enable_e5
            and self.enable_retained_skip
            and uncached
            and self.observe is None
            and title_similarity is _ORIG_TITLE_SIMILARITY
        ):
            partner_u = {u: m[0] for u, m in self.matches.items()}
            partner_v = {v: u for u, v in partner_u.items()}
            left_set = set(left_ids)
            right_set = set(right_ids)
            top2_u: dict[str, list[float]] = {}
            top2_v: dict[str, list[float]] = {}
            for u in left_ids:
                pu = partner_u.get(u)
                for other, (sc, elig, _, stg) in self.scores[u].items():
                    if elig and other != pu and (other not in right_set or stg == ORPHAN):
                        _push_top2(top2_u, u, sc)
            for v in right_ids:
                pv = partner_v.get(v)
                for other, (sc, elig, _, stg) in self.reverse[v].items():
                    if elig and other != pv and (other not in left_set or stg == ORPHAN):
                        _push_top2(top2_v, v, sc)
            unmatched_floor = cfg["tau_orphan"] - cfg["delta_margin"]
            floor_lex = cfg["tau_lex_floor"]
            tau_orphan = cfg["tau_orphan"]
            old_vecs, new_vecs = self.vectors
            repeated_left, repeated_right = self._repeated_keys
            for u, v in uncached:
                tu = top2_u.get(u)
                tv = top2_v.get(v)
                cu = (tu[1] if tu and len(tu) >= 2 else 0.0) if u in partner_u else max(
                    unmatched_floor, tu[1] if tu and len(tu) >= 2 else 0.0,
                )
                cv = (tv[1] if tv and len(tv) >= 2 else 0.0) if v in partner_v else max(
                    unmatched_floor, tv[1] if tv and len(tv) >= 2 else 0.0,
                )
                cutoff = cu if cu < cv else cv
                if (
                    cutoff > 0.40 + _PRUNE_EPS
                    and v not in self.scores[u]
                    and (u, v) not in self.similarities
                    and not self.old[u]["title"]
                    and not self.new[v]["title"]
                ):
                    x, y = old_vecs[u], new_vecs[v]
                    if x[0] != y[0] and x[0] not in repeated_left and y[0] not in repeated_right:
                        work = min(len(x[2]), len(y[2])) + min(len(x[1]), len(y[1]))
                        self.budget.charge("score_work", work, ORPHAN)
                        word_cos = cosine(x[1], y[1])
                        if 0.60 * word_cos + 0.40 + _PRUNE_EPS < cutoff:
                            continue
                        lex = 0.60 * word_cos + 0.40 * cosine(x[2], y[2])
                        self.similarities[(u, v)] = (lex, None)
                        elig = lex >= floor_lex
                        entry = (lex, elig, tau_orphan, ORPHAN)
                        self.scores[u][v] = self.reverse[v][u] = entry
                        if elig:
                            _push_top2(top2_u, u, lex)
                            _push_top2(top2_v, v, lex)
                        continue
                score, lex = self.score(u, v, None, ORPHAN)
                elig = lex >= floor_lex
                entry = (score, elig, tau_orphan, ORPHAN)
                self.scores[u][v] = self.reverse[v][u] = entry
                if elig:
                    _push_top2(top2_u, u, score)
                    _push_top2(top2_v, v, score)
            return
        for u, v in uncached:
            score, lex = self.score(u, v, None, ORPHAN)
            entry = (score, lex >= cfg["tau_lex_floor"], cfg["tau_orphan"], ORPHAN)
            self.scores[u][v] = self.reverse[v][u] = entry

    def recover(self, parents=None):
        """M3 §1.1 Single-pass unified recovery over (left, right) with alpha_rec = 0.25 and M6 pruning."""
        for u, (v, score, stage) in list(self.matches.items()):
            if stage != LOCAL:
                continue
            alternatives = self.alternatives(u, v)
            runner_up = alternatives[0]["score"] if alternatives else 0
            if score < self.config["tau_high"] or score - runner_up < self.config["delta_margin"]:
                del self.matches[u]
        fixed_new = {v for v, _, _ in self.matches.values()}
        left = [u for u in self.old if u not in self.matches]
        right = [v for v in self.new if v not in fixed_new]
        fixed_old = list(self.matches)
        cfg = self.config
        if left and right:
            if self.observe:
                self.observe("structure", left, right, None)
            use_pruning = self._can_prune()
            if use_pruning:
                self._ensure_vectors()
                pruned_list = prune_candidate_pairs(
                    left, right, self.vectors[0], self.vectors[1],
                    cfg["tau_lex_floor"], self.budget, ORPHAN,
                )
                candidate_set = set(pruned_list)
                # Always retain same-parent local pairs so F-02 recovery gate evaluates every local pair.
                right_set = set(right)
                for u in left:
                    for v in right_set.intersection(self.local_scores.get(u, ())):
                        candidate_set.add((u, v))
                uncached_count = sum(
                    1 for u, v in candidate_set
                    if not (v in self.scores[u] and self.scores[u][v][3] == ORPHAN)
                )
                self.budget.charge("pairs", uncached_count, ORPHAN)
            else:
                right_set = set(right)
                cached = sum(
                    sum(1 for v in right_set.intersection(self.scores[u]) if self.scores[u][v][3] == ORPHAN)
                    for u in left
                )
                self.budget.charge("pairs", len(left) * len(right) - cached, ORPHAN)
                candidate_set = None

            matrix = []
            meta = {}
            for u in left:
                row = []
                for v in right:
                    if candidate_set is not None and (u, v) not in candidate_set:
                        row.append(None)
                        continue
                    score_orphan, lex = self.score(u, v, None, ORPHAN)
                    same_parent = self._is_same_parent(u, v, parents)
                    if same_parent:
                        s_local, _ = self.local_scores[u][v]
                        if lex >= cfg["tau_orphan"]:
                            s_val = score_orphan
                            entry = (s_val, lex >= cfg["tau_lex_floor"], cfg["tau_orphan"], LOCAL)
                            self.scores[u][v] = self.reverse[v][u] = entry
                            row.append(s_val if lex >= cfg["tau_lex_floor"] and s_val >= cfg["tau_orphan"] else None)
                            meta[(u, v)] = (s_val, LOCAL, False)
                        elif self._passes_recovery_gate(u, v, s_local, lex):
                            s_val = min(s_local, cfg["tau_orphan"])
                            entry = (s_val, True, cfg["tau_min"], LOCAL)
                            self.scores[u][v] = self.reverse[v][u] = entry
                            row.append(s_val)
                            meta[(u, v)] = (s_val, LOCAL, True)
                        else:
                            entry = (score_orphan, lex >= cfg["tau_lex_floor"], cfg["tau_orphan"], ORPHAN)
                            self.scores[u][v] = self.reverse[v][u] = entry
                            row.append(None)
                    else:
                        entry = (score_orphan, lex >= cfg["tau_lex_floor"], cfg["tau_orphan"], ORPHAN)
                        self.scores[u][v] = self.reverse[v][u] = entry
                        if lex >= cfg["tau_lex_floor"] and score_orphan >= cfg["tau_orphan"]:
                            row.append(score_orphan)
                            meta[(u, v)] = (score_orphan, ORPHAN, False)
                        else:
                            row.append(None)
                matrix.append(row)
            old_pos = {u: i for i, u in enumerate(self.old_keys)}
            new_pos = {v: j for j, v in enumerate(self.new_keys)}
            threshold = min(cfg["tau_min"], cfg["tau_orphan"])
            alpha_rec = max(cfg["edge_penalty_alpha"], RECOVERY_ALPHA) if threshold > RECOVERY_ALPHA else cfg["edge_penalty_alpha"]
            pairs = solve_assignment(
                matrix,
                threshold,
                alpha_rec,
                old_pos=[old_pos[u] for u in left],
                new_pos=[new_pos[v] for v in right],
                scope=(len(old_pos), len(new_pos)),
                old_keys=[self.old[u]["key"] for u in left],
                new_keys=[self.new[v]["key"] for v in right],
                budget=self.budget,
                stage=ORPHAN,
            )
            if self.observe:
                self.observe("scored", left, right, self.scores)
            for i, j in pairs:
                u, v = left[i], right[j]
                s_val, selected_stage, via_gate = meta[(u, v)]
                self.matches[u] = (v, s_val, selected_stage)
                if via_gate:
                    self.recovery_gate_pairs.add((u, v))
        # Retained matches compete for confidence on the unified recovery scale without reassignment.
        self._score_retained_competition(left, [v for v in self.new if v in fixed_new])
        self._score_retained_competition(fixed_old, right)

    def moved(self, left, right):
        target = {v: j for j, v in enumerate(right)}
        edges = []
        for i, u in enumerate(left):
            if u in self.matches:
                v = self.matches[u][0]
                if v in target:
                    weight = len(self.old[u]["tokens"]) + len(self.new[v]["tokens"])
                    edges.append((i, target[v], max(1, weight)))
        self.budget.charge("lis", max(1, len(edges) * max(1, len(edges).bit_length())), "weighted LIS")
        stable = weighted_lis(edges, len(left), len(right))
        return {left[i] for i, j, _ in edges if (i, j) not in stable}

    def record(self, u, v, parent, moved):
        old, new = self.old.get(u), self.new.get(v)
        kind = (old or new)["node_type"]
        warnings = []
        for node in (old, new):
            if node and node["body_warning"] and node["body_warning"] not in warnings:
                warnings.append(node["body_warning"])
        candidates = self.alternatives(u, v)
        runner_up = candidates[0]["score"] if candidates else 0
        score = gap = confidence = 0.0
        stage = "UNMATCHED"
        ambiguous = bool(candidates)
        via_gate = False
        if old and new:
            _, score, stage = self.matches[u]
            via_gate = (u, v) in self.recovery_gate_pairs
            gap = max(0., score - runner_up)
            confidence = 1.0 if stage == ANCHOR else (score + gap) / 2
            ambiguous = via_gate or (stage != ANCHOR and (score < self.config["tau_high"] or gap < self.config["delta_margin"]))
            modified = old["tokens"] != new["tokens"]
            ko = canonical_label_key(old["number_label"])
            kn = canonical_label_key(new["number_label"])
            renumbered = ko is not None and kn is not None and ko != kn
            if not old["key"] and not new["key"] and ko != kn:
                ambiguous = True
            if moved or parent == "CHANGED":
                category = "MOVED_AND_MODIFIED" if modified else "MOVED"
            elif modified:
                category = "MODIFIED"
            else:
                category = "RENUMBERED" if renumbered else "UNCHANGED"
            if bool(old["title"]) != bool(new["title"]):
                warnings.append("TITLE_ONE_SIDED")
            if old["section_context"] != new["section_context"]:
                warnings.append("SECTION_CONTEXT_CHANGED")
            if bool(old["children"]) != bool(new["children"]):
                warnings.append("CLAUSE_STRUCTURE_MISMATCH")
        else:
            category = "DELETED" if old else "ADDED"
        repeated = (old and self.left_counts[old["key"]] > 1) or (new and self.right_counts[new["key"]] > 1)
        if ambiguous or (kind == "CLAUSE" and repeated):
            warnings.append("AMBIGUOUS_CLAUSE_ALIGNMENT")
        if parent == "UNKNOWN":
            warnings.append("PARENT_ALIGNMENT_UNKNOWN")
        if parent == "CHANGED":
            warnings.append("CROSS_ARTICLE_CLAUSE_MOVE")
        rec = {"old_node_id": u, "new_node_id": v, "node_type": kind, "alignment_stage": stage,
               "category": category, "parent_status": parent,
               "parent_changed": {"SAME": False, "CHANGED": True}.get(parent),
               "similarity_score": score, "alignment_confidence": confidence, "second_best_gap": gap,
               "alternative_candidates": candidates, "warnings": warnings, "needs_review": bool(warnings)}
        if via_gate:
            rec["_via_recovery_gate"] = True
        return rec


def _matching_levels(old, new, config, budget, observe=None, *,
                     enable_pruning=True, enable_e5=True, enable_retained_skip=True):
    leaf_cache = {"leaves": {}}
    levels = {}
    for kind in ("ARTICLE", "CLAUSE", *BLOCK_TYPES):
        levels[kind] = MatchingLevel(
            {u: n for u, n in old.items() if n["node_type"] == kind},
            {v: n for v, n in new.items() if n["node_type"] == kind},
            config, budget, observe,
            leaf_cache=leaf_cache, all_old=old, all_new=new,
            enable_pruning=enable_pruning, enable_e5=enable_e5,
            enable_retained_skip=enable_retained_skip,
        )
    return levels


def _alignment_records(old, new, levels):
    articles, clauses = levels["ARTICLE"], levels["CLAUSE"]
    parents = {u: v for u, (v, _, _) in articles.matches.items()}
    paired_parents = set(parents.values())
    moved = articles.moved(articles.old_keys, articles.new_keys)
    for u, v in parents.items():
        moved.update(clauses.moved(old[u]["children"], new[v]["children"]))
    result, used = [], set()
    for u, node in old.items():
        level = levels[node["node_type"]]
        match = level.matches.get(u)
        v = match[0] if match else None
        parent = None
        if v is not None:
            used.add(v)
            if level is clauses:
                a, b = node["parent_id"], new[v]["parent_id"]
                if parents.get(a) == b:
                    parent = "SAME"
                elif a in parents or b in paired_parents:
                    parent = "CHANGED"
                else:
                    parent = "UNKNOWN"
        result.append(level.record(u, v, parent, u in moved))
    for v, node in new.items():
        if v not in used:
            result.append(levels[node["node_type"]].record(None, v, None, False))
    return result


def align_documents(old_nodes, new_nodes, config=None, budget=None, *, observe=None,
                    enable_pruning=True, enable_e5=True, enable_retained_skip=True):
    config = {**ALIGNMENT_CONFIG, **(config or {})}
    validate_config(config)
    budget = budget or AlignmentBudget()
    old, new = prepare(old_nodes, "old"), prepare(new_nodes, "new")
    levels = _matching_levels(
        old, new, config, budget, observe, enable_pruning=enable_pruning,
        enable_e5=enable_e5, enable_retained_skip=enable_retained_skip,
    )
    articles, clauses = levels["ARTICLE"], levels["CLAUSE"]
    articles.assign(articles.old_keys, articles.new_keys, ARTICLE)
    parents = {u: v for u, (v, _, _) in articles.matches.items()}
    for u, v in parents.items():
        clauses.assign(old[u]["children"], new[v]["children"], LOCAL)
    clauses.recover(parents=parents)
    for kind in BLOCK_TYPES:
        level = levels[kind]
        level.assign(level.old_keys, level.new_keys, BLOCK)
        if kind in ("PARAGRAPH", "TABLE"):
            level.recover_numbered_forms()
    return _alignment_records(old, new, levels)


def _single_schedule_keys(nodes):
    """Index articles consisting of a numbered caption and one grid."""
    keys = defaultdict(list)
    for nid, node in nodes.items():
        grids = node.get("table_grids", ())
        if not node.get("title") or not node.get("number_label") or node["children"] or len(grids) != 1:
            continue
        grid, = grids
        text = node["own_text"]
        caption = text[:grid["span"]["start"]].strip()
        if "\n" in caption or text[grid["span"]["end"]:].strip() or not grid["rows"]:
            continue
        header = grid["rows"][0]["span"]
        key = (caption, grid["delimiter"], grid["col_count"], text[header["start"]:header["end"]])
        keys[key].append(nid)
    return keys


def align_anchored_documents(old_nodes, new_nodes, config, budget):
    """Recover a high-coverage result using exact anchors and single-grid captions."""
    old, new = prepare(old_nodes, "old"), prepare(new_nodes, "new")
    levels = _matching_levels(old, new, config, budget)
    articles = levels["ARTICLE"]
    old_keys = _single_schedule_keys(articles.old)
    new_keys = _single_schedule_keys(articles.new)
    used_new = {v for v, _, _ in articles.matches.values()}
    schedule_pairs = set()
    for key, left in old_keys.items():
        right = new_keys.get(key, ())
        if len(left) == len(right) == 1:
            u, v = left[0], right[0]
            if u not in articles.matches and v not in used_new:
                # The caption establishes ownership. No article similarity was scored.
                articles.matches[u] = (v, 0.0, ARTICLE)
                schedule_pairs.add((u, v))
    matched = sum(len(level.matches) for level in levels.values())
    if not matched or matched * 10 < 9 * max(len(old), len(new)):
        return None
    return _alignment_records(old, new, levels), schedule_pairs
