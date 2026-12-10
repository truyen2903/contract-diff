import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { ComparisonForm } from './components/ComparisonForm'
import { FullDocumentView } from './components/FullDocumentView'
import { ResultSummary } from './components/ResultSummary'
import { TableDiffView } from './components/TableDiffView'
import { reasonLabel } from './semanticStage'
import type { CompactNode, Span, StructuredResult } from './types'

afterEach(cleanup)

const fixtures = Object.entries(import.meta.glob<StructuredResult>('./test/fixtures-real/*.json', {
  eager: true, import: 'default',
})).map(([path, result]) => [path.split('/').at(-1)!.replace('.json', ''), result] as const)

function renderDocument(result: StructuredResult) {
  return render(<FullDocumentView result={result} selected={0} onSelectClause={vi.fn()}
    onScrollActiveClause={vi.fn()} onJumpToRow={vi.fn()} />)
}

const marks = (table: Element) => [
  table.querySelectorAll('del.diff-mark.deleted').length,
  table.querySelectorAll('ins.diff-mark.inserted').length,
  table.querySelectorAll('tr.table-row-moved').length,
]

type Side = 'old' | 'new'

function readSide(element: Element, side: Side) {
  const copy = element.cloneNode(true) as Element
  copy.querySelectorAll(`.sr-only, button, .inline-arrow, .doc-move-symbol, ${side === 'old' ? 'ins' : 'del'}`)
    .forEach((node) => node.remove())
  return copy.textContent ?? ''
}

const compact = (text: string) => text.replace(/\s+/gu, ' ').trim()
const sourceSlice = (node: CompactNode, span: Span) => [...node.own_text].slice(span.start, span.end).join('')

function expectSourceCharacters(visible: string, source: string, context: string) {
  const remaining = new Map<string, number>()
  for (const char of visible.replace(/\s/gu, '')) remaining.set(char, (remaining.get(char) ?? 0) + 1)
  for (const char of source.replace(/\s/gu, '')) remaining.set(char, (remaining.get(char) ?? 0) - 1)
  expect([...remaining].filter(([, count]) => count < 0), context).toEqual([])
}

it.each(fixtures)('%s preserves both versions and matches Song song table markup', (_, result) => {
  const { container } = renderDocument(result)
  expect(container.querySelector('.full-clause-fallback, .table-cell-versions')).toBeNull()
  const renderedTables = {
    old: new Map<string, Element>(),
    new: new Map<string, Element>(),
  }
  const totals = [0, 0, 0]
  result.alignments.forEach((row, rowIndex) => {
    const oldNode = result.old_document.nodes.find((node) => node.node_id === row.old_node_id) ?? null
    const newNode = result.new_document.nodes.find((node) => node.node_id === row.new_node_id) ?? null

    for (const diff of row.table_diffs ?? []) {
      expect(diff.table_status).toBe('COMPLETE')
      const destination = diff.new_node_id
        ? result.alignments.findIndex((candidate) => candidate.new_node_id === diff.new_node_id)
        : rowIndex
      const selector = `table[aria-label="Bảng #${diff.table_index + 1}"]`
      const table = container.querySelector(`#full-clause-${destination} ${selector}`)!
      expect(table).toBeInTheDocument()
      const comparison = render(<TableDiffView tables={[diff]} oldNode={oldNode} newNode={newNode} row={row} result={result} />)
      // Unchanged tables in Song song start collapsed.
      const openTable = within(comparison.container).queryByRole('button', { name: 'Hiện bảng' })
      if (openTable) fireEvent.click(openTable)
      const sideBySide = comparison.container.querySelector(selector)!
      expect(sideBySide).toBeInTheDocument()
      expect(marks(table)).toEqual(marks(sideBySide))
      marks(table).forEach((count, index) => { totals[index] += count })
      comparison.unmount()

      for (const side of ['old', 'new'] as const) {
        const nodeId = side === 'old' ? row.old_node_id : diff.new_node_id ?? row.new_node_id
        const gridIndex = side === 'old' ? diff.table_index : diff.new_table_index ?? diff.table_index
        const { nodes } = side === 'old' ? result.old_document : result.new_document
        const node = nodes.find((item) => item.node_id === nodeId)!
        const grid = node.table_grids![gridIndex]
        const wrapper = table.closest('.full-clause-tables')!
        renderedTables[side].set(`${nodeId}:${gridIndex}`, wrapper)
        const cellText = Array.from(table.querySelectorAll('td, th[data-col-status], tbody th'))
          .map((cell) => readSide(cell, side)).join(' ')
        const details = wrapper.querySelector('.full-table-source-text')
        expectSourceCharacters(cellText + (details ? readSide(details, side) : ''),
          sourceSlice(node, grid.span), `${side} ${node.number_label}, bảng ${gridIndex + 1}`)

        for (const sourceRow of grid.rows) {
          const diffRowIndex = diff.rows.findIndex((item) => {
            const span = side === 'old' ? item.old_row_span : item.new_row_span
            return span?.start === sourceRow.span.start && span.end === sourceRow.span.end
          })
          if (diffRowIndex < 0) continue  // The grid header and retained source text are checked above.
          const renderedRow = table.querySelectorAll<HTMLTableRowElement>('tbody > tr[data-status]')[diffRowIndex]
          for (const cell of sourceRow.cells) {
            const column = diff.columns.findIndex((item) => (side === 'old' ? item.old_col : item.new_col) === cell.col_index)
            const header = table.querySelectorAll<HTMLTableCellElement>('thead th[data-col-status]')[column]
            const source = [cell.span, ...(cell.continuation_spans ?? [])].map((span) => sourceSlice(node, span)).join('\n')
            const cellElement = renderedRow.cells[header.cellIndex]
            expect(compact(readSide(cellElement, side)), `${side} row ${sourceRow.row_index} col ${cell.col_index}`).toContain(compact(source))
          }
        }
      }
    }
  })
  expect(totals[0]).toBeGreaterThan(0)
  expect(totals[1]).toBeGreaterThan(0)
  const moved = result.alignments.flatMap((row) => row.table_diffs ?? []).flatMap((table) => table.rows)
    .filter((row) => row.status === 'MOVED' || row.status === 'MOVED_AND_MODIFIED')
  expect(totals[2]).toBe(moved.length)

  result.alignments.forEach((row, index) => {
    const clause = container.querySelector(`#full-clause-${index}`)!
    for (const side of ['old', 'new'] as const) {
      const { nodes } = side === 'old' ? result.old_document : result.new_document
      const node = nodes.find((item) => item.node_id === (side === 'old' ? row.old_node_id : row.new_node_id))
      if (!node) continue
      const source = [...node.own_text]
      const grids = (node.table_grids ?? []).map((grid, gridIndex) => ({ ...grid, gridIndex }))
        .sort((a, b) => b.span.start - a.span.start)
      for (const grid of grids) {
        expect(renderedTables[side].has(`${node.node_id}:${grid.gridIndex}`)).toBe(true)
        source.splice(grid.span.start, grid.span.end - grid.span.start)
      }
      const visible = Array.from(clause.querySelectorAll('.full-clause-text:not(.full-table-source-text) p'))
        .map((paragraph) => readSide(paragraph, side)).join('')
      expect(visible, `${side} ${node.node_id} prose`).toBe(source.join(''))
    }
  })
})

function fixture(prefix: string): StructuredResult {
  return fixtures.find(([name]) => name.startsWith(prefix))![1]
}

it('preserves prose marks around swapped and cross-clause tables', () => {
  const swap = renderDocument(fixture('05'))
  const clause = swap.container.querySelector('#full-clause-2')!
  expect(clause.querySelectorAll('.full-clause-text del.doc-diff-del')).toHaveLength(2)
  expect(clause.querySelectorAll('.full-clause-text ins.doc-diff-ins')).toHaveLength(2)
  swap.unmount()

  const moved = renderDocument(fixture('53'))
  const source = moved.container.querySelector('#full-clause-2')!
  const destination = moved.container.querySelector('#full-clause-3')!
  expect(source.querySelector('.full-clause-text del.doc-diff-del')).toBeInTheDocument()
  expect(source.querySelector('.full-clause-text ins.doc-diff-ins')).toBeInTheDocument()
  expect(source.querySelector('table')).toBeNull()
  expect(destination.querySelectorAll('table')).toHaveLength(2)
  expect(destination.querySelector('.full-clause-text ins.doc-diff-ins')).toHaveTextContent('Bảng danh mục')
})

it('preserves both raw versions and their own tables when moved-table prose evidence is invalid', () => {
  const result = structuredClone(fixture('53'))
  const row = result.alignments[3]
  row.word_changes[0].new_span!.end = Number.MAX_SAFE_INTEGER
  const { container } = renderDocument(result)
  for (const index of [2, 3]) {
    for (const side of ['old', 'new'] as const) {
      const nodeId = side === 'old' ? result.alignments[index].old_node_id : result.alignments[index].new_node_id
      const nodes = side === 'old' ? result.old_document.nodes : result.new_document.nodes
      const node = nodes.find((candidate) => candidate.node_id === nodeId)!
      const version = container.querySelector(`#full-clause-${index} .full-fallback-side[data-side="${side}"]`)!
      expect(version).toBeInTheDocument()
      expect(version.querySelectorAll('table')).toHaveLength(node.table_grids?.length ?? 0)
      expect(version.querySelector('del, ins')).toBeNull()
      expect([...version.children].slice(1).map((element) => element.textContent).join('')).toBe(node.own_text)
    }
  }
})

it('keeps a changed wrapped cell at token level and leaves pure rewrap unmarked', () => {
  const changed = renderDocument(fixture('01'))
  const insertion = [...changed.container.querySelectorAll('tbody ins.diff-mark.inserted')]
    .find((mark) => compact(mark.textContent ?? '') === 'đã kiểm định')!
  expect(insertion).toBeInTheDocument()
  expect(compact(readSide(insertion.closest('td, th')!, 'new'))).toBe('Van một chiều đã kiểm định')
  expect(insertion.closest('td, th')!.querySelector('del')).toBeNull()
  changed.unmount()

  const split = renderDocument(fixture('58'))
  const deletion = [...split.container.querySelectorAll('tbody del.diff-mark.deleted')]
    .find((mark) => compact(mark.textContent ?? '') === 'cổng DN125 và van')!
  expect(deletion).toBeInTheDocument()
  expect(compact(readSide(deletion.closest('td, th')!, 'new'))).toBe('Van một chiều DN125')
  split.unmount()

  const rewrap = renderDocument(fixture('60'))
  const cell = within(rewrap.container).getByRole('rowheader', { name: /^Máy bơm chìm nước thải thân gang cánh hở/u })
  expect(cell.querySelector('del, ins, .table-cell-versions')).toBeNull()
  expect(rewrap.container.querySelector('.table-cell-versions')).toBeNull()
})

it('exposes row-shared warnings in the top summary for a long result', () => {
  const example = fixture('53')
  const code = 'STRUCTURAL_SCOPE_CHANGED'
  const reasons = [
    code, 'STRUCTURAL_OPERATIVE_ORDER_CHANGED', 'STRUCTURAL_REFERENCE_TARGET_CHANGED', 'SENSITIVE_PROVISION_RENUMBERED',
  ]
  for (const reason of reasons) expect(reasonLabel(reason)).not.toBe(reason)
  const row = { ...example.alignments[2], warnings: [code], review_reasons: [code], needs_review: true }
  const result = { ...example, warnings: [code], alignments: Array.from({ length: 760 }, () => row) }
  render(<ResultSummary result={result} counts={{ changed: 760, semantic: 0, review: 760 }} />)
  const trigger = screen.getByRole('button', { name: /1 cảnh báo/ })
  fireEvent.click(trigger)
  expect(screen.getByRole('status', { name: 'Danh sách cảnh báo' })).toHaveTextContent(reasonLabel(code))
})

it.each(['contract.docx', 'notes.txt'])('reports %s as an invalid PDF upload', (filename) => {
  const onComplete = vi.fn()
  const { container } = render(<ComparisonForm onComplete={onComplete} />)
  fireEvent.click(screen.getByRole('tab', { name: 'PDF kỹ thuật số' }))
  fireEvent.change(container.querySelector('[data-side="old"] input')!, { target: { files: [new File(['doc'], filename)] } })
  fireEvent.change(container.querySelector('[data-side="new"] input')!, { target: { files: [new File(['pdf'], 'new.pdf')] } })
  fireEvent.click(screen.getByRole('button', { name: 'Phân tích phiên bản' }))
  const alert = screen.getByRole('alert')
  expect(alert).toHaveTextContent('Chế độ PDF chỉ hỗ trợ tệp .pdf.')
  expect(alert).not.toHaveTextContent('Overlay')
  expect(onComplete).not.toHaveBeenCalled()
})
