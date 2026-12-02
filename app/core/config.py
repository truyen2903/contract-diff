MAX_UPLOAD_FILE_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_TEXT_CHARS = 500_000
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

MAX_STRUCTURE_NODES = 3_000
MAX_ALIGNMENT_PAIRS = 50_000
MAX_INDEX_POSTINGS = 2_000_000
MAX_SCORE_WORK = 5_000_000
MAX_ASSIGNMENT_DIMENSION = 256
MAX_ASSIGNMENT_CUBIC = 256 ** 3
MAX_LIS_WORK = 1_000_000
MAX_DIFF_PAIR_WORK = 2_000_000
MAX_DIFF_TOTAL_WORK = 10_000_000
MAX_CHANGE_OPCODES = 50_000
MAX_COMPACT_BYTES = 8 * 1024 * 1024
# B3 semantic extraction is deliberately bounded independently of B2 matching.
MAX_B3_ENTITIES_PER_NODE = 64
MAX_B3_ENTITIES_TOTAL = 512
MAX_B3_PAIR_CANDIDATES = 256
MAX_B3_PAIR_CANDIDATES_TOTAL = 100_000
MAX_B3_TOKEN_OPERATIONS = 20_000
MAX_B3_HTML_BYTES = 4 * 1024 * 1024
