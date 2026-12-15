import { useState } from 'react'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { compareText } from './api'
import App from './App'
import { FullDocumentView } from './components/FullDocumentView'
import { InlineDiffView } from './components/InlineDiffView'
import { StructuralTree } from './components/StructuralTree'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, MovedTextLink, StructuredResult } from './types'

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

describe('GITDIFF-F2 root-cause regressions', () => {
  it('Probe 1 (P2): splits a combined deletion "Bảo hành. Phí cũ." so ONLY the explicit move span "Bảo hành." is moved and "Phí cũ." stays deleted', () => {
    const oldText = 'Mở đầu. Bảo hành. Phí cũ.'
    const newText = 'Mở đầu.'
    const dstText = 'Điều đích. Bảo hành.'
    const oldNode = makeDocNode('c1', oldText, 1, { number_label: '1' })
    const newNode = makeDocNode('c1', newText, 1, { number_label: '1' })
    const dstOldNode = makeDocNode('c2', 'Điều đích.', 1, { number_label: '2' })
    const dstNewNode = makeDocNode('c2', dstText, 1, { number_label: '2' })

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [oldNode, dstOldNode] },
      new_document: { ...base.new_document, nodes: [newNode, dstNewNode] },
      relations: [{
        relation_id: 'rel-pmove-del',
        relation_type: 'PARAGRAPH_MOVE',
        members: [
          { side: 'old', node_id: 'c1', role: 'PARAGRAPH_UNIT', span: { start: 8, end: 17 } },
          { side: 'new', node_id: 'c2', role: 'PARAGRAPH_UNIT', span: { start: 11, end: 20 } },
        ],
        evidence: [],
        confidence: 0.95,
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
      alignments: [
        makeDocAlignment({
          old_node_id: 'c1',
          new_node_id: 'c1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-pmove-del'],
          word_changes: [{ type: 'delete', old_span: { start: 7, end: 25 }, new_span: null, new_anchor: 7 }],
        }),
        makeDocAlignment({
          old_node_id: 'c2',
          new_node_id: 'c2',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-pmove-del'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 10, end: 20 }, old_anchor: 10 }],
        }),
      ],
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
    const clause0 = container.querySelector('#full-clause-0') as HTMLElement
    const movedSrcEls = Array.from(clause0.querySelectorAll('[data-diff="moved-source"]'))
    const deletedEls = Array.from(clause0.querySelectorAll('[data-diff="deleted"]'))
    expect(movedSrcEls.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(movedSrcEls.some((el) => el.textContent?.includes('Phí cũ.'))).toBe(false)
    expect(deletedEls.some((el) => el.textContent?.includes('Phí cũ.'))).toBe(true)
    cleanup()

    const { container: inlineContainer } = render(
      <InlineDiffView result={payload} row={payload.alignments[0]} />,
    )
    const inlineMovedDels = Array.from(inlineContainer.querySelectorAll('[data-diff="deleted"][data-moved="true"]'))
    const inlinePlainDels = Array.from(inlineContainer.querySelectorAll('[data-diff="deleted"]:not([data-moved="true"])'))
    expect(inlineMovedDels.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(inlineMovedDels.some((el) => el.textContent?.includes('Phí cũ.'))).toBe(false)
    expect(inlinePlainDels.some((el) => el.textContent?.includes('Phí cũ.'))).toBe(true)
  })

  it('Probe 2 (P2): splits a combined insertion "Bảo hành. Phí mới." so ONLY the explicit move span "Bảo hành." is moved and adjacent "Phí mới." stays added', () => {
    const oldText = 'Mở đầu.'
    const newText = 'Mở đầu. Bảo hành. Phí mới.'
    const srcOldNode = makeDocNode('c-src', '1. Bảo hành.', 1, { number_label: '1' })
    const oldNode = makeDocNode('c-dst', oldText, 1, { number_label: '2' })
    const newNode = makeDocNode('c-dst', newText, 1, { number_label: '2' })

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [srcOldNode, oldNode] },
      new_document: { ...base.new_document, nodes: [newNode] },
      relations: [{
        relation_id: 'rel-pmove-ins',
        relation_type: 'PARAGRAPH_MOVE',
        members: [
          { side: 'old', node_id: 'c-src', role: 'PARAGRAPH_UNIT', span: { start: 3, end: 12 } },
          { side: 'new', node_id: 'c-dst', role: 'PARAGRAPH_UNIT', span: { start: 8, end: 17 } },
        ],
        evidence: [],
        confidence: 0.95,
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
      alignments: [
        makeDocAlignment({
          old_node_id: 'c-src',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          relation_ids: ['rel-pmove-ins'],
        }),
        makeDocAlignment({
          old_node_id: 'c-dst',
          new_node_id: 'c-dst',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-pmove-ins'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 7, end: 26 }, old_anchor: 7 }],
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
    const dstClause = container.querySelector('#full-clause-1') as HTMLElement
    const movedEls = Array.from(dstClause.querySelectorAll('[data-diff="moved"]'))
    const addedEls = Array.from(dstClause.querySelectorAll('[data-diff="added"]'))
    expect(movedEls.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(movedEls.some((el) => el.textContent?.includes('Phí mới.'))).toBe(false)
    expect(addedEls.some((el) => el.textContent?.includes('Phí mới.'))).toBe(true)
    cleanup()

    const { container: inlineContainer } = render(
      <InlineDiffView result={payload} row={payload.alignments[1]} />,
    )
    const inlineMovedAdds = Array.from(inlineContainer.querySelectorAll('[data-diff="added"][data-moved="true"]'))
    const inlinePlainAdds = Array.from(inlineContainer.querySelectorAll('[data-diff="added"]:not([data-moved="true"])'))
    expect(inlineMovedAdds.some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(inlineMovedAdds.some((el) => el.textContent?.includes('Phí mới.'))).toBe(false)
    expect(inlinePlainAdds.some((el) => el.textContent?.includes('Phí mới.'))).toBe(true)
  })

  it('Probe 3 (P2): moving short "Bảo hành." out of "Phí cũ. Bảo hành." labels "Bảo hành." symmetrically at both source and destination via MovedTextLink exact spans while keeping "Phí cũ." deleted', () => {
    const srcText = 'Phí cũ. Bảo hành.'
    const dstOldText = 'Thanh toán đúng hạn theo hợp đồng chính.'
    const dstNewText = 'Thanh toán đúng hạn theo hợp đồng chính. Bảo hành. Phí mới.'
    const srcNode = makeDocNode('src-short', srcText, 1, { number_label: '1' })
    const dstOldNode = makeDocNode('dst-long', dstOldText, 1, { number_label: '2' })
    const dstNewNode = makeDocNode('dst-long', dstNewText, 1, { number_label: '2' })

    const exactLink: MovedTextLink = {
      from_node_id: 'src-short',
      to_node_id: 'dst-long',
      similarity: 1.0,
      from_start: 8,
      from_end: 17,
      to_start: 41,
      to_end: 50,
    }

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [srcNode, dstOldNode] },
      new_document: { ...base.new_document, nodes: [dstNewNode] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'src-short',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [exactLink],
        }),
        makeDocAlignment({
          old_node_id: 'dst-long',
          new_node_id: 'dst-long',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 40, end: 59 }, old_anchor: 40 }],
          moved_text: [exactLink],
        }),
      ],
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

    const srcClause = container.querySelector('#full-clause-0') as HTMLElement
    const dstClause = container.querySelector('#full-clause-1') as HTMLElement

    // Source: "Phí cũ." stays deleted; ONLY "Bảo hành." is moved-source
    expect(Array.from(srcClause.querySelectorAll('[data-diff="deleted"]')).some((el) => el.textContent?.includes('Phí cũ.'))).toBe(true)
    expect(Array.from(srcClause.querySelectorAll('[data-diff="moved-source"]')).some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(Array.from(srcClause.querySelectorAll('[data-diff="moved-source"]')).some((el) => el.textContent?.includes('Phí cũ.'))).toBe(false)

    // Destination: ONLY "Bảo hành." is moved; "Phí mới." stays added
    expect(Array.from(dstClause.querySelectorAll('[data-diff="moved"]')).some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(Array.from(dstClause.querySelectorAll('[data-diff="moved"]')).some((el) => el.textContent?.includes('Phí mới.'))).toBe(false)
    expect(Array.from(dstClause.querySelectorAll('[data-diff="added"]')).some((el) => el.textContent?.includes('Phí mới.'))).toBe(true)
    cleanup()

    // Gộp mode: symmetric exact-span move labels on both source and destination
    const { container: srcInline } = render(<InlineDiffView result={payload} row={payload.alignments[0]} />)
    expect(Array.from(srcInline.querySelectorAll('[data-diff="deleted"][data-moved="true"]')).some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(Array.from(srcInline.querySelectorAll('[data-diff="deleted"][data-moved="true"]')).some((el) => el.textContent?.includes('Phí cũ.'))).toBe(false)
    expect(Array.from(srcInline.querySelectorAll('[data-diff="deleted"]:not([data-moved="true"])')).some((el) => el.textContent?.includes('Phí cũ.'))).toBe(true)
    cleanup()

    const { container: dstInline } = render(<InlineDiffView result={payload} row={payload.alignments[1]} />)
    expect(Array.from(dstInline.querySelectorAll('[data-diff="added"][data-moved="true"]')).some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(Array.from(dstInline.querySelectorAll('[data-diff="added"]:not([data-moved="true"])')).some((el) => el.textContent?.includes('Phí mới.'))).toBe(true)
  })

  it('Probe 4 (P2): never relabels deleted or added text as moved when MovedTextLink spans are absent, while keeping move links and validating API spans', async () => {
    const srcNode = makeDocNode('src-nospan', '1. Bảo hành thiết bị trong 15 ngày.', 1, { number_label: '1' })
    const dstOld = makeDocNode('dst-mod', '2. Thanh toán đúng hạn.', 1, { number_label: '2' })
    const dstNew = makeDocNode('dst-mod', '2. Thanh toán đúng hạn. Bảo hành thiết bị trong 20 ngày.', 1, { number_label: '2' })
    const addedNew = makeDocNode('dst-add', '3. Bảo hành thiết bị trong 20 ngày.', 1, { number_label: '3' })

    const linkMod: MovedTextLink = { from_node_id: 'src-nospan', to_node_id: 'dst-mod', similarity: 0.91 }
    const linkAdd: MovedTextLink = {
      from_node_id: 'src-nospan',
      to_node_id: 'dst-add',
      similarity: 0.91,
      from_start: null,
      from_end: null,
      to_start: null,
      to_end: null,
    }

    const base = makeResult()
    const payload = makeResult({
      old_document: { ...base.old_document, nodes: [srcNode, dstOld] },
      new_document: { ...base.new_document, nodes: [dstNew, addedNew] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'src-nospan',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          moved_text: [linkMod, linkAdd],
        }),
        makeDocAlignment({
          old_node_id: 'dst-mod',
          new_node_id: 'dst-mod',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: 23, end: cpLen(dstNew.own_text) }, old_anchor: 23 }],
          moved_text: [linkMod],
        }),
        makeDocAlignment({
          old_node_id: null,
          new_node_id: 'dst-add',
          category: 'ADDED',
          change_types: ['ADDED'],
          moved_text: [linkAdd],
        }),
      ],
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

    // Zero text segments relabeled as moved anywhere when spans are absent
    expect(container.querySelectorAll('[data-diff="moved"], [data-diff="moved-source"]')).toHaveLength(0)

    const clause0 = container.querySelector('#full-clause-0') as HTMLElement
    const clause1 = container.querySelector('#full-clause-1') as HTMLElement
    const clause2 = container.querySelector('#full-clause-2') as HTMLElement
    expect(clause0.querySelector('[data-diff="deleted"]')?.textContent).toContain('Bảo hành thiết bị trong 15 ngày.')
    expect(within(clause0).getByRole('button', { name: 'chuyển đến Khoản 2' })).toBeInTheDocument()
    expect(clause1.querySelector('[data-diff="added"]')?.textContent).toContain('Bảo hành thiết bị trong 20 ngày.')
    expect(within(clause1).getByRole('button', { name: 'chuyển từ Khoản 1' })).toBeInTheDocument()
    expect(clause2.querySelector('[data-diff="added"]')?.textContent).toContain('3. Bảo hành thiết bị trong 20 ngày.')
    expect(within(clause2).getByRole('button', { name: 'chuyển từ Khoản 1' })).toBeInTheDocument()
    cleanup()

    // Gộp mode also keeps deleted/added without data-moved="true" while showing move banners
    const { container: inlineDel } = render(<InlineDiffView result={payload} row={payload.alignments[0]} />)
    expect(inlineDel.querySelectorAll('[data-moved="true"]')).toHaveLength(0)
    expect(within(inlineDel).getByText('Đã chuyển sang Khoản 2')).toBeInTheDocument()
    expect(within(inlineDel).getByText('Đã chuyển sang Khoản 3')).toBeInTheDocument()
    cleanup()

    // API validation rejects malformed partial/inverted span fields on MovedTextLink
    for (const invalidPatch of [
      { from_start: 0, from_end: 5 },
      { from_start: 5, from_end: 5, to_start: 0, to_end: 5 },
      { from_start: 0, from_end: 5, to_start: 8, to_end: 4 },
      { from_start: -1, from_end: 5, to_start: 0, to_end: 5 },
    ]) {
      const badPayload = structuredClone(payload)
      Object.assign(badPayload.alignments[0].moved_text![0], invalidPatch)
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(badPayload), { status: 200 })))
      await expect(compareText('a', 'b')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    }
  })

  it('Probe 8 (P2 replace + P3 mode switch from unaligned-only active review filter): splits partial move inside a replace op and clears unaligned-only review filter cleanly when switching to Song song', async () => {
    // 1. Replace op where old "Phí cũ. Bảo hành." is replaced by new "Phí mới." while "Bảo hành." moved out
    const oldNode = makeDocNode('c-rep', 'Phí cũ. Bảo hành.', 1, { number_label: '1' })
    const newNode = makeDocNode('c-rep', 'Phí mới.', 1, { number_label: '1' })
    const dstNode = makeDocNode('c-dst', 'Bảo hành.', 1, { number_label: '2' })
    const base = makeResult()
    const replacePayload = makeResult({
      old_document: { ...base.old_document, nodes: [oldNode] },
      new_document: { ...base.new_document, nodes: [newNode, dstNode] },
      relations: [{
        relation_id: 'rel-rep-move',
        relation_type: 'PARAGRAPH_MOVE',
        members: [
          { side: 'old', node_id: 'c-rep', role: 'PARAGRAPH_UNIT', span: { start: 8, end: 17 } },
          { side: 'new', node_id: 'c-dst', role: 'PARAGRAPH_UNIT', span: { start: 0, end: 9 } },
        ],
        evidence: [],
        confidence: 0.95,
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
      alignments: [
        makeDocAlignment({
          old_node_id: 'c-rep',
          new_node_id: 'c-rep',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-rep-move'],
          word_changes: [{ type: 'replace', old_span: { start: 0, end: 17 }, new_span: { start: 0, end: 8 } }],
        }),
        makeDocAlignment({
          old_node_id: null,
          new_node_id: 'c-dst',
          category: 'ADDED',
          change_types: ['ADDED'],
          relation_ids: ['rel-rep-move'],
        }),
      ],
    })

    const { container: repDoc } = render(
      <FullDocumentView
        result={replacePayload}
        selected={0}
        onSelectClause={vi.fn()}
        onScrollActiveClause={vi.fn()}
        onJumpToRow={vi.fn()}
      />,
    )
    const c0 = repDoc.querySelector('#full-clause-0') as HTMLElement
    expect(Array.from(c0.querySelectorAll('[data-diff="deleted"]')).some((el) => el.textContent?.includes('Phí cũ.'))).toBe(true)
    expect(Array.from(c0.querySelectorAll('[data-diff="moved-source"]')).some((el) => el.textContent?.includes('Bảo hành.'))).toBe(true)
    expect(Array.from(c0.querySelectorAll('[data-diff="added"]')).some((el) => el.textContent?.includes('Phí mới.'))).toBe(true)
    cleanup()

    // 2. Active review filter in Toàn văn on an unaligned-only review result -> switching to Song song resets filter so tree is non-empty and selected
    const aligned = makeDocNode('a-only', '1. Khoản giữ nguyên.', 1, { number_label: '1' })
    const orphan = makeDocNode('o-only', '2. Mục chưa ghép.', 1, { number_label: '2' })
    const unalignedOnlyPayload = makeResult({
      needs_review: false,
      warnings: [],
      old_document: { ...base.old_document, needs_review: false, warnings: [], page_warnings: [], nodes: [aligned, orphan] },
      new_document: { ...base.new_document, needs_review: false, warnings: [], page_warnings: [], nodes: [aligned] },
      alignments: [makeDocAlignment({ old_node_id: 'a-only', new_node_id: 'a-only', category: 'UNCHANGED' })],
    })

    const { user, container } = await submitAndOpen(unalignedOnlyPayload)
    const summary = screen.getByLabelText('Tổng hợp trạng thái kết quả')
    await user.click(within(summary).getByRole('button', { name: /Cần xem lại\s*1/ }))
    const orphanTreeItem = screen.getByRole('treeitem', { name: /Chưa có đối chiếu/ })
    expect(orphanTreeItem).toHaveAttribute('aria-selected', 'true')
    expect(container.querySelector('.tree-empty-filter')).toBeNull()
    expect(container.querySelector('.diff-pane.old')?.textContent).toContain('2. Mục chưa ghép.')

    // Clearing the review filter restores all tree items and displays aligned clause cleanly
    await user.click(within(summary).getByRole('button', { name: /Cần xem lại\s*1/ }))
    const allItems = screen.getAllByRole('treeitem')
    expect(allItems).toHaveLength(2)
    await user.click(within(allItems[0]).getByRole('button'))
    expect(allItems[0]).toHaveAttribute('aria-selected', 'true')
    expect(container.querySelector('.diff-pane.new')?.textContent).toContain('1. Khoản giữ nguyên.')
  })

  it('Probe 5 (P3): keeps tree and panes synchronized on the same review item when switching modes with the review filter active after selecting an unaligned node', async () => {
    const old0 = makeDocNode('a0', '1. Khoản sửa nhỏ không cần review.', 1, { number_label: '1' })
    const new0 = makeDocNode('a0', '1. Khoản sửa câu chữ không cần review.', 1, { number_label: '1' })
    const old1 = makeDocNode('a1', '2. Mức phạt chậm tiến độ là 5%.', 1, { number_label: '2' })
    const new1 = makeDocNode('a1', '2. Mức phạt chậm tiến độ là 15%.', 1, { number_label: '2' })
    const orphan = makeDocNode('orphan-1', '3. Điều khoản cũ chưa đối chiếu.', 1, { number_label: '3' })

    const base = makeResult()
    const payload = makeResult({
      needs_review: true,
      warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
      old_document: { ...base.old_document, nodes: [old0, old1, orphan] },
      new_document: { ...base.new_document, nodes: [new0, new1] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'a0',
          new_node_id: 'a0',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 13, end: 16 }, new_span: { start: 13, end: 20 } }],
          needs_review: false,
          review_priority: 'LOW',
          warnings: [],
          review_reasons: [],
        }),
        makeDocAlignment({
          old_node_id: 'a1',
          new_node_id: 'a1',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          word_changes: [{ type: 'replace', old_span: { start: 28, end: 30 }, new_span: { start: 28, end: 31 } }],
          needs_review: true,
          review_priority: 'HIGH',
          warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
          review_reasons: ['UNEXPLAINED_NUMBER_CHANGE'],
        }),
      ],
    })

    const { user, container } = await submitAndOpen(payload)
    const summary = screen.getByLabelText('Tổng hợp trạng thái kết quả')
    await user.click(within(summary).getByRole('button', { name: /Cần xem lại\s*2/ }))

    // Select the unaligned item under active review filter in Song song
    const orphanItem = screen.getByRole('treeitem', { name: /Chưa có đối chiếu/ })
    await user.click(within(orphanItem).getByRole('button'))
    expect(orphanItem).toHaveAttribute('aria-selected', 'true')
    expect(container.querySelector('.diff-pane.old')?.textContent).toContain('3. Điều khoản cũ chưa đối chiếu.')

    // Switch back to the aligned review item (Mức phạt 15%) -> tree and panes stay synchronized
    const sbsTreeItems = screen.getAllByRole('treeitem')
    expect(sbsTreeItems).toHaveLength(2)
    await user.click(within(sbsTreeItems[0]).getByRole('button'))
    expect(sbsTreeItems[0]).toHaveAttribute('aria-selected', 'true')
    expect(container.querySelector('.diff-pane.new')?.textContent).toContain('2. Mức phạt chậm tiến độ là 15%.')
    expect(container.querySelector('.diff-pane.new')?.textContent).not.toContain('Khoản sửa câu chữ không cần review.')
  })

  it('Probe 6 (P3): makes an unaligned-only review item reachable from "Cần xem lại 1" in Song song and Gộp without opening an empty tree', async () => {
    const aligned = makeDocNode('a1', '1. Khoản giữ nguyên hoàn toàn.', 1, { number_label: '1' })
    const orphan = makeDocNode('o-only', '2. Mục cũ duy nhất cần xem lại.', 1, { number_label: '2' })

    const base = makeResult()
    const payload = makeResult({
      needs_review: false,
      warnings: [],
      old_document: { ...base.old_document, needs_review: false, warnings: [], page_warnings: [], nodes: [aligned, orphan] },
      new_document: { ...base.new_document, needs_review: false, warnings: [], page_warnings: [], nodes: [aligned] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'a1',
          new_node_id: 'a1',
          category: 'UNCHANGED',
          needs_review: false,
          warnings: [],
          review_reasons: [],
        }),
      ],
    })

    const { user, container } = await submitAndOpen(payload)
    expect(screen.getByRole('button', { name: 'Song song' })).toHaveAttribute('aria-pressed', 'true')

    const summary = screen.getByLabelText('Tổng hợp trạng thái kết quả')
    await user.click(within(summary).getByRole('button', { name: /Cần xem lại\s*1/ }))

    expect(container.querySelector('.tree-empty-filter')).toBeNull()
    const itemsFromSbs = screen.getAllByRole('treeitem')
    expect(itemsFromSbs).toHaveLength(1)
    expect(itemsFromSbs[0]).toHaveTextContent(/Chưa có đối chiếu/)
    expect(itemsFromSbs[0]).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('2. Mục cũ duy nhất cần xem lại.')).toBeInTheDocument()
  })

  it('Probe 7 (Finding #2 unaligned warning): renders specific warnings on unaligned nodes in Toàn văn instead of returning early', async () => {
    const aligned = makeDocNode('a1', '1. Khoản đã ghép bình thường.', 1, { number_label: '1' })
    const warnedOrphan = makeDocNode('orphan-warn', '2. Mục chưa ghép có cảnh báo riêng.', 1, {
      number_label: '2',
      warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
    })
    const plainOrphan = makeDocNode('orphan-plain', '3. Mục chưa ghép không có mã cảnh báo riêng.', 1, {
      number_label: '3',
      warnings: [],
    })

    const base = makeResult()
    const payload = makeResult({
      needs_review: true,
      warnings: [],
      old_document: { ...base.old_document, needs_review: true, warnings: [], page_warnings: [], nodes: [aligned, warnedOrphan, plainOrphan] },
      new_document: { ...base.new_document, needs_review: false, warnings: [], page_warnings: [], nodes: [aligned] },
      alignments: [
        makeDocAlignment({
          old_node_id: 'a1',
          new_node_id: 'a1',
          category: 'UNCHANGED',
        }),
      ],
    })

    const { container } = render(
      <FullDocumentView result={payload} selected={0} onSelectClause={vi.fn()} onScrollActiveClause={vi.fn()} onJumpToRow={vi.fn()} />,
    )
    const unalignedClauses = Array.from(container.querySelectorAll<HTMLElement>('article.full-clause.is-unaligned'))
    expect(unalignedClauses).toHaveLength(2)

    const warnedCard = unalignedClauses.find((el) => el.textContent?.includes('2. Mục chưa ghép có cảnh báo riêng.'))!
    const plainCard = unalignedClauses.find((el) => el.textContent?.includes('3. Mục chưa ghép không có mã cảnh báo riêng.'))!

    expect(within(warnedCard).getByText('Số liệu thay đổi chưa được giải thích')).toBeInTheDocument()
    // Plain unaligned card keeps its fallback alert without duplicating generic warning pills
    expect(plainCard.querySelector('.doc-clause-warnings')).toBeNull()
    cleanup()

    // Also verify specific unaligned node warning renders in Song song
    const { user } = await submitAndOpen(payload)
    const warnedTreeItem = screen.getAllByRole('treeitem').find((el) => el.textContent?.includes('Khoản 2'))!
    await user.click(within(warnedTreeItem).getByRole('button'))
    expect(screen.getByText('Số liệu thay đổi chưa được giải thích')).toBeInTheDocument()
  })
})

it.each(['click', 'scroll'])('keeps the review clause selected after a document %s over a hidden tree item', async (action) => {
  const base = makeResult()
  const nodes = [makeDocNode('review', 'Khoản cần kiểm tra.'), makeDocNode('ordinary', 'Khoản thông thường.')]
  const payload = makeResult({
    needs_review: true,
    old_document: { ...base.old_document, nodes },
    new_document: { ...base.new_document, nodes },
    alignments: [
      makeDocAlignment({
        old_node_id: 'review',
        new_node_id: 'review',
        category: 'MODIFIED',
        change_types: ['CONTENT_MODIFIED'],
        needs_review: true,
        warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
        review_priority: 'HIGH',
      }),
      makeDocAlignment({ old_node_id: 'ordinary', new_node_id: 'ordinary' }),
    ],
  })
  function FilteredDocHarness() {
    const [selected, setSelected] = useState(0)
    return (
      <div>
        <StructuralTree result={payload} selected={selected} onSelect={setSelected} filterMode="review" />
        <FullDocumentView
          result={payload}
          selected={selected}
          canSelectClause={(index) => index === 0}
          onSelectClause={setSelected}
          onScrollActiveClause={setSelected}
          onJumpToRow={setSelected}
        />
      </div>
    )
  }
  const user = userEvent.setup()
  const { container } = render(<FilteredDocHarness />)

  const review = container.querySelector('#full-clause-0') as HTMLElement
  const ordinary = container.querySelector('#full-clause-1') as HTMLElement
  const assertSelection = () => {
    const items = screen.getAllByRole('treeitem')
    expect(items).toHaveLength(1)
    expect(items[0]).toHaveAttribute('aria-selected', 'true')
    expect(review).toHaveClass('is-selected')
    expect(ordinary).not.toHaveClass('is-selected')
  }
  assertSelection()
  if (action === 'click') {
    await user.click(ordinary)
  } else {
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { cb(16); return 1 })
    vi.spyOn(review, 'getBoundingClientRect').mockReturnValue({ top: -30, bottom: 30, height: 60 } as DOMRect)
    vi.spyOn(ordinary, 'getBoundingClientRect').mockReturnValue({ top: 60, bottom: 120, height: 60 } as DOMRect)
    fireEvent.wheel(window, { deltaY: 100 })
    fireEvent.scroll(window)
  }
  assertSelection()
})

it('marks only the exact code-point span and leaves adjacent whitespace outside it', async () => {
  const base = makeResult()
  const oldDest = '📌 Tiến độ.'
  const source = 'Bảo hành.'
  const moved = source.normalize('NFD')
  const oldNode = makeDocNode('source', source)
  const newDest = `${oldDest} ${moved}  `
  const link: MovedTextLink = {
    from_node_id: 'source',
    to_node_id: 'destination',
    similarity: 1,
    from_start: 0,
    from_end: cpLen(source),
    to_start: cpLen(oldDest) + 1,
    to_end: cpLen(oldDest) + 1 + cpLen(moved),
  }
  const row = makeDocAlignment({
    old_node_id: 'destination',
    new_node_id: 'destination',
    category: 'MODIFIED',
    change_types: ['CONTENT_MODIFIED'],
    word_changes: [{
      type: 'insert',
      old_span: null,
      new_span: { start: cpLen(oldDest), end: cpLen(newDest) },
      old_anchor: cpLen(oldDest),
    }],
    moved_text: [link],
  })
  const payload = makeResult({
    old_document: { ...base.old_document, nodes: [oldNode, makeDocNode('destination', oldDest)] },
    new_document: { ...base.new_document, nodes: [makeDocNode('destination', newDest)] },
    alignments: [
      makeDocAlignment({ old_node_id: 'source', new_node_id: null, category: 'DELETED', moved_text: [link] }),
      row,
    ],
  })
  const { container } = render(
    <FullDocumentView result={payload} selected={1} onSelectClause={vi.fn()} onScrollActiveClause={vi.fn()} onJumpToRow={vi.fn()} />,
  )
  const dest = container.querySelector('#full-clause-1') as HTMLElement
  expect(dest.querySelector('[data-diff="moved"] ins')?.textContent).toBe(moved)

  const inline = render(<InlineDiffView result={payload} row={row} onJumpToRow={vi.fn()} />)
  expect(inline.container.querySelector('[data-moved="true"] ins')?.textContent).toBe(moved)
  expect(Array.from(inline.container.querySelectorAll('[data-diff="added"]:not([data-moved="true"]) ins'),
    (el) => el.textContent)).toEqual([' ', '  '])
})
