"""Build the sealed independent Vietnamese scan/table holdout (holdout-c).

Uses real public Vietnamese government documents (.gov.vn / chinhphu.vn) that
do not overlap with any earlier benchmark in this repository, plus two
controlled merged-cell Vietnamese contract/fee tables to ensure complete
coverage of critical field categories (including currency symbols) and table
styles (bold grid, faint grid, merged cells).

Run with the bench environment (PyMuPDF + Pillow + NumPy):
    experiments/ocr_bench/.venvs/bench/bin/python -m experiments.holdout_c.build \\
        ~/cdv-shared/holdout-c --sources ~/cdv-shared/holdout-c-sources
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image, ImageEnhance
import pymupdf as pdf


FONT_DIR = Path("/usr/share/fonts/truetype/liberation")
FONTS = {
    "serif": str(FONT_DIR / "LiberationSerif-Regular.ttf"),
    "serif_bold": str(FONT_DIR / "LiberationSerif-Bold.ttf"),
    "serif_italic": str(FONT_DIR / "LiberationSerif-Italic.ttf"),
    "sans": str(FONT_DIR / "LiberationSans-Regular.ttf"),
    "sans_bold": str(FONT_DIR / "LiberationSans-Bold.ttf"),
}

# 11 public Vietnamese documents not used anywhere else in this repo.
SOURCES = (
    {
        "id": "haiphong-bctc-2024",
        "title": "Báo cáo tài chính năm 2024 - Sở Ngoại vụ TP Hải Phòng",
        "portal": "cdn.haiphong.gov.vn",
        "medium": "public_scan",
        "url": "https://cdn.haiphong.gov.vn/gov-hpg/6290/tintuc/2025/3/bao-cao-tai-chinh-2024-signed638766107804341390.pdf",
        "sha256": "fd100e082bb10b40be2e1f554d826868d5c684a37f628881271706f48365e3b2",
    },
    {
        "id": "nghean-bctc-2025",
        "title": "Báo cáo tài chính đã kiểm toán năm 2025 - Công ty TNHH MTV Thủy lợi Tây Bắc Nghệ An",
        "portal": "datafiles.nghean.gov.vn",
        "medium": "public_scan",
        "url": "https://datafiles.nghean.gov.vn/nan-ubnd/1/quantritintuc20263/B%C3%A1o%20c%C3%A1o%20t%C3%A0i%20ch%C3%ADnh%20%C4%91%C3%A3%20%C4%91%C6%B0%E1%BB%A3c%20ki%E1%BB%83m%20to%C3%A1n%20n%C4%83m%202025_1.pdf",
        "sha256": "7fcc3c43c4dd4b3b10ae10a971679fe13db28a7463e609725131d62a2deb0a95",
    },
    {
        "id": "luat140-2025",
        "title": "Luật số 140/2025/QH15 sửa đổi, bổ sung một số điều của Luật Giá",
        "portal": "datafiles.chinhphu.vn",
        "medium": "public_scan",
        "url": "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/luat140-2025.pdf",
        "sha256": "bf56cb6b320f3bf6523d403c725acf7ea98d44bc6cda4b86cc7b8ad8cb1ef638",
    },
    {
        "id": "tt17-btc-2024",
        "title": "Thông tư số 17/2024/TT-BTC hướng dẫn kiểm soát, thanh toán các khoản chi NSNN qua KBNN",
        "portal": "datafiles.chinhphu.vn",
        "medium": "public_scan",
        "url": "https://datafiles.chinhphu.vn/cpp/files/vbpq/2024/3/17-btc.signed.pdf",
        "sha256": "1d848a9312c7ec1f9b10bd94a96dd2d5c47a4e935e6c7f5c03430940b031585a",
    },
    {
        "id": "nd340-2025",
        "title": "Nghị định số 340/2025/NĐ-CP quy định xử phạt vi phạm hành chính trong lĩnh vực tiền tệ và ngân hàng",
        "portal": "datafiles.chinhphu.vn",
        "medium": "public_scan",
        "url": "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/12/340-ndcp.signed.pdf",
        "sha256": "6390be1193730a7a9a9cf0aacd73e95c50fc010dcd29820ac033f79fcc06edd6",
    },
    {
        "id": "tctk-dutoan-2024",
        "title": "Báo cáo công khai thực hiện dự toán thu-chi ngân sách năm 2024 - Tổng cục Thống kê",
        "portal": "www.nso.gov.vn",
        "medium": "public_digital",
        "url": "https://www.nso.gov.vn/wp-content/uploads/2025/02/TCTK-bao-cao-cong-khai-dt-nam-2024-gui-vp-bo.pdf",
        "sha256": "ae5fcae25bde6609820366b1c5aec6664772e327cfb000910267f7fb5c57dfb5",
    },
    {
        "id": "haiphong-dgnc-2024",
        "title": "Quyết định 479/QĐ-SXD công bố bộ đơn giá nhân công xây dựng TP Hải Phòng năm 2024",
        "portal": "cdn.haiphong.gov.vn",
        "medium": "public_digital",
        "url": "https://cdn.haiphong.gov.vn/gov-hpg/6216/tintuc/2024/11/479.qd-sxd.bo-don-gia-nhan-cong-hai-phong-2024.signed638666508479040847.pdf",
        "sha256": "971dbe776f18246fcae8f7b5f19aa1a0e90523d2237d0ac8798fce52ed22e63b",
    },
    {
        "id": "gialai-dutoan",
        "title": "Phụ lục VII phân bổ dự toán thu - chi NSNN năm 2025 - Văn phòng Đăng ký đất đai",
        "portal": "snnmt.gialai.gov.vn",
        "medium": "public_digital",
        "url": "https://snnmt.gialai.gov.vn/uploads/page/copy-of-phu-luc-vii-vpdk.pdf",
        "sha256": "317285b2ac803322b171f0dd896c3bed1c959157d7160757c65e36503ef98b67",
    },
    {
        "id": "haiphong-dutoan",
        "title": "Biểu phân bổ dự toán thu-chi ngân sách năm 2025 - UBND phường Bắc Sơn, Hải Phòng",
        "portal": "cdn.haiphong.gov.vn",
        "medium": "public_digital",
        "url": "https://cdn.haiphong.gov.vn/gov-hpg/6377/tintuc/2025/1/bieu-phan-bo-du-toan-kho-bac-2025638714974740434000.pdf",
        "sha256": "b24447ef79a9d695bd3bf3286354992a962dd82f2308c19c257aa0d76df77bf0",
    },
    {
        "id": "hatinh-dgnc",
        "title": "Quyết định 523/QĐ-SXD công bố đơn giá nhân công xây dựng tỉnh Hà Tĩnh năm 2025",
        "portal": "cdn.hatinh.gov.vn",
        "medium": "public_digital",
        "url": "https://cdn.hatinh.gov.vn/Files/Others/a94cc1df-b486-4d06-b0bf-211716bd55c8/QD523_QD_SXD.pdf",
        "sha256": "ddabad72e852b36b1e69b253ba886da307917f90fdee168b5fa953b5902c1ee8",
    },
    {
        "id": "vbhn111-2025",
        "title": "Văn bản hợp nhất số 111/VBHN-VPQH Luật Tổ chức Tòa án nhân dân",
        "portal": "datafiles.chinhphu.vn",
        "medium": "public_digital",
        "url": "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/9/111-vbhn-vpqh.pdf",
        "sha256": "d5f8a49d8ba3ac696f90a8606a8f53fe7e24a713c6876b1945809820541ae41c",
    },
)
SOURCE_BY_ID = {src["id"]: src for src in SOURCES}


@dataclass(frozen=True)
class RasterSpec:
    dpi: int
    quality: int
    skew_deg: float = 0.0
    noise_sigma: float = 0.0
    contrast: float = 1.0
    brightness: float = 1.0
    seed: int = 0

    def to_dict(self) -> dict:
        return {
            "dpi": self.dpi,
            "quality": self.quality,
            "skew_deg": self.skew_deg,
            "noise_sigma": self.noise_sigma,
            "contrast": self.contrast,
            "brightness": self.brightness,
            "seed": self.seed,
        }


@dataclass(frozen=True)
class TextEdit:
    """Single deterministic replacement on a digital-origin source PDF page."""

    label: str
    needle: str
    occurrence: int
    old_draw: str
    new_draw: str
    old_answer: str
    new_answer: str
    font_key: str
    fontsize: float
    align: str = "left"  # "left", "right", "center"
    scope: str = "inline"  # "cell" (whole table cell) or "inline" (within line/cell)
    baseline_y: float | None = None
    cell_bbox: tuple[float, float, float, float] | None = None


UNCHANGED_SPECS = (
    # 8 real paper-scan pages from official portals (no embedded text layer)
    ("unchanged-hp-bctc-p2", "haiphong-bctc-2024", 2, "table_bold", "table", False,
     RasterSpec(260, 88, 0.0, 0.0, 1.0, 1.0, 101),
     RasterSpec(175, 70, 0.45, 2.5, 1.0, 1.0, 102)),
    ("unchanged-hp-bctc-p4", "haiphong-bctc-2024", 4, "table_bold", "table", False,
     RasterSpec(245, 85, 0.0, 0.0, 1.0, 1.0, 103),
     RasterSpec(165, 66, -0.40, 0.0, 1.08, 0.96, 104)),
    ("unchanged-na-bctc-p6", "nghean-bctc-2025", 6, "table_column_ruled", "table", False,
     RasterSpec(250, 86, 0.0, 0.0, 1.0, 1.0, 105),
     RasterSpec(170, 68, 0.35, 0.0, 0.92, 1.04, 106)),
    ("unchanged-na-bctc-p8", "nghean-bctc-2025", 8, "table_column_ruled", "table", False,
     RasterSpec(240, 84, 0.0, 0.0, 1.0, 1.0, 107),
     RasterSpec(160, 64, -0.50, 3.0, 1.0, 1.0, 108)),
    ("unchanged-luat140-p4", "luat140-2025", 4, "table_merged", "table", False,
     RasterSpec(260, 88, 0.0, 0.0, 1.0, 1.0, 109),
     RasterSpec(180, 72, 0.55, 0.0, 1.0, 1.0, 110)),
    ("unchanged-luat140-p5", "luat140-2025", 5, "table_merged", "table", False,
     RasterSpec(250, 86, 0.0, 0.0, 1.0, 1.0, 111),
     RasterSpec(170, 68, -0.35, 2.0, 1.06, 0.97, 112)),
    ("unchanged-tt17-p15", "tt17-btc-2024", 15, "none", "prose", False,
     RasterSpec(240, 85, 0.0, 0.0, 1.0, 1.0, 113),
     RasterSpec(155, 62, 0.40, 2.5, 1.0, 1.0, 114)),
    ("unchanged-nd340-p5", "nd340-2025", 5, "none", "prose", False,
     RasterSpec(255, 87, 0.0, 0.0, 1.0, 1.0, 115),
     RasterSpec(165, 65, -0.45, 0.0, 0.93, 1.04, 116)),
    # 2 digital-origin public tables with clean text layer (also contribute to CER)
    ("unchanged-tctk-p1", "tctk-dutoan-2024", 1, "table_faint", "table", True,
     RasterSpec(280, 90, 0.0, 0.0, 1.0, 1.0, 117),
     RasterSpec(175, 70, 0.30, 2.2, 1.0, 1.0, 118)),
    ("unchanged-hp-dgnc-p3", "haiphong-dgnc-2024", 3, "table_merged", "table", True,
     RasterSpec(270, 88, 0.0, 0.0, 1.0, 1.0, 119),
     RasterSpec(180, 72, -0.55, 0.0, 0.92, 1.04, 120)),
)


CHANGED_PUBLIC_SPECS = (
    (
        "changed-gialai-p1",
        "gialai-dutoan",
        1,
        "table_faint",
        "table",
        RasterSpec(265, 88, 0.0, 0.0, 1.0, 1.0, 201),
        RasterSpec(180, 72, 0.35, 0.0, 0.94, 1.03, 202),
        (
            TextEdit(
                label="amount",
                needle="9.500",
                occurrence=0,
                old_draw="9.500",
                new_draw="95.000",
                old_answer="9.500",
                new_answer="95.000",
                font_key="serif",
                fontsize=10.0,
                align="right",
                scope="cell",
                baseline_y=380.4,
                cell_bbox=(350.5, 364.8, 421.4, 389.4),
            ),
            TextEdit(
                label="amount",
                needle="8.550",
                occurrence=0,
                old_draw="8.550",
                new_draw="8.580",
                old_answer="8.550",
                new_answer="8.580",
                font_key="serif",
                fontsize=10.0,
                align="right",
                scope="cell",
                baseline_y=509.1,
                cell_bbox=(350.5, 493.4, 421.4, 518.0),
            ),
            TextEdit(
                label="sign",
                needle="1.478",
                occurrence=0,
                old_draw="-1.478",
                new_draw="1.478",
                old_answer="-1.478",
                new_answer="1.478",
                font_key="serif_bold",
                fontsize=10.0,
                align="right",
                scope="cell",
                baseline_y=782.3,
                cell_bbox=(350.5, 772.1, 421.4, 785.1),
            ),
        ),
    ),
    (
        "changed-gialai-p2",
        "gialai-dutoan",
        2,
        "table_faint",
        "table",
        RasterSpec(255, 86, 0.0, 0.0, 1.0, 1.0, 203),
        RasterSpec(175, 70, -0.40, 2.0, 1.0, 1.0, 204),
        (
            TextEdit(
                label="rate",
                needle="Tiết kiệm 10% chi thường xuyên để tạo nguồn cải cách tiền",
                occurrence=0,
                old_draw="Tiết kiệm 10% chi thường xuyên để tạo nguồn cải cách tiền",
                new_draw="Tiết kiệm 15% chi thường xuyên để tạo nguồn cải cách tiền",
                old_answer="10%",
                new_answer="15%",
                font_key="serif_italic",
                fontsize=9.8,
                align="left",
                scope="inline",
                baseline_y=293.7,
            ),
            TextEdit(
                label="diacritic",
                needle="Thuê",
                occurrence=0,
                old_draw="Thuê",
                new_draw="Thuế",
                old_answer="Thuê",
                new_answer="Thuế",
                font_key="serif_italic",
                fontsize=10.0,
                align="left",
                scope="inline",
                baseline_y=598.7,
            ),
            TextEdit(
                label="negation",
                needle="- Kinh phí không thực hiện chế độ tự chủ",
                occurrence=0,
                old_draw="- Kinh phí không thực hiện chế độ tự chủ",
                new_draw="- Kinh phí thực hiện chế độ tự chủ",
                old_answer="không thực hiện",
                new_answer="thực hiện",
                font_key="serif",
                fontsize=10.0,
                align="left",
                scope="inline",
                baseline_y=211.6,
            ),
        ),
    ),
    (
        "changed-hp-dutoan-p1",
        "haiphong-dutoan",
        1,
        "table_merged",
        "table",
        RasterSpec(275, 89, 0.0, 0.0, 1.0, 1.0, 205),
        RasterSpec(170, 68, 0.45, 0.0, 1.07, 0.96, 206),
        (
            TextEdit(
                label="amount",
                needle="599,000,000",
                occurrence=0,
                old_draw="599,000,000",
                new_draw="59,900,000",
                old_answer="599,000,000",
                new_answer="59,900,000",
                font_key="serif",
                fontsize=11.0,
                align="right",
                scope="cell",
                baseline_y=201.6,
                cell_bbox=(472.3, 189.9, 569.0, 205.9),
            ),
            TextEdit(
                label="amount",
                needle="67,400,000",
                occurrence=0,
                old_draw="67,400,000",
                new_draw="67,900,000",
                old_answer="67,400,000",
                new_answer="67,900,000",
                font_key="serif",
                fontsize=11.0,
                align="right",
                scope="cell",
                baseline_y=489.0,
                cell_bbox=(472.3, 477.2, 569.0, 493.2),
            ),
            TextEdit(
                label="sign",
                needle="29,400,000",
                occurrence=0,
                old_draw="-29,400,000",
                new_draw="29,400,000",
                old_answer="-29,400,000",
                new_answer="29,400,000",
                font_key="serif",
                fontsize=11.0,
                align="right",
                scope="cell",
                baseline_y=393.2,
                cell_bbox=(472.3, 381.5, 569.0, 397.4),
            ),
        ),
    ),
    (
        "changed-hp-dutoan-p3",
        "haiphong-dutoan",
        3,
        "table_merged",
        "table",
        RasterSpec(260, 86, 0.0, 0.0, 1.0, 1.0, 207),
        RasterSpec(185, 74, -0.30, 1.8, 1.0, 1.0, 208),
        (
            TextEdit(
                label="diacritic",
                needle="Thuế GTGT",
                occurrence=0,
                old_draw="Thuế GTGT",
                new_draw="Thuê GTGT",
                old_answer="Thuế",
                new_answer="Thuê",
                font_key="serif",
                fontsize=10.1,
                align="left",
                scope="inline",
                baseline_y=213.0,
            ),
            TextEdit(
                label="amount",
                needle="850,000,000",
                occurrence=0,
                old_draw="850,000,000",
                new_draw="85,000,000",
                old_answer="850,000,000",
                new_answer="85,000,000",
                font_key="serif",
                fontsize=10.1,
                align="right",
                scope="cell",
                baseline_y=213.0,
                cell_bbox=(242.4, 193.5, 310.7, 225.6),
            ),
            TextEdit(
                label="rate",
                needle="(tăng 8%)",
                occurrence=0,
                old_draw="(tăng 8%)",
                new_draw="(tăng 18%)",
                old_answer="8%",
                new_answer="18%",
                font_key="serif_bold",
                fontsize=9.2,
                align="center",
                scope="inline",
                baseline_y=136.5,
            ),
        ),
    ),
    (
        "changed-tctk-p2",
        "tctk-dutoan-2024",
        2,
        "table_faint",
        "table",
        RasterSpec(265, 88, 0.0, 0.0, 1.0, 1.0, 209),
        RasterSpec(170, 68, 0.40, 2.2, 1.0, 1.0, 210),
        (
            TextEdit(
                label="amount",
                needle="1.800",
                occurrence=1,
                old_draw="1.800",
                new_draw="18.000",
                old_answer="1.800",
                new_answer="18.000",
                font_key="serif",
                fontsize=12.0,
                align="right",
                scope="cell",
                baseline_y=233.7,
                cell_bbox=(326.1, 218.3, 390.2, 241.2),
            ),
            TextEdit(
                label="sign",
                needle="4,28",
                occurrence=1,
                old_draw="-4,28",
                new_draw="4,28",
                old_answer="-4,28",
                new_answer="4,28",
                font_key="serif",
                fontsize=12.0,
                align="right",
                scope="cell",
                baseline_y=233.7,
                cell_bbox=(450.1, 218.3, 511.8, 241.2),
            ),
            TextEdit(
                label="rate",
                needle="95,06%",
                occurrence=0,
                old_draw="95,06%",
                new_draw="95,60%",
                old_answer="95,06%",
                new_answer="95,60%",
                font_key="serif",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=673.1,
            ),
            TextEdit(
                label="date_term",
                needle="29/12/2023",
                occurrence=0,
                old_draw="29/12/2023",
                new_draw="29/12/2024",
                old_answer="29/12/2023",
                new_answer="29/12/2024",
                font_key="serif",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=499.0,
            ),
        ),
    ),
    (
        "changed-hatinh-p3",
        "hatinh-dgnc",
        3,
        "table_merged",
        "table",
        RasterSpec(250, 85, 0.0, 0.0, 1.0, 1.0, 211),
        RasterSpec(180, 72, -0.35, 0.0, 0.93, 1.04, 212),
        (
            TextEdit(
                label="amount",
                needle="238.329",
                occurrence=0,
                old_draw="238.329",
                new_draw="238.829",
                old_answer="238.329",
                new_answer="238.829",
                font_key="serif",
                fontsize=14.0,
                align="right",
                scope="cell",
                baseline_y=259.1,
                cell_bbox=(610.7, 246.2, 684.3, 262.8),
            ),
            TextEdit(
                label="amount",
                needle="307.000",
                occurrence=0,
                old_draw="307.000",
                new_draw="370.000",
                old_answer="307.000",
                new_answer="370.000",
                font_key="serif",
                fontsize=14.0,
                align="right",
                scope="cell",
                baseline_y=292.4,
                cell_bbox=(610.7, 279.4, 684.3, 296.0),
            ),
            TextEdit(
                label="sign",
                needle="194.079",
                occurrence=0,
                old_draw="-194.079",
                new_draw="194.079",
                old_answer="-194.079",
                new_answer="194.079",
                font_key="serif",
                fontsize=14.0,
                align="right",
                scope="cell",
                baseline_y=242.6,
                cell_bbox=(684.3, 229.6, 758.4, 246.2),
            ),
        ),
    ),
    (
        "changed-hatinh-p7",
        "hatinh-dgnc",
        7,
        "table_merged",
        "table",
        RasterSpec(270, 88, 0.0, 0.0, 1.0, 1.0, 213),
        RasterSpec(175, 70, 0.50, 1.8, 1.0, 1.0, 214),
        (
            TextEdit(
                label="amount",
                needle="527.000",
                occurrence=0,
                old_draw="527.000",
                new_draw="572.000",
                old_answer="527.000",
                new_answer="572.000",
                font_key="serif",
                fontsize=14.0,
                align="right",
                scope="cell",
                baseline_y=156.3,
                cell_bbox=(610.7, 143.3, 684.3, 159.9),
            ),
            TextEdit(
                label="date_term",
                needle="26 ngày;",
                occurrence=0,
                old_draw="26 ngày;",
                new_draw="24 ngày;",
                old_answer="26 ngày",
                new_answer="24 ngày",
                font_key="serif_italic",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=326.2,
            ),
            TextEdit(
                label="diacritic",
                needle="còn lại.",
                occurrence=0,
                old_draw="còn lại.",
                new_draw="còn lãi.",
                old_answer="lại",
                new_answer="lãi",
                font_key="serif_italic",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=272.0,
            ),
        ),
    ),
    (
        "changed-vbhn111-p47",
        "vbhn111-2025",
        47,
        "none",
        "prose",
        RasterSpec(255, 86, 0.0, 0.0, 1.0, 1.0, 215),
        RasterSpec(165, 66, -0.45, 2.0, 1.05, 0.97, 216),
        (
            TextEdit(
                label="negation",
                needle="không được làm Hội thẩm",
                occurrence=0,
                old_draw="không được làm Hội thẩm",
                new_draw="được làm Hội thẩm",
                old_answer="không được",
                new_answer="được",
                font_key="serif_bold",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=219.7,
            ),
            TextEdit(
                label="diacritic",
                needle="Thừa phát lại.",
                occurrence=0,
                old_draw="Thừa phát lại.",
                new_draw="Thừa phát lãi.",
                old_answer="lại",
                new_answer="lãi",
                font_key="serif",
                fontsize=14.0,
                align="left",
                scope="inline",
                baseline_y=344.0,
            ),
            TextEdit(
                label="date_term",
                needle="01 tháng 7 năm 2025.",
                occurrence=2,
                old_draw="01 tháng 7 năm 2025.",
                new_draw="01 tháng 9 năm 2025.",
                old_answer="tháng 7",
                new_answer="tháng 9",
                font_key="serif",
                fontsize=12.0,
                align="left",
                scope="inline",
                baseline_y=741.3,
            ),
        ),
    ),
)


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def ensure_source(sources_dir: Path, spec: dict) -> Path:
    path = sources_dir / f"{spec['id']}.pdf"
    if not path.exists():
        req = Request(spec["url"], headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=40) as resp:
            payload = resp.read(50_000_001)
        if len(payload) > 50_000_000 or not payload.startswith(b"%PDF"):
            raise ValueError(f"Invalid PDF download for {spec['id']}")
        path.write_bytes(payload)
    got = digest(path)
    if got != spec["sha256"]:
        raise ValueError(f"Checksum mismatch for {spec['id']}: got {got}, expected {spec['sha256']}")
    return path


def rasterize_to_pdf(out_path: Path, page: pdf.Page, spec: RasterSpec) -> None:
    pix = page.get_pixmap(dpi=spec.dpi, colorspace=pdf.csGRAY, alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if spec.skew_deg:
        img = img.rotate(spec.skew_deg, resample=Image.Resampling.BICUBIC, fillcolor=255)
    if spec.contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(spec.contrast)
    if spec.brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(spec.brightness)
    if spec.noise_sigma > 0.0:
        rng = np.random.default_rng(spec.seed)
        arr = np.asarray(img, dtype=np.float32)
        noise = rng.normal(0.0, spec.noise_sigma, size=arr.shape).astype(np.float32)
        arr = np.clip(np.rint(arr + noise), 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, mode="L")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=spec.quality, subsampling=0)
    with pdf.open() as target:
        dest = target.new_page(width=page.rect.width, height=page.rect.height)
        dest.insert_image(dest.rect, stream=buf.getvalue())
        target.save(out_path, no_new_id=True, deflate=True)


def build_unchanged(data_dir: Path, sources_dir: Path, spec: tuple) -> dict:
    case_id, source_id, page_no, table_style, page_style, has_text_ref, old_spec, new_spec = spec
    src = SOURCE_BY_ID[source_id]
    src_path = ensure_source(sources_dir, src)
    case = {
        "id": case_id,
        "category": "unchanged",
        "source_id": source_id,
        "source_origin": src["medium"],
        "table_style": table_style,
        "has_table": table_style != "none",
        "changes": [],
    }
    with pdf.open(src_path) as doc:
        page = doc[page_no - 1]
        reference = page.get_text(sort=True) if has_text_ref else ""
        for side, rspec in (("old", old_spec), ("new", new_spec)):
            filename = f"{case_id}-{side}.pdf"
            rasterize_to_pdf(data_dir / filename, page, rspec)
            case[side] = {
                "file": filename,
                "raster": rspec.to_dict(),
                "pages": [
                    {
                        "text": reference,
                        "scan": True,
                        "style": page_style,
                        "source_page": page_no,
                    }
                ],
            }
    return case


def _apply_edits_to_page(page: pdf.Page, edits: tuple[TextEdit, ...], side: str) -> list[dict]:
    """Redact target spans cleanly (preserving borders/graphics) and draw replacement text."""
    resolved = []
    for edit in edits:
        rects = page.search_for(edit.needle)
        if len(rects) <= edit.occurrence:
            raise ValueError(f"Needle {edit.needle!r} occurrence {edit.occurrence} not found (got {len(rects)})")
        rect = rects[edit.occurrence]
        # Inset slightly vertically so redaction never touches neighboring lines.
        redact_rect = pdf.Rect(rect.x0 - 0.3, rect.y0 + 0.5, rect.x1 + 0.3, rect.y1 - 0.5)
        page.add_redact_annot(redact_rect, fill=None)
        resolved.append((edit, rect))
    page.apply_redactions(images=0, graphics=0)

    meta = []
    for edit, rect in resolved:
        fontfile = FONTS[edit.font_key]
        font_obj = pdf.Font(fontfile=fontfile)
        text = edit.old_draw if side == "old" else edit.new_draw
        width = font_obj.text_length(text, fontsize=edit.fontsize)
        y_base = edit.baseline_y if edit.baseline_y is not None else rect.y1 - rect.height * 0.22
        if edit.align == "right":
            x_pos = rect.x1 - width
        elif edit.align == "center":
            x_pos = (rect.x0 + rect.x1) / 2.0 - width / 2.0
        else:
            x_pos = rect.x0
        page.insert_text(
            (x_pos, y_base),
            text,
            fontsize=edit.fontsize,
            fontname=f"vn_{edit.font_key}",
            fontfile=fontfile,
            color=(0, 0, 0),
        )
        entry = {
            "page": 1,
            "label": edit.label,
            "old": edit.old_answer,
            "new": edit.new_answer,
            "scope": edit.scope,
            "critical": True,
        }
        if edit.scope == "cell" and edit.cell_bbox is not None:
            entry["bbox"] = [round(v, 2) for v in edit.cell_bbox]
        else:
            entry["span_bbox"] = [round(v, 2) for v in (rect.x0, rect.y0, rect.x1, rect.y1)]
        meta.append(entry)
    return meta


def build_changed_public(data_dir: Path, sources_dir: Path, spec: tuple) -> dict:
    case_id, source_id, page_no, table_style, page_style, old_spec, new_spec, edits = spec
    src = SOURCE_BY_ID[source_id]
    src_path = ensure_source(sources_dir, src)
    case = {
        "id": case_id,
        "category": "changed",
        "source_id": source_id,
        "source_origin": src["medium"],
        "table_style": table_style,
        "has_table": table_style != "none",
        "changes": [],
    }
    with pdf.open(src_path) as src_doc:
        for side, rspec in (("old", old_spec), ("new", new_spec)):
            with pdf.open() as scratch:
                scratch.insert_pdf(src_doc, from_page=page_no - 1, to_page=page_no - 1)
                page = scratch[0]
                changes_meta = _apply_edits_to_page(page, edits, side)
                if side == "old":
                    case["changes"] = changes_meta
                reference = page.get_text(sort=True)
                filename = f"{case_id}-{side}.pdf"
                rasterize_to_pdf(data_dir / filename, page, rspec)
                case[side] = {
                    "file": filename,
                    "raster": rspec.to_dict(),
                    "pages": [
                        {
                            "text": reference,
                            "scan": True,
                            "style": page_style,
                            "source_page": page_no,
                        }
                    ],
                }
    return case


def _draw_cell_text(
    page: pdf.Page,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    text: str,
    font_key: str,
    fontsize: float,
    align: str = "left",
) -> None:
    fontfile = FONTS[font_key]
    font_obj = pdf.Font(fontfile=fontfile)
    w = font_obj.text_length(text, fontsize=fontsize)
    if align == "center":
        x = (x0 + x1) / 2.0 - w / 2.0
    elif align == "right":
        x = x1 - 6.0 - w
    else:
        x = x0 + 6.0
    y = (y0 + y1) / 2.0 + fontsize * 0.34
    page.insert_text((x, y), text, fontsize=fontsize, fontname=f"vn_{font_key}", fontfile=fontfile, color=(0, 0, 0))


def build_ctrl_faint_merged(data_dir: Path) -> dict:
    """Controlled faint-grid + merged-cell Vietnamese contract/fee schedule.

    Tests canonical critical changes: 10x amount (12.500.000->125.000.000),
    decimal sign flip (-92,6->92,6), 10x rate (1,5%->15%), currency symbol
    (€ 4.500->$ 4.500), and payment term (60 ngày->90 ngày).
    """
    case_id = "changed-ctrl-faint-merged"
    width, height = 595.0, 842.0
    xs = [40.0, 74.0, 290.0, 382.0, 474.0, 555.0]
    # Header uses 2 rows with merged spans: STT (2r), Hạng mục (2r), Chi tiết thanh toán (3c)
    y_top = 136.0
    hdr_h = 24.0
    row_h = 26.0
    rows_data = [
        ("1", "Chi phí thiết lập hệ thống kho dữ liệu", "12.500.000", "125.000.000", "amount", "trọn gói", "60 ngày"),
        ("2", "Chênh lệch đối soát kỳ trước", "-92,6", "92,6", "sign", "triệu đồng", "30 ngày"),
        ("3", "Phí quản lý vận hành hàng tháng", "1,5%", "15%", "rate", "doanh thu", "30 ngày"),
        ("4", "Phí bản quyền phần mềm ngoại nhập", "€ 4.500", "$ 4.500", "currency", "năm", "45 ngày"),
        ("5", "Bảo trì định kỳ máy chủ dự phòng", "18.400.000", "18.400.000", None, "quý", "30 ngày"),
        ("6", "Kiểm định an toàn thông tin định kỳ", "32.000.000", "32.000.000", None, "lần", "60 ngày"),
        ("7", "Đào tạo chuyển giao vận hành kỹ thuật", "14.250.000", "14.250.000", None, "đợt", "15 ngày"),
        ("8", "Dự phòng rủi ro gián đoạn đường truyền", "2,25%", "2,25%", None, "giá trị HĐ", "30 ngày"),
        ("9", "Cập nhật chứng thư số chuyên dùng", "6.800.000", "6.800.000", None, "năm", "15 ngày"),
        ("10", "Thanh lý và bàn giao hồ sơ nghiệm thu", "9.100.000", "9.100.000", None, "đợt", "45 ngày"),
    ]
    # Also edit term on row 6 ("60 ngày" -> "90 ngày")
    term_edit_idx = 5  # row index 5 (STT 6)

    old_spec = RasterSpec(265, 88, 0.0, 0.0, 1.0, 1.0, 301)
    new_spec = RasterSpec(172, 68, 0.42, 2.0, 0.94, 1.03, 302)

    changes = []
    case = {
        "id": case_id,
        "category": "changed",
        "source_id": case_id,
        "source_origin": "controlled_table",
        "table_style": "table_faint",
        "has_table": True,
        "changes": changes,
    }

    for side, rspec in (("old", old_spec), ("new", new_spec)):
        with pdf.open() as doc:
            page = doc.new_page(width=width, height=height)
            # Title
            title = "PHỤ LỤC 02: BIỂU PHÍ DỊCH VỤ VÀ ĐIỀU KHOẢN THANH TOÁN"
            sub = "(Kèm theo Hợp đồng khung số 48/2025/HĐKT-DVCNTT)"
            _draw_cell_text(page, 40, 56, 555, 80, title, "serif_bold", 12.5, "center")
            _draw_cell_text(page, 40, 82, 555, 102, sub, "serif_italic", 10.5, "center")
            _draw_cell_text(page, 40, 108, 555, 128, "Đơn vị tính: theo cột Quy cách", "serif_italic", 9.5, "right")

            gray = (0.64, 0.64, 0.64)
            outer_gray = (0.52, 0.52, 0.52)
            y_hdr_mid = y_top + hdr_h
            y_hdr_bot = y_top + 2 * hdr_h
            y_rows = [y_hdr_bot + i * row_h for i in range(len(rows_data) + 1)]
            y_bot = y_rows[-1]

            # Outer border (faint-medium gray)
            page.draw_rect(pdf.Rect(xs[0], y_top, xs[-1], y_bot), color=outer_gray, width=0.75)
            # Horizontal lines: header mid only across cols 2..5 (merged cols 0,1)
            page.draw_line((xs[2], y_hdr_mid), (xs[-1], y_hdr_mid), color=gray, width=0.55)
            page.draw_line((xs[0], y_hdr_bot), (xs[-1], y_hdr_bot), color=outer_gray, width=0.65)
            for y in y_rows[1:-1]:
                page.draw_line((xs[0], y), (xs[-1], y), color=gray, width=0.5)
            # Vertical lines: cols 1, 2 full height; cols 3, 4 start from y_hdr_mid (merged top header!)
            page.draw_line((xs[1], y_top), (xs[1], y_bot), color=gray, width=0.55)
            page.draw_line((xs[2], y_top), (xs[2], y_bot), color=gray, width=0.55)
            page.draw_line((xs[3], y_hdr_mid), (xs[3], y_bot), color=gray, width=0.55)
            page.draw_line((xs[4], y_hdr_mid), (xs[4], y_bot), color=gray, width=0.55)

            # Header labels
            _draw_cell_text(page, xs[0], y_top, xs[1], y_hdr_bot, "STT", "serif_bold", 10.0, "center")
            _draw_cell_text(page, xs[1], y_top, xs[2], y_hdr_bot, "Nội dung hạng mục", "serif_bold", 10.0, "center")
            _draw_cell_text(page, xs[2], y_top, xs[5], y_hdr_mid, "Thông số và điều khoản thanh toán", "serif_bold", 10.0, "center")
            _draw_cell_text(page, xs[2], y_hdr_mid, xs[3], y_hdr_bot, "Mức áp dụng", "serif_bold", 9.5, "center")
            _draw_cell_text(page, xs[3], y_hdr_mid, xs[4], y_hdr_bot, "Quy cách", "serif_bold", 9.5, "center")
            _draw_cell_text(page, xs[4], y_hdr_mid, xs[5], y_hdr_bot, "Kỳ hạn", "serif_bold", 9.5, "center")

            for idx, (stt, desc, v_old, v_new, label, unit, term_old) in enumerate(rows_data):
                y0, y1 = y_rows[idx], y_rows[idx + 1]
                val = v_old if side == "old" else v_new
                term = term_old if (idx != term_edit_idx or side == "old") else "90 ngày"
                _draw_cell_text(page, xs[0], y0, xs[1], y1, stt, "serif", 10.0, "center")
                _draw_cell_text(page, xs[1], y0, xs[2], y1, desc, "serif", 9.8, "left")
                _draw_cell_text(page, xs[2], y0, xs[3], y1, val, "serif", 10.0, "right")
                _draw_cell_text(page, xs[3], y0, xs[4], y1, unit, "serif", 9.8, "center")
                _draw_cell_text(page, xs[4], y0, xs[5], y1, term, "serif", 10.0, "center")
                if side == "old":
                    if label is not None:
                        changes.append({
                            "page": 1,
                            "label": label,
                            "old": v_old,
                            "new": v_new,
                            "scope": "cell",
                            "critical": True,
                            "bbox": [round(xs[2], 2), round(y0, 2), round(xs[3], 2), round(y1, 2)],
                        })
                    if idx == term_edit_idx:
                        changes.append({
                            "page": 1,
                            "label": "date_term",
                            "old": "60 ngày",
                            "new": "90 ngày",
                            "scope": "cell",
                            "critical": True,
                            "bbox": [round(xs[4], 2), round(y0, 2), round(xs[5], 2), round(y1, 2)],
                        })

            # Footnote
            note_y = y_bot + 26.0
            _draw_cell_text(
                page, 40, note_y, 555, note_y + 18,
                "Ghi chú: Giá trị thanh toán được đối chiếu theo biên bản nghiệm thu định kỳ của hai bên.",
                "serif_italic", 9.5, "left",
            )
            reference = page.get_text(sort=True)
            filename = f"{case_id}-{side}.pdf"
            rasterize_to_pdf(data_dir / filename, page, rspec)
            case[side] = {
                "file": filename,
                "raster": rspec.to_dict(),
                "pages": [{"text": reference, "scan": True, "style": "table"}],
            }
    return case


def build_ctrl_bold_merged(data_dir: Path) -> dict:
    """Controlled bold-grid + merged-cell Vietnamese lease & credit fee table.

    Tests 1-digit amount (42.135->42.185), currency symbol (₫ 850.000->$ 850.000),
    diacritic pairs (thuê->thuế, lãi->lại), and negation insertion
    ("áp dụng" -> "không áp dụng").
    """
    case_id = "changed-ctrl-bold-merged"
    width, height = 595.0, 842.0
    xs = [40.0, 74.0, 296.0, 410.0, 555.0]
    y_top = 136.0
    hdr_h = 26.0
    row_h = 28.0

    # Rows with merged section banners (row 0 and row 5 span all 4 columns).
    # Each edit sits on its own row for clean cell- and token-level isolation.
    rows = [
        ("banner", "I. CÁC KHOẢN THUÊ MẶT BẰNG VÀ DỊCH VỤ VẬN HÀNH", None, None),
        ("data", "1", ("Phí thuê thiết bị đo đạc", "Phí thuế thiết bị đo đạc", "diacritic", "thuê", "thuế"), ("18.200", None, None, None, None), ("áp dụng", None, None, None, None)),
        ("data", "2", ("Phí dịch vụ bảo vệ khu kho", None, None, None, None), ("₫ 850.000", "$ 850.000", "currency", "₫ 850.000", "$ 850.000"), ("áp dụng", None, None, None, None)),
        ("data", "3", ("Chi phí chiếu sáng hành lang", None, None, None, None), ("42.135", "42.185", "amount", "42.135", "42.185"), ("áp dụng", None, None, None, None)),
        ("data", "4", ("Thu gom rác thải sinh hoạt", None, None, None, None), ("24.500", None, None, None, None), ("áp dụng", "không áp dụng", "negation", "áp dụng", "không áp dụng")),
        ("banner", "II. ĐIỀU CHỈNH CHẬM THANH TOÁN VÀ ĐỐI SOÁT", None, None),
        ("data", "5", ("Tiền lãi phát sinh chậm trả", "Tiền lại phát sinh chậm trả", "diacritic", "lãi", "lại"), ("0,05%", None, None, None, None), ("theo ngày", None, None, None, None)),
        ("data", "6", ("Phí kiểm tra hồ sơ bổ sung", None, None, None, None), ("310.000", None, None, None, None), ("theo hồ sơ", None, None, None, None)),
        ("data", "7", ("Phí lưu kho quá thời hạn", None, None, None, None), ("125.000", None, None, None, None), ("theo ngày", None, None, None, None)),
        ("data", "8", ("Phí cấp bản sao chứng từ", None, None, None, None), ("45.000", None, None, None, None), ("theo bộ", None, None, None, None)),
    ]

    old_spec = RasterSpec(255, 87, 0.0, 0.0, 1.0, 1.0, 303)
    new_spec = RasterSpec(168, 65, -0.48, 2.2, 1.08, 0.96, 304)

    changes = []
    case = {
        "id": case_id,
        "category": "changed",
        "source_id": case_id,
        "source_origin": "controlled_table",
        "table_style": "table_bold",
        "has_table": True,
        "changes": changes,
    }

    for side, rspec in (("old", old_spec), ("new", new_spec)):
        with pdf.open() as doc:
            page = doc.new_page(width=width, height=height)
            _draw_cell_text(page, 40, 56, 555, 80, "BẢNG TỔNG HỢP ĐƠN GIÁ VÀ ĐIỀU KIỆN ÁP DỤNG", "sans_bold", 13.0, "center")
            _draw_cell_text(page, 40, 82, 555, 104, "Ban hành kèm theo Quy chế quản lý khu dịch vụ hậu cần năm 2025", "sans", 10.0, "center")

            y_hdr_bot = y_top + hdr_h
            y_rows = [y_hdr_bot + i * row_h for i in range(len(rows) + 1)]
            y_bot = y_rows[-1]

            # Bold black grid
            page.draw_rect(pdf.Rect(xs[0], y_top, xs[-1], y_bot), color=(0, 0, 0), width=1.4)
            page.draw_line((xs[0], y_hdr_bot), (xs[-1], y_hdr_bot), color=(0, 0, 0), width=1.2)
            for y in y_rows[1:-1]:
                page.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=1.0)

            # Vertical dividers skip merged banner rows!
            for x in xs[1:-1]:
                page.draw_line((x, y_top), (x, y_hdr_bot), color=(0, 0, 0), width=1.0)
                for idx, row in enumerate(rows):
                    if row[0] == "data":
                        page.draw_line((x, y_rows[idx]), (x, y_rows[idx + 1]), color=(0, 0, 0), width=1.0)

            _draw_cell_text(page, xs[0], y_top, xs[1], y_hdr_bot, "STT", "sans_bold", 10.0, "center")
            _draw_cell_text(page, xs[1], y_top, xs[2], y_hdr_bot, "Khoản mục", "sans_bold", 10.0, "center")
            _draw_cell_text(page, xs[2], y_top, xs[3], y_hdr_bot, "Đơn giá", "sans_bold", 10.0, "center")
            _draw_cell_text(page, xs[3], y_top, xs[4], y_hdr_bot, "Tình trạng", "sans_bold", 10.0, "center")

            for idx, row in enumerate(rows):
                y0, y1 = y_rows[idx], y_rows[idx + 1]
                if row[0] == "banner":
                    _draw_cell_text(page, xs[0], y0, xs[-1], y1, row[1], "sans_bold", 10.0, "left")
                    continue
                _, stt, desc_t, val_t, status_t = row
                _draw_cell_text(page, xs[0], y0, xs[1], y1, stt, "sans", 10.0, "center")
                for col_i, (spec_t, align, is_whole_cell) in enumerate(
                    ((desc_t, "left", False), (val_t, "right", True), (status_t, "center", True)),
                    start=1,
                ):
                    txt_old, txt_new, label, ans_old, ans_new = spec_t
                    txt = txt_old if (side == "old" or txt_new is None) else txt_new
                    _draw_cell_text(page, xs[col_i], y0, xs[col_i + 1], y1, txt, "sans", 9.8, align)
                    if side == "old" and label is not None:
                        entry = {
                            "page": 1,
                            "label": label,
                            "old": ans_old,
                            "new": ans_new,
                            "scope": "cell" if is_whole_cell else "inline",
                            "critical": True,
                        }
                        box = [round(xs[col_i], 2), round(y0, 2), round(xs[col_i + 1], 2), round(y1, 2)]
                        if is_whole_cell:
                            entry["bbox"] = box
                        else:
                            entry["span_bbox"] = box
                        changes.append(entry)

            reference = page.get_text(sort=True)
            filename = f"{case_id}-{side}.pdf"
            rasterize_to_pdf(data_dir / filename, page, rspec)
            case[side] = {
                "file": filename,
                "raster": rspec.to_dict(),
                "pages": [{"text": reference, "scan": True, "style": "table"}],
            }
    return case


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Output directory (must not exist yet)")
    parser.add_argument("--sources", type=Path, required=True, help="Cache directory for downloaded public PDFs")
    args = parser.parse_args()

    args.sources.mkdir(parents=True, exist_ok=True)
    args.data.mkdir(parents=True, exist_ok=False)

    cases = []
    for spec in UNCHANGED_SPECS:
        cases.append(build_unchanged(args.data, args.sources, spec))
    for spec in CHANGED_PUBLIC_SPECS:
        cases.append(build_changed_public(args.data, args.sources, spec))
    cases.append(build_ctrl_faint_merged(args.data))
    cases.append(build_ctrl_bold_merged(args.data))

    payload = {
        "schema": "holdout-c-v1",
        "sources": list(SOURCES),
        "cases": cases,
    }
    (args.data / "answer.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    files = sorted(p for p in args.data.iterdir() if p.is_file() and p.name != "SHA256SUMS")
    manifest = "".join(f"{digest(p)}  {p.name}\n" for p in files)
    (args.data / "SHA256SUMS").write_bytes(manifest.encode("utf-8"))

    n_unchanged = sum(1 for c in cases if c["category"] == "unchanged")
    n_changed = sum(1 for c in cases if c["category"] == "changed")
    n_edits = sum(len(c["changes"]) for c in cases)
    n_tables = sum(1 for c in cases if c["has_table"])
    print(
        f"Built holdout-c: {len(cases)} pairs ({n_unchanged} unchanged, {n_changed} changed), "
        f"{n_edits} edits, {n_tables} table pairs. Manifest SHA-256: {digest(args.data / 'SHA256SUMS')}"
    )


if __name__ == "__main__":
    main()
