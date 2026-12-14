import { createHash } from 'node:crypto'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { DiffPane } from './components/DiffPane'
import { FullDocumentView } from './components/FullDocumentView'
import { InlineDiffView } from './components/InlineDiffView'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { buildFullDocumentEntries } from './fullDocument'
import { makeResult } from './test/fixtures'
import type { CompactNode, OcrComparisonResult, OcrSideScope, StructuredResult, TableDiffResult, TableGrid } from './types'

afterEach(cleanup)

const grid: TableGrid = {
  delimiter: 'TAB', span: { start: 2, end: 5 }, col_count: 2,
  rows: [{ row_index: 0, span: { start: 2, end: 5 }, cells: [
    { col_index: 0, span: { start: 2, end: 3 } }, { col_index: 1, span: { start: 4, end: 5 } },
  ] }],
}
const table: TableDiffResult = {
  table_index: 0, has_header: false, table_status: 'COMPLETE', key_columns: [],
  columns: [], rows: [{
    row_key: null, old_row_index: 0, new_row_index: 0, old_row_span: grid.span, new_row_span: grid.span,
    cell_diffs: [], status: 'UNCHANGED', warnings: [], needs_review: false, review_priority: 'LOW',
  }],
  review_priority: 'LOW', warnings: [], needs_review: false,
}

function resultFixture() {
  const result = makeResult()
  const row = result.alignments[0]
  Object.assign(row, { category: 'UNCHANGED', needs_review: false, review_reasons: [], word_changes: [] })
  const source = result.old_document.nodes[0]
  function node(page: number, raw: number): CompactNode {
    return {
      ...source, own_text: '😀\nA\tB', table_grids: [grid],
      source_segments: [{ page, raw_exact: true, own_start: 0, own_end: 5,
        clean_start: raw, clean_end: raw + 5, raw_start: raw, raw_end: raw + 5 }],
    }
  }
  result.old_document = { ...result.old_document, page_count: 8, nodes: [node(5, 10)] }
  result.new_document = { ...result.new_document, page_count: 8, nodes: [node(2, 20)] }
  return result
}

function scanFixture(): OcrComparisonResult {
  const result = resultFixture()
  function scope(page: number, provenance_runs: OcrSideScope['pages'][number]['provenance_runs']): OcrSideScope {
    const range = { first_page: page, last_page: page + 1 }
    return {
      kind: 'SCAN', physical_page_count: 8, revision: 's1', range,
      selection: { ...range, policy: 'AUTO_MIXED', language: 'vie' },
      warning_codes: [], edits_truncated: false,
      pages: [page, page + 1].map((physicalPage) => ({
        page: physicalPage, recognition_status: 'COMPLETE', review_status: 'CHECKED_AGAINST_IMAGE',
        recognition_revision: 'r1', review_revision: 'v1', recognition_source: 'OCR',
        provenance_runs: physicalPage === page ? provenance_runs : [], critical_spans: [], warning_codes: [],
        failed_attempt_warning_codes: [], excluded_line_ids: [], edited_line_count: 0, edits: [], tables: [],
      })),
    }
  }
  return {
    ...result,
    scan_ocr: {
      review_required: true, processing_status: 'COMPLETE', transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED',
      old: scope(5, [{ kind: 'OCR', span: [10, 11], recognition_span: [0, 1] },
        { kind: 'USER_EDITED', span: [12, 15] }]),
      new: scope(2, [{ kind: 'PDF_TEXT', span: [20, 21], recognition_span: [0, 1] },
        { kind: 'PDF_TEXT', span: [22, 25], recognition_span: [2, 5] }]),
    },
  }
}

const noop = vi.fn()
const full = (result: StructuredResult) =>
  <FullDocumentView result={result} selected={0} onSelectClause={noop} onScrollActiveClause={noop} onJumpToRow={noop} />
const tree = (result: StructuredResult) => <StructuralTree result={result} selected={0} onSelect={noop} />
const panes = (result: StructuredResult) => <>
  <DiffPane result={result} row={result.alignments[0]} side="old" />
  <DiffPane result={result} row={result.alignments[0]} side="new" />
</>
const inline = (result: StructuredResult) => <InlineDiffView result={result} row={result.alignments[0]} />
const tables = (result: StructuredResult, data: TableDiffResult[] = []) =>
  <TableDiffView tables={data} result={result} row={result.alignments[0]}
    oldNode={result.old_document.nodes[0]} newNode={result.new_document.nodes[0]} />

it.each([['Toàn văn', full], ['Song song', panes], ['Gộp', inline], ['Cây điều khoản', tree]] as const)(
  '%s shows each side’s own provenance on the physical pages of an unchanged row', (_name, view) => {
    const { container } = render(view(scanFixture()))
    const old = container.querySelector('[data-provenance-side="old"]')!
    const newer = container.querySelector('[data-provenance-side="new"]')!
    expect(old).toHaveTextContent(/Bản cũ.*Trang 5.*OCR thử nghiệm.*Đã chỉnh sửa thủ công/u)
    expect(newer).toHaveTextContent(/Bản mới.*Trang 2.*Trích xuất trực tiếp/u)
    expect(newer).not.toHaveTextContent('OCR thử nghiệm')
  },
)

it('slices exact evidence in code points and identifies inexact sources as page evidence', () => {
  const result = scanFixture()
  const newNode = result.new_document.nodes[0]
  newNode.raw_offsets_exact = false
  newNode.source_segments[0].raw_exact = false
  result.scan_ocr.new.pages[0].warning_codes = ['TABLE_REQUIRES_MANUAL_REVIEW']
  const { container } = render(panes(result))
  const old = within(container.querySelector('.diff-pane.old')!)
  fireEvent.click(old.getByText('Bằng chứng nguồn'))
  expect(old.getByText('😀', { selector: 'q' })).toBeVisible()
  expect(old.getByText('A\tB', { selector: 'q', normalizer: (value) => value })).toBeVisible()
  const newer = within(container.querySelector('.diff-pane.new')!)
  expect(newer.getByText('Tham chiếu theo trang')).toBeVisible()
  fireEvent.click(newer.getByText('Bằng chứng nguồn'))
  expect(newer.getByText('Bảng cần kiểm tra thủ công')).toBeVisible()
  expect(newer.queryByText('Trích xuất trực tiếp')).toBeNull()
  expect(newer.queryByText('😀', { selector: 'q' })).toBeNull()
})

it('keeps a multi-page node’s excerpts separate when raw offsets repeat across pages', () => {
  const result = scanFixture()
  const old = result.old_document.nodes[0]
  const source = old.source_segments[0]
  old.source_segments = [
    { ...source, own_end: 1, raw_end: 11, clean_end: 11 },
    { ...source, page: 6, own_start: 2, clean_end: 13, raw_end: 13 },
  ]
  result.scan_ocr.old.pages[1].provenance_runs = [{ kind: 'USER_EDITED', span: [10, 13] }]
  render(<DiffPane result={result} row={result.alignments[0]} side="old" />)
  fireEvent.click(screen.getByText('Bằng chứng nguồn'))
  expect(screen.getByText('😀', { selector: 'q' }).closest('details div')).toHaveTextContent(/Trang 5.*OCR thử nghiệm/u)
  expect(screen.getByText('A\tB', { selector: 'q', normalizer: (value) => value }).closest('details div'))
    .toHaveTextContent(/Trang 6.*Đã chỉnh sửa thủ công/u)
})

it('scopes table provenance to its grid and resolves the moved destination node', () => {
  const result = scanFixture()
  const node = result.new_document.nodes[0]
  result.new_document.nodes = [
    { ...node, source_segments: [{ ...node.source_segments[0], page: 3 }] },
    { ...node, node_id: 'destination', table_grids: [grid, grid] },
  ]
  result.scan_ocr.old.pages[0].tables = [{
    table_id: 'boundary', assessment: 'STRUCTURED', row_count: 1, column_count: 2,
    warning_codes: ['OCR_TABLE_PAGE_BOUNDARY'], transcript_spans: [],
    node_id: result.old_document.nodes[0].node_id, table_index: 0,
  }]
  const { container } = render(tables(result, [{ ...table, new_table_index: 1, new_node_id: 'destination' }]))
  const old = container.querySelector('[data-provenance-side="old"]')!
  const newer = container.querySelector('[data-provenance-side="new"]')!
  expect(old).toHaveTextContent(/Bản cũ.*Trang 5.*Đã chỉnh sửa thủ công/u)
  expect(old).not.toHaveTextContent('OCR thử nghiệm')
  expect(newer).toHaveTextContent(/Bản mới.*Trang 2.*Trích xuất trực tiếp/u)
  expect(newer).not.toHaveTextContent('Trang 3')
  expect(container.querySelector('.source-provenance details')?.textContent).toContain('ranh giới trang')
})

it('keeps page evidence for a refused table whose region has a page link but no grid', () => {
  const result = scanFixture()
  result.old_document.nodes[0].table_grids = []
  result.scan_ocr.old.pages[0].tables.push({
    table_id: 'refused', assessment: 'UNASSESSED', row_count: null, column_count: null,
    warning_codes: ['TABLE_REQUIRES_MANUAL_REVIEW'], transcript_spans: [],
    node_id: result.old_document.nodes[0].node_id, table_index: 0,
  })
  const { container } = render(tables(result, [{ ...table, rows: [], table_status: 'REFUSED_IRREGULAR' }]))
  const old = container.querySelector('[data-provenance-side="old"]')
  expect(old).toHaveTextContent(/Bản cũ.*Trang 5.*Tham chiếu theo trang/u)
  expect(old).not.toHaveTextContent('OCR thử nghiệm')
})

it.each([['Toàn văn', full], ['Gộp', inline], ['Song song', tables]] as const)(
  '%s surfaces unresolved table regions without a node or table diff', (_name, view) => {
    const result = scanFixture()
    result.scan_ocr.old.pages[1].tables.push({
      table_id: 'unresolved-1', assessment: 'UNASSESSED', row_count: null, column_count: null,
      warning_codes: ['TABLE_REQUIRES_MANUAL_REVIEW'], transcript_spans: [], node_id: null, table_index: null,
    })
    render(view(result))
    const region = screen.getByRole('region', { name: 'Vùng bảng cần kiểm tra thủ công' })
    expect(region).toHaveTextContent(/Bản cũ.*Trang 6/u)
    expect(within(region).queryByRole('table')).toBeNull()
  },
)

it('does not collapse an unchanged row with edited sources even without row warnings', () => {
  const result = scanFixture()
  result.scan_ocr.old.pages[0].provenance_runs.shift()
  expect(buildFullDocumentEntries(result)[0].collapsible).toBe(false)
})

it('preserves the P8a UTF-8 markup bytes for a non-OCR text and table comparison', () => {
  const result = resultFixture()
  result.alignments[0].table_diffs = [table]
  const markup = renderToStaticMarkup(<>{full(result)}{panes(result)}{inline(result)}{tree(result)}{tables(result, [table])}</>)
  expect(createHash('sha256').update(markup, 'utf8').digest('hex')).toBe('24414fa22119c438fa83c94868bbed47ffab22a9660c4925a04fb0321ce68234')
})
