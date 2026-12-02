"""Reproducible fuzz, symmetry, metamorphic safety oracle, and 7-profile scaling harness for change_guard (H3a7)."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import random
import statistics
import subprocess
import sys
import time
import unicodedata
from collections import Counter

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from app.engines.change_guard import (
    _tokens,
    symmetric_unexplained_changes,
    unexplained_changes,
)
from app.engines.text_diff import diff_words

VOCAB = [
    "khách", "hàng", "ngân", "đường", "hãng", "cảng", "ngành", "cước", "vận", "chuyển",
    "không", "chưa", "chẳng", "cấm", "miễn",
    "được", "phải", "cần", "có", "quyền", "nghĩa", "vụ", "phép", "thể", "nên",
    "chỉ", "nhất", "thiết", "bao", "giờ", "đơn", "phương",
    "gian", "làm", "lận", "dối", "trá", "khí", "hòa", "chân", "gói", "túi", "rửa",
    "một", "hai", "ba", "bốn", "tư", "năm", "mười", "trăm", "triệu", "tỷ", "nhất",
    "đầu", "vật", "vấn", "bản", "lệ", "tập", "thống", "thứ", "quý", "I", "IV",
    "bên", "A", "B", "bán", "mua", "giao", "nhận", "thuê", "hồ", "sơ", "ngày", "USD", "VNĐ", "%",
    "5", "10", "-5", "+5", "−5", "–5", "±5", "- 5", "+ 5", "-\u00a05", "+\u00a05",
    "(5.000)", "( 5.000 )", "(5%)", "5.000", ".5", ",5", "½", "-½", "m²",
    "05/03/2026", "05/03/2026.5", "+05/03/2026", "≥-5", "“-5”", "1/-5", "~-5", "|-5|",
    ".", ",", ";", ":", "-", "–", "\n", "\n\n", "\n \n", "😀",
]


def _make_clause(rng: random.Random, min_tok: int = 4, max_tok: int = 18) -> str:
    n = rng.randint(min_tok, max_tok)
    parts = [rng.choice(VOCAB) for _ in range(n)]
    sep_choices = [" ", " ", " ", " ", "_", "-", "\n", "\n \n", ", ", ". "]
    out = parts[0]
    for tok in parts[1:]:
        out += rng.choice(sep_choices) + tok
    if rng.random() < 0.25:
        out = unicodedata.normalize("NFD", out)
    return out


def _mutate_clause(rng: random.Random, text: str) -> str:
    tokens = text.split(" ")
    if not tokens:
        return _make_clause(rng)
    op = rng.choice(["replace", "insert", "delete", "swap", "nfd", "fresh"])
    if op == "replace":
        idx = rng.randrange(len(tokens))
        tokens[idx] = rng.choice(VOCAB)
    elif op == "insert":
        idx = rng.randrange(len(tokens) + 1)
        tokens.insert(idx, rng.choice(VOCAB))
    elif op == "delete" and len(tokens) > 1:
        idx = rng.randrange(len(tokens))
        tokens.pop(idx)
    elif op == "swap" and len(tokens) > 1:
        i, j = rng.sample(range(len(tokens)), 2)
        tokens[i], tokens[j] = tokens[j], tokens[i]
    elif op == "nfd":
        return unicodedata.normalize("NFD" if rng.random() < 0.5 else "NFC", text)
    else:
        return _make_clause(rng)
    return " ".join(tokens)


def _make_random_deltas(rng: random.Random, old_text: str, new_text: str) -> list[dict]:
    deltas = []
    for _ in range(rng.randint(0, 4)):
        sig = rng.choice(["MONEY", "DURATION", "DATE", "PERCENTAGE", "MODALITY"])
        def _ent(t: str) -> dict | None:
            if rng.random() < 0.2:
                return None
            if rng.random() < 0.15:
                s, e = rng.randint(-5, len(t) + 5), rng.randint(-5, len(t) + 5)
            elif len(t) >= 2:
                s = rng.randint(0, len(t) - 1)
                e = rng.randint(s, len(t))
            else:
                s, e = 0, len(t)
            ent = {
                "signal_type": sig,
                "char_start": s,
                "char_end": e,
                "evidence_scope": rng.choice(["EXPLICIT", "EXPLICIT", "INHERITED"]),
            }
            if sig == "MONEY" and rng.random() < 0.3:
                ent["money_spelled_raw"] = rng.choice(["một trăm", " " * 30 + "hai trăm", ""])
            return ent
        deltas.append({
            "old_entity": _ent(old_text),
            "new_entity": _ent(new_text),
            "is_value_changed": rng.choice([True, False]),
            "pairing_status": "PAIRED",
        })
    return deltas


def _swap_deltas(deltas: list[dict]) -> list[dict]:
    return [
        {**d, "old_entity": d.get("new_entity"), "new_entity": d.get("old_entity")}
        for d in deltas
    ]


def _mirror_changes(changes: list[dict]) -> list[dict]:
    return [{"old_span": c.get("new_span"), "new_span": c.get("old_span")} for c in changes]


def _classify_mode_b_asymmetry(old_text: str, new_text: str, fwd_c: list[dict], rev_c: list[dict], r_fwd: list[str], r_rev: list[str]) -> str:
    """Compute actual root cause of each raw Mode B asymmetry (never a constant string)."""
    t_old = _tokens(old_text, 0)
    t_new = _tokens(new_text, 0)
    n_old = Counter(t["value"] for t in t_old if t["kind"] == "NUMBER")
    n_new = Counter(t["value"] for t in t_new if t["kind"] == "NUMBER")
    g_old = Counter(t["value"] for t in t_old if t["kind"] == "NEGATION")
    g_new = Counter(t["value"] for t in t_new if t["kind"] == "NEGATION")
    a_old = Counter(t["value"] for t in t_old if t.get("ambiguous_number"))
    a_new = Counter(t["value"] for t in t_new if t.get("ambiguous_number"))
    if n_old != n_new or g_old != g_new:
        return "token_reclassification_on_reorder"
    if a_old != a_new:
        return "ambiguous_word_promotion_split"
    if len(fwd_c) != len(rev_c):
        return "opcode_segmentation_difference"
    diff_codes = set(r_fwd) ^ set(r_rev)
    if diff_codes == {"UNEXPLAINED_NEGATION_CHANGE"}:
        return "sequencematcher_tiebreak_negation_context"
    if diff_codes == {"UNEXPLAINED_NUMBER_CHANGE"}:
        return "sequencematcher_tiebreak_number_reorder"
    return "sequencematcher_tiebreak_mixed_reorder"


def _run_metamorphic_oracle(seed: int, cases: int = 300) -> dict:
    """Fail-loud metamorphic checks: deleting unmasked negation or mutating unmasked digit MUST flag."""
    rng = random.Random(seed + 77)
    neg_violations = []
    num_violations = []
    for idx in range(cases):
        prefix = " ".join(rng.choices(["bên A", "khách hàng", "ngân hàng", "ngành hàng", "đường hàng", "cảng hàng", "cước hàng"], k=2))
        suffix = " ".join(rng.choices(["áp dụng", "bị hư hỏng", "bảo lãnh", "thanh toán", "gian làm giả", "bao gồm phí"], k=2))
        neg = rng.choice(["không", "chưa", "chẳng", "cấm", "miễn"])
        with_neg = f"{prefix} {neg} {suffix}"
        without_neg = f"{prefix} {suffix}"
        res_neg = symmetric_unexplained_changes(with_neg, 0, without_neg, 0, diff_words(with_neg, without_neg), ())
        if "UNEXPLAINED_NEGATION_CHANGE" not in res_neg:
            neg_violations.append({"case": idx, "old": with_neg, "new": without_neg, "result": res_neg})

        n1 = rng.randint(2, 900)
        n2 = n1 + rng.randint(1, 90)
        tail = rng.choice(["triệu tập tài liệu", "tỷ lệ phí", "điểm chuẩn", "kiện hàng"])
        old_num = f"{prefix} {n1} {tail}"
        new_num = f"{prefix} {n2} {tail}"
        res_num = symmetric_unexplained_changes(old_num, 0, new_num, 0, diff_words(old_num, new_num), ())
        if "UNEXPLAINED_NUMBER_CHANGE" not in res_num:
            num_violations.append({"case": idx, "old": old_num, "new": new_num, "result": res_num})

    # H7-B1 & H7-B2 metamorphic properties: scale deletion in numeric compounds & accounting-paren removal.
    compound_scale_violations = []
    accounting_paren_violations = []
    compound_templates = [
        ("giao {lead} triệu tập hồ sơ", "giao {lead} tập hồ sơ", ["một", "năm", "hai", "7"]),
        ("giao {lead} tư bản sao", "giao {lead} bản sao", ["một trăm", "một nghìn", "hai mươi", "10"]),
        ("nộp {lead} tỷ lệ phí", "nộp {lead} lệ phí", ["năm", "một", "hai", "5"]),
        ("giao {lead} chín chắn cửa", "giao {lead} chắn cửa", ["một trăm", "hai trăm", "một nghìn"]),
    ]
    accounting_templates = [
        "số dư ({n} 000) điểm",
        "số dư ({n}\u00a0000) điểm",
        "số dư ({n} nghìn tỷ đồng)",
        "số dư ({n} triệu đô la)",
        "số dư ( {n}.000 ) điểm",
    ]
    for idx in range(cases):
        old_tpl, new_tpl, leads = rng.choice(compound_templates)
        lead = rng.choice(leads)
        old_c, new_c = old_tpl.format(lead=lead), new_tpl.format(lead=lead)
        if idx % 2 == 1:
            old_c, new_c = new_c, old_c
        res_c = symmetric_unexplained_changes(old_c, 0, new_c, 0, diff_words(old_c, new_c), ())
        if "UNEXPLAINED_NUMBER_CHANGE" not in res_c:
            compound_scale_violations.append({"case": idx, "old": old_c, "new": new_c, "result": res_c})

        amt = rng.randint(2, 95)
        tpl = rng.choice(accounting_templates)
        old_a = tpl.format(n=amt)
        new_a = old_a.replace("(", "").replace(")", "")
        if idx % 2 == 1:
            old_a, new_a = new_a, old_a
        res_a = symmetric_unexplained_changes(old_a, 0, new_a, 0, diff_words(old_a, new_a), ())
        if "UNEXPLAINED_NUMBER_CHANGE" not in res_a:
            accounting_paren_violations.append({"case": idx, "old": old_a, "new": new_a, "result": res_a})

    return {
        "cases_per_property": cases,
        "negation_deletion_violations": len(neg_violations),
        "number_mutation_violations": len(num_violations),
        "compound_scale_deletion_violations": len(compound_scale_violations),
        "accounting_paren_removal_violations": len(accounting_paren_violations),
        "samples": (neg_violations + num_violations + compound_scale_violations + accounting_paren_violations)[:10],
    }


def _run_scaling_benchmark() -> dict:
    """7-profile multi-point scaling (5k..100k chars, 3-repeat medians) with real entity deltas."""
    sizes = [5_000, 10_000, 25_000, 50_000, 100_000]
    profiles = [
        "no_entities",
        "sparse_entities",
        "dense_entities",
        "overlapping_entities",
        "many_opcodes",
        "long_repeated_sequences",
        "pathological_nfd_and_oversized_spelled",
    ]
    report = {}
    for profile in profiles:
        points = []
        for target_chars in sizes:
            if profile == "pathological_nfd_and_oversized_spelled":
                old_unit = unicodedata.normalize("NFD", "Bên A thanh toán 100 USD (một trăm) không chậm trễ. ")
                new_unit = unicodedata.normalize("NFD", "Bên A thanh toán 200 USD (hai trăm) chậm trễ. ")
            elif profile == "long_repeated_sequences":
                old_unit = "Các bên cam kết thực hiện đúng nội dung đã ký kết tại kho chính. "
                new_unit = "Các bên cam kết thực hiện đúng nội dung đã ký kết tại kho chính. "
            else:
                old_unit = "Bên A thanh toán 100 USD trong 05 ngày không hủy mã 17. "
                new_unit = "Bên A thanh toán 200 USD trong 5 ngày hủy mã 29. "

            reps = max(1, target_chars // len(old_unit))
            old_text = old_unit * reps
            new_text = new_unit * reps
            if profile == "long_repeated_sequences":
                old_text += "Bên A không giao 17 kiện."
                new_text += "Bên A giao 29 kiện."

            lo, ln = len(old_unit), len(new_unit)
            changes = []
            deltas = []
            if profile == "long_repeated_sequences":
                changes = [{
                    "old_span": {"start": reps * lo, "end": len(old_text)},
                    "new_span": {"start": reps * ln, "end": len(new_text)},
                }]
            elif profile == "many_opcodes":
                # Emit 3 disjoint opcodes per repetition (dense fine-grained opcodes)
                for r in range(reps):
                    bo, bn = r * lo, r * ln
                    changes.append({"old_span": {"start": bo + 17, "end": bo + 24}, "new_span": {"start": bn + 17, "end": bn + 24}})
                    changes.append({"old_span": {"start": bo + 31, "end": bo + 38}, "new_span": {"start": bn + 31, "end": bn + 37}})
                    changes.append({"old_span": {"start": bo + 39, "end": bo + lo - 2}, "new_span": {"start": bn + 38, "end": bn + ln - 2}})
            else:
                for r in range(reps):
                    bo, bn = r * lo, r * ln
                    changes.append({"old_span": {"start": bo, "end": bo + lo}, "new_span": {"start": bn, "end": bn + ln}})

            # Build real entity deltas for entity-bearing profiles
            if profile == "sparse_entities":
                step = 20
                for r in range(0, reps, step):
                    bo, bn = r * lo, r * ln
                    deltas.append({
                        "old_entity": {"signal_type": "MONEY", "char_start": bo + 17, "char_end": bo + 24, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "MONEY", "char_start": bn + 17, "char_end": bn + 24, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": True, "pairing_status": "PAIRED",
                    })
            elif profile == "dense_entities":
                for r in range(reps):
                    bo, bn = r * lo, r * ln
                    deltas.append({
                        "old_entity": {"signal_type": "MONEY", "char_start": bo + 17, "char_end": bo + 24, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "MONEY", "char_start": bn + 17, "char_end": bn + 24, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": True, "pairing_status": "PAIRED",
                    })
                    deltas.append({
                        "old_entity": {"signal_type": "DURATION", "char_start": bo + 31, "char_end": bo + 38, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "DURATION", "char_start": bn + 31, "char_end": bn + 37, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": False, "pairing_status": "PAIRED",
                    })
            elif profile == "overlapping_entities":
                for r in range(reps):
                    bo, bn = r * lo, r * ln
                    deltas.append({
                        "old_entity": {"signal_type": "MONEY", "char_start": bo + 17, "char_end": bo + 24, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "MONEY", "char_start": bn + 17, "char_end": bn + 24, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": True, "pairing_status": "PAIRED",
                    })
                    deltas.append({
                        "old_entity": {"signal_type": "MONEY", "char_start": bo + 15, "char_end": bo + 30, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "MONEY", "char_start": bn + 15, "char_end": bn + 30, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": True, "pairing_status": "PAIRED",
                    })
            elif profile == "pathological_nfd_and_oversized_spelled":
                oversized = " " * 2000 + "một trăm"
                for r in range(0, reps, 4):
                    bo, bn = r * lo, r * ln
                    deltas.append({
                        "old_entity": {"signal_type": "MONEY", "char_start": bo, "char_end": bo + 10, "money_spelled_raw": oversized, "evidence_scope": "EXPLICIT"},
                        "new_entity": {"signal_type": "MONEY", "char_start": bn, "char_end": bn + 10, "money_spelled_raw": oversized, "evidence_scope": "EXPLICIT"},
                        "is_value_changed": True, "pairing_status": "PAIRED",
                    })

            timings = []
            res = None
            for _ in range(3):
                t0 = time.perf_counter()
                res = unexplained_changes(old_text, 0, new_text, 0, changes, deltas)
                timings.append(time.perf_counter() - t0)
            med = statistics.median(timings)
            points.append({
                "target_chars": target_chars,
                "actual_chars": len(old_text),
                "approx_tokens": len(old_text.split()),
                "entity_deltas": len(deltas),
                "opcodes": len(changes),
                "median_seconds": round(med, 6),
                "result": res,
            })
        base = points[0]
        for pt in points:
            pt["char_ratio_vs_5k"] = round(pt["actual_chars"] / base["actual_chars"], 3)
            pt["time_ratio_vs_5k"] = round(pt["median_seconds"] / max(base["median_seconds"], 1e-9), 3)
        report[profile] = points
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--cases", type=int, default=5000)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()

    t_start = time.perf_counter()
    rng = random.Random(args.seed)

    exceptions = []
    nondeterminism = 0
    mode_a_asymmetry = []
    raw_mode_b_cases_checked = 0
    raw_mode_b_asymmetries = []
    raw_mode_b_one_sided_silent = 0
    raw_mode_b_both_diff_codes = 0
    raw_mode_b_root_causes = Counter()
    sym_mode_b_asymmetries = []
    nfd_cases = 0
    astral_cases = 0
    entity_cases = 0

    for idx in range(args.cases):
        old_text = _make_clause(rng)
        new_text = _mutate_clause(rng, old_text)
        if unicodedata.normalize("NFC", old_text) != old_text or unicodedata.normalize("NFC", new_text) != new_text:
            nfd_cases += 1
        if "😀" in old_text or "😀" in new_text:
            astral_cases += 1
        deltas = _make_random_deltas(rng, old_text, new_text) if rng.random() < 0.4 else []
        if deltas:
            entity_cases += 1

        try:
            fwd_changes = diff_words(old_text, new_text)
            r1 = unexplained_changes(old_text, 0, new_text, 0, fwd_changes, deltas)
            r2 = unexplained_changes(old_text, 0, new_text, 0, fwd_changes, deltas)
            if r1 != r2:
                nondeterminism += 1

            # Mode A: Mirrored opcodes + swapped deltas (guard's own symmetry invariant)
            mirrored = _mirror_changes(fwd_changes)
            swapped_deltas = _swap_deltas(deltas)
            r_mirror = unexplained_changes(new_text, 0, old_text, 0, mirrored, swapped_deltas)
            if r1 != r_mirror:
                mode_a_asymmetry.append({"case": idx, "old": old_text, "new": new_text, "fwd": r1, "mirror": r_mirror})

            # Mode B: Re-running diff_words in reverse on ALL 5,000 cases with symmetric_unexplained_changes
            rev_changes = diff_words(new_text, old_text)
            sym_fwd = symmetric_unexplained_changes(old_text, 0, new_text, 0, fwd_changes, deltas)
            sym_rev = symmetric_unexplained_changes(new_text, 0, old_text, 0, rev_changes, swapped_deltas)
            if sym_fwd != sym_rev:
                sym_mode_b_asymmetries.append({"case": idx, "old": old_text, "new": new_text, "fwd": sym_fwd, "rev": sym_rev})

            # Raw Mode B (without symmetric_unexplained_changes) measured strictly on delta-free denominator!
            if not deltas:
                raw_mode_b_cases_checked += 1
                r_rev = unexplained_changes(new_text, 0, old_text, 0, rev_changes, ())
                if r1 != r_rev:
                    if not r1 or not r_rev:
                        raw_mode_b_one_sided_silent += 1
                    else:
                        raw_mode_b_both_diff_codes += 1
                    cause = _classify_mode_b_asymmetry(old_text, new_text, fwd_changes, rev_changes, r1, r_rev)
                    raw_mode_b_root_causes[cause] += 1
                    raw_mode_b_asymmetries.append({
                        "case": idx,
                        "old": old_text,
                        "new": new_text,
                        "fwd": r1,
                        "rev": r_rev,
                        "fwd_opcodes": len(fwd_changes),
                        "rev_opcodes": len(rev_changes),
                        "root_cause": cause,
                    })
        except Exception as exc:
            exceptions.append({"case": idx, "error": f"{type(exc).__name__}: {exc}"})

    # Adversarial malformed opcode spans pass (500 cases)
    malformed_exceptions = 0
    for _ in range(500):
        old_text = _make_clause(rng, 2, 10)
        new_text = _make_clause(rng, 2, 10)
        adv_changes = [
            {
                "old_span": None if rng.random() < 0.25 else {"start": rng.randint(-10, len(old_text) + 10), "end": rng.randint(-10, len(old_text) + 10)},
                "new_span": None if rng.random() < 0.25 else {"start": rng.randint(-10, len(new_text) + 10), "end": rng.randint(-10, len(new_text) + 10)},
            }
            for _ in range(rng.randint(0, 5))
        ]
        try:
            unexplained_changes(old_text, 0, new_text, 0, adv_changes, _make_random_deltas(rng, old_text, new_text))
        except Exception as exc:
            malformed_exceptions += 1
            exceptions.append({"case": "malformed", "error": f"{type(exc).__name__}: {exc}"})

    metamorphic = _run_metamorphic_oracle(args.seed, cases=300)
    scaling = _run_scaling_benchmark()
    elapsed_total = round(time.perf_counter() - t_start, 3)

    head_sha = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"], text=True
    ).strip()
    guard_path = REPO_ROOT / "app" / "engines" / "change_guard.py"
    guard_sha256 = hashlib.sha256(guard_path.read_bytes()).hexdigest()

    exit_code = 0 if (
        not exceptions
        and nondeterminism == 0
        and not mode_a_asymmetry
        and not sym_mode_b_asymmetries
        and metamorphic["negation_deletion_violations"] == 0
        and metamorphic["number_mutation_violations"] == 0
        and metamorphic["compound_scale_deletion_violations"] == 0
        and metamorphic["accounting_paren_removal_violations"] == 0
    ) else 1

    payload = {
        "schema": "aedd-fuzz-report-v2",
        "milestone": "H3a8",
        "base_commit": head_sha,
        "target_file": "app/engines/change_guard.py",
        "target_sha256": guard_sha256,
        "seed": args.seed,
        "command": " ".join(sys.argv),
        "input_distribution": {
            "total_cases": args.cases,
            "delta_free_cases": raw_mode_b_cases_checked,
            "with_random_entity_deltas": entity_cases,
            "nfd_cases": nfd_cases,
            "astral_cases": astral_cases,
            "malformed_opcode_cases": 500,
        },
        "properties": {
            "exceptions": len(exceptions),
            "malformed_exceptions": malformed_exceptions,
            "nondeterminism": nondeterminism,
            "mode_a_mirrored_opcode_asymmetry": f"{len(mode_a_asymmetry)}/{args.cases}",
            "symmetric_guard_mode_b_asymmetry": f"{len(sym_mode_b_asymmetries)}/{args.cases}",
            "raw_unexplained_changes_mode_b_asymmetry": f"{len(raw_mode_b_asymmetries)}/{raw_mode_b_cases_checked}",
            "raw_mode_b_one_sided_silent": raw_mode_b_one_sided_silent,
            "raw_mode_b_both_different_codes": raw_mode_b_both_diff_codes,
            "raw_mode_b_root_cause_breakdown": dict(raw_mode_b_root_causes),
        },
        "metamorphic_safety_oracle": metamorphic,
        "mode_a_asymmetry_samples": mode_a_asymmetry,
        "symmetric_mode_b_asymmetry_samples": sym_mode_b_asymmetries,
        "all_raw_mode_b_asymmetries": raw_mode_b_asymmetries,
        "multi_point_scaling_7_profiles_3_repeats": scaling,
        "runtime_seconds": elapsed_total,
        "exit_code": exit_code,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "cases": args.cases,
        "delta_free_cases": raw_mode_b_cases_checked,
        "exceptions": len(exceptions),
        "nondeterminism": nondeterminism,
        "mode_a_asymmetry": len(mode_a_asymmetry),
        "symmetric_mode_b_asymmetry": len(sym_mode_b_asymmetries),
        "raw_mode_b_asymmetry": f"{len(raw_mode_b_asymmetries)}/{raw_mode_b_cases_checked}",
        "raw_mode_b_one_sided_silent": raw_mode_b_one_sided_silent,
        "raw_mode_b_root_causes": dict(raw_mode_b_root_causes),
        "metamorphic_violations": (
            metamorphic["negation_deletion_violations"]
            + metamorphic["number_mutation_violations"]
            + metamorphic["compound_scale_deletion_violations"]
            + metamorphic["accounting_paren_removal_violations"]
        ),
        "runtime_seconds": elapsed_total,
        "exit_code": exit_code,
    }, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
