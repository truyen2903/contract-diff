import { codePointToUtf16Offsets, rowHasVisibleChange } from './evidence'
import {
  buildInlineTextDiff,
  INLINE_UNAVAILABLE_MESSAGE,
  validateTableDiffSpans,
  type InlineTablePlacement,
  type InlineTextDiffResult,
} from './inlineDiff'
import { nodeUsesOcr, scanSourceEvidence, type SourcePageEvidence } from './ocr'
import {
  effectiveRowReviewItems,
  formatNodeShortLabel,
  indexClauseReferences,
  indexOcrSources,
  isSemanticIncomplete,
  nodeTypeLabel,
  reasonLabel,
  resolveTableNewNode,
  shouldShowRowReview,
  treeNodeLabels,
} from './semanticStage'
import { buildTableViews, tableDisplaySpan, visibleTableHeaderChips, type TableView } from './tableDiff'
import type { AlignmentRow, CompactNode, Span, StructuredResult } from './types'

export const UNALIGNED_CLAUSE_LABEL = 'Chưa có đối chiếu'
export const FULL_DOCUMENT_FALLBACK = 'Chưa thể hiển thị thay đổi tại đây. Đối chiếu hai phiên bản.'

export interface UnalignedDocumentNode {
  node: CompactNode
  side: 'old' | 'new'
  index: number
  heading: string
}

export function unalignedDocumentNodes(
  result: StructuredResult, references = indexClauseReferences(result),
): UnalignedDocumentNode[] {
  const entries: UnalignedDocumentNode[] = []
  for (const side of ['old', 'new'] as const) {
    const document = side === 'old' ? result.old_document : result.new_document
    const rowsById = side === 'old' ? references.oldRows : references.newRows
    const nodesById = side === 'old' ? references.oldNodes : references.newNodes
    document.nodes.forEach((node, order) => {
      if (rowsById.has(node.node_id)) return
      const index = -1 - order - (side === 'new' ? result.old_document.nodes.length : 0)
      entries.push({ node, side, index, heading: formatNodeShortLabel(node, nodesById) })
    })
  }
  return entries
}

export type FullDocumentGutterMark = '-' | '+' | '~' | '↔' | '?' | ''

export interface FullDocumentMoveJump {
  key: string
  positionLabel: string
  targetRowIndex: number | null
  stubId?: string
}

export interface FullDocumentMoveStub {
  id: string
  key: string
  targetAlignmentIndex: number
  previewText: string
  usesOcr: boolean
  destinationLabel: string
}

export interface FullDocumentTableSlot extends InlineTablePlacement {
  view: TableView | null
  extraOld?: string
  extraNew?: string
}

export type FullDocumentFallbackPart = { text: string } | { rows: string[][] }

export interface FullDocumentEntry {
  key: string
  alignmentIndex: number
  row: AlignmentRow
  oldNode: CompactNode | null
  newNode: CompactNode | null
  heading: string
  missingAlignment: boolean
  isArticle: boolean
  hasChange: boolean
  gutterMark: FullDocumentGutterMark
  isMovedBlock: boolean
  isMoveSourceStub: boolean
  clauseWarnings: string[]
  usesOcr: boolean
  ocrFlowPages: number[]
  provenance?: { old?: SourcePageEvidence[]; new?: SourcePageEvidence[] }
  moveFromLinks: FullDocumentMoveJump[]
  moveToLinks: FullDocumentMoveJump[]
  moveStubsBefore: FullDocumentMoveStub[]
  moveStubsAfter: FullDocumentMoveStub[]
  collapsible: boolean
  pagesBefore: number[]
  pagesAfter: number[]
  spanningPages: number[]
  textDiff: InlineTextDiffResult
  tableSlots: FullDocumentTableSlot[]
  tableNotes: string[]
  fallbackOld: FullDocumentFallbackPart[]
  fallbackNew: FullDocumentFallbackPart[]
}

export type FullDocumentStreamItem =
  | { kind: 'page'; page: number; key: string; usesOcr: boolean }
  | { kind: 'stub'; stub: FullDocumentMoveStub }
  | { kind: 'entry'; entry: FullDocumentEntry; entryIndex: number }
  | { kind: 'collapsed'; key: string; startIndex: number; endIndex: number; count: number }

export interface FullDocumentStreamOptions {
  contextSize?: number
  minCollapseRun?: number
  changesOnly?: boolean
  expandedGroupStarts?: ReadonlySet<number>
  forceVisibleAlignmentIndex?: number | null
}

function uniqueValidPages(node: CompactNode | null): number[] {
  if (!node) return []
  const seen = new Set<number>()
  const pages: number[] = []
  for (const seg of node.source_segments ?? []) {
    if (typeof seg.page === 'number' && Number.isInteger(seg.page) && seg.page >= 1 && !seen.has(seg.page)) {
      seen.add(seg.page)
      pages.push(seg.page)
    }
  }
  return pages
}

function makeUnalignedRow(node: CompactNode, side: 'old' | 'new'): AlignmentRow {
  return {
    old_node_id: side === 'old' ? node.node_id : null,
    new_node_id: side === 'new' ? node.node_id : null,
    node_type: node.node_type,
    category: 'UNCHANGED',
    alignment_stage: 'UNALIGNED',
    parent_status: null,
    parent_changed: false,
    similarity_score: 0,
    alignment_confidence: 0,
    second_best_gap: 0,
    alternative_candidates: [],
    warnings: [],
    needs_review: true,
    word_changes: [],
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'UNASSESSED',
    review_reasons: [],
    change_types: [],
    label_change: null,
    relation_ids: [],
    table_diffs: [],
    moved_text: [],
  }
}

export function isMovedAlignment(row: AlignmentRow): boolean {
  return (
    row.category === 'MOVED'
    || row.category === 'MOVED_AND_MODIFIED'
    || Boolean(row.change_types?.includes('MOVED'))
  )
}

function singleLinePreview(text: string, maxChars = 140): string {
  const normalized = text.replace(/\s+/gu, ' ').trim()
  if (normalized.length <= maxChars) return normalized
  return `${normalized.slice(0, maxChars - 1).trimEnd()}…`
}

function fallbackParts(node: CompactNode | null): FullDocumentFallbackPart[] {
  if (!node) return []
  const offsets = codePointToUtf16Offsets(node.own_text)
  const slice = (start: number, end: number) => node.own_text.slice(offsets[start], offsets[end])
  const valid = ({ start, end }: Span) => Number.isInteger(start) && Number.isInteger(end)
    && start >= 0 && end >= start && end < offsets.length
  const grids = [...(node.table_grids ?? [])].sort((a, b) => a.span.start - b.span.start)
  if (grids.some(({ span }, index) => !valid(span) || span.start === span.end
    || (index > 0 && span.start < grids[index - 1].span.end))) return [{ text: node.own_text }]

  const parts: FullDocumentFallbackPart[] = []
  let cursor = 0
  for (const grid of grids) {
    if (grid.span.start > cursor) parts.push({ text: slice(cursor, grid.span.start) })
    const rows: string[][] = []
    cursor = grid.span.start
    for (const row of grid.rows) {
      if (!valid(row.span) || row.span.start < cursor || row.span.end > grid.span.end) continue
      if (row.span.start > cursor) {
        const gap = slice(cursor, row.span.start)
        const previous = rows.at(-1)
        if (previous && /^\s+$/u.test(gap)) previous[previous.length - 1] += gap
        else rows.push([gap])
      }
      const cells: string[] = []
      cursor = row.span.start
      const spans = row.cells.flatMap((cell) => [cell.span, ...(cell.continuation_spans ?? [])])
        .sort((a, b) => a.start - b.start)
      for (const span of spans) {
        if (!valid(span) || span.start < cursor || span.end > row.span.end) continue
        cells.push(slice(cursor, span.end))
        cursor = span.end
      }
      if (cursor < row.span.end) cells.push(slice(cursor, row.span.end))
      if (cells.length) rows.push(cells)
      cursor = row.span.end
    }
    if (cursor < grid.span.end) rows.push([slice(cursor, grid.span.end)])
    parts.push({ rows })
    cursor = grid.span.end
  }
  if (cursor < offsets.length - 1 || !parts.length) parts.push({ text: slice(cursor, offsets.length - 1) })
  return parts
}

function buildClauseWarnings(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  relations: { warnings?: string[] }[],
  result: StructuredResult,
  tableSlots: FullDocumentTableSlot[],
  tableNotes: string[],
  missingAlignment: boolean,
): string[] {
  const incomplete = isSemanticIncomplete(result)
  const showReview = !missingAlignment && shouldShowRowReview(row, result)
  const rawCodes: string[] = []
  if (!missingAlignment) {
    if (showReview) {
      rawCodes.push(...effectiveRowReviewItems(row, result))
    } else {
      for (const code of row.warnings ?? []) {
        if (!(incomplete && !rowHasVisibleChange(row) && code === 'SEMANTIC_ANALYSIS_INCOMPLETE')) {
          rawCodes.push(code)
        }
      }
    }
  }
  for (const rel of relations) {
    for (const code of rel.warnings ?? []) rawCodes.push(code)
  }
  if (missingAlignment) {
    for (const rel of result.relations ?? []) {
      const touchesNode = rel.members.some(
        (m) => (m.side === 'old' && m.node_id === oldNode?.node_id)
          || (m.side === 'new' && m.node_id === newNode?.node_id),
      )
      if (touchesNode) {
        for (const code of rel.warnings ?? []) rawCodes.push(code)
      }
    }
  }
  for (const code of oldNode?.warnings ?? []) rawCodes.push(code)
  for (const code of newNode?.warnings ?? []) rawCodes.push(code)

  const alreadyShownOnClause = new Set<string>(tableNotes)
  for (const slot of tableSlots) {
    if (!slot.view) continue
    if (slot.view.warning) alreadyShownOnClause.add(slot.view.warning)
    for (const chip of visibleTableHeaderChips(slot.view.chips, row, result, tableSlots.length)) {
      alreadyShownOnClause.add(chip.label)
    }
  }

  const seen = new Set<string>(alreadyShownOnClause)
  const warnings: string[] = []
  for (const code of rawCodes) {
    const label = reasonLabel(code)
    if (!seen.has(label)) {
      seen.add(label)
      warnings.push(label)
    }
  }
  if (!missingAlignment && showReview && warnings.length === 0 && alreadyShownOnClause.size === 0) {
    warnings.push('Cần kiểm tra thủ công.')
  }
  return warnings
}

function describeOldPosition(
  oldNode: CompactNode,
  newNode: CompactNode | null,
  oldPos: number | null,
  oldNodes: CompactNode[],
  oldNodesById: Map<string, CompactNode>,
  newNodesById: Map<string, CompactNode>,
): { label: string; fallbackRowNodeId: string | null } {
  const oldShort = formatNodeShortLabel(oldNode, oldNodesById)
  const newShort = newNode ? formatNodeShortLabel(newNode, newNodesById) : null

  const oldParent = oldNode.parent_id ? oldNodesById.get(oldNode.parent_id) ?? null : null
  const parentChanged = Boolean(oldNode.parent_id && oldNode.parent_id !== newNode?.parent_id)

  if (oldShort !== newShort) {
    return {
      label: oldShort,
      fallbackRowNodeId: oldParent?.node_id ?? null,
    }
  }

  if (parentChanged && oldParent) {
    return {
      label: formatNodeShortLabel(oldParent, oldNodesById),
      fallbackRowNodeId: oldParent.node_id,
    }
  }

  if (oldPos !== null) {
    for (let step = oldPos - 1; step >= 0; step -= 1) {
      const prev = oldNodes[step]
      if (prev && prev.node_id !== oldNode.node_id) {
        return {
          label: `sau ${formatNodeShortLabel(prev, oldNodesById)}`,
          fallbackRowNodeId: prev.node_id,
        }
      }
    }
    for (let step = oldPos + 1; step < oldNodes.length; step += 1) {
      const next = oldNodes[step]
      if (next && next.node_id !== oldNode.node_id) {
        return {
          label: `trước ${formatNodeShortLabel(next, oldNodesById)}`,
          fallbackRowNodeId: next.node_id,
        }
      }
    }
  }

  return { label: oldShort || 'vị trí cũ', fallbackRowNodeId: null }
}

function describeNewPosition(
  newNode: CompactNode,
  oldNode: CompactNode | null,
  newPos: number | null,
  newNodes: CompactNode[],
  newNodesById: Map<string, CompactNode>,
  oldNodesById: Map<string, CompactNode>,
): string {
  const newShort = formatNodeShortLabel(newNode, newNodesById)
  const oldShort = oldNode ? formatNodeShortLabel(oldNode, oldNodesById) : null
  if (newShort !== oldShort) return newShort

  if (newNode.parent_id && newNode.parent_id !== oldNode?.parent_id) {
    const newParent = newNodesById.get(newNode.parent_id) ?? null
    if (newParent) return `${newShort} (${formatNodeShortLabel(newParent, newNodesById)})`
  }

  if (newPos !== null) {
    if (newPos > 0) {
      return `${newShort} (sau ${formatNodeShortLabel(newNodes[newPos - 1], newNodesById)})`
    }
    if (newNodes.length > 1) {
      return `${newShort} (trước ${formatNodeShortLabel(newNodes[1], newNodesById)})`
    }
  }

  return newShort
}

export function buildFullDocumentEntries(result: StructuredResult): FullDocumentEntry[] {
  const references = indexClauseReferences(result)
  const {
    oldNodes: oldNodesById,
    newNodes: newNodesById,
    oldRows: alignmentIndexByOldId,
    newRows: alignmentIndexByNewId,
  } = references
  const { oldOcrPages, newOcrPages, rowUsesOcr } = indexOcrSources(result, oldNodesById, newNodesById)
  const relationsById = new Map((result.relations ?? []).map((relation) => [relation.relation_id, relation]))

  const oldOrder = new Map<string, number>()
  result.old_document.nodes.forEach((n, idx) => oldOrder.set(n.node_id, idx))
  const newOrder = new Map<string, number>()
  result.new_document.nodes.forEach((n, idx) => newOrder.set(n.node_id, idx))

  interface RawSlot {
    alignmentIndex: number
    row: AlignmentRow
    oldNode: CompactNode | null
    newNode: CompactNode | null
    oldPos: number | null
    newPos: number | null
  }

  const rawSlots: RawSlot[] = result.alignments.map((row, alignmentIndex) => {
    const oldNode = row.old_node_id ? oldNodesById.get(row.old_node_id) ?? null : null
    const newNode = row.new_node_id ? newNodesById.get(row.new_node_id) ?? null : null
    return {
      alignmentIndex,
      row,
      oldNode,
      newNode,
      oldPos: row.old_node_id !== null ? (oldOrder.get(row.old_node_id) ?? null) : null,
      newPos: row.new_node_id !== null ? (newOrder.get(row.new_node_id) ?? null) : null,
    }
  })

  for (const { node, side, index } of unalignedDocumentNodes(result, references)) {
    rawSlots.push({
      alignmentIndex: index,
      row: makeUnalignedRow(node, side),
      oldNode: side === 'old' ? node : null,
      newNode: side === 'new' ? node : null,
      oldPos: side === 'old' ? oldOrder.get(node.node_id) ?? null : null,
      newPos: side === 'new' ? newOrder.get(node.node_id) ?? null : null,
    })
  }

  // Keep removed children in their original family, even when the family
  // moved. Match the preceding surviving sibling under the same new parent.
  const deletedPositions = new Map<string, number>()
  const previousSibling = new Map<string, number>()
  let previousStationary = -1
  const { nodes: oldNodes } = result.old_document
  const { nodes: newNodes } = result.new_document
  const subtreeEnd = newNodes.map((_, index) => index)
  for (let i = newNodes.length - 1; i >= 0; i -= 1) {
    const parentId = newNodes[i].parent_id
    const parent = parentId ? newOrder.get(parentId) : undefined
    if (parent !== undefined && parent < i) subtreeEnd[parent] = Math.max(subtreeEnd[parent], subtreeEnd[i])
  }
  const oldSlotById = new Map(rawSlots.flatMap((slot) => slot.oldNode ? [[slot.oldNode.node_id, slot] as const] : []))
  for (const node of oldNodes) {
    const slot = oldSlotById.get(node.node_id)
    const parentId = node.parent_id
    const parent = parentId ? oldSlotById.get(parentId) : undefined
    if (slot?.newPos != null) {
      if (!isMovedAlignment(slot.row)) previousStationary = slot.newPos
      if (parentId && parent?.newNode && slot.newNode?.parent_id === parent.newNode.node_id) {
        previousSibling.set(parentId, subtreeEnd[slot.newPos])
      }
    } else {
      const anchor = parentId
        ? previousSibling.get(parentId) ?? parent?.newPos ?? deletedPositions.get(parentId) ?? previousStationary
        : previousStationary
      deletedPositions.set(node.node_id, anchor)
    }
  }
  const sortedSlots = rawSlots.map((slot) => ({
    ...slot,
    position: slot.newPos ?? (slot.oldNode ? (deletedPositions.get(slot.oldNode.node_id) ?? -1) + 0.5 : slot.alignmentIndex),
  })).sort((a, b) => a.position - b.position || (a.oldPos ?? Infinity) - (b.oldPos ?? Infinity) || a.alignmentIndex - b.alignmentIndex)

  interface TableCandidate {
    source: number
    target: number
    view: TableView
    oldSpan: Span | null
    newSpan: Span | null
    extraOld?: string
    extraNew?: string
    valid: boolean
  }
  const candidates: TableCandidate[] = []
  const outgoingTableMoves = new Map<number, FullDocumentMoveJump[]>()
  for (const slot of rawSlots) {
    const { row, oldNode, newNode, alignmentIndex } = slot
    const tables = row.table_diffs ?? []
    const views = buildTableViews(tables, oldNode, newNode, { row, references, result })
    tables.forEach((table, i) => {
      const view = views[i]
      const resolvedNew = resolveTableNewNode(table, row, newNodesById, newNode)
      const target = view.movedTo ? view.movedTo.rowIndex ?? -1 : alignmentIndex
      if (view.movedTo) {
        const links = outgoingTableMoves.get(alignmentIndex) ?? []
        links.push({
          key: `table-to-${i}`,
          positionLabel: view.movedTo.shortLabel,
          targetRowIndex: view.movedTo.rowIndex,
        })
        outgoingTableMoves.set(alignmentIndex, links)
      }
      const canProject = oldNode && resolvedNew && target >= 0 && !view.warning
        && validateTableDiffSpans(table, oldNode, resolvedNew, true) === null
      const oldDisplay = canProject ? tableDisplaySpan(table, view, oldNode, 'old') : null
      const newDisplay = canProject ? tableDisplaySpan(table, view, resolvedNew, 'new') : null
      candidates.push({
        source: alignmentIndex, target, view,
        oldSpan: oldDisplay?.span ?? null, newSpan: newDisplay?.span ?? null,
        extraOld: oldDisplay?.extraText, extraNew: newDisplay?.extraText,
        valid: Boolean(oldDisplay && newDisplay),
      })
    })
  }

  // If spans overlap, neither card can replace the shared source text.
  for (const side of ['old', 'new'] as const) {
    const byClause = new Map<number, { table: TableCandidate; span: Span }[]>()
    for (const table of candidates) {
      const span = side === 'old' ? table.oldSpan : table.newSpan
      if (!span) continue
      const index = side === 'old' ? table.source : table.target
      const ranges = byClause.get(index) ?? []
      ranges.push({ table, span })
      byClause.set(index, ranges)
    }
    for (const ranges of byClause.values()) {
      let active: typeof ranges[number] | undefined
      for (const current of ranges.sort((a, b) => a.span.start - b.span.start)) {
        if (active && current.span.start < active.span.end) {
          active.table.valid = false
          current.table.valid = false
        }
        if (!active || current.span.end > active.span.end) active = current
      }
    }
  }

  const tableSlotsByIndex = new Map<number, FullDocumentTableSlot[]>()
  const tableNotesByIndex = new Map<number, Set<string>>()
  const addTableSlot = (index: number, placement: FullDocumentTableSlot) => {
    const slots = tableSlotsByIndex.get(index) ?? []
    slots.push(placement)
    tableSlotsByIndex.set(index, slots)
  }
  for (const { source, target, view, oldSpan, newSpan, extraOld, extraNew, valid } of candidates) {
    if (valid) {
      if (source !== target) addTableSlot(source, { oldSpan, newSpan: null, view: null })
      addTableSlot(target, {
        oldSpan: source === target ? oldSpan : null, newSpan, extraOld, extraNew, view: { ...view, movedTo: null },
      })
    } else {
      for (const index of new Set([source, target])) {
        if (index < 0) continue
        const notes = tableNotesByIndex.get(index) ?? new Set()
        if (view.warning) notes.add(view.warning)
        for (const chip of view.chips) notes.add(chip.label)
        if (!notes.size) notes.add('Bảng cần kiểm tra thủ công')
        tableNotesByIndex.set(index, notes)
      }
    }
  }

  // Compute old-position stubs for paired MOVED / MOVED_AND_MODIFIED alignments
  const nonMovedStreamIdxByOldId = new Map<string, number>()
  const subtreeEndStreamIdxByOldId = new Map<string, number>()
  sortedSlots.forEach((slot, streamIdx) => {
    if (slot.oldNode && !(slot.newNode && isMovedAlignment(slot.row))) {
      nonMovedStreamIdxByOldId.set(slot.oldNode.node_id, streamIdx)
    }
  })
  // Track last streamIdx belonging to each stationary old parent's family in sortedSlots
  for (const [oldId, baseIdx] of nonMovedStreamIdxByOldId) {
    let endIdx = baseIdx
    const baseSlot = sortedSlots[baseIdx]
    const newParentId = baseSlot.newNode?.node_id
    if (newParentId) {
      for (let k = baseIdx + 1; k < sortedSlots.length; k += 1) {
        const cand = sortedSlots[k]
        if (cand.newNode?.parent_id === newParentId || cand.oldNode?.parent_id === oldId) {
          endIdx = k
        } else {
          break
        }
      }
    }
    subtreeEndStreamIdxByOldId.set(oldId, endIdx)
  }

  const stubsBeforeStreamIdx = new Map<number, FullDocumentMoveStub[]>()
  const stubsAfterStreamIdx = new Map<number, FullDocumentMoveStub[]>()
  const stubIdByAlignmentIndex = new Map<number, string>()

  if (sortedSlots.length > 0) {
    let lastNonMovedOldNode: CompactNode | null = null
    for (const oldNode of oldNodes) {
      const slot = oldSlotById.get(oldNode.node_id)
      if (!slot) continue
      const pairedMoved = Boolean(slot.oldNode && slot.newNode && isMovedAlignment(slot.row) && slot.alignmentIndex >= 0)
      if (!pairedMoved) {
        if (nonMovedStreamIdxByOldId.has(oldNode.node_id)) {
          lastNonMovedOldNode = oldNode
        }
        continue
      }

      const stubId = `full-move-stub-${slot.alignmentIndex}`
      stubIdByAlignmentIndex.set(slot.alignmentIndex, stubId)
      const destinationLabel = describeNewPosition(
        slot.newNode!,
        slot.oldNode,
        slot.newPos,
        newNodes,
        newNodesById,
        oldNodesById,
      )
      const stub: FullDocumentMoveStub = {
        id: stubId,
        key: `stub-${slot.alignmentIndex}`,
        targetAlignmentIndex: slot.alignmentIndex,
        previewText: singleLinePreview(oldNode.own_text),
        usesOcr: nodeUsesOcr(oldNode, oldOcrPages),
        destinationLabel,
      }

      if (lastNonMovedOldNode) {
        const prevIdx = nonMovedStreamIdxByOldId.get(lastNonMovedOldNode.node_id)!
        let attachIdx = prevIdx
        if (oldNode.parent_id === lastNonMovedOldNode.node_id) {
          attachIdx = prevIdx
        } else if (oldNode.parent_id !== null && oldNode.parent_id === lastNonMovedOldNode.parent_id) {
          attachIdx = prevIdx
        } else {
          const ancestorOldId = lastNonMovedOldNode.parent_id ?? lastNonMovedOldNode.node_id
          attachIdx = Math.max(prevIdx, subtreeEndStreamIdxByOldId.get(ancestorOldId) ?? prevIdx)
        }
        const list = stubsAfterStreamIdx.get(attachIdx) ?? []
        list.push(stub)
        stubsAfterStreamIdx.set(attachIdx, list)
      } else {
        const list = stubsBeforeStreamIdx.get(0) ?? []
        list.push(stub)
        stubsBeforeStreamIdx.set(0, list)
      }
    }
  }

  const buildMoveLinks = (slot: RawSlot): {
    fromLinks: FullDocumentMoveJump[]
    toLinks: FullDocumentMoveJump[]
  } => {
    const fromLinks: FullDocumentMoveJump[] = []
    const toLinks: FullDocumentMoveJump[] = []
    const seenFrom = new Set<string>()
    const seenTo = new Set<string>()

    const pushFrom = (item: FullDocumentMoveJump) => {
      const sig = `${item.positionLabel}::${item.targetRowIndex ?? ''}::${item.stubId ?? ''}`
      if (!seenFrom.has(sig)) {
        seenFrom.add(sig)
        fromLinks.push(item)
      }
    }
    const pushTo = (item: FullDocumentMoveJump) => {
      const sig = `${item.positionLabel}::${item.targetRowIndex ?? ''}`
      if (!seenTo.has(sig)) {
        seenTo.add(sig)
        toLinks.push(item)
      }
    }

    for (const link of slot.row.moved_text ?? []) {
      if (slot.row.old_node_id !== null && link.from_node_id === slot.row.old_node_id) {
        const targetNode = newNodesById.get(link.to_node_id) ?? null
        const positionLabel = targetNode ? formatNodeShortLabel(targetNode, newNodesById) : 'mục đích'
        const targetRowIndex = alignmentIndexByNewId.get(link.to_node_id) ?? null
        pushTo({
          key: `move-to-${link.to_node_id}`,
          positionLabel,
          targetRowIndex,
        })
      }
      if (slot.row.new_node_id !== null && link.to_node_id === slot.row.new_node_id) {
        const sourceNode = oldNodesById.get(link.from_node_id) ?? null
        const positionLabel = sourceNode ? formatNodeShortLabel(sourceNode, oldNodesById) : 'mục nguồn'
        const targetRowIndex = alignmentIndexByOldId.get(link.from_node_id) ?? null
        pushFrom({
          key: `move-from-${link.from_node_id}`,
          positionLabel,
          targetRowIndex,
        })
      }
    }

    for (const tm of references.incomingTables.get(slot.row.new_node_id ?? '') ?? []) {
      pushFrom({
        key: `tbl-from-${tm.key}`,
        positionLabel: tm.shortLabel,
        targetRowIndex: tm.targetRowIndex,
      })
    }

    for (const link of outgoingTableMoves.get(slot.alignmentIndex) ?? []) {
      pushTo(link)
    }

    if (isMovedAlignment(slot.row) && fromLinks.length === 0 && slot.oldNode) {
      const { label, fallbackRowNodeId } = describeOldPosition(
        slot.oldNode,
        slot.newNode,
        slot.oldPos,
        oldNodes,
        oldNodesById,
        newNodesById,
      )
      const fallbackRowIndex = fallbackRowNodeId
        ? (alignmentIndexByOldId.get(fallbackRowNodeId) ?? null)
        : null
      pushFrom({
        key: `moved-paired-${slot.alignmentIndex}`,
        positionLabel: label,
        targetRowIndex: fallbackRowIndex !== slot.alignmentIndex ? fallbackRowIndex : null,
        stubId: stubIdByAlignmentIndex.get(slot.alignmentIndex),
      })
    }

    return { fromLinks, toLinks }
  }

  // Determine whether new-document pages exist; if all clauses are deleted, track old-document pages
  const hasAnyNewPages = sortedSlots.some((s) => uniqueValidPages(s.newNode).length > 0)
  const textDiffByIndex = new Map<number, InlineTextDiffResult>()
  for (const { row, oldNode, newNode, alignmentIndex } of sortedSlots) {
    const relations = (row.relation_ids ?? []).flatMap((id) => relationsById.get(id) ?? [])
    const tableSlots = tableSlotsByIndex.get(alignmentIndex) ?? []
    const textDiff: InlineTextDiffResult = alignmentIndex < 0
      ? { status: 'unavailable', reason: `${UNALIGNED_CLAUSE_LABEL} cho mục này. Cần kiểm tra thủ công.` }
      : tableNotesByIndex.has(alignmentIndex) ? { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      : buildInlineTextDiff(row, oldNode, newNode, relations, tableSlots)
    textDiffByIndex.set(alignmentIndex, textDiff)
  }

  // A split placement consumes source text at one clause and renders its
  // card at another. Keep both versions local if either end cannot use it.
  const moveNeighbors = new Map<number, Set<number>>()
  for (const { source, target, valid } of candidates) {
    if (!valid || source === target) continue
    for (const [from, to] of [[source, target], [target, source]]) {
      const neighbors = moveNeighbors.get(from) ?? new Set<number>()
      neighbors.add(to)
      moveNeighbors.set(from, neighbors)
    }
  }
  const unavailable = [...textDiffByIndex].filter(([, diff]) => diff.status === 'unavailable').map(([index]) => index)
  for (const index of unavailable) {
    for (const neighbor of moveNeighbors.get(index) ?? []) {
      if (textDiffByIndex.get(neighbor)?.status !== 'ready') continue
      textDiffByIndex.set(neighbor, { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE })
      unavailable.push(neighbor)
    }
  }

  let currentPage: number | null = null

  const entries: FullDocumentEntry[] = sortedSlots.map((slot, streamIdx) => {
    const { row, oldNode, newNode, alignmentIndex } = slot
    const missingAlignment = alignmentIndex < 0
    const tableSlots = tableSlotsByIndex.get(alignmentIndex) ?? []
    const tableNotes = [...(tableNotesByIndex.get(alignmentIndex) ?? [])]
    const relations = (row.relation_ids ?? []).flatMap((id) => relationsById.get(id) ?? [])
    const textDiff = textDiffByIndex.get(alignmentIndex)!

    const flowPages = hasAnyNewPages ? uniqueValidPages(newNode) : uniqueValidPages(oldNode)
    const pagesBefore: number[] = []
    const pagesAfter: number[] = []

    if (flowPages.length > 0) {
      const firstPage = flowPages[0]
      if (firstPage !== currentPage) {
        pagesBefore.push(firstPage)
        currentPage = firstPage
      }
      for (let pIdx = 1; pIdx < flowPages.length; pIdx += 1) {
        const nextP = flowPages[pIdx]
        if (nextP !== currentPage) {
          pagesAfter.push(nextP)
          currentPage = nextP
        }
      }
    }

    const heading = row.old_node_id || row.new_node_id
      ? treeNodeLabels(row, alignmentIndex >= 0 ? alignmentIndex : streamIdx, oldNode, newNode).heading
      : nodeTypeLabel(row.node_type)

    const { fromLinks, toLinks } = buildMoveLinks(slot)
    const moveStubsBefore = stubsBeforeStreamIdx.get(streamIdx) ?? []
    const moveStubsAfter = stubsAfterStreamIdx.get(streamIdx) ?? []

    const allTextSegmentsExactMoved =
      textDiff.status === 'ready'
      && textDiff.segments.some((seg) => seg.tableSlot === undefined && seg.relationMark === 'move')
      && textDiff.segments.every(
        (seg) =>
          seg.tableSlot !== undefined
          || seg.relationMark === 'move'
          || !(seg.newText ?? seg.oldText ?? seg.text ?? '').trim(),
      )
    const isTableOnlyMoveSource =
      oldNode !== null
      && newNode === null
      && toLinks.length > 0
      && tableSlots.length > 0
      && textDiff.status === 'ready'
      && textDiff.segments.every((seg) => seg.tableSlot !== undefined || !(seg.oldText ?? '').trim())
    const isMoveSourceStub =
      (oldNode !== null && newNode === null && allTextSegmentsExactMoved)
      || isTableOnlyMoveSource
    const isTableOnlyMovedDestination =
      oldNode === null
      && newNode !== null
      && (references.incomingTables.get(row.new_node_id ?? '')?.length ?? 0) > 0
      && textDiff.status === 'ready'
      && textDiff.segments.every((seg) => seg.tableSlot !== undefined)
    const isMovedBlock =
      !isMoveSourceStub
      && (
        isMovedAlignment(row)
        || (oldNode === null && newNode !== null && allTextSegmentsExactMoved)
        || isTableOnlyMovedDestination
      )
    const clauseWarnings = buildClauseWarnings(
      row,
      oldNode,
      newNode,
      relations,
      result,
      tableSlots,
      tableNotes,
      missingAlignment,
    )
    const hasChange =
      rowHasVisibleChange(row)
      || Boolean(row.table_diffs?.length)
      || isMovedBlock
      || isMoveSourceStub
      || fromLinks.length > 0
      || toLinks.length > 0

    let gutterMark: FullDocumentGutterMark = ''
    if (missingAlignment) {
      gutterMark = '?'
    } else if (isMovedBlock || isMoveSourceStub) {
      gutterMark = '↔'
    } else if (row.category === 'DELETED') {
      gutterMark = '-'
    } else if (row.category === 'ADDED') {
      gutterMark = '+'
    } else if (hasChange) {
      gutterMark = '~'
    }

    const usesOcr = rowUsesOcr(row)
    const scan = result.scan_ocr
    const provenance = scan ? {
      old: oldNode ? scanSourceEvidence(scan.old, oldNode) : undefined,
      new: newNode ? scanSourceEvidence(scan.new, newNode) : undefined,
    } : undefined
    const hasScanReview = provenance && [...(provenance.old ?? []), ...(provenance.new ?? [])].some(
      ({ fallback, excerpts, warnings, failedWarnings }) => fallback || warnings.length || failedWarnings.length || excerpts.some(({ kind }) => kind !== 'PDF_TEXT'),
    )
    const collapsible =
      !missingAlignment
      && row.category === 'UNCHANGED'
      && !hasChange
      && !usesOcr
      && !hasScanReview
      && clauseWarnings.length === 0
      && !isMovedBlock
      && !isMoveSourceStub
      && moveStubsBefore.length === 0
      && moveStubsAfter.length === 0
      && oldNode !== null
      && newNode !== null
      && oldNode.own_text === newNode.own_text

    return {
      key: alignmentIndex >= 0
        ? `align-${alignmentIndex}`
        : `orphan-${oldNode?.node_id ?? ''}-${newNode?.node_id ?? ''}-${streamIdx}`,
      alignmentIndex,
      row,
      oldNode,
      newNode,
      heading,
      missingAlignment,
      isArticle: row.node_type === 'ARTICLE',
      hasChange,
      gutterMark,
      isMovedBlock,
      isMoveSourceStub,
      clauseWarnings,
      usesOcr,
      provenance,
      ocrFlowPages: scan ? [] : flowPages.filter((page) => (hasAnyNewPages ? newOcrPages : oldOcrPages).has(page)),
      moveFromLinks: fromLinks,
      moveToLinks: toLinks,
      moveStubsBefore,
      moveStubsAfter,
      collapsible,
      pagesBefore,
      pagesAfter,
      spanningPages: flowPages,
      textDiff,
      tableSlots,
      tableNotes,
      fallbackOld: textDiff.status === 'unavailable' ? fallbackParts(oldNode) : [],
      fallbackNew: textDiff.status === 'unavailable' ? fallbackParts(newNode) : [],
    }
  })

  return entries
}

export function groupFullDocumentStream(
  entries: FullDocumentEntry[],
  options?: FullDocumentStreamOptions,
): FullDocumentStreamItem[] {
  const contextSize = options?.contextSize ?? 2
  const minCollapseRun = options?.minCollapseRun ?? 2
  const changesOnly = options?.changesOnly ?? false
  const expandedGroupStarts = options?.expandedGroupStarts
  const forceVisibleIdx = options?.forceVisibleAlignmentIndex ?? null

  if (entries.length === 0) return []

  const items: FullDocumentStreamItem[] = []
  let currentPage: number | null = null

  const emitEntryWithPages = (entry: FullDocumentEntry, entryIndex: number) => {
    const pages = entry.spanningPages
    if (pages.length > 0 && pages[0] !== currentPage) {
      items.push({ kind: 'page', page: pages[0], key: `p-before-${entry.key}-${pages[0]}`, usesOcr: entry.ocrFlowPages.includes(pages[0]) })
      currentPage = pages[0]
    }
    for (const stub of entry.moveStubsBefore) {
      items.push({ kind: 'stub', stub })
    }
    items.push({ kind: 'entry', entry, entryIndex })
    for (const stub of entry.moveStubsAfter) {
      items.push({ kind: 'stub', stub })
    }
    for (let pIdx = 1; pIdx < pages.length; pIdx += 1) {
      const nextP = pages[pIdx]
      if (nextP !== currentPage) {
        items.push({ kind: 'page', page: nextP, key: `p-after-${entry.key}-${nextP}`, usesOcr: entry.ocrFlowPages.includes(nextP) })
        currentPage = nextP
      }
    }
  }

  if (changesOnly) {
    entries.forEach((entry, idx) => {
      if (!entry.collapsible) {
        emitEntryWithPages(entry, idx)
      }
    })
    return items
  }

  const hasAnyAnchor = entries.some((entry) => !entry.collapsible)
  if (!hasAnyAnchor) {
    entries.forEach((entry, idx) => emitEntryWithPages(entry, idx))
    return items
  }

  const keepVisible = new Array<boolean>(entries.length).fill(false)
  entries.forEach((entry, idx) => {
    if (!entry.collapsible) {
      const low = Math.max(0, idx - contextSize)
      const high = Math.min(entries.length - 1, idx + contextSize)
      for (let k = low; k <= high; k += 1) {
        keepVisible[k] = true
      }
    }
  })

  let cursor = 0
  while (cursor < entries.length) {
    if (keepVisible[cursor]) {
      emitEntryWithPages(entries[cursor], cursor)
      cursor += 1
      continue
    }

    let runEnd = cursor + 1
    while (runEnd < entries.length && !keepVisible[runEnd]) {
      runEnd += 1
    }
    const runCount = runEnd - cursor
    const containsForced =
      forceVisibleIdx !== null
      && entries.slice(cursor, runEnd).some((e) => e.alignmentIndex === forceVisibleIdx)
    const isExpanded = Boolean(expandedGroupStarts?.has(cursor)) || containsForced

    if (runCount < minCollapseRun || isExpanded) {
      for (let k = cursor; k < runEnd; k += 1) {
        emitEntryWithPages(entries[k], k)
      }
    } else {
      items.push({
        kind: 'collapsed',
        key: `collapse-${cursor}`,
        startIndex: cursor,
        endIndex: runEnd,
        count: runCount,
      })
    }
    cursor = runEnd
  }

  return items
}
