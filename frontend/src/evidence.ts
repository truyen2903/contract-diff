import type { AlignmentRow, CompactNode, NodeRelation, OcrBox, OcrPreview, OcrSpan, SourceSegment, Span } from './types'

export type EvidenceSegmentKind =
  | 'equal'
  | 'insert'
  | 'delete'
  | 'replace'
  | 'anchor'
  | 'label'
  | 'move'
  | 'split_merge'
  | 'format'
  | 'entity'

export interface EvidenceSegment {
  kind: EvidenceSegmentKind
  start: number // Python code-point offset (inclusive)
  end: number   // Python code-point offset (exclusive; start === end for 'anchor')
  text: string
  tooltip?: string
}

export function codePointToUtf16Offsets(value: string): number[] {
  const offsets = [0]
  for (const character of value) {
    offsets.push(offsets[offsets.length - 1] + character.length)
  }
  return offsets
}

export function utf16ToCodePointOffset(offsets: readonly number[], index: number): number | null {
  if (!Number.isInteger(index)) return null
  let start = 0
  let end = offsets.length
  while (start < end) {
    const middle = Math.floor((start + end) / 2)
    if (offsets[middle] < index) start = middle + 1
    else end = middle
  }
  return offsets[start] === index ? start : null
}

export function validNonEmptySpan(span: Span | null | undefined, maxCp: number): span is Span {
  return Boolean(
    span
    && Number.isInteger(span.start)
    && Number.isInteger(span.end)
    && span.start >= 0
    && span.end > span.start
    && span.end <= maxCp,
  )
}

export function intersectSpan(first: Span, second: Span): Span | null {
  const start = Math.max(first.start, second.start)
  const end = Math.min(first.end, second.end)
  return start < end ? { start, end } : null
}

export function ocrSpan([start, end]: OcrSpan): Span {
  return { start, end }
}

export function sliceCodePoints(value: string, offsets: readonly number[], span: Span): string | null {
  return validNonEmptySpan(span, offsets.length - 1) ? value.slice(offsets[span.start], offsets[span.end]) : null
}

export function exactRawSpan(segment: SourceSegment, ownSpan: Span): Span | null {
  const { own_start, own_end, raw_start, raw_end } = segment
  if (!segment.raw_exact || !Number.isSafeInteger(raw_start) || !Number.isSafeInteger(raw_end)
    || raw_start < 0 || raw_end - raw_start !== own_end - own_start
    || ownSpan.start < own_start || ownSpan.end > own_end) return null
  return { start: raw_start + (ownSpan.start - own_start), end: raw_start + (ownSpan.end - own_start) }
}

export function validOcrTransform(preview: OcrPreview, width: number, height: number) {
  const { width_px, height_px, width_pt, height_pt, displayed_pt_to_px } = preview
  if (!Array.isArray(displayed_pt_to_px) || displayed_pt_to_px.length !== 6) return false
  const [x, b, c, y, e, f] = displayed_pt_to_px
  return width > 0 && height > 0 && width === width_px && height === height_px
    && Number.isFinite(width_pt) && Number.isFinite(height_pt) && width_pt > 0 && height_pt > 0
    && Number.isFinite(x) && Number.isFinite(y) && x > 0 && y > 0 && b === 0 && c === 0 && e === 0 && f === 0
    && Math.abs(x * width_pt - width) < 0.01 && Math.abs(y * height_pt - height) < 0.01
    && Math.abs(width / Math.max(width_pt, height_pt) * height_pt
      - height / Math.max(width_pt, height_pt) * width_pt) <= 1
}

export function projectOcrBox(box: OcrBox | null, preview: OcrPreview) {
  if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return null
  const [left, top, right, bottom] = box
  if (left < 0 || top < 0 || right > preview.width_pt || bottom > preview.height_pt || right <= left || bottom <= top) return null
  const [sx, , , sy] = preview.displayed_pt_to_px
  return {
    left: 100 * left * sx / preview.width_px,
    top: 100 * top * sy / preview.height_px,
    width: 100 * (right - left) * sx / preview.width_px,
    height: 100 * (bottom - top) * sy / preview.height_px,
  }
}

function validAnchor(offset: number | null | undefined, maxCp: number): offset is number {
  return typeof offset === 'number' && Number.isInteger(offset) && offset >= 0 && offset <= maxCp
}

interface RawRange {
  kind: Exclude<EvidenceSegmentKind, 'equal' | 'anchor'>
  start: number
  end: number
  priority: number
  tooltip?: string
}

interface RawAnchor {
  offset: number
  tooltip: string
}

const RELATION_TOOLTIPS: Record<NodeRelation['relation_type'], string> = {
  ONE_TO_MANY_SPLIT: 'Tách điều khoản',
  MANY_TO_ONE_MERGE: 'Gộp điều khoản',
  MANY_TO_MANY_RESTRUCTURE: 'Tái cấu trúc điều khoản',
  CROSS_TYPE_MATCH: 'Đối chiếu khác cấp cấu trúc',
  PARAGRAPH_MOVE: 'Di chuyển đoạn văn',
  TABLE_ROW_MOVE: 'Di chuyển hàng bảng',
}

export function rowHasVisibleChange(row: AlignmentRow): boolean {
  return row.category !== 'UNCHANGED' || (row.change_types?.length ?? 0) > 0
}

/**
 * Single-source evidence projector shared by DiffPane.tsx and report.ts (M2 §5).
 * Produces sorted, non-overlapping segments in code-point space with UTF-16-safe text slices,
 * including explicit zero-length opposite-side 'anchor' markers (even at offset 0 or len).
 */
export function buildEvidenceSegments(
  node: CompactNode,
  side: 'old' | 'new',
  row: AlignmentRow,
  relations: NodeRelation[] = [],
  oppositeNode: CompactNode | null = null,
): EvidenceSegment[] {
  const utf16 = codePointToUtf16Offsets(node.own_text)
  const maxCp = utf16.length - 1
  const sliceCp = (s: number, e: number) => node.own_text.slice(utf16[s], utf16[e])
  let oppositeUtf16: number[] | undefined

  const ranges: RawRange[] = []
  const anchors: RawAnchor[] = []

  const changeTypes = row.change_types ?? []
  const isBodyFormatOnly = changeTypes.includes('FORMAT_CHANGED') && !changeTypes.includes('CONTENT_MODIFIED')

  // 1. Explicit label_change span highlight, OR equal-kappa label-format highlight (M2-B2)
  const labelSpan = side === 'old' ? row.label_change?.old_span : row.label_change?.new_span
  if (validNonEmptySpan(labelSpan, maxCp)) {
    const labelTip = row.label_change
      ? `Nhãn: ${row.label_change.old_label ?? '∅'} → ${row.label_change.new_label ?? '∅'}`
      : 'Thay đổi nhãn'
    ranges.push({ kind: 'label', start: labelSpan.start, end: labelSpan.end, priority: 3, tooltip: labelTip })
  } else if (!row.label_change && validNonEmptySpan(node.number_span, maxCp)) {
    const isLabelFormatEdit =
      ((row.category === 'UNCHANGED' || row.category === 'MOVED') && changeTypes.includes('FORMAT_CHANGED'))
      || (oppositeNode !== null && oppositeNode.number_label !== node.number_label)
    if (isLabelFormatEdit) {
      const oldLbl = side === 'old' ? node.number_label : oppositeNode?.number_label
      const newLbl = side === 'new' ? node.number_label : oppositeNode?.number_label
      const tip = oldLbl && newLbl ? `Định dạng nhãn: ${oldLbl} → ${newLbl}` : 'Thay đổi định dạng nhãn'
      ranges.push({ kind: 'format', start: node.number_span.start, end: node.number_span.end, priority: 3, tooltip: tip })
    }
  }

  // 2. Word-level diff spans and zero-length opposite-side anchors
  for (const change of row.word_changes ?? []) {
    const span = side === 'old' ? change.old_span : change.new_span
    if (validNonEmptySpan(span, maxCp)) {
      let kind: RawRange['kind']
      if (isBodyFormatOnly && change.type === 'replace') {
        kind = 'format'
      } else if (side === 'old') {
        kind = change.type === 'delete' ? 'delete' : 'replace'
      } else {
        kind = change.type === 'insert' ? 'insert' : 'replace'
      }
      let end = span.end
      const oppositeSpan = side === 'old' ? change.new_span : change.old_span
      if (change.type === 'replace' && oppositeNode && /[.,!?;…]/u.test(sliceCp(end - 1, end))) {
        oppositeUtf16 ??= codePointToUtf16Offsets(oppositeNode.own_text)
        if (validNonEmptySpan(oppositeSpan, oppositeUtf16.length - 1)) {
          let shared = 0
          const length = Math.min(span.end - span.start, oppositeSpan.end - oppositeSpan.start)
          while (shared < length) {
            const character = sliceCp(end - shared - 1, end - shared)
            const oppositeEnd = oppositeSpan.end - shared
            if (!/[.,!?;…]/u.test(character)
                || character !== oppositeNode.own_text.slice(oppositeUtf16[oppositeEnd - 1], oppositeUtf16[oppositeEnd])) break
            shared++
          }
          if (shared < length) end -= shared
        }
      }
      ranges.push({ kind, start: span.start, end, priority: 2 })
    } else if (side === 'old' && change.type === 'insert' && validAnchor(change.old_anchor, maxCp)) {
      anchors.push({ offset: change.old_anchor, tooltip: 'Vị trí chèn thêm ở phiên bản mới' })
    } else if (side === 'new' && change.type === 'delete' && validAnchor(change.new_anchor, maxCp)) {
      anchors.push({ offset: change.new_anchor, tooltip: 'Vị trí bị xóa so với phiên bản cũ' })
    }
  }

  // 3. Optional relation member spans (PARAGRAPH_MOVE / TABLE_ROW_MOVE / SPLIT / MERGE)
  const rowRelIds = new Set(row.relation_ids ?? [])
  if (rowRelIds.size > 0 && relations.length > 0) {
    for (const rel of relations) {
      if (!rowRelIds.has(rel.relation_id)) continue
      const kind: RawRange['kind'] =
        rel.relation_type === 'PARAGRAPH_MOVE' || rel.relation_type === 'TABLE_ROW_MOVE'
          ? 'move'
          : 'split_merge'
      for (const m of rel.members) {
        if (m.side === side && m.node_id === node.node_id && validNonEmptySpan(m.span, maxCp)) {
          ranges.push({ kind, start: m.span.start, end: m.span.end, priority: 1, tooltip: RELATION_TOOLTIPS[rel.relation_type] ?? rel.relation_type })
        }
      }
    }
  }

  // Deduplicate anchors by offset
  const anchorsByOffset = new Map<number, string>()
  for (const a of anchors) {
    if (!anchorsByOffset.has(a.offset)) anchorsByOffset.set(a.offset, a.tooltip)
  }

  // Exact atomic endpoint sweep: higher-priority marks (label > word_change > move/split_merge)
  // always win on overlapping sub-intervals, and zero-length anchors are never swallowed by wider spans.
  const pointSet = new Set<number>([0, maxCp])
  for (const r of ranges) {
    pointSet.add(r.start)
    pointSet.add(r.end)
  }
  for (const off of anchorsByOffset.keys()) {
    pointSet.add(off)
  }
  const points = [...pointSet].sort((a, b) => a - b)

  const segments: EvidenceSegment[] = []
  const emitAnchor = (offset: number) => {
    const tip = anchorsByOffset.get(offset)
    if (tip !== undefined) {
      segments.push({ kind: 'anchor', start: offset, end: offset, text: '', tooltip: tip })
    }
  }

  emitAnchor(0)
  for (let i = 0; i < points.length - 1; i += 1) {
    const start = points[i]
    const end = points[i + 1]
    if (end > start) {
      let best: RawRange | null = null
      for (const r of ranges) {
        if (r.start <= start && r.end >= end) {
          if (best === null || r.priority > best.priority) {
            best = r
          }
        }
      }
      const kind: EvidenceSegmentKind = best ? best.kind : 'equal'
      const tooltip = best?.tooltip
      const prev = segments[segments.length - 1]
      if (prev && prev.kind === kind && prev.tooltip === tooltip && prev.end === start) {
        prev.end = end
        prev.text += sliceCp(start, end)
      } else {
        segments.push({ kind, start, end, text: sliceCp(start, end), tooltip })
      }
    }
    emitAnchor(end)
  }

  if (segments.length === 0) {
    segments.push({ kind: 'equal', start: 0, end: maxCp, text: node.own_text })
  }
  return segments
}

export function evidenceMarkClass(kind: EvidenceSegmentKind): string {
  switch (kind) {
    case 'delete': return 'diff-mark deleted'
    case 'insert': return 'diff-mark inserted'
    case 'replace': return 'diff-mark modified'
    case 'label': return 'diff-mark label'
    case 'format': return 'diff-mark format'
    case 'move': return 'diff-mark move'
    case 'split_merge': return 'diff-mark split-merge'
    case 'entity': return 'diff-mark entity'
    default: return ''
  }
}

export function renderEvidenceHtml(
  node: CompactNode | null,
  side: 'old' | 'new',
  row: AlignmentRow,
  relations: NodeRelation[] | undefined,
  escapeHtml: (value: string) => string,
  oppositeNode: CompactNode | null = null,
): string {
  if (!node) return escapeHtml('Không có nút tương ứng')
  const segments = buildEvidenceSegments(node, side, row, relations ?? [], oppositeNode)
  return segments.map((seg) => {
    if (seg.kind === 'equal') return escapeHtml(seg.text)
    if (seg.kind === 'anchor') {
      const tip = seg.tooltip ? ` title="${escapeHtml(seg.tooltip)}"` : ''
      return `<span class="diff-anchor"${tip} aria-label="${escapeHtml(seg.tooltip ?? 'Vị trí đối chiếu')}">┆</span>`
    }
    const cls = evidenceMarkClass(seg.kind)
    const tip = seg.tooltip ? ` title="${escapeHtml(seg.tooltip)}"` : ''
    return `<mark class="${cls}"${tip}>${escapeHtml(seg.text)}</mark>`
  }).join('')
}
