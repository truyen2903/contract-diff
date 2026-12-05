import { codePointToUtf16Offsets, rowHasVisibleChange } from './evidence'
import { buildInlineTextDiff, INLINE_UNAVAILABLE_MESSAGE, validateTableDiffSpans, type InlineTablePlacement, type InlineTextDiffResult } from './inlineDiff'
import {
  effectiveRowReviewItems,
  formatNodeShortLabel,
  indexClauseReferences,
  movedTextItemsForRow,
  nodeTypeLabel,
  reasonLabel,
  resolveTableNewNode,
  resolveTableNewNodeId,
  shouldShowRowReview,
  treeNodeLabels,
} from './semanticStage'
import { buildTableViews, preservesTableRowLayout, tableDisplaySpan, type TableView } from './tableDiff'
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

export interface FullDocumentMoveBadge {
  key: string
  text: string
  shortLabel: string | null
  targetRowIndex: number | null
}

interface FullDocumentTableSlot extends InlineTablePlacement {
  view: TableView | null
}

export interface FullDocumentFallbackPart {
  text?: string
  tableSlot?: number
}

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
  showReview: boolean
  reviewItems: string[]
  nodeNotes: string[]
  pagesBefore: number[]
  pagesAfter: number[]
  spanningPages: number[]
  oldPagesNote: string | null
  sourcePagesLabel: string
  moveBadges: FullDocumentMoveBadge[]
  textDiff: InlineTextDiffResult
  tableSlots: FullDocumentTableSlot[]
  tableNotes: string[]
  fallbackOld: FullDocumentFallbackPart[]
  fallbackNew: FullDocumentFallbackPart[]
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

function computeSourcePagesLabel(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  newNodesById: Map<string, CompactNode>,
): string {
  const nodes: CompactNode[] = []
  if (oldNode) nodes.push(oldNode)
  if (newNode) nodes.push(newNode)
  for (const td of row.table_diffs ?? []) {
    const resolvedId = resolveTableNewNodeId(td, row)
    const extra = resolvedId ? newNodesById.get(resolvedId) : undefined
    if (extra && !nodes.includes(extra)) nodes.push(extra)
  }
  const pages = [...new Set(nodes.flatMap(uniqueValidPages))]
  return pages.length ? `Nguồn trang ${pages.join(', ')}` : 'Nguồn trang chưa có'
}

function buildNodeNotes(
  row: AlignmentRow,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  newNodesById: Map<string, CompactNode>,
): string[] {
  const seen = new Set<string>()
  const notes: string[] = []
  const push = (msg: string) => {
    if (!seen.has(msg)) {
      seen.add(msg)
      notes.push(msg)
    }
  }
  const nodes: CompactNode[] = []
  if (oldNode) nodes.push(oldNode)
  if (newNode) nodes.push(newNode)
  for (const td of row.table_diffs ?? []) {
    const resolved = resolveTableNewNode(td, row, newNodesById, newNode)
    if (resolved && !nodes.includes(resolved)) nodes.push(resolved)
  }
  if (nodes.some((n) => !n.raw_offsets_exact || n.source_segments.some((s) => !s.raw_exact))) {
    push('Tham chiếu theo vùng nguồn')
  }
  for (const n of nodes) {
    for (const w of n.warnings ?? []) push(reasonLabel(w))
  }
  return notes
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

function isMoved(row: AlignmentRow): boolean {
  return row.category === 'MOVED' || row.category === 'MOVED_AND_MODIFIED' || Boolean(row.change_types?.includes('MOVED'))
}

function fallbackParts(
  node: CompactNode | null, slots: FullDocumentTableSlot[], side: 'old' | 'new',
): FullDocumentFallbackPart[] {
  if (!node) return []
  const spans = slots.flatMap((slot, tableSlot) => {
    const span = side === 'old' ? slot.oldSpan : slot.newSpan
    return span ? [{ span, tableSlot }] : []
  }).sort((a, b) => a.span.start - b.span.start)
  if (!spans.length) return [{ text: node.own_text }]
  const offsets = codePointToUtf16Offsets(node.own_text)
  const parts: FullDocumentFallbackPart[] = []
  let cursor = 0
  for (const { span, tableSlot } of spans) {
    if (span.start > cursor) parts.push({ text: node.own_text.slice(offsets[cursor], offsets[span.start]) })
    if (side === 'new') parts.push({ tableSlot })
    cursor = span.end
  }
  if (cursor < offsets.length - 1) parts.push({ text: node.own_text.slice(offsets[cursor]) })
  return parts
}

export function buildFullDocumentEntries(result: StructuredResult): FullDocumentEntry[] {
  const references = indexClauseReferences(result)
  const { oldNodes: oldNodesById, newNodes: newNodesById, oldRows: alignmentIndexByOldId } = references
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
      if (!isMoved(slot.row)) previousStationary = slot.newPos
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
    valid: boolean
  }
  const candidates: TableCandidate[] = []
  const tableMoves = new Map<number, FullDocumentMoveBadge[]>()
  for (const slot of rawSlots) {
    const { row, oldNode, newNode, alignmentIndex } = slot
    const tables = row.table_diffs ?? []
    const views = buildTableViews(tables, oldNode, newNode, { row, references })
    tables.forEach((table, i) => {
      const view = views[i]
      const resolvedNew = resolveTableNewNode(table, row, newNodesById, newNode)
      const target = view.movedTo ? view.movedTo.rowIndex ?? -1 : alignmentIndex
      if (view.movedTo) {
        const links = tableMoves.get(alignmentIndex) ?? []
        links.push({
          key: `table-to-${i}`, text: view.movedTo.text, shortLabel: view.movedTo.shortLabel,
          targetRowIndex: view.movedTo.rowIndex,
        })
        tableMoves.set(alignmentIndex, links)
      }
      const canProject = Boolean(oldNode && resolvedNew && target >= 0 && !view.warning
        && validateTableDiffSpans(table, oldNode, resolvedNew, true) === null
        && preservesTableRowLayout(table, oldNode, resolvedNew))
      const oldSpan = oldNode && canProject ? tableDisplaySpan(table, view, oldNode, 'old') : null
      const newSpan = resolvedNew && canProject ? tableDisplaySpan(table, view, resolvedNew, 'new') : null
      candidates.push({ source: alignmentIndex, target, view, oldSpan, newSpan, valid: Boolean(oldSpan && newSpan) })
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
  for (const { source, target, view, oldSpan, newSpan, valid } of candidates) {
    if (valid) {
      if (source !== target) addTableSlot(source, { oldSpan, newSpan: null, view: null })
      addTableSlot(target, { oldSpan: source === target ? oldSpan : null, newSpan, view: { ...view, movedTo: null } })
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

  const buildMoveBadges = (slot: RawSlot): FullDocumentMoveBadge[] => {
    const badges: FullDocumentMoveBadge[] = []
    const seen = new Set<string>()
    const pushBadge = (b: FullDocumentMoveBadge) => {
      const sig = `${b.text}::${b.targetRowIndex ?? ''}`
      if (!seen.has(sig)) {
        seen.add(sig)
        badges.push(b)
      }
    }

    for (const m of movedTextItemsForRow(slot.row, result, references)) {
      pushBadge({
        key: m.key,
        text: m.text,
        shortLabel: m.shortLabel,
        targetRowIndex: m.targetRowIndex,
      })
    }
    for (const tm of references.incomingTables.get(slot.row.new_node_id ?? '') ?? []) {
      pushBadge({
        key: tm.key,
        text: tm.text,
        shortLabel: tm.shortLabel,
        targetRowIndex: tm.targetRowIndex,
      })
    }

    for (const link of tableMoves.get(slot.alignmentIndex) ?? []) pushBadge(link)

    if (isMoved(slot.row) && badges.length === 0 && slot.oldNode) {
      // Derive jump link to old parent article or previous old-document neighbor
      let refOldNode: CompactNode | null = null
      let refRowIndex: number | null = null
      let relationPhrase = 'Đã chuyển từ'

      if (slot.oldNode.parent_id && slot.oldNode.parent_id !== slot.newNode?.parent_id) {
        const oldParent = oldNodesById.get(slot.oldNode.parent_id) ?? null
        const pIdx = alignmentIndexByOldId.get(slot.oldNode.parent_id)
        if (oldParent && pIdx !== undefined && pIdx !== slot.alignmentIndex) {
          refOldNode = oldParent
          refRowIndex = pIdx
          relationPhrase = 'Đã chuyển từ'
        }
      }

      if (!refOldNode && slot.oldPos !== null) {
        for (let step = slot.oldPos - 1; step >= 0; step -= 1) {
          const cand = result.old_document.nodes[step]
          const cIdx = cand ? alignmentIndexByOldId.get(cand.node_id) : undefined
          if (cand && cIdx !== undefined && cIdx !== slot.alignmentIndex) {
            refOldNode = cand
            refRowIndex = cIdx
            relationPhrase = 'Đã chuyển vị trí (trước đây sau'
            break
          }
        }
        if (!refOldNode) {
          for (let step = slot.oldPos + 1; step < result.old_document.nodes.length; step += 1) {
            const cand = result.old_document.nodes[step]
            const cIdx = cand ? alignmentIndexByOldId.get(cand.node_id) : undefined
            if (cand && cIdx !== undefined && cIdx !== slot.alignmentIndex) {
              refOldNode = cand
              refRowIndex = cIdx
              relationPhrase = 'Đã chuyển vị trí (trước đây trước'
              break
            }
          }
        }
      }

      if (refOldNode) {
        const shortLabel = formatNodeShortLabel(refOldNode, oldNodesById)
        const text = relationPhrase.includes('(')
          ? `${relationPhrase} ${shortLabel})`
          : `${relationPhrase} ${shortLabel}`
        pushBadge({
          key: `moved-ctx-${slot.alignmentIndex}`,
          text,
          shortLabel,
          targetRowIndex: refRowIndex,
        })
      } else {
        pushBadge({
          key: `moved-plain-${slot.alignmentIndex}`,
          text: 'Đã chuyển vị trí trong tài liệu',
          shortLabel: null,
          targetRowIndex: null,
        })
      }
    }

    return badges
  }

  // Determine whether new-document pages exist; if all clauses are deleted, track old-document pages
  const hasAnyNewPages = sortedSlots.some((s) => uniqueValidPages(s.newNode).length > 0)
  let currentPage: number | null = null

  const entries: FullDocumentEntry[] = sortedSlots.map((slot, streamIdx) => {
    const { row, oldNode, newNode, alignmentIndex } = slot
    const missingAlignment = alignmentIndex < 0
    const tableSlots = tableSlotsByIndex.get(alignmentIndex) ?? []
    const tableNotes = [...(tableNotesByIndex.get(alignmentIndex) ?? [])]
    const relations = (row.relation_ids ?? []).flatMap((id) => relationsById.get(id) ?? [])
    const textDiff: InlineTextDiffResult = missingAlignment
      ? { status: 'unavailable', reason: `${UNALIGNED_CLAUSE_LABEL} cho mục này. Cần kiểm tra thủ công.` }
      : tableNotes.length ? { status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE }
      : buildInlineTextDiff(row, oldNode, newNode, relations, tableSlots)
    const showReview = missingAlignment || shouldShowRowReview(row, result)
    const rawReview = showReview ? effectiveRowReviewItems(row, result) : []
    const tableHasColAmbig = (row.table_diffs ?? []).some((td) =>
      (td.warnings ?? []).includes('COLUMN_ALIGNMENT_AMBIGUOUS'),
    )
    const filteredReview = tableHasColAmbig && rawReview.length > 1
      ? rawReview.filter((c) => c !== 'COLUMN_ALIGNMENT_AMBIGUOUS')
      : rawReview

    const flowPages = hasAnyNewPages ? uniqueValidPages(newNode) : uniqueValidPages(oldNode)
    const oldPages = uniqueValidPages(oldNode)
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

    let oldPagesNote: string | null = null
    if ((!newNode && oldPages.length > 0 && hasAnyNewPages)
      || (newNode && oldPages.length > 1 && oldPages.join(',') !== flowPages.join(','))) {
      oldPagesNote = `Bản cũ · Trang ${oldPages.join(', ')}`
    }

    const heading = row.old_node_id || row.new_node_id
      ? treeNodeLabels(row, alignmentIndex >= 0 ? alignmentIndex : streamIdx, oldNode, newNode).heading
      : nodeTypeLabel(row.node_type)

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
      hasChange: rowHasVisibleChange(row) || Boolean(row.table_diffs?.length),
      showReview,
      reviewItems: filteredReview.map(reasonLabel),
      nodeNotes: buildNodeNotes(row, oldNode, newNode, newNodesById),
      pagesBefore,
      pagesAfter,
      spanningPages: flowPages,
      oldPagesNote,
      sourcePagesLabel: computeSourcePagesLabel(row, oldNode, newNode, newNodesById),
      moveBadges: buildMoveBadges(slot),
      textDiff,
      tableSlots,
      tableNotes,
      fallbackOld: textDiff.status === 'unavailable' ? fallbackParts(oldNode, tableSlots, 'old') : [],
      fallbackNew: textDiff.status === 'unavailable' ? fallbackParts(newNode, tableSlots, 'new') : [],
    }
  })

  return entries
}
