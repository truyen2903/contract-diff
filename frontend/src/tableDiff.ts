import { codePointToUtf16Offsets } from './evidence'
import { priorityLabel, reasonLabel } from './semanticStage'
import type { CompactNode, ReviewPriority, Span, TableCellDiff, TableColumnMapping, TableDiffResult, TableGrid, TableGridCell, TableRowDiff } from './types'

interface Chip {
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
  chips: Chip[]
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

function chip(code: string, label: string, tone = code.toLowerCase()): Chip {
  return { code, label, tone }
}

function reviewChips({ review_priority, needs_review, warnings }: {
  review_priority?: ReviewPriority
  needs_review?: boolean
  warnings?: string[]
}): Chip[] {
  const chips: Chip[] = []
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
  return (span: Span | null | undefined, index: number | null | undefined) => {
    const row = span ? rowsBySpan.get(spanKey(span)) : !hasHeader && index != null ? grid?.rows?.[index] : undefined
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
  const chips = []
  if (column.status === 'ADDED') chips.push(chip('ADDED', 'Cột đã thêm'))
  if (column.status === 'DELETED') chips.push(chip('DELETED', 'Cột đã xóa'))
  if (column.status === 'MOVED') chips.push(chip('REORDERED', 'Cột đổi vị trí', 'moved'))
  if (renamed) chips.push(chip('MODIFIED', 'Tiêu đề đã sửa'))
  return {
    label: `Cột ${indexLabel(column.new_col ?? column.old_col)}`,
    values: { oldText, newText, changed: renamed || column.status === 'ADDED' || column.status === 'DELETED' },
    chips,
    mapping: column.old_col != null && column.new_col != null && column.old_col !== column.new_col
      ? `Cột cũ ${indexLabel(column.old_col)} → mới ${indexLabel(column.new_col)}` : null,
  }
}

function cellView(oldText: string | null, newText: string | null, diff?: TableCellDiff, oneSided = false): TableDiffCellView {
  const normalize = (value: string | null) => (value ?? '').trim().replace(/\s+/g, ' ')
  const bothSides = oldText != null && newText != null
  const hasText = oldText != null || newText != null
  const changed = (bothSides || oneSided || Boolean(diff?.word_changes?.length))
    && hasText && normalize(oldText) !== normalize(newText)
  const chips = diff ? reviewChips(diff) : []
  const numbers = (text: string) => (text.match(/[+−-]?\d+(?:[.,]\d+)*/g) ?? []).join(' ')
  if (!diff?.warnings?.includes(numberWarning)
    && (diff?.entity_deltas?.some((delta) => delta.is_value_changed && numericSignals.has(delta.signal_type))
      || (changed && bothSides && numbers(oldText) !== numbers(newText)))) {
    chips.push(chip('NUMBER_CHANGE', 'Số liệu thay đổi', 'high'))
  }
  return { oldText, newText, changed, chips }
}

export function buildTableViews(tables: TableDiffResult[] | undefined, oldNode: CompactNode | null, newNode: CompactNode | null) {
  if (!tables?.length) return []
  const readOld = spanReader(oldNode)
  const readNew = spanReader(newNode)
  return tables.map((table, index) => {
    const tableIndex = table.table_index ?? index
    const newIndex = table.new_table_index ?? tableIndex
    const oldGridRow = gridRows(oldNode?.table_grids?.[tableIndex], table.has_header)
    const newGridRow = gridRows(newNode?.table_grids?.[newIndex], table.has_header)
    const sourceRows = table.rows ?? []
    const { columns, mappingByDiff, oldColumns, newColumns } = columnMappings(table, sourceRows)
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
      // Preserve source text when a partial grid or column map cannot account for the whole row.
      const showRowText = (oldRow.span && (!oldRow.cells.size || [...oldRow.cells.keys()].some((col) => !oldColumns.has(col))))
        || (newRow.span && (!newRow.cells.size || [...newRow.cells.keys()].some((col) => !newColumns.has(col))))
      const fallback = cellView(
        showRowText ? readOld(oldRow.span) : null,
        showRowText ? readNew(newRow.span) : null,
        undefined,
        row.status === 'ADDED' || row.status === 'DELETED',
      )
      const chips = reviewChips(row)
      return {
        key: row.row_key,
        mapping: `Hàng cũ ${indexLabel(row.old_row_index)} → mới ${indexLabel(row.new_row_index)}`,
        status: chip(row.status ?? 'UNKNOWN', rowStatusLabels[row.status] ?? 'Chưa xác định'),
        chips,
        cells,
        fallback,
        interesting: row.status !== 'UNCHANGED' || chips.length > 0 || fallback.changed || cells.some((cell) => cell.changed || cell.chips.length > 0),
      }
    })
    return {
      title: `Bảng #${tableIndex + 1}`,
      mapping: tableIndex !== newIndex ? `Bảng cũ ${tableIndex + 1} → mới ${newIndex + 1}` : null,
      warning: table.table_status === 'COMPLETE' ? null : tableWarnings[table.table_status] ?? 'Chưa xác định trạng thái đối chiếu bảng. Cần kiểm tra thủ công.',
      chips: reviewChips(table),
      columns: columns.map(columnView),
      rows,
      hasFallback: rows.some((row) => row.fallback.oldText != null || row.fallback.newText != null),
    }
  })
}

export type TableView = ReturnType<typeof buildTableViews>[number]
