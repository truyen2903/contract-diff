"""Tests for bounded size-tiered budgets, hostile-input anti-spoofing guards, env overrides,
and bit-identical algorithmic optimizations on large (25-100 page) digital contracts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

import pytest

from app.core import config, jobs
from app.engines import budget_tier, clause_aligner as aligner, compact_alignment as ca
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
from app.engines.entity_delta import pair_entities
from app.parsers.contract_parser import TABLE_PARSE_BUDGET_WARNING, parse_contract_pages, parse_contract_text
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_pdf_pages(
    num_pages: int,
    *,
    clauses_per_page: int = 8,
    include_tables_every: int = 0,
    mutate_every: int = 0,
) -> list[dict]:
    """Build realistic multi-page PDF_DIGITAL page dicts with distinct legal prose, numbers, and tables."""
    topics = (
        "thanh toán đợt nghiệm thu kỹ thuật",
        "bảo hành thiết bị cơ điện trung tâm",
        "bàn giao hồ sơ hoàn công công trình",
        "vận chuyển vật tư chuyên dụng kho bãi",
        "kiểm định chất lượng lô hàng nhập khẩu",
        "bảo mật dữ liệu vận hành hệ thống mạng",
        "phạt chậm tiến độ cung ứng linh kiện",
        "đối soát chứng từ thuế giá trị gia tăng",
    )
    pages = []
    art_num = 0
    for p in range(1, num_pages + 1):
        lines = []
        art_num += 1
        topic = topics[(p - 1) % len(topics)]
        lines.append(f"Điều {art_num}. Quy định {topic} trang {p}")
        for c in range(1, clauses_per_page + 1):
            idx = (p - 1) * clauses_per_page + c
            amt = 10 + (idx % 85)
            days = 15 + (idx % 40)
            if mutate_every and idx % mutate_every == 0:
                amt += 5
                days += 10
            lines.append(
                f"{c}. Bên B phải thực hiện hạng mục HM{idx:04d} thuộc {topic} "
                f"với giá trị {amt}.000.000 đồng trong thời hạn {days} ngày làm việc."
            )
        if include_tables_every and p % include_tables_every == 0:
            price = 250 if (mutate_every and p % mutate_every == 0) else 200
            lines.append("Mã | Hạng mục | ĐVT | SL | Đơn giá | Thành tiền | Ghi chú")
            for r in range(1, 9):
                code = f"TB{p:03d}_{r:02d}"
                lines.append(
                    f"{code} | Thiết bị trạm {p} mục {r} | Bộ | {r} | {price}.000 | {r * price}.000 | Đạt chuẩn"
                )
        pages.append({
            "page_number": p,
            "text": "\n".join(lines),
            "width": 595.0,
            "height": 842.0,
            "warnings": [],
        })
    return pages


def test_default_constants_unchanged():
    """Every existing config constant default and hostile-input cap stays untouched."""
    assert config.MAX_UPLOAD_FILE_BYTES == 15 * 1024 * 1024
    assert config.MAX_PDF_PAGES == 100
    assert config.MAX_TEXT_CHARS == 500_000
    assert config.MAX_COMBINING_MARKS_PER_CHAR == 16
    assert config.COMPARISON_TIMEOUT_SECONDS == 30.0
    assert config.MAX_WORKER_MEMORY_BYTES == 768 * 1024 * 1024
    assert config.MAX_WORKER_AS_BYTES == 1536 * 1024 * 1024
    assert config.MAX_STRUCTURE_NODES == 3_000
    assert config.MAX_ALIGNMENT_PAIRS == 50_000
    assert config.MAX_INDEX_POSTINGS == 2_000_000
    assert config.MAX_SCORE_WORK == 5_000_000
    assert config.MAX_ASSIGNMENT_DIMENSION == 256
    assert config.MAX_ASSIGNMENT_CUBIC == 256 ** 3
    assert config.MAX_LIS_WORK == 1_000_000
    assert config.MAX_DIFF_PAIR_WORK == 2_000_000
    assert config.MAX_DIFF_TOTAL_WORK == 10_000_000
    assert config.MAX_RECOVERY_WORK == 500_000
    assert config.MAX_CHANGE_OPCODES == 50_000
    assert config.MAX_COMPACT_BYTES == 8 * 1024 * 1024
    assert config.MAX_B3_ENTITIES_PER_NODE == 64
    assert config.MAX_B3_ENTITIES_TOTAL == 512
    assert config.MAX_B3_PAIR_CANDIDATES == 256
    assert config.MAX_B3_PAIR_CANDIDATES_TOTAL == 100_000
    assert config.MAX_B3_TOKEN_OPERATIONS == 20_000
    assert config.MAX_PARSE_TABLE_CELLS == 4_000
    assert config.MAX_TABLE_CELLS_TOTAL == 4_000
    assert config.MAX_TABLE_ENTITIES_TOTAL == 2_048


def test_documents_within_default_budgets_behave_byte_identically():
    """Documents fitting today's default budgets produce byte-for-byte identical wire JSON."""
    old_pages = _make_pdf_pages(4, clauses_per_page=5, include_tables_every=2)
    new_pages = _make_pdf_pages(4, clauses_per_page=5, include_tables_every=2, mutate_every=7)
    old_tree = parse_contract_pages(old_pages, "PDF_DIGITAL")
    new_tree = parse_contract_pages(new_pages, "PDF_DIGITAL")

    assert budget_tier.resolve_alignment_budget_kwargs(old_tree, new_tree) == {}
    baseline_bytes = serialize_structured_response(ca.build_result(old_tree, new_tree, budget=AlignmentBudget()))
    tiered_bytes = serialize_structured_response(ca.build_result(old_tree, new_tree))
    assert tiered_bytes == baseline_bytes

    # Even on a 15-page MEDIUM document that already fits inside default caps (few entities),
    # wire output with tiered budget vs default AlignmentBudget is byte-identical.
    light_pages_old = [
        {
            "page_number": p,
            "text": (
                f"Điều {p}. Quy định vận hành phân xưởng kỹ thuật số hiệu PX{p:03d}\n"
                f"1. Hai bên phối hợp kiểm tra hiện trạng máy móc thiết bị phân xưởng PX{p:03d} "
                f"định kỳ theo đúng quy trình vận hành chuẩn đã thống nhất giữa hai đơn vị.\n"
                f"2. Biên bản xác nhận kiểm tra hiện trạng kỹ thuật phân xưởng PX{p:03d} "
                f"được lập thành văn bản có chữ ký đại diện có thẩm quyền của các bên."
            ),
            "warnings": [],
        }
        for p in range(1, 16)
    ]
    light_pages_new = list(light_pages_old)
    light_pages_new[5] = {
        **light_pages_old[5],
        "text": light_pages_old[5]["text"].replace("định kỳ", "hằng quý"),
    }
    lo_tree = parse_contract_pages(light_pages_old, "PDF_DIGITAL")
    ln_tree = parse_contract_pages(light_pages_new, "PDF_DIGITAL")
    info = budget_tier.classify_pair_tier(lo_tree, ln_tree)
    assert info["volume_tier"] == "MEDIUM"
    assert serialize_structured_response(ca.build_result(lo_tree, ln_tree)) == serialize_structured_response(
        ca.build_result(lo_tree, ln_tree, budget=AlignmentBudget())
    )


def test_tier_progression_and_decoupled_volume_vs_alignment_tiers():
    """Tier progression scales cleanly across 15p / 45p / 70p PDFs and decouples volume from node count."""
    # 1. Plain text NEVER leaves STANDARD tier regardless of length/nodes
    big_txt = "\n".join(
        f"Điều {i}. Quy định hạng mục kỹ thuật chuyên ngành số {i:04d}\n"
        f"1. Bên B thực hiện đầy đủ công việc nghiệm thu gói thầu số {i:04d} với giá 50.000.000 đồng."
        for i in range(1, 220)
    )
    txt_tree = parse_contract_text(big_txt)
    txt_info = budget_tier.classify_pair_tier(txt_tree, txt_tree)
    assert txt_info["volume_tier"] == "STANDARD"
    assert txt_info["alignment_tier"] == "STANDARD"
    assert txt_info["budget_kwargs"] == {}

    # 2. 25p dense PDF -> MEDIUM volume & MEDIUM alignment
    t25 = parse_contract_pages(_make_pdf_pages(25, clauses_per_page=8), "PDF_DIGITAL")
    i25 = budget_tier.classify_pair_tier(t25, t25)
    assert i25["volume_tier"] == "MEDIUM"
    assert i25["alignment_tier"] == "MEDIUM"
    assert i25["budget_kwargs"]["max_b3_entities"] == 2_500
    assert i25["budget_kwargs"]["max_score_work"] == 10_000_000

    # 3. 45p quote-style PDF with only 45 nodes (1 node/page, modeling real_50) ->
    #    LARGE volume tier (for B3 & tables) but STANDARD alignment tier (score_work stays default!)
    quote_pages = [
        {
            "page_number": p,
            "text": (
                f"Điều {p}. Báo giá thiết bị y tế gói thầu GT{p:03d}\n"
                + "\n".join(
                    f"Danh mục thiết bị chuyên dụng lô {p} dòng {k}: trị giá {10 + k}.000.000 đồng, "
                    f"bảo hành {12 + (k % 12)} tháng tại bệnh viện đa khoa khu vực tỉnh."
                    for k in range(1, 7)
                )
            ),
            "warnings": [],
        }
        for p in range(1, 46)
    ]
    q_tree = parse_contract_pages(quote_pages, "PDF_DIGITAL")
    q_info = budget_tier.classify_pair_tier(q_tree, q_tree)
    assert q_info["volume_tier"] == "LARGE"
    assert q_info["alignment_tier"] == "STANDARD"
    assert q_info["budget_kwargs"]["max_b3_entities"] == 5_000
    assert q_info["budget_kwargs"]["max_table_cells"] == 16_000
    assert "max_score_work" not in q_info["budget_kwargs"]

    # 4. 70p dense PDF -> XLARGE volume & XLARGE alignment, bounded by HARD_CEILINGS
    t70 = parse_contract_pages(_make_pdf_pages(70, clauses_per_page=9), "PDF_DIGITAL")
    i70 = budget_tier.classify_pair_tier(t70, t70)
    assert i70["volume_tier"] == "XLARGE"
    assert i70["alignment_tier"] == "XLARGE"
    for key, val in i70["budget_kwargs"].items():
        assert val <= budget_tier.HARD_CEILINGS[key]

    # 5. Asymmetric pair (1-page stub vs 70-page PDF) stays STANDARD
    t1 = parse_contract_pages(_make_pdf_pages(1, clauses_per_page=5), "PDF_DIGITAL")
    asym = budget_tier.classify_pair_tier(t1, t70)
    assert asym["volume_tier"] == "STANDARD"
    assert asym["alignment_tier"] == "STANDARD"
    assert asym["budget_kwargs"] == {}


def test_hostile_small_files_cannot_spoof_large_tier_and_fail_fast():
    """Blank pages, cloned pages, identical-body spam, and crammed trailing clauses stay STANDARD/capped."""
    # Hostile A: 85 blank/stub pages + 1 page with 230 empty headings -> must NOT unlock tier, fails fast!
    stub_pages_old = [{"page_number": p, "text": "", "warnings": []} for p in range(1, 86)]
    stub_pages_new = [{"page_number": p, "text": "", "warnings": []} for p in range(1, 86)]
    stub_pages_old.append({
        "page_number": 86,
        "text": "\n".join(["Điều 1: Bản cũ.", *(f"Điều {i}: A." for i in range(2, 232))]),
        "warnings": [],
    })
    stub_pages_new.append({
        "page_number": 86,
        "text": "\n".join(["Điều 1: Bản mới.", *(f"Điều {i}: A." for i in range(2, 233))]),
        "warnings": [],
    })
    h_blank_old = parse_contract_pages(stub_pages_old, "PDF_DIGITAL")
    h_blank_new = parse_contract_pages(stub_pages_new, "PDF_DIGITAL")
    assert budget_tier.classify_pair_tier(h_blank_old, h_blank_new)["volume_tier"] == "STANDARD"
    with pytest.raises(AlignmentBudgetError):
        ca.build_result(h_blank_old, h_blank_new)

    # Hostile B: 80 copy-pasted identical 300-char pages + 1 page with 230 empty headings -> STANDARD, fails fast!
    repeated_text = (
        "Bản thảo hợp đồng cung cấp dịch vụ bảo trì hệ thống kỹ thuật tòa nhà văn phòng trung tâm "
        "theo tiêu chuẩn vận hành an toàn phòng cháy chữa cháy và quy chuẩn xây dựng hiện hành."
    ) * 2
    cloned_old = [{"page_number": p, "text": repeated_text, "warnings": []} for p in range(1, 81)]
    cloned_new = [{"page_number": p, "text": repeated_text, "warnings": []} for p in range(1, 81)]
    cloned_old.append({
        "page_number": 81,
        "text": "\n".join(["Điều 1: Bản cũ.", *(f"Điều {i}: A." for i in range(2, 232))]),
        "warnings": [],
    })
    cloned_new.append({
        "page_number": 81,
        "text": "\n".join(["Điều 1: Bản mới.", *(f"Điều {i}: A." for i in range(2, 233))]),
        "warnings": [],
    })
    h_cloned_old = parse_contract_pages(cloned_old, "PDF_DIGITAL")
    h_cloned_new = parse_contract_pages(cloned_new, "PDF_DIGITAL")
    assert budget_tier.classify_pair_tier(h_cloned_old, h_cloned_new)["volume_tier"] == "STANDARD"
    with pytest.raises(AlignmentBudgetError):
        ca.build_result(h_cloned_old, h_cloned_new)

    # Hostile C: 45 distinct pages where 400 clauses repeat the exact same body behind different labels
    same_body = "Bên A thanh toán đầy đủ giá trị hợp đồng cho Bên B đúng thời hạn quy định."
    spam_pages = []
    c_id = 0
    for p in range(1, 46):
        lines = [f"Điều {p}. Nội dung chuyên biệt riêng của trang thứ {p:03d} mã hiệu ĐP{p:04d} khác biệt hoàn toàn."]
        for _ in range(9):
            c_id += 1
            lines.append(f"{(c_id % 9) + 1}. {same_body}")
        spam_pages.append({"page_number": p, "text": "\n".join(lines), "warnings": []})
    h_body_spam = parse_contract_pages(spam_pages, "PDF_DIGITAL")
    spam_info = budget_tier.classify_pair_tier(h_body_spam, h_body_spam)
    assert spam_info["alignment_tier"] == "STANDARD"
    assert "max_score_work" not in spam_info["budget_kwargs"]

    # Hostile D: 65 pages of prose inside 1 article + 520 distinct clauses crammed onto 2 trailing pages
    crammed_pages = [
        {
            "page_number": 1,
            "text": "Điều 1. Mở đầu hợp đồng tổng thầu thiết kế cung cấp thiết bị công nghệ và thi công xây dựng\n"
                    + ("Nội dung mô tả chi tiết phạm vi công việc trang 1 mã số PV0001. " * 6),
            "warnings": [],
        }
    ]
    for p in range(2, 66):
        crammed_pages.append({
            "page_number": p,
            "text": (f"Tiếp tục phạm vi kỹ thuật riêng biệt tại trang {p:03d} mã hạng mục KT{p:04d} " * 6),
            "warnings": [],
        })
    for p in (66, 67):
        lines = [f"Điều {p}. Phụ lục điều khoản dồn nén trang {p}"]
        for k in range(1, 265):
            uid = (p - 66) * 265 + k
            lines.append(f"{k}. Nghĩa vụ riêng biệt khoản mục số {uid:04d} kiểm tra hồ sơ nghiệm thu đợt {uid}.")
        crammed_pages.append({"page_number": p, "text": "\n".join(lines), "warnings": []})
    h_crammed = parse_contract_pages(crammed_pages, "PDF_DIGITAL")
    crammed_info = budget_tier.classify_pair_tier(h_crammed, h_crammed)
    assert crammed_info["alignment_tier"] == "STANDARD"
    assert "max_score_work" not in crammed_info["budget_kwargs"]


def test_large_legitimate_pdf_completes_dense_b3_and_tables_and_preserves_explicit_partial_above_ceiling():
    """65p dense PDF with >4,000 table cells per doc and >1,000 B3 entities completes cleanly;
    exceeding the 12,000-cell XLARGE ceiling still yields explicit PARTIAL (never silent COMPLETE)."""
    old_pages = _make_pdf_pages(65, clauses_per_page=8, include_tables_every=1)
    new_pages = _make_pdf_pages(65, clauses_per_page=8, include_tables_every=1, mutate_every=11)
    # 65 tables x (9 rows x 7 cols = 63 cells) = 4,095 cells per doc (> 4,000 default!) and 8,190 pair table_cells!
    old_tree = parse_contract_pages(old_pages, "PDF_DIGITAL")
    new_tree = parse_contract_pages(new_pages, "PDF_DIGITAL")
    parsed_cells = sum(
        len(g["rows"]) * g["col_count"] for n in old_tree["nodes"] for g in n.get("table_grids", ())
    )
    assert 4_000 < parsed_cells <= 12_000
    assert not old_tree["warnings"]

    res = ca.build_result(old_tree, new_tree)
    StructuredComparisonResponse.model_validate(res)
    assert res["routing_metadata"]["processing_status"] == "COMPLETE"
    assert res["semantic_stage"]["status"] == "COMPLETE"
    complete_tables = sum(
        1 for r in res["alignments"] for td in r.get("table_diffs", ()) if td["table_status"] == "COMPLETE"
    )
    assert complete_tables == 65
    total_entities = sum(len(r["old_entities"]) + len(r["new_entities"]) for r in res["alignments"])
    assert total_entities > 1_000

    # Above the 12,000-cell XLARGE parse ceiling -> explicit TABLE_PARSE_BUDGET_EXCEEDED & PARTIAL!
    huge_table_pages = []
    for p in range(1, 65):
        header = "Mã | Hạng mục | ĐVT | SL | Đơn giá | Thành tiền | Ghi chú"
        rows = [
            f"M{p:02d}_{r:02d} | Vật tư xây lắp công trình trang {p} dòng {r} | Cái | {r} | 100.000 | {r * 100}.000 | Tốt"
            for r in range(1, 32)
        ]  # 32 rows x 7 cols = 224 cells/page x 64 pages = 14,336 cells > 12,000 ceiling!
        huge_table_pages.append({
            "page_number": p,
            "text": f"Điều {p}. Bảng khối lượng trang {p}\n{header}\n" + "\n".join(rows),
            "warnings": [],
        })
    huge_tree = parse_contract_pages(huge_table_pages, "PDF_DIGITAL")
    assert any(w.startswith(TABLE_PARSE_BUDGET_WARNING + ":") for w in huge_tree["warnings"])
    huge_res = ca.build_result(huge_tree, huge_tree)
    assert huge_res["routing_metadata"]["processing_status"] == "PARTIAL"
    assert TABLE_PARSE_BUDGET_WARNING in huge_res["routing_metadata"]["limitations"]


def test_adversarial_single_subproblem_entity_pairing_fails_fast():
    """50x50 identical-type changed entities in a single node fail fast without big-int Hungarian blowup."""
    old_ents = [
        {
            "entity_id": f"o{i}",
            "signal_type": "MONEY",
            "raw_text": f"{100 + i} USD",
            "char_start": i * 10,
            "char_end": i * 10 + 7,
            "money_amount": str(100 + i),
            "money_currency": "USD",
        }
        for i in range(50)
    ]
    new_ents = [
        {
            "entity_id": f"n{i}",
            "signal_type": "MONEY",
            "raw_text": f"{500 + i} USD",
            "char_start": i * 10,
            "char_end": i * 10 + 7,
            "money_amount": str(500 + i),
            "money_currency": "USD",
        }
        for i in range(50)
    ]
    changes = [{"type": "replace", "old_span": {"start": 0, "end": 500}, "new_span": {"start": 0, "end": 500}}]
    t0 = time.perf_counter()
    with pytest.raises(AlignmentResultTooLargeError, match="B3 entity pairing limit exceeded"):
        pair_entities(old_ents, new_ents, changes, max_candidates=16_384)
    assert time.perf_counter() - t0 < 0.2


def test_environment_overrides_take_precedence_and_reject_invalid_values():
    """Valid env vars override tiered raises (both pinning down and raising); invalid values fall back safely."""
    probe = (
        "import json\n"
        "from app.core import config\n"
        "from app.engines import budget_tier\n"
        "from app.parsers.contract_parser import parse_contract_pages\n"
        "pages = [\n"
        "  {'page_number': p, 'text': f'Điều {p}. Quy định trang {p}\\n' + '\\n'.join(\n"
        "      f'{k}. Nghĩa vụ thanh toán gói thầu {p}_{k} giá trị {10+k} triệu đồng trong 30 ngày.'\n"
        "      for k in range(1, 9)\n"
        "  ), 'warnings': []}\n"
        "  for p in range(1, 45)\n"
        "]\n"
        "tree = parse_contract_pages(pages, 'PDF_DIGITAL')\n"
        "info = budget_tier.classify_pair_tier(tree, tree)\n"
        "parse_lim = budget_tier.resolve_parse_table_cell_budget('PDF_DIGITAL', 44, tree['lines'])\n"
        "print(json.dumps({\n"
        "  'vol': info['volume_tier'],\n"
        "  'align': info['alignment_tier'],\n"
        "  'kw': info['budget_kwargs'],\n"
        "  'parse_lim': parse_lim,\n"
        "  'cfg_score': config.MAX_SCORE_WORK,\n"
        "  'cfg_b3': config.MAX_B3_ENTITIES_TOTAL,\n"
        "}))\n"
    )
    # 1. Explicit pin-down via env overrides LARGE tier raises!
    env = dict(os.environ)
    env["MAX_SCORE_WORK"] = "5000000"
    env["MAX_B3_ENTITIES_TOTAL"] = "300"
    env["MAX_PARSE_TABLE_CELLS"] = "1500"
    out = subprocess.run([sys.executable, "-B", "-c", probe], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    pinned = json.loads(out.stdout.strip())
    assert pinned["vol"] == "LARGE"
    assert pinned["align"] == "LARGE"
    assert pinned["kw"]["max_score_work"] == 5_000_000
    assert pinned["kw"]["max_b3_entities"] == 300
    assert pinned["parse_lim"] == 1_500

    # 2. Invalid env values fall back cleanly to defaults, allowing normal tiering to operate safely
    bad_env = dict(os.environ)
    bad_env["MAX_SCORE_WORK"] = "not-an-int"
    bad_env["MAX_B3_ENTITIES_TOTAL"] = "-10"
    bad_env["MAX_PARSE_TABLE_CELLS"] = "999999999"
    out_bad = subprocess.run(
        [sys.executable, "-B", "-c", probe], cwd=REPO_ROOT, env=bad_env, capture_output=True, text=True, timeout=30,
    )
    assert out_bad.returncode == 0, out_bad.stderr
    fallback = json.loads(out_bad.stdout.strip())
    assert fallback["cfg_score"] == 5_000_000
    assert fallback["cfg_b3"] == 512
    assert fallback["kw"]["max_score_work"] == 25_000_000
    assert fallback["kw"]["max_b3_entities"] == 5_000
    assert fallback["parse_lim"] == 8_000


@pytest.mark.parametrize("seed", [11, 29, 47, 83, 131])
def test_retained_competition_skip_is_bit_and_budget_identical(seed):
    """_score_retained_competition fast skip produces identical records AND identical budget counters."""
    rng = random.Random(seed)
    vocab = (
        "thanh", "toán", "nghiệm", "thu", "bảo", "hành", "vận", "chuyển", "kho", "bãi",
        "thiết", "bị", "hồ", "sơ", "chậm", "phạt", "thuế", "kiểm", "định", "giao",
    )
    boilerplate = "Các bên cam kết phối hợp thực hiện đúng quy định pháp luật hiện hành."

    def build_side(prefix: str, spec_list: list[tuple[str | None, list[str]]]):
        nodes = []
        for a_idx, (title, clauses) in enumerate(spec_list):
            aid = f"{prefix}-a{a_idx}"
            cids = [f"{aid}-c{j}" for j in range(len(clauses))]
            nodes.append({
                "node_id": aid,
                "node_type": "ARTICLE",
                "parent_id": None,
                "children": cids,
                "own_text": f"Điều {a_idx + 1}. {title or ''}".strip(),
                "title": title,
                "number_label": f"Điều {a_idx + 1}",
                "section_context": None,
            })
            for j, c_body in enumerate(clauses):
                nodes.append({
                    "node_id": cids[j],
                    "node_type": "CLAUSE",
                    "parent_id": aid,
                    "children": [],
                    "own_text": f"{j + 1}. {c_body}",
                    "title": None,
                    "number_label": str(j + 1),
                    "section_context": None,
                })
        return nodes

    old_specs = []
    for a in range(18):
        title = f"Mục {a % 5}" if rng.random() < 0.7 else None
        cl_list = []
        for c in range(6):
            if rng.random() < 0.15:
                cl_list.append(boilerplate)
            else:
                cl_list.append(" ".join(rng.choices(vocab, k=rng.randint(8, 18))) + f" mã {a}_{c}")
        old_specs.append((title, cl_list))

    new_specs = []
    for a, (title, cl_list) in enumerate(old_specs):
        new_cl = list(cl_list)
        if rng.random() < 0.4 and new_cl:
            idx = rng.randrange(len(new_cl))
            new_cl[idx] = new_cl[idx] + " bổ sung điều chỉnh"
        if rng.random() < 0.25 and len(new_cl) > 2:
            del new_cl[rng.randrange(len(new_cl))]
        if rng.random() < 0.25:
            new_cl.append(" ".join(rng.choices(vocab, k=10)) + f" mới {a}")
        new_specs.append((title, new_cl))
    # Move a clause across articles to exercise orphan recovery & retained competition
    if len(new_specs) >= 4 and new_specs[1][1]:
        moved_clause = new_specs[1][1].pop(0)
        new_specs[3][1].append(moved_clause)

    old_nodes = build_side("old", old_specs)
    new_nodes = build_side("new", new_specs)

    b_opt = AlignmentBudget(max_score_work=50_000_000, max_pairs=200_000)
    b_ref = AlignmentBudget(max_score_work=50_000_000, max_pairs=200_000)
    b_exh = AlignmentBudget(max_score_work=50_000_000, max_pairs=200_000)

    res_opt = aligner.align_documents(old_nodes, new_nodes, budget=b_opt, enable_retained_skip=True)
    res_ref = aligner.align_documents(old_nodes, new_nodes, budget=b_ref, enable_retained_skip=False)
    res_exh = aligner.align_documents(
        old_nodes, new_nodes, budget=b_exh, enable_pruning=False, enable_e5=False, enable_retained_skip=False,
    )
    assert res_opt == res_ref
    assert res_opt == res_exh
    assert b_opt.used == b_ref.used


def test_compact_size_upper_bound_is_conservative_and_enforces_exact_boundary(monkeypatch):
    """_structured_json_upper_bound never underestimates wire JSON bytes and triggers exact check near cap."""
    old_tree = parse_contract_pages(_make_pdf_pages(5, clauses_per_page=4, include_tables_every=2), "PDF_DIGITAL")
    new_tree = parse_contract_pages(
        _make_pdf_pages(5, clauses_per_page=4, include_tables_every=2, mutate_every=3), "PDF_DIGITAL",
    )
    res = ca.build_result(old_tree, new_tree)
    exact_wire = serialize_structured_response(res)
    raw_wire = json.dumps(res, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    upper = jobs._structured_json_upper_bound(res, len(raw_wire))
    assert upper >= len(exact_wire)

    # Exact boundary enforcement when MAX_COMPACT_BYTES is set right around len(exact_wire)
    monkeypatch.setattr(config, "MAX_COMPACT_BYTES", len(exact_wire) + 64)
    # Only test JSON cap (ensure pickle cap doesn't trip first if pickle is slightly larger)
    pickle_len = len(__import__("pickle").dumps(("ok", res)))
    monkeypatch.setattr(config, "MAX_COMPACT_BYTES", max(len(exact_wire), pickle_len))
    jobs.check_compact_size(res)

    monkeypatch.setattr(config, "MAX_COMPACT_BYTES", len(exact_wire) - 1)
    with pytest.raises(AlignmentResultTooLargeError):
        jobs.check_compact_size(res)


def test_synth_25_pdf_completes_in_worker_when_data_present():
    """End-to-end worker verification on synth_25: previously PARTIAL (512 B3 cap), now COMPLETE."""
    old_pdf = REPO_ROOT / "experiments" / "limits" / "data" / "synth_25_old.pdf"
    new_pdf = REPO_ROOT / "experiments" / "limits" / "data" / "synth_25_new.pdf"
    if not old_pdf.exists() or not new_pdf.exists():
        pytest.skip("synth_25 benchmark PDFs not present")
    from app.services.structured_comparison_service import compare_structured_document

    with old_pdf.open("rb") as fo, new_pdf.open("rb") as fn:
        res = compare_structured_document("synth_25_old.pdf", fo, "synth_25_new.pdf", fn)
    assert res["routing_metadata"]["processing_status"] == "COMPLETE"
    assert res["semantic_stage"]["status"] == "COMPLETE"
    assert len(res["alignments"]) >= 340


@pytest.mark.parametrize("clauses_per_page,repeats,varied_pages", [
    (0, 1, False), (0, 5, False), (9, 5, False), (9, 5, True),
])
def test_near_duplicate_pdf_pages_do_not_unlock_raised_budgets(clauses_per_page, repeats, varied_pages):
    words = (
        "bên cung cấp phải thực hiện đầy đủ nghĩa vụ bảo hành vận chuyển "
        "và nghiệm thu thiết bị đúng thời hạn theo điều kiện hợp đồng"
    ).split() * repeats
    if repeats == 1:
        words = (
            "contractor obligations equipment inspection manufacturing supplier warranty verification "
            "installation documentation certification transportation reimbursement management"
        ).split()

    def build_side(side):
        rng = random.Random(96)
        pages = []
        for page in range(1, 63):
            if clauses_per_page:
                lines = [f"Điều {page}. Nghĩa vụ thực hiện hợp đồng"]
                for clause in range(1, clauses_per_page + 1):
                    index = (page - 1) * clauses_per_page + clause
                    first = f"qa{chr(97 + index // 26)}{chr(97 + index % 26)}"
                    second = f"{side}b{chr(97 + index // 26)}{chr(97 + index % 26)}"
                    body = [*words[:12], first, *words[12:75], second, *words[75:]]
                    lines.append(f"Khoản {clause}. {' '.join(body)}.")
                if varied_pages:
                    lines.append(f"Khoản 10. {' '.join(rng.choices(words, k=100))}.")
            else:
                lines = [" ".join([*words[:12], str(page), *words[12:]])]
            pages.append({"page_number": page, "text": "\n".join(lines), "warnings": []})
        return parse_contract_pages(pages, "PDF_DIGITAL")

    old, new = build_side("x"), build_side("y")
    info = budget_tier.classify_pair_tier(old, new)
    assert info["volume_tier"] == ("XLARGE" if varied_pages else "STANDARD")
    assert info["alignment_tier"] == "STANDARD"
    assert "max_score_work" not in info["budget_kwargs"]
    assert "max_pairs" not in info["budget_kwargs"]
    if not varied_pages:
        assert info["budget_kwargs"] == {}
    if clauses_per_page:
        assert old["page_count"] == 62
        assert len(old["nodes"]) >= 500
        with pytest.raises(AlignmentBudgetError, match=r"score_work \d+ > 5000000"):
            ca.build_result(old, new)


def test_tier_uses_import_time_override_state(monkeypatch):
    was_overridden = budget_tier._is_explicitly_overridden("MAX_SCORE_WORK")
    monkeypatch.setenv("MAX_SCORE_WORK", str(config.MAX_SCORE_WORK))
    assert budget_tier._is_explicitly_overridden("MAX_SCORE_WORK") is was_overridden


def test_worker_deadline_only_applies_to_automatically_raised_budgets():
    large = parse_contract_pages(_make_pdf_pages(25), "PDF_DIGITAL")
    with pytest.raises(AlignmentBudgetError, match="exhausted its processing time budget"):
        ca.build_result(large, large, tier_deadline=0)

    small = parse_contract_pages(_make_pdf_pages(1), "PDF_DIGITAL")
    assert ca.build_result(small, small, tier_deadline=0) == ca.build_result(small, small)


def test_worker_validates_structured_response_before_json_encoding():
    from pydantic import ValidationError

    tree = parse_contract_text("Điều 1. Quy định")
    result = ca.build_result(tree, tree)
    result["warnings"] = "not a list"
    with pytest.raises(ValidationError, match="warnings"):
        jobs.check_compact_size(result)


def test_generated_pdf_pair_completes_with_raised_b3_budget_in_worker(tmp_path, capfd):
    from app.services.structured_comparison_service import compare_structured_document
    from experiments.limits.stress_pdfs import write_pdf

    def pages(side):
        for page in range(1, 26):
            lines = [f"Điều {page}. Equipment warranty schedule for lot {page}"]
            for clause in range(1, 11):
                index = 10 * page + clause
                amount = 1000 + index + (side if index == 11 else 0)
                lines.append(
                    f"Khoản {clause}. Equipment item M{index} includes a service fee "
                    f"of {amount} USD and a 20% discount until 15/06/2026."
                )
            yield lines

    old, new = tmp_path / "old.pdf", tmp_path / "new.pdf"
    write_pdf(old, pages(0), per_glyph=False, extra_ops=0)
    write_pdf(new, pages(1), per_glyph=False, extra_ops=0)
    with old.open("rb") as fo, new.open("rb") as fn:
        result = compare_structured_document(old.name, fo, new.name, fn)
    assert result["routing_metadata"]["processing_status"] == "COMPLETE"
    assert result["semantic_stage"]["status"] == "COMPLETE"
    assert sum(len(r["old_entities"]) + len(r["new_entities"]) for r in result["alignments"]) > 512
    assert "Structured PDF budget tier volume=MEDIUM" in capfd.readouterr().err


@pytest.mark.parametrize("table_heavy", [False, True])
def test_pdf_score_budget_keeps_anchored_content(table_heavy, monkeypatch):
    monkeypatch.setattr(config, "MAX_SCORE_WORK", 100)
    old_pages, new_pages = [], []
    for page in range(1, 5):
        caption = f"Điều {page}. Materials delivery schedule {page}"
        if table_heavy:
            old_body = "\nCode | Item | Qty\n01 | Cable | 15\n02 | Motor | 24"
            new_body = old_body.replace("Motor | 24", "Motor | 27")
        else:
            old_body = f"\nKhoản 1. The supplier shall file a signed inspection notice for shipment X{page:03d}."
            new_body = old_body
        old_pages.append({"page_number": page, "text": caption + old_body})
        new_pages.append({"page_number": page, "text": caption + new_body})
    old = parse_contract_pages(old_pages, "PDF_DIGITAL")
    new = parse_contract_pages(new_pages, "PDF_DIGITAL")
    result = StructuredComparisonResponse.model_validate(ca.build_result(old, new, force_full_structured=True))
    assert result.routing_metadata.processing_status == "PARTIAL"
    assert "ALIGNMENT_ANALYSIS_INCOMPLETE" in result.routing_metadata.limitations
    decision, = [item for item in result.routing_metadata.decisions if item.scope == "alignment"]
    assert decision.route_class == "BUDGET_LIMITED"
    assert "score_work" in decision.reason
    assert {row.old_node_id for row in result.alignments} == {node.node_id for node in result.old_document.nodes}
    assert {row.new_node_id for row in result.alignments} == {node.node_id for node in result.new_document.nodes}
    if table_heavy:
        assert len(result.alignments) == len(old_pages)
        assert all(row.table_diffs and row.table_diffs[0].table_status == "COMPLETE"
                   for row in result.alignments)
    else:
        assert all(row.alignment_stage == "EXACT_ANCHOR" for row in result.alignments)


def test_pdf_score_budget_refuses_without_anchored_coverage(monkeypatch):
    monkeypatch.setattr(config, "MAX_SCORE_WORK", 100)
    old = parse_contract_pages([{"page_number": 1, "text": "Điều 1. Equipment delivery inspection and approval"}],
                               "PDF_DIGITAL")
    new = parse_contract_pages([{"page_number": 1, "text": "Điều 1. General terms for registry submissions"}],
                               "PDF_DIGITAL")
    with pytest.raises(AlignmentBudgetError, match="score_work"):
        ca.build_result(old, new, force_full_structured=True)


@pytest.mark.parametrize("edit", ["unique_clause", "duplicate_boilerplate"])
def test_pdf_score_budget_keeps_edited_clause_visible(edit, monkeypatch):
    monkeypatch.setattr(config, "MAX_SCORE_WORK", 100)
    boilerplate = "The supplier shall pay undisputed invoices within thirty (30) days of receipt."

    def build(side):
        pages = []
        for page in range(1, 41):
            party = "seller" if side == "new" and edit == "unique_clause" and page == 11 else "buyer"
            lines = [
                f"Điều {page}. Unique subject number {page} governing item {page:03d}",
                f"Khoản 1. Specific obligation for work package {page:03d} with reference ZX{page:04d}.",
                f"Khoản 2. Inspection report {page:03d} must be filed by the {party}.",
            ]
            if page in (3, 11, 25, 31):
                body = boilerplate
                if side == "new" and edit == "duplicate_boilerplate" and page == 11:
                    body = body.replace("thirty (30)", "three (3)")
                lines.append(f"Khoản 3. {body}")
            pages.append({"page_number": page, "text": "\n".join(lines)})
        return parse_contract_pages(pages, "PDF_DIGITAL")

    result = StructuredComparisonResponse.model_validate(
        ca.build_result(build("old"), build("new"), force_full_structured=True)
    )
    warning = "ALIGNMENT_ANALYSIS_INCOMPLETE"
    assert result.routing_metadata.processing_status == "PARTIAL"
    assert warning in result.routing_metadata.limitations
    assert warning in result.warnings
    assert all(row.needs_review and warning in row.warnings for row in result.alignments)

    affected_clause = "Khoản 2." if edit == "unique_clause" else "Khoản 3."
    old_marker, new_marker = ("buyer", "seller") if edit == "unique_clause" else ("(30)", "(3)")
    for side, document, marker in [
        ("old", result.old_document, old_marker), ("new", result.new_document, new_marker),
    ]:
        article, = [node for node in document.nodes if node.own_text.startswith("Điều 11.")]
        clause, = [
            node for node in document.nodes
            if node.parent_id == article.node_id and node.own_text.startswith(affected_clause)
        ]
        assert marker in clause.own_text
        row, = [row for row in result.alignments if getattr(row, f"{side}_node_id") == clause.node_id]
        assert row.category in {"MODIFIED", "DELETED" if side == "old" else "ADDED"}


def test_pdf_score_fallback_has_own_table_score_allowance(monkeypatch):
    monkeypatch.setattr(config, "MAX_SCORE_WORK", 100)

    def build(edited):
        pages = []
        for page in range(1, 41):
            lines = [
                f"Điều {page}. Materials delivery schedule {page}",
                f"Code {page} | Item | Unit | Qty | Batch | Depot | State",
            ]
            for row in range(1, 11):
                qty = 999 if edited and (page, row) == (12, 3) else 100 + 7 * row + page
                lines.append(
                    f"S{page:03d}R{row:02d} | cable type {row} | unit | {qty}"
                    f" | lot-{page}-{row} | Depot {row % 3} | received"
                )
            pages.append({"page_number": page, "text": "\n".join(lines)})
        return parse_contract_pages(pages, "PDF_DIGITAL")

    result = StructuredComparisonResponse.model_validate(
        ca.build_result(build(False), build(True), force_full_structured=True)
    )
    assert "ALIGNMENT_ANALYSIS_INCOMPLETE" in result.routing_metadata.limitations
    tables = [table for row in result.alignments for table in row.table_diffs]
    assert len(tables) == 40
    assert {table.table_status for table in tables} == {"COMPLETE"}
    qty_change, = [
        cell for table in tables for row in table.rows for cell in row.cell_diffs
        if cell.column_header == "Qty" and cell.word_changes
    ]
    assert qty_change.word_changes[0].type == "replace"
