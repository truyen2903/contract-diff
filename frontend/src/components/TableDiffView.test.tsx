import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import { makeResult } from '../test/fixtures'
import type { Span, TableCellDiff, TableDiffResult, TableGrid, TableRowDiff } from '../types'
import { TableDiffView } from './TableDiffView'

afterEach(cleanup)

const span = (start: number, end: number): Span => ({ start, end })

function tableRow(overrides: Partial<TableRowDiff> = {}): TableRowDiff {
  return {
    row_key: null, old_row_index: 0, new_row_index: 0, old_row_span: null, new_row_span: null,
    status: 'UNCHANGED', review_priority: 'LOW', cell_diffs: [], warnings: [], needs_review: false,
    ...overrides,
  }
}

function table(overrides: Partial<TableDiffResult> = {}): TableDiffResult {
  return {
    table_index: 0, table_status: 'COMPLETE', has_header: false, key_columns: [],
    columns: [], rows: [], review_priority: 'LOW', warnings: [], needs_review: false,
    ...overrides,
  }
}

function node(own_text: string, table_grids?: TableGrid[]) {
  return { ...makeResult().old_document.nodes[0], own_text, table_grids }
}

it('merges both node grids using the row spans and column mappings', async () => {
  const user = userEvent.setup()
  const oldGrid: TableGrid = {
    delimiter: 'PDF_GEOMETRY', span: span(0, 14), col_count: 3,
    rows: [{
      row_index: 5, span: span(0, 14), cells: [
        { col_index: 0, span: span(0, 2) },
        { col_index: 1, span: span(3, 5), continuation_spans: [span(6, 9)] },
        { col_index: 2, span: span(10, 14) },
      ],
    }],
  }
  const newGrid: TableGrid = {
    delimiter: 'PDF_GEOMETRY', span: span(0, 16), col_count: 3,
    rows: [{
      row_index: 7, span: span(0, 16), cells: [
        { col_index: 0, span: span(0, 2), continuation_spans: [span(3, 6)] },
        { col_index: 1, span: span(7, 9) },
        { col_index: 2, span: span(10, 16) },
      ],
    }],
  }
  const diff: TableCellDiff = {
    col_index_old: 1, col_index_new: 0, column_header: 'Giá',
    old_span: span(3, 5), new_span: span(0, 2), old_continuation_spans: [span(6, 9)], new_continuation_spans: [span(3, 6)],
    word_changes: [], entity_deltas: [], review_priority: 'HIGH', warnings: ['UNEXPLAINED_NUMBER_CHANGE'], needs_review: true,
  }
  const data = table({
    has_header: true, new_table_index: 1,
    columns: [
      { old_col: 0, new_col: 1, old_header: 'Mã', new_header: 'Mã', status: 'MATCHED' },
      { old_col: 1, new_col: 0, old_header: 'Giá', new_header: 'Đơn giá', status: 'MOVED' },
      { old_col: 2, new_col: null, old_header: 'Ghi chú', new_header: null, status: 'DELETED' },
      { old_col: null, new_col: 2, old_header: null, new_header: 'Đơn vị', status: 'ADDED' },
    ],
    rows: [
      tableRow({ row_key: 'K1', old_row_index: 4, new_row_index: 6, old_row_span: span(0, 14), new_row_span: span(0, 16), status: 'MODIFIED', cell_diffs: [diff] }),
      tableRow({ row_key: 'K2', old_row_index: 5, new_row_index: null, status: 'DELETED' }),
      tableRow({ row_key: 'K3', old_row_index: null, new_row_index: 7, status: 'ADDED' }),
      tableRow({ row_key: 'K4', old_row_index: 6, new_row_index: 8 }),
    ],
  })

  render(<TableDiffView tables={[data]} oldNode={node('😀A\n10\nVND\ncũ!!', [oldGrid])} newNode={node('20\nVND\n😀A\nthùng!', [oldGrid, newGrid])} />)

  const grid = screen.getByRole('table', { name: 'Bảng #1' })
  expect(screen.getByRole('heading', { name: 'Bảng #1 — Khoản 1 · Điều khoản 1' })).toBeInTheDocument()
  expect(screen.getByText(/1 ô đổi.*thêm 1 hàng \('K3'\).*xóa 1 hàng \('K2'\)/)).toBeInTheDocument()

  // No extra "Hàng" column or "Cũ/Mới" labels inside cells
  expect(within(grid).queryByRole('columnheader', { name: 'Hàng' })).toBeNull()
  expect(within(grid).queryByText('Cũ')).toBeNull()
  expect(within(grid).queryByText('Mới')).toBeNull()

  // Table-index move note is explained on demand
  await user.click(screen.getByRole('button', { name: /Đổi vị trí bảng: bảng 1 bản cũ sang bảng 2 bản mới/ }))
  expect(screen.getByText('Đổi vị trí bảng: bảng 1 bản cũ sang bảng 2 bản mới')).toBeInTheDocument()

  // Column rename, addition, deletion, and on-demand column reorder note
  const colHeaders = within(grid).getAllByRole('columnheader')
  expect(colHeaders.some((th) => th.querySelector('del')?.textContent === 'Giá' && th.querySelector('ins')?.textContent === 'Đơn giá')).toBe(true)
  expect(within(grid).getByText('Đơn vị').tagName).toBe('INS')
  expect(within(grid).getByText('Ghi chú').tagName).toBe('DEL')
  await user.click(within(grid).getByRole('button', { name: /Cột cũ 2 → mới 1/ }))
  expect(within(grid).getByText('Cột cũ 2 → mới 1')).toBeInTheDocument()

  expect(within(grid).getByRole('row', { name: /K2/ })).toHaveAttribute('data-status', 'DELETED')
  expect(within(grid).getByRole('row', { name: /K3/ })).toHaveAttribute('data-status', 'ADDED')
  expect(within(grid).getByRole('row', { name: /K4/ })).toHaveAttribute('data-status', 'UNCHANGED')

  const modified = within(grid).getByRole('row', { name: /K1/ })
  expect(within(modified).queryByRole('button', { name: /Đã chuyển từ hàng 5 sang hàng 7/ })).toBeNull()
  expect(within(modified).getByRole('rowheader', { name: /Đã sửa/ })).toBeInTheDocument()
  expect(within(modified).getByText('😀A')).toBeInTheDocument()
  expect(within(modified).getByText('cũ!!').tagName).toBe('DEL')
  expect(within(modified).getByText('thùng!').tagName).toBe('INS')
  const numeric = within(modified).getByRole('cell', { name: /Số liệu thay đổi chưa được giải thích/ })
  expect(numeric).toHaveClass('table-diff-emphasis')
  expect(numeric.querySelector('del')).toHaveTextContent(/^10$/u)
  expect(numeric.querySelector('ins')).toHaveTextContent(/^20$/u)
  expect(within(numeric).getByText('VND').closest('del, ins')).toBeNull()
  expect(numeric.querySelector('.table-cell-versions')).toBeNull()
  await user.click(within(numeric).getByRole('button', { name: /Số liệu thay đổi chưa được giải thích/ }))
  expect(within(numeric).getByText('Ưu tiên Cao')).toBeInTheDocument()
  expect(within(numeric).getByText('Cần xem lại')).toBeInTheDocument()
  expect(within(numeric).getByText('Số liệu thay đổi chưa được giải thích')).toBeInTheDocument()
})

it('shows all rows by default and folds or expands long unchanged runs from the keyboard', async () => {
  const user = userEvent.setup()
  const rows = Array.from({ length: 63 }, (_, index) => tableRow({
    row_key: `Mã ${index + 1}`, old_row_index: index, new_row_index: index,
    status: index === 31 ? 'MODIFIED' : 'UNCHANGED',
  }))
  render(<TableDiffView tables={[table({ rows })]} oldNode={null} newNode={null} />)

  // Default: ALL 63 data rows (+ 1 header row = 64 rows) are shown
  expect(screen.getAllByRole('row')).toHaveLength(64)
  expect(screen.getByText('Mã 1')).toBeInTheDocument()
  expect(screen.getByText('Mã 63')).toBeInTheDocument()

  // Folding long unchanged runs leaves 1 context row on each side of row 32 (Mã 31, Mã 32, Mã 33) + 2 stub rows + header = 6 rows
  const foldBtn = screen.getByRole('button', { name: 'Ẩn bớt 60 hàng không đổi' })
  await user.click(foldBtn)
  expect(screen.getAllByRole('row')).toHaveLength(6)
  for (const key of ['Mã 31', 'Mã 32', 'Mã 33']) expect(screen.getByText(key)).toBeInTheDocument()
  expect(screen.queryByText('Mã 30')).not.toBeInTheDocument()

  const firstStub = screen.getAllByRole('button', { name: 'Hiện 30 hàng không đổi' })[0]
  firstStub.focus()
  await user.keyboard('{Enter}')
  expect(firstStub).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByText('Mã 30')).toBeInTheDocument()
  expect(screen.queryByText('Mã 34')).not.toBeInTheDocument()

  await user.keyboard('{Enter}')
  expect(screen.queryByText('Mã 30')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Hiện tất cả (63 hàng)' }))
  expect(screen.getAllByRole('row')).toHaveLength(64)
})

it.each([
  ['REFUSED_IRREGULAR', 'cấu trúc bảng không đều'],
  ['INCOMPLETE_BUDGET', 'chưa hoàn tất do giới hạn xử lý'],
] as const)('warns about %s while retaining known added and deleted row text', (status, message) => {
  const rows = [
    tableRow({ status: 'DELETED', new_row_index: null, old_row_span: span(0, 10) }),
    tableRow({ status: 'ADDED', old_row_index: null, new_row_span: span(0, 11) }),
  ]
  render(<TableDiffView tables={[table({ table_status: status, rows })]} oldNode={node('Đã bỏ dòng')} newNode={node('Đã thêm mục')} />)

  expect(screen.getByRole('status')).toHaveTextContent(message)
  expect(screen.getByText('Đã bỏ dòng').tagName).toBe('DEL')
  expect(screen.getByText('Đã thêm mục').tagName).toBe('INS')
  expect(screen.queryByText('Không đổi')).not.toBeInTheDocument()
})

it('shows the warning when a refused response omits its rows and columns', () => {
  render(<TableDiffView tables={[table({ table_status: 'REFUSED_IRREGULAR', rows: undefined, columns: undefined })]} oldNode={null} newNode={null} />)
  expect(screen.getByRole('status')).toHaveTextContent('Cần kiểm tra thủ công')
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
})

it('distinguishes an index shift from an explicitly moved row and gives rows accessible status', () => {
  const rows = [
    tableRow({ row_key: 'Chèn', status: 'ADDED', old_row_index: null, new_row_index: 0 }),
    tableRow({ row_key: 'Sửa', status: 'MODIFIED', old_row_index: 0, new_row_index: 1 }),
    tableRow({ row_key: 'Chuyển', status: 'MOVED', old_row_index: 5, new_row_index: 2 }),
    tableRow({ row_key: 'Giữ', status: 'UNCHANGED', old_row_index: 2, new_row_index: 3 }),
  ]
  render(<TableDiffView tables={[table({ rows })]} oldNode={null} newNode={null} />)
  expect(screen.queryByRole('button', { name: /Đã chuyển từ hàng 1 sang hàng 2/ })).toBeNull()
  expect(screen.getByRole('button', { name: /Đã chuyển từ hàng 6 sang hàng 3/ })).toBeInTheDocument()
  for (const [key, status] of [['Chèn', 'Đã thêm'], ['Sửa', 'Đã sửa'], ['Chuyển', 'Đã chuyển'], ['Giữ', 'Không đổi']]) {
    expect(within(screen.getByRole('row', { name: new RegExp(key) })).getByRole('rowheader', {
      name: new RegExp(status),
    })).toBeInTheDocument()
  }
})

it('keeps a reordered table expanded even when every row is unchanged', () => {
  render(<TableDiffView tables={[table({ new_table_index: 1, rows: [tableRow({ row_key: 'A' })] })]} oldNode={null} newNode={null} />)
  expect(screen.getByRole('table')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Đổi vị trí bảng/ })).toBeInTheDocument()
  expect(screen.queryByText('Không có thay đổi trong bảng')).toBeNull()
})

it.each(['INCOMPLETE_BUDGET', 'REFUSED_IRREGULAR'] as const)('keeps the %s warning without a definitive cell count', (table_status) => {
  const rows = [tableRow({ status: 'MODIFIED', old_row_span: span(0, 3), new_row_span: span(0, 3) })]
  render(<TableDiffView tables={[table({ table_status, rows })]} oldNode={node('100')} newNode={node('150')} />)
  expect(screen.queryByText(/1 ô đổi/)).toBeNull()
  expect(screen.getByText(/Cần kiểm tra thủ công/)).toBeInTheDocument()
  expect(screen.getByText('100')).toBeInTheDocument()
  expect(screen.getByText('150')).toBeInTheDocument()
})

it('labels complete cell versions if a word span misses a spacing change', () => {
  const diff: TableCellDiff = {
    col_index_old: 0, col_index_new: 0, column_header: null,
    old_span: span(0, 6), new_span: span(0, 5),
    word_changes: [{ type: 'replace', old_span: span(3, 6), new_span: span(2, 5) }],
    entity_deltas: [], warnings: [], needs_review: false, review_priority: 'LOW',
  }
  const rows = [tableRow({ status: 'MODIFIED', cell_diffs: [diff] })]
  const { container } = render(<TableDiffView tables={[table({ rows })]} oldNode={node('A |100')} newNode={node('A|150')} />)
  expect(screen.getByText('Phiên bản cũ')).toBeInTheDocument()
  expect(screen.getByText('Phiên bản mới')).toBeInTheDocument()
  expect(container.querySelector('[data-side="old"]')?.textContent).toBe('Phiên bản cũA |100')
  expect(container.querySelector('[data-side="new"]')?.textContent).toBe('Phiên bản mớiA|150')
  expect(container.querySelector('del, ins')).toBeNull()
})

it('keeps cards calm when every table in a report paragraph carries the same review flags', () => {
  // A report parsed as one paragraph: the backend flags every table for review
  // because the headings around them differ. The paragraph shows the flags once.
  const text = 'Giảng viên\tTS. A\nLớp\t63K5\nBaseline\tPhương pháp đối chứng\nFastAPI\tFramework'
  const grid = (start: number, rows: [number, number, number][]): TableGrid => ({
    delimiter: 'TAB', span: span(start, rows.at(-1)![2]), col_count: 2,
    rows: rows.map(([a, b, c], i) => ({
      row_index: i, span: span(a, c),
      cells: [{ col_index: 0, span: span(a, b) }, { col_index: 1, span: span(b + 1, c) }],
    })),
  })
  const cover = grid(0, [[0, 10, 16], [17, 20, 25]])
  const glossary = grid(26, [[26, 34, 56], [57, 64, 74]])
  const newText = 'Giảng viên\tTS. A\nLớp\t63K5\nFastAPI\tFramework'
  const newGlossary = grid(26, [[26, 33, 43]])
  const flagged = { review_priority: 'HIGH' as const, warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'], needs_review: true }
  const columns = [
    { old_col: 0, new_col: 0, old_header: null, new_header: null, status: 'MATCHED' as const },
    { old_col: 1, new_col: 1, old_header: null, new_header: null, status: 'MATCHED' as const },
  ]
  const tables = [
    table({ ...flagged, table_index: 0, columns, rows: [
      tableRow({ old_row_index: 0, new_row_index: 0, old_row_span: span(0, 16), new_row_span: span(0, 16) }),
      tableRow({ old_row_index: 1, new_row_index: 1, old_row_span: span(17, 25), new_row_span: span(17, 25) }),
    ] }),
    table({ ...flagged, table_index: 1, new_table_index: 1, key_columns: [0], columns, rows: [
      tableRow({ row_key: 'Baseline', old_row_index: 0, new_row_index: null, old_row_span: span(26, 56), status: 'DELETED', ...flagged }),
      tableRow({ row_key: 'FastAPI', old_row_index: 1, new_row_index: 0, old_row_span: span(57, 74), new_row_span: span(26, 43) }),
    ] }),
  ]
  const base = makeResult()
  const asParagraph = (own: string, grids: TableGrid[]) =>
    ({ ...node(own, grids), node_type: 'PARAGRAPH' as const, number_label: null, title: null, section_context: null, parent_id: null })
  const paragraph = asParagraph(text, [cover, glossary])
  const newParagraph = asParagraph(newText, [cover, newGlossary])
  const row = { ...base.alignments[0], category: 'MODIFIED' as const, review_priority: 'HIGH' as const, needs_review: true,
    warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'], review_reasons: ['TABLE_REQUIRES_MANUAL_REVIEW'], table_diffs: tables }
  const result = makeResult({
    old_document: { ...base.old_document, nodes: [paragraph] },
    new_document: { ...base.new_document, nodes: [newParagraph] },
    alignments: [row],
  })

  render(<TableDiffView tables={tables} oldNode={paragraph} newNode={newParagraph} row={row} result={result} />)

  // The unchanged cover table folds; its only flags are the paragraph's own.
  expect(screen.getByText('Bảng #1 không đổi')).toBeInTheDocument()
  // No "— Đoạn văn" suffix, no repeated flags, no invented "Cột 1 / Cột 2" header.
  const heading = screen.getByRole('heading', { name: 'Bảng #2' })
  const card = heading.closest('.table-diff-card') as HTMLElement
  expect(within(card).queryByText('Ưu tiên Cao')).toBeNull()
  expect(within(card).queryByText('Cần xem lại')).toBeNull()
  expect(within(card).queryByText('Bảng cần kiểm tra thủ công')).toBeNull()
  expect(card.querySelector('thead')).toHaveClass('sr-only')
  // The deleted row still reads as deleted, without an extra warning icon.
  const deleted = card.querySelector('tr[data-status="DELETED"]') as HTMLElement
  expect(deleted.querySelector('del')).toHaveTextContent('Baseline')
  expect(deleted).toHaveTextContent('Đã xóa')
  expect(deleted.querySelector('.cell-notes-trigger')).toBeNull()
})

it('still flags the one table whose review flag differs from the others', () => {
  const columns = [{ old_col: 0, new_col: 0, old_header: 'A', new_header: 'A', status: 'MATCHED' as const }]
  const rows = [tableRow({ status: 'DELETED', row_key: 'x', new_row_index: null })]
  const tables = [
    table({ table_index: 0, has_header: true, columns, rows, review_priority: 'HIGH', warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'], needs_review: true }),
    table({ table_index: 1, has_header: true, columns, rows, review_priority: 'HIGH', warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'], needs_review: true }),
    table({ table_index: 2, has_header: true, columns, rows, review_priority: 'CRITICAL', warnings: ['CRITICAL_PRIORITY_CHANGE', 'TABLE_REQUIRES_MANUAL_REVIEW'], needs_review: true }),
  ]
  const base = makeResult()
  const row = { ...base.alignments[0], review_priority: 'CRITICAL' as const, needs_review: true,
    warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'], review_reasons: ['TABLE_REQUIRES_MANUAL_REVIEW'], table_diffs: tables }
  const result = makeResult({ alignments: [row] })
  render(<TableDiffView tables={tables} oldNode={node('x')} newNode={node('x')} row={row} result={result} />)

  const card = (n: number) => screen.getByRole('heading', { name: new RegExp(`^Bảng #${n}`) }).closest('.table-diff-card') as HTMLElement
  expect(within(card(1)).queryByText('Ưu tiên Cao')).toBeNull()
  expect(within(card(3)).getByText('Ưu tiên Nghiêm trọng')).toBeInTheDocument()
})
