import type { ReactNode } from 'react'
import { sliceCodePoints } from '../evidence'
import type { TableDiffResult, TableGrid, TableRowDiff } from '../types'

const letter = (n: number) => String.fromCharCode(65 + (n % 26))

function cellText(grid: TableGrid | undefined, text: string, row: number | null, col: number | null): string {
  if (!grid || row === null || col === null) return ''
  const cell = grid.rows[row]?.cells.find((c) => c.col_index === col)
  return cell ? sliceCodePoints(text, cell.span.start, cell.span.end) : ''
}

function Pair({ oldText, newText }: { oldText: string; newText: string }): ReactNode {
  if (oldText === newText) return newText
  return <>{oldText && <span className="ov-del" title="Đã xóa">{oldText}</span>}{newText && <span className="ov-ins" title="Thêm mới">{newText}</span>}</>
}

/** Bảng kiểu Excel dựng từ table_grids + table_diffs của backend (hoạt động cả với PDF). */
export function TableOverlay({ diff, oldGrid, newGrid, oldText, newText }: { diff: TableDiffResult; oldGrid?: TableGrid; newGrid?: TableGrid; oldText: string; newText: string }) {
  const off = diff.has_header ? 1 : 0
  const cols = diff.columns
  // Thứ tự hàng: theo bảng mới, hàng bị xóa chèn đúng vị trí cũ.
  const ordered: TableRowDiff[] = []
  const deleted = diff.rows.filter((r) => r.new_row_index === null).sort((a, b) => (a.old_row_index ?? 0) - (b.old_row_index ?? 0))
  const kept = diff.rows.filter((r) => r.new_row_index !== null).sort((a, b) => (a.new_row_index ?? 0) - (b.new_row_index ?? 0))
  let di = 0
  for (const r of kept) {
    while (di < deleted.length && (deleted[di].old_row_index ?? 0) < (r.old_row_index ?? Number.MAX_SAFE_INTEGER)) ordered.push(deleted[di++])
    ordered.push(r)
  }
  while (di < deleted.length) ordered.push(deleted[di++])

  const status = (s: string) => s === 'ADDED' ? 'row-ins' : s === 'DELETED' ? 'row-del' : s.startsWith('MOVED') ? 'row-mov' : ''
  const cellFor = (r: TableRowDiff, c: (typeof cols)[number]): ReactNode => {
    const o = r.old_row_index === null ? '' : cellText(oldGrid, oldText, r.old_row_index + off, c.old_col)
    const n = r.new_row_index === null ? '' : cellText(newGrid, newText, r.new_row_index + off, c.new_col)
    if (r.status === 'ADDED') return n ? <span className="ov-ins">{n}</span> : null
    if (r.status === 'DELETED') return o ? <span className="ov-del">{o}</span> : null
    if (c.status === 'DELETED') return o ? <span className="ov-del">{o}</span> : null
    if (c.status === 'ADDED') return n ? <span className="ov-ins">{n}</span> : null
    return <Pair oldText={o} newText={n} />
  }
  const changed = (r: TableRowDiff, c: (typeof cols)[number]) => r.status === 'ADDED' || r.status === 'DELETED' || c.status === 'DELETED' || c.status === 'ADDED' ||
    (cellText(oldGrid, oldText, (r.old_row_index ?? -1) + off, c.old_col) !== cellText(newGrid, newText, (r.new_row_index ?? -1) + off, c.new_col))

  return <div className="ov-xl-wrap"><table className="ov-table ov-xl">
    <thead><tr><th className="corner" />{cols.map((_, ci) => <th key={ci} className="col-letter">{letter(ci)}</th>)}</tr></thead>
    <tbody>
      {diff.has_header && <tr className="hdr-row"><th className="row-num">1</th>{cols.map((c, ci) => <td key={ci} className={c.status === 'DELETED' ? 'chg' : c.status === 'ADDED' ? 'chg' : (c.old_header ?? '') !== (c.new_header ?? '') ? 'chg' : ''}>
        {c.status === 'DELETED' ? <span className="ov-del">{c.old_header}</span> : c.status === 'ADDED' ? <span className="ov-ins">{c.new_header}</span> : <Pair oldText={c.old_header ?? ''} newText={c.new_header ?? ''} />}</td>)}</tr>}
      {ordered.map((r, ri) => <tr key={ri} className={status(r.status)}><th className="row-num">{ri + 1 + off}</th>{cols.map((c, ci) => <td key={ci} className={changed(r, c) && r.status !== 'ADDED' && r.status !== 'DELETED' ? 'chg' : ''}>{cellFor(r, c)}</td>)}</tr>)}
    </tbody></table></div>
}
