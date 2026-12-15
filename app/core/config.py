import os


_INT_ENV_OVERRIDES = set()


def _bounded_int_env(name, default, minimum, maximum):
    """Read an integer limit from the environment without ever crashing or silently disabling the guard.

    Empty / non-integer / out-of-range values fall back to ``default`` (with a warning), so a typo in a
    deployment file can neither take the app down nor remove the resource guard.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        value = None
    if value is None or not (minimum <= value <= maximum):
        import logging
        logging.getLogger(__name__).warning(
            "Ignoring invalid %s=%r (expected integer in [%d, %d]); using default %d", name, raw, minimum, maximum, default)
        return default
    _INT_ENV_OVERRIDES.add(name)
    return value


def _has_int_env_override(name) -> bool:
    """Whether a valid explicit value was read when this process imported config."""
    return name in _INT_ENV_OVERRIDES


MAX_UPLOAD_FILE_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_TEXT_CHARS = 500_000
MAX_COMBINING_MARKS_PER_CHAR = 16
MAX_REQUEST_BODY_BYTES = 2 * MAX_UPLOAD_FILE_BYTES + 1024 * 1024
# Ngân sách cho toàn bộ phần xử lý của một request (khởi động worker, trích xuất, diff).
COMPARISON_TIMEOUT_SECONDS = 30.0
# Số worker chạy đồng thời trong một API process; hết slot trả 503, không xếp hàng.
MAX_ACTIVE_WORKERS = 2
# Trần kích thước kết quả worker gửi về; kết quả hợp lệ lớn nhất cỡ vài MiB.
MAX_WORKER_RESULT_BYTES = 32 * 1024 * 1024
# SEC-F15.2-B: OS worker memory cap (calibrated empirically; Windows Job Object commit / POSIX RSS watchdog)
# and POSIX RLIMIT_AS virtual address space cap (distinct from physical RSS).
MAX_WORKER_MEMORY_BYTES = 768 * 1024 * 1024
MAX_WORKER_AS_BYTES = 1536 * 1024 * 1024
# SEC-F15.2-B: Layer B non-image stream decode caps & Layer C interpreter/Unicode caps (calibrated per I-SB-3).
MAX_PDF_STREAM_BYTES = 32 * 1024 * 1024
MAX_PDF_TOTAL_STREAM_BYTES = 64 * 1024 * 1024
MAX_PDF_PAGE_DECODED_CHARS = 200_000
MAX_PDF_PAGE_OPS = 100_000
MAX_PDF_TOTAL_OPS = 1_500_000
MAX_PDF_XOBJECT_DEPTH = 16
MAX_PDF_XOBJECT_CALLS = 10_000

# OCR for scanned pages + Option A/C visual scope notices in the structured PDF route (app/extractors/ocr_bridge.py).
# Only pages with a reported image and no non-whitespace extracted text (after stripping NULs) are OCR-eligible.
# Scanned pages above the cap are rejected with OCR_PAGE_LIMIT_EXCEEDED; OCR beyond the time budget
# degrades to an explicit OCR_INCOMPLETE warning. The reserve keeps time for parsing/alignment
# inside the single COMPARISON_TIMEOUT_SECONDS worker budget.
# OCR of scanned pages in the structured PDF route is off unless CONTRACTDIFF_OCR_ENABLED=1. When off,
# image-only pages keep the EMPTY_OR_SCANNED_PAGE warning and are compared as empty pages.
OCR_ENABLED_ENV = "CONTRACTDIFF_OCR_ENABLED"


def ocr_enabled() -> bool:
    return os.environ.get(OCR_ENABLED_ENV) == "1"


PDF_SCOPE_NOTICE = "Chỉ so sánh văn bản; hình ảnh, bố cục và nội dung đồ họa cần xem lại trên bản gốc."
OCR_MAX_PAGES_PER_REQUEST = 20
OCR_TOTAL_BUDGET_SECONDS = 20.0
OCR_RESERVE_SECONDS = 5.0
OCR_MIN_SIDE_BUDGET_SECONDS = 1.0
# Static up-front OCR cost model (pages + megapixels from page dimensions) used to choose the OCR page set
# deterministically before any runtime clock is consulted; pages that do not fit are flagged INCOMPLETE.
OCR_STATIC_BASE_SECONDS_PER_PAGE = 0.8
OCR_STATIC_SECONDS_PER_MEGAPIXEL = 0.20
# Hard transfer bounds for Tesseract child pipes; reserved in child_as_limit so parent buffers + child stay bounded.
OCR_TESSERACT_MAX_STDOUT_BYTES = 8 * 1024 * 1024
OCR_TESSERACT_MAX_STDERR_BYTES = 256 * 1024
# OCR child processes (PDFium render child, Tesseract) run one at a time; each child's RLIMIT_AS is
# min(OCR_CHILD_MAX_AS_BYTES, budget - worker RSS at spawn - transfer reserve), so worker + child stays
# within the worker RSS budget. Below OCR_CHILD_MIN_AS_BYTES the child is not started (OCR warning instead).
OCR_CHILD_MEMORY_BUDGET_BYTES = MAX_WORKER_MEMORY_BYTES
OCR_CHILD_MAX_AS_BYTES = 512 * 1024 * 1024
OCR_CHILD_MIN_AS_BYTES = 128 * 1024 * 1024
# Thread pools forced to one thread (SET, overriding inherited values) before the OCR stack is imported in the
# worker and in every OCR child: inherited OPENBLAS_NUM_THREADS=32 etc. otherwise reserve enough address space
# per thread to segfault under the worker RLIMIT_AS.
OCR_THREAD_ENV = {
    "OMP_NUM_THREADS": "1",
    "OMP_THREAD_LIMIT": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "GOTO_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "BLIS_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1",
    "VECLIB_MAXIMUM_THREADS": "1",
    "OPENCV_FOR_THREADS_NUM": "1",
}

MAX_STRUCTURE_NODES = 3_000
MAX_ALIGNMENT_PAIRS = _bounded_int_env("MAX_ALIGNMENT_PAIRS", 50_000, 1, 75_000)
MAX_INDEX_POSTINGS = 2_000_000
MAX_SCORE_WORK = _bounded_int_env("MAX_SCORE_WORK", 5_000_000, 1, 48_000_000)
MAX_ASSIGNMENT_DIMENSION = 256
MAX_ASSIGNMENT_CUBIC = 256 ** 3
MAX_LIS_WORK = 1_000_000
MAX_DIFF_PAIR_WORK = 2_000_000
MAX_DIFF_TOTAL_WORK = 10_000_000
MAX_RECOVERY_WORK = _bounded_int_env("MAX_RECOVERY_WORK", 500_000, 1, 1_000_000)
MAX_CHANGE_OPCODES = 50_000
MAX_COMPACT_BYTES = 8 * 1024 * 1024
# B3 semantic extraction is deliberately bounded independently of B2 matching.
MAX_B3_ENTITIES_PER_NODE = _bounded_int_env("MAX_B3_ENTITIES_PER_NODE", 64, 1, 160)
MAX_B3_ENTITIES_TOTAL = _bounded_int_env("MAX_B3_ENTITIES_TOTAL", 512, 1, 100_000)
MAX_B3_PAIR_CANDIDATES = _bounded_int_env("MAX_B3_PAIR_CANDIDATES", 256, 1, 65_536)
MAX_B3_PAIR_CANDIDATES_TOTAL = _bounded_int_env("MAX_B3_PAIR_CANDIDATES_TOTAL", 100_000, 1, 250_000)
MAX_B3_TOKEN_OPERATIONS = _bounded_int_env("MAX_B3_TOKEN_OPERATIONS", 20_000, 1, 200_000)
MAX_B3_HTML_BYTES = 4 * 1024 * 1024
# M8 isolated table diff budgets (SHARED-DATA-MODEL §4)
# Ceiling measured, not arbitrary: 400k cells took ~24 s / ~760 MiB of table parsing (PARSE_CELLS.md).
MAX_PARSE_TABLE_CELLS = _bounded_int_env("MAX_PARSE_TABLE_CELLS", 4000, 1, 400_000)
MAX_TABLE_CELLS_TOTAL = _bounded_int_env("MAX_TABLE_CELLS_TOTAL", 4_000, 1, 24_000)
MAX_TABLE_ENTITIES_TOTAL = _bounded_int_env("MAX_TABLE_ENTITIES_TOTAL", 2_048, 1, 6_144)
