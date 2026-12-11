"""M6 (Phase 4) exact candidate pruning, subtree vectorization, Fenwick LIS, and scalability tests."""

from __future__ import annotations

import math
import random
import time
import unicodedata

import pytest

from app.core import config
from app.engines import clause_aligner as aligner
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError
from app.engines.clause_aligner import align_documents, prune_candidate_pairs, weighted_lis
from app.engines.compact_alignment import build_result
from app.engines.similarity import (
    char_features,
    combine_part_char_features,
    combine_part_word_features,
    content_key,
    fit_lexical,
    lexical_similarity,
    word_features,
    word_features_and_edges,
)
from app.parsers.contract_parser import parse_contract_pages
from experiments.aedd.cases import get_cases


def _parse_text(text: str) -> dict:
    return parse_contract_pages([{"page_number": 1, "text": text}], "PLAIN_TEXT")


def _reference_weighted_lis_o_k2(edges: list[tuple[int, int, int]], m: int, n: int) -> set[tuple[int, int]]:
    """Exact O(K^2) reference matching original Phase A tie-break semantics."""
    if not edges:
        return set()
    edges = sorted(edges)
    k = len(edges)
    dp: list[tuple[int, int, int] | None] = [None] * k
    nxt: list[int | None] = [None] * k
    for r in range(k - 1, -1, -1):
        i, j, weight = edges[r]
        best_tail = (0, 0, 0)
        best_s = None
        for s in range(r + 1, k):
            if edges[s][1] > j:
                if best_s is None or dp[s] > best_tail:
                    best_tail = dp[s]
                    best_s = s
        dp[r] = (weight + best_tail[0], 1 + best_tail[1], best_tail[2] - abs(i * n - j * m))
        nxt[r] = best_s
    best_r = max(range(k), key=lambda r: (dp[r], -r))
    out: set[tuple[int, int]] = set()
    cur = best_r
    while cur is not None:
        out.add(edges[cur][:2])
        cur = nxt[cur]
    return out


def _canonical_alignment_view(records: list[dict]) -> list[dict]:
    """Extract invariant alignment view for exact 3-way differential comparison."""
    out = []
    for row in records:
        out.append({
            "old_node_id": row["old_node_id"],
            "new_node_id": row["new_node_id"],
            "node_type": row["node_type"],
            "alignment_stage": row["alignment_stage"],
            "category": row["category"],
            "parent_status": row["parent_status"],
            "alignment_confidence": round(row["alignment_confidence"], 12),
            "similarity_score": round(row["similarity_score"], 12),
            "second_best_gap": round(row["second_best_gap"], 12),
            "alternative_candidates": [
                {
                    "candidate_side": c["candidate_side"],
                    "node_id": c["node_id"],
                    "score": round(c["score"], 12),
                }
                for c in row["alternative_candidates"][:2]
            ],
            "warnings": row["warnings"],
        })
    return out


def test_subtree_counter_equality_500_random_parts():
    """M6-1: Single-pass subtree Counter composition must equal joined word/char features bit-for-bit."""
    rng = random.Random(20261202)
    pool = [
        "",
        " ",
        "...",
        "---",
        "!!!",
        "a",
        "1",
        "Điều",
        "Khoản 1.",
        "Bên A thanh toán 100.000.000 VND trong 30 ngày",
        unicodedata.normalize("NFD", "Hợp đồng dịch vụ pháp lý quy định trách nhiệm"),
        unicodedata.normalize("NFC", "Không được chuyển nhượng nghĩa vụ"),
        "a-b_c/d",
        "   ...  ---  ",
        "x y",
        "z",
    ]
    for _ in range(500):
        k = rng.randint(1, 8)
        parts = [rng.choice(pool) for _ in range(k)]
        joined = content_key(" ".join(parts)).lower()
        expected_w = word_features(joined)
        expected_c = char_features(joined)

        part_word_infos = []
        part_char_cnts = []
        for p in parts:
            norm = content_key(p).lower()
            w_cnt, fw, lw = word_features_and_edges(norm)
            part_word_infos.append((w_cnt, fw, lw))
            part_char_cnts.append(char_features(norm))

        got_w = combine_part_word_features(part_word_infos)
        got_c = combine_part_char_features(part_char_cnts)
        assert got_w == expected_w, f"word mismatch for parts={parts!r}"
        assert got_c == expected_c, f"char mismatch for parts={parts!r}"


def test_candidate_pruning_completeness_oracle():
    """M6-2: Exact candidate pruning must have 0 missed eligible pairs (including empty/near-threshold)."""
    rng = random.Random(4242)
    vocab = [
        "hop", "dong", "thanh", "toan", "thoi", "han", "ngay", "phat", "vi", "pham",
        "bao", "mat", "thong", "tin", "cham", "dut", "boi", "thuong", "thiet", "hai",
        "quyen", "nghia", "vu", "trach", "nhiem", "bat", "kha", "khang",
    ]
    left_texts = [
        "",
        "   ",
        "a",
        "thanh toan 30 ngay",
        "thanh toan 30 ngay",
        "hop dong dich vu bao mat thong tin",
    ]
    right_texts = [
        "",
        "   ",
        "a",
        "thanh toan 30 ngay",
        "thanh toan 90 ngay",
        "hop dong dich vu bao mat thong tin khach hang",
    ]
    for _ in range(60):
        left_texts.append(" ".join(rng.choices(vocab, k=rng.randint(1, 14))))
        right_texts.append(" ".join(rng.choices(vocab, k=rng.randint(1, 14))))

    # Also craft near-threshold pairs around 0.15 +/- 1e-11 by sharing 1-2 rare tokens.
    for i in range(10):
        rare = f"raretoken{i}xyz"
        left_texts.append(f"{rare} " + " ".join(f"l{i}_{j}" for j in range(12)))
        right_texts.append(f"{rare} " + " ".join(f"r{i}_{j}" for j in range(12)))

    all_vecs = fit_lexical(left_texts + right_texts)
    left_ids = [f"L{i}" for i in range(len(left_texts))]
    right_ids = [f"R{j}" for j in range(len(right_texts))]
    old_vecs = dict(zip(left_ids, all_vecs[: len(left_texts)]))
    new_vecs = dict(zip(right_ids, all_vecs[len(left_texts) :]))

    for tau in (0.0, 0.05, 0.15, 0.30, 0.58):
        budget = AlignmentBudget()
        survivors = set(prune_candidate_pairs(left_ids, right_ids, old_vecs, new_vecs, tau, budget, "TEST"))
        missed = []
        for u in left_ids:
            for v in right_ids:
                lex = lexical_similarity(old_vecs[u], new_vecs[v])
                same_key = old_vecs[u][0] == new_vecs[v][0]
                if (tau <= 0.0 or same_key or lex >= tau - 1e-12) and (u, v) not in survivors:
                    missed.append((u, v, lex, same_key))
        assert not missed, f"Missed eligible pairs at tau={tau}: {missed[:5]}"


def test_differential_pruning_and_e5_across_200_random_pairs():
    """M6-2/E5: 3-way differential (pruning+E5 vs pruning-only vs dense) across 200 synthetic pairs."""
    rng = random.Random(99001)
    phrases = [
        "Thanh toán trong vòng 30 ngày kể từ ngày nhận hóa đơn hợp lệ",
        "Bên B chịu trách nhiệm bảo mật mọi thông tin mật của Bên A",
        "Mức phạt vi phạm tối đa bằng 8% giá trị phần nghĩa vụ bị vi phạm",
        "Hai bên thống nhất giải quyết tranh chấp tại Trung tâm Trọng tài",
        "Hợp đồng có hiệu lực trong thời hạn 12 tháng kể từ ngày ký kết",
        "Trường hợp bất khả kháng bên bị ảnh hưởng thông báo trong 05 ngày",
        "Bên A có quyền chấm dứt hợp đồng trước thời hạn bằng văn bản",
        "Giá trị hợp đồng là 500.000.000 đồng chưa bao gồm thuế GTGT",
        "Bên cung cấp bàn giao hồ sơ nghiệm thu theo đúng tiến độ cam kết",
        "Nghĩa vụ bảo hành kéo dài 24 tháng kể từ ngày bàn giao chính thức",
    ]
    titles = [
        "Thanh toán", "Bảo mật", "Phạt vi phạm", "Giải quyết tranh chấp",
        "Hiệu lực hợp đồng", "Bất khả kháng", "Chấm dứt", "Giá trị hợp đồng",
        "Nghiệm thu", "Bảo hành", "Điều khoản chung", "Quyền và nghĩa vụ",
    ]

    def make_doc(seed_items: list[tuple[str, str]]) -> str:
        lines = []
        for idx, (t, body) in enumerate(seed_items, start=1):
            lines.append(f"Điều {idx}. {t}")
            lines.append(f"1. {body}.")
            if rng.random() < 0.45:
                lines.append(f"2. {rng.choice(phrases)}.")
        return "\n".join(lines)

    for trial in range(200):
        n_art = rng.randint(2, 7)
        base_items = [(rng.choice(titles), rng.choice(phrases)) for _ in range(n_art)]
        mod_items = list(base_items)
        # Apply random edits, reorders, duplicates, deletions, additions.
        if mod_items and rng.random() < 0.5:
            rng.shuffle(mod_items)
        if mod_items and rng.random() < 0.4:
            idx = rng.randrange(len(mod_items))
            t, b = mod_items[idx]
            words = b.split()
            if len(words) > 4:
                words[rng.randrange(len(words))] = f"sửa{trial}"
            mod_items[idx] = (rng.choice(titles), " ".join(words))
        if len(mod_items) > 1 and rng.random() < 0.3:
            mod_items.pop(rng.randrange(len(mod_items)))
        if rng.random() < 0.35:
            mod_items.append((rng.choice(titles), rng.choice(phrases)))

        old_doc = _parse_text(make_doc(base_items))
        new_doc = _parse_text(make_doc(mod_items))

        dense = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=False, enable_e5=False)
        pruned_no_e5 = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=True, enable_e5=False)
        pruned_e5 = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=True, enable_e5=True)

        v_dense = _canonical_alignment_view(dense)
        v_no_e5 = _canonical_alignment_view(pruned_no_e5)
        v_e5 = _canonical_alignment_view(pruned_e5)

        assert v_no_e5 == v_dense, f"trial {trial}: pruning without E5 diverged from dense"
        assert v_e5 == v_dense, f"trial {trial}: pruning with E5 diverged from dense"


def test_differential_pruning_across_all_26_dev_cases():
    """M6-2: Exact parity between dense and pruned+E5 on all 26 non-over-budget AEDD dev cases."""
    for case in get_cases():
        if case["id"] == "dev_over_budget":
            continue
        old_doc = _parse_text(case["old_text"])
        new_doc = _parse_text(case["new_text"])
        dense = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=False, enable_e5=False)
        pruned_no_e5 = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=True, enable_e5=False)
        pruned_e5 = align_documents(old_doc["nodes"], new_doc["nodes"], enable_pruning=True, enable_e5=True)
        assert _canonical_alignment_view(pruned_no_e5) == _canonical_alignment_view(dense), case["id"]
        assert _canonical_alignment_view(pruned_e5) == _canonical_alignment_view(dense), case["id"]


def test_fenwick_lis_20000_permutations_exact_and_fast():
    """M6-3: Fenwick Tree weighted LIS matches O(K^2) reference on 20,000 cases and scales O(K log K)."""
    rng = random.Random(20000)
    for trial in range(20_000):
        k = rng.randint(0, 12)
        m = max(k + 2, rng.randint(k + 1, 20))
        n = max(k + 2, rng.randint(k + 1, 20))
        old_idxs = sorted(rng.sample(range(m), k))
        if trial % 5 == 0:
            # Heavy duplicate weights and tie-break stress
            new_idxs = rng.sample(range(n), k)
            edges = [(old_idxs[t], new_idxs[t], rng.choice([1, 2, 3])) for t in range(k)]
        elif trial % 5 == 1:
            # Strictly decreasing j
            new_idxs = sorted(rng.sample(range(n), k), reverse=True)
            edges = [(old_idxs[t], new_idxs[t], rng.randint(1, 50)) for t in range(k)]
        elif trial % 5 == 2:
            # Strictly increasing j
            new_idxs = sorted(rng.sample(range(n), k))
            edges = [(old_idxs[t], new_idxs[t], rng.randint(1, 50)) for t in range(k)]
        else:
            new_idxs = rng.sample(range(n), k)
            edges = [(old_idxs[t], new_idxs[t], rng.randint(1, 500)) for t in range(k)]
        got = weighted_lis(edges, m, n)
        exp = _reference_weighted_lis_o_k2(edges, m, n)
        assert got == exp, f"tie-break index mismatch on trial {trial}: {got} vs {exp}"

    # Empirical O(K log K) scalability check at K=2000.
    big_vals = list(range(2000))
    rng.shuffle(big_vals)
    big_edges = [(i, big_vals[i], 100) for i in range(2000)]
    t0 = time.perf_counter()
    keep = weighted_lis(big_edges, 2000, 2000)
    elapsed = time.perf_counter() - t0
    assert len(keep) >= 40
    assert elapsed < 0.5


def test_f21a_361kb_deep_contract_under_default_score_work_budget():
    """F-21A: Single-pass subtree vectorization aligns a ~361 KB deep contract under default MAX_SCORE_WORK."""
    rng = random.Random(21001)
    # Generate realistic distinct per-article legal vocabulary across 6 chapters x 15 articles x 6 clauses (~361 KB).
    base_roots = [
        "thanhtoan", "baomat", "baohanh", "phatvipham", "sohuutritue", "batkhakhang",
        "chamdut", "tranhchap", "nghiemthu", "nhansu", "baohiem", "vanchuyen",
        "thuevat", "hoadon", "tiendo", "chatluong", "kiemdinh", "bantao",
        "chuyennhuong", "giamsat", "thietke", "thicong", "anhthu", "dautu",
        "congno", "laicham", "baolanh", "tamung", "quyettoan", "thanhly",
    ]
    parts_old = []
    parts_new = []
    for chap in range(1, 7):
        parts_old.append(f"CHƯƠNG {chap}: QUY ĐỊNH CHUYÊN MỤC {chap}")
        parts_new.append(f"CHƯƠNG {chap}: QUY ĐỊNH CHUYÊN MỤC {chap}")
        for art in range(1, 16):
            a_num = (chap - 1) * 15 + art
            art_terms = [f"{base_roots[(a_num + k) % len(base_roots)]}d{a_num:02d}t{k}" for k in range(12)]
            parts_old.append(f"Điều {a_num}. Quy định chuyên mục D{a_num:02d} {art_terms[0]}")
            parts_new.append(f"Điều {a_num}. Quy định chuyên mục D{a_num:02d} {art_terms[0]}")
            for cl in range(1, 7):
                cl_terms = " ".join(rng.sample(art_terms, k=10))
                sentence = (
                    f"Khoản K{a_num:02d}_{cl}: nghĩa vụ thực hiện {cl_terms} "
                    f"căn cứ hồ sơ HS{a_num:03d}_{cl} và phụ lục PL{a_num:03d}_{cl}. "
                )
                body_old = sentence * 3
                body_new = body_old
                if art == 8 and cl == 3:
                    body_new = body_old.replace(f"PL{a_num:03d}_{cl}", f"PL{a_num:03d}_{cl}_SUA")
                parts_old.append(f"{cl}. {body_old}")
                parts_new.append(f"{cl}. {body_new}")

    old_text = "\n".join(parts_old)
    new_text = "\n".join(parts_new)
    assert len(old_text.encode("utf-8")) >= 350_000

    old_doc = _parse_text(old_text)
    new_doc = _parse_text(new_text)
    budget = AlignmentBudget()
    records = align_documents(old_doc["nodes"], new_doc["nodes"], budget=budget)
    assert budget.used["score_work"] <= config.MAX_SCORE_WORK
    modified = [r for r in records if r["category"] == "MODIFIED"]
    assert len(modified) >= 6


def test_dev_over_budget_passes_without_raising_any_existing_limit():
    """M6 Gate: dev_over_budget succeeds with 230/230 matches and zero raised resource limits."""
    assert config.MAX_ALIGNMENT_PAIRS == 50_000
    assert config.MAX_SCORE_WORK == 5_000_000
    assert config.MAX_ASSIGNMENT_DIMENSION == 256
    assert config.MAX_ASSIGNMENT_CUBIC == 256 ** 3
    assert config.MAX_LIS_WORK == 1_000_000
    assert config.MAX_STRUCTURE_NODES == 3_000
    assert config.MAX_INDEX_POSTINGS == 2_000_000

    case = next(c for c in get_cases() if c["id"] == "dev_over_budget")
    budget = AlignmentBudget()
    old_doc = _parse_text(case["old_text"])
    new_doc = _parse_text(case["new_text"])
    res = build_result(old_doc, new_doc, budget=budget)
    assert len(res["alignments"]) == 230
    assert all(r["category"] == "MODIFIED" for r in res["alignments"])
    assert budget.used["pairs"] < config.MAX_ALIGNMENT_PAIRS
    assert budget.used["score_work"] < config.MAX_SCORE_WORK
    assert budget.used["index_postings"] < config.MAX_INDEX_POSTINGS


def test_index_postings_budget_guard_raises_cleanly():
    """MAX_INDEX_POSTINGS prevents posting-scan explosion under adversarial tight budget."""
    texts = [f"common term alpha beta gamma item {i}" for i in range(40)]
    vecs = fit_lexical(texts + texts)
    left_ids = [f"L{i}" for i in range(40)]
    right_ids = [f"R{i}" for i in range(40)]
    old_vecs = dict(zip(left_ids, vecs[:40]))
    new_vecs = dict(zip(right_ids, vecs[40:]))
    tight_budget = AlignmentBudget(max_index_postings=50)
    with pytest.raises(AlignmentBudgetError, match="index_postings"):
        prune_candidate_pairs(left_ids, right_ids, old_vecs, new_vecs, 0.15, tight_budget, "ADVERSARIAL")
