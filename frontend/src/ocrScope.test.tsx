import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { ApiError, comparePdf, formatApiError } from './api'
import { ResultSummary } from './components/ResultSummary'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { StructuredResult } from './types'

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
  })

  it('omits the PDF scope notice on plain-text comparisons without scope_notice', () => {
    const textResult = makeResult({ warnings: [], needs_review: false })
    render(<ResultSummary result={textResult} counts={{ changed: 1, semantic: 0, review: 0 }} />)
    expect(screen.queryByText(PDF_SCOPE_NOTICE)).toBeNull()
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

    await user.click(within(summary).getByRole('button', { name: /2 cảnh báo/ }))
    const warnList = within(summary).getByRole('status', { name: 'Danh sách cảnh báo' })
    const items = within(warnList).getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(items[0]).toBe('Trang có hình ảnh: hãy xem lại trên bản gốc (Cũ: trang 1, 3; Mới: trang 2)')
    expect(items[1]).toContain('Cũ (')
    expect(items[1]).toContain('OCR')

    const html = buildHtmlReport(withImages)
    expect(html).toContain(PDF_SCOPE_NOTICE)
    expect(html).toContain('Trang có hình ảnh: hãy xem lại trên bản gốc (Cũ: trang 1, 3; Mới: trang 2)')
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
