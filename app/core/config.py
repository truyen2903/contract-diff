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

# Visual scope notice in the structured PDF route (app/extractors/pdf_scope.py).
PDF_SCOPE_NOTICE = "Chỉ so sánh văn bản; hình ảnh, bố cục và nội dung đồ họa cần xem lại trên bản gốc."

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
