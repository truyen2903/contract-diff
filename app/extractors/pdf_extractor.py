from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import dataclass, field
import heapq
from io import BytesIO
from itertools import islice
import math
import re
import time
import zlib

import pdfplumber
from pdfplumber import utils as pdfplumber_utils
from pdfminer import settings as pdfminer_settings
from pdfminer.layout import LTChar, LTContainer, LTImage
from pdfminer.lzw import LZWDecoder
from pdfminer.pdfdevice import PDFDevice
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdffont import PDFUnicodeNotDefined
from pdfminer.pdfinterp import (
    LITERAL_FORM,
    LITERAL_IMAGE,
    PDFContentParser,
    PDFInterpreterError,
    PDFPageInterpreter,
    PDFResourceManager,
)
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import (
    LITERALS_ASCII85_DECODE,
    LITERALS_ASCIIHEX_DECODE,
    LITERALS_CCITTFAX_DECODE,
    LITERALS_DCT_DECODE,
    LITERALS_FLATE_DECODE,
    LITERALS_JBIG2_DECODE,
    LITERALS_JPX_DECODE,
    LITERALS_LZW_DECODE,
    LITERALS_RUNLENGTH_DECODE,
    LITERAL_CRYPT,
    PDFNotImplementedError,
    PDFStream,
    apply_png_predictor,
    apply_tiff_predictor,
    ascii85decode,
    asciihexdecode,
    ccittfaxdecode,
    dict_value,
    int_value,
    resolve1,
    stream_value,
)
from pdfminer.psparser import PSEOF, PSKeyword, PSLiteral, keyword_name, literal_name
from pdfplumber.utils.exceptions import PdfminerException

from app.core import config
from app.core.worker import PDFExtractionTimeoutError, PDFResourceLimitError, _has_memory_error

INVALID_PDF_MESSAGE = "Tệp PDF hỏng hoặc cần mật khẩu"
# Lỗi phía server (I/O, hết bộ nhớ), không phải lỗi dữ liệu PDF: luôn để lan ra khỏi extractor;
# ranh giới worker/job (I-SB-1) ánh xạ MemoryError/PdfminerException(MemoryError) sang HTTP 422.
SERVER_ERRORS = (OSError, MemoryError)
_FLATE_INPUT_CHUNK = 64 * 1024
_ORIG_PAGE_EXTRACT_TEXT = pdfplumber.page.Page.extract_text
_ORIG_PAGE_EXTRACT_TEXT_LINES = pdfplumber.page.Page.extract_text_lines
_ORIG_PAGE_EXTRACT_WORDS = pdfplumber.page.Page.extract_words
# SEC-B2: Exact contiguous PDF content-stream lexical pre-scanner matching pdfminer PSBaseParser/PSStackParser.
# Every byte is matched contiguously (zero skipped bytes); any construct outside the verified simple subset
# (nested parens, inline images BI/ID/EI, mismatched/unclosed delimiters, '#', or unrecognized bytes) immediately
# defers to the bounded exact PDFContentParser loop -> zero false rejections on valid PDF lexical syntax.
_FAST_OP_TOKEN_RE = re.compile(
    rb"[\s\x00]+"
    rb"|%[^\r\n]*"
    rb"|\((?:\\.|[^()\\])*\)"
    rb"|/[^/%\[\]()<>{}\s]*"
    rb"|[-+]?\d+(?:\.\d*)?|\.\d+"
    rb"|<[0-9A-Fa-f\s]*>"
    rb"|(<<|\[|\{)"
    rb"|(>>|\]|\})"
    rb"|([A-Za-z][^#/%\[\]()<>{}\s]*|['\"])"
    rb"|(.)",
    re.DOTALL,
)
_FAST_OP_CLOSE_FOR = {b"<<": b">>", b"[": b"]", b"{": b"}"}
_FAST_OP_BOOL_KEYWORDS = frozenset({b"true", b"false"})
_FAST_OP_INLINE_KEYWORDS = frozenset({b"BI", b"ID", b"EI"})
_FAST_OP_WS_END = b" \t\r\n\x0c"
_MAX_PAGE_NONPRODUCTIVE_OPS = 8_192
_MAX_TOTAL_NONPRODUCTIVE_OPS = 32_768
_OUTPUT_OP_CREDIT = 8


def _fast_prescan_count_ops(chunks: list[bytes], *, stop_at: int | None = None) -> int | None:
    """Count exact top-level PSKeyword objects matching PDFContentParser, or return None to defer safely."""
    if len(chunks) > 1 and any(c and c[-1] not in _FAST_OP_WS_END for c in chunks[:-1]):
        return None
    stack: list[bytes] = []
    count = 0
    for data in chunks:
        for match in _FAST_OP_TOKEN_RE.finditer(data):
            kw = match.group(3)
            if kw is not None:
                if kw in _FAST_OP_INLINE_KEYWORDS:
                    return None
                if not stack and kw not in _FAST_OP_BOOL_KEYWORDS:
                    count += 1
                    if stop_at is not None and count > stop_at:
                        return count
                continue
            op = match.group(1)
            if op is not None:
                stack.append(_FAST_OP_CLOSE_FOR[op])
                continue
            cl = match.group(2)
            if cl is not None:
                if not stack or stack[-1] != cl:
                    return None
                stack.pop()
                continue
            if match.group(4) is not None:
                # Ambiguous/complex byte (nested '(', unclosed '<', '#', etc.): defer safely to PDFContentParser.
                return None
    return count


def _fast_prescan_stream_ops(streams: list[PDFStream], budget: "_PreflightBudget") -> None:
    """Fast-reject huge operator-bomb streams (e.g. 110k re/re n/re f) in ~0.2s before pure-Python PDFContentParser."""
    chunks = [s.data for s in streams if isinstance(s.data, (bytes, bytearray))]
    if sum(len(c) for c in chunks) < 100_000:
        return
    rem_page = budget.max_page_ops - budget.page_ops
    rem_total = budget.max_total_ops - budget.total_ops
    limit = min(rem_page, rem_total)
    count = _fast_prescan_count_ops(chunks, stop_at=limit)
    if count is not None and count > limit:
        if budget.page_ops + count > budget.max_page_ops:
            raise PDFResourceLimitError(
                f"Trang PDF vượt quá giới hạn {budget.max_page_ops} toán tử"
            )
        raise PDFResourceLimitError(
            f"Tệp PDF vượt quá giới hạn {budget.max_total_ops} toán tử"
        )


def _extract_page_fast(
    page,
    *,
    need_layout: bool,
    need_words: bool = False,
) -> tuple[str, list[dict] | None, list[dict] | None, list[dict] | None]:
    """Bit-exact fast extraction directly from pdfminer LTChar/LTImage (avoids 35-key pdfplumber char_to_dict overhead).

    Falls back to standard pdfplumber page methods for mocked/monkeypatched page objects in unit tests.
    """
    if (
        getattr(type(page), "extract_text", None) is not _ORIG_PAGE_EXTRACT_TEXT
        or getattr(type(page), "extract_text_lines", None) is not _ORIG_PAGE_EXTRACT_TEXT_LINES
        or (need_words and getattr(type(page), "extract_words", None) is not _ORIG_PAGE_EXTRACT_WORDS)
        or "extract_text" in getattr(page, "__dict__", {})
        or "extract_text_lines" in getattr(page, "__dict__", {})
        or (need_words and "extract_words" in getattr(page, "__dict__", {}))
        or not (
            hasattr(page, "layout")
            and hasattr(page, "mediabox")
            and hasattr(page, "bbox")
            and hasattr(page, "initial_doctop")
            and hasattr(page, "pdf")
        )
    ):
        text = page.extract_text() or ""
        if not need_layout:
            return text, None, None, None
        text_lines = page.extract_text_lines(strip=False, return_chars=False)
        raw_words = page.extract_words(keep_blank_chars=False, use_text_flow=False) if need_words else None
        return text, text_lines, raw_words, page.images

    mb_x0, mb_top = page.mediabox[:2]
    height = page.height
    init_doctop = page.initial_doctop
    unicode_norm = getattr(page.pdf, "unicode_norm", None)
    normalize_fn = pdfplumber_utils.normalize_unicode if unicode_norm is not None else None
    chars: list[dict] = []
    images: list[dict] = []
    stack = list(reversed(page.layout._objs))
    while stack:
        obj = stack.pop()
        if isinstance(obj, LTChar):
            x0 = obj.x0 + mb_x0 if mb_x0 else obj.x0
            x1 = obj.x1 + mb_x0 if mb_x0 else obj.x1
            top = (height - obj.y1) + mb_top
            bottom = (height - obj.y0) + mb_top
            ch_text = obj.get_text()
            if normalize_fn is not None:
                ch_text = normalize_fn(unicode_norm, ch_text)
            chars.append({
                "text": ch_text,
                "x0": x0,
                "x1": x1,
                "y0": obj.y0,
                "y1": obj.y1,
                "top": top,
                "bottom": bottom,
                "doctop": init_doctop + top,
                "width": obj.width,
                "height": obj.height,
                "adv": obj.adv,
                "size": obj.size,
                "upright": obj.upright,
                "matrix": obj.matrix,
                "fontname": obj.fontname,
            })
        elif need_layout and isinstance(obj, LTImage):
            x0 = obj.x0 + mb_x0 if mb_x0 else obj.x0
            x1 = obj.x1 + mb_x0 if mb_x0 else obj.x1
            top = (height - obj.y1) + mb_top
            bottom = (height - obj.y0) + mb_top
            images.append({"x0": x0, "x1": x1, "top": top, "bottom": bottom})
        elif isinstance(obj, LTContainer):
            stack.extend(reversed(obj._objs))

    textmap = pdfplumber_utils.chars_to_textmap(
        chars,
        layout_bbox=page.bbox,
        layout_width=page.width,
        layout_height=page.height,
    )
    text = textmap.as_string or ""
    if not need_layout:
        return text, None, None, None
    text_lines = textmap.extract_text_lines(strip=False, return_chars=False)
    raw_words = (
        pdfplumber_utils.extract_words(chars, keep_blank_chars=False, use_text_flow=False)
        if need_words
        else None
    )
    return text, text_lines, raw_words, images


class InvalidPDFError(ValueError):
    pass


class PDFPageLimitError(ValueError):
    pass


class TextTooLongError(ValueError):
    pass


def _close_page(page):
    if hasattr(page, "close"):
        page.close()
    elif hasattr(page, "flush_cache"):
        page.flush_cache()


def raise_invalid_pdf(error):
    if isinstance(error, (PDFResourceLimitError, PDFExtractionTimeoutError, TextTooLongError)):
        raise error
    if _has_memory_error(error):
        raise error
    # pdfplumber bọc mọi lỗi trong PdfminerException; xét lỗi gốc bên trong.
    cause = error
    if isinstance(error, PdfminerException) and error.args:
        cause = error.args[0]
    if isinstance(cause, SERVER_ERRORS):
        raise error
    raise InvalidPDFError(INVALID_PDF_MESSAGE) from error


# ── Layer B & Layer C: Non-Image Bounded Multi-Filter Decode & Interpreter Preflight ──

@dataclass
class _PreflightBudget:
    max_stream_bytes: int = config.MAX_PDF_STREAM_BYTES
    max_total_stream_bytes: int = config.MAX_PDF_TOTAL_STREAM_BYTES
    max_page_ops: int = config.MAX_PDF_PAGE_OPS
    max_total_ops: int = config.MAX_PDF_TOTAL_OPS
    max_xobject_depth: int = config.MAX_PDF_XOBJECT_DEPTH
    max_xobject_calls: int = config.MAX_PDF_XOBJECT_CALLS
    max_page_decoded_chars: int = config.MAX_PDF_PAGE_DECODED_CHARS
    deadline: float | None = None
    page_ops: int = 0
    total_ops: int = 0
    page_nonproductive_ops: int = 0
    prior_pages_nonproductive_ops: int = 0
    xobject_depth: int = 0
    xobject_calls: int = 0
    page_decoded_chars: int = 0
    page_decoded_char_limit: int = config.MAX_PDF_PAGE_DECODED_CHARS
    total_stream_bytes: int = 0
    decoded_stream_ids: set[int] = field(default_factory=set)

    @property
    def remaining_stream_bytes(self) -> int:
        return max(0, self.max_total_stream_bytes - self.total_stream_bytes)

    def reset_for_page(self, remaining_text_chars: int | None) -> None:
        self.page_ops = 0
        self.prior_pages_nonproductive_ops += self.page_nonproductive_ops
        self.page_nonproductive_ops = 0
        self.page_decoded_chars = 0
        if remaining_text_chars is None:
            self.page_decoded_char_limit = self.max_page_decoded_chars
        else:
            self.page_decoded_char_limit = min(
                max(0, remaining_text_chars) + 65_536,
                self.max_page_decoded_chars,
            )

    def credit_output(self, work: int) -> None:
        # Output can pay for preceding setup on this page only.
        self.page_nonproductive_ops = max(0, self.page_nonproductive_ops - work)


def _is_image_stream(stream: PDFStream) -> bool:
    subtype = stream.attrs.get("Subtype")
    if subtype is LITERAL_IMAGE:
        return True
    if isinstance(subtype, PSLiteral):
        return literal_name(subtype) == "Image"
    return False


def _bounded_flate_decode(data: bytes, limit: int) -> bytes:
    decomp = zlib.decompressobj()
    out = bytearray()
    for offset in range(0, len(data), _FLATE_INPUT_CHUNK):
        chunk = data[offset:offset + _FLATE_INPUT_CHUNK]
        allowed = limit - len(out) + 1
        piece = decomp.decompress(chunk, allowed)
        out.extend(piece)
        if len(out) > limit or decomp.unconsumed_tail:
            raise PDFResourceLimitError("Stream nén PDF vượt quá giới hạn giải nén cho phép")
    tail = decomp.flush(limit - len(out) + 1)
    out.extend(tail)
    if len(out) > limit:
        raise PDFResourceLimitError("Stream nén PDF vượt quá giới hạn giải nén cho phép")
    return bytes(out)


def _bounded_rle_decode(data: bytes, limit: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        length = data[i]
        i += 1
        if length == 128:
            break
        if length < 128:
            count = length + 1
            if len(out) + count > limit:
                raise PDFResourceLimitError("Stream RunLengthDecode PDF vượt quá giới hạn giải nén")
            out.extend(data[i:i + count])
            i += count
        else:
            if i >= n:
                break
            count = 257 - length
            if len(out) + count > limit:
                raise PDFResourceLimitError("Stream RunLengthDecode PDF vượt quá giới hạn giải nén")
            out.extend(bytes([data[i]]) * count)
            i += 1
    return bytes(out)


def _bounded_lzw_decode(data: bytes, limit: int) -> bytes:
    out = bytearray()
    for piece in LZWDecoder(BytesIO(data)).run():
        if len(out) + len(piece) > limit:
            raise PDFResourceLimitError("Stream LZWDecode PDF vượt quá giới hạn giải nén")
        out.extend(piece)
    return bytes(out)


def _bounded_decode_stream(stream: PDFStream, budget: _PreflightBudget) -> None:
    """Layer B fast-reject: decode non-image PDF streams with strict per-stage & total caps."""
    if not isinstance(stream, PDFStream) or _is_image_stream(stream):
        return
    stream_key = stream.objid if stream.objid is not None else id(stream)
    if stream_key in budget.decoded_stream_ids:
        return
    limit = min(budget.max_stream_bytes, budget.remaining_stream_bytes)
    if stream.data is not None:
        size = len(stream.data)
        if size > limit:
            raise PDFResourceLimitError("Stream PDF vượt quá giới hạn kích thước giải nén")
        budget.total_stream_bytes += size
        budget.decoded_stream_ids.add(stream_key)
        return
    if stream.rawdata is None:
        return
    data = stream.rawdata
    if stream.decipher:
        if stream.objid is None or stream.genno is None:
            return
        data = stream.decipher(stream.objid, stream.genno, data, stream.attrs)
    filters = stream.get_filters()
    if not filters:
        if len(data) > limit:
            raise PDFResourceLimitError("Stream PDF vượt quá giới hạn kích thước")
        stream.data = data
        stream.rawdata = None
        budget.total_stream_bytes += len(data)
        budget.decoded_stream_ids.add(stream_key)
        return
    for flt, params in filters:
        if flt in LITERALS_FLATE_DECODE:
            try:
                data = _bounded_flate_decode(data, limit)
            except zlib.error:
                # Stream hỏng sẽ do pdfminer/InvalidPDFError xử lý (HTTP 400), không gắn nhầm 422.
                return
        elif flt in LITERALS_RUNLENGTH_DECODE:
            data = _bounded_rle_decode(data, limit)
        elif flt in LITERALS_LZW_DECODE:
            data = _bounded_lzw_decode(data, limit)
        elif flt in LITERALS_ASCII85_DECODE:
            data = ascii85decode(data)
            if len(data) > limit:
                raise PDFResourceLimitError("Stream ASCII85 PDF vượt quá giới hạn giải nén")
        elif flt in LITERALS_ASCIIHEX_DECODE:
            data = asciihexdecode(data)
            if len(data) > limit:
                raise PDFResourceLimitError("Stream ASCIIHex PDF vượt quá giới hạn giải nén")
        elif flt in LITERALS_CCITTFAX_DECODE:
            data = ccittfaxdecode(data, params)
            if len(data) > limit:
                raise PDFResourceLimitError("Stream CCITT PDF vượt quá giới hạn giải nén")
        elif flt in (LITERALS_DCT_DECODE + LITERALS_JBIG2_DECODE + LITERALS_JPX_DECODE):
            pass
        elif flt == LITERAL_CRYPT:
            raise PDFNotImplementedError("/Crypt filter is unsupported")
        else:
            return
        if params and "Predictor" in params:
            pred = int_value(params["Predictor"])
            if pred == 2:
                colors = int_value(params.get("Colors", 1))
                columns = int_value(params.get("Columns", 1))
                bpc = int_value(params.get("BitsPerComponent", 8))
                data = apply_tiff_predictor(colors, columns, bpc, data)
            elif pred >= 10:
                colors = int_value(params.get("Colors", 1))
                columns = int_value(params.get("Columns", 1))
                bpc = int_value(params.get("BitsPerComponent", 8))
                data = apply_png_predictor(pred, colors, columns, bpc, data)
            if len(data) > limit:
                raise PDFResourceLimitError("Stream predictor PDF vượt quá giới hạn giải nén")
    stream.data = data
    stream.rawdata = None
    budget.total_stream_bytes += len(data)
    budget.decoded_stream_ids.add(stream_key)


def _prevalidate_font_streams(resources, budget: _PreflightBudget) -> None:
    """Validate non-image /ToUnicode streams before font CMap loading."""
    if not resources:
        return
    try:
        res_dict = dict_value(resources)
    except Exception:
        return
    fonts = res_dict.get("Font")
    if not fonts:
        return
    try:
        font_dict = dict_value(fonts)
    except Exception:
        return
    for font_ref in font_dict.values():
        try:
            font_spec = dict_value(font_ref)
        except Exception:
            continue
        to_unicode = font_spec.get("ToUnicode")
        if to_unicode is not None:
            try:
                resolved = resolve1(to_unicode)
                if isinstance(resolved, PDFStream):
                    _bounded_decode_stream(resolved, budget)
            except PDFResourceLimitError:
                raise
            except Exception:
                continue


class _BudgetedUnicodeDevice(PDFDevice):
    """Layer C decoded-Unicode character counter catching ToUnicode 1->N expansion (SEC-3)."""

    def __init__(self, rsrcmgr: PDFResourceManager, budget: _PreflightBudget) -> None:
        super().__init__(rsrcmgr)
        self.budget = budget

    def render_string(self, textstate, seq, ncs, graphicstate) -> None:
        font = textstate.font
        if font is None:
            return
        glyphs = 0
        for item in seq:
            if not isinstance(item, bytes):
                continue
            for cid in font.decode(item):
                glyphs += 1
                try:
                    decoded = font.to_unichr(cid)
                    self.budget.page_decoded_chars += len(decoded)
                except PDFUnicodeNotDefined:
                    self.budget.page_decoded_chars += len(f"(cid:{cid})")
                if self.budget.page_decoded_chars > self.budget.page_decoded_char_limit:
                    raise PDFResourceLimitError(
                        f"Số ký tự giải mã trên một trang PDF vượt quá giới hạn ({self.budget.page_decoded_char_limit})"
                    )
        # A single long string can cover its setup, without clearing a page of padding.
        if glyphs:
            self.budget.credit_output(_OUTPUT_OP_CREDIT * min(glyphs, 8))

    def paint_path(self, graphicstate, stroke, fill, evenodd, path) -> None:
        segments = sum(segment[0] in ("l", "c", "v", "y") for segment in path)
        if segments:
            self.budget.credit_output(_OUTPUT_OP_CREDIT + 2 * segments)

    def render_image(self, name, stream) -> None:
        self.budget.credit_output(_OUTPUT_OP_CREDIT)


class _BudgetedPageInterpreter(PDFPageInterpreter):
    """Layer C interpreter-loop operator, XObject-recursion & deadline enforcer (R3-SB-3, I-SB-2, I-SB-3)."""

    def __init__(self, rsrcmgr: PDFResourceManager, device: PDFDevice, budget: _PreflightBudget) -> None:
        super().__init__(rsrcmgr, device)
        self.budget = budget

    def dup(self) -> "_BudgetedPageInterpreter":
        # Mandatory I-SB-2: share ONE mutable budget across all nested subinterp() instances!
        return self.__class__(self.rsrcmgr, self.device, self.budget)

    def execute(self, streams) -> None:
        valid_streams: list[PDFStream] = []
        self.stream_ids.clear()
        for obj in streams:
            stream = stream_value(obj)
            if stream.objid is None:
                continue
            if stream.objid not in self.parent_stream_ids:
                _bounded_decode_stream(stream, self.budget)
                valid_streams.append(stream)
                self.stream_ids.add(stream.objid)
        _fast_prescan_stream_ops(valid_streams, self.budget)
        try:
            parser = PDFContentParser(valid_streams)
        except PSEOF:
            return
        budget = self.budget
        while True:
            try:
                (_, obj) = parser.nextobject()
            except PSEOF:
                break
            if isinstance(obj, PSKeyword):
                budget.page_ops += 1
                budget.total_ops += 1
                if budget.page_ops > budget.max_page_ops:
                    raise PDFResourceLimitError(
                        f"Trang PDF vượt quá giới hạn {budget.max_page_ops} toán tử"
                    )
                if budget.total_ops > budget.max_total_ops:
                    raise PDFResourceLimitError(
                        f"Tệp PDF vượt quá giới hạn {budget.max_total_ops} toán tử"
                    )
                if (budget.total_ops & 1023) == 0 and budget.deadline is not None:
                    if time.monotonic() > budget.deadline:
                        raise PDFExtractionTimeoutError("Quá thời gian tiền kiểm tra PDF")
                budget.page_nonproductive_ops += 1
                name = keyword_name(obj)
                method = "do_{}".format(
                    name.replace("*", "_a").replace('"', "_w").replace("'", "_q")
                )
                if hasattr(self, method):
                    func = getattr(self, method)
                    nargs = func.__code__.co_argcount - 1
                    if nargs:
                        args = self.pop(nargs)
                        if len(args) == nargs:
                            func(*args)
                    else:
                        func()
                elif pdfminer_settings.STRICT:
                    raise PDFInterpreterError(f"Unknown operator: {name!r}")
                if budget.page_nonproductive_ops > _MAX_PAGE_NONPRODUCTIVE_OPS:
                    raise PDFResourceLimitError(
                        f"Trang PDF vượt quá giới hạn {_MAX_PAGE_NONPRODUCTIVE_OPS} toán tử "
                        "không tạo nội dung (ví dụ: q/Q)"
                    )
                if budget.prior_pages_nonproductive_ops + budget.page_nonproductive_ops > _MAX_TOTAL_NONPRODUCTIVE_OPS:
                    raise PDFResourceLimitError(
                        f"Tệp PDF vượt quá giới hạn {_MAX_TOTAL_NONPRODUCTIVE_OPS} toán tử "
                        "không tạo nội dung (ví dụ: q/Q)"
                    )
            else:
                self.push(obj)

    def do_Do(self, xobjid_arg) -> None:
        xobjid = literal_name(xobjid_arg)
        try:
            xobj = stream_value(self.xobjmap[xobjid])
        except KeyError:
            return
        subtype = xobj.get("Subtype")
        # R3-SB-1: strictly skip Image XObjects (never decode or charge image streams!).
        if subtype is LITERAL_IMAGE or (isinstance(subtype, PSLiteral) and literal_name(subtype) == "Image"):
            if "Width" in xobj and "Height" in xobj:
                self.budget.credit_output(_OUTPUT_OP_CREDIT)
            return
        if subtype is LITERAL_FORM and "BBox" in xobj:
            budget = self.budget
            budget.xobject_calls += 1
            if budget.xobject_calls > budget.max_xobject_calls:
                raise PDFResourceLimitError(
                    f"Tệp PDF vượt quá giới hạn {budget.max_xobject_calls} lần gọi Form XObject"
                )
            budget.xobject_depth += 1
            if budget.xobject_depth > budget.max_xobject_depth:
                raise PDFResourceLimitError(
                    f"Tệp PDF vượt quá độ sâu đệ quy Form XObject ({budget.max_xobject_depth})"
                )
            try:
                _bounded_decode_stream(xobj, budget)
                _prevalidate_font_streams(xobj.get("Resources"), budget)
                super().do_Do(xobjid_arg)
            finally:
                budget.xobject_depth -= 1


def _preflight_page(page, rsrcmgr: PDFResourceManager, budget: _PreflightBudget, remaining_chars: int | None) -> None:
    page_obj = getattr(page, "page_obj", None)
    if page_obj is None:
        return
    budget.reset_for_page(remaining_chars)
    _prevalidate_font_streams(getattr(page_obj, "resources", None), budget)
    device = _BudgetedUnicodeDevice(rsrcmgr, budget)
    interpreter = _BudgetedPageInterpreter(rsrcmgr, device, budget)
    interpreter.process_page(page_obj)


def count_pdf_pages(file_stream, max_pages: int, *, reject_encrypted: bool = False) -> int:
    # Đếm bằng pdfminer trước khi mở pdfplumber: dừng ở trang max_pages + 1,
    # vì PDF.close() của pdfplumber dựng lại mọi trang.
    try:
        document = PDFDocument(PDFParser(file_stream), password="")
        if not reject_encrypted or document.encryption is None:
            return sum(1 for _ in islice(PDFPage.create_pages(document), max_pages + 1))
    except Exception as error:
        # Khối try chỉ gọi thư viện trên dữ liệu không tin cậy.
        raise_invalid_pdf(error)
    raise InvalidPDFError(INVALID_PDF_MESSAGE)


@contextmanager
def open_preflighted_pdf_page(file_stream, page: int, *, deadline: float):
    """Open a single physical page after the caller has checked the full page count."""
    try:
        pdf = pdfplumber.open(file_stream, pages=[page])
    except Exception as error:
        raise_invalid_pdf(error)
    with pdf:
        try:
            selected = pdf.pages[0]
            _preflight_page(
                selected, PDFResourceManager(caching=True), _PreflightBudget(deadline=deadline), None,
            )
        except Exception as error:
            raise_invalid_pdf(error)
        yield selected


def read_page_texts(
    file_stream,
    max_text_chars: int | None = None,
    *,
    deadline: float | None = None,
) -> list[str]:
    texts = []
    total_chars = 0
    budget = _PreflightBudget(deadline=deadline)
    rsrcmgr = PDFResourceManager(caching=True)
    try:
        with pdfplumber.open(file_stream) as pdf:
            for idx, page in enumerate(pdf.pages):
                sep_len = 2 if idx > 0 else 0
                if max_text_chars is not None and total_chars + sep_len > max_text_chars:
                    _close_page(page)
                    raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
                remaining = None if max_text_chars is None else (max_text_chars - total_chars - sep_len)
                try:
                    _preflight_page(page, rsrcmgr, budget, remaining)
                    text, _, _, _ = _extract_page_fast(page, need_layout=False)
                    total_chars += sep_len + len(text)
                    if max_text_chars is not None and total_chars > max_text_chars:
                        raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
                    texts.append(text)
                finally:
                    _close_page(page)
    except (TextTooLongError, PDFResourceLimitError, PDFExtractionTimeoutError):
        raise
    except Exception as error:
        raise_invalid_pdf(error)
    return texts


def check_page_count(file_stream, max_pages: int):
    file_stream.seek(0)
    page_count = count_pdf_pages(file_stream, max_pages)
    if page_count == 0:
        raise InvalidPDFError("Tệp PDF không có trang nào")
    if page_count > max_pages:
        raise PDFPageLimitError(f"Tệp PDF vượt quá {max_pages} trang")
    file_stream.seek(0)


def text_warnings(text) -> list[str]:
    warnings = []
    if "\x00" in text:
        warnings.append("NULL_CHARACTER")
    if not text.replace("\x00", "").strip():
        warnings.append("EMPTY_TEXT")
    return warnings


def extract_pdf(
    file_stream,
    max_pages: int,
    max_text_chars: int | None = None,
    *,
    deadline: float | None = None,
    include_layout: bool = False,
) -> list[dict]:
    if include_layout:
        return extract_pdf_lines(file_stream, max_pages, max_text_chars, deadline=deadline)
    check_page_count(file_stream, max_pages)
    pages = []
    for page_number, text in enumerate(
        read_page_texts(file_stream, max_text_chars=max_text_chars, deadline=deadline),
        start=1,
    ):
        pages.append({
            "page_number": page_number,
            "text": text,
            "warnings": text_warnings(text),
        })
    return pages


def page_line_boxes(text, text_lines):
    # Ghép tọa độ theo thứ tự các dòng không trắng; lệch ở bất kỳ dòng nào thì không gắn tọa độ nào.
    # Tách dòng giống layout_cleaner để chỉ số dòng của hai tầng luôn khớp.
    lines = re.split(r"\r\n|\r|\n", text)
    filled = [index for index, line in enumerate(lines) if line.strip()]
    if len(filled) != len(text_lines):
        return None
    boxes = [None] * len(lines)
    for index, text_line in zip(filled, text_lines):
        if text_line["text"].strip() != lines[index].strip():
            return None
        boxes[index] = {key: float(text_line[key]) for key in ("x0", "top", "x1", "bottom")}
    return boxes


def image_coverage(images, width, height) -> float:
    # Tỷ lệ diện tích của ảnh lớn nhất (không cộng các ảnh chồng nhau).
    area = width * height
    if area <= 0:
        return 0.0
    largest = 0.0
    for image in images:
        image_width = max(0.0, min(image["x1"], width) - max(image["x0"], 0.0))
        image_height = max(0.0, min(image["bottom"], height) - max(image["top"], 0.0))
        largest = max(largest, image_width * image_height)
    return min(1.0, float(largest / area))


def page_line_words(line_boxes, words):
    """Assign compact word x-coordinates ONLY on multi-column candidate lines (N4-4, N-A1, F-M4-1/2/3).

    Uses an exact worst-case O((W + L) log(W + L)) vertical sweep-line with:
      - an active-interval min-heap keyed by end_y for O(L log L) expirations,
      - an iterative presence segment tree over distinct box center_y values for O(log L)
        predecessor/successor lookup even when Theta(L) tall boxes overlap every word (F-M4-2),
      - per-center min-heaps of active line_idx with lazy deletion for exact smallest-idx ties,
      - (x0, orig_word_idx) sorting for exact raw-order tie-breaking on equal-x0 words (F-M4-3).
    """
    if line_boxes is None or not words:
        return None
    per_line_indexed: list[list[tuple[float, int, str, float]] | None] = [
        [] if box is not None else None for box in line_boxes
    ]
    has_any_box = False
    raw_boxes: list[tuple[float, float, float, int]] = []
    for idx, box in enumerate(line_boxes):
        if box is None:
            continue
        has_any_box = True
        top = float(box["top"])
        bottom = float(box["bottom"])
        if not (math.isfinite(top) and math.isfinite(bottom)):
            continue
        start_y = top - 2.0
        end_y = bottom + 2.0
        if start_y <= end_y:
            raw_boxes.append((start_y, end_y, (top + bottom) / 2.0, idx))
    if not has_any_box:
        return None
    if not raw_boxes:
        return [None] * len(line_boxes)

    sorted_words: list[tuple[float, int, str, float, float]] = []
    for w_ord, w in enumerate(words):
        w_text = w.get("text")
        if not w_text:
            continue
        w_top = float(w["top"])
        w_bottom = float(w["bottom"])
        if not (math.isfinite(w_top) and math.isfinite(w_bottom)):
            continue
        mid_y = (w_top + w_bottom) / 2.0
        sorted_words.append((mid_y, w_ord, w_text, float(w["x0"]), float(w["x1"])))
    if not sorted_words:
        return [None] * len(line_boxes)
    sorted_words.sort(key=lambda item: item[0])

    # Compress distinct finite center_y values into [0, n_centers)
    distinct_centers = sorted({b[2] for b in raw_boxes})
    center_to_rank = {c: r for r, c in enumerate(distinct_centers)}
    n_centers = len(distinct_centers)
    seg_size = 1
    while seg_size < n_centers:
        seg_size <<= 1
    seg_tree = [0] * (2 * seg_size)
    center_counts = [0] * n_centers
    center_heaps: list[list[int]] = [[] for _ in range(n_centers)]
    alive = [False] * len(line_boxes)

    sorted_boxes = sorted(
        ((s, e, center_to_rank[c], idx) for s, e, c, idx in raw_boxes),
        key=lambda item: (item[0], item[3]),
    )
    n_boxes = len(sorted_boxes)

    def _seg_add(rank: int, delta: int) -> None:
        node = seg_size + rank
        while node:
            seg_tree[node] += delta
            node >>= 1

    def _seg_find_le(max_rank: int) -> int:
        if max_rank < 0 or seg_tree[1] == 0:
            return -1
        if max_rank >= n_centers:
            max_rank = n_centers - 1
        node = seg_size + max_rank
        if seg_tree[node]:
            return max_rank
        while node > 1:
            if (node & 1) and seg_tree[node - 1]:
                node -= 1
                while node < seg_size:
                    right = (node << 1) | 1
                    node = right if seg_tree[right] else (node << 1)
                return node - seg_size
            node >>= 1
        return -1

    def _seg_find_ge(min_rank: int) -> int:
        if min_rank >= n_centers or seg_tree[1] == 0:
            return -1
        if min_rank < 0:
            min_rank = 0
        node = seg_size + min_rank
        if seg_tree[node]:
            return min_rank
        while node > 1:
            if not (node & 1) and seg_tree[node + 1]:
                node += 1
                while node < seg_size:
                    left = node << 1
                    node = left if seg_tree[left] else (left | 1)
                return node - seg_size
            node >>= 1
        return -1

    def _min_alive_idx(rank: int) -> int:
        heap = center_heaps[rank]
        while not alive[heap[0]]:
            heapq.heappop(heap)
        return heap[0]

    # Active min-heap of (end_y, center_rank, line_idx) covering current sweep coordinate mid_y.
    active_by_end: list[tuple[float, int, int]] = []
    bi = 0
    for mid_y, w_ord, w_text, wx0, wx1 in sorted_words:
        while bi < n_boxes and sorted_boxes[bi][0] <= mid_y:
            _, end_y, rank, line_idx = sorted_boxes[bi]
            bi += 1
            if end_y >= mid_y:
                alive[line_idx] = True
                heapq.heappush(active_by_end, (end_y, rank, line_idx))
                heapq.heappush(center_heaps[rank], line_idx)
                if center_counts[rank] == 0:
                    _seg_add(rank, 1)
                center_counts[rank] += 1
        while active_by_end and active_by_end[0][0] < mid_y:
            _, rank, line_idx = heapq.heappop(active_by_end)
            alive[line_idx] = False
            center_counts[rank] -= 1
            if center_counts[rank] == 0:
                _seg_add(rank, -1)
        if not active_by_end:
            continue
        if len(active_by_end) == 1:
            best_idx = active_by_end[0][2]
        else:
            pos = bisect_left(distinct_centers, mid_y)
            r_right = _seg_find_ge(pos)
            r_left = _seg_find_le(pos - 1)
            if r_left == -1:
                best_idx = _min_alive_idx(r_right)
            elif r_right == -1:
                best_idx = _min_alive_idx(r_left)
            else:
                d_left = mid_y - distinct_centers[r_left]
                d_right = distinct_centers[r_right] - mid_y
                if d_left < d_right:
                    best_idx = _min_alive_idx(r_left)
                elif d_right < d_left:
                    best_idx = _min_alive_idx(r_right)
                else:
                    idx_l = _min_alive_idx(r_left)
                    idx_r = _min_alive_idx(r_right)
                    best_idx = idx_l if idx_l < idx_r else idx_r
        per_line_indexed[best_idx].append((wx0, w_ord, w_text, wx1))

    gaps: list[float] = []
    per_line: list[list[tuple[str, float, float]] | None] = [None] * len(line_boxes)
    for line_idx, entry in enumerate(per_line_indexed):
        if not entry:
            continue
        if len(entry) >= 2:
            # F-M4-3: Sort by (x0, orig_word_idx) to preserve exact raw-word-order tie-breaking.
            entry.sort(key=lambda item: (item[0], item[1]))
            ordered = [(item[2], item[0], item[3]) for item in entry]
            per_line[line_idx] = ordered
            for a, b in zip(ordered, ordered[1:]):
                g = b[1] - a[2]
                if g > 0.2:
                    gaps.append(g)
        else:
            item = entry[0]
            per_line[line_idx] = [(item[2], item[0], item[3])]
    if not gaps:
        return [None] * len(line_boxes)
    gaps.sort()
    med_space = gaps[len(gaps) // 4] if len(gaps) >= 4 else gaps[len(gaps) // 2]
    col_gap_threshold = max(2.0 * med_space, 8.0)
    # Retain compact (text, x0, x1) tuples ONLY on lines with at least one column-sized gap,
    # keeping ordinary prose pages near zero retained memory (preserving SEC-F15.2-A N-A1 < 1 MiB).
    compact: list[list[tuple[str, float, float]] | None] = []
    for entry in per_line:
        if entry and len(entry) >= 2 and any((b[1] - a[2]) >= col_gap_threshold for a, b in zip(entry, entry[1:])):
            compact.append(entry)
        else:
            compact.append(None)
    return compact


def read_page_layouts(
    file_stream,
    max_text_chars: int | None = None,
    *,
    deadline: float | None = None,
    page_range: tuple[int, int] | None = None,
) -> list[dict]:
    # Khối try chỉ gọi thư viện trên dữ liệu không tin cậy; xử lý kết quả nằm ngoài
    # để lỗi lập trình không bị dán nhãn thành "PDF hỏng".
    layouts = []
    total_chars = 0
    budget = _PreflightBudget(deadline=deadline)
    rsrcmgr = PDFResourceManager(caching=True)
    first_page, last_page = page_range if page_range is not None else (None, None)
    try:
        pdf = pdfplumber.open(file_stream)
    except Exception as error:
        raise_invalid_pdf(error)
    with pdf:
        try:
            pages_iter = iter(pdf.pages)
        except Exception as error:
            raise_invalid_pdf(error)
        idx = 0
        while True:
            try:
                page = next(pages_iter)
            except StopIteration:
                break
            except Exception as error:
                raise_invalid_pdf(error)
            page_number = idx + 1
            if first_page is not None and (page_number < first_page or page_number > last_page):
                _close_page(page)
                if budget.deadline is not None and time.monotonic() > budget.deadline:
                    raise PDFExtractionTimeoutError("Quá thời gian tiền kiểm tra PDF")
                sep_len = 2 if idx > 0 else 0
                if max_text_chars is not None and total_chars + sep_len > max_text_chars:
                    raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
                total_chars += sep_len
                layouts.append({
                    "text": "",
                    "width": 0.0,
                    "height": 0.0,
                    "rotation": 0,
                    "x0": 0.0,
                    "top": 0.0,
                    "line_boxes": [],
                    "line_words": [],
                    "image_coverage": 0.0,
                    "has_images": False,
                    "scoped_placeholder": True,
                })
                idx += 1
                continue
            sep_len = 2 if idx > 0 else 0
            if max_text_chars is not None and total_chars + sep_len > max_text_chars:
                _close_page(page)
                raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
            remaining = None if max_text_chars is None else (max_text_chars - total_chars - sep_len)
            try:
                try:
                    _preflight_page(page, rsrcmgr, budget, remaining)
                    text, text_lines, raw_words, images = _extract_page_fast(
                        page, need_layout=True, need_words=True,
                    )
                    total_chars += sep_len + len(text)
                    if max_text_chars is not None and total_chars > max_text_chars:
                        raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
                    width = float(page.width)
                    height = float(page.height)
                    rotation = page.rotation
                    x0, top = map(float, page.bbox[:2])
                except (TextTooLongError, PDFResourceLimitError, PDFExtractionTimeoutError):
                    raise
                except Exception as error:
                    raise_invalid_pdf(error)
            finally:
                _close_page(page)
            boxes = page_line_boxes(text, text_lines)
            layouts.append({
                "text": text,
                "width": width,
                "height": height,
                "rotation": rotation,
                "x0": x0,
                "top": top,
                "line_boxes": boxes,
                "line_words": page_line_words(boxes, raw_words),
                "image_coverage": image_coverage(images, width, height),
                "has_images": bool(images),
            })
            idx += 1
    return layouts


def extract_pdf_lines(
    file_stream,
    max_pages: int,
    max_text_chars: int | None = None,
    *,
    deadline: float | None = None,
    page_range: tuple[int, int] | None = None,
) -> list[dict]:
    """Như extract_pdf, thêm kích thước trang, tọa độ từng dòng (khi ghép khớp) và độ phủ ảnh."""
    check_page_count(file_stream, max_pages)
    if page_range is not None:
        first_page, last_page = page_range
        if (
            type(first_page) is not int
            or type(last_page) is not int
            or not 1 <= first_page <= last_page <= max_pages
        ):
            raise ValueError("Invalid selected page range")
    layouts = read_page_layouts(
        file_stream,
        max_text_chars=max_text_chars,
        deadline=deadline,
        page_range=page_range,
    )
    if page_range is not None and page_range[1] > len(layouts):
        raise ValueError("Invalid selected page range")
    pages = []
    for page_number, layout in enumerate(layouts, start=1):
        if layout.get("scoped_placeholder"):
            pages.append({"page_number": page_number, **layout, "warnings": []})
            continue
        warnings = text_warnings(layout["text"])
        if layout["line_boxes"] is None and layout["text"].strip():
            warnings.append("LINE_GEOMETRY_UNAVAILABLE")
        pages.append({"page_number": page_number, **layout, "warnings": warnings})
    return pages
