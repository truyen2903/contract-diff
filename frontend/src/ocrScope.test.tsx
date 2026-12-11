import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { ApiError, comparePdf, formatApiError } from './api'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ResultSummary } from './components/ResultSummary'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { StructuredResult, TableRowDiff } from './types'

const EXPERIMENTAL = 'OCR thử nghiệm (Experimental)'
const RELIABILITY = 'Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.'

const PDF_SCOPE_NOTICE =
  'Chỉ so sánh văn bản; hình ảnh, bố cục và nội dung đồ họa cần xem lại trên bản gốc.'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('PDF scope notice (Option C) and digital-image page warning (Option A)', () => {
  it('always displays the fixed scope notice on PDF results even when all rows are UNCHANGED and 0 warnings exist', () => {
    const base = makeResult()
    const cleanPdf: StructuredResult = {
      ...base,
      b3_schema_version: 'b3-v2',
      scope_notice: PDF_SCOPE_NOTICE,
      warnings: [],
      needs_review: false,
      old_document: { ...base.old_document, source_type: 'PDF_DIGITAL', warnings: [], needs_review: false },
      new_document: { ...base.new_document, source_type: 'PDF_DIGITAL', warnings: [], needs_review: false },
      alignments: [
        {
          ...base.alignments[0],
          category: 'UNCHANGED',
          word_changes: [],
          entity_deltas: [],
          semantic_signals: [],
          warnings: [],
          review_reasons: [],
          needs_review: false,
        },
      ],
    }

    render(<ResultSummary result={cleanPdf} counts={{ changed: 0, semantic: 0, review: 0 }} />)
    const summary = screen.getByRole('region', { name: 'Tổng hợp trạng thái kết quả' })
    expect(within(summary).getByText('Đối chiếu hoàn tất')).toBeInTheDocument()
    expect(within(summary).getByText(PDF_SCOPE_NOTICE)).toBeInTheDocument()
    expect(within(summary).queryByRole('button', { name: /cảnh báo/ })).toBeNull()

    const html = buildHtmlReport(cleanPdf)
    expect(html).toContain(PDF_SCOPE_NOTICE)
    expect(html).not.toContain(EXPERIMENTAL)
    expect(summary).not.toHaveTextContent(EXPERIMENTAL)
  })

  it('omits the PDF scope notice on plain-text comparisons without scope_notice', () => {
    const textResult = makeResult({ warnings: [], needs_review: false })
    render(<ResultSummary result={textResult} counts={{ changed: 1, semantic: 0, review: 0 }} />)
    expect(screen.queryByText(PDF_SCOPE_NOTICE)).toBeNull()
    expect(screen.queryByText(EXPERIMENTAL)).toBeNull()
  })

  it('displays both the scope notice and sorted Vietnamese digital-image page warning in deterministic order', async () => {
    const base = makeResult()
    const withImages: StructuredResult = {
      ...base,
      b3_schema_version: 'b3-v2',
      scope_notice: PDF_SCOPE_NOTICE,
      warnings: ['DIGITAL_IMAGE_PAGES:old=1,3;new=2', 'SCANNED_PAGES_OCR'],
      needs_review: true,
      old_document: {
        ...base.old_document,
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        warnings: ['SCANNED_PAGES_OCR'],
        needs_review: true,
        ocr_pages: [4],
      },
      new_document: {
        ...base.new_document,
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        warnings: [],
        needs_review: false,
      },
      ocr: {
        processing_status: 'COMPLETE',
        old_pages: [4],
        new_pages: [],
        old_low_quality_pages: [],
        new_low_quality_pages: [],
        review_required: true,
      },
    }

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(withImages), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))

    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
    const summary = screen.getByRole('region', { name: 'Tổng hợp trạng thái kết quả' })
    expect(within(summary).getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(within(summary).getByText(PDF_SCOPE_NOTICE)).toBeInTheDocument()
    expect(summary).toHaveTextContent(EXPERIMENTAL)
    expect(summary).toHaveTextContent(RELIABILITY)

    await user.click(within(summary).getByRole('button', { name: /2 cảnh báo/ }))
    const warnList = within(summary).getByRole('status', { name: 'Danh sách cảnh báo' })
    const items = within(warnList).getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(items[0]).toBe('Trang có hình ảnh: hãy xem lại trên bản gốc (Cũ: trang 1, 3; Mới: trang 2)')
    expect(items[1]).toContain('Cũ (')
    expect(items[1]).toContain('OCR')
    expect(items[1]).toContain(`Đã nhận dạng ${EXPERIMENTAL} trên trang scan`)

    const html = buildHtmlReport(withImages)
    expect(html).toContain(PDF_SCOPE_NOTICE)
    expect(html).toContain('Trang có hình ảnh: hãy xem lại trên bản gốc (Cũ: trang 1, 3; Mới: trang 2)')
    expect(html).toContain(EXPERIMENTAL)
    expect(html).toContain(RELIABILITY)
  })

  it('formats one-sided digital-image page warnings and validates union PDF responses in comparePdf', async () => {
    const base = makeResult()
    const unionPayload: StructuredResult = {
      ...base,
      b3_schema_version: 'b3-v2',
      scope_notice: PDF_SCOPE_NOTICE,
      warnings: ['DIGITAL_IMAGE_PAGES:new=2,5'],
      needs_review: true,
      old_document: {
        ...base.old_document,
        source_type: 'PDF_DIGITAL',
        page_dimensions: [{ page_number: 1, width: 595, height: 842, rotation: 0 }],
      },
      new_document: {
        ...base.new_document,
        source_type: 'PDF_DIGITAL',
        page_count: 5,
        page_dimensions: [{ page_number: 1, width: 595, height: 842, rotation: 0 }],
        ocr_pages: [3],
        ocr_lines: [
          {
            page: 3,
            line_index: 0,
            text: '1. Khoản scan',
            x0: 40,
            top: 50,
            x1: 300,
            bottom: 64,
            source: 'OCR',
            conf: 90,
            min_conf: 88,
            words: [{ text: '1.', x0: 40, top: 50, x1: 55, bottom: 64, conf: 88, source: 'OCR', critical: null }],
          },
        ],
        ocr_evidence: [
          {
            page: 3,
            x0: 40,
            top: 50,
            x1: 300,
            bottom: 64,
            text: '100',
            critical: 'number',
            conf: 88,
            warning: 'OCR_UNVERIFIED line=1 word=2 ocr_needs_review single_reading',
            line_index: 0,
            raw_start: 0,
            raw_end: 3,
            node_id: null,
          },
        ],
      },
      ocr: {
        processing_status: 'COMPLETE',
        old_pages: [],
        new_pages: [3],
        old_low_quality_pages: [],
        new_low_quality_pages: [],
        review_required: true,
      },
    }

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(unionPayload), { status: 200 })))
    const oldFile = new File(['%PDF-1.4'], 'old.pdf', { type: 'application/pdf' })
    const newFile = new File(['%PDF-1.4'], 'new.pdf', { type: 'application/pdf' })
    const parsed = await comparePdf(oldFile, newFile)
    expect(parsed.scope_notice).toBe(PDF_SCOPE_NOTICE)
    expect(parsed.ocr?.new_pages).toEqual([3])
    expect(parsed.old_document.page_dimensions).toHaveLength(1)

    const user = userEvent.setup()
    render(<ResultSummary result={parsed} counts={{ changed: 1, semantic: 0, review: 0 }} />)
    await user.click(screen.getByRole('button', { name: /1 cảnh báo/ }))
    expect(
      screen.getByText('Trang có hình ảnh: hãy xem lại trên bản gốc (Mới: trang 2, 5)'),
    ).toBeInTheDocument()

    const limitErr = formatApiError(new ApiError('cần OCR 22 trang scan', 422, 'OCR_PAGE_LIMIT_EXCEEDED'))
    expect(limitErr.message).toContain('20 trang')
  })
})

it('labels incomplete and unverified OCR warnings in the menu and HTML export without requiring clause items', async () => {
  const result = makeResult({ alignments: [] })
  result.old_document.nodes = []
  result.new_document.nodes = []
  result.old_document.page_warnings = [{
    page_number: 1,
    warnings: ['OCR_INCOMPLETE', 'OCR_CONTENT_UNVERIFIED', 'OCR_CRITICAL_TOKEN_UNVERIFIED'],
  }]
  render(<ResultSummary result={result} counts={{ changed: 0, semantic: 0, review: 0 }} />)
  await userEvent.click(screen.getByRole('button', { name: '3 cảnh báo' }))
  const menu = screen.getByRole('status', { name: 'Danh sách cảnh báo' })
  const html = buildHtmlReport(result)
  for (const label of [
    `Nhận dạng ${EXPERIMENTAL} chưa hoàn tất do giới hạn thời gian xử lý`,
    `Nội dung ${EXPERIMENTAL} chưa xác thực, cần đối chiếu với bản gốc`,
    `Số tiền, ngày tháng hoặc con số quan trọng từ ${EXPERIMENTAL} cần đối chiếu bản gốc`,
  ]) {
    expect(menu).toHaveTextContent(label)
    expect(html).toContain(label)
  }
})

it.each([true, false])('labels OCR-derived workspace content and evidence only when present (%s)', async (withOcr) => {
  const result = makeResult({ warnings: withOcr ? [] : ['DIGITAL_IMAGE_PAGES:new=1'] })
  result.new_document = {
    ...result.new_document, source_type: 'PDF_DIGITAL', page_count: 1,
    ...(withOcr ? { ocr_pages: [1] } : {}),
  }
  result.alignments[0].table_diffs = [{
    table_index: 0, table_status: 'COMPLETE', has_header: false,
    key_columns: [], columns: [], rows: [], review_priority: 'LOW', warnings: [], needs_review: false,
  }]
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(result))))
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  render(<App />)
  fireEvent.change(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), { target: { value: 'Cũ' } })
  fireEvent.change(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), { target: { value: 'Mới' } })
  fireEvent.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))

  const fullDocument = await screen.findByRole('region', { name: 'Toàn văn tài liệu đối chiếu' })
  const page = within(fullDocument).getByRole('separator')
  const clause = within(fullDocument).getByRole('article')
  const treeItem = screen.getByRole('treeitem')
  if (withOcr) {
    expect(page).toHaveTextContent(EXPERIMENTAL)
    expect(clause).toHaveTextContent(EXPERIMENTAL)
    expect(treeItem).toHaveTextContent(EXPERIMENTAL)
  } else {
    expect(fullDocument).not.toHaveTextContent(EXPERIMENTAL)
    expect(treeItem).not.toHaveTextContent(EXPERIMENTAL)
  }

  fireEvent.click(screen.getByRole('button', { name: 'Gộp' }))
  const merged = screen.getByRole('article', { name: /Đối chiếu gộp/ })
  if (withOcr) expect(merged).toHaveTextContent(EXPERIMENTAL)
  else expect(merged).not.toHaveTextContent(EXPERIMENTAL)

  fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
  fireEvent.click(screen.getByRole('button', { name: 'Chi tiết' }))
  const evidence = screen.getByText(/Bằng chứng nguồn/)
  expect(screen.getByText('Bản cũ').closest('article')).not.toHaveTextContent(EXPERIMENTAL)
  const newPane = screen.getByText('Bản mới').closest('article')
  const table = screen.getByRole('heading', { name: /Bảng/ }).closest('.table-diff-card')
  const exported = new DOMParser().parseFromString(buildHtmlReport(result), 'text/html')
  const oldHeading = exported.querySelector('.side-by-side section:first-child h3')?.textContent
  const newHeading = exported.querySelector('.side-by-side section:last-child h3')?.textContent
  const exportedTable = exported.querySelector('.table-diff')?.textContent
  expect(oldHeading).toContain('Phiên bản cũ')
  expect(oldHeading).not.toContain(EXPERIMENTAL)
  if (withOcr) {
    expect(newPane).toHaveTextContent(EXPERIMENTAL)
    expect(evidence).toHaveTextContent(EXPERIMENTAL)
    expect(table).toHaveTextContent(EXPERIMENTAL)
    expect(newHeading).toContain(EXPERIMENTAL)
    expect(exportedTable).toContain(EXPERIMENTAL)
  } else {
    expect(newPane).not.toHaveTextContent(EXPERIMENTAL)
    expect(evidence).not.toHaveTextContent(EXPERIMENTAL)
    expect(table).not.toHaveTextContent(EXPERIMENTAL)
    expect(exported.body.textContent).not.toContain(EXPERIMENTAL)
  }
})

it('labels OCR review reasons in clause analysis from warning codes alone', () => {
  const result = makeResult()
  const row = result.alignments[0]
  row.warnings = ['OCR_CONTENT_UNVERIFIED', 'OCR_CRITICAL_TOKEN_UNVERIFIED']
  render(<AnalysisPanel result={result} row={row} />)
  const analysis = screen.getByRole('region', { name: 'Phân tích điều khoản' })
  expect(analysis).toHaveTextContent(`Nội dung ${EXPERIMENTAL} chưa xác thực`)
  expect(analysis).toHaveTextContent(`con số quan trọng từ ${EXPERIMENTAL} cần đối chiếu bản gốc`)
})

async function openWorkspace(result: StructuredResult) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(result))))
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  render(<App />)
  fireEvent.change(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), { target: { value: 'Cũ' } })
  fireEvent.change(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), { target: { value: 'Mới' } })
  fireEvent.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  await screen.findByRole('region', { name: 'Toàn văn tài liệu đối chiếu' })
}

const unchangedTableRow: TableRowDiff = {
  row_key: 'Giá trị', old_row_index: 0, new_row_index: 0,
  old_row_span: { start: 0, end: 6 }, new_row_span: { start: 0, end: 6 },
  status: 'UNCHANGED', review_priority: 'LOW', cell_diffs: [], warnings: [], needs_review: false,
}

it.each([true, false])('labels collapsed unchanged table cards in Song song and Gộp only with OCR (%s)', async (withOcr) => {
  const result = makeResult()
  if (withOcr) result.new_document.ocr_pages = [1]
  result.alignments[0].table_diffs = [{
    table_index: 0, table_status: 'COMPLETE', has_header: false, key_columns: [],
    columns: [], rows: [unchangedTableRow], review_priority: 'LOW', warnings: [], needs_review: false,
  }]
  await openWorkspace(result)

  for (const mode of ['Song song', 'Gộp']) {
    fireEvent.click(screen.getByRole('button', { name: mode }))
    const expand = screen.getByRole('button', { name: 'Hiện bảng' })
    expect(expand).toHaveAttribute('aria-expanded', 'false')
    const card = expand.closest('.table-unchanged-card')
    expect(card).toHaveTextContent('không đổi')
    if (withOcr) expect(card).toHaveTextContent(EXPERIMENTAL)
    else expect(card).not.toHaveTextContent(EXPERIMENTAL)
  }

  const report = new DOMParser().parseFromString(buildHtmlReport(result), 'text/html')
  const flag = report.querySelector('.table-diff small > strong.review-flag')
  if (withOcr) expect(flag?.textContent).toBe(EXPERIMENTAL)
  else expect(flag).toBeNull()
})

it.each(['destination page', 'table warning', 'row warning', 'none'] as const)(
  'labels an unavailable moved table and its parent views using OCR evidence from %s',
  async (source) => {
    const result = makeResult()
    const row = result.alignments[0]
    const base = result.new_document.nodes[0]
    const destination = {
      ...base, node_id: 'table-destination', number_label: '2', title: 'Điều khoản 2',
      source_segments: base.source_segments.map((segment) => ({ ...segment, page: 2 })),
    }
    result.new_document.nodes = [base, destination]
    result.new_document.page_count = 2
    if (source === 'destination page') result.new_document.ocr_pages = [2]
    if (source === 'row warning') row.warnings = ['OCR_CONTENT_UNVERIFIED']
    row.table_diffs = [{
      table_index: 0, new_node_id: destination.node_id, table_status: 'COMPLETE',
      has_header: false, key_columns: [], columns: [],
      rows: [{ ...unchangedTableRow, new_row_span: { start: 0, end: 200 } }],
      review_priority: 'LOW', needs_review: false,
      warnings: source === 'table warning' ? ['OCR_CONTENT_UNVERIFIED'] : [],
    }]
    const oldEntity = {
      entity_id: 'e1', signal_type: 'MONEY' as const, raw_text: '100 VND',
      char_start: 0, char_end: 7, money_amount: '100', money_currency: 'VND',
      is_ambiguous: false, evidence_scope: 'EXPLICIT' as const, source_evidence: [],
    }
    row.entity_deltas = [{
      signal_type: 'MONEY_CHANGE', pairing_status: 'PAIRED', is_value_changed: true, summary: '',
      old_entity: oldEntity, new_entity: { ...oldEntity, entity_id: 'e2', raw_text: '200 VND', money_amount: '200' },
    }]
    result.alignments.push({
      ...row, old_node_id: null, new_node_id: destination.node_id, category: 'ADDED',
      word_changes: [], table_diffs: [], entity_deltas: [], warnings: [], review_reasons: [],
    })
    await openWorkspace(result)
    const treeItem = screen.getByRole('treeitem', { name: /Điều khoản 1/ })
    const fullClause = document.querySelector('.full-clause[data-alignment-index="0"]')
    const fullClauseBadge = fullClause?.querySelector(':scope > .ocr-badge')
    if (source === 'none') expect(fullClauseBadge).toBeNull()
    else expect(fullClauseBadge).toHaveTextContent(EXPERIMENTAL)

    fireEvent.click(screen.getByRole('button', { name: 'Gộp' }))
    const merged = screen.getByRole('article', { name: /Đối chiếu gộp/ })
    const table = within(merged).getByRole('heading', { name: /Bảng/ }).closest('.table-diff-card')
    expect(table?.querySelector('.inline-unavailable')).toBeInTheDocument()
    expect(table).toHaveTextContent('Bảng đã chuyển sang')
    expect(screen.getByRole('button', { name: 'Chi tiết' })).toHaveAttribute('aria-expanded', 'false')
    const analysis = screen.getByRole('region', { name: 'Phân tích điều khoản' })
    const delta = analysis.querySelector('.delta-card')
    expect(delta?.querySelector('.delta-values')).toHaveTextContent(/100.*200/)

    for (const location of [
      treeItem.querySelector('.tree-label-group'), merged.querySelector(':scope > header'),
      table?.querySelector('.table-title-line'), analysis.querySelector('.provenance-line'), delta,
    ]) {
      expect(location).toBeInTheDocument()
      const badge = location?.querySelector('.ocr-badge')
      if (source === 'none') expect(badge).toBeNull()
      else expect(badge).toHaveTextContent(EXPERIMENTAL)
    }
  },
)

it('shows the experimental label and reliability warning for a 422 OCR page limit in the PDF form', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
    error_code: 'OCR_PAGE_LIMIT_EXCEEDED', detail: 'cần OCR 21 trang scan',
  }), { status: 422 })))
  render(<App />)
  fireEvent.click(screen.getByRole('tab', { name: 'PDF kỹ thuật số' }))
  for (const label of [/Phiên bản cũ/, /Phiên bản mới/]) {
    fireEvent.change(screen.getByLabelText(label), {
      target: { files: [new File(['%PDF-1.4'], 'contract.pdf', { type: 'application/pdf' })] },
    })
  }
  fireEvent.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent(EXPERIMENTAL)
  expect(alert).toHaveTextContent('20 trang')
  expect(alert).toHaveTextContent(RELIABILITY)
  expect(formatApiError(new ApiError('Invalid PDF', 422, 'INVALID_OR_ENCRYPTED_PDF')).message)
    .not.toContain(EXPERIMENTAL)
})
