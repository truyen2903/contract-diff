import { describe, expect, it } from 'vitest'
import { buildHtmlReport, escapeHtml } from './report'
import { makeResult } from './test/fixtures'

describe('HTML report', () => {
  it('escapes contract-controlled text in every rendered field', () => {
    const result = makeResult({
      old_document: { ...makeResult().old_document, nodes: [{ ...makeResult().old_document.nodes[0], title: '<img src=x onerror=alert(1)>' }] },
    })
    const html = buildHtmlReport(result)
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).not.toContain('<img src=x')
    expect(html).toContain("default-src 'none'")
    expect(html).toContain('không phải tư vấn pháp lý')
    expect(html).toContain('Giá trị là 10.')
    expect(html).toContain('Trang')
  })

  it('escapes quotes and apostrophes', () => {
    expect(escapeHtml(`"><script>alert('x')</script>`)).toBe('&quot;&gt;&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;')
  })

  it('includes UNCHANGED rows that require review and renders warnings consistently', () => {
    const base = makeResult()
    const row = {
      ...base.alignments[0],
      category: 'UNCHANGED' as const,
      review_priority: 'HIGH' as const,
      needs_review: true,
      review_reasons: ['INTERNAL_CROSS_REFERENCE_RISK'],
      warnings: ['INTERNAL_CROSS_REFERENCE_RISK', 'AMBIGUOUS_ENTITY'],
    }
    const html = buildHtmlReport({
      ...base,
      alignments: [row],
      warnings: ['INTERNAL_CROSS_REFERENCE_RISK'],
      old_document: {
        ...base.old_document,
        page_count: 2,
        needs_review: true,
        page_warnings: [
          { page_number: 1, warnings: [] },
          { page_number: 2, warnings: ['EMPTY_OR_SCANNED_PAGE', '<script>x</script>'] },
        ],
      },
    })
    expect(html).toContain('0 thay đổi · 1 cần xem lại')
    expect(html).toContain('UNCHANGED')
    expect(html).toContain('Rủi ro dẫn chiếu nội bộ')
    expect(html).toContain('Giá trị thực thể mơ hồ cần kiểm tra')
    expect(html).toContain('Trang trống hoặc PDF scan không có text đọc được')
    expect(html).toContain('&lt;script&gt;x&lt;/script&gt;')
    expect(html).not.toContain('<script>x</script>')
    expect(html).toContain('@media print')
  })

  it('hides review reason banner when needs_review is false', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      needs_review: false,
      alignments: [{ ...base.alignments[0], needs_review: false, review_reasons: ['TEXT_EDIT'], warnings: [] }],
    })
    expect(html).toContain('1 thay đổi · 0 cần xem lại')
    expect(html).not.toContain('class="review-reasons"')
    expect(html).not.toContain('TEXT_EDIT')
  })

  it('escapes unexpected string page values in page warnings', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      needs_review: true,
      old_document: {
        ...base.old_document,
        needs_review: true,
        page_warnings: [
          { page_number: '<img src=x onerror=alert(1)>' as unknown as number, warnings: ['EMPTY_OR_SCANNED_PAGE'] },
        ],
      },
    })
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).not.toContain('<img src=x')
  })

  it('retains document and page warnings when alignments is empty without claiming no review needed', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      alignments: [],
      needs_review: true,
      warnings: [],
      old_document: {
        ...base.old_document,
        nodes: [],
        needs_review: true,
        warnings: ['NO_STRUCTURE_DETECTED'],
        page_warnings: [{ page_number: 1, warnings: ['EMPTY_TEXT', 'EMPTY_OR_SCANNED_PAGE'] }],
      },
      new_document: {
        ...base.new_document,
        nodes: [],
        needs_review: true,
        warnings: [],
        page_warnings: [{ page_number: 1, warnings: ['EMPTY_TEXT', 'EMPTY_OR_SCANNED_PAGE'] }],
      },
    })
    expect(html).toContain('Không nhận diện được cấu trúc điều khoản')
    expect(html).toContain('Trang trống hoặc PDF scan không có text đọc được')
    expect(html).toContain('Tài liệu không có nội dung văn bản')
    expect(html).not.toContain('không có mục cần xem lại')
  })
})
