import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { ApiError, formatApiError } from './api'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ComparisonForm } from './components/ComparisonForm'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, StructuredResult } from './types'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function makeNode(id: string, overrides: Partial<CompactNode> = {}): CompactNode {
  return {
    node_id: id,
    node_type: 'CLAUSE',
    parent_id: null,
    own_text: 'Nội dung điều khoản mẫu.',
    section_context: null,
    number_label: null,
    title: null,
    warnings: [],
    body_offset: 0,
    raw_offsets_exact: true,
    source_segments: [{ page: 1, own_start: 0, own_end: 24, clean_start: 0, clean_end: 24, raw_start: 0, raw_end: 24, raw_exact: true }],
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
    ...overrides,
  }
}

describe('U1: friendly Vietnamese backend error mapping', () => {
  it('maps all known backend error codes to friendly Vietnamese without exposing raw codes', () => {
    const knownCodes = [
      'INVALID_OR_ENCRYPTED_PDF',
      'PAYLOAD_TOO_LARGE',
      'PDF_TOO_MANY_PAGES',
      'PDF_RESOURCE_LIMIT_EXCEEDED',
      'TEXT_TOO_LONG',
      'INVALID_TEXT_COMBINING_RUN',
      'ALIGNMENT_BUDGET_EXCEEDED',
      'STRUCTURE_TOO_LARGE',
      'RESULT_TOO_LARGE',
      'SERVER_BUSY',
      'PROCESSING_TIMEOUT',
      'PROCESSING_FAILED',
      'INVALID_RESPONSE',
    ]
    for (const code of knownCodes) {
      const formatted = formatApiError(new ApiError('corrupt.pdf: internal raw detail', 400, code))
      expect(formatted.message).toContain('corrupt.pdf:')
      expect(formatted.message).not.toContain(code)
      expect(formatted.message).not.toContain('internal raw detail')
      expect(formatted.codeDetail).toBeUndefined()
    }
  })

  it('shows friendly message for INVALID_OR_ENCRYPTED_PDF and puts unknown codes only in secondary detail', async () => {
    const user = userEvent.setup()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(
        JSON.stringify({ error_code: 'INVALID_OR_ENCRYPTED_PDF', detail: 'corrupt.pdf: không phải tệp PDF' }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      ))
      .mockResolvedValueOnce(new Response(
        JSON.stringify({ error_code: 'UPSTREAM_GATEWAY_ERR', detail: 'raw upstream stack' }),
        { status: 502, headers: { 'Content-Type': 'application/json' } },
      ))
    vi.stubGlobal('fetch', fetchMock)

    render(<ComparisonForm onComplete={() => {}} />)
    await user.click(screen.getByRole('tab', { name: /PDF \(kể cả bản scan\)/i }))
    const oldInput = screen.getByLabelText(/Phiên bản cũ/i) as HTMLInputElement
    const newInput = screen.getByLabelText(/Phiên bản mới/i) as HTMLInputElement
    await user.upload(oldInput, new File(['bad'], 'corrupt.pdf', { type: 'application/pdf' }))
    await user.upload(newInput, new File(['%PDF-1.4'], 'ok.pdf', { type: 'application/pdf' }))

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const knownAlert = await screen.findByRole('alert')
    expect(knownAlert.textContent).toContain('corrupt.pdf:')
    expect(knownAlert.textContent).toContain('Tệp PDF không hợp lệ')
    expect(knownAlert.textContent).not.toContain('INVALID_OR_ENCRYPTED_PDF')

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/i }))
    const unknownAlert = await screen.findByRole('alert')
    const mainText = unknownAlert.querySelector('.error-main-text')
    const codeDetail = unknownAlert.querySelector('.error-code-detail')
    expect(mainText?.textContent).toContain('Không thể xử lý yêu cầu')
    expect(mainText?.textContent).not.toContain('UPSTREAM_GATEWAY_ERR')
    expect(mainText?.textContent).not.toContain('raw upstream stack')
    expect(codeDetail?.textContent).toBe('Mã lỗi: UPSTREAM_GATEWAY_ERR')
  })
})

describe('U2: Vietnamese display labels in UI and HTML export without raw node IDs', () => {
  it('renders Vietnamese labels instead of PREAMBLE/CLAUSE/MODIFIED/UNCHANGED or n0003 in tree and summary', async () => {
    const nodes: CompactNode[] = [
      makeNode('n0001', { node_type: 'PREAMBLE', own_text: 'Căn cứ Bộ luật Dân sự 2015.' }),
      makeNode('n0002', { node_type: 'ARTICLE', number_label: 'Điều 3', title: 'Giá hợp đồng', own_text: 'Điều 3. Giá hợp đồng' }),
      makeNode('n0003', { node_type: 'CLAUSE', parent_id: 'n0002', number_label: '1', own_text: '1. Giá hợp đồng là 500.000.000 đồng.' }),
    ]
    const payload: StructuredResult = makeResult({
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes },
      alignments: [
        makeAlignment({ old_node_id: 'n0001', new_node_id: 'n0001', node_type: 'PREAMBLE', category: 'UNCHANGED' }),
        makeAlignment({ old_node_id: 'n0002', new_node_id: 'n0002', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeAlignment({
          old_node_id: 'n0003',
          new_node_id: 'n0003',
          node_type: 'CLAUSE',
          category: 'MODIFIED',
          review_priority: 'CRITICAL',
          needs_review: true,
          review_reasons: ['MONEY_CHANGE_MATERIAL'],
          semantic_signals: ['MONEY_CHANGE'],
          entity_deltas: [{
            signal_type: 'MONEY_CHANGE',
            old_entity: {
              entity_id: 'e1', signal_type: 'MONEY', raw_text: '400.000.000 đồng', char_start: 19, char_end: 35,
              money_amount: '400000000', money_currency: 'VND', is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [],
            },
            new_entity: {
              entity_id: 'e2', signal_type: 'MONEY', raw_text: '500.000.000 đồng', char_start: 19, char_end: 35,
              money_amount: '500000000', money_currency: 'VND', is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [],
            },
            is_value_changed: true,
            summary: 'CHANGED: 400.000.000 đồng -> 500.000.000 đồng',
            pairing_status: 'PAIRED',
          }],
        }),
      ],
    })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))

    const tree = await screen.findByRole('tree', { name: 'Cây điều khoản' })
    expect(within(tree).getByText('Phần mở đầu')).toBeInTheDocument()
    expect(within(tree).getByText('Điều 3')).toBeInTheDocument()
    expect(within(tree).getByText('Khoản 1')).toBeInTheDocument()
    expect(within(tree).getAllByRole('treeitem')).toHaveLength(3)
    expect(within(tree).getAllByLabelText('Không đổi')).toHaveLength(2)
    expect(within(tree).getByRole('button', { name: /Phần mở đầu.*Không đổi/ })).toBeInTheDocument()
    expect(within(tree).getByRole('button', { name: /Điều 3.*Không đổi/ })).toBeInTheDocument()
    expect(tree.querySelectorAll('.tree-marker')).toHaveLength(1)
    expect(within(tree).getAllByLabelText('Đã sửa')).toHaveLength(1)
    expect(within(tree).getByLabelText('Đã sửa')).toHaveAttribute('data-category', 'MODIFIED')
    expect(within(tree).queryByText('Không đổi')).toBeNull()
    expect(tree.textContent).not.toMatch(/\b(PREAMBLE|CLAUSE|MODIFIED|UNCHANGED|n0001|n0002|n0003)\b/)

    // One plain header line: "N thay đổi · N cần xem lại" (no separate "Tín hiệu" count)
    const stats = screen.getByLabelText('Tóm tắt thay đổi')
    expect(stats).toHaveTextContent(/\d+ thay đổi · \d+ cần xem lại/)
    expect(screen.queryByText('Tín hiệu')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Song song' }))
    expect(screen.getByText('Thay đổi giá trị tiền tệ trọng yếu')).toBeInTheDocument()
    expect(screen.getByText('Nghiêm trọng')).toHaveAttribute('data-priority', 'CRITICAL')
    expect(screen.getByText('Thay đổi số tiền')).toBeInTheDocument()
    expect(screen.queryByText('MONEY_CHANGE')).not.toBeInTheDocument()

    const html = buildHtmlReport(payload)
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const articleText = doc.querySelector('article')?.textContent ?? ''
    expect(articleText).toContain('Đã sửa · Nghiêm trọng')
    expect(articleText).toContain('Thay đổi số tiền')
    expect(articleText).not.toContain('MODIFIED · CRITICAL')
    expect(articleText).not.toContain('MONEY_CHANGE')
    expect(doc.querySelector('[data-category="MODIFIED"]')).not.toBeNull()
    expect(doc.querySelector('[data-priority="CRITICAL"]')).not.toBeNull()
    expect(doc.querySelector('[data-signal="MONEY_CHANGE"]')).not.toBeNull()
  })
})

describe('U3: change navigation, keyboard shortcuts, focus, scrollIntoView, and single tab stop', () => {
  function buildNavPayload(): StructuredResult {
    const nodes: CompactNode[] = [
      makeNode('p0', { node_type: 'PREAMBLE', own_text: 'Mở đầu giữ nguyên.' }),
      makeNode('a1', { node_type: 'ARTICLE', number_label: 'Điều 1', title: 'Phạm vi', own_text: 'Điều 1. Phạm vi' }),
      makeNode('c1', { node_type: 'CLAUSE', parent_id: 'a1', number_label: '1', own_text: '1. Khoản đầu sửa đổi.' }),
      makeNode('c2', { node_type: 'CLAUSE', parent_id: 'a1', number_label: '2', own_text: '2. Khoản hai giữ nguyên.' }),
      makeNode('a2', { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Thanh toán', own_text: 'Điều 2. Thanh toán' }),
      makeNode('c3', { node_type: 'CLAUSE', parent_id: 'a2', number_label: '1', own_text: '1. Khoản thêm mới.' }),
    ]
    return makeResult({
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: { side: 'old', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: nodes.filter((node) => node.node_id !== 'c3') },
      new_document: { side: 'new', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes },
      alignments: [
        makeAlignment({ old_node_id: 'p0', new_node_id: 'p0', node_type: 'PREAMBLE', category: 'UNCHANGED' }),
        makeAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeAlignment({ old_node_id: 'c1', new_node_id: 'c1', node_type: 'CLAUSE', category: 'MODIFIED', change_types: ['CONTENT_MODIFIED'] }),
        makeAlignment({ old_node_id: 'c2', new_node_id: 'c2', node_type: 'CLAUSE', category: 'UNCHANGED' }),
        makeAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeAlignment({ old_node_id: null, new_node_id: 'c3', node_type: 'CLAUSE', category: 'ADDED', change_types: ['ADDED'] }),
      ],
    })
  }

  it('opens on the first changed row, navigates via buttons and j/n/k/p, ignores inputs, and keeps one tab stop per row', async () => {
    const payload = buildNavPayload()
    const scrollSpy = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, writable: true, value: scrollSpy })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()

    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))

    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    const items = screen.getAllByRole('treeitem')
    // Opens on index 2 (first changed row in document order), not index 0 (UNCHANGED)
    expect(items[0]).toHaveAttribute('aria-selected', 'false')
    expect(items[2]).toHaveAttribute('aria-selected', 'true')

    // Exactly one tabbable control (tabIndex >= 0) per tree row
    for (const item of items) {
      const tabbable = Array.from(item.querySelectorAll<HTMLElement>('button, [tabindex]'))
        .filter((el) => el.tabIndex >= 0)
      expect(tabbable).toHaveLength(1)
    }

    const prevBtn = screen.getByRole('button', { name: /Thay đổi trước/ })
    const nextBtn = screen.getByRole('button', { name: /Thay đổi sau/ })
    expect(prevBtn).toBeDisabled()
    expect(nextBtn).toBeEnabled()

    // Collapse Điều 2, then press 'j' -> expands Điều 2, skips UNCHANGED rows 3 & 4, selects row 5 with focus & scrollIntoView
    await user.click(screen.getByRole('button', { name: 'Thu gọn Điều 5' }))
    expect(screen.getAllByRole('treeitem')).toHaveLength(5)

    scrollSpy.mockClear()
    await user.keyboard('j')
    const expandedItems = screen.getAllByRole('treeitem')
    expect(expandedItems).toHaveLength(6)
    expect(expandedItems[5]).toHaveAttribute('aria-selected', 'true')
    expect(expandedItems[5].querySelector('.tree-content')).toHaveFocus()
    expect(scrollSpy).toHaveBeenCalled()

    // 'k' moves back to previous changed row (index 2)
    await user.keyboard('k')
    expect(screen.getAllByRole('treeitem')[2]).toHaveAttribute('aria-selected', 'true')

    // 'n' and 'p' also navigate next / previous change
    await user.keyboard('n')
    expect(screen.getAllByRole('treeitem')[5]).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('p')
    expect(screen.getAllByRole('treeitem')[2]).toHaveAttribute('aria-selected', 'true')

    // Prev/Next buttons skip UNCHANGED rows
    await user.click(nextBtn)
    expect(screen.getAllByRole('treeitem')[5]).toHaveAttribute('aria-selected', 'true')
    expect(nextBtn).toBeDisabled()
    await user.click(prevBtn)
    expect(screen.getAllByRole('treeitem')[2]).toHaveAttribute('aria-selected', 'true')

    // Shortcuts must NOT fire when focus is inside an input or textarea
    const input = document.createElement('input')
    document.body.appendChild(input)
    try {
      input.focus()
      await user.keyboard('j')
      expect(screen.getAllByRole('treeitem')[2]).toHaveAttribute('aria-selected', 'true')
    } finally {
      input.remove()
    }
  })
})

describe('U4: INCOMPLETE_BUDGET suppresses stage-wide per-row warnings on UNCHANGED rows only', () => {
  it('keeps banner once and warns on changed or genuinely flagged rows while leaving budget-only UNCHANGED rows clean', () => {
    const nodes = [
      makeNode('u1', { number_label: '1', own_text: '1. Khoản giữ nguyên 1.' }),
      makeNode('u2', { number_label: '2', own_text: '2. Khoản giữ nguyên có lỗi mã hóa.' }),
      makeNode('m1', { number_label: '3', own_text: '3. Khoản đã chỉnh sửa.' }),
    ]
    const incompleteResult: StructuredResult = makeResult({
      semantic_stage: {
        status: 'INCOMPLETE_BUDGET',
        error: { error_code: 'ALIGNMENT_BUDGET_EXCEEDED', detail: 'token_ops > 20000' },
      },
      warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
      needs_review: true,
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes },
      alignments: [
        makeAlignment({
          old_node_id: 'u1', new_node_id: 'u1', category: 'UNCHANGED',
          needs_review: true, review_priority: 'UNASSESSED',
          warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'], review_reasons: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
        }),
        makeAlignment({
          old_node_id: 'u2', new_node_id: 'u2', category: 'UNCHANGED',
          needs_review: true, review_priority: 'UNASSESSED',
          warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE', 'GARBLED_TEXT_ENCODING'],
          review_reasons: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
        }),
        makeAlignment({
          old_node_id: 'm1', new_node_id: 'm1', category: 'MODIFIED', change_types: ['CONTENT_MODIFIED'],
          needs_review: true, review_priority: 'UNASSESSED',
          warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'], review_reasons: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
        }),
      ],
    })

    render(<StructuralTree result={incompleteResult} selected={2} onSelect={() => {}} />)
    const items = screen.getAllByRole('treeitem')
    // u1 (UNCHANGED, budget-only) has NO warning triangle
    expect(within(items[0]).queryByLabelText('Cần xem lại')).toBeNull()
    // u2 (UNCHANGED, also has GARBLED_TEXT_ENCODING) keeps its warning triangle
    expect(within(items[1]).getByLabelText('Cần xem lại')).toBeInTheDocument()
    // m1 (MODIFIED) keeps its warning triangle
    expect(within(items[2]).getByLabelText('Cần xem lại')).toBeInTheDocument()

    // AnalysisPanel for budget-only UNCHANGED row does not show per-row review box
    const { unmount } = render(<AnalysisPanel result={incompleteResult} row={incompleteResult.alignments[0]} />)
    expect(screen.queryByText('Cần người xem lại')).toBeNull()
    unmount()
  })
})

describe('U5: horizontal scroll affordance on wide tables', () => {
  it('renders scroll hint on 14-column table and updates scroll shadow classes on overflow', () => {
    const columns = Array.from({ length: 14 }, (_, idx) => ({
      old_col: idx,
      new_col: idx,
      old_header: `Cột ${idx + 1}`,
      new_header: `Cột ${idx + 1}`,
      status: 'MATCHED' as const,
    }))
    const { container } = render(
      <TableDiffView
        tables={[{
          table_index: 0,
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [0],
          columns,
          rows: [{
            row_key: 'H1',
            old_row_index: 0,
            new_row_index: 0,
            old_row_span: null,
            new_row_span: null,
            status: 'MODIFIED',
            review_priority: 'LOW',
            cell_diffs: [],
            warnings: [],
            needs_review: false,
          }],
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
        }]}
        oldNode={null}
        newNode={null}
      />,
    )

    // No swipe hint when the table fits (scrollWidth <= clientWidth)
    expect(container.querySelector('.table-diff-scroll-note')).toBeNull()
    const scrollEl = container.querySelector('.table-diff-scroll') as HTMLDivElement
    const shellEl = container.querySelector('.table-diff-scroll-shell') as HTMLDivElement
    Object.defineProperty(scrollEl, 'clientWidth', { configurable: true, value: 360 })
    Object.defineProperty(scrollEl, 'scrollWidth', { configurable: true, value: 1400 })
    Object.defineProperty(scrollEl, 'scrollLeft', { configurable: true, writable: true, value: 0 })
    fireEvent.scroll(scrollEl)
    expect(container.querySelector('.table-diff-scroll-note')?.textContent).toContain('Vuốt ngang')
    expect(shellEl).toHaveClass('has-scroll-right')
    expect(shellEl).not.toHaveClass('has-scroll-left')

    scrollEl.scrollLeft = 120
    fireEvent.scroll(scrollEl)
    expect(shellEl).toHaveClass('has-scroll-left')
    expect(shellEl).toHaveClass('has-scroll-right')
  })
})
