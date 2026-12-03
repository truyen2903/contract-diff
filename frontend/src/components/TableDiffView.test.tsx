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

it('merges both node grids using the row spans and column mappings', () => {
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
  expect(screen.getByText('Bảng cũ 1 → mới 2')).toBeInTheDocument()
  expect(within(grid).getByText('Cột cũ 2 → mới 1')).toBeInTheDocument()
  expect(within(grid).getByText('Cột đổi vị trí')).toHaveAttribute('data-status', 'REORDERED')
  expect(within(grid).getByText('Tiêu đề đã sửa')).toHaveAttribute('tabindex', '0')
  expect(within(grid).getByText('Cột đã thêm')).toBeInTheDocument()
  expect(within(grid).getByText('Cột đã xóa')).toBeInTheDocument()
  for (const [label, status] of [['Đã sửa', 'MODIFIED'], ['Đã thêm', 'ADDED'], ['Đã xóa', 'DELETED'], ['Không đổi', 'UNCHANGED']]) {
    expect(within(grid).getByText(label)).toHaveAttribute('data-status', status)
  }

  const modified = within(grid).getByRole('row', { name: /K1/ })
  expect(within(modified).getByText('Hàng cũ 5 → mới 7')).toBeInTheDocument()
  expect(within(modified).getByText('😀A')).toBeInTheDocument()
  expect(within(modified).getByText('cũ!!').tagName).toBe('DEL')
  expect(within(modified).getByText('thùng!').tagName).toBe('INS')
  const numeric = within(modified).getByRole('cell', { name: /Số liệu thay đổi chưa được giải thích/ })
  expect(numeric).toHaveClass('table-diff-emphasis')
  expect(numeric.querySelector('del')).toHaveProperty('textContent', '10\nVND')
  expect(numeric.querySelector('ins')).toHaveProperty('textContent', '20\nVND')
  expect(within(numeric).getByText('Ưu tiên HIGH')).toBeInTheDocument()
  expect(within(numeric).getByText('Cần xem lại')).toBeInTheDocument()
})

it('shows one context row on each side and expands or collapses unchanged runs from the keyboard', async () => {
  const user = userEvent.setup()
  const rows = Array.from({ length: 63 }, (_, index) => tableRow({
    row_key: `Mã ${index + 1}`, old_row_index: index, new_row_index: index,
    status: index === 31 ? 'MODIFIED' : 'UNCHANGED',
  }))
  render(<TableDiffView tables={[table({ rows })]} oldNode={null} newNode={null} />)

  const changes = screen.getByRole('button', { name: 'Chỉ hiện thay đổi' })
  const all = screen.getByRole('button', { name: 'Tất cả hàng' })
  expect(changes).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getAllByRole('row')).toHaveLength(6)
  for (const key of ['Mã 31', 'Mã 32', 'Mã 33']) expect(screen.getByText(key)).toBeInTheDocument()
  expect(screen.queryByText('Mã 30')).not.toBeInTheDocument()
  const firstStub = screen.getAllByRole('button', { name: 'Mở rộng 30 hàng không đổi' })[0]
  firstStub.focus()
  await user.keyboard('{Enter}')
  expect(firstStub).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByText('Mã 30')).toBeInTheDocument()
  expect(screen.queryByText('Mã 34')).not.toBeInTheDocument()
  await user.keyboard('{Enter}')
  expect(screen.queryByText('Mã 30')).not.toBeInTheDocument()
  await user.click(all)
  expect(all).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getAllByRole('row')).toHaveLength(64)
  await user.click(changes)
  expect(screen.getAllByRole('row')).toHaveLength(6)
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
