import { diffTextParts } from './textTokenDiff'
import { codePointToUtf16Offsets } from './evidence'
import { nodeFor } from './report'
import {
  incomingTableMovesForRow,
  indexNodesById,
  movedTextItemsForRow,
  nodeTypeLabel,
  reasonLabel,
  resolveTableNewNode,
  type CrossReferenceItem,
} from './semanticStage'
import { buildTableViews, type TableView } from './tableDiff'
import type {
  AlignmentRow,
  CompactNode,
  MovedTextLink,
  NodeRelation,
  Span,
  StructuredResult,
  TableDiffResult,
  TableGrid,
  WordChange,
} from './types'

export type DiffViewMode = 'side-by-side' | 'inline' | 'full-document' | 'overlay' | 'layout'

export type InlineSegmentKind =
  | 'equal'
  | 'insert'
  | 'delete'
  | 'replace'
  | 'label'
  | 'format'

export type InlineRelationMark = 'move' | 'split_merge'

export interface InlineDiffSegment {
  kind: InlineSegmentKind
  text?: string
  oldText?: string
  newText?: string
  moved?: boolean
  relationMark?: InlineRelationMark
  tooltip?: string
  tableSlot?: number
}

export interface InlineTablePlacement {
  oldSpan: Span | null
  newSpan: Span | null
}

export type InlineTextDiffResult =
  | {
      status: 'ready'
      empty: boolean
      segments: InlineDiffSegment[]
      clauseMoved: boolean
    }
  | {
      status: 'unavailable'
      reason: string
    }

export interface InlineTableEntry {
  tableIndex: number
  status: 'ready' | 'unavailable'
  reason?: string
  table: TableDiffResult
  view: TableView
}

export interface InlineClauseDiff {
  heading: string
  pagesLabel: string
  footerNotes: string[]
  movedTextLinks: CrossReferenceItem[]
  incomingTableMoves: CrossReferenceItem[]
  textDiff: InlineTextDiffResult
  tables: InlineTableEntry[]
}

const RELATION_TOOLTIPS: Record<NodeRelation['relation_type'], string> = {
  ONE_TO_MANY_SPLIT: 'Tách điều khoản',
  MANY_TO_ONE_MERGE: 'Gộp điều khoản',
  MANY_TO_MANY_RESTRUCTURE: 'Tái cấu trúc điều khoản',
  CROSS_TYPE_MATCH: 'Đối chiếu khác cấp cấu trúc',
  PARAGRAPH_MOVE: 'Di chuyển đoạn văn',
  TABLE_ROW_MOVE: 'Di chuyển hàng bảng',
}

export const INLINE_UNAVAILABLE_MESSAGE =
  'Không thể dựng chế độ gộp cho mục này do dữ liệu vị trí đối chiếu thiếu hoặc không nhất quán. Vui lòng chuyển sang chế độ Song song để xem đầy đủ hai phiên bản.'

function validNonEmptySpan(span: Span | null | undefined, maxCp: number): span is Span {
  return Boolean(
    span
    && typeof span === 'object'
    && Number.isInteger(span.start)
    && Number.isInteger(span.end)
    && span.start >= 0
    && span.end > span.start
    && span.end <= maxCp,
  )
}

function validSpanAllowEmpty(span: Span | null | undefined, maxCp: number): span is Span {
  return Boolean(
    span
    && typeof span === 'object'
    && Number.isInteger(span.start)
    && Number.isInteger(span.end)
    && span.start >= 0
    && span.end >= span.start
    && span.end <= maxCp,
  )
}

function validAnchor(offset: number | null | undefined, maxCp: number): offset is number {
  return typeof offset === 'number' && Number.isInteger(offset) && offset >= 0 && offset <= maxCp
}

function normalizeWs(value: string): string {
  return value.trim().replace(/\s+/gu, ' ')
}

const isSpace = (ch: string) => /^\s$/u.test(ch)

// PDF text re-wraps between versions, so one side can hold a line break where
// the other holds a space. Treat the whitespace kind as equal but keep the
// count: a separator the server did not report still makes the texts differ.
function sameUnchangedText(oldText: string, newText: string): boolean {
  return oldText === newText || oldText.replace(/\s/gu, ' ') === newText.replace(/\s/gu, ' ')
}

/**
 * The server's word diff spans tokens only, so a one-sided insert or delete
 * leaves both of its separating spaces in the text around it. When the span
 * sits between two whitespace characters (or at the start or end of the text),
 * move one adjacent separator into the span so the unchanged text matches
 * exactly again. Whitespace edits that the server did not report still fail
 * the exact checks in projectOps.
 */
function absorbOneSidedSeparators(
  ops: EditOp[],
  sliceOld: (start: number, end: number) => string,
  oldMaxCp: number,
  sliceNew: (start: number, end: number) => string,
  newMaxCp: number,
): void {
  const taken = (side: 'old' | 'new', pos: number, self: EditOp) => ops.some((other) => {
    if (other === self) return false
    const start = side === 'old' ? other.oldStart : other.newStart
    const end = side === 'old' ? other.oldEnd : other.newEnd
    return start !== null && end !== null && start <= pos && pos < end
  })
  const widen = (op: EditOp, side: 'old' | 'new') => {
    const slice = side === 'old' ? sliceOld : sliceNew
    const maxCp = side === 'old' ? oldMaxCp : newMaxCp
    const start = (side === 'old' ? op.oldStart : op.newStart) as number
    const end = (side === 'old' ? op.oldEnd : op.newEnd) as number
    const before = start > 0 ? slice(start - 1, start) : null
    const after = end < maxCp ? slice(end, end + 1) : null
    let next: [number, number] | null = null
    if (after !== null && isSpace(after) && (before === null || isSpace(before)) && !taken(side, end, op)) {
      next = [start, end + 1]
    } else if (after === null && before !== null && isSpace(before) && !taken(side, start - 1, op)) {
      next = [start - 1, end]
    }
    if (!next) return
    if (side === 'old') { op.oldStart = next[0]; op.oldEnd = next[1] } else { op.newStart = next[0]; op.newEnd = next[1] }
  }
  for (const op of ops) {
    if (op.kind === 'insert' && op.oldStart === null && op.newStart !== null) widen(op, 'new')
    else if (op.kind === 'delete' && op.newStart === null && op.oldStart !== null) widen(op, 'old')
  }
}

function countCodePoints(value: string): number {
  let count = 0
  for (const _ch of value) {
    void _ch
    count += 1
  }
  return count
}

function spansOverlap(a: Span, b: Span): boolean {
  return a.start < b.end && b.start < a.end
}

interface RelationSpanRange {
  start: number
  end: number
  mark: InlineRelationMark
  tooltip: string
}

const MOVED_TEXT_TOOLTIP = 'Nội dung chuyển sang vị trí khác trong tài liệu'

function hasExactMovedTextSpans(
  link: MovedTextLink,
): link is MovedTextLink & { from_start: number; from_end: number; to_start: number; to_end: number } {
  return (
    typeof link.from_start === 'number'
    && Number.isInteger(link.from_start)
    && typeof link.from_end === 'number'
    && Number.isInteger(link.from_end)
    && typeof link.to_start === 'number'
    && Number.isInteger(link.to_start)
    && typeof link.to_end === 'number'
    && Number.isInteger(link.to_end)
    && link.from_start >= 0
    && link.from_end > link.from_start
    && link.to_start >= 0
    && link.to_end > link.to_start
  )
}

function collectRelationRanges(
  node: CompactNode,
  side: 'old' | 'new',
  maxCp: number,
  row: AlignmentRow,
  relations: NodeRelation[],
): RelationSpanRange[] {
  const ranges: RelationSpanRange[] = []
  const relIds = new Set(row.relation_ids ?? [])
  if (relIds.size > 0 && relations.length > 0) {
    for (const rel of relations) {
      if (!relIds.has(rel.relation_id)) continue
      const mark: InlineRelationMark =
        rel.relation_type === 'PARAGRAPH_MOVE' || rel.relation_type === 'TABLE_ROW_MOVE'
          ? 'move'
          : 'split_merge'
      const tooltip = RELATION_TOOLTIPS[rel.relation_type] ?? rel.relation_type
      for (const member of rel.members) {
        if (member.side === side && member.node_id === node.node_id && validNonEmptySpan(member.span, maxCp)) {
          ranges.push({ start: member.span.start, end: member.span.end, mark, tooltip })
        }
      }
    }
  }
  for (const link of row.moved_text ?? []) {
    if (!hasExactMovedTextSpans(link)) continue
    if (side === 'old' && link.from_node_id === node.node_id && link.from_end <= maxCp) {
      if (!ranges.some((r) => r.mark === 'move' && r.start <= link.from_start && r.end >= link.from_end)) {
        ranges.push({ start: link.from_start, end: link.from_end, mark: 'move', tooltip: MOVED_TEXT_TOOLTIP })
      }
    } else if (side === 'new' && link.to_node_id === node.node_id && link.to_end <= maxCp) {
      if (!ranges.some((r) => r.mark === 'move' && r.start <= link.to_start && r.end >= link.to_end)) {
        ranges.push({ start: link.to_start, end: link.to_end, mark: 'move', tooltip: MOVED_TEXT_TOOLTIP })
      }
    }
  }
  return ranges
}

function splitEqualByRelations(
  start: number,
  end: number,
  sliceFn: (s: number, e: number) => string,
  relRanges: RelationSpanRange[],
  kind: 'equal' | 'insert' | 'delete',
  clauseMoved: boolean,
): InlineDiffSegment[] {
  if (end <= start) return []
  const overlapping = relRanges.filter((r) => r.start < end && r.end > start)
  if (overlapping.length === 0) {
    const slice = sliceFn(start, end)
    if (kind === 'equal') {
      return [{
        kind: 'equal',
        text: slice,
        ...(clauseMoved ? { moved: true, relationMark: 'move' as const } : {}),
      }]
    }
    if (kind === 'insert') {
      return [{ kind: 'insert', newText: slice, ...(clauseMoved ? { moved: true } : {}) }]
    }
    return [{ kind: 'delete', oldText: slice, ...(clauseMoved ? { moved: true } : {}) }]
  }

  const pointSet = new Set<number>([start, end])
  for (const r of overlapping) {
    pointSet.add(Math.max(start, r.start))
    pointSet.add(Math.min(end, r.end))
  }
  const points = [...pointSet].sort((a, b) => a - b)
  const out: InlineDiffSegment[] = []
  for (let i = 0; i < points.length - 1; i += 1) {
    const s = points[i]
    const e = points[i + 1]
    if (e <= s) continue
    const hit = overlapping.find((r) => r.start <= s && r.end >= e)
    const slice = sliceFn(s, e)
    const isMoved = clauseMoved || hit?.mark === 'move'
    if (kind === 'equal') {
      const seg: InlineDiffSegment = {
        kind: 'equal',
        text: slice,
        ...(isMoved ? { moved: true } : {}),
        ...(hit ? { relationMark: hit.mark, tooltip: hit.tooltip } : clauseMoved ? { relationMark: 'move' } : {}),
      }
      const prev = out[out.length - 1]
      if (prev && prev.kind === 'equal' && prev.moved === seg.moved && prev.relationMark === seg.relationMark && prev.tooltip === seg.tooltip) {
        prev.text = (prev.text ?? '') + slice
      } else {
        out.push(seg)
      }
    } else if (kind === 'insert') {
      out.push({
        kind: 'insert',
        newText: slice,
        ...(isMoved ? { moved: true } : {}),
        ...(hit ? { relationMark: hit.mark, tooltip: hit.tooltip } : {}),
      })
    } else {
      out.push({
        kind: 'delete',
        oldText: slice,
        ...(isMoved ? { moved: true } : {}),
        ...(hit ? { relationMark: hit.mark, tooltip: hit.tooltip } : {}),
      })
    }
  }
  return out
}

function splitChangedSpanByExactMoveRanges(
  start: number,
  end: number,
  sliceFn: (s: number, e: number) => string,
  relRanges: RelationSpanRange[],
  kind: 'insert' | 'delete',
  baseTooltip?: string,
): InlineDiffSegment[] {
  if (end <= start) return []
  const moveRanges = relRanges.filter((r) => r.mark === 'move' && r.start < end && r.end > start)
  const splitMergeHit = relRanges.find((r) => r.mark === 'split_merge' && r.start < end && r.end > start)
  const fallbackTooltip = baseTooltip ?? splitMergeHit?.tooltip

  if (moveRanges.length === 0) {
    const slice = sliceFn(start, end)
    return [
      kind === 'insert'
        ? {
            kind: 'insert',
            newText: slice,
            ...(splitMergeHit ? { relationMark: 'split_merge' as const } : {}),
            ...(fallbackTooltip ? { tooltip: fallbackTooltip } : {}),
          }
        : {
            kind: 'delete',
            oldText: slice,
            ...(splitMergeHit ? { relationMark: 'split_merge' as const } : {}),
            ...(fallbackTooltip ? { tooltip: fallbackTooltip } : {}),
          },
    ]
  }

  const pointSet = new Set<number>([start, end])
  for (const r of moveRanges) {
    pointSet.add(Math.max(start, r.start))
    pointSet.add(Math.min(end, r.end))
  }
  const points = [...pointSet].sort((a, b) => a - b)

  interface Piece {
    text: string
    hit: RelationSpanRange | null
  }
  const pieces: Piece[] = []
  for (let i = 0; i < points.length - 1; i += 1) {
    const s = points[i]
    const e = points[i + 1]
    if (e <= s) continue
    const hit = moveRanges.find((r) => r.start <= s && r.end >= e) ?? null
    const text = sliceFn(s, e)
    const prev = pieces[pieces.length - 1]
    if (prev && Boolean(prev.hit) === Boolean(hit) && prev.hit?.tooltip === hit?.tooltip) {
      prev.text += text
    } else {
      pieces.push({ text, hit })
    }
  }

  return pieces.map((piece) => {
    if (piece.hit) {
      return kind === 'insert'
        ? {
            kind: 'insert' as const,
            newText: piece.text,
            moved: true,
            relationMark: 'move' as const,
            tooltip: piece.hit.tooltip,
          }
        : {
            kind: 'delete' as const,
            oldText: piece.text,
            moved: true,
            relationMark: 'move' as const,
            tooltip: piece.hit.tooltip,
          }
    }
    return kind === 'insert'
      ? {
          kind: 'insert' as const,
          newText: piece.text,
          ...(splitMergeHit ? { relationMark: 'split_merge' as const } : {}),
          ...(fallbackTooltip ? { tooltip: fallbackTooltip } : {}),
        }
      : {
          kind: 'delete' as const,
          oldText: piece.text,
          ...(splitMergeHit ? { relationMark: 'split_merge' as const } : {}),
          ...(fallbackTooltip ? { tooltip: fallbackTooltip } : {}),
        }
  })
}

interface EditOp {
  kind: 'insert' | 'delete' | 'replace' | 'label' | 'format'
  oldStart: number | null
  oldEnd: number | null
  newStart: number | null
  newEnd: number | null
  oldAnchor: number | null
  newAnchor: number | null
  tooltip?: string
  tableSlot?: number
}

function wordChangeToEditOp(
  wc: WordChange | null | undefined,
  oldMaxCp: number,
  newMaxCp: number,
  isBodyFormatOnly: boolean,
): EditOp | null {
  if (!wc || (wc.type !== 'insert' && wc.type !== 'delete' && wc.type !== 'replace')) {
    return null
  }
  if (wc.type === 'insert') {
    if (wc.old_span !== null && wc.old_span !== undefined) return null
    if (!validNonEmptySpan(wc.new_span, newMaxCp)) return null
    if (wc.old_anchor != null && !validAnchor(wc.old_anchor, oldMaxCp)) return null
    if (wc.new_anchor != null && !validAnchor(wc.new_anchor, newMaxCp)) return null
    return {
      kind: 'insert',
      oldStart: null,
      oldEnd: null,
      newStart: wc.new_span.start,
      newEnd: wc.new_span.end,
      oldAnchor: wc.old_anchor ?? null,
      newAnchor: null,
    }
  }
  if (wc.type === 'delete') {
    if (wc.new_span !== null && wc.new_span !== undefined) return null
    if (!validNonEmptySpan(wc.old_span, oldMaxCp)) return null
    if (wc.new_anchor != null && !validAnchor(wc.new_anchor, newMaxCp)) return null
    if (wc.old_anchor != null && !validAnchor(wc.old_anchor, oldMaxCp)) return null
    return {
      kind: 'delete',
      oldStart: wc.old_span.start,
      oldEnd: wc.old_span.end,
      newStart: null,
      newEnd: null,
      oldAnchor: null,
      newAnchor: wc.new_anchor ?? null,
    }
  }
  if (!validNonEmptySpan(wc.old_span, oldMaxCp) || !validNonEmptySpan(wc.new_span, newMaxCp)) {
    return null
  }
  return {
    kind: isBodyFormatOnly ? 'format' : 'replace',
    oldStart: wc.old_span.start,
    oldEnd: wc.old_span.end,
    newStart: wc.new_span.start,
    newEnd: wc.new_span.end,
    oldAnchor: null,
    newAnchor: null,
  }
}

function editOpsOverlap(a: EditOp, b: EditOp): boolean {
  if (a.oldStart !== null && a.oldEnd !== null && b.oldStart !== null && b.oldEnd !== null) {
    if (spansOverlap({ start: a.oldStart, end: a.oldEnd }, { start: b.oldStart, end: b.oldEnd })) {
      return true
    }
  }
  if (a.newStart !== null && a.newEnd !== null && b.newStart !== null && b.newEnd !== null) {
    if (spansOverlap({ start: a.newStart, end: a.newEnd }, { start: b.newStart, end: b.newEnd })) {
      return true
    }
  }
  return false
}

function mergeOpsInOrder(baseOps: EditOp[], extraOps: EditOp[]): EditOp[] {
  const combined = [...baseOps]
  for (const op of extraOps) {
    if (!combined.some((existing) => editOpsOverlap(existing, op))) {
      combined.push(op)
    }
  }
  return combined.sort((a, b) => {
    const aOld = a.oldStart ?? a.oldAnchor
    const bOld = b.oldStart ?? b.oldAnchor
    if (aOld !== null && bOld !== null && aOld !== bOld) return aOld - bOld
    const aNew = a.newStart ?? a.newAnchor
    const bNew = b.newStart ?? b.newAnchor
    if (aNew !== null && bNew !== null && aNew !== bNew) return aNew - bNew
    return 0
  })
}

const isPlainChange = (seg: InlineDiffSegment) =>
  (seg.kind === 'insert' || seg.kind === 'delete' || seg.kind === 'replace')
  && seg.tableSlot === undefined && !seg.moved && !seg.relationMark && !seg.tooltip

const isPlainEqual = (seg: InlineDiffSegment) =>
  seg.kind === 'equal' && seg.tableSlot === undefined && !seg.moved && !seg.relationMark && !seg.tooltip

/** A rewritten paragraph shares short words ("và", "trên", "32") with its old
 * form, and marking every one of them as unchanged turns the paragraph into
 * alternating crossed-out and added words. Like diff-match-patch's semantic
 * cleanup: fold an unchanged piece into the edits around it when it is at most
 * half as long as the edits on both of its sides, then show each run of edits as
 * one deleted block followed by one added block. Text is never dropped: the
 * old side still reads as the old text and the new side as the new text. */
export function mergeChoppyEdits(segments: InlineDiffSegment[]): InlineDiffSegment[] {
  type Edits = { old: string; new: string; source: InlineDiffSegment[]; folded: boolean }
  type Run = Edits | { equal: InlineDiffSegment } | { fixed: InlineDiffSegment }
  const runs: Run[] = []
  for (const seg of segments) {
    if (isPlainChange(seg)) {
      const last = runs.at(-1)
      const target: Edits = last && 'old' in last ? last : { old: '', new: '', source: [], folded: false }
      if (target !== last) runs.push(target)
      target.source.push(seg)
      target.old += seg.kind === 'insert' ? '' : (seg.oldText ?? '')
      target.new += seg.kind === 'delete' ? '' : (seg.newText ?? '')
    } else if (isPlainEqual(seg)) {
      runs.push({ equal: seg })
    } else {
      runs.push({ fixed: seg })
    }
  }

  const size = (text: string) => [...text].length
  let changed = true
  while (changed) {
    changed = false
    for (let i = 1; i + 1 < runs.length; i += 1) {
      const before = runs[i - 1]
      const middle = runs[i]
      const after = runs[i + 1]
      if (!('equal' in middle) || !('old' in before) || !('old' in after)) continue
      const text = middle.equal.text ?? ''
      // At most half as long as the edits on each side (spaces at its ends
      // not counted), so a phrase kept between two small edits still reads
      // as unchanged.
      const length = size(text.trim()) * 2
      if (length > Math.max(size(before.old), size(before.new))) continue
      if (length > Math.max(size(after.old), size(after.new))) continue
      runs.splice(i - 1, 3, {
        old: before.old + text + after.old,
        new: before.new + text + after.new,
        source: [],
        folded: true,
      })
      changed = true
      i -= 1
    }
  }

  const merged: InlineDiffSegment[] = []
  for (const run of runs) {
    if ('equal' in run) merged.push(run.equal)
    else if ('fixed' in run) merged.push(run.fixed)
    else if (!run.folded) merged.push(...run.source)
    else if (run.old && run.new) merged.push({ kind: 'replace', oldText: run.old, newText: run.new })
    else if (run.old) merged.push({ kind: 'delete', oldText: run.old })
    else if (run.new) merged.push({ kind: 'insert', newText: run.new })
  }
  return merged
}

export function buildInlineTextDiff(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  relations: NodeRelation[] = [],
  tablePlacements: InlineTablePlacement[] = [],
): InlineTextDiffResult {
  const result = buildInlineTextDiffExact(row, oldNode, newNode, relations, tablePlacements)
  return result.status === 'ready' ? { ...result, segments: mergeChoppyEdits(result.segments) } : result
}

function buildInlineTextDiffExact(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  relations: NodeRelation[] = [],
  tablePlacements: InlineTablePlacement[] = [],
): InlineTextDiffResult {
  if (row.old_node_id === null && row.new_node_id === null) {
    return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
  }
  if (row.old_node_id !== null && !oldNode) {
    return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
  }
  if (row.new_node_id !== null && !newNode) {
    return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
  }

  const changeTypes = row.change_types ?? []
  const clauseMoved =
    row.category === 'MOVED'
    || row.category === 'MOVED_AND_MODIFIED'
    || changeTypes.includes('MOVED')

  const projectOneSide = (
    side: 'old' | 'new', maxCp: number, slice: (start: number, end: number) => string,
    ranges: RelationSpanRange[], moved: boolean,
  ): InlineTextDiffResult => {
    const kind = side === 'old' ? 'delete' : 'insert'
    const spans = tablePlacements.map((placement, tableSlot) => ({
      span: side === 'old' ? placement.oldSpan : placement.newSpan,
      tableSlot,
    })).sort((a, b) => (a.span?.start ?? -1) - (b.span?.start ?? -1))
    const segments: InlineDiffSegment[] = []
    let cursor = 0
    for (const { span, tableSlot } of spans) {
      if (!validNonEmptySpan(span, maxCp) || span.start < cursor) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
      segments.push(...splitChangedSpanByExactMoveRanges(cursor, span.start, slice, ranges, kind), { kind, tableSlot })
      cursor = span.end
    }
    segments.push(...splitChangedSpanByExactMoveRanges(cursor, maxCp, slice, ranges, kind))
    return { status: 'ready', empty: false, segments, clauseMoved: moved }
  }

  // One-sided ADDED: always render complete new own_text
  if (oldNode === null && newNode !== null) {
    const newUtf16 = codePointToUtf16Offsets(newNode.own_text)
    const newMaxCp = newUtf16.length - 1
    const sliceNew = (s: number, e: number) => newNode.own_text.slice(newUtf16[s], newUtf16[e])

    for (const wc of row.word_changes ?? []) {
      if (!wc || wc.type !== 'insert' || wc.old_span !== null || !validNonEmptySpan(wc.new_span, newMaxCp)) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
      if (wc.old_anchor != null && wc.old_anchor !== 0) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
    }
    if (row.label_change) {
      if (row.label_change.old_span != null) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
      if (row.label_change.new_span != null && !validNonEmptySpan(row.label_change.new_span, newMaxCp)) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
    }

    const relRanges = collectRelationRanges(newNode, 'new', newMaxCp, row, relations)
    return projectOneSide('new', newMaxCp, sliceNew, relRanges, clauseMoved)
  }

  // One-sided DELETED: always render complete old own_text
  if (newNode === null && oldNode !== null) {
    const oldUtf16 = codePointToUtf16Offsets(oldNode.own_text)
    const oldMaxCp = oldUtf16.length - 1
    const sliceOld = (s: number, e: number) => oldNode.own_text.slice(oldUtf16[s], oldUtf16[e])

    for (const wc of row.word_changes ?? []) {
      if (!wc || wc.type !== 'delete' || wc.new_span !== null || !validNonEmptySpan(wc.old_span, oldMaxCp)) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
      if (wc.new_anchor != null && wc.new_anchor !== 0) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
    }
    if (row.label_change) {
      if (row.label_change.new_span != null) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
      if (row.label_change.old_span != null && !validNonEmptySpan(row.label_change.old_span, oldMaxCp)) {
        return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      }
    }

    const relRanges = collectRelationRanges(oldNode, 'old', oldMaxCp, row, relations)
    return projectOneSide('old', oldMaxCp, sliceOld, relRanges, clauseMoved)
  }

  // Two-sided: always render complete old and new own_text with server marks
  if (!oldNode || !newNode) {
    return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
  }

  const oldText = oldNode.own_text
  const newText = newNode.own_text
  const oldUtf16 = codePointToUtf16Offsets(oldText)
  const newUtf16 = codePointToUtf16Offsets(newText)
  const oldMaxCp = oldUtf16.length - 1
  const newMaxCp = newUtf16.length - 1
  const sliceOld = (s: number, e: number) => oldText.slice(oldUtf16[s], oldUtf16[e])
  const sliceNew = (s: number, e: number) => newText.slice(newUtf16[s], newUtf16[e])

  const isBodyFormatOnly = changeTypes.includes('FORMAT_CHANGED') && !changeTypes.includes('CONTENT_MODIFIED')
  const rawChanges = row.word_changes ?? []
  const wordOps: EditOp[] = []

  for (const wc of rawChanges) {
    const op = wordChangeToEditOp(wc, oldMaxCp, newMaxCp, isBodyFormatOnly)
    if (!op) {
      return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
    }
    wordOps.push(op)
  }
  absorbOneSidedSeparators(wordOps, sliceOld, oldMaxCp, sliceNew, newMaxCp)

  // Validate label_change spans
  let extraLabelOp: EditOp | null = null
  if (row.label_change) {
    const { old_span: lOld, new_span: lNew } = row.label_change
    if (lOld != null && !validNonEmptySpan(lOld, oldMaxCp)) {
      return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
    }
    if (lNew != null && !validNonEmptySpan(lNew, newMaxCp)) {
      return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
    }
    const labelTip = `Nhãn: ${row.label_change.old_label ?? '∅'} → ${row.label_change.new_label ?? '∅'}`
    if (lOld && lNew) {
      const overlapsExisting = wordOps.some(
        (op) =>
          (op.oldStart !== null && op.oldEnd !== null && spansOverlap(lOld, { start: op.oldStart, end: op.oldEnd }))
          || (op.newStart !== null && op.newEnd !== null && spansOverlap(lNew, { start: op.newStart, end: op.newEnd })),
      )
      if (!overlapsExisting) {
        extraLabelOp = {
          kind: 'label',
          oldStart: lOld.start,
          oldEnd: lOld.end,
          newStart: lNew.start,
          newEnd: lNew.end,
          oldAnchor: null,
          newAnchor: null,
          tooltip: labelTip,
        }
      }
    } else if (lNew && !lOld) {
      const overlapsExisting = wordOps.some(
        (op) => op.newStart !== null && op.newEnd !== null && spansOverlap(lNew, { start: op.newStart, end: op.newEnd }),
      )
      if (!overlapsExisting) {
        extraLabelOp = {
          kind: 'label',
          oldStart: null,
          oldEnd: null,
          newStart: lNew.start,
          newEnd: lNew.end,
          oldAnchor: lNew.start === 0 ? 0 : null,
          newAnchor: null,
          tooltip: labelTip,
        }
      }
    } else if (lOld && !lNew) {
      const overlapsExisting = wordOps.some(
        (op) => op.oldStart !== null && op.oldEnd !== null && spansOverlap(lOld, { start: op.oldStart, end: op.oldEnd }),
      )
      if (!overlapsExisting) {
        extraLabelOp = {
          kind: 'label',
          oldStart: lOld.start,
          oldEnd: lOld.end,
          newStart: null,
          newEnd: null,
          oldAnchor: null,
          newAnchor: lOld.start === 0 ? 0 : null,
          tooltip: labelTip,
        }
      }
    }
  } else if (validNonEmptySpan(oldNode.number_span, oldMaxCp) && validNonEmptySpan(newNode.number_span, newMaxCp)) {
    const isLabelFormatEdit =
      ((row.category === 'UNCHANGED' || row.category === 'MOVED') && changeTypes.includes('FORMAT_CHANGED'))
      || oldNode.number_label !== newNode.number_label
    if (isLabelFormatEdit) {
      const nOld = oldNode.number_span
      const nNew = newNode.number_span
      const overlapsExisting = wordOps.some(
        (op) =>
          (op.oldStart !== null && op.oldEnd !== null && spansOverlap(nOld, { start: op.oldStart, end: op.oldEnd }))
          || (op.newStart !== null && op.newEnd !== null && spansOverlap(nNew, { start: op.newStart, end: op.newEnd })),
      )
      if (!overlapsExisting) {
        const tip = oldNode.number_label && newNode.number_label
          ? `Định dạng nhãn: ${oldNode.number_label} → ${newNode.number_label}`
          : 'Thay đổi định dạng nhãn'
        extraLabelOp = {
          kind: 'format',
          oldStart: nOld.start,
          oldEnd: nOld.end,
          newStart: nNew.start,
          newEnd: nNew.end,
          oldAnchor: null,
          newAnchor: null,
          tooltip: tip,
        }
      }
    }
  }

  // Slot extraLabelOp into wordOps in document order while keeping wordOps in response order
  const ops: EditOp[] = [...wordOps]
  if (extraLabelOp) {
    let insertIdx = ops.length
    for (let i = 0; i < ops.length; i += 1) {
      const curr = ops[i]
      if (extraLabelOp.newEnd !== null && curr.newStart !== null && extraLabelOp.newEnd <= curr.newStart) {
        insertIdx = i
        break
      }
      if (extraLabelOp.oldEnd !== null && curr.oldStart !== null && extraLabelOp.oldEnd <= curr.oldStart) {
        insertIdx = i
        break
      }
    }
    ops.splice(insertIdx, 0, extraLabelOp)
  }

  const newRelRanges = collectRelationRanges(newNode, 'new', newMaxCp, row, relations)
  const oldRelRanges = collectRelationRanges(oldNode, 'old', oldMaxCp, row, relations)

  interface ResolvedOp extends EditOp {
    resolvedNewStart: number
    resolvedNewEnd: number
  }

  const projectOps = (candidateOps: EditOp[]): InlineDiffSegment[] | null => {
    if (candidateOps.length === 0) {
      if (oldText === newText) {
        return splitEqualByRelations(0, newMaxCp, sliceNew, newRelRanges, 'equal', clauseMoved)
      }
      if (isBodyFormatOnly && normalizeWs(oldText) === normalizeWs(newText)) {
        return [{ kind: 'format', oldText, newText, ...(clauseMoved ? { moved: true } : {}) }]
      }
      return null
    }

    let lastOldEnd = 0
    let lastNewEnd = 0
    for (const op of candidateOps) {
      if (op.oldStart !== null && op.oldEnd !== null) {
        if (op.oldStart < lastOldEnd) return null
        lastOldEnd = op.oldEnd
      }
      if (op.newStart !== null && op.newEnd !== null) {
        if (op.newStart < lastNewEnd) return null
        lastNewEnd = op.newEnd
      }
    }

    const resolvedOps: ResolvedOp[] = []
    const twoSidedIndices: number[] = []
    for (let i = 0; i < candidateOps.length; i += 1) {
      if (candidateOps[i].oldStart !== null && candidateOps[i].newStart !== null) {
        twoSidedIndices.push(i)
      }
    }

    const boundaries = [-1, ...twoSidedIndices, candidateOps.length]
    for (let b = 0; b < boundaries.length - 1; b += 1) {
      const startIdx = boundaries[b]
      const endIdx = boundaries[b + 1]
      const segOldStart = startIdx === -1 ? 0 : (candidateOps[startIdx].oldEnd as number)
      const segNewStart = startIdx === -1 ? 0 : (candidateOps[startIdx].newEnd as number)
      const segOldEnd = endIdx === candidateOps.length ? oldMaxCp : (candidateOps[endIdx].oldStart as number)
      const segNewEnd = endIdx === candidateOps.length ? newMaxCp : (candidateOps[endIdx].newStart as number)

      if (segOldStart > segOldEnd || segNewStart > segNewEnd) {
        return null
      }

      const subOps = candidateOps.slice(startIdx + 1, endIdx)
      const subDeletes = subOps.filter((o) => o.oldStart !== null && o.oldEnd !== null)
      const subInserts = subOps.filter((o) => o.newStart !== null && o.newEnd !== null)

      for (const d of subDeletes) {
        if ((d.oldStart as number) < segOldStart || (d.oldEnd as number) > segOldEnd) return null
        if (d.newAnchor !== null) {
          if (d.newAnchor < segNewStart || d.newAnchor > segNewEnd) return null
          if (subInserts.some((ins) => (ins.newStart as number) < d.newAnchor! && d.newAnchor! < (ins.newEnd as number))) {
            return null
          }
        }
      }
      for (const ins of subInserts) {
        if ((ins.newStart as number) < segNewStart || (ins.newEnd as number) > segNewEnd) return null
        if (ins.oldAnchor !== null) {
          if (ins.oldAnchor < segOldStart || ins.oldAnchor > segOldEnd) return null
          if (subDeletes.some((d) => (d.oldStart as number) < ins.oldAnchor! && ins.oldAnchor! < (d.oldEnd as number))) {
            return null
          }
        }
      }

      const oldUnchangedBefore = (oldPos: number): string => {
        let out = ''
        let cur = segOldStart
        for (const d of subDeletes) {
          const ds = d.oldStart as number
          const de = d.oldEnd as number
          if (ds >= oldPos) break
          if (ds > cur) out += sliceOld(cur, Math.min(ds, oldPos))
          cur = Math.max(cur, de)
        }
        if (oldPos > cur) out += sliceOld(cur, oldPos)
        return out
      }

      const newUnchangedBefore = (newPos: number): string => {
        let out = ''
        let cur = segNewStart
        for (const ins of subInserts) {
          const ns = ins.newStart as number
          const ne = ins.newEnd as number
          if (ns >= newPos) break
          if (ns > cur) out += sliceNew(cur, Math.min(ns, newPos))
          cur = Math.max(cur, ne)
        }
        if (newPos > cur) out += sliceNew(cur, newPos)
        return out
      }

      const newPosForUnchangedCount = (targetUnchangedCp: number): number[] => {
        let remaining = targetUnchangedCp
        let current = segNewStart
        for (const ins of subInserts) {
          const start = ins.newStart as number
          const end = ins.newEnd as number
          const gap = start - current
          if (remaining < gap) return [current + remaining]
          // Either edge of adjacent inserts can be the same unchanged offset.
          if (remaining === gap) {
            const edges = [start, end]
            let next = end
            for (const neighbor of subInserts) {
              if (neighbor.newStart !== next) continue
              next = neighbor.newEnd as number
              edges.push(next)
            }
            return edges
          }
          remaining -= gap
          current = end
        }
        return current + remaining <= segNewEnd ? [current + remaining] : []
      }

      if (!sameUnchangedText(oldUnchangedBefore(segOldEnd), newUnchangedBefore(segNewEnd))) {
        return null
      }

      let minAllowedNewAnchor = segNewStart
      for (const op of subOps) {
        if (op.newStart !== null && op.newEnd !== null) {
          if (op.oldAnchor !== null) {
            if (!sameUnchangedText(oldUnchangedBefore(op.oldAnchor), newUnchangedBefore(op.newStart))) {
              return null
            }
          }
          resolvedOps.push({
            ...op,
            resolvedNewStart: op.newStart,
            resolvedNewEnd: op.newEnd,
          })
          minAllowedNewAnchor = op.newEnd
        } else if (op.oldStart !== null && op.oldEnd !== null) {
          const expectedPrefix = oldUnchangedBefore(op.oldStart)
          let chosenPos: number | null = null
          if (op.newAnchor !== null) {
            if (op.newAnchor < minAllowedNewAnchor) return null
            if (!sameUnchangedText(expectedPrefix, newUnchangedBefore(op.newAnchor))) return null
            chosenPos = op.newAnchor
          } else {
            const targetCp = countCodePoints(expectedPrefix)
            const candidates = newPosForUnchangedCount(targetCp).filter((pos) => pos >= minAllowedNewAnchor)
            for (const cand of candidates) {
              if (sameUnchangedText(expectedPrefix, newUnchangedBefore(cand))) {
                chosenPos = cand
                break
              }
            }
            if (chosenPos === null) return null
          }
          resolvedOps.push({
            ...op,
            resolvedNewStart: chosenPos,
            resolvedNewEnd: chosenPos,
          })
          minAllowedNewAnchor = chosenPos
        }
      }

      if (endIdx < candidateOps.length) {
        const twoSided = candidateOps[endIdx]
        resolvedOps.push({
          ...twoSided,
          resolvedNewStart: twoSided.newStart as number,
          resolvedNewEnd: twoSided.newEnd as number,
        })
      }
    }

    const segments: InlineDiffSegment[] = []
    let cursor = 0

    const appendSegments = (incoming: InlineDiffSegment[]) => {
      for (const seg of incoming) {
        const prev = segments[segments.length - 1]
        if (
          prev
          && prev.kind === 'equal'
          && seg.kind === 'equal'
          && prev.moved === seg.moved
          && prev.relationMark === seg.relationMark
          && prev.tooltip === seg.tooltip
        ) {
          prev.text = (prev.text ?? '') + (seg.text ?? '')
        } else {
          segments.push(seg)
        }
      }
    }

    for (let i = 0; i < resolvedOps.length; i += 1) {
      const op = resolvedOps[i]
      if (op.resolvedNewStart > cursor) {
        appendSegments(splitEqualByRelations(cursor, op.resolvedNewStart, sliceNew, newRelRanges, 'equal', clauseMoved))
        cursor = op.resolvedNewStart
      }

      if (op.tableSlot !== undefined) {
        segments.push({ kind: op.kind, tableSlot: op.tableSlot })
        cursor = op.resolvedNewEnd
      } else if (op.oldStart !== null && op.oldEnd !== null && op.newStart === null) {
        if (op.kind === 'label') {
          segments.push({
            kind: 'label',
            oldText: sliceOld(op.oldStart, op.oldEnd),
            ...(clauseMoved ? { moved: true } : {}),
            ...(op.tooltip ? { tooltip: op.tooltip } : {}),
          })
        } else {
          segments.push(
            ...splitChangedSpanByExactMoveRanges(op.oldStart, op.oldEnd, sliceOld, oldRelRanges, 'delete', op.tooltip),
          )
        }
      } else if (op.newStart !== null && op.newEnd !== null && op.oldStart === null) {
        if (op.kind === 'label') {
          segments.push({
            kind: 'label',
            newText: sliceNew(op.newStart, op.newEnd),
            ...(clauseMoved ? { moved: true } : {}),
            ...(op.tooltip ? { tooltip: op.tooltip } : {}),
          })
        } else {
          segments.push(
            ...splitChangedSpanByExactMoveRanges(op.newStart, op.newEnd, sliceNew, newRelRanges, 'insert', op.tooltip),
          )
        }
        cursor = op.newEnd
      } else if (op.oldStart !== null && op.oldEnd !== null && op.newStart !== null && op.newEnd !== null) {
        const oText = sliceOld(op.oldStart, op.oldEnd)
        const nText = sliceNew(op.newStart, op.newEnd)
        const oldFullMove = oldRelRanges.find((r) => r.mark === 'move' && r.start <= op.oldStart! && r.end >= op.oldEnd!)
        const newFullMove = newRelRanges.find((r) => r.mark === 'move' && r.start <= op.newStart! && r.end >= op.newEnd!)
        const anyOldMove = oldRelRanges.some((r) => r.mark === 'move' && r.start < op.oldEnd! && r.end > op.oldStart!)
        const anyNewMove = newRelRanges.some((r) => r.mark === 'move' && r.start < op.newEnd! && r.end > op.newStart!)

        if (oText === nText && op.kind === 'label') {
          segments.push({
            kind: 'label',
            text: nText,
            ...(clauseMoved ? { moved: true } : {}),
            ...(op.tooltip ? { tooltip: op.tooltip } : {}),
          })
        } else if (op.kind === 'replace' && (anyOldMove || anyNewMove) && !(oldFullMove && newFullMove)) {
          segments.push(
            ...splitChangedSpanByExactMoveRanges(op.oldStart, op.oldEnd, sliceOld, oldRelRanges, 'delete', op.tooltip),
            ...splitChangedSpanByExactMoveRanges(op.newStart, op.newEnd, sliceNew, newRelRanges, 'insert', op.tooltip),
          )
        } else {
          const fullExactMove = oldFullMove && newFullMove ? (newFullMove ?? oldFullMove) : null
          const isMoved = clauseMoved || Boolean(fullExactMove)
          segments.push({
            kind: op.kind,
            oldText: oText,
            newText: nText,
            ...(isMoved ? { moved: true } : {}),
            ...(fullExactMove ? { relationMark: 'move', tooltip: fullExactMove.tooltip } : op.tooltip ? { tooltip: op.tooltip } : {}),
          })
        }
        cursor = op.newEnd
      }
    }

    if (cursor < newMaxCp) {
      appendSegments(splitEqualByRelations(cursor, newMaxCp, sliceNew, newRelRanges, 'equal', clauseMoved))
    }

    return segments
  }

  if (tablePlacements.length > 0) {
    const tableOps: EditOp[] = tablePlacements.map(({ oldSpan, newSpan }, tableSlot) => ({
      kind: oldSpan && newSpan ? 'replace' : oldSpan ? 'delete' : 'insert',
      oldStart: oldSpan?.start ?? null, oldEnd: oldSpan?.end ?? null,
      newStart: newSpan?.start ?? null, newEnd: newSpan?.end ?? null,
      oldAnchor: null, newAnchor: null,
      tableSlot,
    }))
    if (tablePlacements.some(({ oldSpan, newSpan }) => (!oldSpan && !newSpan)
      || (oldSpan && !validNonEmptySpan(oldSpan, oldMaxCp))
      || (newSpan && !validNonEmptySpan(newSpan, newMaxCp)))) {
      return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
    }

    const oldTables = tableOps.filter((op) => op.oldStart !== null).sort((a, b) => a.oldStart! - b.oldStart!)
    const newTables = tableOps.filter((op) => op.newStart !== null).sort((a, b) => a.newStart! - b.newStart!)
    if (oldTables.some((op, i) => i > 0 && op.oldStart! < oldTables[i - 1].oldEnd!)
      || newTables.some((op, i) => i > 0 && op.newStart! < newTables[i - 1].newEnd!)) {
      return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
    }

    const insideOld = (op: EditOp) => oldTables.some((table) => op.oldStart! >= table.oldStart! && op.oldEnd! <= table.oldEnd!)
    const insideNew = (op: EditOp) => newTables.some((table) => op.newStart! >= table.newStart! && op.newEnd! <= table.newEnd!)
    const proseOps = ops.filter((op) => !((op.oldStart === null || insideOld(op)) && (op.newStart === null || insideNew(op))))

    // Pair table boundaries by physical position for prose alignment. The
    // card itself still uses the backend's logical pairing and new order.
    let segments: InlineDiffSegment[] | null = null
    if (oldTables.length === newTables.length) {
      const positional = newTables.map((op, i): EditOp => ({
        ...op, kind: 'replace', oldStart: oldTables[i].oldStart, oldEnd: oldTables[i].oldEnd,
      }))
      const projected = mergeOpsInOrder(positional, proseOps)
      if (projected.length === positional.length + proseOps.length) segments = projectOps(projected)
    } else {
      const projected = mergeOpsInOrder(tableOps, proseOps)
      if (projected.length === tableOps.length + proseOps.length) segments = projectOps(projected)
    }

    // Text edits around moved tables can include characters from a table
    // and anchors on its far side. Re-align the visible prose only when
    // validated table ownership actually intersects the rejected edits.
    const touchesTable = proseOps.some((op) =>
      oldTables.some((t) => op.oldStart !== null && op.oldStart < t.oldEnd! && op.oldEnd! > t.oldStart!)
      || newTables.some((t) => op.newStart !== null && op.newStart < t.newEnd! && op.newEnd! > t.newStart!))
    if (!segments && touchesTable) {
      let oldCursor = 0
      const oldParts = oldTables.map((table) => {
        const text = sliceOld(oldCursor, table.oldStart!)
        oldCursor = table.oldEnd!
        return text
      })
      oldParts.push(sliceOld(oldCursor, oldMaxCp))

      let newCursor = 0
      const newParts: (string | { tableSlot: number })[] = []
      for (const table of newTables) {
        newParts.push(sliceNew(newCursor, table.newStart!), { tableSlot: table.tableSlot! })
        newCursor = table.newEnd!
      }
      newParts.push(sliceNew(newCursor, newMaxCp))
      segments = diffTextParts(oldParts.join(''), newParts)
    }

    return segments === null
      ? { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      : { status: 'ready', empty: false, segments, clauseMoved }
  }

  const directSegments = projectOps(ops)
  if (directSegments !== null) {
    return { status: 'ready', empty: false, segments: directSegments, clauseMoved }
  }

  // When the server omits word_changes inside tables and supplies table_diffs/table_grids spans instead,
  // project those server spans directly onto full own_text without ever removing any text.
  const rawTables = row.table_diffs ?? []
  const sameNodeTables = rawTables
    .map((td, idx) => ({ td, idx }))
    .filter(({ td }) => td.new_node_id == null || td.new_node_id === row.new_node_id)

  if (
    sameNodeTables.length > 0
    && sameNodeTables.every(({ td }) => validateTableDiffSpans(td, oldNode, newNode, false) === null)
  ) {
    const cellAndRowOps: EditOp[] = []
    for (const { td, idx } of sameNodeTables) {
      const oldIndex = td.table_index ?? idx
      const oldGrid = oldNode.table_grids?.[oldIndex]
      const newGrid = newNode.table_grids?.[td.new_table_index ?? oldIndex]
      const addedRowSpans = tableRowSpansWithSeparators(td, newGrid, 'new', sliceNew)
      const deletedRowSpans = tableRowSpansWithSeparators(td, oldGrid, 'old', sliceOld)
      for (const r of td.rows ?? []) {
        if (r.status === 'ADDED' || r.status === 'DELETED') {
          const added = r.status === 'ADDED'
          const span = added ? r.new_row_span : r.old_row_span
          const maxCp = added ? newMaxCp : oldMaxCp
          if (!validNonEmptySpan(span, maxCp)) continue
          const ownedSpan = (added ? addedRowSpans : deletedRowSpans).get(`${span.start}:${span.end}`) ?? span
          const { start, end } = ownedSpan
          cellAndRowOps.push({
            kind: added ? 'insert' : 'delete',
            oldStart: added ? null : start, oldEnd: added ? null : end,
            newStart: added ? start : null, newEnd: added ? end : null,
            oldAnchor: null, newAnchor: null,
          })
        } else if (r.status === 'MODIFIED' || r.status === 'MOVED_AND_MODIFIED' || r.status === 'UNCHANGED') {
          const cellDiffs = r.cell_diffs ?? []
          if (cellDiffs.length > 0) {
            for (const c of cellDiffs) {
              if ((c.word_changes?.length ?? 0) > 0) {
                for (const wc of c.word_changes) {
                  const cop = wordChangeToEditOp(wc, oldMaxCp, newMaxCp, isBodyFormatOnly)
                  if (cop) cellAndRowOps.push(cop)
                }
              } else if (!c.old_continuation_spans?.length && !c.new_continuation_spans?.length) {
                if (validNonEmptySpan(c.old_span, oldMaxCp) && validNonEmptySpan(c.new_span, newMaxCp)) {
                  if (sliceOld(c.old_span.start, c.old_span.end) !== sliceNew(c.new_span.start, c.new_span.end)) {
                    cellAndRowOps.push({
                      kind: isBodyFormatOnly ? 'format' : 'replace',
                      oldStart: c.old_span.start,
                      oldEnd: c.old_span.end,
                      newStart: c.new_span.start,
                      newEnd: c.new_span.end,
                      oldAnchor: null,
                      newAnchor: null,
                    })
                  }
                } else if (
                  validSpanAllowEmpty(c.old_span, oldMaxCp)
                  && c.old_span.start === c.old_span.end
                  && validNonEmptySpan(c.new_span, newMaxCp)
                ) {
                  cellAndRowOps.push({
                    kind: 'insert',
                    oldStart: null,
                    oldEnd: null,
                    newStart: c.new_span.start,
                    newEnd: c.new_span.end,
                    oldAnchor: c.old_span.start,
                    newAnchor: null,
                  })
                } else if (
                  validNonEmptySpan(c.old_span, oldMaxCp)
                  && validSpanAllowEmpty(c.new_span, newMaxCp)
                  && c.new_span.start === c.new_span.end
                ) {
                  cellAndRowOps.push({
                    kind: 'delete',
                    oldStart: c.old_span.start,
                    oldEnd: c.old_span.end,
                    newStart: null,
                    newEnd: null,
                    oldAnchor: null,
                    newAnchor: c.new_span.start,
                  })
                }
              }
            }
          }
        }
      }
    }

    if (cellAndRowOps.length > 0) {
      const viaCells = projectOps(mergeOpsInOrder(ops, cellAndRowOps))
      if (viaCells !== null) {
        return { status: 'ready', empty: false, segments: viaCells, clauseMoved }
      }
    }
  }

  return { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
}

function tableRowSpansWithSeparators(
  table: TableDiffResult,
  grid: TableGrid | undefined,
  side: 'old' | 'new',
  slice: (start: number, end: number) => string,
): Map<string, Span> {
  const spans = new Map<string, Span>()
  if (!grid) return spans
  const affected = new Set((table.rows ?? []).flatMap((row) => {
    const span = side === 'old' ? row.old_row_span : row.new_row_span
    const status = side === 'old' ? 'DELETED' : 'ADDED'
    return row.status === status && span ? [`${span.start}:${span.end}`] : []
  }))
  let leadingRun = true
  grid.rows.forEach(({ span }, index) => {
    const key = `${span.start}:${span.end}`
    if (!affected.has(key)) {
      leadingRun = false
      return
    }
    const previous = grid.rows[index - 1]?.span
    const next = grid.rows[index + 1]?.span
    const start = !leadingRun && previous && /^\r?\n$/u.test(slice(previous.end, span.start)) ? previous.end : span.start
    const end = leadingRun && next && /^\r?\n$/u.test(slice(span.end, next.start)) ? next.start : span.end
    spans.set(key, { start, end })
  })
  return spans
}

export function validateTableDiffSpans(
  table: TableDiffResult,
  oldNode: CompactNode | null,
  resolvedNewNode: CompactNode | null,
  hasResultLookup: boolean,
): string | null {
  if (table.new_node_id != null && hasResultLookup && !resolvedNewNode) {
    return INLINE_UNAVAILABLE_MESSAGE
  }
  const oldMaxCp = oldNode ? codePointToUtf16Offsets(oldNode.own_text).length - 1 : -1
  const newMaxCp = resolvedNewNode ? codePointToUtf16Offsets(resolvedNewNode.own_text).length - 1 : -1

  const checkOldSpan = (span: Span | null | undefined): boolean => {
    if (span == null) return true
    if (!oldNode) return false
    return validSpanAllowEmpty(span, oldMaxCp)
  }
  const checkNewSpan = (span: Span | null | undefined): boolean => {
    if (span == null) return true
    if (!resolvedNewNode) return false
    return validSpanAllowEmpty(span, newMaxCp)
  }

  const tableIdx = table.table_index ?? 0
  const newTableIdx = table.new_table_index ?? tableIdx
  const oldGrid = oldNode?.table_grids?.[tableIdx]
  const newGrid = resolvedNewNode?.table_grids?.[newTableIdx]
  if (oldGrid) {
    if (!validSpanAllowEmpty(oldGrid.span, oldMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
    for (const gr of oldGrid.rows ?? []) {
      if (!validSpanAllowEmpty(gr.span, oldMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
      for (const gc of gr.cells ?? []) {
        if (!validSpanAllowEmpty(gc.span, oldMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
        for (const cont of gc.continuation_spans ?? []) {
          if (!validSpanAllowEmpty(cont, oldMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
        }
      }
    }
  }
  if (newGrid) {
    if (!validSpanAllowEmpty(newGrid.span, newMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
    for (const gr of newGrid.rows ?? []) {
      if (!validSpanAllowEmpty(gr.span, newMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
      for (const gc of gr.cells ?? []) {
        if (!validSpanAllowEmpty(gc.span, newMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
        for (const cont of gc.continuation_spans ?? []) {
          if (!validSpanAllowEmpty(cont, newMaxCp)) return INLINE_UNAVAILABLE_MESSAGE
        }
      }
    }
  }

  for (const r of table.rows ?? []) {
    if (!checkOldSpan(r.old_row_span) || !checkNewSpan(r.new_row_span)) {
      return INLINE_UNAVAILABLE_MESSAGE
    }
    for (const c of r.cell_diffs ?? []) {
      if (c.old_span == null && c.new_span == null && !oldGrid && !newGrid) {
        return INLINE_UNAVAILABLE_MESSAGE
      }
      if (!checkOldSpan(c.old_span) || !checkNewSpan(c.new_span)) {
        return INLINE_UNAVAILABLE_MESSAGE
      }
      for (const cont of c.old_continuation_spans ?? []) {
        if (!checkOldSpan(cont)) return INLINE_UNAVAILABLE_MESSAGE
      }
      for (const cont of c.new_continuation_spans ?? []) {
        if (!checkNewSpan(cont)) return INLINE_UNAVAILABLE_MESSAGE
      }
      for (const wc of c.word_changes ?? []) {
        if (!wc || (wc.type !== 'insert' && wc.type !== 'delete' && wc.type !== 'replace')) {
          return INLINE_UNAVAILABLE_MESSAGE
        }
        if (wc.type === 'insert' && (wc.old_span != null || !validNonEmptySpan(wc.new_span, newMaxCp))) {
          return INLINE_UNAVAILABLE_MESSAGE
        }
        if (wc.type === 'delete' && (wc.new_span != null || !validNonEmptySpan(wc.old_span, oldMaxCp))) {
          return INLINE_UNAVAILABLE_MESSAGE
        }
        if (wc.type === 'replace' && (!validNonEmptySpan(wc.old_span, oldMaxCp) || !validNonEmptySpan(wc.new_span, newMaxCp))) {
          return INLINE_UNAVAILABLE_MESSAGE
        }
      }
    }
  }
  return null
}

function buildInlineHeading(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
): string {
  const nodeTitle = (node: CompactNode | null) =>
    node ? (node.title || node.number_label || node.section_context || nodeTypeLabel(node.node_type)) : null
  const oldHeading = nodeTitle(oldNode)
  const newHeading = nodeTitle(newNode)
  if (row.label_change?.old_label && row.label_change?.new_label && row.label_change.old_label !== row.label_change.new_label) {
    return `${row.label_change.old_label} → ${row.label_change.new_label}`
  }
  if (oldHeading && newHeading && oldHeading !== newHeading) {
    return `${oldHeading} → ${newHeading}`
  }
  return newHeading ?? oldHeading ?? nodeTypeLabel(row.node_type)
}

function buildPagesLabel(oldNode: CompactNode | null, newNode: CompactNode | null): string {
  const pagesOf = (node: CompactNode | null) =>
    node ? [...new Set(node.source_segments.map((s) => s.page))] : []
  const oldPages = pagesOf(oldNode)
  const newPages = pagesOf(newNode)
  if (oldNode && newNode) {
    const same = oldPages.length === newPages.length && oldPages.every((p, i) => p === newPages[i])
    if (same) {
      return oldPages.length ? `Trang ${oldPages.join(', ')}` : 'Không có trang'
    }
    const oldPart = oldPages.length ? `Cũ: Trang ${oldPages.join(', ')}` : 'Cũ: —'
    const newPart = newPages.length ? `Mới: Trang ${newPages.join(', ')}` : 'Mới: —'
    return `${oldPart} · ${newPart}`
  }
  const single = newNode ? newPages : oldPages
  if (!oldNode && !newNode) return '—'
  return single.length ? `Trang ${single.join(', ')}` : 'Không có trang'
}

function isNodeApprox(node: CompactNode): boolean {
  return !node.raw_offsets_exact || node.source_segments.some((s) => !s.raw_exact)
}

function buildFooterNotes(
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  extraNodes: CompactNode[] = [],
): string[] {
  const seen = new Set<string>()
  const notes: string[] = []
  const push = (note: string) => {
    if (!seen.has(note)) {
      seen.add(note)
      notes.push(note)
    }
  }
  const allNodes = [oldNode, newNode, ...extraNodes].filter((n): n is CompactNode => Boolean(n))
  if (allNodes.some(isNodeApprox)) {
    push('Tham chiếu theo vùng nguồn')
  }
  for (const n of allNodes) {
    for (const w of n.warnings ?? []) push(reasonLabel(w))
  }
  return notes
}

export function buildInlineClauseDiff(
  result: StructuredResult,
  row: AlignmentRow,
): InlineClauseDiff {
  const oldNode = nodeFor(row, 'old', result)
  const newNode = nodeFor(row, 'new', result)
  const newNodesById = indexNodesById(result.new_document.nodes)

  const textDiff = buildInlineTextDiff(row, oldNode, newNode, result.relations ?? [])
  const rawTables = row.table_diffs ?? []
  const builtViews = buildTableViews(rawTables, oldNode, newNode, { row, result })
  const extraTableNodes: CompactNode[] = []

  const tables: InlineTableEntry[] = rawTables.map((table, idx) => {
    const resolvedNewNode = resolveTableNewNode(table, row, newNodesById, newNode)
    if (resolvedNewNode && resolvedNewNode !== newNode) extraTableNodes.push(resolvedNewNode)
    const err = validateTableDiffSpans(table, oldNode, resolvedNewNode, true)
    return {
      tableIndex: table.table_index ?? idx,
      status: err ? 'unavailable' : 'ready',
      ...(err ? { reason: err } : {}),
      table,
      view: builtViews[idx],
    }
  })

  return {
    heading: buildInlineHeading(row, oldNode, newNode),
    pagesLabel: buildPagesLabel(oldNode, newNode),
    footerNotes: buildFooterNotes(oldNode, newNode, extraTableNodes),
    movedTextLinks: movedTextItemsForRow(row, result),
    incomingTableMoves: incomingTableMovesForRow(row, result),
    textDiff,
    tables,
  }
}

function makeTempCellNode(id: string, ownText: string): CompactNode {
  const cpLen = countCodePoints(ownText)
  return {
    node_id: id,
    node_type: 'CLAUSE',
    parent_id: null,
    own_text: ownText,
    section_context: null,
    number_label: null,
    title: null,
    warnings: [],
    body_offset: 0,
    raw_offsets_exact: true,
    source_segments: [{
      page: 1,
      own_start: 0,
      own_end: cpLen,
      clean_start: 0,
      clean_end: cpLen,
      raw_start: 0,
      raw_end: cpLen,
      raw_exact: true,
    }],
  }
}

export function projectWithinCellWordChanges(
  oldCellText: string,
  newCellText: string,
  wordChanges: WordChange[] | undefined,
  oldCellSpan?: Span | null,
  newCellSpan?: Span | null,
  hasContinuations = false,
): InlineDiffSegment[] | null {
  if (oldCellText === newCellText) return null
  if (hasContinuations) return diffTextParts(oldCellText, [newCellText], true)
  if (!wordChanges?.length) return null
  const oldLen = countCodePoints(oldCellText)
  const newLen = countCodePoints(newCellText)

  let localChanges: WordChange[] = wordChanges
  if (
    oldCellSpan
    && newCellSpan
    && oldCellSpan.end - oldCellSpan.start === oldLen
    && newCellSpan.end - newCellSpan.start === newLen
    && (oldCellSpan.start > 0 || newCellSpan.start > 0)
  ) {
    const oBase = oldCellSpan.start
    const oEnd = oldCellSpan.end
    const nBase = newCellSpan.start
    const nEnd = newCellSpan.end
    const fitsNodeCoords = wordChanges.every((wc) => {
      const oOk = wc.old_span == null || (wc.old_span.start >= oBase && wc.old_span.end <= oEnd)
      const nOk = wc.new_span == null || (wc.new_span.start >= nBase && wc.new_span.end <= nEnd)
      const oaOk = wc.old_anchor == null || (wc.old_anchor >= oBase && wc.old_anchor <= oEnd)
      const naOk = wc.new_anchor == null || (wc.new_anchor >= nBase && wc.new_anchor <= nEnd)
      return oOk && nOk && oaOk && naOk
    })
    if (fitsNodeCoords) {
      localChanges = wordChanges.map((wc) => ({
        type: wc.type,
        old_span: wc.old_span ? { start: wc.old_span.start - oBase, end: wc.old_span.end - oBase } : null,
        new_span: wc.new_span ? { start: wc.new_span.start - nBase, end: wc.new_span.end - nBase } : null,
        ...(wc.old_anchor != null ? { old_anchor: wc.old_anchor - oBase } : {}),
        ...(wc.new_anchor != null ? { new_anchor: wc.new_anchor - nBase } : {}),
      }))
    }
  }

  const tempRow: AlignmentRow = {
    old_node_id: 'cell-old',
    new_node_id: 'cell-new',
    node_type: 'CLAUSE',
    category: 'MODIFIED',
    alignment_stage: 'CLAUSE',
    parent_status: 'SAME',
    parent_changed: false,
    similarity_score: 1,
    alignment_confidence: 1,
    second_best_gap: 1,
    alternative_candidates: [],
    warnings: [],
    needs_review: false,
    word_changes: localChanges,
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'LOW',
    review_reasons: [],
    change_types: ['CONTENT_MODIFIED'],
    label_change: null,
    relation_ids: [],
    table_diffs: [],
    moved_text: [],
  }

  const projected = buildInlineTextDiff(
    tempRow,
    makeTempCellNode('cell-old', oldCellText),
    makeTempCellNode('cell-new', newCellText),
  )
  if (projected.status === 'ready' && projected.segments.length > 0) return projected.segments

  // A token deletion can leave both neighboring separators in the source
  // span (for example when a row is split). Verify the remaining words
  // before aligning the visible tokens around those separators.
  const edits = localChanges.map((change) => wordChangeToEditOp(change, oldLen, newLen, false))
  if (edits.some((edit) => edit === null || edit.oldAnchor !== null || edit.newAnchor !== null)) return null
  const remainingText = (text: string, side: 'old' | 'new') => {
    const chars = [...text]
    const ranges = localChanges.flatMap((change) => {
      const span = side === 'old' ? change.old_span : change.new_span
      return span ? [span] : []
    })
    let cursor = 0
    const parts: string[] = []
    for (const { start, end } of ranges) {
      if (start < cursor) return null
      parts.push(chars.slice(cursor, start).join(''))
      cursor = end
    }
    parts.push(chars.slice(cursor).join(''))
    return normalizeWs(parts.join(''))
  }
  const oldRemaining = remainingText(oldCellText, 'old')
  const newRemaining = remainingText(newCellText, 'new')
  return oldRemaining !== null && oldRemaining === newRemaining
    ? diffTextParts(oldCellText, [newCellText], true)
    : null
}
