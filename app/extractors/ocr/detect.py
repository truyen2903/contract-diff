"""Detect whether each PDF page is clean digital text, scanned, garbled, mixed, or blank (Directives C & D)."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import unicodedata
from typing import Literal

import numpy as np

from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LAParams, LTChar, LTContainer, LTImage, LTPage
from pdfminer.pdfinterp import PDFContentParser, PDFPageInterpreter, PDFResourceManager
from pdfminer.pdftypes import PDFStream, dict_value, num_value, resolve1, stream_value
from pdfminer.psparser import PSEOF, PSKeyword, PSLiteral, keyword_name, literal_name
from pdfplumber import utils as pdfplumber_utils

from app.extractors.layout_cleaner import CID, GARBLED, LEGACY_ENCODING, check_combining_mark_runs
from app.extractors.ocr.critical import classify_line_words
from app.extractors.ocr.geometry import (
    bbox_area,
    bbox_intersection_area,
    bbox_iou,
    clamp_bbox,
    displayed_bbox_to_unrotated,
    union_bboxes,
)
from app.extractors.ocr.models import OCRLine, OCRReading, OCRWord


PageDecisionKind = Literal["PDF_TEXT", "OCR", "MIXED", "BLANK_DIGITAL"]
_INVISIBLE_RENDER_MODES = frozenset({3, 7})
_FILL_PATH_OPS = frozenset({"f", "F", "f*", "B", "B*", "b", "b*", "sh"})
_MOJIBAKE_ADJACENT_RE = re.compile(
    r"(?:[A-Za-z][\u00a1-\u00bf\u00c6\u00c7\u00cb\u00ce\u00cf\u00d1\u00d6-\u00d8\u00db\u00dc\u00de\u00df"
    r"\u00e6\u00e7\u00eb\u00ee\u00ef\u00f1\u00f6-\u00f8\u00fb\u00fc\u00fe\u00ff]"
    r"|[\u00a7\u00ae\u00b0\u00b5\u00b6\u00b8\u00b9\u00ac\u00ad\u00df][A-Za-z])"
)
_TCVN3_MIDWORD_RE = re.compile(r"[a-z][\u00c0-\u00dd]")


class _TrCaptureAnalyzer(PDFLayoutAnalyzer):
    def __init__(self, rsrcmgr: PDFResourceManager, laparams: LAParams | None = None) -> None:
        super().__init__(rsrcmgr, pageno=1, laparams=laparams)
        self.current_render_mode: int = 0
        self.result_page: LTPage | None = None

    def receive_layout(self, ltpage: LTPage) -> None:
        self.result_page = ltpage

    def render_string(self, textstate, seq, ncs, graphicstate) -> None:
        self.current_render_mode = int(getattr(textstate, "render", 0) or 0)
        super().render_string(textstate, seq, ncs, graphicstate)

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate) -> float:
        before_len = len(self.cur_item._objs) if self.cur_item is not None else 0
        adv = super().render_char(matrix, font, fontsize, rise=rise, scaling=scaling, cid=cid, ncs=ncs, graphicstate=graphicstate)
        if self.cur_item is not None and len(self.cur_item._objs) > before_len:
            self.cur_item._objs[-1]._ocr_tr_invis = self.current_render_mode in _INVISIBLE_RENDER_MODES  # type: ignore[attr-defined]
        return adv


def _detect_hiding_constructs_on_page(
    pl_page,
    visible_lines: list[OCRLine],
    image_bboxes_unrot: list[list[float]],
    unrotated_width: float,
    unrotated_height: float,
    rotation: int,
    disp_offset_x: float,
    disp_offset_y: float,
) -> tuple[set[str], list[list[float]]]:
    """Directive C: detect clip/alpha/invisible-mode/overpaint constructs without modeling clipping or paint order."""
    constructs: set[str] = set()
    affected_boxes: list[list[float]] = []
    page_obj = getattr(pl_page, "page_obj", None)
    if page_obj is None:
        return constructs, affected_boxes

    visited_dicts: set[int] = set()
    content_streams: list[PDFStream] = []
    seen_streams: set[int] = set()

    def _add_streams(obj) -> None:
        if obj is None:
            return
        raw = resolve1(obj)
        for item in (raw if isinstance(raw, (list, tuple)) else [raw]):
            try:
                st = stream_value(item)
            except Exception:
                continue
            sid = st.objid if st.objid is not None else id(st)
            if sid not in seen_streams:
                seen_streams.add(sid)
                content_streams.append(st)

    def _scan_resources(res_obj, depth: int) -> None:
        if res_obj is None or depth > 16:
            return
        try:
            res = dict_value(res_obj)
        except Exception:
            return
        if id(res) in visited_dicts:
            return
        visited_dicts.add(id(res))

        for eref in (dict_value(res["ExtGState"]).values() if "ExtGState" in res else ()):
            try:
                eg = dict_value(resolve1(eref))
                for alpha_key in ("ca", "CA"):
                    if alpha_key in eg:
                        try:
                            if float(num_value(resolve1(eg[alpha_key]))) < 0.999:
                                constructs.add("alpha_extgstate")
                        except Exception:
                            constructs.add("alpha_extgstate")
                sm = resolve1(eg.get("SMask"))
                if sm is not None and not (isinstance(sm, PSLiteral) and literal_name(sm) == "None"):
                    constructs.add("smask_extgstate")
            except Exception:
                continue

        for xref in (dict_value(res["XObject"]).values() if "XObject" in res else ()):
            try:
                xs = resolve1(xref)
                if isinstance(xs, PDFStream) and isinstance(resolve1(xs.attrs.get("Subtype")), PSLiteral):
                    if literal_name(resolve1(xs.attrs.get("Subtype"))) == "Form":
                        _add_streams(xs)
                        _scan_resources(xs.attrs.get("Resources"), depth + 1)
            except Exception:
                continue

    _add_streams(getattr(page_obj, "contents", None) or page_obj.attrs.get("Contents"))
    _scan_resources(getattr(page_obj, "resources", None) or page_obj.attrs.get("Resources"), 0)

    saw_fill_op = False
    for st in content_streams:
        try:
            parser = PDFContentParser([st])
        except Exception:
            continue
        operands: list[object] = []
        while True:
            try:
                _, obj = parser.nextobject()
            except (PSEOF, Exception):
                break
            if isinstance(obj, PSKeyword):
                op = keyword_name(obj)
                if op in ("W", "W*"):
                    constructs.add("clip_path")
                elif op == "sh":
                    constructs.add("shading_overpaint")
                elif op in _FILL_PATH_OPS:
                    saw_fill_op = True
                elif op == "Tr" and operands:
                    try:
                        if int(num_value(resolve1(operands[-1]))) in _INVISIBLE_RENDER_MODES:
                            constructs.add("invisible_render_mode")
                    except Exception:
                        pass
                elif op in ("Tf", "Tz") and operands:
                    try:
                        if abs(float(num_value(resolve1(operands[-1])))) <= 1e-6:
                            constructs.add("zero_scale_text")
                    except Exception:
                        pass
                operands.clear()
            else:
                operands.append(obj)
                if len(operands) > 8:
                    operands.pop(0)

    all_words = [w for ln in visible_lines for w in ln.words]
    if all_words and (saw_fill_op or image_bboxes_unrot):
        paint_boxes: list[list[float]] = list(image_bboxes_unrot)
        checked_shapes = False
        for attr in ("rects", "curves"):
            shapes = getattr(pl_page, attr, None)
            if shapes is not None:
                checked_shapes = True
                for sh in shapes:
                    if sh.get("fill", True):
                        pb = displayed_bbox_to_unrotated(
                            [float(sh["x0"]) - disp_offset_x, float(sh["top"]) - disp_offset_y, float(sh["x1"]) - disp_offset_x, float(sh["bottom"]) - disp_offset_y],
                            unrotated_width, unrotated_height, rotation,
                        )
                        if bbox_area(pb) > 0.0:
                            paint_boxes.append(pb)
        if saw_fill_op and not checked_shapes:
            constructs.add("overpaint_candidate")
        else:
            for w in all_words:
                if any(bbox_intersection_area(w.bbox, pb) > 0.0 for pb in paint_boxes):
                    constructs.add("overpaint_candidate")
                    affected_boxes.append(list(w.bbox))

    if constructs and not affected_boxes:
        affected_boxes = [list(ln.bbox) for ln in visible_lines]
    return constructs, affected_boxes


@dataclass(slots=True)
class ExtractedDigitalPage:
    all_raw_text: str
    visible_lines: list[OCRLine]
    image_bboxes_unrot: list[list[float]]
    invisible_word_bboxes_unrot: list[list[float]]
    clipped_word_bboxes_unrot: list[list[float]]
    hiding_constructs: set[str]
    unconfirmed_bboxes_unrot: list[list[float]]
    off_cropbox_word_count: int
    invisible_word_count: int


def extract_digital_page_visibility(
    pl_page,
    unrotated_width: float,
    unrotated_height: float,
    rotation: int,
    disp_offset_x: float,
    disp_offset_y: float,
    rsrcmgr: PDFResourceManager | None = None,
) -> ExtractedDigitalPage | None:
    page_obj = getattr(pl_page, "page_obj", None)
    if page_obj is None or not hasattr(pl_page, "mediabox") or not hasattr(pl_page, "height"):
        return None
    mgr = rsrcmgr or PDFResourceManager(caching=True)
    analyzer = _TrCaptureAnalyzer(mgr, laparams=None)
    PDFPageInterpreter(mgr, analyzer).process_page(page_obj)
    if analyzer.result_page is None:
        return None

    rot = int(rotation) % 360
    mb_x0, mb_top = pl_page.mediabox[:2]
    p_height = float(pl_page.height)
    disp_w = unrotated_height if rot in (90, 270) else unrotated_width
    disp_h = unrotated_width if rot in (90, 270) else unrotated_height

    lt_chars: list[LTChar] = []
    lt_images: list[LTImage] = []
    stack = list(reversed(analyzer.result_page._objs))
    while stack:
        obj = stack.pop()
        if isinstance(obj, LTChar):
            lt_chars.append(obj)
        elif isinstance(obj, LTImage):
            lt_images.append(obj)
        elif isinstance(obj, LTContainer):
            stack.extend(reversed(obj._objs))

    image_bboxes_unrot: list[list[float]] = []
    for im in lt_images:
        dx0 = (float(im.x0) + mb_x0 if mb_x0 else float(im.x0)) - disp_offset_x
        dx1 = (float(im.x1) + mb_x0 if mb_x0 else float(im.x1)) - disp_offset_x
        dtop = (p_height - float(im.y1) + mb_top) - disp_offset_y
        dbot = (p_height - float(im.y0) + mb_top) - disp_offset_y
        if dx1 > 0.0 and dbot > 0.0 and dx0 < disp_w and dtop < disp_h:
            ib = displayed_bbox_to_unrotated([dx0, dtop, dx1, dbot], unrotated_width, unrotated_height, rot)
            if bbox_area(ib) > 0.0:
                image_bboxes_unrot.append(ib)

    if not lt_chars:
        return ExtractedDigitalPage("", [], image_bboxes_unrot, [], [], set(), [], 0, 0)

    use_unrot = rot != 0 and sum(1 for c in lt_chars if float(c.matrix[0]) <= 0.05) >= 0.5 * len(lt_chars)
    all_char_dicts: list[dict] = []
    vis_all_chars: list[dict] = []
    invis_in_crop_chars: list[dict] = []

    for idx, c in enumerate(lt_chars):
        ch_text = c.get_text()
        dx0 = (float(c.x0) + mb_x0 if mb_x0 else float(c.x0)) - disp_offset_x
        dx1 = (float(c.x1) + mb_x0 if mb_x0 else float(c.x1)) - disp_offset_x
        dtop = (p_height - float(c.y1) + mb_top) - disp_offset_y
        dbot = (p_height - float(c.y0) + mb_top) - disp_offset_y
        if rot == 0:
            ux0, utop, ux1, ubot = dx0, dtop, dx1, dbot
        elif rot == 90:
            ux0, utop, ux1, ubot = dtop, unrotated_height - dx1, dbot, unrotated_height - dx0
        elif rot == 180:
            ux0, utop, ux1, ubot = unrotated_width - dx1, unrotated_height - dbot, unrotated_width - dx0, unrotated_height - dtop
        else:
            ux0, utop, ux1, ubot = unrotated_width - dbot, dx0, unrotated_width - dtop, dx1

        rx0, rtop, rx1, rbot = (ux0, utop, ux1, ubot) if use_unrot else (dx0, dtop, dx1, dbot)
        rw_c, rh_c = max(0.1, rx1 - rx0), max(0.1, rbot - rtop)
        outside = dx1 <= 0.05 or dbot <= 0.05 or dx0 >= disp_w - 0.05 or dtop >= disp_h - 0.05
        straddles = not outside and not ch_text.isspace() and (dx0 < -0.35 or dtop < -0.35 or dx1 > disp_w + 0.35 or dbot > disp_h + 0.35)
        c_dict = {
            "text": ch_text, "x0": rx0, "x1": rx1, "top": rtop, "bottom": rbot, "y0": -rbot, "y1": -rtop,
            "doctop": rtop, "width": rw_c, "height": rh_c, "adv": rw_c, "size": rh_c, "upright": True,
            "matrix": (1.0, 0.0, 0.0, 1.0, rx0, -rbot), "fontname": c.fontname,
            "_dx0": dx0, "_dtop": dtop, "_dx1": dx1, "_dbot": dbot, "_outside": outside, "_straddles": straddles, "_ord": idx,
        }
        all_char_dicts.append(c_dict)
        if bool(getattr(c, "_ocr_tr_invis", False)):
            if not outside and not ch_text.isspace():
                invis_in_crop_chars.append(c_dict)
        else:
            vis_all_chars.append(c_dict)

    invisible_word_bboxes: list[list[float]] = []
    invisible_word_count = 0
    if invis_in_crop_chars:
        for iw in pdfplumber_utils.extract_words(invis_in_crop_chars, keep_blank_chars=False, use_text_flow=False):
            if str(iw.get("text") or "").strip():
                invisible_word_count += 1
                box = [iw["x0"], iw["top"], iw["x1"], iw["bottom"]]
                invisible_word_bboxes.append(clamp_bbox(box, unrotated_width, unrotated_height) if use_unrot else displayed_bbox_to_unrotated(box, unrotated_width, unrotated_height, rot))

    off_cropbox_words = 0
    clipped_word_bboxes: list[list[float]] = []
    kept_word_items: list[tuple[float, float, float, OCRWord]] = []
    if vis_all_chars:
        for w_idx, pw in enumerate(pdfplumber_utils.extract_words(vis_all_chars, keep_blank_chars=False, use_text_flow=False, return_chars=True)):
            w_chars = [ch for ch in pw.get("chars", ()) if not str(ch.get("text") or "").isspace()]
            in_chars = [ch for ch in w_chars if not ch["_outside"]]
            if not w_chars:
                continue
            if not in_chars:
                off_cropbox_words += 1
                continue
            if len(in_chars) < len(w_chars):
                off_cropbox_words += 1
            vis_text = "".join(ch["text"] for ch in in_chars).strip()
            if not vis_text:
                continue
            unrot_bbox = displayed_bbox_to_unrotated(
                [min(float(ch["_dx0"]) for ch in in_chars), min(float(ch["_dtop"]) for ch in in_chars), max(float(ch["_dx1"]) for ch in in_chars), max(float(ch["_dbot"]) for ch in in_chars)],
                unrotated_width, unrotated_height, rot,
            )
            if (len(in_chars) < len(w_chars)) or any(ch["_straddles"] for ch in in_chars):
                clipped_word_bboxes.append(unrot_bbox)
            rx0_w = min(float(ch["x0"]) for ch in in_chars)
            mid_ry = 0.5 * (min(float(ch["top"]) for ch in in_chars) + max(float(ch["bottom"]) for ch in in_chars))
            kept_word_items.append((mid_ry, rx0_w, float(w_idx), OCRWord(text=vis_text, bbox=unrot_bbox, conf=None, source="PDF_TEXT", readings=[OCRReading(text=vis_text, conf=None, config="pdf_text")])))

    visible_lines = _group_word_items_into_lines(kept_word_items, unrotated_width, unrotated_height)
    hiding_constructs, unconfirmed_boxes = _detect_hiding_constructs_on_page(
        pl_page, visible_lines, image_bboxes_unrot, unrotated_width, unrotated_height, rot, disp_offset_x, disp_offset_y
    )
    return ExtractedDigitalPage(
        "".join(c["text"] for c in all_char_dicts), visible_lines, image_bboxes_unrot, invisible_word_bboxes,
        clipped_word_bboxes, hiding_constructs, unconfirmed_boxes, off_cropbox_words, invisible_word_count,
    )


def _group_word_items_into_lines(word_items: list[tuple[float, float, float, OCRWord]], unrotated_width: float, unrotated_height: float) -> list[OCRLine]:
    if not word_items:
        return []
    word_items.sort(key=lambda it: (it[0], it[1], it[2]))
    buckets: list[list[tuple[float, float, OCRWord]]] = []
    cur_group: list[tuple[float, float, OCRWord]] = []
    cur_bot = 0.0
    for mid_y, x0_w, ord_idx, w_obj in word_items:
        wh = max(1.0, w_obj.bbox[3] - w_obj.bbox[1])
        if not cur_group or mid_y <= cur_bot + 0.30 * wh:
            cur_group.append((x0_w, ord_idx, w_obj))
            cur_bot = max(cur_bot, mid_y + 0.45 * wh) if len(cur_group) > 1 else (mid_y + 0.45 * wh)
        else:
            buckets.append(cur_group)
            cur_group = [(x0_w, ord_idx, w_obj)]
            cur_bot = mid_y + 0.45 * wh
    if cur_group:
        buckets.append(cur_group)

    out_lines: list[OCRLine] = []
    for bucket in buckets:
        bucket.sort(key=lambda item: (item[0], item[1]))
        words = [item[2] for item in bucket]
        classify_line_words(words)
        out_lines.append(OCRLine(text=" ".join(w.text for w in words), bbox=clamp_bbox(union_bboxes([w.bbox for w in words]), unrotated_width, unrotated_height), words=words))
    return out_lines


@dataclass(slots=True)
class PageInspection:
    page_number: int
    width: float
    height: float
    rotation: int
    decision: PageDecisionKind
    raw_text: str
    digital_lines: list[OCRLine] = field(default_factory=list)
    untexted_image_bboxes: list[list[float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    reason: str = ""


def is_garbled_digital_text(text: str) -> bool:
    if not text:
        return False
    check_combining_mark_runs(text)
    norm = unicodedata.normalize("NFC", text)
    visible_chars = [ch for ch in norm if not ch.isspace()]
    n_vis = len(visible_chars)
    if n_vis == 0:
        return False
    bad_spans = sum(len(m.group(0)) for m in GARBLED.finditer(norm))
    if bad_spans / n_vis > 0.01 or bad_spans >= 4 or len(CID.findall(norm)) >= 2 or len(LEGACY_ENCODING.findall(norm)) >= 3:
        return True
    mojibake_hits = len(_MOJIBAKE_ADJACENT_RE.findall(norm)) + len(_TCVN3_MIDWORD_RE.findall(norm))
    if mojibake_hits >= 3 or (n_vis >= 10 and mojibake_hits / n_vis >= 0.06):
        return True
    weird = sum(1 for ch in visible_chars if unicodedata.category(ch).startswith("C") or (unicodedata.category(ch)[0] not in ("L", "N") and ch not in ".,;:!?()[]{}<>\"'“”‘’/-–—+*=&#%‰$€£¥₫@\\|_~^`•·…°±≤≥"))
    alpha_or_digit = sum(1 for ch in visible_chars if unicodedata.category(ch)[0] in ("L", "N"))
    return (n_vis >= 15 and weird / n_vis > 0.18) or (n_vis >= 25 and alpha_or_digit / n_vis < 0.25)


def build_digital_lines_and_words(
    raw_words: list[dict] | None,
    text_lines: list[dict] | None,
    unrotated_width: float,
    unrotated_height: float,
    *,
    rotation: int = 0,
    disp_offset_x: float = 0.0,
    disp_offset_y: float = 0.0,
    excluded: dict[str, int] | None = None,
    clipped_bboxes: list[list[float]] | None = None,
) -> list[OCRLine]:
    if excluded is not None:
        excluded.setdefault("off_cropbox", 0)
    if not raw_words:
        return []
    disp_w = unrotated_height if (rotation % 360) in (90, 270) else unrotated_width
    disp_h = unrotated_width if (rotation % 360) in (90, 270) else unrotated_height
    word_items: list[tuple[float, float, float, OCRWord]] = []
    for idx, rw in enumerate(raw_words):
        w_text = str(rw.get("text") or "").strip()
        if not w_text:
            continue
        dx0, dtop = float(rw["x0"]) - disp_offset_x, float(rw["top"]) - disp_offset_y
        dx1, dbot = float(rw["x1"]) - disp_offset_x, float(rw["bottom"]) - disp_offset_y
        if dx1 <= 0.0 or dbot <= 0.0 or dx0 >= disp_w or dtop >= disp_h:
            if excluded is not None:
                excluded["off_cropbox"] += 1
            continue
        unrot_bbox = displayed_bbox_to_unrotated([dx0, dtop, dx1, dbot], unrotated_width, unrotated_height, rotation)
        if clipped_bboxes is not None and (dx0 < -0.5 or dtop < -0.5 or dx1 > disp_w + 0.5 or dbot > disp_h + 0.5):
            clipped_bboxes.append(unrot_bbox)
        word_items.append((0.5 * (dtop + dbot), dx0, float(idx), OCRWord(text=w_text, bbox=unrot_bbox, conf=None, source="PDF_TEXT", readings=[OCRReading(text=w_text, conf=None, config="pdf_text")])))
    return _group_word_items_into_lines(word_items, unrotated_width, unrotated_height)


def _region_has_non_uniform_pixels(
    preview_gray: np.ndarray | None,
    digital_words: list[OCRWord],
    page_width: float,
    page_height: float,
    roi_pdf_bbox: list[float] | None = None,
    *,
    min_pixels: int = 4,
) -> bool:
    if preview_gray is None or preview_gray.size == 0:
        return False
    h_px, w_px = preview_gray.shape[:2]
    sx, sy = w_px / max(1e-6, page_width), h_px / max(1e-6, page_height)
    unmasked = np.ones((h_px, w_px), dtype=bool)
    for w in digital_words:
        unmasked[max(0, int((w.bbox[1] - 1.0) * sy)) : min(h_px, int(np.ceil((w.bbox[3] + 1.0) * sy))), max(0, int((w.bbox[0] - 1.0) * sx)) : min(w_px, int(np.ceil((w.bbox[2] + 1.0) * sx)))] = False
    if roi_pdf_bbox is not None:
        rx0, ry0 = max(0, int(roi_pdf_bbox[0] * sx)), max(0, int(roi_pdf_bbox[1] * sy))
        rx1, ry1 = min(w_px, max(rx0 + 1, int(np.ceil(roi_pdf_bbox[2] * sx)))), min(h_px, max(ry0 + 1, int(np.ceil(roi_pdf_bbox[3] * sy))))
        vals = preview_gray[ry0:ry1, rx0:rx1][unmasked[ry0:ry1, rx0:rx1]]
    else:
        vals = preview_gray[unmasked]
    if vals.size == 0 or int(vals.max()) == int(vals.min()):
        return False
    bg_val = int(np.bincount(vals).argmax())
    return int(np.count_nonzero(np.abs(vals.astype(np.int16) - bg_val) >= 2)) >= min_pixels


def _merge_unique_bboxes(boxes: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for b in boxes:
        if bbox_area(b) > 0.0 and not any(bbox_iou(b, ex) >= 0.85 for ex in out):
            out.append(b)
    return out


def inspect_page(
    *,
    page_number: int,
    width: float,
    height: float,
    rotation: int,
    raw_text: str,
    text_lines: list[dict] | None,
    raw_words: list[dict] | None,
    images: list[dict] | None,
    disp_offset_x: float = 0.0,
    disp_offset_y: float = 0.0,
    preview_render_fn=None,
    extracted_digital: ExtractedDigitalPage | None = None,
    extra_image_bboxes_unrot: list[list[float]] | None = None,
) -> PageInspection:
    warnings: list[str] = []
    full_layer_text = extracted_digital.all_raw_text if extracted_digital is not None else raw_text
    if "\x00" in full_layer_text:
        warnings.append("NULL_CHARACTER")

    if extracted_digital is not None:
        digital_lines = extracted_digital.visible_lines
        if extracted_digital.off_cropbox_word_count:
            warnings.append(f"PDF_TEXT_OUTSIDE_CROPBOX_EXCLUDED words={extracted_digital.off_cropbox_word_count}")
        if extracted_digital.invisible_word_count:
            warnings.append(f"INVISIBLE_PDF_TEXT_IGNORED words={extracted_digital.invisible_word_count}")
            for ibx in extracted_digital.invisible_word_bboxes_unrot:
                warnings.append(f"OCR_UNVERIFIED bbox=[{ibx[0]:.2f},{ibx[1]:.2f},{ibx[2]:.2f},{ibx[3]:.2f}] invisible_pdf_text_excluded")
        for cbx in extracted_digital.clipped_word_bboxes_unrot:
            warnings.append(f"OCR_UNVERIFIED bbox=[{cbx[0]:.2f},{cbx[1]:.2f},{cbx[2]:.2f},{cbx[3]:.2f}] pdf_text_clipped_by_cropbox")
        if extracted_digital.hiding_constructs and digital_lines:
            kinds = ",".join(sorted(extracted_digital.hiding_constructs))
            warnings.append(f"PDF_TEXT_VISIBILITY_UNCONFIRMED:{kinds}")
            for ubx in extracted_digital.unconfirmed_bboxes_unrot[:32]:
                warnings.append(f"OCR_UNVERIFIED bbox=[{ubx[0]:.2f},{ubx[1]:.2f},{ubx[2]:.2f},{ubx[3]:.2f}] pdf_text_visibility_unconfirmed:{kinds}")
    else:
        excluded: dict[str, int] = {}
        clipped_boxes: list[list[float]] = []
        digital_lines = build_digital_lines_and_words(raw_words, text_lines, width, height, rotation=rotation, disp_offset_x=disp_offset_x, disp_offset_y=disp_offset_y, excluded=excluded, clipped_bboxes=clipped_boxes)
        if excluded.get("off_cropbox"):
            warnings.append(f"PDF_TEXT_OUTSIDE_CROPBOX_EXCLUDED words={excluded['off_cropbox']}")
        for cbx in clipped_boxes:
            warnings.append(f"OCR_UNVERIFIED bbox=[{cbx[0]:.2f},{cbx[1]:.2f},{cbx[2]:.2f},{cbx[3]:.2f}] pdf_text_clipped_by_cropbox")

    all_digital_words = [w for ln in digital_lines for w in ln.words]
    page_text = "\n".join(ln.text for ln in digital_lines)
    if full_layer_text.strip() and is_garbled_digital_text(full_layer_text):
        warnings.append("GARBLED_PDF_TEXT_REPLACED_BY_OCR")
        return PageInspection(page_number, width, height, rotation, "OCR", page_text, [], warnings=warnings, reason="garbled_text_layer")

    raw_img_boxes: list[list[float]] = list(extracted_digital.image_bboxes_unrot) if extracted_digital is not None else []
    for img in images or ():
        raw_img_boxes.append(displayed_bbox_to_unrotated([float(img["x0"]) - disp_offset_x, float(img["top"]) - disp_offset_y, float(img["x1"]) - disp_offset_x, float(img["bottom"]) - disp_offset_y], width, height, rotation))
    if extra_image_bboxes_unrot:
        raw_img_boxes.extend(clamp_bbox(b, width, height) for b in extra_image_bboxes_unrot)
    clipped_images = _merge_unique_bboxes(raw_img_boxes)

    visible_len = sum(1 for ch in page_text.replace("\x00", "").strip() if not ch.isspace())
    if visible_len == 0 and clipped_images:
        return PageInspection(page_number, width, height, rotation, "OCR", "", [], clipped_images, warnings, "scanned_image_page")

    mask_words = [] if (extracted_digital is not None and extracted_digital.hiding_constructs) else all_digital_words
    if preview_render_fn is not None and (clipped_images or visible_len < 20):
        preview, preview_err = preview_render_fn()
        if preview is None:
            deg_code = "OCR_RENDER_FAILED_DEGRADED" if preview_err == "render_failed" else "OCR_PAGE_TIMEOUT_DEGRADED"
            if clipped_images:
                warnings.append(deg_code)
                warnings.extend(f"OCR_UNVERIFIED bbox=[{ib[0]:.2f},{ib[1]:.2f},{ib[2]:.2f},{ib[3]:.2f}] uninspected_image_region_{preview_err or 'preview_unavailable'}" for ib in clipped_images)
            elif visible_len == 0:
                warnings.extend([deg_code, "EMPTY_RESULT", f"OCR_UNVERIFIED bbox=[0.00,0.00,{width:.2f},{height:.2f}] {preview_err or 'preview_unavailable'}"])
        else:
            untexted = [ib for ib in clipped_images if _region_has_non_uniform_pixels(preview, mask_words, width, height, roi_pdf_bbox=ib, min_pixels=4)]
            if untexted:
                return PageInspection(page_number, width, height, rotation, "MIXED" if all_digital_words else "OCR", page_text, digital_lines, untexted, warnings, "mixed_digital_and_image_regions")
            if visible_len < 20 and _region_has_non_uniform_pixels(preview, mask_words, width, height, roi_pdf_bbox=None, min_pixels=20):
                return PageInspection(page_number, width, height, rotation, "MIXED" if all_digital_words else "OCR", page_text, digital_lines, [[0.0, 0.0, width, height]] if all_digital_words else [], warnings, "vector_or_unindexed_ink")

    if visible_len == 0:
        if "EMPTY_RESULT" not in warnings:
            warnings.append("EMPTY_RESULT")
        return PageInspection(page_number, width, height, rotation, "BLANK_DIGITAL", "", [], warnings=warnings, reason="blank_digital_page")

    return PageInspection(page_number, width, height, rotation, "PDF_TEXT", page_text, digital_lines, warnings=warnings, reason="clean_digital_page")
