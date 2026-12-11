"""Automatic budgets for digital PDFs with substantive, varied pages and clause bodies.

Volume and alignment are gated separately. A unit contributes only if enough of its
four-word sequences occur once in the document at that granularity. This discounts
boilerplate padded with a few edits without pairwise comparisons between units.
The worker's time and memory guards still bound the overall comparison.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import logging
import re

from app.core import config
from app.engines.similarity import body_start

MIN_SUBSTANTIVE_PAGE_CHARS = 150
MIN_SUBSTANTIVE_NODE_CHARS = 20
MIN_SUBSTANTIVE_BODY_CHARS = 12
# Keep identifiers and quantities, which carry real information in schedules.
_WORD = re.compile(r"\w+")
_PAGE_UNIQUE_SHINGLE_PERCENT = 9
_BODY_UNIQUE_SHINGLE_PERCENT = 8
logger = logging.getLogger(__name__)

TIER_STANDARD = "STANDARD"
TIER_MEDIUM = "MEDIUM"
TIER_LARGE = "LARGE"
TIER_XLARGE = "XLARGE"

# Canonical defaults in app.core.config (used to detect runtime monkeypatches).
BASE_DEFAULTS = {
    "MAX_PARSE_TABLE_CELLS": 4_000,
    "MAX_SCORE_WORK": 5_000_000,
    "MAX_ALIGNMENT_PAIRS": 50_000,
    "MAX_RECOVERY_WORK": 500_000,
    "MAX_B3_ENTITIES_PER_NODE": 64,
    "MAX_B3_ENTITIES_TOTAL": 512,
    "MAX_B3_PAIR_CANDIDATES": 256,
    "MAX_B3_PAIR_CANDIDATES_TOTAL": 100_000,
    "MAX_B3_TOKEN_OPERATIONS": 20_000,
    "MAX_TABLE_CELLS_TOTAL": 4_000,
    "MAX_TABLE_ENTITIES_TOTAL": 2_048,
}

# Hard absolute ceilings for automatic tiering (never exceeded unless explicitly overridden).
HARD_CEILINGS = {
    "parse_table_cells": 12_000,
    "max_score_work": 48_000_000,
    "max_pairs": 75_000,
    "max_recovery_work": 1_000_000,
    "max_b3_entities_per_node": 160,
    "max_b3_entities": 8_000,
    "max_b3_pair_candidates": 16_384,
    "max_b3_pair_candidates_total": 250_000,
    "max_b3_token_ops": 200_000,
    "max_table_cells": 24_000,
    "max_table_entities": 6_144,
}

_VOLUME_TIER_BUDGETS = {
    1: {  # MEDIUM (10..34 distinct substantive pages, >= 3,000 chars)
        "max_b3_entities": 2_500,
        "max_b3_entities_per_node": 128,
        "max_b3_pair_candidates": 8_192,
        "max_b3_pair_candidates_total": 150_000,
        "max_b3_token_ops": 60_000,
        "max_table_cells": 8_000,
        "max_table_entities": 3_072,
        "max_recovery_work": 600_000,
    },
    2: {  # LARGE (35..59 distinct substantive pages, >= 10,500 chars)
        "max_b3_entities": 5_000,
        "max_b3_entities_per_node": 160,
        "max_b3_pair_candidates": 16_384,
        "max_b3_pair_candidates_total": 200_000,
        "max_b3_token_ops": 120_000,
        "max_table_cells": 16_000,
        "max_table_entities": 4_096,
        "max_recovery_work": 750_000,
    },
    3: {  # XLARGE (60..100 distinct substantive pages, >= 20,000 chars)
        "max_b3_entities": 8_000,
        "max_b3_entities_per_node": 160,
        "max_b3_pair_candidates": 16_384,
        "max_b3_pair_candidates_total": 250_000,
        "max_b3_token_ops": 200_000,
        "max_table_cells": 24_000,
        "max_table_entities": 6_144,
        "max_recovery_work": 1_000_000,
    },
}

_ALIGN_TIER_BUDGETS = {
    1: {"max_score_work": 10_000_000, "max_pairs": 50_000},
    2: {"max_score_work": 25_000_000, "max_pairs": 60_000},
    3: {field: HARD_CEILINGS[field] for field in ("max_score_work", "max_pairs")},
}

_BUDGET_FIELD_TO_CONFIG = {
    "max_score_work": "MAX_SCORE_WORK",
    "max_pairs": "MAX_ALIGNMENT_PAIRS",
    "max_recovery_work": "MAX_RECOVERY_WORK",
    "max_b3_entities_per_node": "MAX_B3_ENTITIES_PER_NODE",
    "max_b3_entities": "MAX_B3_ENTITIES_TOTAL",
    "max_b3_pair_candidates": "MAX_B3_PAIR_CANDIDATES",
    "max_b3_pair_candidates_total": "MAX_B3_PAIR_CANDIDATES_TOTAL",
    "max_b3_token_ops": "MAX_B3_TOKEN_OPERATIONS",
    "max_table_cells": "MAX_TABLE_CELLS_TOTAL",
    "max_table_entities": "MAX_TABLE_ENTITIES_TOTAL",
}

_TIER_NAMES = {0: TIER_STANDARD, 1: TIER_MEDIUM, 2: TIER_LARGE, 3: TIER_XLARGE}


@dataclass(frozen=True)
class DocumentFootprint:
    source_type: str
    page_count: int
    substantive_pages: int
    distinct_substantive_pages: int
    substantive_chars: int
    distinct_page_chars: int
    total_nodes: int
    substantive_nodes: int
    distinct_substantive_bodies: int
    distinct_node_start_pages: int


def _is_explicitly_overridden(const_name: str) -> bool:
    return (
        config._has_int_env_override(const_name)
        or getattr(config, const_name) != BASE_DEFAULTS[const_name]
    )


def _unique_shingle_units(texts, *, min_percent, min_unique):
    """Yield indices of units with sufficient document-unique four-word shingles."""
    shingles = []
    counts = Counter()
    for text in texts:
        words = _WORD.findall(text.casefold())
        unit = list(zip(words, words[1:], words[2:], words[3:]))
        shingles.append(unit)
        counts.update(unit)
    for i, unit in enumerate(shingles):
        unique = sum(counts[g] == 1 for g in unit)
        if unique >= min_unique and 100 * unique >= min_percent * len(unit):
            yield i


def _measure_page_lines(content_lines) -> tuple[int, int, int, int]:
    """Count substantive and qualifying pages and their non-whitespace chars."""
    page_nonws: dict[int, int] = {}
    page_parts: dict[int, list[str]] = {}
    for line in content_lines:
        text = line.get("text", "")
        words = text.split()
        if not words:
            continue
        page = line.get("page_number", 1)
        page_nonws[page] = page_nonws.get(page, 0) + sum(len(word) for word in words)
        page_parts.setdefault(page, []).append(text)

    substantive = [p for p, chars in page_nonws.items() if chars >= MIN_SUBSTANTIVE_PAGE_CHARS]
    qualifying = []
    if len(substantive) >= 10:
        page_texts = (" ".join(page_parts[p]) for p in substantive)
        qualifying = [
            substantive[i] for i in _unique_shingle_units(
                page_texts, min_percent=_PAGE_UNIQUE_SHINGLE_PERCENT, min_unique=10,
            )
        ]
    return len(substantive), len(qualifying), sum(page_nonws.values()), sum(page_nonws[p] for p in qualifying)


def measure_parse_footprint(source_type: str, page_count: int, content_lines) -> DocumentFootprint:
    subst_pages, dist_pages, subst_chars, dist_chars = _measure_page_lines(content_lines)
    return DocumentFootprint(
        source_type=source_type,
        page_count=page_count,
        substantive_pages=subst_pages,
        distinct_substantive_pages=dist_pages,
        substantive_chars=subst_chars,
        distinct_page_chars=dist_chars,
        total_nodes=0,
        substantive_nodes=0,
        distinct_substantive_bodies=0,
        distinct_node_start_pages=0,
    )


def measure_tree_footprint(tree: dict) -> DocumentFootprint:
    source_type = tree.get("source_type", "PLAIN_TEXT")
    page_count = int(tree.get("page_count", 1) or 1)
    raw_lines = tree.get("lines") or ()
    content_lines = [
        ln for ln in raw_lines
        if not ln.get("masked") and ln.get("text", "").strip()
    ]
    subst_pages, dist_pages, subst_chars, dist_chars = _measure_page_lines(content_lines)

    nodes = tree.get("nodes") or ()
    substantive_nodes = 0
    bodies = []
    body_start_pages = []
    if source_type == "PDF_DIGITAL" and dist_pages >= 10 and len(nodes) >= 150:
        for node in nodes:
            own_text = node.get("own_text", "")
            if sum(map(len, own_text.split())) < MIN_SUBSTANTIVE_NODE_CHARS:
                continue
            substantive_nodes += 1
            offset, _ = body_start(own_text, node.get("number_label"))
            body = own_text[offset:]
            if sum(map(len, body.split())) < MIN_SUBSTANTIVE_BODY_CHARS:
                continue
            bodies.append(body)
            pnums = node.get("page_numbers")
            spans = node.get("source_spans")
            body_start_pages.append(pnums[0] if pnums else spans[0]["page_number"] if spans else None)

    qualifying = list(_unique_shingle_units(bodies, min_percent=_BODY_UNIQUE_SHINGLE_PERCENT, min_unique=1))
    node_start_pages = {body_start_pages[i] for i in qualifying}
    node_start_pages.discard(None)

    return DocumentFootprint(
        source_type=source_type,
        page_count=page_count,
        substantive_pages=subst_pages,
        distinct_substantive_pages=dist_pages,
        substantive_chars=subst_chars,
        distinct_page_chars=dist_chars,
        total_nodes=len(nodes),
        substantive_nodes=substantive_nodes,
        distinct_substantive_bodies=len(qualifying),
        distinct_node_start_pages=len(node_start_pages),
    )


def _volume_tier_rank(fp: DocumentFootprint) -> int:
    if fp.source_type != "PDF_DIGITAL":
        return 0
    if fp.distinct_substantive_pages >= 60 and fp.distinct_page_chars >= 20_000:
        return 3
    if fp.distinct_substantive_pages >= 35 and fp.distinct_page_chars >= 10_500:
        return 2
    if fp.distinct_substantive_pages >= 10 and fp.distinct_page_chars >= 3_000:
        return 1
    return 0


def _align_tier_rank(fp: DocumentFootprint, max_rank: int) -> int:
    if max_rank <= 0 or fp.source_type != "PDF_DIGITAL":
        return 0
    rank = 0
    if fp.distinct_substantive_bodies >= 150 and fp.distinct_node_start_pages >= 10:
        rank = 1
    if fp.distinct_substantive_bodies >= 300 and fp.distinct_node_start_pages >= 25:
        rank = 2
    if fp.distinct_substantive_bodies >= 500 and fp.distinct_node_start_pages >= 45:
        rank = 3
    return min(rank, max_rank)


def resolve_parse_table_cell_budget(source_type: str, page_count: int, content_lines) -> int:
    """Resolve per-document parser table-cell budget with env/monkeypatch precedence and hard ceiling."""
    if _is_explicitly_overridden("MAX_PARSE_TABLE_CELLS"):
        return config.MAX_PARSE_TABLE_CELLS
    if source_type != "PDF_DIGITAL" or page_count < 20:
        return BASE_DEFAULTS["MAX_PARSE_TABLE_CELLS"]
    fp = measure_parse_footprint(source_type, page_count, content_lines)
    rank = _volume_tier_rank(fp)
    if rank >= 3:
        limit = 12_000
    elif rank == 2:
        limit = 8_000
    elif rank == 1 and fp.distinct_substantive_pages >= 20 and fp.distinct_page_chars >= 6_000:
        limit = 6_000
    else:
        limit = BASE_DEFAULTS["MAX_PARSE_TABLE_CELLS"]
    return min(limit, HARD_CEILINGS["parse_table_cells"])


def classify_pair_tier(old_tree: dict, new_tree: dict) -> dict:
    """Return diagnostic tier metadata and resolved AlignmentBudget keyword arguments."""
    old_fp = measure_tree_footprint(old_tree)
    new_fp = measure_tree_footprint(new_tree)
    vol_rank = min(_volume_tier_rank(old_fp), _volume_tier_rank(new_fp))
    align_rank = min(_align_tier_rank(old_fp, vol_rank), _align_tier_rank(new_fp, vol_rank))

    kwargs: dict[str, int] = {}
    if vol_rank > 0:
        for field_name, val in _VOLUME_TIER_BUDGETS[vol_rank].items():
            kwargs[field_name] = min(val, HARD_CEILINGS[field_name])
    if align_rank > 0:
        for field_name, val in _ALIGN_TIER_BUDGETS[align_rank].items():
            kwargs[field_name] = min(val, HARD_CEILINGS[field_name])

    # Explicit environment or runtime config overrides always win over tiered raises.
    for field_name, const_name in _BUDGET_FIELD_TO_CONFIG.items():
        if _is_explicitly_overridden(const_name):
            kwargs[field_name] = getattr(config, const_name)

    return {
        "volume_tier": _TIER_NAMES[vol_rank],
        "alignment_tier": _TIER_NAMES[align_rank],
        "old_footprint": old_fp,
        "new_footprint": new_fp,
        "budget_kwargs": kwargs,
    }


def resolve_alignment_budget_kwargs(old_tree: dict, new_tree: dict) -> dict[str, int]:
    """Return AlignmentBudget(**kwargs) overrides for (old_tree, new_tree); empty on STANDARD tier."""
    tier = classify_pair_tier(old_tree, new_tree)
    overrides = tier["budget_kwargs"]
    if old_tree.get("source_type") == new_tree.get("source_type") == "PDF_DIGITAL":
        logger.info(
            "Structured PDF budget tier volume=%s alignment=%s overrides=%s",
            tier["volume_tier"], tier["alignment_tier"], overrides,
        )
    return overrides


def has_automatic_budget_raise(overrides: dict[str, int]) -> bool:
    return any(value > getattr(config, _BUDGET_FIELD_TO_CONFIG[field]) for field, value in overrides.items())
