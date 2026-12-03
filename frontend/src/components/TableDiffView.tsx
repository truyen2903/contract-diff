import { Fragment, useId, useMemo, useState } from 'react'
import { buildTableViews, type TableDiffCellView, type TableView } from '../tableDiff'
import type { CompactNode, TableDiffResult } from '../types'
import { Alert, Button, Card } from './ui'

interface TableDiffViewProps {
  tables?: TableDiffResult[]
  oldNode: CompactNode | null
  newNode: CompactNode | null
}

function Chips({ chips }: { chips: TableDiffCellView['chips'] }) {
  if (!chips.length) return null
  return (
    <div className="table-diff-chips">
      {chips.map(({ code, label, tone }) => (
        <span key={code} className={`badge badge-${tone}`} data-status={code} tabIndex={0}>{label}</span>
      ))}
    </div>
  )
}

function Values({ oldText, newText, changed }: TableView['columns'][number]['values']) {
  if (!changed) return newText ?? oldText ?? <span aria-label="Không có dữ liệu">—</span>
  return (
    <div className="table-diff-values">
      {oldText != null && <span className="table-diff-value"><small>Cũ</small><del className="diff-mark deleted">{oldText || 'Trống'}</del></span>}
      {newText != null && <span className="table-diff-value"><small>Mới</small><ins className="diff-mark inserted">{newText || 'Trống'}</ins></span>}
    </div>
  )
}

function Cell({ cell }: { cell: TableDiffCellView }) {
  return (
    <td className={cell.chips.length ? 'table-diff-emphasis' : undefined}>
      <Values {...cell} />
      <Chips chips={cell.chips} />
    </td>
  )
}

function DataRow({ row, hasFallback }: { row: TableView['rows'][number]; hasFallback: boolean }) {
  return (
    <tr data-status={row.status.code}>
      <th scope="row">
        {row.key && <strong className="table-diff-row-key">{row.key}</strong>}
        <span className="table-diff-hint">{row.mapping}</span>
        <Chips chips={[row.status, ...row.chips]} />
      </th>
      {row.cells.map((cell, index) => <Cell key={index} cell={cell} />)}
      {hasFallback && <Cell cell={row.fallback} />}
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

function TableCard({ table }: { table: TableView }) {
  const headingId = useId()
  const gridId = useId()
  const [showAll, setShowAll] = useState(false)
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  const groups = useMemo(() => rowGroups(table.rows), [table.rows])
  const colCount = 1 + table.columns.length + Number(table.hasFallback)

  return (
    <Card className="table-diff-card">
      <header className="table-diff-heading">
        <div>
          <h2 id={headingId}>{table.title}</h2>
          {table.mapping && <span className="table-diff-hint">{table.mapping}</span>}
          <Chips chips={table.chips} />
        </div>
        {table.rows.length > 0 && (
          <div className="table-diff-filter" role="group" aria-label={`Hiển thị hàng trong ${table.title}`}>
            <Button type="button" variant="ghost" aria-pressed={!showAll} aria-controls={gridId} onClick={() => { setShowAll(false); setExpanded({}) }}>Chỉ hiện thay đổi</Button>
            <Button type="button" variant="ghost" aria-pressed={showAll} aria-controls={gridId} onClick={() => setShowAll(true)}>Tất cả hàng</Button>
          </div>
        )}
      </header>
      {table.warning && <Alert>{table.warning}</Alert>}
      {table.rows.length || table.columns.length ? (
        <div className="table-diff-scroll" role="region" aria-labelledby={headingId} tabIndex={0}>
          <table id={gridId} aria-labelledby={headingId}>
            <thead>
              <tr>
                <th scope="col">Hàng</th>
                {table.columns.map((column, index) => (
                  <th scope="col" key={index}>
                    {column.values.oldText || column.values.newText ? <Values {...column.values} /> : column.label}
                    {column.mapping && <span className="table-diff-hint">{column.mapping}</span>}
                    <Chips chips={column.chips} />
                  </th>
                ))}
                {table.hasFallback && <th scope="col">Nội dung hàng</th>}
              </tr>
            </thead>
            <tbody>
              {groups.map(({ start, end, visible }) => (
                <Fragment key={start}>
                  {!showAll && !visible && (
                    <tr className="table-diff-stub">
                      <td colSpan={colCount}>
                        <Button type="button" variant="ghost" aria-expanded={Boolean(expanded[start])} onClick={() => setExpanded((previous) => ({ ...previous, [start]: !previous[start] }))}>
                          {expanded[start] ? 'Thu gọn' : 'Mở rộng'} {end - start} hàng không đổi
                        </Button>
                      </td>
                    </tr>
                  )}
                  {(showAll || visible || expanded[start]) && table.rows.slice(start, end).map((row, index) => (
                    <DataRow key={start + index} row={row} hasFallback={table.hasFallback} />
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      ) : !table.warning && <p className="table-diff-hint">Chưa có dữ liệu hàng để hiển thị.</p>}
    </Card>
  )
}

export function TableDiffView({ tables, oldNode, newNode }: TableDiffViewProps) {
  const views = useMemo(() => buildTableViews(tables, oldNode, newNode), [tables, oldNode, newNode])
  if (!views.length) return null
  return <div className="table-diff-view">{views.map((table, index) => <TableCard key={index} table={table} />)}</div>
}
