import { AlertTriangle, ArrowLeftRight } from 'lucide-react'
import { Fragment, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { projectWithinCellWordChanges, type InlineDiffSegment } from '../inlineDiff'
import { SOURCE_SIDE_LABELS, unresolvedTableRegions } from '../ocr'
import { reasonLabel } from '../semanticStage'
import { buildTableViews, visibleTableHeaderChips, type TableChip, type TableDiffCellView, type TableView } from '../tableDiff'
import type { AlignmentRow, CompactNode, StructuredResult, TableColumnMapping, TableDiffResult } from '../types'
import { OcrBadge } from './OcrBadge'
import { SourceProvenance } from './SourceProvenance'
import { Tooltip } from './Tooltip'
import { Alert, Button, Card } from './ui'

export type TableHeadingLevel = 'h2' | 'h3' | 'h4'

interface TableDiffViewProps {
  tables?: TableDiffResult[]
  oldNode: CompactNode | null
  newNode: CompactNode | null
  row?: AlignmentRow
  result?: StructuredResult
  headingLevel?: TableHeadingLevel
  onJumpToRow?: (rowIndex: number) => void
  showUnresolved?: boolean
}

export function UnresolvedTableRegions({ scan }: { scan: StructuredResult['scan_ocr'] }) {
  const regions = unresolvedTableRegions(scan)
  if (!regions.length) return null
  return (
    <section aria-label="Vùng bảng cần kiểm tra thủ công">
      <Alert>Vùng bảng cần kiểm tra thủ công</Alert>
      <ul>
        {regions.map(({ side, page, table_id, warning_codes }) => (
          <li key={`${side}-${page}-${table_id}`}>
            {SOURCE_SIDE_LABELS[side]} · Trang {page}
            {warning_codes.filter((code) => code !== 'TABLE_REQUIRES_MANUAL_REVIEW').map((code) => (
              <span key={code}>{' · '}{reasonLabel(code)}</span>
            ))}
          </li>
        ))}
      </ul>
    </section>
  )
}

export function TableSourceEvidence({ table }: { table: TableView }) {
  if (!table.provenance) return null
  return <>
    <SourceProvenance side="old" pages={table.provenance.old} />
    <SourceProvenance side="new" pages={table.provenance.new} />
  </>
}

function renderCellSegment(seg: InlineDiffSegment, idx: number, documentMode = false) {
  if (seg.kind === 'equal') {
    return <span key={`ceq-${idx}`}>{seg.text}</span>
  }
  if (seg.kind === 'insert') {
    return (
      <span key={`cins-${idx}`} className="doc-diff-item" data-diff="added">
        <span className="sr-only">thêm: </span>
        <ins className="diff-mark inserted" title={seg.tooltip}>
          {seg.newText}
        </ins>
      </span>
    )
  }
  if (seg.kind === 'delete') {
    return (
      <span key={`cdel-${idx}`} className="doc-diff-item" data-diff="deleted">
        <span className="sr-only">đã xóa: </span>
        <del className="diff-mark deleted" title={seg.tooltip}>
          {seg.oldText}
        </del>
      </span>
    )
  }
  return (
    <span key={`crep-${idx}`} className="inline-seg inline-modified" data-diff="modified">
      {seg.oldText !== undefined && (
        <>
          <span className="sr-only">đã xóa: </span>
          <del className="diff-mark deleted" title={seg.tooltip}>{seg.oldText}</del>
        </>
      )}
      {!documentMode && seg.oldText !== undefined && seg.newText !== undefined && (
        <span className="inline-arrow" aria-hidden="true">→</span>
      )}
      {seg.newText !== undefined && (
        <>
          <span className="sr-only">thêm: </span>
          <ins className="diff-mark inserted" title={seg.tooltip}>{seg.newText}</ins>
        </>
      )}
    </span>
  )
}

function CellVersions({ cell }: { cell: TableDiffCellView }) {
  return (
    <div className="table-cell-versions">
      <div data-side="old"><span>Phiên bản cũ</span><div>{cell.oldText ?? '—'}</div></div>
      <div data-side="new"><span>Phiên bản mới</span><div>{cell.newText ?? '—'}</div></div>
    </div>
  )
}

function CellValue({
  cell,
  rowStatus,
  colStatus,
  documentMode = false,
}: {
  cell: TableDiffCellView
  rowStatus?: string
  colStatus?: TableColumnMapping['status']
  documentMode?: boolean
}) {
  const isAddedContext = rowStatus === 'ADDED' || colStatus === 'ADDED'
  const isDeletedContext = rowStatus === 'DELETED' || colStatus === 'DELETED'

  if (isAddedContext) {
    const val = cell.newText ?? cell.oldText
    if (!val) return null
    return <ins className="diff-mark inserted">{val}</ins>
  }

  if (isDeletedContext) {
    const val = cell.oldText ?? cell.newText
    if (!val) return null
    return <del className="diff-mark deleted">{val}</del>
  }

  if (cell.requiresFallback) return <CellVersions cell={cell} />

  if (!cell.changed) {
    const text = cell.newText ?? cell.oldText
    if (text === null) return <span aria-label="Không có dữ liệu">—</span>
    return text
  }

  if (cell.oldText != null && cell.newText != null && (cell.hasContinuations || cell.wordChanges?.length)) {
    const segments = projectWithinCellWordChanges(
      cell.oldText,
      cell.newText,
      cell.wordChanges,
      cell.oldSpan,
      cell.newSpan,
      cell.hasContinuations,
    )
    if (segments) {
      return (
        <span className="table-inline-prose">
          {segments.map((seg, idx) => renderCellSegment(seg, idx, documentMode))}
        </span>
      )
    }
    return <CellVersions cell={cell} />
  }

  if (!cell.oldText && cell.newText) {
    return (
      <span className="doc-diff-item" data-diff="added">
        <span className="sr-only">thêm: </span>
        <ins className="diff-mark inserted">{cell.newText}</ins>
      </span>
    )
  }
  if (cell.oldText && !cell.newText) {
    return (
      <span className="doc-diff-item" data-diff="deleted">
        <span className="sr-only">đã xóa: </span>
        <del className="diff-mark deleted">{cell.oldText}</del>
      </span>
    )
  }

  return (
    <span className="inline-seg inline-modified" data-diff="modified">
      {cell.oldText != null && (
        <>
          <span className="sr-only">đã xóa: </span>
          <del className="diff-mark deleted">{cell.oldText}</del>
        </>
      )}
      {!documentMode && cell.oldText != null && cell.newText != null && (
        <span className="inline-arrow" aria-hidden="true">→</span>
      )}
      {cell.newText != null && (
        <>
          <span className="sr-only">thêm: </span>
          <ins className="diff-mark inserted">{cell.newText}</ins>
        </>
      )}
    </span>
  )
}

function HeaderValue({ column, documentMode = false }: { column: TableView['columns'][number]; documentMode?: boolean }) {
  if (column.status === 'ADDED') {
    return (
      <>
        <ins className="diff-mark inserted">{column.values.newText || column.label}</ins>
        <span className="sr-only"> (Cột đã thêm)</span>
      </>
    )
  }
  if (column.status === 'DELETED') {
    return (
      <>
        <del className="diff-mark deleted">{column.values.oldText || column.label}</del>
        <span className="sr-only"> (Cột đã xóa)</span>
      </>
    )
  }
  if (column.values.changed && column.values.oldText != null && column.values.newText != null) {
    return (
      <span className="inline-seg inline-modified">
        <del className="diff-mark deleted">{column.values.oldText}</del>
        {!documentMode && <span className="inline-arrow" aria-hidden="true">→</span>}
        <ins className="diff-mark inserted">{column.values.newText}</ins>
      </span>
    )
  }
  return column.values.newText ?? column.values.oldText ?? column.label
}

function NoteMarker({ chips }: { chips: TableChip[] }) {
  const [open, setOpen] = useState(false)
  const summary = chips.map((c) => c.label).join(' · ')
  return (
    <span className="cell-notes-wrap">
      <Tooltip content={open ? '' : summary}>
        <button
          type="button"
          className="cell-notes-trigger"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
        >
          <AlertTriangle size={13} aria-hidden="true" />
          <span className="sr-only">Lưu ý: {summary}</span>
        </button>
      </Tooltip>
      {open && (
        <span className="row-notes-list">
          {chips.map((item) => (
            <span key={item.code} data-status={item.code}>{item.label}</span>
          ))}
        </span>
      )}
    </span>
  )
}

function Cell({
  cell,
  rowStatus,
  colStatus,
  extraChips = [],
  rowHeaderStatus,
  isRowHeader,
  documentMode = false,
}: {
  cell: TableDiffCellView
  rowStatus?: string
  colStatus?: TableColumnMapping['status']
  extraChips?: TableChip[]
  rowHeaderStatus?: string
  isRowHeader?: boolean
  documentMode?: boolean
}) {
  const mergedChips = useMemo(() => {
    if (!extraChips.length) return cell.chips
    const seen = new Set(cell.chips.map((c) => c.code))
    const combined = [...cell.chips]
    for (const item of extraChips) {
      if (!seen.has(item.code)) {
        seen.add(item.code)
        combined.push(item)
      }
    }
    return combined
  }, [cell.chips, extraChips])

  const classes: string[] = []
  if (colStatus === 'ADDED') classes.push('table-col-added')
  else if (colStatus === 'DELETED') classes.push('table-col-deleted')
  if (!documentMode && mergedChips.length > 0 && rowStatus !== 'ADDED' && rowStatus !== 'DELETED') {
    classes.push('table-diff-emphasis')
  }

  const Tag = isRowHeader ? 'th' : 'td'
  return (
    <Tag scope={isRowHeader ? 'row' : undefined} className={classes.length ? classes.join(' ') : undefined}>
      <CellValue cell={cell} rowStatus={rowStatus} colStatus={colStatus} documentMode={documentMode} />
      {rowHeaderStatus && <RowStatus status={rowHeaderStatus} unchanged={rowStatus === 'UNCHANGED'} documentMode={documentMode} />}
      {mergedChips.length > 0 && <NoteMarker chips={mergedChips} />}
    </Tag>
  )
}

function RowStatus({ status, unchanged, documentMode = false }: { status: string; unchanged: boolean; documentMode?: boolean }) {
  return <span className={unchanged || documentMode ? 'sr-only' : 'table-row-status'}>{status}</span>
}

function DataRow({
  row,
  columns,
  hasFallback,
  showKeyColumn,
  documentMode = false,
}: {
  row: TableView['rows'][number]
  columns: TableView['columns']
  hasFallback: boolean
  showKeyColumn: boolean
  documentMode?: boolean
}) {
  const statusCode = row.status.code
  const rowClass =
    statusCode === 'ADDED'
      ? 'table-row-added'
      : statusCode === 'DELETED'
        ? 'table-row-deleted'
        : statusCode === 'MOVED' || statusCode === 'MOVED_AND_MODIFIED'
          ? 'table-row-moved'
          : undefined

  const cellChipCodes = new Set(row.cells.flatMap((c) => c.chips.map((ch) => ch.code)))
  const rowOnlyChips: TableChip[] = row.chips.filter((ch) => !cellChipCodes.has(ch.code))
  if (row.movedPositionNote) {
    rowOnlyChips.push({ code: 'ROW_MOVED_POS', label: row.movedPositionNote, tone: 'moved' })
  }

  if (row.cells.length === 0 && !hasFallback) {
    const keyNode =
      statusCode === 'ADDED' && row.key
        ? <ins className="diff-mark inserted">{row.key}</ins>
        : statusCode === 'DELETED' && row.key
          ? <del className="diff-mark deleted">{row.key}</del>
          : (row.key ?? '—')
    return (
      <tr data-status={statusCode} className={rowClass}>
        <th scope="row">
          {keyNode}
          <RowStatus status={row.status.label} unchanged={statusCode === 'UNCHANGED'} documentMode={documentMode} />
          {rowOnlyChips.length > 0 && <NoteMarker chips={rowOnlyChips} />}
        </th>
      </tr>
    )
  }

  const keyCellNode =
    statusCode === 'ADDED' && row.key
      ? <ins className="diff-mark inserted">{row.key}</ins>
      : statusCode === 'DELETED' && row.key
        ? <del className="diff-mark deleted">{row.key}</del>
        : (row.key ?? '')

  return (
    <tr data-status={statusCode} className={rowClass}>
      {showKeyColumn && (
        <th scope="row">
          {keyCellNode}
          <RowStatus status={row.status.label} unchanged={statusCode === 'UNCHANGED'} documentMode={documentMode} />
          {rowOnlyChips.length > 0 && <NoteMarker chips={rowOnlyChips} />}
        </th>
      )}
      {row.cells.map((cell, index) => (
        <Cell
          key={index}
          cell={cell}
          rowStatus={statusCode}
          colStatus={columns[index]?.status}
          extraChips={!showKeyColumn && index === 0 ? rowOnlyChips : undefined}
          rowHeaderStatus={!showKeyColumn && index === 0 ? row.status.label : undefined}
          isRowHeader={!showKeyColumn && index === 0 && Boolean(row.key)}
          documentMode={documentMode}
        />
      ))}
      {hasFallback && (
        <Cell
          cell={row.fallback}
          rowStatus={statusCode}
          extraChips={!showKeyColumn && row.cells.length === 0 ? rowOnlyChips : undefined}
          rowHeaderStatus={!showKeyColumn && row.cells.length === 0 ? row.status.label : undefined}
          isRowHeader={!showKeyColumn && row.cells.length === 0}
          documentMode={documentMode}
        />
      )}
    </tr>
  )
}

function rowGroups(rows: TableView['rows']) {
  const groups: { start: number; end: number; visible: boolean }[] = []
  rows.forEach((row, index) => {
    const visible = Boolean(row.interesting || rows[index - 1]?.interesting || rows[index + 1]?.interesting)
    const last = groups.at(-1)
    if (last?.visible === visible) last.end = index + 1
    else groups.push({ start: index, end: index + 1, visible })
  })
  return groups
}

export function TableCard({
  table,
  row,
  result,
  renderedTableCount,
  showAll = false,
  documentMode = false,
  headingLevel = 'h2',
  onJumpToRow,
}: {
  table: TableView
  row?: AlignmentRow
  result?: StructuredResult
  renderedTableCount: number
  showAll?: boolean
  documentMode?: boolean
  headingLevel?: TableHeadingLevel
  onJumpToRow?: (rowIndex: number) => void
}) {
  const headingId = useId()
  const summaryId = useId()
  const gridId = useId()
  const [unchangedExpanded, setUnchangedExpanded] = useState(false)
  const [foldUnchangedRuns, setFoldUnchangedRuns] = useState(false)
  const [expandedStubs, setExpandedStubs] = useState<Record<number, boolean>>({})
  const scrollRef = useRef<HTMLDivElement>(null)
  const [scrollEdges, setScrollEdges] = useState({ left: false, right: false })

  const groups = useMemo(() => rowGroups(table.rows), [table.rows])
  const foldableRowCount = useMemo(
    () => groups.filter((g) => !g.visible).reduce((sum, g) => sum + (g.end - g.start), 0),
    [groups],
  )
  const hasVisibleRowsWhenFolded = useMemo(() => groups.some((g) => g.visible), [groups])
  const canFoldLongRuns = hasVisibleRowsWhenFolded && foldableRowCount >= 5

  const rawColCount =
    Number(table.hasDistinctRowKeyColumn) + table.columns.length + Number(table.hasFallback)
  const colCount = Math.max(1, rawColCount)

  const headerNotes = useMemo(
    () => visibleTableHeaderChips(table.chips, row, result, renderedTableCount),
    [renderedTableCount, result, row, table.chips],
  )

  const tableMetaChips = useMemo(() => {
    const meta: TableChip[] = []
    if (table.mapping) {
      meta.push({ code: 'TABLE_MOVED_INDEX', label: table.mapping, tone: 'moved' })
    }
    return meta
  }, [table.mapping])

  const updateScrollEdges = useCallback(() => {
    const element = scrollRef.current
    if (!element) return
    const hasOverflow = element.scrollWidth - element.clientWidth > 1
    const left = hasOverflow && element.scrollLeft > 1
    const right = hasOverflow && element.scrollLeft + element.clientWidth < element.scrollWidth - 1
    setScrollEdges((prev) => (prev.left === left && prev.right === right ? prev : { left, right }))
  }, [])

  useEffect(() => {
    updateScrollEdges()
    const element = scrollRef.current
    if (!element) return
    window.addEventListener('resize', updateScrollEdges)
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateScrollEdges) : null
    observer?.observe(element)
    return () => {
      window.removeEventListener('resize', updateScrollEdges)
      observer?.disconnect()
    }
  }, [expandedStubs, foldUnchangedRuns, table, unchangedExpanded, updateScrollEdges])

  if (table.isUnchanged && !unchangedExpanded && !showAll) {
    return (
      <Card className="table-diff-card table-unchanged-card">
        <div className="table-unchanged-bar">
          <span className="table-unchanged-label">{table.title} không đổi</span>
          {table.provenance ? <TableSourceEvidence table={table} /> : table.usesOcr && <OcrBadge />}
          <Button
            type="button"
            variant="ghost"
            aria-expanded={false}
            onClick={() => setUnchangedExpanded(true)}
          >
            Hiện bảng
          </Button>
        </div>
      </Card>
    )
  }

  const showScrollHint = scrollEdges.left || scrollEdges.right
  const activeFold = foldUnchangedRuns && canFoldLongRuns

  const HeadingTag = headingLevel
  const hasSummary = Boolean(!documentMode && table.summary && !table.isUnchanged)
  const describedBy = hasSummary ? `${headingId} ${summaryId}` : headingId
  const summary = hasSummary && <p id={summaryId} className="table-summary-line">{table.summary}</p>

  return (
    <Card className={`table-diff-card${documentMode ? ' table-document-mode' : ''}`} aria-labelledby={headingId}>
      <header className="table-diff-heading">
        <div className="table-title-line">
          <HeadingTag id={headingId}>{table.title}</HeadingTag>
          {table.usesOcr && <OcrBadge />}
          {tableMetaChips.length > 0 && <NoteMarker chips={tableMetaChips} />}
          {headerNotes.map(({ code, label }) => (
            <span key={code} className="table-inline-note is-warning" data-status={code} tabIndex={0}>
              {label}
            </span>
          ))}
        </div>
        <div className="table-heading-actions">
          {canFoldLongRuns && (
            <Button
              type="button"
              variant="ghost"
              aria-expanded={!activeFold}
              onClick={() => {
                if (activeFold) {
                  setFoldUnchangedRuns(false)
                } else {
                  setFoldUnchangedRuns(true)
                  setExpandedStubs({})
                }
              }}
            >
              {activeFold ? `Hiện tất cả (${table.rows.length} hàng)` : `Ẩn bớt ${foldableRowCount} hàng không đổi`}
            </Button>
          )}
          {table.isUnchanged && !showAll && (
            <Button
              type="button"
              variant="ghost"
              aria-expanded={true}
              onClick={() => setUnchangedExpanded(false)}
            >
              Ẩn bảng
            </Button>
          )}
        </div>
      </header>

      {table.provenance ? <>{summary}<TableSourceEvidence table={table} /></> : summary}

      {table.movedTo && (
        <div className="move-links">
          <div className="move-link-row" data-moved-table={table.movedTo.nodeId}>
            <span>{table.movedTo.text}</span>
            {table.movedTo.rowIndex !== null && (
              <button type="button" className="button jump-btn" onClick={() => onJumpToRow?.(table.movedTo!.rowIndex!)}>
                Đi tới {table.movedTo.shortLabel}
              </button>
            )}
          </div>
        </div>
      )}

      {table.warning && <Alert>{table.warning}</Alert>}

      {table.rows.length || table.columns.length ? (
        <>
          {showScrollHint && (
            <p className="table-diff-scroll-note" aria-hidden="true">
              <ArrowLeftRight size={14} /> Vuốt ngang · {colCount} cột
            </p>
          )}
          <div className={`table-diff-scroll-shell${scrollEdges.left ? ' has-scroll-left' : ''}${scrollEdges.right ? ' has-scroll-right' : ''}`}>
            <div ref={scrollRef} className="table-diff-scroll" role="region" aria-labelledby={headingId} tabIndex={0} onScroll={updateScrollEdges}>
              <table id={gridId} aria-label={table.shortTitle} aria-describedby={describedBy}>
                <thead>
                  <tr>
                    {table.hasDistinctRowKeyColumn && (
                      <th scope="col">Khoản mục</th>
                    )}
                    {table.columns.map((column, index) => {
                      const colNotes: TableChip[] = column.mapping
                        ? [{ code: 'COL_REORDERED', label: column.mapping, tone: 'moved' }]
                        : []
                      const thClass =
                        column.status === 'ADDED'
                          ? 'table-col-added'
                          : column.status === 'DELETED'
                            ? 'table-col-deleted'
                            : undefined
                      return (
                        <th scope="col" key={index} data-col-status={column.status} className={thClass}>
                          <HeaderValue column={column} documentMode={documentMode} />
                          {colNotes.length > 0 && <NoteMarker chips={colNotes} />}
                        </th>
                      )
                    })}
                    {table.hasFallback && (
                      <th scope="col">{table.columns.length > 0 ? 'Nội dung khác' : 'Nội dung bảng'}</th>
                    )}
                    {table.columns.length === 0 && !table.hasFallback && (
                      <th scope="col">Nội dung bảng</th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {groups.map(({ start, end, visible }) => (
                    <Fragment key={start}>
                      {activeFold && !visible && (
                        <tr className="table-diff-stub">
                          <td colSpan={colCount}>
                            <Button
                              type="button"
                              variant="ghost"
                              aria-expanded={Boolean(expandedStubs[start])}
                              onClick={() => setExpandedStubs((prev) => ({ ...prev, [start]: !prev[start] }))}
                            >
                              {expandedStubs[start] ? 'Thu gọn' : 'Hiện'} {end - start} hàng không đổi
                            </Button>
                          </td>
                        </tr>
                      )}
                      {(!activeFold || visible || expandedStubs[start]) && (
                        table.rows.slice(start, end).map((tableRow, index) => (
                          <DataRow
                            key={start + index}
                            row={tableRow}
                            columns={table.columns}
                            hasFallback={table.hasFallback}
                            showKeyColumn={table.hasDistinctRowKeyColumn}
                            documentMode={documentMode}
                          />
                        ))
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : !table.warning && <p className="table-diff-hint">Chưa có dữ liệu hàng để hiển thị.</p>}
    </Card>
  )
}

export function TableDiffView({ tables, oldNode, newNode, row, result, headingLevel = 'h2', onJumpToRow, showUnresolved = true }: TableDiffViewProps) {
  const views = useMemo(
    () => buildTableViews(tables, oldNode, newNode, row !== undefined || result !== undefined ? { row, result } : undefined),
    [tables, oldNode, newNode, row, result],
  )
  const cards = views.length > 0 ? (
    <div className="table-diff-view">
      {views.map((table, index) => (
        <TableCard
          key={index}
          table={table}
          row={row}
          result={result}
          renderedTableCount={views.length}
          headingLevel={headingLevel}
          onJumpToRow={onJumpToRow}
        />
      ))}
    </div>
  ) : null
  return showUnresolved && result?.scan_ocr ? <>
    <UnresolvedTableRegions scan={result.scan_ocr} />
    {cards}
  </> : cards
}
