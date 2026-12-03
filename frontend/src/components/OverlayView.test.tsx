import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { makeResult } from '../test/fixtures'
import { OverlayView } from './OverlayView'
import { TableOverlay } from './TableOverlay'

describe('OverlayView', () => {
  afterEach(cleanup)
  it('highlights Python code-point spans after a supplementary Unicode character', () => {
    const result = makeResult()
    result.old_document.nodes[0].own_text = '📄 Giá 10 đồng.'
    result.new_document = { ...result.new_document, nodes: [{ ...result.old_document.nodes[0], own_text: '📄 Giá 20 đồng.' }] }
    result.alignments[0].word_changes = [{ type: 'replace', old_span: { start: 6, end: 8 }, new_span: { start: 6, end: 8 } }]
    const { container } = render(<OverlayView result={result} />)
    expect(container.querySelector('.ov-del')).toHaveTextContent('đã xóa') // toolbar legend
    expect(container.querySelector('.ov-text .ov-del')).toHaveTextContent(/^10$/)
    expect(container.querySelector('.ov-text .ov-ins')).toHaveTextContent(/^20$/)
    expect(container.querySelector('.ov-text')).toHaveTextContent('📄 Giá 1020 đồng.')
  })

  it('keeps source line breaks and lets readers hide unchanged content and review notes', () => {
    const result = makeResult()
    result.old_document.nodes[0].own_text = 'Dòng thứ nhất\nDòng thứ hai'
    result.new_document = { ...result.new_document, nodes: [{ ...result.old_document.nodes[0] }] }
    result.alignments[0] = { ...result.alignments[0], category: 'UNCHANGED', word_changes: [], warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'] }
    const { container } = render(<OverlayView result={result} />)
    expect(container.querySelector('.ov-text')?.textContent).toBe('Dòng thứ nhất\nDòng thứ hai')
    fireEvent.click(screen.getByLabelText('Ẩn ghi chú'))
    expect(container.querySelector('.overlay-view')).toHaveClass('hide-notes')
    fireEvent.click(screen.getByLabelText('Ẩn phần không đổi'))
    expect(container.querySelector('.ov-block')).not.toBeInTheDocument()
  })

  it('reads table cell spans using the same Unicode coordinates as the backend', () => {
    const grid = { delimiter: 'TAB', span: { start: 1, end: 3 }, col_count: 1, rows: [{ row_index: 0, span: { start: 1, end: 3 }, cells: [{ col_index: 0, span: { start: 1, end: 3 } }] }] }
    const { container } = render(<TableOverlay oldGrid={grid} newGrid={grid} oldText="📄10" newText="📄20" diff={{
      table_index: 0, table_status: 'COMPLETE', has_header: false, key_columns: [],
      columns: [{ old_col: 0, new_col: 0, old_header: null, new_header: null, status: 'MATCHED' }],
      rows: [{ row_key: null, old_row_index: 0, new_row_index: 0, old_row_span: grid.span, new_row_span: grid.span, status: 'MODIFIED', review_priority: 'MEDIUM', cell_diffs: [], warnings: [], needs_review: false }],
      review_priority: 'MEDIUM', warnings: [], needs_review: false,
    }} />)
    expect(container.querySelector('td .ov-del')).toHaveTextContent(/^10$/)
    expect(container.querySelector('td .ov-ins')).toHaveTextContent(/^20$/)
  })
})
