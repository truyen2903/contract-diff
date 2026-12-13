import { createHash } from 'node:crypto'
import { describe, expect, it, vi } from 'vitest'
import { buildHtmlReport, downloadHtmlReport, escapeHtml, MAX_B3_HTML_BYTES } from './report'
import { makeResult } from './test/fixtures'
import { scanEvidenceFixture } from './test/scanEvidence'

describe('HTML report', () => {
  it('shows how many table grids exceeded the parse budget on each side', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      old_document: { ...base.old_document, warnings: ['TABLE_PARSE_BUDGET_EXCEEDED:3'] },
      new_document: { ...base.new_document, warnings: ['TABLE_PARSE_BUDGET_EXCEEDED:5'] },
    })
    expect(html).toContain('Phiên bản cũ: Không phân tích cấu trúc 3 bảng do vượt giới hạn xử lý')
    expect(html).toContain('Phiên bản mới: Không phân tích cấu trúc 5 bảng do vượt giới hạn xử lý')
  })

  it('escapes contract-controlled text in every rendered field', () => {
    const result = makeResult({
      old_document: { ...makeResult().old_document, nodes: [{ ...makeResult().old_document.nodes[0], title: '<img src=x onerror=alert(1)>' }] },
    })
    const html = buildHtmlReport(result)
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).not.toContain('<img src=x')
    expect(html).toContain("default-src 'none'")
    expect(html).toContain('không phải tư vấn pháp lý')
    expect(html).toContain('<mark class="diff-mark modified">Giá tr</mark>ị là 10.')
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

  it('M2-B2: exports and highlights equal-kappa label-format change (Điều 2 -> ĐIỀU 2) as visible change', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      needs_review: false,
      old_document: {
        ...base.old_document,
        nodes: [{
          ...base.old_document.nodes[0],
          node_id: 'n1',
          node_type: 'ARTICLE',
          number_label: 'Điều 2',
          number_span: { start: 0, end: 6 },
          title: 'Thanh toán',
          own_text: 'Điều 2: Thanh toán',
        }],
      },
      new_document: {
        ...base.new_document,
        nodes: [{
          ...base.new_document.nodes[0],
          node_id: 'n1',
          node_type: 'ARTICLE',
          number_label: 'ĐIỀU 2',
          number_span: { start: 0, end: 6 },
          title: 'Thanh toán',
          own_text: 'ĐIỀU 2: Thanh toán',
        }],
      },
      alignments: [{
        ...base.alignments[0],
        old_node_id: 'n1',
        new_node_id: 'n1',
        node_type: 'ARTICLE',
        category: 'UNCHANGED',
        change_types: ['FORMAT_CHANGED'],
        label_change: null,
        word_changes: [],
        entity_deltas: [],
        semantic_signals: [],
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
    })
    expect(html).toContain('1 thay đổi')
    expect(html).toContain('<article>')
    expect(html).toContain('FORMAT_CHANGED')
    expect(html).toContain('<mark class="diff-mark format"')
    expect(html).toContain('Điều 2')
    expect(html).toContain('ĐIỀU 2')
    expect(html).not.toContain('Hai phiên bản không có thay đổi')
  })

  it('renders table_diffs and escapes XSS payloads in headers, row keys, and cell text', () => {
    const base = makeResult()
    const oldText = 'Mã | Đơn giá\nK1 | <script>alert(1)</script>'
    const newText = 'Mã | Đơn giá\nK1 | <img src=x onerror=alert(2)>'
    const html = buildHtmlReport({
      ...base,
      old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], own_text: oldText }] },
      new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], own_text: newText }] },
      alignments: [{
        ...base.alignments[0],
        word_changes: [],
        table_diffs: [{
          table_index: 0,
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [0],
          columns: [{ old_col: 0, new_col: 0, old_header: '<b>Mã</b>', new_header: '<b>Mã</b>', status: 'ADDED' }],
          rows: [{
            row_key: '<script>k</script>',
            old_row_index: 0,
            new_row_index: 0,
            old_row_span: { start: 13, end: oldText.length },
            new_row_span: { start: 13, end: newText.length },
            status: 'MOVED_AND_MODIFIED',
            review_priority: 'CRITICAL',
            cell_diffs: [{
              col_index_old: 1,
              col_index_new: 1,
              column_header: '<img onerror=x>',
              old_span: { start: 18, end: oldText.length },
              new_span: { start: 18, end: newText.length },
              word_changes: [],
              entity_deltas: [],
              review_priority: 'CRITICAL',
              warnings: ['CRITICAL_PRIORITY_CHANGE'],
              needs_review: true,
            }],
            warnings: ['CRITICAL_PRIORITY_CHANGE'],
            needs_review: true,
          }],
          review_priority: 'CRITICAL',
          warnings: ['CRITICAL_PRIORITY_CHANGE'],
          needs_review: true,
        }],
      }],
    })
    expect(html).toContain('Bảng #1')
    expect(html).toContain('MOVED_AND_MODIFIED')
    expect(html).toContain('&lt;script&gt;k&lt;/script&gt;')
    expect(html).toContain('&lt;img onerror=x&gt;')
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x onerror=alert(2)&gt;')
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('<img src=x')
  })

  it('exports semantic table markup, row text and warnings, including on an unchanged alignment', () => {
    const base = makeResult()
    const html = buildHtmlReport({
      ...base,
      alignments: [{
        ...base.alignments[0],
        category: 'UNCHANGED',
        needs_review: false,
        table_diffs: [{
          table_index: 0,
          table_status: 'INCOMPLETE_BUDGET',
          has_header: false,
          key_columns: [],
          columns: [],
          rows: [{
            row_key: 'Mục cũ',
            old_row_index: 4,
            new_row_index: null,
            old_row_span: { start: 0, end: 13 },
            new_row_span: null,
            status: 'DELETED',
            review_priority: 'HIGH',
            cell_diffs: [],
            warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
            needs_review: true,
          }],
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
        }],
      }],
    })
    const report = new DOMParser().parseFromString(html, 'text/html')
    const table = report.querySelector('table[aria-label="Bảng #1"]')
    expect(report.querySelector('.table-diff [role="status"]')?.textContent).toContain('chưa hoàn tất do giới hạn xử lý')
    expect(table?.querySelector('thead th[scope="col"]')?.textContent).toBe('Hàng')
    expect(table?.querySelector('tbody th[scope="row"]')?.textContent).toContain('Hàng cũ 5 → mới —')
    expect(table?.querySelector('[data-status="UNEXPLAINED_NUMBER_CHANGE"]')?.textContent).toContain('Số liệu thay đổi')
    expect(table?.querySelector('del')?.textContent).toBe('Giá trị là 10')
    expect(report.querySelector('link[rel="stylesheet"], script')).toBeNull()
    expect(report.querySelector('style')?.textContent).toContain('display: table-header-group')
    expect(html).not.toContain('Hai phiên bản không có thay đổi')
  })

  it('caps exported HTML report size at MAX_B3_HTML_BYTES with explicit truncation notice', () => {
    const base = makeResult()
    const bigText = 'Điều khoản dài lặp lại nội dung hợp đồng. '.repeat(2500)
    const nodes = Array.from({ length: 28 }, (_, i) => ({
      ...base.old_document.nodes[0],
      node_id: `n${i + 1}`,
      own_text: bigText,
    }))
    const alignments = nodes.map((n) => ({
      ...base.alignments[0],
      old_node_id: n.node_id,
      new_node_id: n.node_id,
      word_changes: [],
    }))
    const html = buildHtmlReport({
      ...base,
      old_document: { ...base.old_document, nodes },
      new_document: { ...base.new_document, nodes },
      alignments,
    })
    expect(new TextEncoder().encode(html).length).toBeLessThanOrEqual(MAX_B3_HTML_BYTES)
    expect(html).toContain('giới hạn 4 MiB')
  })

  it('includes the parent article and section context in clause headings', () => {
    const base = makeResult()
    const clause = { ...base.old_document.nodes[0], title: null, parent_id: 'parent', section_context: 'Chương II' }
    const parent = { ...clause, node_id: 'parent', node_type: 'ARTICLE' as const, number_label: 'Điều 7', parent_id: null }
    const html = buildHtmlReport({ ...base, old_document: { ...base.old_document, nodes: [parent, clause] } })
    expect(html).toContain('<h2>Chương II · Điều 7, khoản 1</h2>')
  })

  it('leaves shared sentence punctuation outside replacement highlights', () => {
    const base = makeResult()
    const oldNode = { ...base.old_document.nodes[0], own_text: 'buổi sáng.' }
    const newNode = { ...base.new_document.nodes[0], own_text: 'buổi chiều.' }
    const html = buildHtmlReport({
      ...base,
      old_document: { ...base.old_document, nodes: [oldNode] },
      new_document: { ...base.new_document, nodes: [newNode] },
      alignments: [{
        ...base.alignments[0],
        word_changes: [{ type: 'replace', old_span: { start: 5, end: 10 }, new_span: { start: 5, end: 11 } }],
      }],
    })
    expect(html).toContain('<mark class="diff-mark modified">sáng</mark>.')
    expect(html).toContain('<mark class="diff-mark modified">chiều</mark>.')
  })

  it('selects rows by priority under the cap and renders them in document order', () => {
    const base = makeResult()
    const priorities = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'HIGH', 'UNASSESSED'] as const
    const nodes = priorities.map((_, index) => ({
      ...base.old_document.nodes[0],
      node_id: `row-${index}`,
      title: `Heading ${index}`,
      own_text: index === 2 || index === 3 ? 'Nội dung ngắn.' : 'x'.repeat(MAX_B3_HTML_BYTES / 2),
    }))
    const alignments = nodes.map((node, index) => ({
      ...base.alignments[0], old_node_id: node.node_id, new_node_id: node.node_id,
      word_changes: [], review_priority: priorities[index],
    }))
    const html = buildHtmlReport({
      ...base,
      old_document: { ...base.old_document, nodes },
      new_document: { ...base.new_document, nodes },
      alignments,
    })
    const report = new DOMParser().parseFromString(html, 'text/html')
    expect(Array.from(report.querySelectorAll('article h2'), (heading) => heading.textContent)).toEqual(['khoản 1 · Heading 2', 'khoản 1 · Heading 3'])
    expect(report.querySelector('.warnings')?.textContent).toContain('CRITICAL 0 · HIGH 1 · MEDIUM 1 · LOW 1 · UNASSESSED 1')
    expect(new TextEncoder().encode(html).length).toBeLessThanOrEqual(MAX_B3_HTML_BYTES)
  })

  it('keeps late critical rows and stable ties and counts every omitted row', () => {
    const base = makeResult()
    const cases = [
      {
        priorities: [...Array<'LOW'>(40).fill('LOW'), 'CRITICAL'] as const,
        textSizes: [...Array<number>(40).fill(150_000), 20],
        expected: [...Array.from({ length: 13 }, (_, index) => index), 40],
        expectedCounts: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 27, UNASSESSED: 0 },
      },
      {
        priorities: ['HIGH', 'HIGH', 'HIGH', 'HIGH'] as const,
        textSizes: [650_000, 650_000, 650_000, 650_000],
        expected: [0, 1, 2],
        expectedCounts: { CRITICAL: 0, HIGH: 1, MEDIUM: 0, LOW: 0, UNASSESSED: 0 },
      },
      {
        priorities: ['MEDIUM', 'HIGH', 'CRITICAL', 'LOW', 'UNASSESSED', 'MEDIUM'] as const,
        textSizes: [30, MAX_B3_HTML_BYTES / 2, 30, 30, 30, 30],
        expected: [2],
        expectedCounts: { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 1, UNASSESSED: 1 },
      },
    ]
    for (const { priorities, textSizes, expected, expectedCounts } of cases) {
      const nodes = priorities.map((_, index) => ({
        ...base.old_document.nodes[0],
        node_id: `row-${index}`,
        title: `Clause ${index}`,
        own_text: 'x'.repeat(textSizes[index]),
      }))
      const alignments = nodes.map((node, index) => ({
        ...base.alignments[0],
        old_node_id: node.node_id,
        new_node_id: node.node_id,
        review_priority: priorities[index],
        word_changes: [],
      }))
      const html = buildHtmlReport({
        ...base,
        old_document: { ...base.old_document, nodes },
        new_document: { ...base.new_document, nodes },
        alignments,
      })
      const report = new DOMParser().parseFromString(html, 'text/html')
      const rendered = Array.from(report.querySelectorAll('article h2'), heading => heading.textContent)
      expect(rendered).toEqual(expected.map(index => `khoản 1 · Clause ${index}`))
      expect(rendered).toHaveLength(priorities.length - Object.values(expectedCounts).reduce((a, b) => a + b, 0))
      const noticeCounts = Object.entries(expectedCounts).map(([priority, count]) => `${priority} ${count}`).join(' · ')
      expect(report.querySelector('.warnings')?.textContent).toContain(noticeCounts)
      expect(new TextEncoder().encode(html).length).toBeLessThanOrEqual(MAX_B3_HTML_BYTES)
    }
  })

  it('defers URL.revokeObjectURL instead of revoking synchronously during download', () => {
    vi.useFakeTimers()
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const createSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test-url')
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      downloadHtmlReport(makeResult())
      expect(clickSpy).toHaveBeenCalledTimes(1)
      expect(revokeSpy).not.toHaveBeenCalled()
      vi.advanceTimersByTime(60_000)
      expect(revokeSpy).toHaveBeenCalledWith('blob:test-url')
    } finally {
      confirmSpy.mockRestore()
      createSpy.mockRestore()
      revokeSpy.mockRestore()
      clickSpy.mockRestore()
      vi.useRealTimers()
    }
  })
})

describe('scoped OCR HTML', () => {
  it('matches the UTF-8 bytes generated at P8b for a non-OCR report', () => {
    const html = buildHtmlReport(makeResult(), '2026-12-14T00:00:00Z')
    expect(createHash('sha256').update(html, 'utf8').digest('hex')).toBe('1fa1955ae061596a23591c0d2fd6fe573aca36d786c2a12e30f4926550fb8558')
  })

  it('includes both physical scopes, retained failures, scoped critical evidence and escaped audit', () => {
    const result = scanEvidenceFixture()
    const page = result.scan_ocr.old.pages[0]
    page.edits[0].before = '<img src="https://illegal.test/x" onerror="x">'
    page.tables = [{ table_id: 'hidden-id', assessment: 'UNASSESSED', row_count: null, column_count: null,
      node_id: null, table_index: null, transcript_spans: [], warning_codes: ['TABLE_REQUIRES_MANUAL_REVIEW'] }]
    const html = buildHtmlReport(result)
    const parsed = new DOMParser().parseFromString(html, 'text/html')
    expect(parsed.querySelector('meta[http-equiv="Content-Security-Policy"]')?.getAttribute('content'))
      .toBe("default-src 'none'; style-src 'unsafe-inline'")
    expect(parsed.querySelector('script, img, link, iframe, object, embed')).toBeNull()
    expect(parsed.body.textContent).toContain('OCR thử nghiệm (Experimental)')
    expect(parsed.body.textContent).toContain('Đã chọn trang 3–6')
    expect(parsed.body.textContent).toContain('So sánh trang 4–5')
    expect(parsed.body.textContent).toContain('Đã loại trừ trang 5')
    expect(parsed.body.textContent).toContain('Lần thử không thành công')
    expect(parsed.body.textContent).toContain('Vùng bảng chưa đối chiếu')
    expect(html).toContain('&lt;img src=&quot;https://illegal.test/x&quot; onerror=&quot;x&quot;&gt;')
    expect(html).not.toContain('hidden-id')
    expect(parsed.querySelector('article')?.textContent).toMatch(/Bản cũ.*Trang 4.*Số liệu/u)
    expect(parsed.querySelector('article')?.textContent).toContain('Đã chỉnh sửa thủ công')
    expect(parsed.querySelector('article')?.textContent).toContain('Trích xuất trực tiếp')
  })

  it('keeps scoped warnings in priority order and omits off-scope page metadata', () => {
    const result = scanEvidenceFixture()
    result.old_document.page_warnings = [{ page_number: 3, warnings: ['OUTSIDE_SCOPE'] }]
    const html = buildHtmlReport(result)
    const warnings = new DOMParser().parseFromString(html, 'text/html').querySelector('section.warnings')!.textContent!
    expect(warnings).not.toContain('OUTSIDE_SCOPE')
    expect(warnings.indexOf('Lần thử không thành công')).toBeLessThan(warnings.indexOf('Có văn bản đã chỉnh sửa thủ công'))
  })

  it('retains scope and warnings when audit excerpts exceed the cap or were omitted by the server', () => {
    const result = scanEvidenceFixture()
    result.scan_ocr.new.edits_truncated = true
    result.scan_ocr.old.pages[0].edits.push({
      ...result.scan_ocr.old.pages[0].edits[0], before: '<'.repeat(MAX_B3_HTML_BYTES / 2),
    })
    const html = buildHtmlReport(result)
    expect(new TextEncoder().encode(html).length).toBeLessThanOrEqual(MAX_B3_HTML_BYTES)
    expect(html).toContain('So sánh trang 4–5')
    expect(html).toContain('Lần thử không thành công')
    expect(html).toContain('Đoạn hiệu đính đã bị lược bớt trong dữ liệu so sánh')
    expect(html).toMatch(/1 đoạn hiệu đính.*giới hạn 4 MiB/u)
    expect(html).toContain('😀 1O')
    expect(html.indexOf('Cảnh báo tài liệu và trang')).toBeLessThan(html.indexOf('OCR gốc → Đã sửa'))
  })
})

it('renders table-specific OCR provenance on both sides of a moved scan table', () => {
  const result = scanEvidenceFixture()
  const original = result.old_document.nodes[0]
  original.table_grids = [{ delimiter: 'TAB', span: { start: 0, end: 4 }, rows: [], col_count: 2 }]
  const destination = { ...result.new_document.nodes[0], node_id: 'table-destination' }
  result.new_document.nodes.push(destination)
  for (const [side, node] of [['old', original], ['new', destination]] as const) {
    result.scan_ocr[side].pages[0].tables = [{
      table_id: 'table-1', assessment: side === 'old' ? 'STRUCTURED' : 'UNASSESSED', row_count: null, column_count: null,
      warning_codes: ['OCR_TABLE_PAGE_BOUNDARY'], transcript_spans: [], node_id: node.node_id, table_index: 0,
    }]
  }
  result.alignments[0].table_diffs = [{
    table_index: 0, new_node_id: destination.node_id, new_table_index: 0, table_status: 'INCOMPLETE_BUDGET',
    has_header: false, key_columns: [], columns: [], rows: [], warnings: [], needs_review: true, review_priority: 'LOW',
  }]
  const report = new DOMParser().parseFromString(buildHtmlReport(result), 'text/html')
  const table = report.querySelector('.table-diff')!
  expect(table.querySelectorAll('.table-provenance')).toHaveLength(2)
  expect(table.textContent).toContain('Bản cũ · Trang 4 · Đã chỉnh sửa thủ công')
  expect(table.textContent).toContain('Bản mới · Trang 2 · Tham chiếu theo trang')
})

it('reports source and critical OCR evidence together on the delta', () => {
  const result = scanEvidenceFixture()
  const row = result.alignments[0]
  row.entity_deltas = [{
    old_entity: row.old_entities[0], new_entity: null, signal_type: 'MODALITY_SIGNAL_CHANGE',
    is_value_changed: true, pairing_status: 'DELETED', summary: '',
  }]
  const report = new DOMParser().parseFromString(buildHtmlReport(result), 'text/html')
  const bullet = [...report.querySelectorAll('article li')].find((li) => li.textContent?.includes('Bản cũ · Trang 4 · Phủ định'))
  expect(bullet?.textContent).toContain('OCR thử nghiệm')
})

it('includes an unchanged row with only page-level OCR fallback', () => {
  const result = scanEvidenceFixture()
  const page = result.scan_ocr.old.pages[0]
  page.warning_codes = []
  page.failed_attempt_warning_codes = []
  page.critical_spans = []
  result.old_document.nodes[0].source_segments[0].raw_exact = false
  const report = new DOMParser().parseFromString(buildHtmlReport(result), 'text/html')
  expect(report.querySelector('article')?.textContent).toContain('Bản cũ · Trang 4 · Tham chiếu theo trang')
})

it('keeps scoped output under the byte cap even with oversized report version fields', () => {
  const result = scanEvidenceFixture()
  result.entity_rules_version = '<'.repeat(MAX_B3_HTML_BYTES)
  const html = buildHtmlReport(result)
  expect(new TextEncoder().encode(html).length).toBeLessThanOrEqual(MAX_B3_HTML_BYTES)
  expect(html).toContain('Phạm vi so sánh OCR')
})
