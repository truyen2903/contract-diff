import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { makeResult } from './test/fixtures'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('ContractDiff shell', () => {
  it('opens the comparison form and validates empty text locally', async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/i }))
    expect(screen.getByRole('heading', { name: 'So sánh hợp đồng' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /Văn bản/i })).toHaveAttribute('aria-controls', 'comparison-panel')
    expect(screen.getByRole('tabpanel', { name: 'Văn bản' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    expect(screen.getByText('Nhập đủ nội dung phiên bản cũ và phiên bản mới.')).toBeInTheDocument()
  })

  it('switches to PDF mode without sending a request', async () => {
    const user = userEvent.setup()
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/i }))
    await user.click(screen.getAllByRole('tab', { name: /PDF \(kể cả bản scan\)/i })[0])
    expect(screen.getAllByText('Kéo thả hoặc chọn PDF')).toHaveLength(2)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('renders one merged table in the results with cell text from both versions', async () => {
    const base = makeResult()
    const result = makeResult({
      new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], own_text: 'Giá trị là -10.' }] },
      alignments: [{
        ...base.alignments[0],
        table_diffs: [{
          table_index: 0, table_status: 'COMPLETE', has_header: false, key_columns: [],
          columns: [{ old_col: 0, new_col: 0, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' }],
          rows: [{
            row_key: null, old_row_index: 0, new_row_index: 0, old_row_span: null, new_row_span: null,
            status: 'MODIFIED', review_priority: 'LOW', warnings: [], needs_review: false,
            cell_diffs: [{
              col_index_old: 0, col_index_new: 0, column_header: 'Giá',
              old_span: { start: 11, end: 13 }, new_span: { start: 11, end: 14 },
              word_changes: [], entity_deltas: [], review_priority: 'LOW', warnings: [], needs_review: false,
            }],
          }],
          review_priority: 'LOW', warnings: [], needs_review: false,
        }],
      }],
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(result))))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))

    const table = await screen.findByRole('table', { name: 'Bảng #1' })
    expect(screen.getAllByRole('table')).toHaveLength(1)
    const cell = within(table).getByRole('cell', { name: /Số liệu thay đổi/ })
    expect(cell.querySelector('del')?.textContent).toBe('10')
    expect(cell.querySelector('ins')?.textContent).toBe('-10')
  })
})
