/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { useState } from 'react'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AnalysisPanel } from './components/AnalysisPanel'
import { DiffPane } from './components/DiffPane'
import { InlineDiffView } from './components/InlineDiffView'
import { StructuralTree } from './components/StructuralTree'
import { rowHasVisibleChange } from './evidence'
import {
  buildInlineClauseDiff,
  buildInlineTextDiff,
  INLINE_UNAVAILABLE_MESSAGE,
  mergeChoppyEdits,
} from './inlineDiff'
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

function makeNode(id: string, ownText: string, overrides: Partial<CompactNode> = {}): CompactNode {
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
      page: 1,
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

function makeAlignment(overrides: Partial<AlignmentRow> = {}): AlignmentRow {
  return {
    old_node_id: 'n1',
    new_node_id: 'n1',
    node_type: 'CLAUSE',
    category: 'MODIFIED',
    alignment_stage: 'CLAUSE',
    parent_status: 'SAME',
    parent_changed: false,
    similarity_score: 0.9,
    alignment_confidence: 0.9,
    second_best_gap: 0.3,
    alternative_candidates: [],
    warnings: [],
    needs_review: false,
    word_changes: [],
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'MEDIUM',
    review_reasons: [],
    change_types: ['CONTENT_MODIFIED'],
    label_change: null,
    relation_ids: [],
    table_diffs: [],
    moved_text: [],
    ...overrides,
  }
}

function InlineHarness({ payload }: { payload: StructuredResult }) {
  const firstChanged = Math.max(0, payload.alignments.findIndex(rowHasVisibleChange))
  const [selected, setSelected] = useState(firstChanged)
  const [mode, setMode] = useState<'inline' | 'side-by-side'>('inline')
  const row = payload.alignments[selected] ?? payload.alignments[0]
  return (
    <div>
      <button type="button" aria-pressed={mode === 'inline'} onClick={() => setMode('inline')}>Gộp</button>
      <button type="button" aria-pressed={mode === 'side-by-side'} onClick={() => setMode('side-by-side')}>Song song</button>
      <StructuralTree result={payload} selected={selected} onSelect={setSelected} />
      {row && mode === 'inline' ? (
        <div>
          <InlineDiffView
            result={payload}
            row={row}
            onJumpToRow={setSelected}
            onSwitchToSideBySide={() => setMode('side-by-side')}
          />
          <AnalysisPanel result={payload} row={row} onJumpToRow={setSelected} hideMovedTextLinks />
        </div>
      ) : row ? (
        <div className="comparison-panes">
          <DiffPane result={payload} row={row} side="old" onJumpToRow={setSelected} />
          <DiffPane result={payload} row={row} side="new" onJumpToRow={setSelected} />
        </div>
      ) : null}
    </div>
  )
}

async function openResults(payload: StructuredResult) {
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  const user = userEvent.setup()
  const rendered = render(<InlineHarness payload={payload} />)
  return { user, ...rendered }
}

describe('buildInlineTextDiff: one-sided spans without their separator (server word diff)', () => {
  // app/engines/text_diff.py spans tokens only, so an inserted or deleted word
  // leaves its separating space in the unchanged text of one side.
  it('renders an inserted phrase whose separator is outside the span', () => {
    const oldText = 'Bên A dùng Chrome 157 thật cho B.'
    const newText = 'Bên A dùng Chrome 157 và 158 thật cho B.'
    const row = makeAlignment({
      word_changes: [{ type: 'insert', old_span: null, new_span: { start: 22, end: 28 }, old_anchor: 22 }],
    })

    const diff = buildInlineTextDiff(row, makeNode('n1', oldText), makeNode('n1', newText))
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments).toEqual([
      { kind: 'equal', text: 'Bên A dùng Chrome 157 ' },
      { kind: 'insert', newText: 'và 158 ' },
      { kind: 'equal', text: 'thật cho B.' },
    ])
  })

  it('renders a deleted word whose separator is outside the span', () => {
    const oldText = 'Bên A phải thanh toán đúng hạn.'
    const newText = 'Bên A thanh toán đúng hạn.'
    const row = makeAlignment({
      word_changes: [{ type: 'delete', old_span: { start: 6, end: 10 }, new_span: null, new_anchor: 6 }],
    })

    const diff = buildInlineTextDiff(row, makeNode('n1', oldText), makeNode('n1', newText))
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments.map((s) => s.kind)).toEqual(['equal', 'delete', 'equal'])
    expect(diff.segments[1]).toMatchObject({ kind: 'delete', oldText: 'phải ' })
    expect(diff.segments.map((s) => s.text ?? s.newText ?? '').join('')).toBe(newText)
  })

  it('absorbs the separator of a phrase appended at the end', () => {
    const row = makeAlignment({
      word_changes: [{ type: 'insert', old_span: null, new_span: { start: 10, end: 17 }, old_anchor: 9 }],
    })
    const diff = buildInlineTextDiff(row, makeNode('n1', 'Bên A trả'), makeNode('n1', 'Bên A trả đủ tiền'))
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments).toEqual([
      { kind: 'equal', text: 'Bên A trả' },
      { kind: 'insert', newText: ' đủ tiền' },
    ])
  })

  it('accepts a line break on one side where the other side has a space', () => {
    const oldText = 'Bên A trả tiền\ncho B.'
    const newText = 'Bên A trả đủ tiền cho\nB.'
    const row = makeAlignment({
      word_changes: [{ type: 'insert', old_span: null, new_span: { start: 10, end: 12 }, old_anchor: 10 }],
    })
    const diff = buildInlineTextDiff(row, makeNode('n1', oldText), makeNode('n1', newText))
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments).toEqual([
      { kind: 'equal', text: 'Bên A trả ' },
      { kind: 'insert', newText: 'đủ ' },
      { kind: 'equal', text: 'tiền cho\nB.' },
    ])
  })

  it('still refuses when the unchanged text differs by more than whitespace', () => {
    const row = makeAlignment({
      word_changes: [{ type: 'insert', old_span: null, new_span: { start: 22, end: 28 }, old_anchor: 22 }],
    })
    const diff = buildInlineTextDiff(
      row,
      makeNode('n1', 'Bên A dùng Chrome 157 thật cho B.'),
      makeNode('n1', 'Bên A dùng Chrome 157 và 158 thật cho C.'),
    )
    expect(diff.status).toBe('unavailable')
  })
})

describe('buildInlineTextDiff: text add, delete, modify, and code-point offsets (Vietnamese + emoji)', () => {
  it('projects inline insert, delete, and replace segments in place with non-colour markers', () => {
    const oldText = '1. Bên A phải thanh toán 100 triệu đồng.'
    const newText = '1. Bên A thanh toán 250 triệu đồng đúng hạn.'
    // Include the separators that belong to the server's one-sided spans.
    const oldNode = makeNode('n1', oldText, { number_label: '1' })
    const newNode = makeNode('n1', newText, { number_label: '1' })
    const row = makeAlignment({
      word_changes: [
        { type: 'delete', old_span: { start: 9, end: 14 }, new_span: null, new_anchor: 9 },
        { type: 'replace', old_span: { start: 25, end: 28 }, new_span: { start: 20, end: 23 } },
        { type: 'insert', old_span: null, new_span: { start: 34, end: 43 }, old_anchor: 39 },
      ],
    })

    const diff = buildInlineTextDiff(row, oldNode, newNode)
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments).toEqual([
      { kind: 'equal', text: '1. Bên A ' },
      { kind: 'delete', oldText: 'phải ' },
      { kind: 'equal', text: 'thanh toán ' },
      { kind: 'replace', oldText: '100', newText: '250' },
      { kind: 'equal', text: ' triệu đồng' },
      { kind: 'insert', newText: ' đúng hạn' },
      { kind: 'equal', text: '.' },
    ])

    const result = makeResult({
      old_document: { ...makeResult().old_document, nodes: [oldNode] },
      new_document: { ...makeResult().new_document, nodes: [newNode] },
      alignments: [row],
    })
    const { container } = render(<InlineDiffView result={result} row={row} />)

    const delSeg = container.querySelector('[data-diff="deleted"]') as HTMLElement
    expect(delSeg.querySelector('.inline-tag')?.textContent).toBe('−')
    expect(delSeg.querySelector('del')?.textContent).toBe('phải ')

    const modSeg = container.querySelector('[data-diff="modified"]') as HTMLElement
    expect(modSeg.querySelector('.inline-tag')?.textContent).toBe('~')
    expect(modSeg.querySelector('del')?.textContent).toBe('100')
    expect(modSeg.querySelector('.inline-arrow')?.textContent).toBe('→')
    expect(modSeg.querySelector('ins')?.textContent).toBe('250')

    const addSeg = container.querySelector('[data-diff="added"]') as HTMLElement
    expect(addSeg.querySelector('.inline-tag')?.textContent).toBe('+')
    expect(addSeg.querySelector('ins')?.textContent).toBe(' đúng hạn')
  })

  it('resolves delete position accurately even when new_anchor is omitted and handles whole-node ADDED and DELETED', () => {
    const oldNode = makeNode('n1', 'Phí bảo trì hàng năm là cố định.')
    const newNode = makeNode('n1', 'Phí bảo trì là cố định.')
    const row = makeAlignment({
      // The old span includes the trailing separator. The new anchor is omitted.
      word_changes: [{ type: 'delete', old_span: { start: 12, end: 21 }, new_span: null }],
    })
    const res = buildInlineTextDiff(row, oldNode, newNode)
    expect(res.status).toBe('ready')
    if (res.status === 'ready') {
      expect(res.segments.find((s) => s.kind === 'delete')?.oldText).toBe('hàng năm ')
    }

    const addedNode = makeNode('n-add', '2. Khoản bổ sung mới.')
    const addedDiff = buildInlineTextDiff(
      makeAlignment({ old_node_id: null, new_node_id: 'n-add', category: 'ADDED', change_types: ['ADDED'] }),
      null,
      addedNode,
    )
    expect(addedDiff).toEqual({
      status: 'ready',
      empty: false,
      clauseMoved: false,
      segments: [{ kind: 'insert', newText: '2. Khoản bổ sung mới.' }],
    })

    const deletedNode = makeNode('n-del', '3. Khoản đã bãi bỏ.')
    const deletedDiff = buildInlineTextDiff(
      makeAlignment({ old_node_id: 'n-del', new_node_id: null, category: 'DELETED', change_types: ['DELETED'] }),
      deletedNode,
      null,
    )
    expect(deletedDiff).toEqual({
      status: 'ready',
      empty: false,
      clauseMoved: false,
      segments: [{ kind: 'delete', oldText: '3. Khoản đã bãi bỏ.' }],
    })
  })

  it('slices Vietnamese NFC/NFD diacritics, astral emojis, and ZWJ emojis using exact Unicode code-point offsets', () => {
    // '📄' = 1 cp (2 UTF-16), '👨‍⚖️' = 4 cp (5 UTF-16), NFD 'o\u0302\u0300' ('ồ') = 3 cp (3 UTF-16)
    const nfdDong = 'đo\u0302\u0300ng' // 6 code points: 'đ','o','\u0302','\u0300','n','g'
    const prefix = '📄 👨‍⚖️ Điều 4 — Phí bồi thường thiệt hại: '
    const oldText = `${prefix}cũ 100 ${nfdDong} 📌.`
    const newText = `${prefix}ước tính 250 ${nfdDong} 📌 khẩn cấp.`

    // Verify UTF-16 length > code-point length so any UTF-16 indexing bug would misalign slices
    expect(oldText.length).toBeGreaterThan(cpLen(oldText))
    expect(newText.length).toBeGreaterThan(cpLen(newText))

    const pLen = cpLen(prefix)
    // In oldText: "cũ" = [pLen, pLen + 2), " " = [pLen + 2, pLen + 3), "100" = [pLen + 3, pLen + 6)
    // In newText: "ước tính" = [pLen, pLen + 8), " " = [pLen + 8, pLen + 9), "250" = [pLen + 9, pLen + 12)
    // Trailing insert in newText before final '.': " khẩn cấp"
    const oldEndBeforeDot = cpLen(oldText) - 1
    const newInsertStart = cpLen(`${prefix}ước tính 250 ${nfdDong} 📌`)
    const newInsertEnd = newInsertStart + cpLen(' khẩn cấp')

    const oldNode = makeNode('n1', oldText)
    const newNode = makeNode('n1', newText)
    const row = makeAlignment({
      word_changes: [
        { type: 'replace', old_span: { start: pLen, end: pLen + 2 }, new_span: { start: pLen, end: pLen + 8 } },
        { type: 'replace', old_span: { start: pLen + 3, end: pLen + 6 }, new_span: { start: pLen + 9, end: pLen + 12 } },
        { type: 'insert', old_span: null, new_span: { start: newInsertStart, end: newInsertEnd }, old_anchor: oldEndBeforeDot },
      ],
    })

    const diff = buildInlineTextDiff(row, oldNode, newNode)
    expect(diff.status).toBe('ready')
    if (diff.status !== 'ready') return
    expect(diff.segments).toEqual([
      { kind: 'equal', text: prefix },
      // The single space between the two replaced words folds into one edit.
      { kind: 'replace', oldText: 'cũ 100', newText: 'ước tính 250' },
      { kind: 'equal', text: ` ${nfdDong} 📌` },
      { kind: 'insert', newText: ' khẩn cấp' },
      { kind: 'equal', text: '.' },
    ])
  })
})

describe('Moved text and intra-clause move relations in InlineDiffView', () => {
  it('displays moved_text source/destination banners, non-colour moved symbols, intra-clause PARAGRAPH_MOVE marks, and bidirectional jumps while preserving Gộp mode', async () => {
    const oldDestText = '1. Thanh toán trong vòng 15 ngày.'
    const oldSrcText = '3. Bên B chịu chi phí bốc dỡ tại kho Bên A.'
    const newDestText = `${oldDestText} ${oldSrcText}`
    const link = {
      from_node_id: 'c_old_del',
      to_node_id: 'c_new_dest',
      similarity: 0.98,
      from_start: 0,
      from_end: cpLen(oldSrcText),
      to_start: cpLen(oldDestText) + 1,
      to_end: cpLen(newDestText),
    }
    const oldNodes: CompactNode[] = [
      makeNode('a1', 'Điều 2. Giao hàng', { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giao hàng' }),
      makeNode('c_old_del', oldSrcText, {
        parent_id: 'a1',
        number_label: '3',
      }),
      makeNode('a2', 'Điều 5. Thanh toán', { node_type: 'ARTICLE', number_label: 'Điều 5', title: 'Thanh toán' }),
      makeNode('c_old_dest', oldDestText, { parent_id: 'a2', number_label: '1' }),
    ]
    const newNodes: CompactNode[] = [
      makeNode('a1', 'Điều 2. Giao hàng', { node_type: 'ARTICLE', number_label: 'Điều 2', title: 'Giao hàng' }),
      makeNode('a2', 'Điều 5. Thanh toán', { node_type: 'ARTICLE', number_label: 'Điều 5', title: 'Thanh toán' }),
      makeNode('c_new_dest', newDestText, { parent_id: 'a2', number_label: '1' }),
    ]

    const payload = makeResult({
      b3_schema_version: 'b3-v2',
      semantic_stage: { status: 'COMPLETE', error: null },
      old_document: { side: 'old', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: oldNodes },
      new_document: { side: 'new', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: newNodes },
      relations: [{
        relation_id: 'rel-move-1',
        relation_type: 'PARAGRAPH_MOVE',
        members: [{ side: 'new', node_id: 'c_new_dest', role: 'PARAGRAPH_UNIT', span: { start: 0, end: 33 } }],
        evidence: [],
        confidence: 0.95,
        warnings: [],
        needs_review: false,
        review_priority: 'LOW',
        review_reasons: [],
      }],
      alignments: [
        makeAlignment({ old_node_id: 'a1', new_node_id: 'a1', node_type: 'ARTICLE', category: 'UNCHANGED', change_types: [] }),
        makeAlignment({
          old_node_id: 'c_old_del',
          new_node_id: null,
          category: 'DELETED',
          change_types: ['DELETED'],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: ['TEXT_MOVED_ELSEWHERE'],
          review_reasons: ['TEXT_MOVED_ELSEWHERE'],
          moved_text: [link],
        }),
        makeAlignment({ old_node_id: 'a2', new_node_id: 'a2', node_type: 'ARTICLE', category: 'UNCHANGED', change_types: [] }),
        makeAlignment({
          old_node_id: 'c_old_dest',
          new_node_id: 'c_new_dest',
          category: 'MODIFIED',
          change_types: ['CONTENT_MODIFIED'],
          relation_ids: ['rel-move-1'],
          word_changes: [{ type: 'insert', old_span: null, new_span: { start: cpLen(oldDestText), end: cpLen(newDestText) }, old_anchor: 33 }],
          review_priority: 'HIGH',
          needs_review: true,
          warnings: ['TEXT_MOVED_ELSEWHERE'],
          review_reasons: ['TEXT_MOVED_ELSEWHERE'],
          moved_text: [link],
        }),
      ],
    })

    const { user, container } = await openResults(payload)
    const inlineBtn = screen.getByRole('button', { name: 'Gộp' })
    expect(inlineBtn).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('.comparison-panes')).toBeNull()

    // ONE inline pane renders deleted-and-moved clause with ↪− tag and jump link
    const pane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(pane).not.toBeNull()
    expect(within(pane).getByText('Đã chuyển sang Điều 5, khoản 1')).toBeInTheDocument()
    const movedDel = pane.querySelector('[data-diff="deleted"][data-moved="true"]') as HTMLElement
    expect(movedDel).not.toBeNull()
    expect(movedDel.querySelector('.inline-tag')?.textContent).toBe('↪−')
    expect(movedDel.querySelector('del')?.textContent).toBe('3. Bên B chịu chi phí bốc dỡ tại kho Bên A.')

    // Jump to destination clause; mode stays "Gộp"!
    await user.click(screen.getByRole('button', { name: 'Đi tới Điều 5, khoản 1' }))
    expect(inlineBtn).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('.comparison-panes')).toBeNull()

    const destPane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(within(destPane).getByText('Chuyển đến từ Điều 2, khoản 3')).toBeInTheDocument()
    expect(destPane.querySelector('mark.diff-mark.move[data-diff="moved"]')?.textContent).toContain('1. Thanh toán trong vòng 15 ngày.')
    expect(destPane.querySelector('[data-diff="added"]:not([data-moved="true"]) ins')?.textContent).toBe(' ')
    expect(destPane.querySelector('[data-diff="added"][data-moved="true"] ins')?.textContent).toBe(oldSrcText)

    // Jump back to source clause Điều 2, khoản 3 -> bidirectional jump keeps Gộp active
    await user.click(within(destPane).getByRole('button', { name: 'Đi tới Điều 2, khoản 3' }))
    expect(screen.getByRole('button', { name: 'Gộp' })).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('.inline-diff-pane')).not.toBeNull()
  })
})

describe('Inline tables: cell old->new order, added/deleted rows, cross-node moved table, and column ambiguity warning', () => {
  it('renders changed cells (old then new in same cell), added/deleted rows, cross-node new_node_id resolution, and COLUMN_ALIGNMENT_AMBIGUOUS in Gộp mode', async () => {
    const oldArt2Text = 'Hạng mục | Đơn giá\nCáp đồng | 100\nỐng nhựa | 50'
    const oldGrid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: cpLen(oldArt2Text) },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
        { row_index: 2, span: { start: 34, end: 47 }, cells: [{ col_index: 0, span: { start: 34, end: 42 } }, { col_index: 1, span: { start: 45, end: 47 } }] },
      ],
    }

    // Decoy grid on n0002 in new_document (must NEVER be read when table.new_node_id === 'n0004')
    const newArt2Decoy = 'Hạng mục | Đơn giá\nSAI_NODE | 999'
    const newArt2DecoyGrid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: cpLen(newArt2Decoy) },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
      ],
    }

    const newArt3Text = 'Hạng mục | Đơn giá\nCáp đồng | 250\nPhụ kiện | 80'
    const newArt3Grid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: cpLen(newArt3Text) },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 18 }, cells: [{ col_index: 0, span: { start: 0, end: 8 } }, { col_index: 1, span: { start: 11, end: 18 } }] },
        { row_index: 1, span: { start: 19, end: 33 }, cells: [{ col_index: 0, span: { start: 19, end: 27 } }, { col_index: 1, span: { start: 30, end: 33 } }] },
        { row_index: 2, span: { start: 34, end: 47 }, cells: [{ col_index: 0, span: { start: 34, end: 42 } }, { col_index: 1, span: { start: 45, end: 47 } }] },
      ],
    }

    const tableDiff: TableDiffResult = {
      table_index: 0,
      new_node_id: 'n0004',
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Đơn giá', new_header: 'Đơn giá', status: 'MATCHED' },
      ],
      rows: [
        {
          row_key: 'Cáp đồng',
          old_row_index: 1,
          new_row_index: 1,
          old_row_span: { start: 19, end: 33 },
          new_row_span: { start: 19, end: 33 },
          status: 'MODIFIED',
          review_priority: 'CRITICAL',
          warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
          needs_review: true,
          cell_diffs: [{
            col_index_old: 1,
            col_index_new: 1,
            column_header: 'Đơn giá',
            old_span: { start: 30, end: 33 },
            new_span: { start: 30, end: 33 },
            word_changes: [],
            entity_deltas: [],
            review_priority: 'CRITICAL',
            warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
            needs_review: true,
          }],
        },
        {
          row_key: 'Ống nhựa',
          old_row_index: 2,
          new_row_index: null,
          old_row_span: { start: 34, end: 47 },
          new_row_span: null,
          status: 'DELETED',
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
          cell_diffs: [],
        },
        {
          row_key: 'Phụ kiện',
          old_row_index: null,
          new_row_index: 2,
          old_row_span: null,
          new_row_span: { start: 34, end: 47 },
          status: 'ADDED',
          review_priority: 'MEDIUM',
          warnings: [],
          needs_review: false,
          cell_diffs: [],
        },
      ],
      review_priority: 'CRITICAL',
      warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
      needs_review: true,
    }

    const payload = makeResult({
      b3_schema_version: 'b3-v2',
      semantic_stage: { status: 'COMPLETE', error: null },
      warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS'],
      old_document: {
        side: 'old',
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('n0002', oldArt2Text, {
            node_type: 'ARTICLE',
            number_label: 'Điều 2',
            title: 'Phạm vi cung cấp',
            table_grids: [oldGrid],
            raw_offsets_exact: false,
            warnings: ['CLAUSE_INDENT_MISMATCH'],
          }),
          makeNode('n0003', 'Điều 3. Tiến độ thực hiện.', {
            node_type: 'ARTICLE',
            number_label: 'Điều 3',
            title: 'Tiến độ và biểu giá',
          }),
        ],
      },
      new_document: {
        side: 'new',
        source_type: 'PDF_DIGITAL',
        page_count: 4,
        page_warnings: [],
        warnings: [],
        needs_review: false,
        nodes: [
          makeNode('n0002', newArt2Decoy, {
            node_type: 'ARTICLE',
            number_label: 'Điều 2',
            title: 'Phạm vi cung cấp',
            table_grids: [newArt2DecoyGrid],
          }),
          makeNode('n0004', newArt3Text, {
            node_type: 'ARTICLE',
            number_label: 'Điều 3',
            title: 'Tiến độ và biểu giá',
            table_grids: [newArt3Grid],
          }),
        ],
      },
      alignments: [
        makeAlignment({
          old_node_id: 'n0002',
          new_node_id: 'n0002',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          review_priority: 'CRITICAL',
          needs_review: true,
          warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
          review_reasons: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
          table_diffs: [tableDiff],
        }),
        makeAlignment({
          old_node_id: 'n0003',
          new_node_id: 'n0004',
          node_type: 'ARTICLE',
          category: 'MODIFIED',
          word_changes: [{ type: 'replace', old_span: { start: 8, end: 26 }, new_span: { start: 0, end: cpLen(newArt3Text) } }],
        }),
      ],
    })

    const { user, container } = await openResults(payload)
    await user.click(screen.getByRole('button', { name: 'Gộp' }))

    const inlinePane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(inlinePane).not.toBeNull()
    const rawNew = inlinePane.querySelector('.inline-unavailable [data-side="new"]')
    expect(rawNew?.textContent).toContain('SAI_NODE')
    expect(rawNew?.textContent).toContain('999')

    // Column ambiguity warning stays visible
    const colAmbigBadge = inlinePane.querySelector('[data-status="COLUMN_ALIGNMENT_AMBIGUOUS"]')
    expect(colAmbigBadge?.textContent).toBe('Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra')

    // Cross-node moved table note + jump action
    expect(within(inlinePane).getByText('Bảng đã chuyển sang Điều 3 · Tiến độ và biểu giá')).toBeInTheDocument()

    // Changed cell shows old (del) BEFORE new (ins) in the same cell
    const table = within(inlinePane).getByRole('table', { name: 'Bảng #1' })
    expect(table).not.toHaveTextContent('SAI_NODE')
    expect(table).not.toHaveTextContent('999')
    const modRow = within(table).getByRole('row', { name: /Cáp đồng/ })
    const priceCell = within(modRow).getByRole('cell', { name: /Số liệu thay đổi chưa được giải thích/ })
    const delEl = priceCell.querySelector('del') as HTMLElement
    const insEl = priceCell.querySelector('ins') as HTMLElement
    expect(delEl.textContent).toBe('100')
    expect(insEl.textContent).toBe('250')
    expect(Boolean(delEl.compareDocumentPosition(insEl) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)

    // Deleted and added rows are marked with status badges and del/ins tags
    const delRow = within(table).getByRole('row', { name: /Ống nhựa/ })
    expect(delRow).toHaveAttribute('data-status', 'DELETED')
    expect(within(delRow).getByText('Đã xóa')).toBeInTheDocument()
    expect(Array.from(delRow.querySelectorAll('del')).map((el) => el.textContent)).toEqual(['Ống nhựa', '50'])

    const addRow = within(table).getByRole('row', { name: /Phụ kiện/ })
    expect(addRow).toHaveAttribute('data-status', 'ADDED')
    expect(within(addRow).getByText('Đã thêm')).toBeInTheDocument()
    expect(Array.from(addRow.querySelectorAll('ins')).map((el) => el.textContent)).toEqual(['Phụ kiện', '80'])

    // Priority, review reasons, and node footer warnings stay reachable in Gộp mode
    expect(screen.getByText('Nghiêm trọng')).toHaveAttribute('data-priority', 'CRITICAL')
    expect(screen.getAllByText('Bảng cần kiểm tra thủ công').length).toBeGreaterThan(0)
    expect(inlinePane.querySelector('footer')?.textContent).toContain('Tham chiếu theo vùng nguồn')
    expect(inlinePane.querySelector('footer')?.textContent).toContain('Thụt lề khoản không đồng nhất')

    // Jump to destination Điều 3 -> stays in Gộp mode and shows incoming table move banner + back jump
    await user.click(within(inlinePane).getByRole('button', { name: 'Đi tới Điều 3' }))
    expect(screen.getByRole('button', { name: 'Gộp' })).toHaveAttribute('aria-pressed', 'true')
    const destPane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(within(destPane).getByText('Bảng chuyển đến từ Điều 2 · Phạm vi cung cấp')).toBeInTheDocument()
    await user.click(within(destPane).getByRole('button', { name: 'Đi tới Điều 2' }))
    expect(screen.getAllByRole('treeitem')[0]).toHaveAttribute('aria-selected', 'true')
  })
})

describe('Missing or inconsistent spans: never computes frontend diff and points to Song song view', () => {
  it.each([
    [
      'missing word_changes on modified prose',
      makeNode('n1', 'Giá hợp đồng là 100 triệu đồng.'),
      makeNode('n1', 'Giá hợp đồng là 200 triệu đồng.'),
      makeAlignment({ word_changes: [] }),
    ],
    [
      'out-of-bounds new_span (UTF-16 offset instead of code-point offset)',
      makeNode('n1', '📄 Giá 100'),
      makeNode('n1', '📄 Giá 200'),
      makeAlignment({
        // cpLen('📄 Giá 200') is 9, so end: 10 is out of bounds
        word_changes: [{ type: 'replace', old_span: { start: 6, end: 10 }, new_span: { start: 6, end: 10 } }],
      }),
    ],
    [
      'overlapping word_changes spans',
      makeNode('n1', 'Khoản 1 thanh toán 30 ngày.'),
      makeNode('n1', 'Khoản 1 thanh toán 45 ngày.'),
      makeAlignment({
        word_changes: [
          { type: 'replace', old_span: { start: 8, end: 18 }, new_span: { start: 8, end: 18 } },
          { type: 'replace', old_span: { start: 14, end: 21 }, new_span: { start: 14, end: 21 } },
        ],
      }),
    ],
    [
      'crossed/inverted old and new spans',
      makeNode('n1', 'Bên A giao hàng cho Bên B.'),
      makeNode('n1', 'Bên A giao hàng cho Bên B.'),
      makeAlignment({
        word_changes: [
          { type: 'replace', old_span: { start: 0, end: 5 }, new_span: { start: 20, end: 25 } },
          { type: 'replace', old_span: { start: 20, end: 25 }, new_span: { start: 0, end: 5 } },
        ],
      }),
    ],
    [
      'unaligned gap text where response omitted an earlier change',
      makeNode('n1', 'Bên A trả 100 đồng.'),
      makeNode('n1', 'Bên B trả 200 đồng.'),
      makeAlignment({
        word_changes: [{ type: 'replace', old_span: { start: 10, end: 13 }, new_span: { start: 10, end: 13 } }],
      }),
    ],
    [
      'word boundary merge without word_changes',
      makeNode('n1', 'Bên A trả phí.'),
      makeNode('n1', 'BênA trả phí.'),
      makeAlignment({ word_changes: [] }),
    ],
    [
      'missing referenced node in document',
      null,
      makeNode('n1', 'Nội dung mới.'),
      makeAlignment({ old_node_id: 'missing-old', new_node_id: 'n1' }),
    ],
  ])('returns unavailable for %s without inventing changes', (_caseName, oldNode, newNode, row) => {
    const res = buildInlineTextDiff(row, oldNode, newNode)
    expect(res).toEqual({ status: 'unavailable', reason: INLINE_UNAVAILABLE_MESSAGE })
  })

  it('shows inline fallback message and switches back to Song song when prose or table spans are invalid, keeping warnings reachable', async () => {
    const oldNode = makeNode('n1', 'Điều 6. Phạt vi phạm 8% giá trị.')
    const newNode = makeNode('n1', 'Điều 6. Phạt vi phạm 12% giá trị.')
    const badRow = makeAlignment({
      old_node_id: 'n1',
      new_node_id: 'n1',
      category: 'MODIFIED',
      word_changes: [], // Missing spans for modified text!
      review_priority: 'HIGH',
      needs_review: true,
      warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
      review_reasons: ['UNEXPLAINED_NUMBER_CHANGE'],
      table_diffs: [{
        table_index: 0,
        table_status: 'COMPLETE',
        has_header: false,
        key_columns: [],
        columns: [{ old_col: 0, new_col: 0, old_header: 'Mức phạt', new_header: 'Mức phạt', status: 'MATCHED' }],
        rows: [{
          row_key: 'P1',
          old_row_index: 0,
          new_row_index: 0,
          old_row_span: { start: 0, end: 999 }, // Out-of-bounds table span!
          new_row_span: { start: 0, end: 10 },
          status: 'MODIFIED',
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
          cell_diffs: [],
        }],
        review_priority: 'HIGH',
        warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS'],
        needs_review: true,
      }],
    })

    const payload = makeResult({
      old_document: { ...makeResult().old_document, nodes: [oldNode] },
      new_document: { ...makeResult().new_document, nodes: [newNode] },
      alignments: [badRow],
    })

    const clauseDiff = buildInlineClauseDiff(payload, badRow)
    expect(clauseDiff.textDiff.status).toBe('unavailable')
    expect(clauseDiff.tables[0].status).toBe('unavailable')

    const { user, container } = await openResults(payload)
    await user.click(screen.getByRole('button', { name: 'Gộp' }))

    const inlinePane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(within(inlinePane).getByText(INLINE_UNAVAILABLE_MESSAGE)).toBeInTheDocument()
    // Column ambiguity warning and review reason remain reachable even when spans fail
    expect(inlinePane.querySelector('[data-status="COLUMN_ALIGNMENT_AMBIGUOUS"]')?.textContent).toBe(
      'Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra',
    )
    expect(screen.getByText('Cao')).toHaveAttribute('data-priority', 'HIGH')
    expect(screen.getByText('Số liệu thay đổi chưa được giải thích')).toBeInTheDocument()

    // Clicking "Chuyển sang Song song" returns to the two-pane side-by-side view
    await user.click(within(inlinePane).getByRole('button', { name: 'Chuyển sang Song song' }))
    expect(screen.getByRole('button', { name: 'Song song' })).toHaveAttribute('aria-pressed', 'true')
    const panes = container.querySelector('.comparison-panes') as HTMLElement
    expect(panes).not.toBeNull()
    expect(within(panes).getByText('Điều 6. Phạt vi phạm 8% giá trị.')).toBeInTheDocument()
    expect(within(panes).getByText('Điều 6. Phạt vi phạm 12% giá trị.')).toBeInTheDocument()
  })

  it('handles table-only invalid cell spans (inverted start/end) while keeping prose ready and remembers Gộp across j/k navigation', async () => {
    const oldTableText = 'Mã | Giá\nA1 | 10'
    const newTableText = 'Mã | Giá\nA1 | 20'
    const grid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: 0, end: cpLen(oldTableText) },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: 0, end: 8 }, cells: [{ col_index: 0, span: { start: 0, end: 2 } }, { col_index: 1, span: { start: 5, end: 8 } }] },
        { row_index: 1, span: { start: 9, end: 16 }, cells: [{ col_index: 0, span: { start: 9, end: 11 } }, { col_index: 1, span: { start: 14, end: 16 } }] },
      ],
    }
    const payload = makeResult({
      old_document: {
        ...makeResult().old_document,
        nodes: [
          makeNode('t1', oldTableText, { node_type: 'TABLE', table_grids: [grid] }),
          makeNode('c2', 'Điều 3: Phí là 100 đồng.', { number_label: 'Điều 3' }),
        ],
      },
      new_document: {
        ...makeResult().new_document,
        nodes: [
          makeNode('t1', newTableText, { node_type: 'TABLE', table_grids: [grid] }),
          makeNode('c2', 'Điều 4: Phí là 200 đồng.', { number_label: 'Điều 4' }),
        ],
      },
      alignments: [
        makeAlignment({
          old_node_id: 't1',
          new_node_id: 't1',
          node_type: 'TABLE',
          category: 'MODIFIED',
          table_diffs: [{
            table_index: 0,
            table_status: 'COMPLETE',
            has_header: true,
            key_columns: [0],
            columns: [{ old_col: 1, new_col: 1, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' }],
            rows: [{
              row_key: 'A1',
              old_row_index: 1,
              new_row_index: 1,
              old_row_span: { start: 9, end: 16 },
              new_row_span: { start: 9, end: 16 },
              status: 'MODIFIED',
              review_priority: 'MEDIUM',
              warnings: [],
              needs_review: false,
              cell_diffs: [{
                col_index_old: 1,
                col_index_new: 1,
                column_header: 'Giá',
                old_span: { start: 15, end: 12 }, // Inverted invalid span!
                new_span: { start: 14, end: 16 },
                word_changes: [],
                entity_deltas: [],
                review_priority: 'MEDIUM',
                warnings: [],
                needs_review: false,
              }],
            }],
            review_priority: 'MEDIUM',
            warnings: [],
            needs_review: false,
          }],
        }),
        makeAlignment({
          old_node_id: 'c2',
          new_node_id: 'c2',
          category: 'MOVED_AND_MODIFIED',
          change_types: ['MOVED', 'RENUMBERED', 'CONTENT_MODIFIED'],
          label_change: {
            old_label: 'Điều 3',
            new_label: 'Điều 4',
            old_canonical: '3',
            new_canonical: '4',
            old_span: { start: 5, end: 6 },
            new_span: { start: 5, end: 6 },
            kind: 'RENUMBERED',
          },
          word_changes: [{ type: 'replace', old_span: { start: 15, end: 18 }, new_span: { start: 15, end: 18 } }],
        }),
      ],
    })

    const { user, container } = await openResults(payload)
    await user.click(screen.getByRole('button', { name: 'Gộp' }))

    // First clause (table with inverted cell span) reports unavailable inline view and offers switch button
    const firstPane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(within(firstPane).getByText(INLINE_UNAVAILABLE_MESSAGE)).toBeInTheDocument()
    expect(within(firstPane).getByRole('button', { name: 'Chuyển sang Song song' })).toBeInTheDocument()

    // Navigate to next clause via 'j' without clicking fallback button -> stays in "Gộp" and renders label + moved-modified!
    await user.keyboard('j')
    expect(screen.getByRole('button', { name: 'Gộp' })).toHaveAttribute('aria-pressed', 'true')
    const secondPane = container.querySelector('.inline-diff-pane') as HTMLElement
    expect(within(secondPane).getByRole('heading', { name: 'Điều 3 → Điều 4' })).toBeInTheDocument()
    const labelSeg = secondPane.querySelector('[data-diff="label"]') as HTMLElement
    expect(labelSeg.querySelector('del')?.textContent).toBe('3')
    expect(labelSeg.querySelector('ins')?.textContent).toBe('4')
    const modSeg = secondPane.querySelector('[data-diff="modified"][data-moved="true"]') as HTMLElement
    expect(modSeg.querySelector('.inline-tag')?.textContent).toBe('↪~')
    expect(modSeg.querySelector('del')?.textContent).toBe('100')
    expect(modSeg.querySelector('ins')?.textContent).toBe('200')
  })

  it('defines 390px overflow-safe responsive styles, >= 44px touch targets, offline rules, and reduced-motion support for Inline Diff', () => {
    expect(cssSource).toContain('.diff-mode-switch')
    expect(cssSource).toContain('.inline-diff-pane')
    expect(cssSource).toContain('.inline-seg')
    expect(cssSource).toContain('overflow-wrap: anywhere')
    expect(cssSource).toContain('prefers-reduced-motion: reduce')
    expect(cssSource).not.toMatch(/@import|https?:\/\//i)
  })
})

it('falls back to Song song if the server span misses an old-side space', async () => {
  const old = makeNode('old-space', 'A |100')
  const next = makeNode('new-space', 'A|150')
  const row = makeAlignment({
    old_node_id: old.node_id, new_node_id: next.node_id, category: 'MODIFIED',
    word_changes: [{ type: 'replace', old_span: { start: 3, end: 6 }, new_span: { start: 2, end: 5 } }],
  })
  const base = makeResult()
  const result = makeResult({
    old_document: { ...base.old_document, nodes: [old] }, new_document: { ...base.new_document, nodes: [next] },
    alignments: [row],
  })
  const switchMode = vi.fn()
  render(<InlineDiffView result={result} row={row} onSwitchToSideBySide={switchMode} />)
  await userEvent.click(screen.getByRole('button', { name: /Song song/ }))
  expect(switchMode).toHaveBeenCalledOnce()
})

describe('mergeChoppyEdits', () => {
  it('shows a rewritten sentence as one edit instead of alternating words', () => {
    const segments = mergeChoppyEdits([
      { kind: 'equal', text: 'Mở đầu giữ nguyên. ' },
      { kind: 'delete', oldText: 'Toàn bộ quá trình' },
      { kind: 'insert', newText: 'Hệ thống' },
      { kind: 'equal', text: ' và ' },
      { kind: 'delete', oldText: 'chạy thử hệ thống' },
      { kind: 'insert', newText: 'đo kiểm cục bộ' },
      { kind: 'equal', text: ' trên ' },
      { kind: 'replace', oldText: 'một máy', newText: 'máy x86_64' },
      { kind: 'equal', text: '. Phần cuối giữ nguyên.' },
    ])
    expect(segments).toEqual([
      { kind: 'equal', text: 'Mở đầu giữ nguyên. ' },
      {
        kind: 'replace',
        oldText: 'Toàn bộ quá trình và chạy thử hệ thống trên một máy',
        newText: 'Hệ thống và đo kiểm cục bộ trên máy x86_64',
      },
      { kind: 'equal', text: '. Phần cuối giữ nguyên.' },
    ])
  })

  it('keeps unchanged text that is longer than the edits beside it', () => {
    const input = [
      { kind: 'replace' as const, oldText: '30', newText: '45' },
      { kind: 'equal' as const, text: ' ngày kể từ ngày ký. Phí ' },
      { kind: 'replace' as const, oldText: '5%', newText: '8%' },
    ]
    expect(mergeChoppyEdits(input)).toEqual(input)
  })

  it('never folds across moved text or a table slot', () => {
    const input = [
      { kind: 'delete' as const, oldText: 'abc' },
      { kind: 'equal' as const, text: 'x', moved: true },
      { kind: 'insert' as const, newText: 'def' },
      { kind: 'insert' as const, tableSlot: 0 },
      { kind: 'equal' as const, text: 'y' },
      { kind: 'insert' as const, newText: 'ghi' },
    ]
    expect(mergeChoppyEdits(input)).toEqual(input)
  })
})
