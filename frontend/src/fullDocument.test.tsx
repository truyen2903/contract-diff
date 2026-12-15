/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { useState } from 'react'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { AnalysisPanel } from './components/AnalysisPanel'
import { FullDocumentView } from './components/FullDocumentView'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { rowHasVisibleChange } from './evidence'
import { buildFullDocumentEntries, FULL_DOCUMENT_FALLBACK, groupFullDocumentStream } from './fullDocument'
import { buildInlineTextDiff } from './inlineDiff'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type {
  AlignmentRow,
  CompactNode,
  StructuredResult,
  TableDiffResult,
  TableGrid,
} from './types'

const cssSource = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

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

function extractClauseSideText(clauseEl: Element, side: 'old' | 'new'): string {
  const fallbackSide = clauseEl.querySelector(`.full-fallback-side[data-side="${side}"] .full-clause-text`)
  if (fallbackSide) {
    return fallbackSide.textContent ?? ''
  }
  if (clauseEl.querySelector('.full-fallback-versions')) {
    return ''
  }
  const textBox = clauseEl.querySelector(':scope > .full-clause-text')
  if (!textBox) return ''
  const clone = textBox.cloneNode(true) as HTMLElement
  const drop = side === 'old'
    ? 'ins, .inline-tag, .inline-arrow, .sr-only, .doc-move-symbol'
    : 'del, .inline-tag, .inline-arrow, .sr-only, .doc-move-symbol'
  for (const el of clone.querySelectorAll(drop)) {
    el.remove()
  }
  return clone.textContent ?? ''
}

function assertFullDocumentCompletenessAndOrder(result: StructuredResult) {
  const entries = buildFullDocumentEntries(result)
  const { container, unmount } = render(
    <FullDocumentView
      result={result}
      selected={0}
      onSelectClause={() => {}}
      onScrollActiveClause={() => {}}
      onJumpToRow={() => {}}
    />,
  )
  try {
    for (const btn of Array.from(container.querySelectorAll<HTMLButtonElement>('.doc-collapsed-btn'))) {
      fireEvent.click(btn)
    }
    const clauseEls = Array.from(container.querySelectorAll('article.full-clause'))
    expect(clauseEls).toHaveLength(entries.length)

    // 1. Every new_document node appears in exact new_document reading order with exact own_text
    const renderedNewTexts: { id: string; text: string }[] = []
    entries.forEach((entry, idx) => {
      if (entry.newNode) {
        renderedNewTexts.push({
          id: entry.newNode.node_id,
          text: extractClauseSideText(clauseEls[idx], 'new'),
        })
      } else {
        expect(extractClauseSideText(clauseEls[idx], 'new')).toBe('')
      }
    })
    expect(renderedNewTexts).toEqual(
      result.new_document.nodes.map((n) => ({ id: n.node_id, text: n.own_text })),
    )

    // 2. Every old_document node is present with exact own_text, and stationary + deleted nodes preserve old order
    const renderedOldById = new Map<string, string>()
    const nonMovedOldOrderIds: string[] = []
    entries.forEach((entry, idx) => {
      if (entry.oldNode) {
        const oldSideText = extractClauseSideText(clauseEls[idx], 'old')
        expect(oldSideText).toBe(entry.oldNode.own_text)
        renderedOldById.set(entry.oldNode.node_id, oldSideText)
        const isMoved =
          entry.row.category === 'MOVED'
          || entry.row.category === 'MOVED_AND_MODIFIED'
          || (entry.row.change_types ?? []).includes('MOVED')
        if (!isMoved) {
          nonMovedOldOrderIds.push(entry.oldNode.node_id)
        }
      } else {
        expect(extractClauseSideText(clauseEls[idx], 'old')).toBe('')
      }
    })
    for (const oldNode of result.old_document.nodes) {
      expect(renderedOldById.get(oldNode.node_id)).toBe(oldNode.own_text)
    }
    const movedOldIdSet = new Set(
      entries
        .filter((e) => e.oldNode && (e.row.category === 'MOVED' || e.row.category === 'MOVED_AND_MODIFIED' || (e.row.change_types ?? []).includes('MOVED')))
        .map((e) => e.oldNode!.node_id),
    )
    expect(nonMovedOldOrderIds).toEqual(
      result.old_document.nodes.filter((n) => !movedOldIdSet.has(n.node_id)).map((n) => n.node_id),
    )
  } finally {
    unmount()
  }
}

describe('Toàn văn (FullDocumentView) mode, document order, completeness, and scroll sync', () => {
  it('defaults text comparisons to "Song song" with only two tabs and disables Bản gốc', async () => {
    const payload = makeResult()
    const { user, container } = await submitAndOpen(payload)

    const modeGroup = screen.getByRole('group', { name: 'Chế độ hiển thị' })
    const buttons = within(modeGroup).getAllByRole('button')
    expect(buttons.map((b) => b.textContent)).toEqual(['Bản gốc', 'Song song'])
    expect(within(modeGroup).getByRole('button', { name: 'Bản gốc' })).toBeDisabled()
    expect(screen.getByText('Bản gốc: chỉ cho PDF')).toBeInTheDocument()
    expect(within(modeGroup).getByRole('button', { name: 'Song song' })).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('.comparison-panes')).not.toBeNull()

    // Submitting a brand-new text comparison defaults to "Song song"
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Bản cũ 2')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Bản mới 2')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    expect(screen.getByRole('button', { name: 'Song song' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Bản gốc' })).toBeDisabled()
  })

  it('preserves exact document order, page separators, fallback full old/new text, and complete own_text across diverse fixtures', () => {
    // Fixture 1: Deleted preamble at start, deleted middle clause (even when alignments lists it at end!),
    // added clause at new position, standalone MOVED clause with jump link, and multi-page source_segments
    const f1OldNodes: CompactNode[] = [
      makeDocNode('p-del', 'Căn cứ thông tư cũ đã hết hiệu lực.', 1, { node_type: 'PREAMBLE' }),
      makeDocNode('a1', 'Điều 1. Phạm vi công việc', 1, { node_type: 'ARTICLE', number_label: 'Điều 1', title: 'Phạm vi công việc' }),
      makeDocNode('c1-1', '1. Bên B cung cấp thiết bị theo danh mục.', 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('c1-del', '2. Bên A tạm ứng bằng tiền mặt tại quầy.', 1, { parent_id: 'a1', number_label: '2' }),
      makeDocNode('c-mov', '3. Bảo hành miễn phí 24 tháng tận nơi.', 2, { parent_id: 'a1', number_label: '3' }),
      makeDocNode('a2', 'Điều 2. Giá trị và thanh toán', 2, { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giá trị và thanh toán' }),
      makeDocNode('c2-1', '1. Giá trị hợp đồng là 100 triệu đồng.', 3, { parent_id: 'a2', number_label: '1' }),
    ]
    const f1NewNodes: CompactNode[] = [
      makeDocNode('a1', 'Điều 1. Phạm vi công việc', 1, { node_type: 'ARTICLE', number_label: 'Điều 1', title: 'Phạm vi công việc' }),
      makeDocNode('c1-1', '1. Bên B cung cấp thiết bị theo danh mục.', 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('c1-add', '2. Toàn bộ chứng từ gửi qua cổng điện tử.', 2, { parent_id: 'a1', number_label: '2' }),
      makeDocNode('a2', 'Điều 2. Giá trị và thanh toán', 2, { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giá trị và thanh toán' }),
      makeDocNode('c2-1', '1. Giá trị hợp đồng là 250 triệu đồng.', 3, { parent_id: 'a2', number_label: '1' }),
      makeDocNode('c-mov', '2. Bảo hành miễn phí 24 tháng tận nơi.', 3, { parent_id: 'a2', number_label: '2' }),
    ]
    const fixture1 = makeResult({
      b3_schema_version: 'b3-v2',
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 3, page_warnings: [], warnings: [], needs_review: false, nodes: f1OldNodes },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 3, page_warnings: [], warnings: [], needs_review: false, nodes: f1NewNodes },
      // Intentionally place DELETED rows at the end of alignments to prove document-order reconstruction
      alignments: [
        makeDocAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeDocAlignment({ old_node_id: 'c1-1', new_node_id: 'c1-1', category: 'UNCHANGED' }),
        makeDocAlignment({ old_node_id: null, new_node_id: 'c1-add', category: 'ADDED', change_types: ['ADDED'] }),
        makeDocAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeDocAlignment({
          old_node_id: 'c2-1',
          new_node_id: 'c2-1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 23, end: 26 }, new_span: { start: 23, end: 26 } }],
        }),
        makeDocAlignment({
          old_node_id: 'c-mov',
          new_node_id: 'c-mov',
          category: 'MOVED_AND_MODIFIED',
          change_types: ['MOVED', 'RENUMBERED'],
          parent_status: 'CHANGED',
          parent_changed: true,
          label_change: {
            old_label: '3',
            new_label: '2',
            old_canonical: '3',
            new_canonical: '2',
            old_span: { start: 0, end: 1 },
            new_span: { start: 0, end: 1 },
            kind: 'RENUMBERED',
          },
        }),
        makeDocAlignment({ old_node_id: 'p-del', new_node_id: null, node_type: 'PREAMBLE', category: 'DELETED', change_types: ['DELETED'] }),
        makeDocAlignment({ old_node_id: 'c1-del', new_node_id: null, category: 'DELETED', change_types: ['DELETED'] }),
      ],
    })
    assertFullDocumentCompletenessAndOrder(fixture1)

    // Verify page separators ("Trang 1", "Trang 2", "Trang 3") and moved jump badge on Fixture 1
    const { container, unmount } = render(
      <FullDocumentView
        result={fixture1}
        selected={4}
        onSelectClause={() => {}}
        onScrollActiveClause={() => {}}
        onJumpToRow={() => {}}
      />,
    )
    const pageSeps = Array.from(container.querySelectorAll('.doc-page-separator'), (el) => el.textContent)
    expect(pageSeps).toEqual(['Trang 1', 'Trang 2', 'Trang 3'])
    expect(screen.getByRole('button', { name: 'chuyển từ Điều 1, khoản 3' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'chuyển đến Điều 2, khoản 2' })).toBeInTheDocument()
    unmount()

    // Fixture 2: Clause where inline marks cannot be built (missing word_changes on modified prose)
    // -> must show reason AND both old and new full own_text labelled ("Phiên bản cũ" / "Phiên bản mới")
    const f2Old = [
      makeDocNode('u0', 'Điều 1. Giữ nguyên.', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('bad1', '1. Thời hạn thanh toán là 30 ngày kể từ ngày nhận hóa đơn.', 1, { parent_id: 'u0', number_label: '1' }),
    ]
    const f2New = [
      makeDocNode('u0', 'Điều 1. Giữ nguyên.', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('bad1', '1. Thời hạn thanh toán là 45 ngày làm việc kể từ ngày nghiệm thu.', 1, { parent_id: 'u0', number_label: '1' }),
    ]
    const fixture2 = makeResult({
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: f2Old },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: f2New },
      alignments: [
        makeDocAlignment({ old_node_id: 'u0', new_node_id: 'u0', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeDocAlignment({ old_node_id: 'bad1', new_node_id: 'bad1', category: 'MODIFIED', change_types: ['CONTENT_MODIFIED'], word_changes: [] }),
      ],
    })
    assertFullDocumentCompletenessAndOrder(fixture2)

    const { unmount: unmount2 } = render(
      <FullDocumentView
        result={fixture2}
        selected={1}
        onSelectClause={() => {}}
        onScrollActiveClause={() => {}}
        onJumpToRow={() => {}}
      />,
    )
    expect(screen.getByText(FULL_DOCUMENT_FALLBACK)).toBeInTheDocument()
    expect(screen.getByText('Phiên bản cũ')).toBeInTheDocument()
    expect(screen.getByText('Phiên bản mới')).toBeInTheDocument()
    expect(screen.getByText(f2Old[1].own_text)).toBeInTheDocument()
    expect(screen.getByText(f2New[1].own_text)).toBeInTheDocument()
    unmount2()

    // Fixture 3: Unreferenced orphan nodes in old_document and new_document are still preserved in order
    const f3Old = [makeDocNode('o-keep', 'Điều 1. Chung.', 1), makeDocNode('o-orphan', 'Khoản cũ bị sót alignment.', 1)]
    const f3New = [makeDocNode('o-keep', 'Điều 1. Chung.', 1), makeDocNode('n-orphan', 'Khoản mới bị sót alignment.', 2)]
    const fixture3 = makeResult({
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 2, page_warnings: [], warnings: [], needs_review: false, nodes: f3Old },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 2, page_warnings: [], warnings: [], needs_review: false, nodes: f3New },
      alignments: [makeDocAlignment({ old_node_id: 'o-keep', new_node_id: 'o-keep', category: 'UNCHANGED' })],
    })
    assertFullDocumentCompletenessAndOrder(fixture3)
  })

  it('syncs tree selection, scrolls on tree click / Trước-Sau / j-k / moved jump, follows scroll position, and expands compact clause review', async () => {
    const scrollSpy = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, writable: true, value: scrollSpy })

    const oldNodes = [
      makeDocNode('a1', 'Điều 1. Giao hàng', 1, { node_type: 'ARTICLE', number_label: 'Điều 1', title: 'Giao hàng' }),
      makeDocNode('c-del', '1. Giao tại kho Hà Nội.', 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('a2', 'Điều 2. Phạt vi phạm', 2, { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Phạt vi phạm' }),
      makeDocNode('c-mod', '1. Mức phạt là 5% giá trị.', 2, { parent_id: 'a2', number_label: '1' }),
    ]
    const newNodes = [
      makeDocNode('a1', 'Điều 1. Giao hàng', 1, { node_type: 'ARTICLE', number_label: 'Điều 1', title: 'Giao hàng' }),
      makeDocNode('a2', 'Điều 2. Phạt vi phạm', 2, { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Phạt vi phạm' }),
      makeDocNode('c-mod', '1. Mức phạt là 12% giá trị.', 2, { parent_id: 'a2', number_label: '1' }),
      makeDocNode('c-dest', '2. Giao tại kho Hà Nội và Đà Nẵng.', 2, { parent_id: 'a2', number_label: '2' }),
    ]
    const moveLink = { from_node_id: 'c-del', to_node_id: 'c-dest', similarity: 0.91 }
    const payload = makeResult({
      b3_schema_version: 'b3-v2',
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 2, page_warnings: [], warnings: [], needs_review: false, nodes: oldNodes },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 2, page_warnings: [], warnings: [], needs_review: false, nodes: newNodes },
      alignments: [
        makeDocAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeDocAlignment({
          old_node_id: 'c-del',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [moveLink],
        }),
        makeDocAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE', category: 'UNCHANGED' }),
        makeDocAlignment({
          old_node_id: 'c-mod',
          new_node_id: 'c-mod',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 15, end: 17 }, new_span: { start: 15, end: 18 } }],
          needs_review: true,
          review_priority: 'HIGH',
          review_reasons: ['PERCENTAGE_CHANGE_MATERIAL'],
        }),
        makeDocAlignment({
          old_node_id: null,
          new_node_id: 'c-dest',
          category: 'ADDED',
          change_types: ['ADDED'],
          moved_text: [moveLink],
        }),
      ],
    })

    function FullDocTreeHarness() {
      const [selected, setSelected] = useState(() => Math.max(0, payload.alignments.findIndex(rowHasVisibleChange)))
      const [scrollRequest, setScrollRequest] = useState<{ index: number; seq: number } | null>(null)
      const selectRow = (idx: number) => {
        setSelected(idx)
        setScrollRequest((prev) => ({ index: idx, seq: (prev?.seq ?? 0) + 1 }))
      }
      return (
        <div>
          <StructuralTree result={payload} selected={selected} onSelect={selectRow} followSelectionScroll />
          <FullDocumentView
            result={payload}
            selected={selected}
            scrollRequest={scrollRequest}
            onSelectClause={setSelected}
            onScrollActiveClause={setSelected}
            onJumpToRow={selectRow}
          />
        </div>
      )
    }
    const user = userEvent.setup()
    const { container } = render(<FullDocTreeHarness />)

    // Initially highlights first changed row (alignmentIndex 1 = c-del)
    expect(container.querySelector('#full-clause-1')).toHaveClass('is-selected')

    // Clicking "Sau" scrolls to next changed clause (index 3) and highlights it
    scrollSpy.mockClear()
    await user.click(screen.getByRole('button', { name: /Thay đổi sau/ }))
    expect(container.querySelector('#full-clause-3')).toHaveClass('is-selected')
    expect(scrollSpy).toHaveBeenCalled()

    // Keyboard 'j' advances to index 4 (c-dest) and 'k' returns to index 3
    await user.keyboard('j')
    expect(container.querySelector('#full-clause-4')).toHaveClass('is-selected')

    // Jump link from c-dest ("chuyển từ Điều 1, khoản 1") scrolls back to index 1
    await user.click(screen.getByRole('button', { name: 'chuyển từ Điều 1, khoản 1' }))
    expect(container.querySelector('#full-clause-1')).toHaveClass('is-selected')
    expect(screen.getAllByRole('treeitem')[1]).toHaveAttribute('aria-selected', 'true')

    // A reader scroll resumes tracking after the explicit jump.
    fireEvent.wheel(window, { deltaY: 400 })
    const clauseArticles = Array.from(container.querySelectorAll<HTMLElement>('article.full-clause'))
    const topsById: Record<string, number> = {
      'full-clause-0': -420,
      'full-clause-1': -260,
      'full-clause-2': -80,
      'full-clause-3': 110, // Last clause with top <= 160px reading line!
      'full-clause-4': 380,
    }
    for (const el of clauseArticles) {
      const top = topsById[el.id] ?? 500
      vi.spyOn(el, 'getBoundingClientRect').mockReturnValue({
        top,
        bottom: top + 120,
        left: 0,
        right: 800,
        width: 800,
        height: 120,
        x: 0,
        y: top,
        toJSON: () => ({}),
      } as DOMRect)
    }
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb: FrameRequestCallback) => {
      cb(16)
      return 1
    })

    act(() => {
      fireEvent.scroll(window)
    })
    expect(screen.getAllByRole('treeitem')[3]).toHaveAttribute('aria-selected', 'true')
    expect(container.querySelector('#full-clause-3')).toHaveClass('is-selected')
  })

  it('uses content-visibility for 50+ page / 200+ clause documents without hiding text from search or HTML export', async () => {
    const user = userEvent.setup()
    expect(cssSource).toMatch(/\.full-clause\s*\{[\s\S]*?content-visibility:\s*auto/)
    expect(cssSource).toContain('overflow-x: clip')

    const totalClauses = 210
    const oldNodes: CompactNode[] = []
    const newNodes: CompactNode[] = []
    const alignments: AlignmentRow[] = []

    for (let i = 0; i < totalClauses; i += 1) {
      const page = Math.floor(i / 4) + 1 // 53 pages (1..53)
      const id = `long-${i}`
      const isChanged = i === 0 || i === 105 || i === 209
      const oldTxt = `${i + 1}. Điều khoản kiểm thử hiệu năng số ${i + 1} mức phí 100.`
      const newTxt = isChanged
        ? `${i + 1}. Điều khoản kiểm thử hiệu năng số ${i + 1} mức phí 250.`
        : oldTxt
      oldNodes.push(makeDocNode(id, oldTxt, page, { number_label: String(i + 1) }))
      newNodes.push(makeDocNode(id, newTxt, page, { number_label: String(i + 1) }))
      const startOff = oldTxt.indexOf('100')
      alignments.push(makeDocAlignment({
        old_node_id: id,
        new_node_id: id,
        category: isChanged ? 'MODIFIED' : 'UNCHANGED',
        change_types: isChanged ? ['CONTENT_MODIFIED'] : [],
        word_changes: isChanged
          ? [{ type: 'replace', old_span: { start: startOff, end: startOff + 3 }, new_span: { start: startOff, end: startOff + 3 } }]
          : [],
      }))
    }

    const bigResult = makeResult({
      old_document: { side: 'old', source_type: 'PDF_DIGITAL', page_count: 53, page_warnings: [], warnings: [], needs_review: false, nodes: oldNodes },
      new_document: { side: 'new', source_type: 'PDF_DIGITAL', page_count: 53, page_warnings: [], warnings: [], needs_review: false, nodes: newNodes },
      alignments,
    })

    const { container } = render(
      <FullDocumentView
        result={bigResult}
        selected={0}
        onSelectClause={() => {}}
        onScrollActiveClause={() => {}}
        onJumpToRow={() => {}}
      />,
    )

    expect(screen.getByRole('button', { name: '… 100 đoạn không đổi' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '… 99 đoạn không đổi' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '… 100 đoạn không đổi' }))
    await user.click(screen.getByRole('button', { name: '… 99 đoạn không đổi' }))

    expect(container.querySelectorAll('.doc-page-separator')).toHaveLength(53)
    expect(screen.getByText('Trang 53')).toBeInTheDocument()
    // Off-screen late clauses remain in DOM for find-in-page search and in HTML export
    expect(container.textContent).toContain('Điều khoản kiểm thử hiệu năng số 210')
    const html = buildHtmlReport(bigResult)
    expect(html).toContain('Điều khoản kiểm thử hiệu năng số 210')
  })
})

describe('Document-style tables: contextual title, plain-Vietnamese summary, within-cell spans, and unchanged collapse', () => {
  it('builds exact plain-Vietnamese summary, uses within-cell word_changes spans, omits duplicate Hàng/Cũ/Mới clutter, and collapses unchanged tables to one line', async () => {
    const user = userEvent.setup()

    const oldTblText = 'Biểu khối lượng thiết bị:\nThiết bị | Khối lượng | Tiến độ giao\nĐồng hồ đo lưu lượng DN80 | 4 | Giao trong 30 ngày làm việc\nVan bướm DN100 | 2 | Giao trong 15 ngày làm việc'
    const newTblText = 'Biểu khối lượng thiết bị:\nThiết bị | Khối lượng | Tiến độ giao\nĐồng hồ đo lưu lượng DN80 | 5 | Giao trong 30 ngày làm việc\nVan bướm DN100 | 2 | Giao trong 15 ngày làm việc'

    function buildPipeGrid(fullText: string): TableGrid {
      const startIdx = fullText.indexOf('Thiết bị')
      const startCp = cpLen(fullText.slice(0, startIdx))
      const sub = fullText.slice(startIdx)
      let cur = startCp
      const rows = sub.split('\n').map((line, rIdx) => {
        const len = cpLen(line)
        const rSpan = { start: cur, end: cur + len }
        let cCur = cur
        const cells = line.split('|').map((part, cIdx) => {
          const lead = cpLen(part.slice(0, part.length - part.trimStart().length))
          const trimmedLen = cpLen(part.trim())
          const cSpan = { start: cCur + lead, end: cCur + lead + trimmedLen }
          cCur += cpLen(part) + 1
          return { col_index: cIdx, span: cSpan }
        })
        cur += len + 1
        return { row_index: rIdx, span: rSpan, cells }
      })
      return { delimiter: 'PIPE', span: { start: startCp, end: startCp + cpLen(sub) }, col_count: 3, rows }
    }

    const oldGrid = buildPipeGrid(oldTblText)
    const newGrid = buildPipeGrid(newTblText)
    const oldNode = makeDocNode('art-tbl', oldTblText, 2, {
      node_type: 'ARTICLE',
      number_label: 'Điều 4',
      title: 'Khối lượng vật tư',
      table_grids: [oldGrid],
    })
    const newNode = makeDocNode('art-tbl', newTblText, 2, {
      node_type: 'ARTICLE',
      number_label: 'Điều 4',
      title: 'Khối lượng vật tư',
      table_grids: [newGrid],
    })

    // 1. Single-cell change -> exact owner summary + caption title + no duplicate row-label column
    const singleCellTd: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Thiết bị', new_header: 'Thiết bị', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Khối lượng', new_header: 'Khối lượng', status: 'MATCHED' },
        { old_col: 2, new_col: 2, old_header: 'Tiến độ giao', new_header: 'Tiến độ giao', status: 'MATCHED' },
      ],
      rows: [
        {
          row_key: 'Đồng hồ đo lưu lượng DN80',
          old_row_index: 1,
          new_row_index: 1,
          old_row_span: oldGrid.rows[1].span,
          new_row_span: newGrid.rows[1].span,
          status: 'MODIFIED',
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
          cell_diffs: [{
            col_index_old: 1,
            col_index_new: 1,
            column_header: 'Khối lượng',
            old_span: oldGrid.rows[1].cells[1].span,
            new_span: newGrid.rows[1].cells[1].span,
            word_changes: [],
            entity_deltas: [],
            review_priority: 'HIGH',
            warnings: [],
            needs_review: true,
          }],
        },
        {
          row_key: 'Van bướm DN100',
          old_row_index: 2,
          new_row_index: 2,
          old_row_span: oldGrid.rows[2].span,
          new_row_span: newGrid.rows[2].span,
          status: 'UNCHANGED',
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
          cell_diffs: [],
        },
      ],
      review_priority: 'HIGH',
      warnings: [],
      needs_review: true,
    }

    const { unmount } = render(
      <TableDiffView tables={[singleCellTd]} oldNode={oldNode} newNode={newNode} />,
    )

    // Contextual caption title (not bare "Bảng #1")
    expect(screen.getByRole('heading', { name: 'Bảng #1 — Biểu khối lượng thiết bị' })).toBeInTheDocument()
    // Exact plain-Vietnamese one-line summary
    expect(
      screen.getByText("1 ô đổi: Khối lượng của 'Đồng hồ đo lưu lượng DN80' từ 4 thành 5"),
    ).toBeInTheDocument()

    const tbl = screen.getByRole('table', { name: 'Bảng #1' })
    const headers = within(tbl).getAllByRole('columnheader').map((th) => th.textContent)
    expect(headers).toEqual(['Thiết bị', 'Khối lượng', 'Tiến độ giao'])
    expect(within(tbl).queryByText('Cũ')).toBeNull()
    expect(within(tbl).queryByText('Mới')).toBeNull()
    // Both rows shown by default, and 'Đồng hồ đo lưu lượng DN80' appears ONCE in its row (not duplicated by a Hàng column)
    expect(within(tbl).getAllByRole('row')).toHaveLength(3)
    expect(within(tbl).getAllByText('Đồng hồ đo lưu lượng DN80')).toHaveLength(1)
    unmount()

    // 2. Within-cell server word_changes spans highlight ONLY the changed words inside the cell
    const oldWithinText = 'Thiết bị | Tiến độ\nBơm ly tâm | Giao trong 30 ngày làm việc'
    const newWithinText = 'Thiết bị | Tiến độ\nBơm ly tâm | Giao trong 15 ngày làm việc'
    const oldCellStart = cpLen('Thiết bị | Tiến độ\nBơm ly tâm | ')
    const oldCellEnd = cpLen(oldWithinText)
    const withinTd: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Thiết bị', new_header: 'Thiết bị', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Tiến độ', new_header: 'Tiến độ', status: 'MATCHED' },
      ],
      rows: [{
        row_key: 'Bơm ly tâm',
        old_row_index: 1,
        new_row_index: 1,
        old_row_span: { start: cpLen('Thiết bị | Tiến độ\n'), end: oldCellEnd },
        new_row_span: { start: cpLen('Thiết bị | Tiến độ\n'), end: oldCellEnd },
        status: 'MODIFIED',
        review_priority: 'MEDIUM',
        warnings: [],
        needs_review: false,
        cell_diffs: [{
          col_index_old: 1,
          col_index_new: 1,
          column_header: 'Tiến độ',
          old_span: { start: oldCellStart, end: oldCellEnd },
          new_span: { start: oldCellStart, end: oldCellEnd },
          // Server within-cell span covering only "30" -> "15" (node-relative code-point offsets!)
          word_changes: [{
            type: 'replace',
            old_span: { start: oldCellStart + 11, end: oldCellStart + 13 },
            new_span: { start: oldCellStart + 11, end: oldCellStart + 13 },
          }],
          entity_deltas: [],
          review_priority: 'MEDIUM',
          warnings: [],
          needs_review: false,
        }],
      }],
      review_priority: 'MEDIUM',
      warnings: [],
      needs_review: false,
    }
    const { unmount: unmountWithin } = render(
      <TableDiffView
        tables={[withinTd]}
        oldNode={makeDocNode('w1', oldWithinText, 1, { node_type: 'ARTICLE', number_label: 'Điều 6' })}
        newNode={makeDocNode('w1', newWithinText, 1, { node_type: 'ARTICLE', number_label: 'Điều 6' })}
      />,
    )
    const withinTable = screen.getByRole('table', { name: 'Bảng #1' })
    expect(withinTable.querySelector('del')?.textContent).toBe('30')
    expect(withinTable.querySelector('ins')?.textContent).toBe('15')
    expect(withinTable.textContent).toContain('Giao trong ')
    expect(withinTable.textContent).toContain(' ngày làm việc')
    unmountWithin()

    // 3. Unchanged table collapses to single-line "Bảng ... không đổi" with button to expand all rows
    const unchangedTd: TableDiffResult = {
      ...singleCellTd,
      review_priority: 'LOW',
      needs_review: false,
      warnings: [],
      rows: [
        { ...singleCellTd.rows[0], status: 'UNCHANGED', review_priority: 'LOW', needs_review: false, cell_diffs: [] },
        singleCellTd.rows[1],
      ],
    }
    render(<TableDiffView tables={[unchangedTd]} oldNode={oldNode} newNode={oldNode} />)
    expect(screen.getByText('Bảng #1 — Biểu khối lượng thiết bị không đổi')).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Hiện bảng' }))
    const expandedTbl = screen.getByRole('table', { name: 'Bảng #1' })
    // Never shows an empty table body with only an expand bar — all rows render immediately
    expect(within(expandedTbl).getAllByRole('row')).toHaveLength(3)
    expect(within(expandedTbl).getByText('Đồng hồ đo lưu lượng DN80')).toBeInTheDocument()
    expect(within(expandedTbl).getByText('Van bướm DN100')).toBeInTheDocument()
  })
})

function reviewResult(oldNodes: CompactNode[], newNodes: CompactNode[], alignments: AlignmentRow[]) {
  const base = makeResult()
  return makeResult({
    old_document: { ...base.old_document, nodes: oldNodes, page_warnings: [], warnings: [] },
    new_document: { ...base.new_document, nodes: newNodes, page_warnings: [], warnings: [] },
    alignments,
  })
}

function renderDocument(result: StructuredResult, selected = 0) {
  return render(
    <FullDocumentView result={result} selected={selected} onSelectClause={vi.fn()}
      onScrollActiveClause={vi.fn()} onJumpToRow={vi.fn()} />,
  )
}

it('collapses an unchanged run and reveals it on demand', () => {
  const oldNodes = Array.from({ length: 5 }, (_, i) => makeDocNode(`run-${i}`, `Đoạn giữ nguyên ${i}.`, i < 3 ? 1 : 2))
  const added = makeDocNode('added', 'Đoạn bổ sung.', 2)
  const alignments = [
    ...oldNodes.map(({ node_id }) => makeDocAlignment({ old_node_id: node_id, new_node_id: node_id })),
    makeDocAlignment({ old_node_id: null, new_node_id: added.node_id, category: 'ADDED' }),
  ]
  renderDocument(reviewResult(oldNodes, [...oldNodes, added], alignments), 5)

  expect(screen.queryByText('Đoạn giữ nguyên 0.')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '… 3 đoạn không đổi' }))
  expect(screen.getByText('Đoạn giữ nguyên 0.')).toBeInTheDocument()
})

function reviewGridNode(id: string, lines: string[], before = '', after = '') {
  let start = cpLen(before)
  const rows = lines.map((line, row_index) => {
    const span = { start, end: start + cpLen(line) }
    const split = start + line.indexOf('|')
    start = span.end + 1
    return { row_index, span, cells: [
      { col_index: 0, span: { start: span.start, end: split } },
      { col_index: 1, span: { start: split + 1, end: span.end } },
    ] }
  })
  return makeDocNode(id, before + lines.join('\n') + after, 1, {
    table_grids: [{ delimiter: 'PIPE', col_count: 2, span: { start: cpLen(before), end: start - 1 }, rows }],
  })
}

function reviewTable(oldNode: CompactNode, newNode: CompactNode): TableDiffResult {
  const oldRows = oldNode.table_grids![0].rows
  const newRows = newNode.table_grids![0].rows
  return {
    table_index: 0, table_status: 'COMPLETE', has_header: true, key_columns: [0],
    columns: [
      { old_col: 0, new_col: 0, old_header: 'Mã', new_header: 'Mã', status: 'MATCHED' },
      { old_col: 1, new_col: 1, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' },
    ],
    rows: newRows.slice(1).map((next, index) => {
      const previous = oldRows[index + 1]
      return {
        row_key: newNode.own_text.slice(next.cells[0].span.start, next.cells[0].span.end), old_row_index: previous?.row_index ?? null, new_row_index: next.row_index,
        old_row_span: previous?.span ?? null, new_row_span: next.span,
        status: previous ? 'UNCHANGED' : 'ADDED', review_priority: 'LOW', warnings: [], needs_review: false, cell_diffs: [],
      }
    }),
    review_priority: 'LOW', warnings: [], needs_review: false,
  }
}

it('places a table once between its surrounding prose and marks only the added row in Toàn văn', () => {
  const old = reviewGridNode('n1', ['Mã|Giá', 'A|100', 'B|200'], 'Trước.\n', '\nSau.')
  const next = reviewGridNode('n1', ['Mã|Giá', 'A|100', 'B|200', 'C|300'], 'Trước.\n', '\nSau.')
  const row = makeDocAlignment({ category: 'MODIFIED', table_diffs: [reviewTable(old, next)] })
  const result = reviewResult([old], [next], [row])
  const { container } = renderDocument(result)
  const grid = screen.getByRole('table')
  expect(container.textContent).not.toContain('A|100')
  expect(Array.from(container.querySelectorAll('ins'), (el) => el.textContent)).toEqual(['C', '300'])
  expect(container.querySelector('del')).toBeNull()
  expect(within(grid).getByRole('rowheader', { name: /Không đổi.*A|A.*Không đổi/ })).toBeInTheDocument()
  expect(screen.getByText('Trước.').compareDocumentPosition(grid) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(grid.compareDocumentPosition(screen.getByText('Sau.')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('places a moved table at its destination and leaves a jump at its source', () => {
  const old = reviewGridNode('source', ['Mã|Giá', 'A|100'])
  const next = reviewGridNode('dest', ['Mã|Giá', 'A|100'])
  const result = reviewResult([old], [next], [
    makeDocAlignment({ old_node_id: 'source', new_node_id: null, category: 'DELETED',
      table_diffs: [{ ...reviewTable(old, next), new_node_id: 'dest' }] }),
    makeDocAlignment({ old_node_id: null, new_node_id: 'dest', category: 'ADDED' }),
  ])
  const { container } = renderDocument(result)
  expect(within(container.querySelector('#full-clause-0') as HTMLElement).getByRole('button', { name: /chuyển đến/ })).toBeInTheDocument()
  expect(within(container.querySelector('#full-clause-1') as HTMLElement).getByRole('table')).toBeInTheDocument()
  expect(screen.getAllByRole('table')).toHaveLength(1)
  expect(container.textContent).not.toContain('A|100')
  expect(container.querySelector('ins, del')).toBeNull()
})

it('keeps Toàn văn uncluttered by delta pills while preserving pairing and format cues in AnalysisPanel', () => {
  const base = makeResult()
  const node = makeDocNode('n1', 'Điều khoản.')
  const delta = base.alignments[0].entity_deltas[0]
  const row = makeDocAlignment({ entity_deltas: [
    { ...delta, pairing_status: 'AMBIGUOUS', summary: 'Kiểm tra giá trị gốc' },
    { ...delta, pairing_status: 'PAIRED', is_value_changed: false },
    { ...delta, pairing_status: 'ADDED' },
    { ...delta, pairing_status: 'DELETED' },
  ] })
  const result = reviewResult([node], [node], [row])
  const { container: docContainer, unmount } = renderDocument(result)
  expect(docContainer.querySelector('.full-delta-strip')).toBeNull()
  unmount()

  const { container } = render(<AnalysisPanel result={result} row={row} />)
  for (const label of ['Cần đối chiếu', 'Kiểm tra giá trị gốc', 'Định dạng', 'Thêm mới', 'Đã xóa']) {
    expect(screen.getByText(label)).toBeInTheDocument()
  }
  expect(container.querySelector('[data-pairing="AMBIGUOUS"]')?.textContent).not.toContain('→')
  expect(container.querySelector('[data-pairing="PAIRED"]')?.textContent).not.toContain('→')
})

it('labels a relation-only split fragment with its version and review warning', () => {
  const old = makeDocNode('n1', 'Nội dung gốc.')
  const split = makeDocNode('split', 'Phần tách cần giữ lại.')
  const result = reviewResult([old], [old, split], [makeDocAlignment({ relation_ids: ['split-1'] })])
  result.relations = [{
    relation_id: 'split-1', relation_type: 'ONE_TO_MANY_SPLIT', confidence: 0.8,
    members: [{ side: 'new', node_id: 'split', role: 'PART', span: { start: 0, end: cpLen(split.own_text) } }],
    evidence: [], warnings: [], needs_review: true, review_priority: 'HIGH', review_reasons: [],
  }]
  renderDocument(result)
  expect(screen.getByText(split.own_text).closest('ins, del')).toBeNull()
  expect(screen.queryByText('Đã thêm')).toBeNull()
  expect(screen.getByText('Phiên bản mới')).toBeInTheDocument()
  expect(screen.getByText('Chưa có đối chiếu cho mục này. Cần kiểm tra thủ công.')).toBeInTheDocument()
})

it('places a deleted clause after the surviving siblings in its moved article', () => {
  const a1 = makeDocNode('a1', 'Điều 1', 1, { node_type: 'ARTICLE' })
  const a2 = makeDocNode('a2', 'Điều 2', 1, { node_type: 'ARTICLE' })
  const c1 = makeDocNode('c1', '1.1', 1, { parent_id: 'a1' })
  const c2 = makeDocNode('c2', '2.1', 1, { parent_id: 'a2' })
  const deleted = makeDocNode('del', '2.2', 1, { parent_id: 'a2' })
  const result = reviewResult([a1, c1, a2, c2, deleted], [a2, c2, a1, c1], [
    ...[a1, c1, a2, c2].map((node) => makeDocAlignment({
      old_node_id: node.node_id, new_node_id: node.node_id,
      category: node === a2 || node === c2 ? 'MOVED' : 'UNCHANGED',
    })),
    makeDocAlignment({ old_node_id: 'del', new_node_id: null, category: 'DELETED' }),
  ])
  expect(buildFullDocumentEntries(result).map((entry) => entry.oldNode?.node_id)).toEqual(['a2', 'c2', 'del', 'a1', 'c1'])
})

it('keeps FullDocumentView switch and move controls focused through keyboard toggles and selection', async () => {
  const oldNode = makeDocNode('n1', '1.2 Điều khoản bảo hành.', 1, { number_label: '1.2' })
  const newNode = makeDocNode('n1', '2.2 Điều khoản bảo hành.', 1, { number_label: '2.2' })
  const row = makeDocAlignment({
    category: 'MOVED_AND_MODIFIED',
    change_types: ['MOVED', 'RENUMBERED'],
    label_change: {
      old_label: '1.2', new_label: '2.2', old_canonical: '1.2', new_canonical: '2.2',
      old_span: { start: 0, end: 3 }, new_span: { start: 0, end: 3 }, kind: 'RENUMBERED',
    },
  })
  const result = reviewResult([oldNode], [newNode], [row])
  const user = userEvent.setup()
  const { rerender } = renderDocument(result, -1)
  const onlyChangesSwitch = screen.getByRole('switch', { name: 'Chỉ hiện chỗ thay đổi' })
  await user.click(onlyChangesSwitch)
  expect(onlyChangesSwitch).toHaveFocus()
  expect(onlyChangesSwitch).toHaveAttribute('aria-checked', 'true')
  await user.keyboard('{Enter}')
  expect(onlyChangesSwitch).toHaveAttribute('aria-checked', 'false')
  const moveOriginBtn = screen.getByRole('button', { name: /chuyển từ/ })
  moveOriginBtn.focus()
  rerender(<FullDocumentView result={result} selected={0} onSelectClause={vi.fn()}
    onScrollActiveClause={vi.fn()} onJumpToRow={vi.fn()} />)
  expect(moveOriginBtn).toHaveFocus()
  const heading = screen.getByRole('heading', { name: /1.2/ })
  expect(screen.getByRole('article', { name: heading.textContent! })).toContainElement(heading)
})

it('associates all source pages with the spanning clause, even when the next clause starts on its last page', () => {
  const node = makeDocNode('n1', 'Nội dung qua hai trang.')
  node.source_segments.push({ ...node.source_segments[0], page: 2 })
  const next = makeDocNode('n2', 'Nội dung tiếp theo.', 2)
  renderDocument(reviewResult([node, next], [node, next], [
    makeDocAlignment(), makeDocAlignment({ old_node_id: 'n2', new_node_id: 'n2' }),
  ]), 1)
  const article = screen.getAllByRole('article')[0]
  expect(within(article).getByText(/Trang 1.*2/)).toBeInTheDocument()
  expect(screen.getAllByRole('separator', { name: 'Trang 2' })).toHaveLength(1)
})

it('tracks scroll with logarithmic geometry reads and preserves the explicit jump until reader input', () => {
  const nodes = Array.from({ length: 256 }, (_, i) => makeDocNode(`n${i}`, `Khoản ${i}`))
  const result = reviewResult(nodes, nodes, nodes.map((node) =>
    makeDocAlignment({ old_node_id: node.node_id, new_node_id: node.node_id })))
  const onScrollActiveClause = vi.fn()
  const scrollIntoView = vi.fn()
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { cb(16); return 1 })
  const props = { result, selected: 220, scrollRequest: { index: 220, seq: 1 },
    onSelectClause: vi.fn(), onScrollActiveClause, onJumpToRow: vi.fn() }
  const { container, rerender } = render(<FullDocumentView {...props} />)
  let reads = 0
  let offset = -21200
  const articles = Array.from(container.querySelectorAll('article'))
  articles.forEach((el, i) => {
    Object.defineProperty(el, 'scrollIntoView', { value: scrollIntoView })
    vi.spyOn(el, 'getBoundingClientRect').mockImplementation(() => {
      reads += 1
      const top = i * 100 + offset
      return { top, bottom: top + 100, height: 100 } as DOMRect
    })
  })
  rerender(<FullDocumentView {...props} scrollRequest={{ index: 220, seq: 2 }} />)
  expect(scrollIntoView).toHaveBeenCalled()
  vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 2000)
  fireEvent.scroll(window)
  expect(onScrollActiveClause).not.toHaveBeenCalled()
  offset = -21700
  fireEvent.wheel(container, { deltaY: 700 })
  fireEvent.scroll(window)
  expect(onScrollActiveClause).toHaveBeenCalledTimes(1)
  expect(reads).toBeLessThanOrEqual(12)
})

it('indexes cross-references once across a long comparison', () => {
  const nodes = Array.from({ length: 256 }, (_, i) => makeDocNode(`n${i}`, `Khoản ${i}`))
  const result = reviewResult(nodes, nodes, nodes.map((node) =>
    makeDocAlignment({ old_node_id: node.node_id, new_node_id: node.node_id })))
  let reads = 0
  result.alignments = new Proxy(result.alignments, {
    get(target, key, receiver) {
      if (typeof key === 'string' && /^\d+$/.test(key)) reads += 1
      return Reflect.get(target, key, receiver)
    },
  })
  expect(buildFullDocumentEntries(result)).toHaveLength(nodes.length)
  expect(reads).toBeLessThan(nodes.length * 8)
})

it('projects backend-added and deleted table rows in Gộp without replacing their unchanged neighbors', () => {
  const old = reviewGridNode('n1', ['Mã|Giá', 'A|100', 'B|200'])
  const next = reviewGridNode('n1', ['Mã|Giá', 'A|100', 'B|200', 'C|300'])
  const base = reviewTable(old, next)
  const addition = buildInlineTextDiff(makeDocAlignment({ category: 'MODIFIED', table_diffs: [base] }), old, next)
  expect(addition.status === 'ready' && addition.segments.filter((segment) => segment.kind !== 'equal')).toEqual([
    { kind: 'insert', newText: '\nC|300' },
  ])
  const removal = buildInlineTextDiff(makeDocAlignment({ category: 'MODIFIED', table_diffs: [{
    ...base,
    rows: base.rows.map((row) => ({
      ...row, old_row_index: row.new_row_index, old_row_span: row.new_row_span,
      new_row_index: row.old_row_index, new_row_span: row.old_row_span,
      status: row.status === 'ADDED' ? 'DELETED' : row.status,
    })),
  }] }), next, old)
  expect(removal.status === 'ready' && removal.segments.filter((segment) => segment.kind !== 'equal')).toEqual([
    { kind: 'delete', oldText: '\nC|300' },
  ])
})

it('keeps unaligned source text visible when there are no alignment rows', async () => {
  const old = makeDocNode('only', 'Nguyên văn chưa có kết quả ghép.')
  const { user } = await submitAndOpen(reviewResult([old], [], []))
  expect(screen.getByText(old.own_text)).toBeInTheDocument()
  expect(screen.getByText('Phiên bản cũ')).toBeInTheDocument()
  expect(screen.getByText('Chưa có đối chiếu cho mục này. Cần kiểm tra thủ công.')).toBeInTheDocument()
  const item = screen.getByRole('treeitem', { name: /Chưa có đối chiếu/ })
  await user.click(within(item).getByRole('button'))
  expect(item).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByRole('button', { name: /1 cần xem lại/ })).toBeInTheDocument()
})

it('preserves a backend-reordered table in Toàn văn', () => {
  const old = reviewGridNode('n1', ['Mã|Giá', 'A|100'], '', '\nMã|Giá\nB|200')
  const next = reviewGridNode('n1', ['Mã|Giá', 'A|100'], 'Mã|Giá\nB|200\n')
  const otherOld = reviewGridNode('n1', ['Mã|Giá', 'B|200'], 'Mã|Giá\nA|100\n')
  const otherNew = reviewGridNode('n1', ['Mã|Giá', 'B|200'], '', '\nMã|Giá\nA|100')
  const diffs = [
    { ...reviewTable(old, next), new_table_index: 1 },
    { ...reviewTable(otherOld, otherNew), table_index: 1, new_table_index: 0 },
  ]
  old.table_grids!.push(otherOld.table_grids![0])
  next.table_grids!.unshift(otherNew.table_grids![0])
  const result = reviewResult([old], [next], [makeDocAlignment({ category: 'MODIFIED', table_diffs: diffs })])
  renderDocument(result)
  expect(screen.getAllByRole('table').map((grid) => grid.getAttribute('aria-label'))).toEqual(['Bảng #2', 'Bảng #1'])
  expect(screen.getAllByRole('button', { name: /Đổi vị trí bảng/ })).toHaveLength(2)
  expect(screen.queryByText(/A\|100/)).toBeNull()
})

it('preserves both table versions and highlights an amount despite different separator spacing', () => {
  const old = reviewGridNode('n1', ['Mã|Giá', 'A |100'])
  const next = reviewGridNode('n1', ['Mã|Giá', 'A|150'])
  const oldRow = old.table_grids![0].rows[1]
  const nextRow = next.table_grids![0].rows[1]
  oldRow.cells[0].span.end -= 1
  const table = reviewTable(old, next)
  table.rows[0] = {
    ...table.rows[0], row_key: 'A', status: 'MODIFIED', cell_diffs: [{
      col_index_old: 1, col_index_new: 1, column_header: 'Giá',
      old_span: oldRow.cells[1].span, new_span: nextRow.cells[1].span,
      word_changes: [], entity_deltas: [], warnings: [], needs_review: false, review_priority: 'LOW',
    }],
  }
  const result = reviewResult([old], [next], [makeDocAlignment({ category: 'MODIFIED', table_diffs: [table] })])
  const { container } = renderDocument(result)
  const grid = screen.getByRole('table')
  expect(container.querySelector('.full-clause-fallback')).toBeNull()
  expect(grid.querySelector('del.diff-mark.deleted')).toHaveTextContent('100')
  expect(grid.querySelector('ins.diff-mark.inserted')).toHaveTextContent('150')
  for (const [node, oppositeMark] of [[old, 'ins'], [next, 'del']] as const) {
    const copy = grid.cloneNode(true) as HTMLElement
    copy.querySelectorAll(`.sr-only, button, ${oppositeMark}`).forEach((element) => element.remove())
    const values = [...copy.querySelectorAll('th, td')].map((cell) => cell.textContent)
    expect(values).toEqual(node.own_text.split(/[|\n]/u).map((value) => value.trim()))
  }
})

it('keeps source cells labelled when the reported row does not explain a column change', () => {
  const old = reviewGridNode('n1', ['Mã|Giá', 'A|100'])
  const next = reviewGridNode('n1', ['Mã|Giá', 'A|150'])
  const table = reviewTable(old, next)
  const result = reviewResult([old], [next], [makeDocAlignment({ category: 'MODIFIED', table_diffs: [table] })])
  const { container } = renderDocument(result)
  const grid = screen.getByRole('table')
  expect(within(grid).getByText('Phiên bản cũ')).toBeInTheDocument()
  expect(within(grid).getByText('Phiên bản mới')).toBeInTheDocument()
  expect(within(grid).getByText('100')).toBeInTheDocument()
  expect(within(grid).getByText('150')).toBeInTheDocument()
  expect(container.querySelector('del, ins')).toBeNull()
  expect(buildInlineTextDiff(result.alignments[0], old, next).status).toBe('unavailable')
})

it('projects consecutive additions ahead of the first original row when the table has no header', () => {
  const old = reviewGridNode('n1', ['B|200'])
  const next = reviewGridNode('n1', ['C|300', 'D|400', 'B|200'])
  const oldRow = old.table_grids![0].rows[0]
  const newRows = next.table_grids![0].rows
  const table: TableDiffResult = {
    ...reviewTable(old, next), has_header: false,
    rows: newRows.map((row, index) => ({
      row_key: null, old_row_span: index === 2 ? oldRow.span : null, old_row_index: index === 2 ? 0 : null,
      new_row_span: row.span, new_row_index: index, status: index === 2 ? 'UNCHANGED' : 'ADDED',
      review_priority: 'LOW', warnings: [], needs_review: false, cell_diffs: [],
    })),
  }
  const diff = buildInlineTextDiff(makeDocAlignment({ category: 'MODIFIED', table_diffs: [table] }), old, next)
  expect(diff.status).toBe('ready')
  if (diff.status !== 'ready') return
  expect(diff.segments.filter((part) => part.kind === 'insert').map((part) => part.newText).join('')).toBe('C|300\nD|400\n')
  expect(diff.segments.filter((part) => part.kind === 'equal').map((part) => part.text).join('')).toBe('B|200')
})

it('keeps every table row available within a 150-word Toàn văn screen for a compact comparison', async () => {
  const rows = Array.from({ length: 20 }, (_, i) => `Mục-${i + 1}|${100 + i}`)
  const old = reviewGridNode('n1', ['Mã|Giá', ...rows])
  const next = reviewGridNode('n1', ['Mã|Giá', ...rows, 'Mục-21|120'])
  const result = reviewResult([old], [next], [
    makeDocAlignment({ category: 'MODIFIED', table_diffs: [reviewTable(old, next)] }),
  ])
  const { container } = renderDocument(result)
  const table = screen.getByRole('table')
  expect(within(table).getAllByRole('row')).toHaveLength(22)
  expect(within(table).getAllByRole('rowheader')).toHaveLength(21)

  const desktop = container.cloneNode(true) as HTMLElement
  desktop.querySelectorAll('.mobile-side-tabs, .mobile-tree-toggle, .sr-only').forEach((el) => el.remove())
  const walker = document.createTreeWalker(desktop, NodeFilter.SHOW_TEXT)
  const visibleText: string[] = []
  for (let node = walker.nextNode(); node; node = walker.nextNode()) visibleText.push(node.textContent ?? '')
  expect(visibleText.join(' ').match(/\p{L}[\p{L}\p{M}\p{N}_-]*|\d+/gu)?.length).toBeLessThan(150)
})


describe('Git-diff document redesign: word-level diff, moved stub + target, table cell diff, collapse, and property-style no-text-lost', () => {
  it('renders thin legend (Xoá / Thêm / Chuyển / Đổi), git gutter signs (- + ~ ↔), and side-by-side red-struck + green modified words', () => {
    const oldText = '1. Thời hạn thanh toán tạm ứng là 15 ngày lịch kể từ ngày ký.'
    const newText = '1. Thời hạn thanh toán là 30 ngày làm việc kể từ ngày nghiệm thu.'
    // "tạm ứng " = [23, 31) deleted at new_anchor 23; "15" = [34, 36) -> "30" = [26, 28);
    // "lịch" = [42, 46) -> "làm việc" = [34, 42); "ký" = [58, 60) -> "nghiệm thu" = [54, 64)
    const oldNodes = [
      makeDocNode('del-1', 'Khoản cũ bị xoá hoàn toàn.', 1),
      makeDocNode('mod-1', oldText, 1, { number_label: '1' }),
    ]
    const newNodes = [
      makeDocNode('add-1', 'Khoản mới được thêm vào.', 1),
      makeDocNode('mod-1', newText, 1, { number_label: '1' }),
    ]
    const result = reviewResult(oldNodes, newNodes, [
      makeDocAlignment({ old_node_id: 'del-1', new_node_id: null, category: 'DELETED', change_types: ['DELETED'] }),
      makeDocAlignment({ old_node_id: null, new_node_id: 'add-1', category: 'ADDED', change_types: ['ADDED'] }),
      makeDocAlignment({
        old_node_id: 'mod-1',
        new_node_id: 'mod-1',
        category: 'MODIFIED',
        change_types: ['CONTENT_MODIFIED'],
        word_changes: [
          { type: 'delete', old_span: { start: 23, end: 31 }, new_span: null, new_anchor: 23 },
          { type: 'replace', old_span: { start: 34, end: 36 }, new_span: { start: 26, end: 28 } },
          { type: 'replace', old_span: { start: 42, end: 46 }, new_span: { start: 34, end: 42 } },
          { type: 'replace', old_span: { start: 58, end: 60 }, new_span: { start: 54, end: 64 } },
        ],
      }),
    ])

    const { container } = renderDocument(result)

    // Thin legend with exact 4 labels and sign marks
    const legend = screen.getByLabelText('Chú giải thay đổi')
    expect(within(legend).getByText('Xoá')).toBeInTheDocument()
    expect(within(legend).getByText('Thêm')).toBeInTheDocument()
    expect(within(legend).getByText('Chuyển')).toBeInTheDocument()
    expect(within(legend).getByText('Đổi')).toBeInTheDocument()

    // Gutter markers (-, +, ~)
    expect(container.querySelector('#full-clause-0 .doc-gutter')?.textContent).toBe('-')
    expect(container.querySelector('#full-clause-1 .doc-gutter')?.textContent).toBe('+')
    expect(container.querySelector('#full-clause-2 .doc-gutter')?.textContent).toBe('~')

    // Modified paragraph: removed words red struck (<del>), added words green (<ins>) side by side, zero ~ or → clutter
    const modClause = container.querySelector('#full-clause-2') as HTMLElement
    expect(modClause.querySelector('.inline-tag, .inline-arrow')).toBeNull()
    const pairs = Array.from(modClause.querySelectorAll('.doc-diff-pair'))
    expect(pairs).toHaveLength(3)
    expect(pairs.map((p) => [p.querySelector('del')?.textContent, p.querySelector('ins')?.textContent])).toEqual([
      ['15', '30'],
      ['lịch', 'làm việc'],
      ['ký', 'nghiệm thu'],
    ])
    for (const pair of pairs) {
      const delEl = pair.querySelector('del.doc-diff-del')!
      const insEl = pair.querySelector('ins.doc-diff-ins')!
      expect(Boolean(delEl.compareDocumentPosition(insEl) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
    }
    expect(extractClauseSideText(modClause, 'old')).toBe(oldText)
    expect(extractClauseSideText(modClause, 'new')).toBe(newText)
  })

  it('renders a moved stub and its target with bidirectional jumps', async () => {
    const user = userEvent.setup()
    const scrollSpy = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, writable: true, value: scrollSpy })
    const onJumpToRow = vi.fn()

    const movedSentence = 'Bên B bảo hành miễn phí 24 tháng tại công trường.'
    const oldNodes = [
      makeDocNode('a1', 'Điều 1. Nghĩa vụ chung', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('c-mov', `1. ${movedSentence}`, 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('c1-2', '2. Bên B bàn giao hồ sơ hoàn công.', 1, { parent_id: 'a1', number_label: '2' }),
      makeDocNode('a2', 'Điều 2. Bảo hành và bảo trì', 2, { node_type: 'ARTICLE', number_label: 'Điều 2' }),
      makeDocNode('c2-1', '1. Thời gian phản hồi sự cố tối đa 4 giờ.', 2, { parent_id: 'a2', number_label: '1' }),
    ]
    const newNodes = [
      makeDocNode('a1', 'Điều 1. Nghĩa vụ chung', 1, { node_type: 'ARTICLE', number_label: 'Điều 1' }),
      makeDocNode('c1-2', '1. Bên B bàn giao hồ sơ hoàn công.', 1, { parent_id: 'a1', number_label: '1' }),
      makeDocNode('a2', 'Điều 2. Bảo hành và bảo trì', 2, { node_type: 'ARTICLE', number_label: 'Điều 2' }),
      makeDocNode('c2-1', '1. Thời gian phản hồi sự cố tối đa 4 giờ.', 2, { parent_id: 'a2', number_label: '1' }),
      makeDocNode('c-mov', `2. ${movedSentence}`, 2, { parent_id: 'a2', number_label: '2' }),
    ]
    const result = reviewResult(oldNodes, newNodes, [
      makeDocAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE' }),
      makeDocAlignment({
        old_node_id: 'c1-2',
        new_node_id: 'c1-2',
        category: 'RENUMBERED',
        change_types: ['RENUMBERED'],
        label_change: { old_label: '2', new_label: '1', old_canonical: '2', new_canonical: '1', old_span: { start: 0, end: 1 }, new_span: { start: 0, end: 1 }, kind: 'RENUMBERED' },
      }),
      makeDocAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE' }),
      makeDocAlignment({ old_node_id: 'c2-1', new_node_id: 'c2-1' }),
      makeDocAlignment({
        old_node_id: 'c-mov',
        new_node_id: 'c-mov',
        category: 'MOVED_AND_MODIFIED',
        change_types: ['MOVED', 'RENUMBERED'],
        parent_status: 'CHANGED',
        parent_changed: true,
        label_change: { old_label: '1', new_label: '2', old_canonical: '1', new_canonical: '2', old_span: { start: 0, end: 1 }, new_span: { start: 0, end: 1 }, kind: 'RENUMBERED' },
      }),
    ])

    const { container } = render(
      <FullDocumentView
        result={result}
        selected={0}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={onJumpToRow}
      />,
    )

    // 1. Only ONE full article.full-clause for c-mov, located at its NEW place (end of Điều 2)
    const movTarget = container.querySelector('#full-clause-4') as HTMLElement
    expect(movTarget).toHaveClass('is-moved')
    expect(movTarget.querySelector('.doc-gutter')?.textContent).toBe('↔')
    const fromBtn = within(movTarget).getByRole('button', { name: 'chuyển từ Điều 1, khoản 1' })
    expect(fromBtn).toBeInTheDocument()

    // 2. At OLD place (inside Điều 1, between a1 and c1-2), a faint yellow 1-line stub points to Điều 2, khoản 2
    const stubEl = container.querySelector('#full-move-stub-4') as HTMLElement
    expect(stubEl).not.toBeNull()
    expect(stubEl.querySelector('.doc-gutter')?.textContent).toBe('↔')
    expect(stubEl.querySelector('.doc-move-stub-preview')?.textContent).toContain(movedSentence)
    const a1El = container.querySelector('#full-clause-0')!
    const c12El = container.querySelector('#full-clause-1')!
    expect(Boolean(a1El.compareDocumentPosition(stubEl) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
    expect(Boolean(stubEl.compareDocumentPosition(c12El) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)

    // 3. Clicking stub's "chuyển đến Điều 2, khoản 2" jumps to target row 4
    const toBtn = within(stubEl).getByRole('button', { name: 'chuyển đến Điều 2, khoản 2' })
    scrollSpy.mockClear()
    await user.click(toBtn)
    expect(onJumpToRow).toHaveBeenCalledWith(4)
    expect(scrollSpy).toHaveBeenCalled()

    // 4. Clicking target's "chuyển từ Điều 1, khoản 1" scrolls back to stub and focuses stub's jump button
    scrollSpy.mockClear()
    await user.click(fromBtn)
    expect(scrollSpy).toHaveBeenCalled()
    expect(toBtn).toHaveFocus()
  })

  it('renders one merged table in Toàn văn with red-struck + green cells, green added row, red deleted row, and yellow moved row', () => {
    const oldLines = ['Hạng mục|Đơn giá', 'Cáp đồng|100', 'Ống thép|80', 'Tủ điện|500']
    const newLines = ['Hạng mục|Đơn giá', 'Tủ điện|500', 'Cáp đồng|125', 'Đầu cốt|30']
    const oldNode = reviewGridNode('tbl-1', oldLines, 'Biểu giá:\n')
    const newNode = reviewGridNode('tbl-1', newLines, 'Biểu giá:\n')
    const oldRows = oldNode.table_grids![0].rows
    const newRows = newNode.table_grids![0].rows

    const tableDiff: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Đơn giá', new_header: 'Đơn giá', status: 'MATCHED' },
      ],
      rows: [
        {
          row_key: 'Tủ điện',
          old_row_index: 3,
          new_row_index: 1,
          old_row_span: oldRows[3].span,
          new_row_span: newRows[1].span,
          status: 'MOVED',
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
          cell_diffs: [],
        },
        {
          row_key: 'Cáp đồng',
          old_row_index: 1,
          new_row_index: 2,
          old_row_span: oldRows[1].span,
          new_row_span: newRows[2].span,
          status: 'MODIFIED',
          review_priority: 'HIGH',
          warnings: [],
          needs_review: false,
          cell_diffs: [{
            col_index_old: 1,
            col_index_new: 1,
            column_header: 'Đơn giá',
            old_span: oldRows[1].cells[1].span,
            new_span: newRows[2].cells[1].span,
            word_changes: [],
            entity_deltas: [],
            review_priority: 'HIGH',
            warnings: [],
            needs_review: false,
          }],
        },
        {
          row_key: 'Ống thép',
          old_row_index: 2,
          new_row_index: null,
          old_row_span: oldRows[2].span,
          new_row_span: null,
          status: 'DELETED',
          review_priority: 'MEDIUM',
          warnings: [],
          needs_review: false,
          cell_diffs: [],
        },
        {
          row_key: 'Đầu cốt',
          old_row_index: null,
          new_row_index: 3,
          old_row_span: null,
          new_row_span: newRows[3].span,
          status: 'ADDED',
          review_priority: 'MEDIUM',
          warnings: [],
          needs_review: false,
          cell_diffs: [],
        },
      ],
      review_priority: 'HIGH',
      warnings: [],
      needs_review: false,
    }

    const result = reviewResult([oldNode], [newNode], [
      makeDocAlignment({ old_node_id: 'tbl-1', new_node_id: 'tbl-1', category: 'MODIFIED', table_diffs: [tableDiff] }),
    ])
    const { container } = renderDocument(result)

    // Strictly ONE table, zero summary prose clutter, zero inline arrows inside cells
    const tables = screen.getAllByRole('table')
    expect(tables).toHaveLength(1)
    const tbl = tables[0]
    expect(container.querySelector('.table-summary-line')).toBeNull()
    expect(tbl.querySelector('.inline-arrow')).toBeNull()

    // Moved row = yellow (.table-row-moved)
    expect(within(tbl).getByRole('row', { name: /Tủ điện/ })).toHaveClass('table-row-moved')

    // Modified cell = old struck red (<del>100</del>) + new green (<ins>125</ins>) side by side
    const modRow = within(tbl).getByRole('row', { name: /Cáp đồng/ })
    expect(modRow.querySelector('del')?.textContent).toBe('100')
    expect(modRow.querySelector('ins')?.textContent).toBe('125')

    // Deleted row = whole row red (.table-row-deleted) with <del>
    const delRow = within(tbl).getByRole('row', { name: /Ống thép/ })
    expect(delRow).toHaveClass('table-row-deleted')
    expect(Array.from(delRow.querySelectorAll('del'), (el) => el.textContent)).toEqual(['Ống thép', '80'])

    // Added row = whole row green (.table-row-added) with <ins>
    const addRow = within(tbl).getByRole('row', { name: /Đầu cốt/ })
    expect(addRow).toHaveClass('table-row-added')
    expect(Array.from(addRow.querySelectorAll('ins'), (el) => el.textContent)).toEqual(['Đầu cốt', '30'])
  })

  it('collapses long unchanged runs to "… N đoạn không đổi" keeping 2 context paragraphs and toggles "Chỉ hiện chỗ thay đổi"', async () => {
    const user = userEvent.setup()
    // 12 clauses: index 5 is MODIFIED; 0..4 and 6..11 are UNCHANGED.
    // Context of 2 around index 5 keeps 3, 4 and 6, 7 visible -> collapses 0..2 (3 đoạn) and 8..11 (4 đoạn)!
    const oldNodes: CompactNode[] = []
    const newNodes: CompactNode[] = []
    const alignments: AlignmentRow[] = []
    for (let i = 0; i < 12; i += 1) {
      const id = `ctx-${i}`
      const oldTxt = `Đoạn văn số ${i} nội dung gốc.`
      const newTxt = i === 5 ? `Đoạn văn số ${i} nội dung mới.` : oldTxt
      oldNodes.push(makeDocNode(id, oldTxt, i < 6 ? 1 : 2))
      newNodes.push(makeDocNode(id, newTxt, i < 6 ? 1 : 2))
      const off = cpLen(`Đoạn văn số ${i} nội dung `)
      alignments.push(makeDocAlignment({
        old_node_id: id,
        new_node_id: id,
        category: i === 5 ? 'MODIFIED' : 'UNCHANGED',
        change_types: i === 5 ? ['CONTENT_MODIFIED'] : [],
        word_changes: i === 5 ? [{ type: 'replace', old_span: { start: off, end: off + 3 }, new_span: { start: off, end: off + 3 } }] : [],
      }))
    }
    const result = reviewResult(oldNodes, newNodes, alignments)
    renderDocument(result, 5)

    // Collapsed runs: 0..2 ("… 3 đoạn không đổi") and 8..11 ("… 4 đoạn không đổi")
    const btn3 = screen.getByRole('button', { name: '… 3 đoạn không đổi' })
    const btn4 = screen.getByRole('button', { name: '… 4 đoạn không đổi' })
    expect(btn3).toBeInTheDocument()
    expect(btn4).toBeInTheDocument()

    // Context paragraphs 3, 4 and 6, 7 are visible; 0, 1, 2 and 8, 9, 10, 11 are collapsed
    for (const visibleIdx of [3, 4, 6, 7]) {
      expect(screen.getByText(`Đoạn văn số ${visibleIdx} nội dung gốc.`)).toBeInTheDocument()
    }
    for (const hiddenIdx of [0, 2, 8, 11]) {
      expect(screen.queryByText(`Đoạn văn số ${hiddenIdx} nội dung gốc.`)).toBeNull()
    }

    // Expanding first collapsed run reveals 0, 1, 2 while keeping 8..11 collapsed
    await user.click(btn3)
    for (const expandedIdx of [0, 1, 2]) {
      expect(screen.getByText(`Đoạn văn số ${expandedIdx} nội dung gốc.`)).toBeInTheDocument()
    }
    expect(screen.queryByText('Đoạn văn số 9 nội dung gốc.')).toBeNull()

    // Toggling "Chỉ hiện chỗ thay đổi" hides all unchanged paragraphs and shows only changed index 5
    const switchBtn = screen.getByRole('switch', { name: 'Chỉ hiện chỗ thay đổi' })
    await user.click(switchBtn)
    expect(switchBtn).toHaveAttribute('aria-checked', 'true')
    expect(screen.queryByText('Đoạn văn số 3 nội dung gốc.')).toBeNull()
    expect(screen.queryByText('Đoạn văn số 0 nội dung gốc.')).toBeNull()
    expect(screen.getByText('gốc')).toBeInTheDocument()
    expect(screen.getByText('mới')).toBeInTheDocument()

    // Turning switch off restores context + previously expanded run
    await user.click(switchBtn)
    expect(screen.getByText('Đoạn văn số 3 nội dung gốc.')).toBeInTheDocument()
    expect(screen.getByText('Đoạn văn số 0 nội dung gốc.')).toBeInTheDocument()
  })

  it('property-style: never loses or invents a single old or new character across 25 generated multi-page fixtures', () => {
    let seed = 0x5eed2026
    const nextRand = () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
      return seed / 0x100000000
    }
    const pick = <T,>(arr: readonly T[]): T => arr[Math.floor(nextRand() * arr.length)]

    const sampleTokens = ['thanh toán', 'bảo hành', 'nghiệm thu', '📄 điều khoản', 'đo\u0302\u0300ng', '150.000', '30 ngày', '👨‍⚖️ bên A']

    for (let run = 0; run < 25; run += 1) {
      const count = 6 + Math.floor(nextRand() * 14)
      const oldNodes: CompactNode[] = []
      const newNodes: CompactNode[] = []
      const alignments: AlignmentRow[] = []
      let page = 1

      // Generate diverse operations including moved pairs, split moves, fallbacks, orphans, deletes, adds, modifies, unchanged runs
      const pendingNewTail: CompactNode[] = []

      for (let i = 0; i < count; i += 1) {
        if (i > 0 && nextRand() < 0.28) page += 1
        const kind = pick(['unchanged', 'unchanged', 'modified', 'deleted', 'added', 'moved', 'fallback', 'orphan-old', 'orphan-new'] as const)
        const id = `r${run}-n${i}`
        const w1 = pick(sampleTokens)
        const w2 = pick(sampleTokens)

        if (kind === 'unchanged') {
          const text = `${i + 1}. Khoản giữ nguyên ${w1} tại trang ${page}.`
          oldNodes.push(makeDocNode(id, text, page, { number_label: String(i + 1) }))
          newNodes.push(makeDocNode(id, text, page, { number_label: String(i + 1) }))
          alignments.push(makeDocAlignment({ old_node_id: id, new_node_id: id, category: 'UNCHANGED' }))
        } else if (kind === 'deleted') {
          const text = `${i + 1}. Khoản bị xoá ${w1} (${w2}).`
          oldNodes.push(makeDocNode(id, text, page, { number_label: String(i + 1) }))
          alignments.push(makeDocAlignment({ old_node_id: id, new_node_id: null, category: 'DELETED', change_types: ['DELETED'] }))
        } else if (kind === 'added') {
          const text = `${i + 1}. Khoản bổ sung ${w2} mới.`
          newNodes.push(makeDocNode(id, text, page, { number_label: String(i + 1) }))
          alignments.push(makeDocAlignment({ old_node_id: null, new_node_id: id, category: 'ADDED', change_types: ['ADDED'] }))
        } else if (kind === 'modified') {
          const prefix = `${i + 1}. Mức phí ${w1} là `
          const oldMid = '100 triệu'
          const newMid = `250 triệu ${w2}`
          const suffix = ' theo hợp đồng.'
          const oldTxt = prefix + oldMid + suffix
          const newTxt = prefix + newMid + suffix
          const s = cpLen(prefix)
          oldNodes.push(makeDocNode(id, oldTxt, page, { number_label: String(i + 1) }))
          newNodes.push(makeDocNode(id, newTxt, page, { number_label: String(i + 1) }))
          alignments.push(makeDocAlignment({
            old_node_id: id,
            new_node_id: id,
            category: 'MODIFIED',
            change_types: ['CONTENT_MODIFIED'],
            word_changes: [{ type: 'replace', old_span: { start: s, end: s + cpLen(oldMid) }, new_span: { start: s, end: s + cpLen(newMid) } }],
          }))
        } else if (kind === 'moved') {
          const oldTxt = `${i + 1}. Nội dung chuyển chỗ ${w1}.`
          const newTxt = `9${i}. Nội dung chuyển chỗ ${w1}.`
          oldNodes.push(makeDocNode(id, oldTxt, page, { number_label: String(i + 1) }))
          alignments.push(makeDocAlignment({
            old_node_id: id,
            new_node_id: id,
            category: 'MOVED_AND_MODIFIED',
            change_types: ['MOVED', 'RENUMBERED'],
            label_change: {
              old_label: String(i + 1),
              new_label: `9${i}`,
              old_canonical: String(i + 1),
              new_canonical: `9${i}`,
              old_span: { start: 0, end: cpLen(String(i + 1)) },
              new_span: { start: 0, end: cpLen(`9${i}`) },
              kind: 'RENUMBERED',
            },
          }))
          pendingNewTail.push(makeDocNode(id, newTxt, page + 1, { number_label: `9${i}` }))
        } else if (kind === 'fallback') {
          // Modified without word_changes -> triggers full two-version fallback
          oldNodes.push(makeDocNode(id, `${i + 1}. Bản cũ thiếu span ${w1}.`, page))
          newNodes.push(makeDocNode(id, `${i + 1}. Bản mới thiếu span ${w2}.`, page))
          alignments.push(makeDocAlignment({ old_node_id: id, new_node_id: id, category: 'MODIFIED', change_types: ['CONTENT_MODIFIED'], word_changes: [] }))
        } else if (kind === 'orphan-old') {
          oldNodes.push(makeDocNode(id, `${i + 1}. Mục cũ chưa đối chiếu ${w1}.`, page))
        } else {
          newNodes.push(makeDocNode(id, `${i + 1}. Mục mới chưa đối chiếu ${w2}.`, page))
        }
      }

      for (const node of pendingNewTail) {
        newNodes.push(node)
      }

      const fixture = reviewResult(oldNodes, newNodes, alignments)
      const entries = buildFullDocumentEntries(fixture)
      const initialStream = groupFullDocumentStream(entries)

      // Every collapsed range in initialStream must contain strictly unchanged identical old/new text
      for (const item of initialStream) {
        if (item.kind === 'collapsed') {
          for (let k = item.startIndex; k < item.endIndex; k += 1) {
            expect(entries[k].collapsible).toBe(true)
            expect(entries[k].oldNode?.own_text).toBe(entries[k].newNode?.own_text)
          }
        }
      }

      // Full completeness & exact character order check across all old and new nodes
      assertFullDocumentCompletenessAndOrder(fixture)
    }
  })
})

it('keeps word marks in Toàn văn when a clause also holds an irregular table', () => {
  // A report chapter parsed as one block: prose edits plus a table the server refused.
  const oldText = 'Bảng 4.1 dùng Chrome 157 thật.\nA B C\nD E\nKết quả 68.'
  const newText = 'Bảng 4.1 dùng Chrome 157 và 158 thật.\nA B C\nD E\nKết quả 69.'
  const row = makeDocAlignment({
    category: 'MODIFIED',
    change_types: ['CONTENT_MODIFIED'],
    word_changes: [
      { type: 'insert', old_span: null, new_span: { start: 25, end: 31 }, old_anchor: 25 },
      { type: 'replace', old_span: { start: 49, end: 51 }, new_span: { start: 56, end: 58 } },
    ],
    table_diffs: [{
      table_index: 0,
      table_status: 'REFUSED_IRREGULAR',
      has_header: false,
      key_columns: [],
      columns: [],
      rows: [],
      review_priority: 'HIGH',
      warnings: ['IRREGULAR_TABLE_STRUCTURE'],
      needs_review: true,
    }],
  })
  const base = makeResult()
  const result = makeResult({
    old_document: { ...base.old_document, nodes: [makeDocNode('n1', oldText)] },
    new_document: { ...base.new_document, nodes: [makeDocNode('n1', newText)] },
    alignments: [row],
  })

  const [entry] = buildFullDocumentEntries(result)
  expect(entry.textDiff.status).toBe('ready')
  expect(entry.tableNotes.length).toBeGreaterThan(0)

  const { container } = render(
    <FullDocumentView
      result={result}
      selected={0}
      onSelectClause={() => {}}
      onScrollActiveClause={() => {}}
      onJumpToRow={() => {}}
    />,
  )
  expect(container).not.toHaveTextContent(FULL_DOCUMENT_FALLBACK)
  expect([...container.querySelectorAll('ins')].map((el) => el.textContent)).toEqual(['và 158 ', '69'])
  expect([...container.querySelectorAll('del')].map((el) => el.textContent)).toEqual(['68'])
  for (const note of entry.tableNotes) expect(container).toHaveTextContent(note)
})
