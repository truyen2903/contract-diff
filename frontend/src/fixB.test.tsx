import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResultSummary } from './components/ResultSummary'
import { StructuralTree } from './components/StructuralTree'
import {
  isOcrVerifyReason,
  ocrLineCorrectionLabel,
  ocrReviewForChanges,
  ocrVerifyChangeCount,
  totalOcrVerifyChangeCount,
  wordChangeIndices,
} from './ocr'
import { buildHtmlReport } from './report'
import {
  buildSummaryWarnings,
  collectGlobalWarningEntries,
  documentPageWarnings,
  ocrUnavailableSides,
  reasonLabel,
  rowCategoryLabel,
  sanitizeOcrMessage,
  uncomparedRowLabel,
} from './semanticStage'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, OcrReviewItem, StructuredResult } from './types'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const replace = (start: number, end: number) => ({ type: 'replace' as const, old_span: { start, end }, new_span: { start, end } })
const deletion = (start: number, end: number) => ({ type: 'delete' as const, old_span: { start, end }, new_span: null, new_anchor: start })

function node(id: string, label: string, text: string): CompactNode {
  return {
    node_id: id, node_type: 'CLAUSE', parent_id: null, own_text: text, section_context: null,
    number_label: label, title: null, warnings: [], body_offset: 0, raw_offsets_exact: true,
    source_segments: [{ page: 1, own_start: 0, own_end: text.length, clean_start: 0, clean_end: text.length, raw_start: 0, raw_end: text.length, raw_exact: true }],
  }
}

function row(overrides: Partial<AlignmentRow>): AlignmentRow {
  const base = makeResult().alignments[0]
  return { ...base, needs_review: false, review_reasons: [], ...overrides }
}

/**
 * Row 0: money change (w0) + accent-only change (w1, ocr_variant)
 * Row 1: real change touching OCR, ocr_source only (informational)
 * Row 2: "không" deleted, wrongly tagged ocr_variant by an older backend
 * Row 3: UNCOMPARED (old page 2 OCR failed)
 */
function ocrFixture(extra: Partial<StructuredResult> = {}): StructuredResult {
  const base = makeResult()
  const nodes = [
    node('n0', '1', 'Giá 10.000.000 đồng, Vật tư'),
    node('n1', '2', 'Thời hạn 30 ngày'),
    node('n2', '3', 'Bên A không chịu phạt'),
    node('n3', '4', 'Điều khoản chỉ đọc được ở bản mới'),
  ]
  const ocrReview: OcrReviewItem[] = [
    { row: 0, change: 1, reason: 'ocr_variant' },
    { row: 0, change: 0, reason: 'ocr_source' },
    { row: 1, change: 0, reason: 'ocr_source' },
    { row: 2, change: 0, reason: 'ocr_variant' },
  ]
  return {
    ...base,
    old_document: { ...base.old_document, nodes: nodes.slice(0, 3) },
    new_document: { ...base.new_document, nodes },
    alignments: [
      row({ old_node_id: 'n0', new_node_id: 'n0', word_changes: [replace(4, 14), replace(22, 26)], review_priority: 'CRITICAL', needs_review: true, review_reasons: ['MONEY_CHANGE_MATERIAL'] }),
      row({ old_node_id: 'n1', new_node_id: 'n1', word_changes: [replace(9, 11)] }),
      row({ old_node_id: 'n2', new_node_id: 'n2', word_changes: [deletion(6, 11)], needs_review: true, review_reasons: ['NEGATION_CHANGE'] }),
      row({
        old_node_id: null, new_node_id: 'n3', category: 'UNCOMPARED', word_changes: [], needs_review: true,
        review_reasons: ['OCR_PAGE_UNCOMPARED'], warnings: ['OCR_PAGE_UNCOMPARED'],
        uncompared: { failed_side: 'old', pages: [2] },
      }),
    ],
    ocr_review: ocrReview,
    ...extra,
  }
}

describe('2b: OCR reasons belong to one change, not to the whole row', () => {
  it('maps layout change ids to word-change indices of the same row only', () => {
    expect(wordChangeIndices(['r0:w1', 'r0:w3', 'r1:w0', 'r0:whole', 'r0:t0:1'], 0)).toEqual([1, 3])
  })

  it('returns OCR items only for the selected change', () => {
    const result = ocrFixture()
    expect(ocrReviewForChanges(result, 0, [0]).map((item) => item.reason)).toEqual(['ocr_source'])
    expect(ocrReviewForChanges(result, 0, [1]).map((item) => item.reason)).toEqual(['ocr_variant'])
    expect(ocrReviewForChanges(result, 0, [])).toEqual([])
  })

  it('counts only ocr_variant / ocr_low_confidence and never a deleted negation as "misreading"', () => {
    const result = ocrFixture()
    expect(isOcrVerifyReason('ocr_source')).toBe(false)
    expect(ocrVerifyChangeCount(result, 0)).toBe(1)
    expect(ocrVerifyChangeCount(result, 1)).toBe(0)
    expect(ocrVerifyChangeCount(result, 2)).toBe(0)
    expect(totalOcrVerifyChangeCount(result)).toBe(1)
  })

  it('tree shows one count badge on the right clause and none next to money-only or negation rows', () => {
    const result = ocrFixture({
      ocr_review: [
        { row: 0, change: 1, reason: 'ocr_low_confidence' },
        { row: 2, change: 0, reason: 'ocr_variant' },
      ],
    })
    result.alignments[1] = { ...result.alignments[1], review_priority: 'CRITICAL', needs_review: true, review_reasons: ['MONEY_CHANGE_MATERIAL'] }
    render(<StructuralTree result={result} selected={0} onSelect={vi.fn()} />)
    const items = screen.getAllByRole('treeitem')
    expect(within(items[0]).getByText('1 thay đổi cần đối chiếu OCR')).toBeInTheDocument()
    expect(within(items[1]).queryByText(/cần đối chiếu OCR/)).toBeNull()
    expect(within(items[2]).queryByText(/cần đối chiếu OCR/)).toBeNull()
    expect(screen.queryByText('Cần đối chiếu OCR')).toBeNull()
  })

  it('never stacks badges: one change-type icon and at most one badge per row', () => {
    const result = ocrFixture()
    render(<StructuralTree result={result} selected={0} onSelect={vi.fn()} />)
    for (const item of screen.getAllByRole('treeitem')) {
      expect(item.querySelectorAll('.tree-marker').length).toBeLessThanOrEqual(1)
      const badges = item.querySelectorAll('.ocr-review-pill').length + item.querySelectorAll('.warning-icon').length
      expect(badges).toBeLessThanOrEqual(1)
    }
    // Row 0 needs review AND has an OCR count: only the OCR badge is shown
    const first = screen.getAllByRole('treeitem')[0]
    expect(first.querySelector('.warning-icon')).toBeNull()
    expect(within(first).getByText('1 thay đổi cần đối chiếu OCR')).toBeInTheDocument()
    // Row 2 (negation) keeps its plain review icon, no OCR badge
    const negation = screen.getAllByRole('treeitem')[2]
    expect(within(negation).getByLabelText('Cần xem lại')).toBeInTheDocument()
  })
})

describe('3a: UNCOMPARED rows and OCR_UNAVAILABLE', () => {
  it('labels an uncompared row with side and pages, never as added/deleted', () => {
    const uncompared = ocrFixture().alignments[3]
    expect(uncomparedRowLabel(uncompared)).toBe('Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')
    expect(rowCategoryLabel(uncompared)).toBe('Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')
    expect(uncomparedRowLabel({ category: 'UNCOMPARED', uncompared: { failed_side: 'new', pages: [3, 1] } }))
      .toBe('Chưa so sánh được (trang OCR lỗi, bản mới trang 1, 3)')
    expect(reasonLabel('OCR_PAGE_UNCOMPARED')).toMatch(/Chưa so sánh được/)
  })

  it('tree shows "Chưa so sánh được" with the page detail and a neutral marker', () => {
    render(<StructuralTree result={ocrFixture()} selected={0} onSelect={vi.fn()} />)
    const item = screen.getAllByRole('treeitem')[3]
    const badge = within(item).getByText('Chưa so sánh được')
    expect(badge).toHaveAttribute('title', 'Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')
    expect(within(item).getByLabelText('Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')).toHaveClass('tree-marker-uncompared')
    expect(within(item).queryByLabelText('Đã thêm')).toBeNull()
    // Not counted as a change in the tree filter (header uses the same rule)
    expect(screen.getByRole('button', { name: 'Thay đổi (3)' })).toBeInTheDocument()
  })

  it('exports the uncompared label and a blocking notice in the report', () => {
    const html = buildHtmlReport(ocrFixture({ warnings: ['OCR_UNAVAILABLE:old'] }), '2026-12-16T00:00:00Z')
    expect(html).toContain('Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')
    expect(html).toContain('data-category="UNCOMPARED"')
    expect(html).toContain('Chưa so sánh đầy đủ')
    expect(html).toContain('Chưa nhận dạng được chữ cho bản cũ. Kết quả chưa so sánh phần này.')
    expect(html).toContain('1 chưa so sánh được')
  })

  it('reads OCR_UNAVAILABLE per side from document and top-level warnings', () => {
    const base = makeResult()
    const result = makeResult({
      warnings: ['OCR_UNAVAILABLE:new'],
      old_document: { ...base.old_document, warnings: ['OCR_UNAVAILABLE:old'] },
    })
    expect(ocrUnavailableSides(result)).toEqual(['old', 'new'])
    expect(reasonLabel('OCR_UNAVAILABLE:new')).toBe('Chưa nhận dạng được chữ cho bản mới. Kết quả chưa so sánh phần này.')
  })

  it('header never looks clean when one side has no OCR: blocking banner on top, headline says not fully compared', () => {
    const base = makeResult()
    const result = makeResult({
      needs_review: false,
      warnings: ['OCR_UNAVAILABLE:new', 'OCR_FAILED_PAGES:new=1,2'],
      alignments: [],
      new_document: { ...base.new_document, warnings: ['OCR_UNAVAILABLE:new', 'OCR_FAILED_PAGES:new=1,2'] },
    })
    render(<ResultSummary result={result} counts={{ changed: 0, review: 0 }} />)
    expect(screen.getByText('Chưa so sánh đầy đủ')).toBeInTheDocument()
    expect(screen.queryByText('Đối chiếu hoàn tất')).toBeNull()
    expect(screen.getByRole('alert')).toHaveTextContent('Chưa nhận dạng được chữ cho bản mới. Kết quả chưa so sánh phần này.')
  })
})

describe('Header line and warnings cleanup', () => {
  it('shows one plain line: thay đổi · cần xem lại · cần đối chiếu bản gốc · chưa so sánh được', () => {
    render(<ResultSummary result={ocrFixture()} counts={{ changed: 3, review: 2, ocrVerify: 1, uncompared: 1 }} />)
    expect(screen.getByLabelText('Tóm tắt thay đổi'))
      .toHaveTextContent('3 thay đổi · 2 cần xem lại · 1 cần đối chiếu bản gốc · 1 chưa so sánh được')
    expect(screen.queryByText(/Tín hiệu/)).toBeNull()
  })

  it('hides the OCR and uncompared parts when they are zero', () => {
    render(<ResultSummary result={makeResult()} counts={{ changed: 4, review: 0, ocrVerify: 0, uncompared: 0 }} />)
    expect(screen.getByLabelText('Tóm tắt thay đổi')).toHaveTextContent(/^4 thay đổi · 0 cần xem lại$/)
  })

  it('de-duplicates "no text" warnings, writes per-side sentences and puts blocking warnings first', () => {
    const base = makeResult()
    const result = makeResult({
      warnings: ['OCR_PAGES:old=1;new=1', 'OCR_FAILED_PAGES:old=2;new=3'],
      old_document: { ...base.old_document, warnings: ['EMPTY_TEXT', 'ALL_CONTENT_MASKED'], page_warnings: [{ page_number: 1, warnings: ['EMPTY_OR_SCANNED_PAGE'] }] },
      new_document: { ...base.new_document, warnings: [], page_warnings: [{ page_number: 2, warnings: ['EMPTY_OR_SCANNED_PAGE'] }] },
    })
    const pageWarnings = documentPageWarnings(result)
    const entries = collectGlobalWarningEntries(result, { pageCodes: new Set(pageWarnings.flatMap((w) => w.warnings)) })
    const warnings = buildSummaryWarnings(entries, pageWarnings)
    const texts = warnings.map((w) => w.text)
    expect(texts[0]).toBe('Không nhận dạng được chữ: bản cũ trang 2; bản mới trang 3.')
    expect(warnings[0].blocking).toBe(true)
    expect(texts).toContain('Trang không có chữ đọc được (trang trống hoặc bản scan): bản cũ trang 1; bản mới trang 2')
    expect(texts).toContain('Bản cũ: Toàn bộ nội dung bị che bởi bộ lọc bố cục')
    expect(texts.some((t) => /Tài liệu không có chữ/.test(t))).toBe(false)
    expect(texts.some((t) => /\(.*\(/.test(t))).toBe(false)
  })
})

describe('7: OCR messages and combined warnings', () => {
  it('never shows "quá 0 giây"', () => {
    expect(sanitizeOcrMessage('Hết thời gian nhận dạng chữ cho cả tệp (quá 0 giây)')).toBe('Hết thời gian nhận dạng chữ cho cả tệp (quá giới hạn thời gian)')
    expect(sanitizeOcrMessage('quá 0.0 giây')).toBe('quá giới hạn thời gian')
    expect(sanitizeOcrMessage('Hết thời gian (quá 600 giây)')).toBe('Hết thời gian (quá 600 giây)')
    expect(sanitizeOcrMessage(undefined)).toBeUndefined()
  })

  it('parses combined OCR_PAGES / OCR_LOW_CONFIDENCE warnings for both sides', () => {
    expect(reasonLabel('OCR_PAGES:old=1,2;new=1')).toBe('Chữ được nhận dạng bằng OCR: bản cũ trang 1, 2; bản mới trang 1.')
    expect(reasonLabel('OCR_LOW_CONFIDENCE:new=4')).toBe('Chữ OCR độ tin cậy thấp, cần đối chiếu bản gốc: bản mới trang 4.')
  })
})

describe('§5: confirmed vs corrected OCR line labels', () => {
  const line = { text: 'Vật tư', ocr_text: undefined, corrected: false }
  it('labels a pending confirmation (same text) as "Đã xác nhận" and an edit as "Chữ OCR đã sửa"', () => {
    expect(ocrLineCorrectionLabel(line)).toBeNull()
    expect(ocrLineCorrectionLabel(line, 'Vật tư')).toBe('Đã xác nhận')
    expect(ocrLineCorrectionLabel(line, 'Vật tư.')).toBe('Chữ OCR đã sửa')
  })
  it('compares backend-corrected lines with ocr_text after NFC normalisation', () => {
    const decomposed = 'Vật tư'.normalize('NFD')
    expect(ocrLineCorrectionLabel({ text: 'Vật tư', ocr_text: decomposed, corrected: true })).toBe('Đã xác nhận')
    expect(ocrLineCorrectionLabel({ text: 'Vật tư', ocr_text: 'Vat tu', corrected: true })).toBe('Chữ OCR đã sửa')
  })
})
