import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { compareText } from './api'
import { AnalysisPanel } from './components/AnalysisPanel'
import { buildHtmlReport } from './report'
import { reasonLabel } from './semanticStage'
import { makeResult } from './test/fixtures'
import type { StructuredResult } from './types'

function partial(): StructuredResult {
  const base = makeResult()
  return {
    ...base,
    semantic_stage: { status: 'INCOMPLETE_BUDGET', error: { error_code: 'ALIGNMENT_BUDGET_EXCEEDED', detail: 'development budget boundary' } },
    alignments: base.alignments.map((row) => ({ ...row, review_priority: 'UNASSESSED', warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'], review_reasons: ['SEMANTIC_ANALYSIS_INCOMPLETE'] })),
    warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
  }
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('labels safety net and backend warning/reason codes in Vietnamese', () => {
  const knownCodes = [
    'SEMANTIC_ANALYSIS_INCOMPLETE', 'UNEXPLAINED_NUMBER_CHANGE', 'UNEXPLAINED_NEGATION_CHANGE',
    'DATE_OR_DURATION_CHANGE', 'INTERNAL_CROSS_REFERENCE_RISK', 'UNRESOLVED_CROSS_REFERENCE',
    'AMBIGUOUS_ENTITY', 'AMBIGUOUS_CLAUSE_ALIGNMENT', 'CRITICAL_PRIORITY_CHANGE',
    'PARENT_CHANGE_REQUIRES_REVIEW', 'TABLE_REQUIRES_MANUAL_REVIEW', 'CROSS_ARTICLE_CLAUSE_MOVE',
    'PARENT_ALIGNMENT_UNKNOWN', 'CLAUSE_STRUCTURE_MISMATCH', 'TITLE_ONE_SIDED',
    'SECTION_CONTEXT_CHANGED', 'AMBIGUOUS_CLAUSE_CANDIDATE', 'CLAUSE_INDENT_MISMATCH',
    'DUPLICATE_CLAUSE_NUMBER', 'NON_CONSECUTIVE_CLAUSE_NUMBER', 'NUMBERING_PARENT_MISMATCH',
    'ARTICLE_TITLE_UNRESOLVED', 'STRUCTURE_AFTER_SIGNATURE', 'UNCERTAIN_HEADING',
    'NO_STRUCTURE_DETECTED', 'ALL_CONTENT_MASKED', 'EMPTY_OR_SCANNED_PAGE',
    'GARBLED_TEXT_ENCODING', 'LINE_GEOMETRY_UNAVAILABLE', 'LAYOUT_CANDIDATE',
    'EMPTY_TEXT', 'NULL_CHARACTER', 'LABEL_NOT_AT_START', 'MONEY_CHANGE_MATERIAL', 'PERCENTAGE_CHANGE_MATERIAL',
    'MODALITY_SIGNAL_CHANGE_MATERIAL', 'ARTICLE_ADD_DELETE', 'CLAUSE_OR_TABLE_ADD_DELETE',
    'MOVED_AND_MODIFIED', 'VERBATIM_MOVE', 'TEXT_EDIT',
  ]
  for (const code of knownCodes) {
    expect(reasonLabel(code)).not.toBe(code)
  }
  expect(reasonLabel('UNEXPLAINED_NUMBER_CHANGE')).toBe('Số liệu thay đổi chưa được giải thích')
  expect(reasonLabel('UNEXPLAINED_NEGATION_CHANGE')).toBe('Từ phủ định thay đổi chưa được giải thích')
  expect(reasonLabel('DATE_OR_DURATION_CHANGE')).toBe('Thay đổi ngày hoặc thời hạn')
  expect(reasonLabel('EMPTY_OR_SCANNED_PAGE')).toBe('Trang không có chữ đọc được (trang trống hoặc bản scan)')
  expect(reasonLabel('CROSS_ARTICLE_CLAUSE_MOVE')).toBe('Khoản di chuyển sang điều khác')
  expect(reasonLabel('UNKNOWN_REASON')).toBe('UNKNOWN_REASON')
})

it('renders row warnings in AnalysisPanel when needs_review is true without entity deltas', async () => {
  const user = userEvent.setup()
  const result = makeResult()
  result.alignments[0] = {
    ...result.alignments[0],
    needs_review: true,
    review_priority: 'MEDIUM',
    review_reasons: ['UNEXPLAINED_NEGATION_CHANGE'],
    warnings: ['UNEXPLAINED_NEGATION_CHANGE', 'GARBLED_TEXT_ENCODING'],
    entity_deltas: [],
  }
  render(<AnalysisPanel result={result} row={result.alignments[0]} />)
  expect(screen.getByText('Từ phủ định thay đổi chưa được giải thích')).toBeInTheDocument()
  expect(screen.getByText('Lỗi mã hóa ký tự trong trang PDF')).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/entity delta|pipeline/i)
  await user.click(screen.getByRole('button', { name: /^Chi tiết$/ }))
  expect(screen.getByText('Không phát hiện thay đổi số liệu hoặc mốc thời gian.')).toBeInTheDocument()
})

it('surfaces page warnings in the results UI without falsely claiming full processing', async () => {
  const base = makeResult()
  const scanned: StructuredResult = {
    ...base,
    needs_review: true,
    warnings: [],
    alignments: [{ ...base.alignments[0], category: 'UNCHANGED', needs_review: false, warnings: [], review_reasons: [] }],
    old_document: {
      ...base.old_document,
      source_type: 'PDF_DIGITAL',
      page_count: 2,
      needs_review: true,
      page_warnings: [
        { page_number: 1, warnings: [] },
        { page_number: 2, warnings: ['EMPTY_OR_SCANNED_PAGE'] },
      ],
    },
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(scanned), { status: 200 })))
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
  await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
  expect(screen.getByText('Có nội dung cần xem lại')).toBeInTheDocument()
  expect(screen.queryByText('Các phiên bản đã được xử lý đầy đủ')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /1 cảnh báo/ }))
  expect(screen.getByText(/Trang không có chữ đọc được/)).toBeInTheDocument()
})

describe('incomplete semantic analysis', () => {
  it('does not describe unassessed signals as no change or LOW', () => {
    const result = partial()
    render(<AnalysisPanel result={result} row={result.alignments[0]} />)
    expect(screen.getByText('Chưa đánh giá')).toBeInTheDocument()
    expect(screen.getByText(/Phân tích tín hiệu chưa hoàn tất do giới hạn/)).toBeInTheDocument()
    expect(screen.queryByText(/Không phát hiện thay đổi semantic/)).not.toBeInTheDocument()
    expect(screen.queryByText('LOW')).not.toBeInTheDocument()
  })

  it('preserves the incomplete warning in HTML exports even without changed rows', () => {
    const result = partial()
    const html = buildHtmlReport(result)
    expect(html).toContain('Phân tích tín hiệu chưa hoàn tất')
    expect(html).toContain('Chưa đánh giá')
    expect(html).toContain('<mark class="diff-mark modified">Giá tr</mark>ị là 10.')
    result.alignments[0].category = 'UNCHANGED'
    expect(buildHtmlReport(result)).toContain('Phân tích tín hiệu chưa hoàn tất')
  })

  it('rejects a partial response that falsely labels an unassessed row LOW', async () => {
    const bad = partial()
    bad.alignments[0].review_priority = 'LOW'
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(bad), { status: 200 })))
    await expect(compareText('old', 'new')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })

  it('shows text results and an unknown semantic count in the results screen', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(partial()), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
    expect(screen.queryByText('Tín hiệu')).toBeNull()
    expect(document.body.textContent).not.toMatch(/\bSemantic\b/)
    expect(screen.getAllByText(/Phân tích tín hiệu chưa hoàn tất/).length).toBeGreaterThan(0)
  })
})

describe('H7-B3 empty alignment warning and export preservation', () => {
  async function renderSubmittedResult(payload: StructuredResult) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    return user
  }

  it('renders the table parse budget count underneath the corresponding version', async () => {
    const base = makeResult()
    const code = 'TABLE_PARSE_BUDGET_EXCEEDED:2'
    const user = await renderSubmittedResult({
      ...base,
      needs_review: true,
      warnings: [code],
      old_document: { ...base.old_document, warnings: [code], needs_review: true },
      routing_metadata: { processing_status: 'PARTIAL', decisions: [], limitations: ['TABLE_PARSE_BUDGET_EXCEEDED'] },
    })
    const warnBtn = await screen.findByRole('button', { name: /1 cảnh báo/ })
    await user.click(warnBtn)
    expect(screen.getByText(/Bản cũ: Không phân tích cấu trúc 2 bảng do vượt giới hạn xử lý/)).toBeInTheDocument()
    expect(screen.getAllByText(/Không phân tích cấu trúc 2 bảng/)).toHaveLength(1)
  })

  it('surfaces blank/scanned PDF page warnings, review status, and HTML export when alignments is empty', async () => {
    const base = makeResult()
    const blankPdfs: StructuredResult = {
      ...base,
      alignments: [],
      warnings: [],
      needs_review: true,
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: {
        ...base.old_document,
        source_type: 'PDF_DIGITAL',
        nodes: [],
        needs_review: true,
        warnings: [],
        page_warnings: [{ page_number: 1, warnings: ['EMPTY_TEXT', 'EMPTY_OR_SCANNED_PAGE'] }],
      },
      new_document: {
        ...base.new_document,
        source_type: 'PDF_DIGITAL',
        nodes: [],
        needs_review: true,
        warnings: [],
        page_warnings: [{ page_number: 1, warnings: ['EMPTY_TEXT', 'EMPTY_OR_SCANNED_PAGE'] }],
      },
    }
    const user = await renderSubmittedResult(blankPdfs)
    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
    expect(screen.getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    // EMPTY_TEXT and EMPTY_OR_SCANNED_PAGE say the same thing: one warning, not two.
    await user.click(screen.getByRole('button', { name: /1 cảnh báo/ }))
    expect(screen.getByText(/Trang không có chữ đọc được/)).toBeInTheDocument()
    expect(screen.queryByText(/Tài liệu không có chữ đọc được/)).toBeNull()
    expect(screen.getByRole('button', { name: /Xuất báo cáo/ })).toBeInTheDocument()
    expect(screen.queryByText('Các phiên bản đã được xử lý đầy đủ')).not.toBeInTheDocument()
    const html = buildHtmlReport(blankPdfs)
    expect(html).toContain('Trang không có chữ đọc được (trang trống hoặc bản scan)')
    expect(html).toContain('Tài liệu không có chữ đọc được')
    expect(html).not.toContain('không có mục cần xem lại')
  })

  it('surfaces one-sided empty/scanned document and top-level pipeline warnings when alignments is empty', async () => {
    const base = makeResult()
    const oneSided: StructuredResult = {
      ...base,
      alignments: [],
      warnings: ['NO_STRUCTURE_DETECTED'],
      needs_review: true,
      old_document: {
        ...base.old_document,
        source_type: 'PDF_DIGITAL',
        nodes: [],
        needs_review: true,
        warnings: ['ALL_CONTENT_MASKED'],
        page_warnings: [{ page_number: 1, warnings: ['EMPTY_OR_SCANNED_PAGE'] }],
      },
      new_document: {
        ...base.new_document,
        source_type: 'PDF_DIGITAL',
        nodes: [],
        needs_review: false,
        warnings: [],
        page_warnings: [],
      },
    }
    const user = await renderSubmittedResult(oneSided)
    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /3 cảnh báo/ }))
    expect(screen.getByText(/Không nhận diện được cấu trúc điều khoản/)).toBeInTheDocument()
    expect(screen.getByText(/Toàn bộ nội dung bị che bởi bộ lọc bố cục/)).toBeInTheDocument()
    expect(screen.getByText(/Trang không có chữ đọc được/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Xuất báo cáo/ })).toBeInTheDocument()
    const html = buildHtmlReport(oneSided)
    expect(html).toContain('Không nhận diện được cấu trúc điều khoản')
    expect(html).toContain('Toàn bộ nội dung bị che bởi bộ lọc bố cục')
  })

  it('preserves clean empty-state behavior when alignments is empty and there are zero warnings or review flags', async () => {
    const base = makeResult()
    const cleanEmpty: StructuredResult = {
      ...base,
      alignments: [],
      warnings: [],
      needs_review: false,
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: { ...base.old_document, nodes: [], needs_review: false, warnings: [], page_warnings: [] },
      new_document: { ...base.new_document, nodes: [], needs_review: false, warnings: [], page_warnings: [] },
    }
    await renderSubmittedResult(cleanEmpty)
    expect(await screen.findByText('Chưa có kết quả')).toBeInTheDocument()
    expect(screen.getByText('Không có điều khoản để hiển thị.')).toBeInTheDocument()
  })
})
