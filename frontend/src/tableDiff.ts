import { codePointToUtf16Offsets } from './evidence'
import { formatNodeLocation, formatNodeShortLabel, indexClauseReferences, priorityLabel, reasonLabel, resolveTableNewNode, shouldShowRowReview } from './semanticStage'
import type { AlignmentRow, CompactNode, ReviewPriority, Span, StructuredResult, TableCellDiff, TableColumnMapping, TableDiffResult, TableGrid, TableGridCell, TableRowDiff, WordChange } from './types'

export interface TableChip {
  code: string
  label: string
  tone: string
}

interface Values {
  oldText: string | null
  newText: string | null
  changed: boolean
}

export interface TableDiffCellView extends Values {
  chips: TableChip[]
  requiresFallback?: boolean
  wordChanges?: WordChange[]
  oldSpan?: Span | null
  newSpan?: Span | null
  hasContinuations?: boolean
}

const rowStatusLabels: Record<TableRowDiff['status'], string> = {
  ADDED: 'Đã thêm',
  DELETED: 'Đã xóa',
  MODIFIED: 'Đã sửa',
  UNCHANGED: 'Không đổi',
  MOVED: 'Đã chuyển',
  MOVED_AND_MODIFIED: 'Đã chuyển và sửa',
}

const tableWarnings = {
  REFUSED_IRREGULAR: 'Không thể đối chiếu đầy đủ vì cấu trúc bảng không đều. Cần kiểm tra thủ công.',
  INCOMPLETE_BUDGET: 'Đối chiếu bảng chưa hoàn tất do giới hạn xử lý. Cần kiểm tra thủ công.',
}

const numberWarning = 'UNEXPLAINED_NUMBER_CHANGE'
const numericSignals = new Set(['MONEY_CHANGE', 'DATE_DURATION_CHANGE', 'PERCENTAGE_CHANGE'])

function chip(code: string, label: string, tone = code.toLowerCase()): TableChip {
  return { code, label, tone }
}

function reviewChips({ review_priority, needs_review, warnings }: {
  review_priority?: ReviewPriority
  needs_review?: boolean
  warnings?: string[]
}): TableChip[] {
  const chips: TableChip[] = []
  if (review_priority === 'HIGH' || review_priority === 'CRITICAL') {
    chips.push(chip(review_priority, `Ưu tiên ${priorityLabel(review_priority)}`))
  }
  if (needs_review) chips.push(chip('NEEDS_REVIEW', 'Cần xem lại', 'high'))
  for (const warning of new Set(warnings ?? [])) {
    chips.push(chip(warning, reasonLabel(warning), 'high'))
  }
  return chips
}

function indexLabel(index: number | null | undefined) {
  return index == null ? '—' : String(index + 1)
}

function spanKey(span: Span) {
  return `${span.start}:${span.end}`
}

function spanReader(node: CompactNode | null) {
  const text = node?.own_text ?? ''
  const offsets = codePointToUtf16Offsets(text)

  return (span: Span | null | undefined, continuations?: Span[]): string | null => {
    const parts = [span, ...(continuations ?? [])].flatMap((part) => {
      if (!part || !Number.isInteger(part.start) || !Number.isInteger(part.end)
        || part.start < 0 || part.end < part.start || part.end >= offsets.length) return []
      return [text.slice(offsets[part.start], offsets[part.end])]
    })
    return parts.length ? parts.join('\n') : null
  }
}

function gridRows(grid: TableGrid | undefined, hasHeader: boolean) {
  const rowsBySpan = new Map((grid?.rows ?? []).filter((row) => row.span).map((row) => [spanKey(row.span), row]))
  const rowsByIndex = new Map((grid?.rows ?? []).map((row) => [row.row_index, row]))
  return (span: Span | null | undefined, index: number | null | undefined) => {
    const row = span ? rowsBySpan.get(spanKey(span)) : !hasHeader && index != null ? rowsByIndex.get(index) : undefined
    return { span: span ?? row?.span, cells: new Map((row?.cells ?? []).map((cell) => [cell.col_index, cell])) }
  }
}

function columnMappings(table: TableDiffResult, rows: TableRowDiff[]) {
  const columns = (table.columns ?? []).map((column) => ({ ...column }))
  const oldColumns = new Map(columns.filter((column) => column.old_col != null).map((column) => [column.old_col, column]))
  const newColumns = new Map(columns.filter((column) => column.new_col != null).map((column) => [column.new_col, column]))
  const mappingByDiff = new Map<TableCellDiff, TableColumnMapping>()
  for (const row of rows) {
    for (const diff of row.cell_diffs ?? []) {
      const oldCol = diff.col_index_old ?? null
      const newCol = diff.col_index_new ?? null
      let column = newColumns.get(newCol) ?? oldColumns.get(oldCol)
      if (!column) {
        column = {
          old_col: oldCol,
          new_col: newCol,
          old_header: diff.column_header,
          new_header: diff.column_header,
          status: 'MATCHED',
        }
        columns.push(column)
        if (oldCol != null) oldColumns.set(oldCol, column)
        if (newCol != null) newColumns.set(newCol, column)
      }
      if (!column.old_header && !column.new_header && diff.column_header) {
        column.old_header = diff.column_header
        column.new_header = diff.column_header
      }
      mappingByDiff.set(diff, column)
    }
  }
  return { columns, mappingByDiff, oldColumns, newColumns }
}

function columnView(column: TableColumnMapping) {
  const oldText = column.status === 'ADDED' ? null : column.old_header ?? null
  const newText = column.status === 'DELETED' ? null : column.new_header ?? null
  const renamed = column.old_col != null && column.new_col != null && oldText !== newText
    && column.status !== 'ADDED' && column.status !== 'DELETED'
  const chips: TableChip[] = []
  if (column.status === 'ADDED') chips.push(chip('ADDED', 'Cột đã thêm'))
  if (column.status === 'DELETED') chips.push(chip('DELETED', 'Cột đã xóa'))
  if (column.status === 'MOVED') chips.push(chip('REORDERED', 'Cột đổi vị trí', 'moved'))
  if (renamed) chips.push(chip('MODIFIED', 'Tiêu đề đã sửa'))
  return {
    status: column.status,
    label: `Cột ${indexLabel(column.new_col ?? column.old_col)}`,
    values: { oldText, newText, changed: renamed || column.status === 'ADDED' || column.status === 'DELETED' },
    chips,
    mapping: column.old_col != null && column.new_col != null && column.old_col !== column.new_col
      ? `Cột cũ ${indexLabel(column.old_col)} → mới ${indexLabel(column.new_col)}` : null,
  }
}

function cellView(oldText: string | null, newText: string | null, diff?: TableCellDiff, oneSided = false): TableDiffCellView {
  const bothSides = oldText != null && newText != null
  const hasText = oldText != null || newText != null
  const lexical = (text: string) => text.replace(/\s+/gu, ' ').trim()
  const joinWrappedToken = (text: string) => text.replace(/(\S[-/])[^\S\n]*\n[^\S\n]*(?=\S)/gu, '$1')
  const rewrapped = bothSides && (oldText.includes('\n') || newText.includes('\n'))
    && (lexical(oldText) === lexical(newText) || lexical(joinWrappedToken(oldText)) === lexical(joinWrappedToken(newText)))
  const differs = hasText && oldText !== newText && !rewrapped
  const requiresFallback = differs && bothSides && !oneSided && !diff
  const changed = differs && !requiresFallback && (bothSides || oneSided || Boolean(diff?.word_changes?.length))
  const chips = diff ? reviewChips(diff) : []
  const numbers = (text: string) => (text.match(/[+−-]?\d+(?:[.,]\d+)*/g) ?? []).join(' ')
  if (!diff?.warnings?.includes(numberWarning)
    && (diff?.entity_deltas?.some((delta) => delta.is_value_changed && numericSignals.has(delta.signal_type))
      || (changed && bothSides && numbers(oldText) !== numbers(newText)))) {
    chips.push(chip('NUMBER_CHANGE', 'Số liệu thay đổi', 'high'))
  }
  const hasContinuations = Boolean(diff?.old_continuation_spans?.length || diff?.new_continuation_spans?.length)
  return {
    oldText,
    newText,
    changed,
    chips,
    requiresFallback,
    ...(diff?.word_changes?.length ? { wordChanges: diff.word_changes } : {}),
    ...(diff ? { oldSpan: diff.old_span, newSpan: diff.new_span, hasContinuations } : {}),
  }
}

export interface TableDiffContext {
  row?: (Pick<AlignmentRow, 'old_node_id' | 'new_node_id'> & Partial<Pick<AlignmentRow, 'warnings' | 'review_reasons'>>) | null
  result?: Pick<StructuredResult, 'old_document' | 'new_document' | 'alignments'> | null
  references?: ReturnType<typeof indexClauseReferences>
}

export interface TableMovedTarget {
  nodeId: string
  label: string
  shortLabel: string
  text: string
  rowIndex: number | null
}

function extractGridCaption(node: CompactNode | null, grid: TableGrid | undefined): string | null {
  if (!node || !grid?.span || grid.span.start <= 0) return null
  const offsets = codePointToUtf16Offsets(node.own_text)
  if (grid.span.start >= offsets.length) return null
  const prefix = node.own_text.slice(0, offsets[grid.span.start])
  const lines = prefix.split('\n').map((l) => l.trim()).filter(Boolean)
  const lastLine = lines.at(-1)
  if (!lastLine || lastLine.includes('|') || lastLine.includes('\t')) return null
  const cleaned = lastLine.replace(/[:：]\s*$/u, '').trim()
  if (!cleaned || cleaned.length > 80) return null
  if (/^(?:bảng|biểu|phụ lục|danh mục)\b/iu.test(cleaned)) return cleaned
  if (lines.length === 1 && !/[.;!?]$/u.test(cleaned) && cleaned.length <= 60) return cleaned
  return null
}

function deriveTableTitle(
  tableIndex: number,
  oldNode: CompactNode | null,
  resolvedNewNode: CompactNode | null,
  oldGrid: TableGrid | undefined,
  newGrid: TableGrid | undefined,
  oldNodesById: Map<string, CompactNode> | null,
  newNodesById: Map<string, CompactNode> | null,
): string {
  const posLabel = `Bảng #${tableIndex + 1}`
  const caption = extractGridCaption(resolvedNewNode, newGrid) ?? extractGridCaption(oldNode, oldGrid)
  const primaryNode = resolvedNewNode ?? oldNode
  const lookup = primaryNode === resolvedNewNode ? newNodesById : oldNodesById

  if (caption) {
    if (/^bảng\b/iu.test(caption)) {
      return `${posLabel} — ${caption}`
    }
    return `${posLabel} — ${caption}`
  }

  if (primaryNode) {
    if (primaryNode.node_type === 'TABLE') {
      const tableTitle = primaryNode.title || primaryNode.number_label || primaryNode.section_context
      if (tableTitle && !/^bảng\s*#?\d+$/iu.test(tableTitle.trim())) {
        return `${posLabel} — ${tableTitle}`
      }
      const parent = primaryNode.parent_id ? lookup?.get(primaryNode.parent_id) ?? null : null
      if (parent) {
        return `${posLabel} — ${formatNodeLocation(parent, lookup)}`
      }
    } else {
      const loc = formatNodeLocation(primaryNode, lookup)
      // "Đoạn văn" is the label of any unnumbered paragraph: it names nothing.
      if (loc && loc !== 'Bảng' && loc !== 'Đoạn văn') {
        return `${posLabel} — ${loc}`
      }
    }
  }

  return posLabel
}

function shortSummaryValue(value: string | null | undefined): string {
  const normalized = (value ?? '').trim().replace(/\s+/gu, ' ')
  if (!normalized) return 'trống'
  return normalized.length > 42 ? `${normalized.slice(0, 41).trimEnd()}…` : normalized
}

function buildTableSummary(
  columns: ReturnType<typeof columnView>[],
  rows: {
    key: string | null
    rawStatus: TableRowDiff['status']
    cells: TableDiffCellView[]
    fallback: TableDiffCellView
  }[],
): string | null {
  interface ChangedCellDetail {
    rowKey: string | null
    colHeader: string | null
    oldText: string | null
    newText: string | null
  }

  const changedCells: ChangedCellDetail[] = []
  let addedRowCount = 0
  let deletedRowCount = 0
  let movedRowCount = 0
  let singleAddedKey: string | null = null
  let singleDeletedKey: string | null = null

  for (const r of rows) {
    if (r.rawStatus === 'ADDED') {
      addedRowCount += 1
      singleAddedKey = r.key || r.cells[0]?.newText || null
      continue
    }
    if (r.rawStatus === 'DELETED') {
      deletedRowCount += 1
      singleDeletedKey = r.key || r.cells[0]?.oldText || null
      continue
    }
    if (r.rawStatus === 'MOVED' || r.rawStatus === 'MOVED_AND_MODIFIED') {
      movedRowCount += 1
    }

    let rowAddedCell = false
    for (let cIdx = 0; cIdx < r.cells.length; cIdx += 1) {
      const col = columns[cIdx]
      const cell = r.cells[cIdx]
      if (!cell?.changed) continue
      if (col && (col.status === 'ADDED' || col.status === 'DELETED')) continue
      const colHeader = col ? (col.values.newText ?? col.values.oldText ?? null) : null
      const fallbackRowKey = cIdx > 0 ? (r.cells[0]?.newText ?? r.cells[0]?.oldText ?? null) : null
      const rowKey = r.key ?? fallbackRowKey
      changedCells.push({
        rowKey,
        colHeader,
        oldText: cell.oldText,
        newText: cell.newText,
      })
      rowAddedCell = true
    }

    if (!rowAddedCell && r.fallback.changed) {
      changedCells.push({
        rowKey: r.key,
        colHeader: null,
        oldText: r.fallback.oldText,
        newText: r.fallback.newText,
      })
    }
  }

  const addedCols = columns.filter((c) => c.status === 'ADDED').length
  const deletedCols = columns.filter((c) => c.status === 'DELETED').length
  const movedCols = columns.filter((c) => c.status === 'MOVED').length
  const renamedCols = columns.filter(
    (c) => c.status !== 'ADDED' && c.status !== 'DELETED' && c.values.changed,
  ).length

  const describeCell = (item: ChangedCellDetail): string => {
    const cleanHeader = item.colHeader ? shortSummaryValue(item.colHeader) : null
    const cleanKey = item.rowKey ? shortSummaryValue(item.rowKey) : null
    let subject: string
    if (cleanHeader && cleanKey && cleanHeader !== cleanKey) {
      subject = `${cleanHeader} của '${cleanKey}'`
    } else if (cleanHeader) {
      subject = cleanHeader
    } else if (cleanKey) {
      subject = `'${cleanKey}'`
    } else {
      subject = 'giá trị'
    }
    return `${subject} từ ${shortSummaryValue(item.oldText)} thành ${shortSummaryValue(item.newText)}`
  }

  const hasStructuralChanges =
    addedRowCount > 0
    || deletedRowCount > 0
    || movedRowCount > 0
    || addedCols > 0
    || deletedCols > 0
    || movedCols > 0
    || renamedCols > 0

  if (!hasStructuralChanges && changedCells.length === 1) {
    return `1 ô đổi: ${describeCell(changedCells[0])}`
  }

  if (!hasStructuralChanges && changedCells.length > 1) {
    return `${changedCells.length} ô đổi: ${describeCell(changedCells[0])}${changedCells.length > 1 ? ` và ${changedCells.length - 1} ô khác` : ''}`
  }

  const parts: string[] = []
  if (changedCells.length === 1) {
    parts.push(`1 ô đổi (${describeCell(changedCells[0])})`)
  } else if (changedCells.length > 1) {
    parts.push(`${changedCells.length} ô đổi`)
  }
  if (addedRowCount > 0) {
    parts.push(
      addedRowCount === 1 && singleAddedKey
        ? `thêm 1 hàng ('${shortSummaryValue(singleAddedKey)}')`
        : `thêm ${addedRowCount} hàng`,
    )
  }
  if (deletedRowCount > 0) {
    parts.push(
      deletedRowCount === 1 && singleDeletedKey
        ? `xóa 1 hàng ('${shortSummaryValue(singleDeletedKey)}')`
        : `xóa ${deletedRowCount} hàng`,
    )
  }
  if (movedRowCount > 0) {
    parts.push(`chuyển vị trí ${movedRowCount} hàng`)
  }
  if (addedCols > 0) parts.push(`thêm ${addedCols} cột`)
  if (deletedCols > 0) parts.push(`xóa ${deletedCols} cột`)
  if (movedCols > 0) parts.push(`đổi vị trí ${movedCols} cột`)
  if (renamedCols > 0) parts.push(`sửa tiêu đề ${renamedCols} cột`)

  if (parts.length > 0) {
    const joined = parts.join(', ')
    return joined.charAt(0).toUpperCase() + joined.slice(1)
  }

  return null
}

export function buildTableViews(
  tables: TableDiffResult[] | undefined,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  context?: TableDiffContext,
) {
  if (!tables?.length) return []
  const readOld = spanReader(oldNode)
  const references = context?.references ?? (context?.result ? indexClauseReferences(context.result) : null)
  const oldNodesById = references?.oldNodes ?? null
  const newNodesById = references?.newNodes ?? null
  const rowNewNodeId = context?.row !== undefined ? (context.row?.new_node_id ?? null) : (newNode?.node_id ?? null)
  return tables.map((table, index) => {
    const resolvedNewNode = resolveTableNewNode(table, context?.row, newNodesById, newNode)
    const readNew = spanReader(resolvedNewNode)
    const tableIndex = table.table_index ?? index
    const newIndex = table.new_table_index ?? tableIndex
    const oldGrid = oldNode?.table_grids?.[tableIndex]
    const newGrid = resolvedNewNode?.table_grids?.[newIndex]
    const oldGridRow = gridRows(oldGrid, table.has_header)
    const newGridRow = gridRows(newGrid, table.has_header)
    const sourceRows = table.rows ?? []
    const { columns, mappingByDiff, oldColumns, newColumns } = columnMappings(table, sourceRows)
    const mappedColumns = columns.map(columnView)
    const rows = sourceRows.map((row) => {
      const oldRow = oldGridRow(row.old_row_span, row.old_row_index)
      const newRow = newGridRow(row.new_row_span, row.new_row_index)
      const diffByColumn = new Map((row.cell_diffs ?? []).map((diff) => [mappingByDiff.get(diff), diff]))
      const cells = columns.map((column) => {
        const diff = diffByColumn.get(column)
        const oldCell: TableGridCell | undefined = oldRow.cells.get(column.old_col ?? -1)
        const newCell: TableGridCell | undefined = newRow.cells.get(column.new_col ?? -1)
        return cellView(
          readOld(diff?.old_span, diff?.old_continuation_spans) ?? readOld(oldCell?.span, oldCell?.continuation_spans),
          readNew(diff?.new_span, diff?.new_continuation_spans) ?? readNew(newCell?.span, newCell?.continuation_spans),
          diff,
          row.status === 'ADDED' || row.status === 'DELETED' || column.status === 'ADDED' || column.status === 'DELETED',
        )
      })
      const showRowText = (oldRow.span && (!oldRow.cells.size || [...oldRow.cells.keys()].some((col) => !oldColumns.has(col))))
        || (newRow.span && (!newRow.cells.size || [...newRow.cells.keys()].some((col) => !newColumns.has(col))))
        || (columns.length === 0 && Boolean(row.row_key))
      const fallback = cellView(
        showRowText ? (readOld(oldRow.span) ?? (row.status !== 'ADDED' && columns.length === 0 ? row.row_key : null)) : null,
        showRowText ? (readNew(newRow.span) ?? (row.status !== 'DELETED' && columns.length === 0 ? row.row_key : null)) : null,
        undefined,
        row.status === 'ADDED' || row.status === 'DELETED',
      )
      const chips = reviewChips(row)
      const movedPositionNote =
        (row.status === 'MOVED' || row.status === 'MOVED_AND_MODIFIED')
        && row.old_row_index != null
        && row.new_row_index != null
        && row.old_row_index !== row.new_row_index
          ? `Đã chuyển từ hàng ${row.old_row_index + 1} sang hàng ${row.new_row_index + 1}`
          : null
      return {
        key: row.row_key,
        rawStatus: row.status,
        sameRowIndex: row.old_row_index != null && row.old_row_index === row.new_row_index,
        mapping: `Hàng cũ ${indexLabel(row.old_row_index)} → mới ${indexLabel(row.new_row_index)}`,
        movedPositionNote,
        status: chip(row.status ?? 'UNKNOWN', rowStatusLabels[row.status] ?? 'Chưa xác định'),
        chips,
        cells,
        fallback,
        interesting: row.status !== 'UNCHANGED' || chips.length > 0 || fallback.changed || fallback.requiresFallback || cells.some((cell) => cell.changed || cell.requiresFallback || cell.chips.length > 0),
      }
    })
    let movedTo: TableMovedTarget | null = null
    if (table.new_node_id != null && table.new_node_id !== rowNewNodeId) {
      const singleMap = resolvedNewNode ? new Map([[resolvedNewNode.node_id, resolvedNewNode]]) : null
      const lookup = newNodesById ?? singleMap
      const label = resolvedNewNode ? formatNodeLocation(resolvedNewNode, lookup) : 'điều khoản khác'
      const shortLabel = resolvedNewNode ? formatNodeShortLabel(resolvedNewNode, lookup) : 'mục đích'
      const targetIdx = references?.newRows.get(table.new_node_id) ?? null
      movedTo = {
        nodeId: table.new_node_id,
        label,
        shortLabel,
        text: `Bảng đã chuyển sang ${label}`,
        rowIndex: targetIdx,
      }
    }
    const title = deriveTableTitle(tableIndex, oldNode, resolvedNewNode, oldGrid, newGrid, oldNodesById, newNodesById)
    const tableChips = reviewChips(table)
    const warning = table.table_status === 'COMPLETE'
      ? null
      : tableWarnings[table.table_status] ?? 'Chưa xác định trạng thái đối chiếu bảng. Cần kiểm tra thủ công.'
    const hasUnverifiedCells = rows.some((row) => row.cells.some((cell) => cell.requiresFallback) || row.fallback.requiresFallback)
    const summary = warning === null && !hasUnverifiedCells ? buildTableSummary(mappedColumns, rows) : null
    const contentUnchanged =
      table.table_status === 'COMPLETE'
      && tableIndex === newIndex
      && movedTo === null
      && warning === null
      && rows.length > 0
      && mappedColumns.every((c) => !c.values.changed && c.chips.length === 0 && !c.mapping)
      && rows.every((r) => r.rawStatus === 'UNCHANGED' && !r.fallback.changed && !r.fallback.requiresFallback
        && r.cells.every((cell) => !cell.changed && !cell.requiresFallback)
        && r.chips.every((item) => GENERIC_REVIEW_CODES.has(item.code)))
    const isUnchanged = contentUnchanged
      && tableChips.length === 0
      && rows.every((r) => !r.interesting)
    // Header cells the source never had: "Cột 1", "Cột 2"…
    const syntheticHeader = !table.has_header
      && mappedColumns.every((c) => c.values.oldText == null && c.values.newText == null && !c.values.changed && !c.mapping)

    const hasDistinctRowKeyColumn =
      mappedColumns.length > 0
      && rows.some((r) => {
        if (!r.key) return false
        const normKey = r.key.trim().replace(/\s+/gu, ' ')
        const firstOld = (r.cells[0]?.oldText ?? '').trim().replace(/\s+/gu, ' ')
        const firstNew = (r.cells[0]?.newText ?? '').trim().replace(/\s+/gu, ' ')
        return normKey !== firstOld && normKey !== firstNew
      })

    const shortTitle = `Bảng #${tableIndex + 1}`
    return {
      shortTitle,
      title,
      summary,
      isUnchanged,
      contentUnchanged,
      syntheticHeader,
      hasDistinctRowKeyColumn,
      mapping: tableIndex !== newIndex ? `Đổi vị trí bảng: bảng ${tableIndex + 1} bản cũ sang bảng ${newIndex + 1} bản mới` : null,
      movedTo,
      warning,
      chips: tableChips,
      columns: mappedColumns,
      rows,
      hasFallback: rows.some((row) => row.fallback.oldText != null || row.fallback.newText != null),
    }
  })
}

export function visibleTableHeaderChips(
  chips: TableChip[],
  row?: AlignmentRow,
  result?: StructuredResult,
  renderedTableCount = 1,
): TableChip[] {
  if (!row) return chips
  const totalTables = Math.max(renderedTableCount, row.table_diffs?.length ?? 0)

  const rowHasReview = result ? shouldShowRowReview(row, result) : row.needs_review
  const rowReasonCodes = new Set([...(row.review_reasons ?? []), ...(row.warnings ?? [])])
  const shownOnClause = (item: TableChip) =>
    ((item.code === 'HIGH' || item.code === 'CRITICAL') && item.code === row.review_priority)
    || (item.code === 'NEEDS_REVIEW' && rowHasReview)
    || (item.code === 'TABLE_REQUIRES_MANUAL_REVIEW' && rowHasReview && rowReasonCodes.has('TABLE_REQUIRES_MANUAL_REVIEW'))

  if (totalTables <= 1) return chips.filter((item) => !shownOnClause(item))

  // Several tables in one clause: a review flag that the clause already shows
  // and that other tables carry too says nothing about this table, and
  // repeating it on every card buries the flags that do differ. A flag that
  // only this table carries (CRITICAL on one of many HIGH tables) stays.
  const carriers = new Map<string, number>()
  for (const table of row.table_diffs ?? []) {
    for (const item of reviewChips(table)) carriers.set(item.code, (carriers.get(item.code) ?? 0) + 1)
  }
  const shownOnClauseAny = (item: TableChip) =>
    shownOnClause(item)
    || ((item.code === 'HIGH' || item.code === 'CRITICAL') && rowHasReview)
  return chips.filter((item) => !(GENERIC_REVIEW_CODES.has(item.code) && shownOnClauseAny(item) && (carriers.get(item.code) ?? 0) > 1))
}

/** Review flags that say "look at this" without saying what changed. */
export const GENERIC_REVIEW_CODES = new Set(['HIGH', 'CRITICAL', 'NEEDS_REVIEW', 'TABLE_REQUIRES_MANUAL_REVIEW'])

export type TableView = ReturnType<typeof buildTableViews>[number]

// A card may replace its source text only when it covers that text. Layout
// delimiters are represented by the table structure itself.
export function tableDisplaySpan(
  table: TableDiffResult,
  view: TableView,
  node: CompactNode,
  side: 'old' | 'new',
): { span: Span; extraText: string } | null {
  const read = spanReader(node)
  const index = side === 'old' ? table.table_index : table.new_table_index ?? table.table_index
  const grid = node.table_grids?.[index]
  const rows = table.rows ?? []
  const columns = table.columns ?? []
  const columnIndex = (column: TableColumnMapping) => side === 'old' ? column.old_col : column.new_col
  const value = (cell: Values) => side === 'old' ? cell.oldText : cell.newText
  const layoutOnly = (text: string, delimiter?: TableGrid['delimiter']) => {
    if (delimiter === 'PIPE') return /^[\s|]*$/u.test(text)
    return /^\s*$/u.test(text)
  }

  if (!grid) {
    if (node.table_grids?.length) return null
    // Legacy responses can supply only row and cell offsets.
    const spans = rows.flatMap((row, i) => {
      const rowSpan = side === 'old' ? row.old_row_span : row.new_row_span
      if (rowSpan && value(view.rows[i].fallback) === read(rowSpan)) return [rowSpan]
      return (row.cell_diffs ?? []).flatMap((cell) => side === 'old'
        ? [cell.old_span, ...(cell.old_continuation_spans ?? [])]
        : [cell.new_span, ...(cell.new_continuation_spans ?? [])])
        .filter((span): span is Span => span != null && read(span) !== null)
    }).sort((a, b) => a.start - b.start)
    const first = spans[0]
    if (!first) return null
    let end = first.end
    for (const span of spans.slice(1)) {
      if (span.start > end && !layoutOnly(read({ start: end, end: span.start }) ?? '', 'PIPE')) return null
      end = Math.max(end, span.end)
    }
    let start = first.start
    if (table.has_header && start > 0) {
      const prefix = read({ start: 0, end: start }) ?? ''
      const line = prefix.match(/(?:^|\n)([^\n]+)\r?\n$/u)?.[1]
      const headers = columns.filter((column) => columnIndex(column) != null)
        .sort((a, b) => columnIndex(a)! - columnIndex(b)!)
        .map((column) => side === 'old' ? column.old_header : column.new_header)
      const fields = line?.split(/[|\t]/u).map((field) => field.trim())
      if (line && fields && fields.length === headers.length && fields.every((field, i) => field === headers[i])) {
        start -= [...line].length + 1
      }
    }
    return { span: { start, end }, extraText: '' }
  }

  const gridText = read(grid.span)
  if (!gridText || !grid.rows.length) return null
  const rowBySpan = new Map<string, number>()
  const rowByIndex = new Map<number, number>()
  rows.forEach((row, i) => {
    const span = side === 'old' ? row.old_row_span : row.new_row_span
    const rowIndex = side === 'old' ? row.old_row_index : row.new_row_index
    if (span) rowBySpan.set(spanKey(span), i)
    else if (!table.has_header && rowIndex != null) rowByIndex.set(rowIndex, i)
  })
  const columnByIndex = new Map(columns.map((column, i) => [columnIndex(column), i]))
  const covered = new Set<number>()
  const layoutSpans: Span[] = []
  const extraText: string[] = []
  for (const row of grid.rows) {
    const matched = rowBySpan.get(spanKey(row.span)) ?? rowByIndex.get(row.row_index)
    if (matched === undefined) {
      if (!table.has_header || covered.size) return null
      // PDF grids may retain multiple physical header rows, while column
      // mappings expose a single flattened label for each logical column.
      const isRenderedHeader = row === grid.rows[0] && row.cells.every((cell) => {
        const mapped = columnByIndex.get(cell.col_index)
        return mapped !== undefined && value(view.columns[mapped].values) === read(cell.span, cell.continuation_spans)
      })
      if (!isRenderedHeader) {
        const text = read(row.span)
        if (text === null) return null
        extraText.push(text)
        layoutSpans.push(row.span)
        continue
      }
    } else {
      if (covered.has(matched)) return null
      covered.add(matched)
    }
    const rendered = matched === undefined ? null : view.rows[matched]
    if (rendered && (side === 'old' ? rendered.rawStatus === 'ADDED' : rendered.rawStatus === 'DELETED')) return null
    if (rendered && value(rendered.fallback) !== null) return null
    for (const cell of row.cells) {
      const mapped = columnByIndex.get(cell.col_index)
      if (mapped === undefined) return null
      const column = view.columns[mapped]
      if (side === 'old' ? column.status === 'ADDED' : column.status === 'DELETED') return null
      const text = rendered ? value(rendered.cells[mapped]) : value(column.values)
      if (text !== read(cell.span, cell.continuation_spans)) return null
      layoutSpans.push(cell.span, ...(cell.continuation_spans ?? []))
    }
  }
  const expectedRows = rows.filter((row) => side === 'old' ? row.status !== 'ADDED' : row.status !== 'DELETED')
  if (covered.size !== expectedRows.length || !layoutSpans.length) return null
  let cursor = grid.span.start
  for (const span of layoutSpans.sort((a, b) => a.start - b.start || a.end - b.end)) {
    if (span.start === span.end) continue
    if (span.start < cursor || span.end > grid.span.end) return null
    const gap = read({ start: cursor, end: span.start }) ?? ''
    if (!layoutOnly(gap, grid.delimiter)) extraText.push(gap.trim())
    cursor = span.end
  }
  const tail = read({ start: cursor, end: grid.span.end }) ?? ''
  if (!layoutOnly(tail, grid.delimiter)) extraText.push(tail.trim())
  return { span: grid.span, extraText: extraText.join('\n') }
}
