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


def _raised_budget():
    return AlignmentBudget(max_pairs=1_000_000, max_score_work=100_000_000, max_index_postings=100_000_000)


def _compare(old, new, monkeypatch, **config):
    opt_budget = _raised_budget()
    optimized = aligner.align_documents(old, new, config, opt_budget)
    with monkeypatch.context() as original:
        original.setattr(similarity, "cosine", _original_cosine)
        original.setattr(aligner, "cosine", _original_cosine)
        original.setattr(aligner, "combine_scores", _original_combine)
        original.setattr(aligner, "title_similarity", _original_title)
        exhaustive = aligner.align_documents(
            old, new, config, _raised_budget(), enable_pruning=False, enable_e5=False,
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


def test_article_block_preserves_pair_charges_and_guard(monkeypatch):
    specs = [(f"Terms {i % 4}", f"Repeated contract boilerplate obligations apply to arrangement {i}.")
             for i in range(80)]
    old, new = (_nodes(specs, side, with_clauses=False) for side in ("old", "new"))
    _, opt_budget = _compare(old, new, monkeypatch)
    baseline = _raised_budget()
    aligner.align_documents(old, new, budget=baseline, observe=lambda *args: None)
    assert opt_budget.prune_work > 0
    assert opt_budget.used["pairs"] == baseline.used["pairs"]
    with pytest.raises(AlignmentBudgetError, match="STAGE1_ARTICLE: pairs"):
        aligner.align_documents(old, new, budget=AlignmentBudget(max_pairs=100))


def test_article_block_fallback_completes_the_seed_title():
    bodies = [f"Repeated contract boilerplate obligations apply to arrangement {i}." for i in range(64)]
    old_title, new_title = "x" * 100_000, "y" * 100_000
    old = _nodes([(old_title, body) for body in bodies], "old", with_clauses=False)
    new = _nodes([(new_title, body) for body in bodies], "new", with_clauses=False)
    optimized = AlignmentBudget(max_score_work=1_000_000_000)
    reference = AlignmentBudget(max_score_work=1_000_000_000)
    rows = aligner.align_documents(old, new, budget=optimized)
    assert optimized.prune_work == 64 * 63  # Classified the pairs and fell back at the first title.
    assert rows == aligner.align_documents(old, new, budget=reference, enable_pruning=False, enable_e5=False)


def test_anchored_articles_keep_second_alternative_with_two_sparse_seeds(monkeypatch):
    rng = random.Random(721)
    words = ["".join(rng.choices("abcdefghijklmnopqrstuvw", k=9)) for _ in range(97)]
    boilerplate = " ".join(words[:25])
    old_specs = [(None, f"{boilerplate} {word}") for word in words[25:]]
    new_specs = old_specs[:]
    old_specs[8] = new_specs[8] = (None, "invoice delivery copper warranty shipping undertakings")
    old_specs[63] = new_specs[63] = (None, "invoice delivery copper liability obligations remedies")
    old_specs[62] = (None, "delivery invoice transfer")
    old_specs[64] = (None, "invoice delivery copper liability obligations remedies transfers")
    new_specs[7] = (None, "delivery invoice reimbursement")
    new_specs[9] = (None, "invoice delivery copper warranty shipping undertakings charges")
    old = _nodes(old_specs, "old", with_clauses=False)
    new = _nodes(new_specs, "new", with_clauses=False)
    block = aligner.MatchingLevel._block_article_candidates
    seed_scores = {}

    def inspect_seeds(level, candidates, *args):
        remaining = list(block(level, candidates, *args))
        assert len(remaining) < len(candidates)
        assert level.matches["old-8"][2] == level.matches["old-63"][2] == aligner.ANCHOR
        assert set(level.scores["old-8"]) == {"new-7", "new-9"}
        assert set(level.reverse["new-63"]) == {"old-62", "old-64"}
        seed_scores.update({v: score for v, (score, _, _, _) in level.scores["old-8"].items()})
        yield from remaining

    monkeypatch.setattr(aligner.MatchingLevel, "_block_article_candidates", inspect_seeds)
    rows, _ = _compare(old, new, monkeypatch)
    row = next(row for row in rows if row["old_node_id"] == "old-8")
    best, second = row["alternative_candidates"]
    assert best["node_id"] == "new-9"
    assert (second["candidate_side"], second["node_id"]) == ("new", "new-63")
    assert seed_scores["new-9"] > second["score"] > seed_scores["new-7"]


def _sparse_documents(seed, size, *, removed, with_clauses, max_terms=22):
    rng = random.Random(seed)
    vocabulary = ["".join(rng.choices("abcdefghijklmnopqrstuvw", k=7)) for _ in range(180)]
    titles = [None] + [" ".join(rng.sample(vocabulary, 3)) for _ in range(8)]
    old_specs = [(rng.choice(titles), rng.sample(vocabulary, rng.randint(3, max_terms))) for _ in range(size)]
    new_specs = []
    for title, words in old_specs:
        if rng.random() < .37:
            words = words[:-2] + rng.sample(vocabulary, 2)
        new_specs.append((title, words))
    for _ in range(removed):
        del new_specs[rng.randrange(len(new_specs))]
    for _ in range(size // 8):
        new_specs.insert(rng.randrange(len(new_specs)), new_specs.pop(rng.randrange(len(new_specs))))
    return tuple(
        _nodes([(title, " ".join(words)) for title, words in specs], side, with_clauses=with_clauses)
        for side, specs in (("old", old_specs), ("new", new_specs))
    )


def _assert_budget_at_most(optimized, reference):
    for resource in optimized.used.keys() | reference.used.keys():
        assert optimized.used.get(resource, 0) <= reference.used.get(resource, 0), resource


@pytest.mark.parametrize("seed", range(30))
def test_sparse_anchored_documents_match_exhaustive_and_reference_budget(seed, monkeypatch):
    old, new = _sparse_documents(seed, 64 + seed % 13, removed=seed % 3, with_clauses=seed % 2 == 0)
    config = {"one_sided_title": ("omit", "half", "zero")[seed % 3]}
    rows, optimized = _compare(old, new, monkeypatch, **config)
    baseline = _raised_budget()
    assert rows == aligner.align_documents(old, new, config, baseline, observe=lambda *args: None)
    _assert_budget_at_most(optimized, baseline)


def test_large_sparse_article_block_fits_reference_production_budget():
    old, new = _sparse_documents(209, 249, removed=2, with_clauses=False, max_terms=19)
    baseline = AlignmentBudget()
    expected = aligner.align_documents(old, new, budget=baseline, observe=lambda *args: None)
    optimized = AlignmentBudget()
    assert aligner.align_documents(old, new, budget=optimized) == expected
    assert optimized.prune_work > 0
    _assert_budget_at_most(optimized, baseline)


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
