/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { FullDocumentView } from './components/FullDocumentView'
import { ResultSummary } from './components/ResultSummary'
import { FULL_DOCUMENT_FALLBACK } from './fullDocument'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, StructuredResult, TableDiffResult } from './types'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function cpLen(text: string): number {
  return [...text].length
}

function makeDocNode(
  id: string,
  ownText: string,
  page = 1,
  overrides: Partial<CompactNode> = {},
): CompactNode {
  const len = cpLen(ownText)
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
      page,
      own_start: 0,
      own_end: len,
      clean_start: 0,
      clean_end: len,
      raw_start: 0,
      raw_end: len,
      raw_exact: true,
    }],
    ...overrides,
  }
}

function makeDocAlignment(overrides: Partial<AlignmentRow> = {}): AlignmentRow {
  return {
    old_node_id: 'n1',
    new_node_id: 'n1',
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

function makePipeGridNode(id: string, lines: string[], before = '', after = '', overrides: Partial<CompactNode> = {}) {
  let start = cpLen(before)
  const rows = lines.map((line, row_index) => {
    const span = { start, end: start + cpLen(line) }
    const split = start + line.indexOf('|')
    start = span.end + 1
    return {
      row_index,
      span,
      cells: [
        { col_index: 0, span: { start: span.start, end: split } },
        { col_index: 1, span: { start: split + 1, end: span.end } },
      ],
    }
  })
  return makeDocNode(id, before + lines.join('\n') + after, 1, {
    table_grids: [{ delimiter: 'PIPE', col_count: 2, span: { start: cpLen(before), end: start - 1 }, rows }],
    ...overrides,
  })
}

function makeSimpleTableDiff(oldNode: CompactNode, newNode: CompactNode): TableDiffResult {
  const oldRows = oldNode.table_grids![0].rows
  const newRows = newNode.table_grids![0].rows
  return {
    table_index: 0,
    table_status: 'COMPLETE',
    has_header: true,
    key_columns: [0],
    columns: [
      { old_col: 0, new_col: 0, old_header: 'Mã', new_header: 'Mã', status: 'MATCHED' },
      { old_col: 1, new_col: 1, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' },
    ],
    rows: newRows.slice(1).map((next, index) => {
      const previous = oldRows[index + 1]
      const oldVal = previous ? oldNode.own_text.slice(previous.cells[1].span.start, previous.cells[1].span.end) : null
      const newVal = newNode.own_text.slice(next.cells[1].span.start, next.cells[1].span.end)
      const modified = previous && oldVal !== newVal
      return {
        row_key: newNode.own_text.slice(next.cells[0].span.start, next.cells[0].span.end),
        old_row_index: previous?.row_index ?? null,
        new_row_index: next.row_index,
        old_row_span: previous?.span ?? null,
        new_row_span: next.span,
        status: !previous ? 'ADDED' : modified ? 'MODIFIED' : 'UNCHANGED',
        review_priority: 'LOW',
        warnings: [],
        needs_review: false,
        cell_diffs: modified
          ? [{
              col_index_old: 1,
              col_index_new: 1,
              column_header: 'Giá',
              old_span: previous!.cells[1].span,
              new_span: next.cells[1].span,
              word_changes: [],
              entity_deltas: [],
              review_priority: 'LOW',
              warnings: [],
              needs_review: false,
            }]
          : [],
      }
    }),
    review_priority: 'LOW',
    warnings: [],
    needs_review: false,
  }
}

async function submitAndOpen(payload: StructuredResult) {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation(async () => new Response(JSON.stringify(payload), { status: 200 })),
  )
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  const user = userEvent.setup()
  const rendered = render(<App />)
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Bản cũ')
  await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Bản mới')
  await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  return { user, ...rendered }
}

/**
 * Checks whether any CSS declaration block in src/index.css matching `element`
 * visually clips text via ellipsis, line-clamp, or single-line nowrap+overflow:hidden.
 */
function findCssClippingRulesForElement(element: Element, cssText: string): string[] {
  const cleanCss = cssText.replace(/\/\*[\s\S]*?\*\//g, '')
  const hits: string[] = []
  const ruleRegex = /([^{}@]+)\{([^{}]+)\}/g
  for (const match of cleanCss.matchAll(ruleRegex)) {
    const selectorGroup = match[1].trim()
    const body = match[2]
    const hasEllipsis = /text-overflow\s*:\s*ellipsis/i.test(body)
    const hasLineClamp = /(?:-webkit-)?line-clamp\s*:\s*(?!none\b)\S+/i.test(body)
    const hasNowrapClip = /white-space\s*:\s*nowrap/i.test(body) && /overflow(?:-x)?\s*:\s*(?:hidden|clip)/i.test(body)
    if (!hasEllipsis && !hasLineClamp && !hasNowrapClip) continue

    for (const rawSel of selectorGroup.split(',')) {
      const sel = rawSel.trim().replace(/::?[a-z-]+(?:\([^)]*\))?/gi, '').trim()
      if (!sel) continue
      try {
        if (element.matches(sel) && !element.classList.contains('sr-only')) {
          hits.push(`${rawSel.trim()} { ${body.trim()} }`)
        }
      } catch {
        // Ignore non-standard selector fragments
      }
    }
  }
  return hits
}

describe('GITDIFF-F1 root-cause regressions (items 1-10)', () => {
  it('GITDIFF-F1 #1: never clips a move-source clause with ellipsis/nowrap/line-clamp without an expand control, keeping old-only wording visible', () => {
    const cssText = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')
    const movedPart = 'Bên B bảo hành thiết bị 24 tháng kể từ ngày nghiệm thu.'
    const oldOnlyTail = ' Trường hợp chậm khắc phục quá 48 giờ, Bên B chịu phạt 5% giá trị hợp đồng mỗi tuần và bồi thường toàn bộ thiệt hại thực tế tại công trường.'
    const oldNodes = [
      makeDocNode('a1', 'Điều 1. Nghĩa vụ bảo hành', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('c-src', `1. ${movedPart}${oldOnlyTail}`, 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('a2', 'Điều 2. Điều khoản chung', 2, { node_type: 'ARTICLE', number_label: 'Điều 2' }),
    ]
    const newNodes = [
      makeDocNode('a1', 'Điều 1. Nghĩa vụ bảo hành', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('a2', 'Điều 2. Điều khoản chung', 2, { node_type: 'ARTICLE', number_label: 'Điều 2' }),
      makeDocNode('c-dest', `1. ${movedPart}`, 2, { parent_id: 'a2', number_label: '1' }),
    ]
    const link = { from_node_id: 'c-src', to_node_id: 'c-dest', similarity: 0.58 }
    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: oldNodes },
      new_document: { ...base.new_document, nodes: newNodes },
      alignments: [
        makeDocAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE' }),
        makeDocAlignment({
          old_node_id: 'c-src',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [link],
        }),
        makeDocAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE' }),
        makeDocAlignment({
          old_node_id: null,
          new_node_id: 'c-dest',
          category: 'ADDED',
          change_types: ['ADDED'],
          moved_text: [link],
        }),
      ],
    })

    const { container } = render(
      <FullDocumentView
        result={payload}
        selected={1}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )

    const sourceClause = container.querySelector('#full-clause-1') as HTMLElement
    expect(sourceClause).not.toBeNull()
    expect(sourceClause.textContent).toContain('bồi thường toàn bộ thiệt hại thực tế tại công trường.')
    expect(within(sourceClause).getByRole('button', { name: 'chuyển đến Điều 2, khoản 1' })).toBeInTheDocument()

    const hasExpandControl = sourceClause.querySelector('button[aria-expanded]') !== null
    if (!hasExpandControl) {
      const inspected = [sourceClause, ...Array.from(sourceClause.querySelectorAll('*'))]
      const clippingRules = inspected.flatMap((el) => findCssClippingRulesForElement(el, cssText))
      expect(clippingRules).toEqual([])
    }
  })

  it('GITDIFF-F1 #2: displays alignment review reasons and warnings (including UNEXPLAINED_NUMBER_CHANGE and non-review warnings) in Toàn văn', async () => {
    const oldNodes = [
      makeDocNode('c1', '1. Mức phạt vi phạm là 5% giá trị.', 1, { number_label: '1' }),
      makeDocNode('c2', '2. Thời hạn thông báo trước 15 ngày.', 1, { number_label: '2' }),
      makeDocNode('c3', '3. Phụ lục kỹ thuật dài được đối chiếu theo khối.', 1, { number_label: '3' }),
    ]
    const newNodes = [
      makeDocNode('c1', '1. Mức phạt vi phạm là 12% giá trị.', 1, { number_label: '1' }),
      makeDocNode('c2', '2. Thời hạn thông báo trước 15 ngày.', 1, { number_label: '2' }),
      makeDocNode('c3', '3. Phụ lục kỹ thuật dài đã cập nhật theo khối.', 1, { number_label: '3' }),
    ]
    const base = makeResult()
    const payload = makeResult({
      warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
      needs_review: true,
      old_document: { ...base.old_document, nodes: oldNodes, warnings: [], page_warnings: [] },
      new_document: { ...base.new_document, nodes: newNodes, warnings: [], page_warnings: [] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'c1',
          new_node_id: 'c1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 23, end: 25 }, new_span: { start: 23, end: 26 } }],
          needs_review: true,
          review_priority: 'HIGH',
          warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
          review_reasons: ['UNEXPLAINED_NUMBER_CHANGE'],
        }),
        makeDocAlignment({
          old_node_id: 'c2',
          new_node_id: 'c2',
          category: 'UNCHANGED',
          needs_review: true,
          review_priority: 'MEDIUM',
          warnings: [],
          review_reasons: ['AMBIGUOUS_CLAUSE_ALIGNMENT'],
        }),
        makeDocAlignment({
          old_node_id: 'c3',
          new_node_id: 'c3',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 24, end: 35 }, new_span: { start: 24, end: 35 } }],
          needs_review: false,
          review_priority: 'LOW',
          warnings: ['DIFF_SEGMENT_APPROXIMATED'],
          review_reasons: [],
        }),
      ],
    })

    const { container } = await submitAndOpen(payload)
    expect(screen.getByRole('button', { name: 'Toàn văn' })).toHaveAttribute('aria-pressed', 'true')

    const clause0 = container.querySelector('#full-clause-0') as HTMLElement
    const clause1 = container.querySelector('#full-clause-1') as HTMLElement
    const clause2 = container.querySelector('#full-clause-2') as HTMLElement
    expect(within(clause0).getByText('Số liệu thay đổi chưa được giải thích')).toBeInTheDocument()
    expect(within(clause1).getByText('Căn chỉnh điều khoản cần kiểm tra')).toBeInTheDocument()
    expect(within(clause2).getByText('Đoạn so sánh quá lớn đã được gom khối xấp xỉ')).toBeInTheDocument()
  })

  it('GITDIFF-F1 #3: marks ONLY proven moved text as moved and keeps unrelated insertions as added when a clause has an incoming move link', () => {
    const oldNodes = [
      makeDocNode('src-1', '1. Bảo hành.', 1, { number_label: '1' }),
      makeDocNode('dst-1', '2. Thanh toán đúng hạn.', 1, { number_label: '2' }),
    ]
    const newDestText = '2. Thanh toán đúng hạn. Bảo hành. Tiền mới.'
    const newAddedMixedText = '3. Bảo hành. Phí vận chuyển mới.'
    const newNodes = [
      makeDocNode('dst-1', newDestText, 1, { number_label: '2' }),
      makeDocNode('dst-2', newAddedMixedText, 1, { number_label: '3' }),
    ]
    const link1 = { from_node_id: 'src-1', to_node_id: 'dst-1', similarity: 0.85, from_start: 3, from_end: 12, to_start: 24, to_end: 33 }
    const link2 = { from_node_id: 'src-1', to_node_id: 'dst-2', similarity: 0.72, from_start: 3, from_end: 12, to_start: 3, to_end: 12 }
    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: oldNodes },
      new_document: { ...base.new_document, nodes: newNodes },
      alignments: [
        makeDocAlignment({
          old_node_id: 'src-1',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [link1, link2],
        }),
        makeDocAlignment({
          old_node_id: 'dst-1',
          new_node_id: 'dst-1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [
            { type: 'insert', old_span: null, new_span: { start: 23, end: 33 }, old_anchor: 23 },
            { type: 'insert', old_span: null, new_span: { start: 33, end: 43 }, old_anchor: 23 },
          ],
          moved_text: [link1],
        }),
        makeDocAlignment({
          old_node_id: null,
          new_node_id: 'dst-2',
          category: 'ADDED',
          change_types: ['ADDED'],
          moved_text: [link2],
        }),
      ],
    })

    const { container } = render(
      <FullDocumentView
        result={payload}
        selected={1}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )

    const modDest = container.querySelector('#full-clause-1') as HTMLElement
    const movedEls1 = Array.from(modDest.querySelectorAll('[data-diff="moved"]'))
    const addedEls1 = Array.from(modDest.querySelectorAll('[data-diff="added"]'))
    expect(movedEls1.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(movedEls1.some((el) => el.textContent?.includes('Tiền mới.'))).toBe(false)
    expect(addedEls1.some((el) => el.textContent?.includes('Tiền mới.'))).toBe(true)

    const addedDest = container.querySelector('#full-clause-2') as HTMLElement
    const movedEls2 = Array.from(addedDest.querySelectorAll('[data-diff="moved"]'))
    const addedEls2 = Array.from(addedDest.querySelectorAll('[data-diff="added"]'))
    expect(movedEls2.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(movedEls2.some((el) => el.textContent?.includes('Phí vận chuyển mới.'))).toBe(false)
    expect(addedEls2.some((el) => el.textContent?.includes('Phí vận chuyển mới.'))).toBe(true)
    cleanup()

    // Also verify when a single combined insert WordChange covers both the moved sentence and the new sentence
    const combinedPayload = makeResult({
      ...payload,
      alignments: [
        payload.alignments[0],
        makeDocAlignment({
          old_node_id: 'dst-1',
          new_node_id: 'dst-1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 23, end: 43 }, old_anchor: 23 }],
          moved_text: [link1],
        }),
      ],
    })
    const { container: combinedContainer } = render(
      <FullDocumentView
        result={combinedPayload}
        selected={1}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )
    const combinedDest = combinedContainer.querySelector('#full-clause-1') as HTMLElement
    expect(
      Array.from(combinedDest.querySelectorAll('[data-diff="moved"]')).some((el) => el.textContent?.includes('Bảo hành.')),
    ).toBe(true)
    expect(
      Array.from(combinedDest.querySelectorAll('[data-diff="moved"]')).some((el) => el.textContent?.includes('Tiền mới.')),
    ).toBe(false)
    expect(
      Array.from(combinedDest.querySelectorAll('[data-diff="added"]')).some((el) => el.textContent?.includes('Tiền mới.')),
    ).toBe(true)
  })

  it('GITDIFF-F1 #4: provides per-item accessible text markers for deleted, added, and moved inline items plus a visible non-colour symbol on inline moves', () => {
    const oldText = 'Câu giữ đầu. Từ cũ bị bỏ. Giá 100 đồng.'
    const newText = 'Câu giữ đầu. Giá 250 đồng. Cụm thêm mới. Bảo hành 12 tháng.'
    // Move source provides "Bảo hành 12 tháng."
    const srcNode = makeDocNode('m-src', '9. Bảo hành 12 tháng.', 1, { number_label: '9' })
    const oldNode = makeDocNode('c-main', oldText, 1, { number_label: '1' })
    const newNode = makeDocNode('c-main', newText, 1, { number_label: '1' })
    const moveLink = { from_node_id: 'm-src', to_node_id: 'c-main', similarity: 0.9, from_start: 3, from_end: 21, to_start: 41, to_end: 59 }

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [srcNode, oldNode] },
      new_document: { ...base.new_document, nodes: [newNode] },
      relations: [{
        relation_id: 'rel-pmove',
        relation_type: 'PARAGRAPH_MOVE',
        members: [{ side: 'new', node_id: 'c-main', role: 'PARAGRAPH_UNIT', span: { start: 0, end: 12 } }],
        evidence: [],
        confidence: 0.95,
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
      alignments: [
        makeDocAlignment({
          old_node_id: 'm-src',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [moveLink],
        }),
        makeDocAlignment({
          old_node_id: 'c-main',
          new_node_id: 'c-main',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-pmove'],
          moved_text: [moveLink],
          word_changes: [
            { type: 'delete', old_span: { start: 13, end: 26 }, new_span: null, new_anchor: 13 },
            { type: 'replace', old_span: { start: 30, end: 33 }, new_span: { start: 17, end: 20 } },
            { type: 'insert', old_span: null, new_span: { start: 26, end: 40 }, old_anchor: 39 },
            { type: 'insert', old_span: null, new_span: { start: 40, end: 59 }, old_anchor: 39 },
          ],
        }),
      ],
    })

    const { container } = render(
      <FullDocumentView
        result={payload}
        selected={1}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )

    const clause = container.querySelector('#full-clause-1') as HTMLElement

    // 1. Standalone deleted item + replace deleted part each carry visually-hidden "đã xóa:" marker
    const deletedItems = Array.from(clause.querySelectorAll('[data-diff="deleted"]'))
    expect(deletedItems.length).toBeGreaterThanOrEqual(2)
    for (const item of deletedItems) {
      expect(item.querySelector('.sr-only')?.textContent).toMatch(/đã xóa/i)
    }

    // 2. Standalone added item + replace added part each carry visually-hidden "thêm:" marker
    const addedItems = Array.from(clause.querySelectorAll('[data-diff="added"]'))
    expect(addedItems.length).toBeGreaterThanOrEqual(2)
    for (const item of addedItems) {
      expect(item.querySelector('.sr-only')?.textContent).toMatch(/thêm/i)
    }

    // 3. Both inline <mark> move and inline moved insertion carry visually-hidden "di chuyển:" marker AND a visible non-colour symbol
    const movedItems = Array.from(clause.querySelectorAll('[data-diff="moved"]'))
    expect(movedItems).toHaveLength(2)
    for (const movedEl of movedItems) {
      expect(movedEl.querySelector('.sr-only')?.textContent).toMatch(/di chuyển/i)
      const symbol = movedEl.querySelector('.doc-move-symbol')
      expect(symbol).not.toBeNull()
      expect(symbol).not.toHaveClass('sr-only')
      expect(symbol?.textContent?.trim().length).toBeGreaterThan(0)
    }
  })

  it('GITDIFF-F1 #5: moves keyboard focus to the first revealed paragraph when expanding "… N đoạn không đổi"', async () => {
    const user = userEvent.setup()
    const oldNodes: CompactNode[] = []
    const newNodes: CompactNode[] = []
    const alignments: AlignmentRow[] = []
    for (let i = 0; i < 8; i += 1) {
      const id = `p-${i}`
      const oldTxt = `Đoạn số ${i} giữ nguyên.`
      const newTxt = i === 6 ? `Đoạn số ${i} đã chỉnh.` : oldTxt
      oldNodes.push(makeDocNode(id, oldTxt, 1, { number_label: String(i + 1) }))
      newNodes.push(makeDocNode(id, newTxt, 1, { number_label: String(i + 1) }))
      const off = cpLen(`Đoạn số ${i} `)
      alignments.push(makeDocAlignment({
        old_node_id: id,
        new_node_id: id,
        category: i === 6 ? 'MODIFIED' : 'UNCHANGED',
        change_types: i === 6 ? ['CONTENT_MODIFIED'] : [],
        word_changes: i === 6
          ? [{ type: 'replace', old_span: { start: off, end: cpLen(oldTxt) }, new_span: { start: off, end: cpLen(newTxt) } }]
          : [],
      }))
    }
    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: oldNodes },
      new_document: { ...base.new_document, nodes: newNodes },
      alignments,
    })

    const { container } = render(
      <FullDocumentView
        result={payload}
        selected={6}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )

    const expandBtn = screen.getByRole('button', { name: '… 4 đoạn không đổi' })
    expandBtn.focus()
    expect(expandBtn).toHaveFocus()

    await user.keyboard('{Enter}')
    expect(document.activeElement).not.toBe(document.body)
    expect(container.querySelector('#full-clause-0')).toHaveFocus()
  })

  it('GITDIFF-F1 #6: preserves each source table in its own version when prose diff is unavailable', () => {
    const oldNode = makePipeGridNode('n1', ['Mã|Giá', 'A|100'], 'Lời dẫn cũ.\n', '\nGhi chú cũ.')
    const newNode = makePipeGridNode('n1', ['Mã|Giá', 'A|150'], 'Lời dẫn mới.\n', '\nGhi chú mới.')
    const tableDiff = makeSimpleTableDiff(oldNode, newNode)
    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [oldNode] },
      new_document: { ...base.new_document, nodes: [newNode] },
      alignments: [makeDocAlignment({
        old_node_id: 'n1',
        new_node_id: 'n1',
        category: 'MODIFIED',
        change_types: ['CONTENT_MODIFIED'],
        word_changes: [], // Missing prose spans -> forces textDiff unavailable while tableSlot is valid!
        table_diffs: [tableDiff],
      })],
    })

    const { container } = render(
      <FullDocumentView
        result={payload}
        selected={0}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )

    expect(screen.getByText(FULL_DOCUMENT_FALLBACK)).toBeInTheDocument()
    const oldFallbackCol = container.querySelector('.full-fallback-side[data-side="old"]') as HTMLElement
    const newFallbackCol = container.querySelector('.full-fallback-side[data-side="new"]') as HTMLElement
    expect(oldFallbackCol).not.toBeNull()
    expect(newFallbackCol).not.toBeNull()

    // Each fallback column includes its own complete prose and table.
    expect(oldFallbackCol.textContent).toContain('Lời dẫn cũ.')
    const oldTable = within(oldFallbackCol).getByRole('table')
    expect(oldTable.textContent).toContain('Mã|Giá')
    expect(oldTable.textContent).toContain('A|100')
    expect(oldTable.textContent).not.toContain('150')
    expect(oldTable.querySelector('del, ins')).toBeNull()
    expect(oldFallbackCol.textContent).toContain('Ghi chú cũ.')

    expect(newFallbackCol.textContent).toContain('Lời dẫn mới.')
    const newTable = within(newFallbackCol).getByRole('table')
    expect(newTable.textContent).toContain('A|150')
    expect(newTable.textContent).not.toContain('100')
    expect(newTable.querySelector('del, ins')).toBeNull()
    expect(newFallbackCol.textContent).toContain('Ghi chú mới.')
  })

  it('GITDIFF-F1 #7: normalizes negative unaligned selection when switching from Toàn văn to Song song or Gộp', async () => {
    const oldAligned1 = makeDocNode('a1', '1. Khoản đối chiếu cũ.', 1, { number_label: '1' })
    const oldAligned2 = makeDocNode('a2', '2. Khoản giữ nguyên.', 1, { number_label: '2' })
    const oldOrphan = makeDocNode('orphan-1', '3. Khoản chưa ghép.', 1, { number_label: '3' })
    const newAligned1 = makeDocNode('a1', '1. Khoản đối chiếu mới.', 1, { number_label: '1' })
    const newAligned2 = makeDocNode('a2', '2. Khoản giữ nguyên.', 1, { number_label: '2' })
    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [oldAligned1, oldAligned2, oldOrphan] },
      new_document: { ...base.new_document, nodes: [newAligned1, newAligned2] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'a1',
          new_node_id: 'a1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 19, end: 21 }, new_span: { start: 19, end: 22 } }],
        }),
        makeDocAlignment({
          old_node_id: 'a2',
          new_node_id: 'a2',
          category: 'UNCHANGED',
        }),
      ],
    })

    const { user } = await submitAndOpen(payload)
    const orphanTreeItem = screen.getByRole('treeitem', { name: /Chưa có đối chiếu/ })
    await user.click(within(orphanTreeItem).getByRole('button'))
    expect(orphanTreeItem).toHaveAttribute('aria-selected', 'true')

    // Switch to Song song -> tree and minimap must synchronize selection with the displayed first alignment (index 0)
    await user.click(screen.getByRole('button', { name: 'Song song' }))
    const treeItems = screen.getAllByRole('treeitem')
    expect(treeItems).toHaveLength(2)
    expect(treeItems[0]).toHaveAttribute('aria-selected', 'true')
    expect(treeItems[1]).toHaveAttribute('aria-selected', 'false')
    const minimap = screen.getByRole('group', { name: 'Bản đồ vị trí thay đổi' })
    const ticks = within(minimap).getAllByRole('button')
    expect(ticks[0]).toHaveClass('tick-selected')
    expect(ticks[0]).toHaveAttribute('tabindex', '0')

    // Return to Toàn văn, re-select the unaligned node, and switch to Gộp -> also normalizes to index 0
    await user.click(screen.getByRole('button', { name: 'Toàn văn' }))
    const orphanAgain = screen.getByRole('treeitem', { name: /Chưa có đối chiếu/ })
    await user.click(within(orphanAgain).getByRole('button'))
    expect(orphanAgain).toHaveAttribute('aria-selected', 'true')

    await user.click(screen.getByRole('button', { name: 'Gộp' }))
    const inlineTreeItems = screen.getAllByRole('treeitem')
    expect(inlineTreeItems).toHaveLength(2)
    expect(inlineTreeItems[0]).toHaveAttribute('aria-selected', 'true')
  })

  it('GITDIFF-F1 #8: uses hierarchical heading levels for TableCard (h3 inside h2 article/inline pane, h4 inside h3 clause, h2 standalone)', async () => {
    const artOld = makePipeGridNode('art-1', ['Mã|Giá', 'A|100'], 'Điều 1. Biểu phí\n', '', {
      node_type: 'ARTICLE',
      number_label: 'Điều 1',
      title: 'Biểu phí',
    })
    const artNew = makePipeGridNode('art-1', ['Mã|Giá', 'A|120'], 'Điều 1. Biểu phí\n', '', {
      node_type: 'ARTICLE',
      number_label: 'Điều 1',
      title: 'Biểu phí',
    })
    const clOld = makePipeGridNode('cl-1', ['Mã|Giá', 'B|200'], '1. Phụ phí:\n', '', {
      node_type: 'CLAUSE',
      parent_id: 'art-1',
      number_label: '1',
    })
    const clNew = makePipeGridNode('cl-1', ['Mã|Giá', 'B|250'], '1. Phụ phí:\n', '', {
      node_type: 'CLAUSE',
      parent_id: 'art-1',
      number_label: '1',
    })

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [artOld, clOld] },
      new_document: { ...base.new_document, nodes: [artNew, clNew] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'art-1',
          new_node_id: 'art-1',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          table_diffs: [makeSimpleTableDiff(artOld, artNew)],
        }),
        makeDocAlignment({
          old_node_id: 'cl-1',
          new_node_id: 'cl-1',
          node_type: 'CLAUSE',
          category: 'MODIFIED',
          table_diffs: [makeSimpleTableDiff(clOld, clNew)],
        }),
      ],
    })

    const { user, container } = await submitAndOpen(payload)

    // In Toàn văn: article is h2 -> table card heading is h3; clause is h3 -> table card heading is h4
    const artClause = container.querySelector('#full-clause-0') as HTMLElement
    const subClause = container.querySelector('#full-clause-1') as HTMLElement
    expect(artClause.querySelector(':scope > h2')).not.toBeNull()
    expect(artClause.querySelector('.table-diff-heading h3')).not.toBeNull()
    expect(artClause.querySelector('.table-diff-heading h2')).toBeNull()

    expect(subClause.querySelector(':scope > h3')).not.toBeNull()
    expect(subClause.querySelector('.table-diff-heading h4')).not.toBeNull()
    expect(subClause.querySelector('.table-diff-heading h2')).toBeNull()

    // In Gộp: InlineDiffView pane is h2 -> table card heading is h3
    await user.click(screen.getByRole('button', { name: 'Gộp' }))
    const inlinePane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(inlinePane.querySelector(':scope > header h2')).not.toBeNull()
    expect(inlinePane.querySelector('.table-diff-heading h3')).not.toBeNull()
    expect(inlinePane.querySelector('.table-diff-heading h2')).toBeNull()

    // In Song song: top-level TableDiffView sits directly under page h1 -> table card heading is h2
    await user.click(screen.getByRole('button', { name: 'Song song' }))
    expect(container.querySelector('.table-diff-view .table-diff-heading h2')).not.toBeNull()
  })

  it('GITDIFF-F1 #9: keeps unaligned nodes counted in Cần xem lại and preserves review headline across Toàn văn, Song song, and Gộp', async () => {
    const oldAligned = makeDocNode('a1', '1. Nội dung giữ nguyên.', 1, { number_label: '1' })
    const oldOrphan = makeDocNode('o-unaligned', '2. Mục cũ sót đối chiếu.', 1, { number_label: '2' })
    const newOrphan = makeDocNode('n-unaligned', '3. Mục mới sót đối chiếu.', 1, { number_label: '3' })
    const base = makeResult()
    const payload = makeResult({
      needs_review: false,
      warnings: [],
      old_document: { ...base.old_document, needs_review: false, warnings: [], page_warnings: [], nodes: [oldAligned, oldOrphan] },
      new_document: { ...base.new_document, needs_review: false, warnings: [], page_warnings: [], nodes: [oldAligned, newOrphan] },
      alignments: [makeDocAlignment({
        old_node_id: 'a1',
        new_node_id: 'a1',
        category: 'UNCHANGED',
        needs_review: false,
        warnings: [],
        review_reasons: [],
      })],
    })

    const { user } = await submitAndOpen(payload)
    const summary = screen.getByLabelText('Tổng hợp trạng thái kết quả')
    expect(within(summary).getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(within(summary).getByRole('button', { name: /Cần xem lại\s*2/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Song song' }))
    expect(within(summary).getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(within(summary).getByRole('button', { name: /Cần xem lại\s*2/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Gộp' }))
    expect(within(summary).getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(within(summary).getByRole('button', { name: /Cần xem lại\s*2/ })).toBeInTheDocument()
  })

  it('GITDIFF-F1 #10: does not fold or suppress a bare top-level warning under a parameterized page-scoped warning', async () => {
    const user = userEvent.setup()
    const base = makeResult()
    const payload = makeResult({
      warnings: ['RECOVERY_BUDGET_EXCEEDED'],
      old_document: {
        ...base.old_document,
        warnings: [],
        page_warnings: [{ page_number: 2, warnings: ['RECOVERY_BUDGET_EXCEEDED:4'] }],
      },
      new_document: {
        ...base.new_document,
        warnings: [],
        page_warnings: [],
      },
      routing_metadata: null,
    })

    render(<ResultSummary result={payload} counts={{ changed: 1, semantic: 0, review: 1 }} />)
    await user.click(screen.getByRole('button', { name: /2 cảnh báo/ }))
    const warnPanel = screen.getByRole('status', { name: 'Danh sách cảnh báo' })
    expect(warnPanel).toHaveTextContent('Tổng hợp (Phục hồi quan hệ dừng sớm do giới hạn xử lý)')
    expect(warnPanel).toHaveTextContent('Phục hồi quan hệ dừng sớm do giới hạn xử lý (4) (Cũ trang 2)')

    const html = buildHtmlReport(payload)
    expect(html).toContain('Tổng hợp: Phục hồi quan hệ dừng sớm do giới hạn xử lý')
    expect(html).toContain('Phiên bản cũ · Trang 2: Phục hồi quan hệ dừng sớm do giới hạn xử lý (4)')
  })
})
