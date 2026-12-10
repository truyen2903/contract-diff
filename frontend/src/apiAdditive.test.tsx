import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { ApiError, comparePdf, compareText, formatApiError } from './api'
import { ComparisonForm } from './components/ComparisonForm'
import { TableDiffView } from './components/TableDiffView'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, StructuredResult, TableDiffResult, TableGrid } from './types'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function makeNode(id: string, overrides: Partial<CompactNode> = {}): CompactNode {
  const ownText = overrides.own_text ?? 'Nội dung điều khoản mẫu.'
  return {
    node_id: id,
    node_type: 'CLAUSE',
    parent_id: null,
    own_text: ownText,
    section_context: null,
    number_label: null,
    title: null,
    warnings: [],
    body_offset: 0,
    raw_offsets_exact: true,
    source_segments: [{
      page: 1,
      own_start: 0,
      own_end: ownText.length,
      clean_start: 0,
      clean_end: ownText.length,
      raw_start: 0,
      raw_end: ownText.length,
      raw_exact: true,
    }],
    ...overrides,
  }
}

function makeAlignment(overrides: Partial<AlignmentRow> = {}): AlignmentRow {
  return {
    old_node_id: 'n0001',
    new_node_id: 'n0001',
    node_type: 'CLAUSE',
    category: 'UNCHANGED',
    alignment_stage: 'CLAUSE',
    parent_status: 'SAME',
    parent_changed: false,
    similarity_score: 1,
    alignment_confidence: 1,
    second_best_gap: 1,
    alternative_candidates: [],
    warnings: [],
    needs_review: false,
    word_changes: [],
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'LOW',
    review_reasons: [],
    change_types: [],
    label_change: null,
    relation_ids: [],
    table_diffs: [],
    moved_text: [],
    ...overrides,
  }
}

async function openResultsWithPayload(payload: StructuredResult) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Bản cũ')
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Bản mới')
  await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  return user
}

describe('Item 1: Error body side ("old" | "new") vs legacy unsided errors', () => {
  it('highlights only the failing slot and names side + picked file when both uploads share identical filenames', async () => {
    const user = userEvent.setup()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(
        JSON.stringify({
          error_code: 'INVALID_OR_ENCRYPTED_PDF',
          detail: 'contract.pdf: không phải tệp PDF',
          side: 'new',
        }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      ))
      .mockResolvedValueOnce(new Response(
        JSON.stringify({
          error_code: 'STRUCTURE_TOO_LARGE',
          detail: 'contract.pdf: structure exceeds 3000 nodes',
          side: 'old',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ))
    vi.stubGlobal('fetch', fetchMock)

    const { container } = render(<ComparisonForm onComplete={() => {}} />)
    await user.click(screen.getByRole('tab', { name: /PDF kỹ thuật số/i }))

    const oldInput = screen.getByLabelText(/Phiên bản cũ/i) as HTMLInputElement
    const newInput = screen.getByLabelText(/Phiên bản mới/i) as HTMLInputElement
    const oldSlot = container.querySelector('.file-drop[data-side="old"]') as HTMLElement
    const newSlot = container.querySelector('.file-drop[data-side="new"]') as HTMLElement

    // Identical filenames in both slots: `side` alone decides which slot failed.
    await user.upload(oldInput, new File(['%PDF-1.4 old'], 'contract.pdf', { type: 'application/pdf' }))
    await user.upload(newInput, new File(['not-a-pdf'], 'contract.pdf', { type: 'application/pdf' }))

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const firstAlert = await screen.findByRole('alert')
    expect(firstAlert.textContent).toContain('Phiên bản mới (contract.pdf):')
    expect(firstAlert.textContent).toContain('Tệp PDF không hợp lệ')
    expect(firstAlert.textContent).not.toContain('Phiên bản cũ')
    expect(newSlot).toHaveClass('file-drop-error')
    expect(newSlot).toHaveAttribute('data-invalid', 'true')
    expect(newInput).toHaveAttribute('aria-invalid', 'true')
    expect(oldSlot).not.toHaveClass('file-drop-error')
    expect(oldSlot).not.toHaveAttribute('data-invalid')
    expect(oldInput).not.toHaveAttribute('aria-invalid')

    // Second submission returns side="old" with the same identical filenames.
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const secondAlert = await screen.findByRole('alert')
    expect(secondAlert.textContent).toContain('Phiên bản cũ (contract.pdf):')
    expect(secondAlert.textContent).toContain('quá nhiều mục cấu trúc')
    expect(secondAlert.textContent).not.toContain('Phiên bản mới')
    expect(oldSlot).toHaveClass('file-drop-error')
    expect(oldSlot).toHaveAttribute('data-invalid', 'true')
    expect(oldInput).toHaveAttribute('aria-invalid', 'true')
    expect(newSlot).not.toHaveClass('file-drop-error')
    expect(newSlot).not.toHaveAttribute('data-invalid')
    expect(newInput).not.toHaveAttribute('aria-invalid')

    // Replacing the file in the failing slot clears the stale highlight.
    await user.upload(oldInput, new File(['%PDF-1.4 fixed'], 'contract.pdf', { type: 'application/pdf' }))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(oldSlot).not.toHaveClass('file-drop-error')
  })

  it('uses the exact file picked by the user in that slot even if backend detail sanitized the filename', async () => {
    const user = userEvent.setup()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({
        error_code: 'PDF_TOO_MANY_PAGES',
        detail: 'Hop_dong_2026.pdf: vượt quá 100 trang',
        side: 'new',
      }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    )))

    render(<ComparisonForm onComplete={() => {}} />)
    await user.click(screen.getByRole('tab', { name: /PDF kỹ thuật số/i }))
    await user.upload(screen.getByLabelText(/Phiên bản cũ/i), new File(['%PDF-1.4'], 'Bản gốc.pdf', { type: 'application/pdf' }))
    await user.upload(screen.getByLabelText(/Phiên bản mới/i), new File(['%PDF-1.4'], 'Hợp đồng 2026 (bản mới).pdf', { type: 'application/pdf' }))
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Phiên bản mới (Hợp đồng 2026 (bản mới).pdf):')
    expect(alert.textContent).not.toContain('Hop_dong_2026.pdf')
  })

  it('falls back to existing generic message without highlighting any slot or guessing by filename when side is absent', async () => {
    const user = userEvent.setup()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(
        JSON.stringify({
          error_code: 'INVALID_OR_ENCRYPTED_PDF',
          detail: 'suspect.pdf: không phải tệp PDF',
        }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      ))
      .mockResolvedValueOnce(new Response(
        JSON.stringify({
          error_code: 'ALIGNMENT_BUDGET_EXCEEDED',
          detail: 'STAGE1_ARTICLE: pairs 50625 > 50000',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ))
    vi.stubGlobal('fetch', fetchMock)

    const { container } = render(<ComparisonForm onComplete={() => {}} />)
    await user.click(screen.getByRole('tab', { name: /PDF kỹ thuật số/i }))
    const oldInput = screen.getByLabelText(/Phiên bản cũ/i)
    const newInput = screen.getByLabelText(/Phiên bản mới/i)
    await user.upload(oldInput, new File(['%PDF-1.4'], 'clean.pdf', { type: 'application/pdf' }))
    await user.upload(newInput, new File(['bad'], 'suspect.pdf', { type: 'application/pdf' }))

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const unsidedFileAlert = await screen.findByRole('alert')
    expect(unsidedFileAlert.textContent).toBe('suspect.pdf: Tệp PDF không hợp lệ, bị hỏng hoặc đang được đặt mật khẩu.')
    expect(unsidedFileAlert.textContent).not.toContain('Phiên bản mới')
    expect(unsidedFileAlert.textContent).not.toContain('Phiên bản cũ')
    expect(container.querySelectorAll('.file-drop-error')).toHaveLength(0)
    expect(oldInput).not.toHaveAttribute('aria-invalid')
    expect(newInput).not.toHaveAttribute('aria-invalid')

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const pairBudgetAlert = await screen.findByRole('alert')
    expect(pairBudgetAlert.textContent).toBe('Tài liệu quá lớn hoặc phức tạp, vượt giới hạn phân tích cấu trúc.')
    expect(container.querySelectorAll('.file-drop-error')).toHaveLength(0)
  })
})

describe('Item 2: TableDiffResult.new_node_id cross-node table resolution vs intra-node fallback', () => {
  function buildCrossNodeTableFixture(withCrossNodeField: boolean): StructuredResult {
    // Old Điều 2 owns the schedule table: "Hạng mục | Đơn giá\nCáp đồng | 100"
    const oldArt2Text = 'Hạng mục | Đơn giá\nCáp đồng | 100'
    const oldGrid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: oldArt2Text.length },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
      ],
    }

    // New Điều 2 ALSO has a table_grids[0] with poison values ("SAI_NODE | 999") at overlapping spans!
    const newArt2DecoyText = 'Hạng mục | Đơn giá\nSAI_NODE | 999'
    const newArt2DecoyGrid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: newArt2DecoyText.length },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
      ],
    }

    // New Điều 3 (n0004) owns the real moved table: "Hạng mục | Đơn giá\nCáp đồng | 250"
    const newArt3Text = 'Hạng mục | Đơn giá\nCáp đồng | 250'
    const newArt3Grid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: newArt3Text.length },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
      ],
    }

    const tableDiff: TableDiffResult = {
      table_index: 0,
      ...(withCrossNodeField ? { new_node_id: 'n0004' } : {}),
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Đơn giá', new_header: 'Đơn giá', status: 'MATCHED' },
      ],
      rows: [{
        row_key: 'Cáp đồng',
        old_row_index: 1,
        new_row_index: 1,
        old_row_span: { start: 19, end: 33 },
        new_row_span: { start: 19, end: 33 },
        status: 'MODIFIED',
        review_priority: 'HIGH',
        warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
        needs_review: true,
        cell_diffs: [{
          col_index_old: 1,
          col_index_new: 1,
          column_header: 'Đơn giá',
          old_span: { start: 30, end: 33 },
          new_span: { start: 30, end: 33 },
          word_changes: [],
          entity_deltas: [],
          review_priority: 'HIGH',
          warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
          needs_review: true,
        }],
      }],
      review_priority: 'HIGH',
      warnings: ['TABLE_REQUIRES_MANUAL_REVIEW', 'UNEXPLAINED_NUMBER_CHANGE'],
      needs_review: true,
    }

    return makeResult({
      b3_schema_version: 'b3-v2',
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: {
        side: 'old',
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('n0002', {
            node_type: 'ARTICLE',
            number_label: 'Điều 2',
            title: 'Phạm vi cung cấp',
            own_text: oldArt2Text,
            table_grids: [oldGrid],
            source_segments: [{ page: 1, own_start: 0, own_end: oldArt2Text.length, clean_start: 0, clean_end: oldArt2Text.length, raw_start: 0, raw_end: oldArt2Text.length, raw_exact: true }],
          }),
          makeNode('n0003', {
            node_type: 'ARTICLE',
            number_label: 'Điều 3',
            title: 'Tiến độ và biểu giá',
            own_text: 'Điều 3. Tiến độ thực hiện.',
            source_segments: [{ page: 3, own_start: 0, own_end: 26, clean_start: 0, clean_end: 26, raw_start: 0, raw_end: 26, raw_exact: true }],
          }),
        ],
      },
      new_document: {
        side: 'new',
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('n0002', {
            node_type: 'ARTICLE',
            number_label: 'Điều 2',
            title: 'Phạm vi cung cấp',
            own_text: withCrossNodeField ? newArt2DecoyText : newArt3Text,
            table_grids: [withCrossNodeField ? newArt2DecoyGrid : newArt3Grid],
            source_segments: [{ page: 1, own_start: 0, own_end: newArt2DecoyText.length, clean_start: 0, clean_end: newArt2DecoyText.length, raw_start: 0, raw_end: newArt2DecoyText.length, raw_exact: true }],
          }),
          makeNode('n0004', {
            node_type: 'ARTICLE',
            number_label: 'Điều 3',
            title: 'Tiến độ và biểu giá',
            own_text: newArt3Text,
            table_grids: [newArt3Grid],
            source_segments: [{ page: 4, own_start: 0, own_end: newArt3Text.length, clean_start: 0, clean_end: newArt3Text.length, raw_start: 0, raw_end: newArt3Text.length, raw_exact: true }],
          }),
        ],
      },
      alignments: [
        makeAlignment({
          old_node_id: 'n0002',
          new_node_id: 'n0002',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'],
          review_reasons: ['TABLE_REQUIRES_MANUAL_REVIEW'],
          table_diffs: [tableDiff],
        }),
        makeAlignment({
          old_node_id: 'n0003',
          new_node_id: 'n0004',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          review_priority: 'MEDIUM',
          needs_review: false,
        }),
      ],
    })
  }

  it('resolves cells strictly from new_node_id, shows moved-table note + jump action in UI and HTML export, and never reads wrong node grid', async () => {
    const payload = buildCrossNodeTableFixture(true)
    const user = await openResultsWithPayload(payload)

    const oldFallback = document.querySelector('#full-clause-0 .full-fallback-side[data-side="old"]')!
    const newFallback = document.querySelector('#full-clause-0 .full-fallback-side[data-side="new"]')!
    expect(within(oldFallback as HTMLElement).getByRole('table').textContent).toContain('100')
    expect(within(newFallback as HTMLElement).getByRole('table').textContent).toContain('SAI_NODE')
    expect(oldFallback.querySelector('del, ins')).toBeNull()
    expect(newFallback.querySelector('del, ins')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Song song' }))
    const table = screen.getByRole('table', { name: 'Bảng #1' })
    expect(within(table).getAllByText('Cáp đồng').length).toBeGreaterThan(0)
    const priceCell = within(table).getByRole('cell', { name: /Số liệu thay đổi chưa được giải thích/ })
    expect(priceCell.querySelector('del')?.textContent).toBe('100')
    expect(priceCell.querySelector('ins')?.textContent).toBe('250')
    // Must NEVER read from n0002's decoy grid ("SAI_NODE" / "999") inside the table diff
    expect(table.textContent).not.toContain('SAI_NODE')
    expect(table.textContent).not.toContain('999')

    // Provenance in AnalysisPanel includes page 4 from n0004 (Song song view)
    expect(screen.getByText('Nguồn trang 1, 4')).toBeInTheDocument()

    // Plain note naming destination article + working jump action
    expect(screen.getByText('Bảng đã chuyển sang Điều 3 · Tiến độ và biểu giá')).toBeInTheDocument()
    const jumpToArt3 = screen.getByRole('button', { name: 'Đi tới Điều 3' })
    await user.click(jumpToArt3)

    const treeItems = screen.getAllByRole('treeitem')
    expect(treeItems[1]).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Bảng chuyển đến từ Điều 2 · Phạm vi cung cấp')).toBeInTheDocument()

    // Jump back to Điều 2 from destination DiffPane
    await user.click(screen.getByRole('button', { name: 'Đi tới Điều 2' }))
    expect(screen.getAllByRole('treeitem')[0]).toHaveAttribute('aria-selected', 'true')

    // Exported HTML report resolves n0004, includes note + anchor link, and never shows n0002 decoy grid values in the table
    const html = buildHtmlReport(payload)
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const exportedTable = doc.querySelector('table[aria-label="Bảng #1"]')
    expect(exportedTable).not.toBeNull()
    expect(exportedTable?.textContent).toContain('250')
    expect(exportedTable?.textContent).not.toContain('SAI_NODE')
    expect(exportedTable?.textContent).not.toContain('999')
    expect(html).toContain('Bảng đã chuyển sang Điều 3 · Tiến độ và biểu giá')
    const link = doc.querySelector('.table-diff .move-note a')
    expect(link?.getAttribute('href')).toBe('#alignment-1')
    expect(doc.getElementById('alignment-1')).not.toBeNull()
  })

  it('never reads cells from fallback newNode when engine named a different new_node_id that is unavailable', () => {
    const payload = buildCrossNodeTableFixture(true)
    const oldNode = payload.old_document.nodes[0]
    const wrongNewNode = payload.new_document.nodes[0] // n0002 with SAI_NODE | 999
    const td = payload.alignments[0].table_diffs![0]

    render(<TableDiffView tables={[td]} oldNode={oldNode} newNode={wrongNewNode} />)
    const table = screen.getByRole('table', { name: 'Bảng #1' })
    expect(table.textContent).toContain('100')
    expect(table.textContent).not.toContain('SAI_NODE')
    expect(table.textContent).not.toContain('999')
    expect(screen.getByText('Bảng đã chuyển sang điều khoản khác')).toBeInTheDocument()
  })

  it('falls back to row.new_node_id with no moved-table note when TableDiffResult.new_node_id is absent', async () => {
    const payload = buildCrossNodeTableFixture(false)
    await openResultsWithPayload(payload)

    const table = screen.getByRole('table', { name: 'Bảng #1' })
    expect(within(table).getByText('250').tagName).toBe('INS')
    expect(screen.queryByText(/Bảng đã chuyển sang/)).toBeNull()

    const html = buildHtmlReport(payload)
    expect(html).toContain('250')
    expect(html).not.toContain('Bảng đã chuyển sang')
    expect(html).not.toContain('#alignment-')
  })
})

describe('Item 3: COLUMN_ALIGNMENT_AMBIGUOUS warning next to table vs absence', () => {
  function buildColumnAmbiguousFixture(ambiguous: boolean): StructuredResult {
    const oldText = 'Hạng mục | Ghi chú\nMáy biến áp | Hàng nhập khẩu nguyên chiếc'
    const newText = 'Hạng mục | Ghi chú\nMáy biến áp | Bảo hành 24 tháng tại công trường'
    const warnings = ambiguous
      ? ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW']
      : ['TABLE_REQUIRES_MANUAL_REVIEW']
    return makeResult({
      b3_schema_version: 'b3-v2',
      warnings,
      old_document: { ...makeResult().old_document, nodes: [makeNode('n1', { own_text: oldText })] },
      new_document: { ...makeResult().new_document, nodes: [makeNode('n1', { own_text: newText })] },
      alignments: [makeAlignment({
        old_node_id: 'n1',
        new_node_id: 'n1',
        category: 'MODIFIED',
        change_types: ['CONTENT_MODIFIED'],
        review_priority: 'HIGH',
        needs_review: true,
        warnings,
        review_reasons: warnings,
        table_diffs: [{
          table_index: 0,
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [0],
          columns: [
            { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
            { old_col: 1, new_col: 1, old_header: 'Ghi chú', new_header: 'Ghi chú', status: 'MATCHED' },
          ],
          rows: [{
            row_key: 'Máy biến áp',
            old_row_index: 1,
            new_row_index: 1,
            old_row_span: { start: 19, end: oldText.length },
            new_row_span: { start: 19, end: newText.length },
            status: 'MODIFIED',
            review_priority: 'HIGH',
            warnings: [],
            needs_review: true,
            cell_diffs: [{
              col_index_old: 1,
              col_index_new: 1,
              column_header: 'Ghi chú',
              old_span: { start: 33, end: oldText.length },
              new_span: { start: 33, end: newText.length },
              word_changes: [],
              entity_deltas: [],
              review_priority: 'HIGH',
              warnings: [],
              needs_review: true,
            }],
          }],
          review_priority: 'HIGH',
          warnings,
          needs_review: true,
        }],
      })],
    })
  }

  it('shows Vietnamese header-only column pairing warning next to the table in UI and export while keeping all cell changes visible', async () => {
    const payload = buildColumnAmbiguousFixture(true)
    await openResultsWithPayload(payload)

    const tableSection = screen.getByRole('table', { name: 'Bảng #1' }).closest('.table-diff-card') as HTMLElement
    const badge = tableSection.querySelector('[data-status="COLUMN_ALIGNMENT_AMBIGUOUS"]')
    expect(badge?.textContent).toBe('Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra')
    expect(document.body.textContent).not.toContain('COLUMN_ALIGNMENT_AMBIGUOUS')

    // Cell changes remain completely visible
    expect(within(tableSection).getByText('Hàng nhập khẩu nguyên chiếc').tagName).toBe('DEL')
    expect(within(tableSection).getByText('Bảo hành 24 tháng tại công trường').tagName).toBe('INS')

    const html = buildHtmlReport(payload)
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const exportedChip = doc.querySelector('.table-diff [data-status="COLUMN_ALIGNMENT_AMBIGUOUS"]')
    expect(exportedChip?.textContent).toBe('Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra')
    expect(doc.querySelector('.table-diff del')?.textContent).toBe('Hàng nhập khẩu nguyên chiếc')
    expect(doc.querySelector('.table-diff ins')?.textContent).toBe('Bảo hành 24 tháng tại công trường')
  })

  it('omits the column ambiguity warning when COLUMN_ALIGNMENT_AMBIGUOUS is absent', async () => {
    const payload = buildColumnAmbiguousFixture(false)
    await openResultsWithPayload(payload)

    expect(screen.queryByText(/Ghép cột chỉ dựa vào tiêu đề/)).toBeNull()
    const html = buildHtmlReport(payload)
    expect(html).not.toContain('Ghép cột chỉ dựa vào tiêu đề')
    expect(html).not.toContain('COLUMN_ALIGNMENT_AMBIGUOUS')
  })
})

describe('Item 4: moved_text links & TEXT_MOVED_ELSEWHERE vs absence', () => {
  function buildMovedTextFixture(withMovedText: boolean): StructuredResult {
    const link = { from_node_id: 'c_old_del', to_node_id: 'c_new_dest', similarity: 1.0 }
    const oldNodes: CompactNode[] = [
      makeNode('a1', { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giao hàng', own_text: 'Điều 2. Giao hàng' }),
      makeNode('c_old_del', {
        node_type: 'CLAUSE',
        parent_id: 'a1',
        number_label: '3',
        own_text: '3. Bên B chịu chi phí bốc dỡ tại kho Bên A.',
      }),
      makeNode('a2', { node_type: 'ARTICLE', number_label: 'Điều 5', title: 'Chi phí và thanh toán', own_text: 'Điều 5. Chi phí và thanh toán' }),
      makeNode('c_old_dest', {
        node_type: 'CLAUSE',
        parent_id: 'a2',
        number_label: '1',
        own_text: '1. Thanh toán trong vòng 15 ngày.',
      }),
    ]
    const newDestText = '1. Thanh toán trong vòng 15 ngày. Bên B chịu chi phí bốc dỡ tại kho Bên A.'
    const newNodes: CompactNode[] = [
      makeNode('a1', { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giao hàng', own_text: 'Điều 2. Giao hàng' }),
      makeNode('a2', { node_type: 'ARTICLE', number_label: 'Điều 5', title: 'Chi phí và thanh toán', own_text: 'Điều 5. Chi phí và thanh toán' }),
      makeNode('c_new_dest', {
        node_type: 'CLAUSE',
        parent_id: 'a2',
        number_label: '1',
        own_text: newDestText,
      }),
    ]

    return makeResult({
      b3_schema_version: 'b3-v2',
      semantic_stage: { status: 'COMPLETE', error: null },
      warnings: withMovedText ? ['TEXT_MOVED_ELSEWHERE'] : [],
      needs_review: true,
      old_document: { side: 'old', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: oldNodes },
      new_document: { side: 'new', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: newNodes },
      alignments: [
        makeAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeAlignment({
          old_node_id: 'c_old_del',
          new_node_id: null,
          node_type: 'CLAUSE',
          category: 'DELETED',
          change_types: ['DELETED'],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: withMovedText ? ['TEXT_MOVED_ELSEWHERE'] : [],
          review_reasons: withMovedText ? ['CLAUSE_OR_TABLE_ADD_DELETE', 'TEXT_MOVED_ELSEWHERE'] : ['CLAUSE_OR_TABLE_ADD_DELETE'],
          moved_text: withMovedText ? [link] : [],
        }),
        makeAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeAlignment({
          old_node_id: 'c_old_dest',
          new_node_id: 'c_new_dest',
          node_type: 'CLAUSE',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 33, end: newDestText.length }, old_anchor: 33, new_anchor: null }],
          review_priority: 'MEDIUM',
          needs_review: true,
          warnings: withMovedText ? ['TEXT_MOVED_ELSEWHERE'] : [],
          review_reasons: withMovedText ? ['PROSE_TEXT_MODIFICATION', 'TEXT_MOVED_ELSEWHERE'] : ['PROSE_TEXT_MODIFICATION'],
          moved_text: withMovedText ? [link] : [],
        }),
      ],
    })
  }

  it('shows "Đã chuyển sang <article>" and "Chuyển đến từ <article>" with bidirectional jump actions without hiding DELETED/MODIFIED', async () => {
    const payload = buildMovedTextFixture(true)
    const user = await openResultsWithPayload(payload)

    // Opens on first changed row: index 1 (DELETED source row)
    const tree = screen.getByRole('tree', { name: 'Cây điều khoản' })
    expect(within(tree).getByLabelText('Đã xóa')).toHaveAttribute('data-category', 'DELETED')
    expect(within(tree).getByLabelText('Đã sửa')).toHaveAttribute('data-category', 'MODIFIED')
    expect(screen.getByRole('button', { name: 'chuyển đến Điều 5, khoản 1' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Song song' }))

    expect(screen.getByText('Đã chuyển sang Điều 5, khoản 1')).toBeInTheDocument()
    expect(screen.getAllByText('Nội dung chuyển sang vị trí khác trong tài liệu').length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toContain('TEXT_MOVED_ELSEWHERE')

    // Collapse Điều 5 in the tree, then jump to Điều 5, khoản 1 -> auto-expands Điều 5 and selects destination row!
    await user.click(screen.getByRole('button', { name: 'Thu gọn Điều 3' }))
    expect(screen.getAllByRole('treeitem')).toHaveLength(3)

    await user.click(screen.getByRole('button', { name: 'Đi tới Điều 5, khoản 1' }))
    const expandedItems = screen.getAllByRole('treeitem')
    expect(expandedItems).toHaveLength(4)
    expect(expandedItems[3]).toHaveAttribute('aria-selected', 'true')

    // On destination row: shows "Chuyển đến từ Điều 2, khoản 3" AND keeps underlying inserted mark visible
    expect(screen.getByText('Chuyển đến từ Điều 2, khoản 3')).toBeInTheDocument()
    expect(document.querySelector('.diff-mark.inserted')?.textContent).toContain('Bên B chịu chi phí bốc dỡ')

    // Jump back to Điều 2, khoản 3 via keyboard Enter and verify focus lands on target tree row
    const jumpBackBtn = screen.getByRole('button', { name: 'Đi tới Điều 2, khoản 3' })
    jumpBackBtn.focus()
    await user.keyboard('{Enter}')
    expect(screen.getAllByRole('treeitem')[1]).toHaveAttribute('aria-selected', 'true')
    expect(screen.getAllByRole('treeitem')[1].querySelector('.tree-content')).toHaveFocus()

    // HTML export preserves both rows, categories, marks, and bidirectional #alignment-* links
    const html = buildHtmlReport(payload)
    const doc = new DOMParser().parseFromString(html, 'text/html')
    expect(html).toContain('2 thay đổi · 2 cần xem lại')
    expect(doc.querySelector('[data-category="DELETED"]')).not.toBeNull()
    expect(doc.querySelector('[data-category="MODIFIED"]')).not.toBeNull()
    const sourceArticle = doc.getElementById('alignment-1')
    const destArticle = doc.getElementById('alignment-3')
    expect(sourceArticle?.textContent).toContain('Đã chuyển sang Điều 5, khoản 1')
    expect(sourceArticle?.querySelector('.move-note a')?.getAttribute('href')).toBe('#alignment-3')
    expect(destArticle?.textContent).toContain('Chuyển đến từ Điều 2, khoản 3')
    expect(destArticle?.querySelector('.move-note a')?.getAttribute('href')).toBe('#alignment-1')
    expect(destArticle?.querySelector('mark.diff-mark.inserted')?.textContent).toContain('Bên B chịu chi phí bốc dỡ')
  })

  it('renders standard DELETED and MODIFIED rows without move notes when moved_text is absent', async () => {
    const payload = buildMovedTextFixture(false)
    await openResultsWithPayload(payload)

    expect(screen.queryByText(/Đã chuyển sang/)).toBeNull()
    expect(screen.queryByText(/Chuyển đến từ/)).toBeNull()
    const html = buildHtmlReport(payload)
    expect(html).not.toContain('Đã chuyển sang')
    expect(html).not.toContain('Chuyển đến từ')
    expect(html).not.toContain('#alignment-')
  })
})

describe('Item 5 & Escaping: runtime validation in api.ts, unknown warning codes, and XSS escaping in report', () => {
  it('accepts valid additive fields and legacy omitted fields in compareText / comparePdf', async () => {
    const validAdditive = makeResult({
      b3_schema_version: 'b3-v2',
      warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TEXT_MOVED_ELSEWHERE', 'FUTURE_WARNING_CODE_2027'],
      alignments: [makeAlignment({
        old_node_id: 'old-1',
        new_node_id: 'old-1',
        category: 'MODIFIED',
        warnings: ['TEXT_MOVED_ELSEWHERE', 'FUTURE_WARNING_CODE_2027'],
        review_reasons: ['TEXT_MOVED_ELSEWHERE'],
        moved_text: [{ from_node_id: 'old-2', to_node_id: 'old-1', similarity: 0.912345 }],
        table_diffs: [{
          table_index: 0,
          new_table_index: 1,
          new_node_id: 'old-1',
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [],
          columns: [],
          rows: [],
          review_priority: 'HIGH',
          warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS'],
          needs_review: true,
        }],
      })],
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(validAdditive), { status: 200 })))
    const parsed = await compareText('a', 'b')
    expect(parsed.alignments[0].moved_text).toEqual([{ from_node_id: 'old-2', to_node_id: 'old-1', similarity: 0.912345 }])
    expect(parsed.alignments[0].table_diffs?.[0].new_node_id).toBe('old-1')

    // Legacy payload with omitted moved_text and omitted new_node_id
    const legacy = makeResult({ b3_schema_version: 'b3-v1' })
    delete (legacy.alignments[0] as Partial<AlignmentRow>).moved_text
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(legacy), { status: 200 })))
    const parsedLegacy = await compareText('a', 'b')
    expect(parsedLegacy.alignments[0].moved_text).toEqual([])
  })

  it.each([
    ['moved_text as object', { moved_text: {} }],
    ['moved_text as null', { moved_text: null }],
    ['moved_text containing null', { moved_text: [null] }],
    ['moved_text empty from_node_id', { moved_text: [{ from_node_id: '  ', to_node_id: 'n2', similarity: 1 }] }],
    ['moved_text non-string to_node_id', { moved_text: [{ from_node_id: 'n1', to_node_id: 99, similarity: 1 }] }],
    ['moved_text similarity > 1', { moved_text: [{ from_node_id: 'n1', to_node_id: 'n2', similarity: 1.01 }] }],
    ['moved_text similarity < 0', { moved_text: [{ from_node_id: 'n1', to_node_id: 'n2', similarity: -0.1 }] }],
    ['moved_text similarity string', { moved_text: [{ from_node_id: 'n1', to_node_id: 'n2', similarity: '1.0' }] }],
    ['table_diffs as string', { table_diffs: 'invalid' }],
    ['table_diffs new_node_id empty', { table_diffs: [{ table_index: 0, new_node_id: '' }] }],
    ['table_diffs new_node_id whitespace', { table_diffs: [{ table_index: 0, new_node_id: '   ' }] }],
    ['table_diffs new_node_id number', { table_diffs: [{ table_index: 0, new_node_id: 123 }] }],
    ['table_diffs non-string warning', { table_diffs: [{ table_index: 0, warnings: [123] }] }],
    ['row warnings non-string', { warnings: [null] }],
    ['row review_reasons non-array', { review_reasons: 'TEXT_MOVED_ELSEWHERE' }],
  ])('rejects malformed alignment additive field (%s) with INVALID_RESPONSE', async (_label, badField) => {
    const base = makeResult({ b3_schema_version: 'b3-v2' })
    const malformed = {
      ...base,
      alignments: [{ ...base.alignments[0], ...badField }],
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(malformed), { status: 200 })))
    await expect(compareText('cũ', 'mới')).rejects.toMatchObject({ code: 'INVALID_RESPONSE', status: 502 })
  })

  it('ignores malformed side values on HTTP error responses instead of trusting invalid slots', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ error_code: 'INVALID_OR_ENCRYPTED_PDF', detail: 'a.pdf: lỗi', side: 'both' }),
      { status: 400 },
    )))
    const oldFile = new File(['x'], 'a.pdf', { type: 'application/pdf' })
    const newFile = new File(['y'], 'b.pdf', { type: 'application/pdf' })
    let caughtError: unknown
    try {
      await comparePdf(oldFile, newFile)
    } catch (err) {
      caughtError = err
    }
    expect(caughtError).toBeInstanceOf(ApiError)
    expect((caughtError as ApiError).side).toBeUndefined()
    const formatted = formatApiError(caughtError, { old: 'a.pdf', new: 'b.pdf' })
    expect(formatted.side).toBeUndefined()
    expect(formatted.message).not.toContain('Phiên bản cũ')
    expect(formatted.message).not.toContain('Phiên bản mới')
  })

  it('renders unknown warning codes safely in UI and escapes all document text in HTML export', async () => {
    const xssTitle = '<script>alert("xss-title")</script>'
    const xssSourceLabel = 'Điều 2 <img src=x onerror=alert(1)>'
    const xssCell = '<svg onload=alert(2)>100</svg>'
    const unknownCode = 'UNKNOWN_FUTURE_WARNING_<tag>'

    const payload = makeResult({
      b3_schema_version: 'b3-v2',
      warnings: [unknownCode],
      needs_review: true,
      old_document: {
        side: 'old',
        source_type: 'PLAIN_TEXT',
        page_count: 1,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('old-src', { node_type: 'ARTICLE', number_label: xssSourceLabel, own_text: xssCell }),
          makeNode('old-dest', { node_type: 'ARTICLE', number_label: 'Điều 9', title: xssTitle, own_text: 'Nội dung đích cũ.' }),
        ],
      },
      new_document: {
        side: 'new',
        source_type: 'PLAIN_TEXT',
        page_count: 1,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('new-dest', { node_type: 'ARTICLE', number_label: 'Điều 9', title: xssTitle, own_text: xssCell }),
        ],
      },
      alignments: [
        makeAlignment({
          old_node_id: 'old-src',
          new_node_id: null,
          node_type: 'ARTICLE',
          category: 'DELETED',
          change_types: ['DELETED'],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: ['TEXT_MOVED_ELSEWHERE', unknownCode],
          review_reasons: ['TEXT_MOVED_ELSEWHERE', unknownCode],
          moved_text: [{ from_node_id: 'old-src', to_node_id: 'new-dest', similarity: 0.95 }],
          table_diffs: [{
            table_index: 0,
            new_node_id: 'new-dest',
            table_status: 'COMPLETE',
            has_header: false,
            key_columns: [],
            columns: [{ old_col: 0, new_col: 0, old_header: null, new_header: null, status: 'MATCHED' }],
            rows: [{
              row_key: '<b onmouseover=alert(3)>K1</b>',
              old_row_index: 0,
              new_row_index: 0,
              old_row_span: null,
              new_row_span: null,
              status: 'MODIFIED',
              review_priority: 'HIGH',
              warnings: [unknownCode],
              needs_review: true,
              cell_diffs: [{
                col_index_old: 0,
                col_index_new: 0,
                column_header: null,
                old_span: { start: 0, end: xssCell.length },
                new_span: { start: 0, end: xssCell.length },
                word_changes: [],
                entity_deltas: [],
                review_priority: 'HIGH',
                warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS'],
                needs_review: true,
              }],
            }],
            review_priority: 'HIGH',
            warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', unknownCode],
            needs_review: true,
          }],
        }),
        makeAlignment({
          old_node_id: 'old-dest',
          new_node_id: 'new-dest',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: ['TEXT_MOVED_ELSEWHERE'],
          review_reasons: ['TEXT_MOVED_ELSEWHERE'],
          moved_text: [{ from_node_id: 'old-src', to_node_id: 'new-dest', similarity: 0.95 }],
        }),
      ],
    })

    await openResultsWithPayload(payload)
    // Unknown warning code renders safely as plain text in UI
    expect(screen.getAllByText(new RegExp(unknownCode)).length).toBeGreaterThan(0)

    const html = buildHtmlReport(payload)
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('<img src=x')
    expect(html).not.toContain('<svg onload=')
    expect(html).not.toContain('<b onmouseover=')
    expect(html).not.toContain('UNKNOWN_FUTURE_WARNING_<tag>')
    expect(html).toContain('&lt;script&gt;alert(&quot;xss-title&quot;)&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).toContain('&lt;svg onload=alert(2)&gt;100&lt;/svg&gt;')
    expect(html).toContain('UNKNOWN_FUTURE_WARNING_&lt;tag&gt;')

    const doc = new DOMParser().parseFromString(html, 'text/html')
    expect(doc.querySelectorAll('script, img, svg')).toHaveLength(0)
  })

  it('respects prefers-reduced-motion when transitioning to results', async () => {
    vi.stubGlobal('matchMedia', vi.fn().mockImplementation((query: string) => ({
      matches: query === '(prefers-reduced-motion: reduce)',
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })))
    const scrollToSpy = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(makeResult()), { status: 200 })))
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Bản cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Bản mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    expect(scrollToSpy).toHaveBeenCalledWith({ top: 0, behavior: 'auto' })
  })
})
