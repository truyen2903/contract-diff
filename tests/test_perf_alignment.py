"""Differential checks against the pre-optimization exhaustive scorer."""

import math
import random

import pytest

from app.engines import clause_aligner as aligner, similarity
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError


def _original_cosine(left, right):
    if len(left) > len(right):
        left, right = right, left
    return min(1.0, math.fsum(value * right.get(term, 0) for term, value in left.items()))


def _original_combine(lex, title, position):
    if title is None and position is None:
        return lex
    terms = [(.65, lex)]
    if title is not None:
        terms.append((.25, title))
    if position is not None:
        terms.append((.10, position))
    return math.fsum(weight * score for weight, score in terms) / math.fsum(weight for weight, _ in terms)


def _original_title(left, right, mode):
    left, right = (similarity.content_key(value or "").lower() for value in (left, right))
    if not left or not right:
        return {"omit": None, "half": .5, "zero": 0.0}[mode] if left or right else None
    if left == right:
        return 1.0
    words, others = set(left.split()), set(right.split())
    jaccard = len(words & others) / len(words | others)
    if len(left) * len(right) > similarity.MAX_TITLE_LEVENSHTEIN_WORK:
        return jaccard
    previous = list(range(len(left) + 1))
    for i, char in enumerate(right, 1):
        row = [i]
        for j, other in enumerate(left, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (char != other)))
        previous = row
    return .5 * jaccard + .5 * (1 - previous[-1] / max(len(left), len(right)))


def _nodes(specs, side, *, with_clauses=True):
    nodes = []
    for index, (title, text) in enumerate(specs):
        article = f"{side}-{index}"
        clauses = [f"{article}-c{j}" for j in range(2)] if text and with_clauses else []
        nodes.append(dict(node_id=article, node_type="ARTICLE", parent_id=None, children=clauses,
                          own_text=text, title=title, number_label=None, section_context=[]))
        for j, clause in enumerate(clauses):
            body = "Both parties shall comply with the applicable regulation." if j == 0 else text
            nodes.append(dict(node_id=clause, node_type="CLAUSE", parent_id=article, children=[],
                              own_text=body, title=None, number_label=None, section_context=[]))
    return nodes


def _compare(old, new, monkeypatch, **config):
    def budget():
        return AlignmentBudget(max_pairs=1_000_000, max_score_work=100_000_000)

    opt_budget = budget()
    optimized = aligner.align_documents(old, new, config, opt_budget)
    with monkeypatch.context() as original:
        original.setattr(similarity, "cosine", _original_cosine)
        original.setattr(aligner, "cosine", _original_cosine)
        original.setattr(aligner, "combine_scores", _original_combine)
        original.setattr(aligner, "title_similarity", _original_title)
        exhaustive = aligner.align_documents(
            old, new, config, budget(), enable_pruning=False, enable_e5=False,
        )
    assert optimized == exhaustive
    return optimized, opt_budget


@pytest.mark.parametrize(("seed", "title_mode"), [(42, "omit"), (241, "half"), (715, "zero")])
def test_randomized_articles_and_clauses_match_exhaustive(seed, title_mode, monkeypatch):
    rng = random.Random(seed)
    vocab = ("invoice", "delivery", "confidentiality", "audit", "compliance", "services", "goods", "payment")
    titles = ["Terms", "  TERMS ", "Scope", "Échéance", "E\u0301che\u0301ance", " ", None]
    old_specs = [(rng.choice(titles), " ".join(rng.choices(vocab, k=rng.randint(2, 11)))) for _ in range(74)]
    new_specs = [(rng.choice(titles), text + " amended") if rng.random() < .35 else (title, text)
                 for title, text in old_specs]
    rng.shuffle(new_specs)
    del new_specs[:3]
    new_specs.extend([(None, ""), ("Scope", "insurance indemnification liability")])
    _compare(_nodes(old_specs, "old"), _nodes(new_specs, "new"), monkeypatch, one_sided_title=title_mode)


def test_dense_boilerplate_empty_and_out_of_band_moves(monkeypatch):
    specs = [("Standard terms", "Both parties shall comply with the applicable regulation " + str(i))
             for i in range(72)]
    specs[3] = specs[4] = (None, "")
    specs[7] = specs[8] = ("Terms", "The supplier delivers the same boilerplate forms.")
    specs[10] = ("Standard terms", "The zirconium generator commissioning procedure requires calibration.")
    revised = specs[:]
    revised[10] = ("Standard terms", "The zirconium generator commissioning procedure requires recalibration.")
    revised.insert(65, revised.pop(10))
    rows, _ = _compare(_nodes(specs, "old"), _nodes(revised, "new"), monkeypatch)
    moved = next(row for row in rows if row["old_node_id"] == "old-10")
    assert moved["new_node_id"] == "new-65"
    assert moved["category"] == "MOVED_AND_MODIFIED"


def test_article_block_reduces_full_scores_and_keeps_pair_guard(monkeypatch):
    specs = [(f"Terms {i % 4}", f"Repeated contract boilerplate obligations apply to arrangement {i}.")
             for i in range(80)]
    old, new = (_nodes(specs, side, with_clauses=False) for side in ("old", "new"))
    _, opt_budget = _compare(old, new, monkeypatch)
    budget = AlignmentBudget()
    aligner.align_documents(old, new, budget=budget, observe=lambda *args: None)
    assert opt_budget.used["pairs"] < budget.used["pairs"]
    with pytest.raises(AlignmentBudgetError, match="STAGE1_ARTICLE: pairs"):
        aligner.align_documents(old, new, budget=AlignmentBudget(max_pairs=100))


def test_title_cache_reuses_normalized_pair_and_preserves_work_charge(monkeypatch):
    old = {str(i): {"key": str(i), "title": title} for i, title in enumerate(("Terms", "  TERMS  "))}
    new = {str(i): {"key": str(i), "title": title} for i, title in enumerate(("Scope", "scope"))}
    level = aligner.MatchingLevel(old, new, aligner.ALIGNMENT_CONFIG, AlignmentBudget())
    original = aligner.normalized_title_similarity
    calls = []

    def counted(*args):
        calls.append(args)
        return original(*args)

    monkeypatch.setattr(aligner, "normalized_title_similarity", counted)
    values = [level._compute_title(u, v, aligner.ARTICLE) for u in old for v in new]
    assert calls == [("terms", "scope", "omit")]
    assert values == [similarity.title_similarity("Terms", "Scope")] * 4
    assert level.budget.used["score_work"] == 4 * 5 * 5


def test_bit_parallel_title_matches_original_edit_distance():
    rng = random.Random(147)
    alphabet = "aabbcđệä %ọỵ(14)123"
    sizes = [(1, 90), (30, 28), (63, 64), (64, 128), (127, 132), (220, 220), (260, 260)]
    for a, b in sizes + [(rng.randint(1, 70), rng.randint(1, 70)) for _ in range(80)]:
        left, right = ("".join(rng.choices(alphabet, k=n)) for n in (a, b))
        expected = _original_title(left, right, "omit")
        assert similarity.title_similarity(left, right) == expected
        assert similarity.title_similarity(right, left) == expected
