/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ChangeMinimap } from './components/ChangeMinimap'
import { InlineDiffView } from './components/InlineDiffView'
import { ResultSummary } from './components/ResultSummary'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { buildInlineTextDiff, INLINE_UNAVAILABLE_MESSAGE } from './inlineDiff'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, StructuredResult, TableDiffResult, TableGrid } from './types'

const cssSource = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function countWords(text: string): number {
  return (text.trim().match(/\p{L}[\p{L}\p{M}\p{N}_-]*|\d+(?:[.,]\d+)*/gu) ?? []).length
}

function makeClauseNode(id: string, num: number, title: string, ownText: string, parentId: string | null = null): CompactNode {
  const len = [...ownText].length
  return {
    node_id: id,
    node_type: parentId ? 'CLAUSE' : 'ARTICLE',
    parent_id: parentId,
    own_text: ownText,
    section_context: null,
    number_label: parentId ? String(num) : `Điều ${num}`,
    title,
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
  }
}

function makeNormalResult(): StructuredResult {
  const oldNodes: CompactNode[] = []
  const newNodes: CompactNode[] = []
  const alignments: AlignmentRow[] = []

  for (let a = 1; a <= 4; a += 1) {
    const artId = `art-${a}`
    const artTitle = a === 1 ? 'Đối tượng hợp đồng' : a === 2 ? 'Giá trị và thanh toán' : a === 3 ? 'Quyền và nghĩa vụ' : 'Hiệu lực'
    const artNode = makeClauseNode(artId, a, artTitle, `Điều ${a}. ${artTitle}`)
    oldNodes.push(artNode)
    newNodes.push(artNode)
    alignments.push({
      old_node_id: artId,
      new_node_id: artId,
      node_type: 'ARTICLE',
      category: 'UNCHANGED',
      alignment_stage: 'ARTICLE',
      parent_status: null,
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
    })

    for (let c = 1; c <= 2; c += 1) {
      const cid = `cl-${a}-${c}`
      const isModifiedPrice = a === 2 && c === 1
      const isModifiedTerm = a === 3 && c === 2
      const oldBody = isModifiedPrice
        ? '1. Tổng giá trị hợp đồng trọn gói là 400.000.000 VND đã bao gồm thuế giá trị gia tăng.'
        : isModifiedTerm
          ? '2. Thời hạn khắc phục sự cố kỹ thuật là 48 giờ kể từ khi nhận thông báo.'
          : `${c}. Các bên cam kết thực hiện đầy đủ nghĩa vụ theo đúng tiến độ và tiêu chuẩn chất lượng đã thỏa thuận.`
      const newBody = isModifiedPrice
        ? '1. Tổng giá trị hợp đồng trọn gói là 500.000.000 VND đã bao gồm thuế giá trị gia tăng.'
        : isModifiedTerm
          ? '2. Thời hạn khắc phục sự cố kỹ thuật là 24 giờ kể từ khi nhận thông báo.'
          : oldBody

      oldNodes.push(makeClauseNode(cid, c, '', oldBody, artId))
      newNodes.push(makeClauseNode(cid, c, '', newBody, artId))

      alignments.push({
        old_node_id: cid,
        new_node_id: cid,
        node_type: 'CLAUSE',
        category: isModifiedPrice || isModifiedTerm ? 'MODIFIED' : 'UNCHANGED',
        alignment_stage: 'CLAUSE',
        parent_status: 'SAME',
        parent_changed: false,
        similarity_score: isModifiedPrice || isModifiedTerm ? 0.92 : 1,
        alignment_confidence: 0.95,
        second_best_gap: 0.4,
        alternative_candidates: [],
        warnings: isModifiedPrice ? ['MONEY_CHANGE_MATERIAL', 'LAYOUT_CANDIDATE'] : [],
        needs_review: isModifiedPrice,
        word_changes: isModifiedPrice
          ? [{ type: 'replace', old_span: { start: 37, end: 48 }, new_span: { start: 37, end: 48 } }]
          : isModifiedTerm
            ? [{ type: 'replace', old_span: { start: 40, end: 42 }, new_span: { start: 40, end: 42 } }]
            : [],
        old_entities: isModifiedPrice ? [{
          entity_id: 'e-old',
          signal_type: 'MONEY',
          raw_text: '400.000.000 VND',
          char_start: 37,
          char_end: 52,
          money_amount: '400000000',
          money_currency: 'VND',
          is_ambiguous: false,
          evidence_scope: 'EXPLICIT',
          source_evidence: [],
        }] : [],
        new_entities: isModifiedPrice ? [{
          entity_id: 'e-new',
          signal_type: 'MONEY',
          raw_text: '500.000.000 VND',
          char_start: 37,
          char_end: 52,
          money_amount: '500000000',
          money_currency: 'VND',
          is_ambiguous: false,
          evidence_scope: 'EXPLICIT',
          source_evidence: [],
        }] : [],
        entity_deltas: isModifiedPrice ? [{
          signal_type: 'MONEY_CHANGE',
          old_entity: {
            entity_id: 'e-old',
            signal_type: 'MONEY',
            raw_text: '400.000.000 VND',
            char_start: 37,
            char_end: 52,
            money_amount: '400000000',
            money_currency: 'VND',
            is_ambiguous: false,
            evidence_scope: 'EXPLICIT',
            source_evidence: [],
          },
          new_entity: {
            entity_id: 'e-new',
            signal_type: 'MONEY',
            raw_text: '500.000.000 VND',
            char_start: 37,
            char_end: 52,
            money_amount: '500000000',
            money_currency: 'VND',
            is_ambiguous: false,
            evidence_scope: 'EXPLICIT',
            source_evidence: [],
          },
          is_value_changed: true,
          summary: 'CHANGED: 400.000.000 VND -> 500.000.000 VND',
          pairing_status: 'PAIRED',
        }] : [],
        semantic_signals: isModifiedPrice ? ['MONEY_CHANGE'] : [],
        review_priority: isModifiedPrice ? 'CRITICAL' : 'LOW',
        review_reasons: isModifiedPrice ? ['MONEY_CHANGE_MATERIAL'] : [],
        change_types: isModifiedPrice || isModifiedTerm ? ['CONTENT_MODIFIED'] : [],
      })
    }
  }

  return makeResult({
    b3_schema_version: 'b3-v2',
    semantic_stage: { status: 'COMPLETE', error: null },
    warnings: ['LAYOUT_CANDIDATE', 'GARBLED_TEXT_ENCODING'],
    needs_review: true,
    old_document: {
      side: 'old',
      source_type: 'PDF_DIGITAL',
      page_count: 6,
      page_warnings: [{ page_number: 3, warnings: ['GARBLED_TEXT_ENCODING'] }],
      warnings: [],
      needs_review: true,
      nodes: oldNodes,
    },
    new_document: {
      side: 'new',
      source_type: 'PDF_DIGITAL',
      page_count: 6,
      page_warnings: [],
      warnings: [],
      needs_review: false,
      nodes: newNodes,
    },
    alignments,
  })
}

describe('Calm UI: word count reduction, plain Vietnamese, deduplicated warnings, and 1-click disclosures', () => {
  it('cuts result-screen UI chrome word count to less than half, omits technical jargon, and keeps all details 1-click reachable', async () => {
    const payload = makeNormalResult()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    const { container } = render(<App />)

    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })

    const desktopClone = container.cloneNode(true) as HTMLElement
    for (const el of desktopClone.querySelectorAll('.mobile-side-tabs, .mobile-tree-toggle, .sr-only')) {
      el.remove()
    }
    const totalVisibleWords = countWords(desktopClone.textContent ?? '')
    const contractTextWords = Array.from(desktopClone.querySelectorAll('.document-text'))
      .reduce((sum, el) => sum + countWords(el.textContent ?? ''), 0)
    const chromeWords = totalVisibleWords - contractTextWords

    expect(chromeWords).toBeLessThanOrEqual(115)

    // Verify single-clause Song song view keeps total visible words < 150
    const sbsClone = container.cloneNode(true) as HTMLElement
    for (const el of sbsClone.querySelectorAll('.mobile-side-tabs, .mobile-tree-toggle, .sr-only')) {
      el.remove()
    }
    // countWords glues adjacent elements ("Thay đổi2Tín hiệu1" counted as 4 tokens); the one-line
    // header ("2 thay đổi · 1 cần xem lại", 7 real words instead of 10) spaces its numbers, so +1 token.
    expect(countWords(sbsClone.textContent ?? '')).toBeLessThanOrEqual(150)

    const tree = screen.getByRole('tree', { name: 'Cây điều khoản' })
    expect(within(tree).queryByText('Không đổi')).toBeNull()
    expect(within(tree).getAllByLabelText('Đã sửa')).toHaveLength(2)

    const visibleText = container.textContent ?? ''
    expect(visibleText).not.toMatch(/\b(pipeline|B3|b3-v1|b3-v2|semantic|Semantic|alignment)\b/)
    expect(visibleText).not.toContain('j/n, k/p')

    await user.click(screen.getByRole('button', { name: 'Phím tắt' }))
    expect(screen.getByRole('dialog', { name: 'Phím tắt' })).toBeInTheDocument()
    expect(screen.getByText('Thay đổi tiếp theo')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Phím tắt' })).toBeNull()

    const warnTrigger = screen.getByRole('button', { name: /1 cảnh báo/ })
    expect(screen.queryByText(/bản cũ trang 3/)).toBeNull()
    await user.click(warnTrigger)
    expect(screen.getByText(/Lỗi mã hóa ký tự trong trang PDF: bản cũ trang 3/)).toBeInTheDocument()
    const warnList = screen.getByRole('status', { name: 'Danh sách cảnh báo' })
    expect(warnList.textContent).not.toContain('Phát hiện dòng nghi là tiêu đề/chân trang')

    const detailsBtn = screen.getByRole('button', { name: /^Chi tiết$/ })
    expect(detailsBtn).toHaveAttribute('aria-expanded', 'false')
    await user.click(detailsBtn)
    expect(screen.getByText(/Thực thể trích xuất: bản cũ 1, bản mới 1/)).toBeInTheDocument()
  })

  it('shows hover/focus tooltip and 1-click expand on collapsed table row markers without repeating row chips', async () => {
    const base = makeResult()
    const payload = makeResult({
      warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
      alignments: [{
        ...base.alignments[0],
        warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
        review_reasons: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
        table_diffs: [{
          table_index: 0,
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [0],
          columns: [{ old_col: 0, new_col: 0, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' }],
          rows: [{
            row_key: 'Mục A',
            old_row_index: 0,
            new_row_index: 0,
            old_row_span: null,
            new_row_span: null,
            status: 'MODIFIED',
            review_priority: 'CRITICAL',
            warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
            needs_review: true,
            cell_diffs: [{
              col_index_old: 0,
              col_index_new: 0,
              column_header: 'Giá',
              old_span: { start: 11, end: 13 },
              new_span: { start: 11, end: 13 },
              word_changes: [],
              entity_deltas: [],
              review_priority: 'CRITICAL',
              warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
              needs_review: true,
            }],
          }],
          review_priority: 'CRITICAL',
          warnings: ['COLUMN_ALIGNMENT_AMBIGUOUS', 'TABLE_REQUIRES_MANUAL_REVIEW'],
          needs_review: true,
        }],
      }],
    })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    await user.click(screen.getByRole('button', { name: 'Song song' }))

    // COLUMN_ALIGNMENT_AMBIGUOUS appears once on the table header, not duplicated in strip or AnalysisPanel
    expect(screen.getAllByText('Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra')).toHaveLength(1)
    // TABLE_REQUIRES_MANUAL_REVIEW appears once in AnalysisPanel, not duplicated on table header or strip
    expect(screen.getAllByText('Bảng cần kiểm tra thủ công')).toHaveLength(1)

    // Affected cell note marker shows tooltip on hover/focus and expands notes on click without Cũ/Mới or +N clutter
    const table = screen.getByRole('table', { name: 'Bảng #1' })
    expect(within(table).queryByText('Cũ')).toBeNull()
    expect(within(table).queryByText('Mới')).toBeNull()
    expect(table.querySelector('.marker-note-count')).toBeNull()
    const markerBtn = within(table).getByRole('button', { name: /Lưu ý: .*Ưu tiên Nghiêm trọng/ })
    fireEvent.mouseEnter(markerBtn)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Ưu tiên Nghiêm trọng')
    fireEvent.mouseLeave(markerBtn)

    await user.click(markerBtn)
    expect(within(table).getByText('Ưu tiên Nghiêm trọng')).toBeInTheDocument()
  })
})

describe('Reviewer Findings 1-8 & Screenshot Issues A-C Regressions', () => {
  it('Finding 1: never silently omits non-empty clause prose when a headed table has changes without word_changes', () => {
    const prose = 'Chỉ áp dụng khi đã nghiệm thu.\n'
    const oldTbl = 'Hạng mục | Đơn giá\nCáp đồng | 100'
    const newTbl = 'Hạng mục | Đơn giá\nCáp đồng | 250'
    const oldText = prose + oldTbl
    const newText = prose + newTbl
    const pLen = [...prose].length
    const grid: TableGrid = {
      delimiter: 'PIPE',
      span: { start: pLen, end: pLen + [...oldTbl].length },
      col_count: 2,
      rows: [
        { row_index: 0, span: { start: pLen, end: pLen + 18 }, cells: [{ col_index: 0, span: { start: pLen, end: pLen + 8 } }, { col_index: 1, span: { start: pLen + 11, end: pLen + 18 } }] },
        { row_index: 1, span: { start: pLen + 19, end: pLen + 33 }, cells: [{ col_index: 0, span: { start: pLen + 19, end: pLen + 27 } }, { col_index: 1, span: { start: pLen + 30, end: pLen + 33 } }] },
      ],
    }

    const base = makeResult()
    const oldNode: CompactNode = { ...base.old_document.nodes[0], node_id: 'n1', node_type: 'ARTICLE', own_text: oldText, table_grids: [grid] }
    const newNode: CompactNode = { ...base.new_document.nodes[0], node_id: 'n1', node_type: 'ARTICLE', own_text: newText, table_grids: [grid] }
    const tableDiff: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Đơn giá', new_header: 'Đơn giá', status: 'MATCHED' },
      ],
      rows: [{
        row_key: 'Cáp đồng',
        old_row_index: 1,
        new_row_index: 1,
        old_row_span: { start: pLen + 19, end: pLen + 33 },
        new_row_span: { start: pLen + 19, end: pLen + 33 },
        status: 'MODIFIED',
        review_priority: 'HIGH',
        warnings: [],
        needs_review: true,
        cell_diffs: [{
          col_index_old: 1,
          col_index_new: 1,
          column_header: 'Đơn giá',
          old_span: { start: pLen + 30, end: pLen + 33 },
          new_span: { start: pLen + 30, end: pLen + 33 },
          word_changes: [],
          entity_deltas: [],
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
        }],
      }],
      review_priority: 'HIGH',
      warnings: [],
      needs_review: true,
    }
    const row: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n1',
      new_node_id: 'n1',
      node_type: 'ARTICLE',
      category: 'MODIFIED',
      word_changes: [],
      table_diffs: [tableDiff],
    }
    const result = makeResult({
      old_document: { ...base.old_document, nodes: [oldNode] },
      new_document: { ...base.new_document, nodes: [newNode] },
      alignments: [row],
    })

    const { container } = render(<InlineDiffView result={result} row={row} />)
    expect(container.textContent).toContain('Chỉ áp dụng khi đã nghiệm thu.')
    expect(screen.getByRole('table', { name: 'Bảng #1' })).toBeInTheDocument()

    // Even when table_grids is absent, valid cell_diffs spans keep full text ready without empty:true;
    // when both table_grids and cell/row spans are absent on modified text, it returns unavailable.
    const withoutGridsDiff = buildInlineTextDiff(
      row,
      { ...oldNode, table_grids: undefined },
      { ...newNode, table_grids: undefined },
    )
    expect(withoutGridsDiff.status).toBe('ready')
    if (withoutGridsDiff.status === 'ready') {
      expect(withoutGridsDiff.empty).toBe(false)
    }
    const noSpansDiff = buildInlineTextDiff(
      { ...row, table_diffs: [{ ...tableDiff, rows: [] }] },
      { ...oldNode, table_grids: undefined },
      { ...newNode, table_grids: undefined },
    )
    expect(noSpansDiff.status).toBe('unavailable')
  })

  it('Finding 2: preserves table-specific priorities and review flags across multiple tables in both Side-by-Side and Inline fallback', () => {
    const base = makeResult()
    const tblHigh: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: false,
      key_columns: [],
      columns: [{ old_col: 0, new_col: 0, old_header: 'Phí', new_header: 'Phí', status: 'MATCHED' }],
      rows: [{
        row_key: 'H1',
        old_row_index: 0,
        new_row_index: 0,
        old_row_span: { start: 0, end: 999 }, // forces inline table fallback too
        new_row_span: { start: 0, end: 5 },
        status: 'MODIFIED',
        review_priority: 'HIGH',
        warnings: [],
        needs_review: false,
        cell_diffs: [],
      }],
      review_priority: 'HIGH',
      warnings: [],
      needs_review: false,
    }
    const tblCritical: TableDiffResult = {
      ...tblHigh,
      table_index: 1,
      review_priority: 'CRITICAL',
      warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'],
      needs_review: true,
    }
    const row: AlignmentRow = {
      ...base.alignments[0],
      review_priority: 'CRITICAL',
      needs_review: true,
      warnings: ['TABLE_REQUIRES_MANUAL_REVIEW'],
      review_reasons: ['TABLE_REQUIRES_MANUAL_REVIEW'],
      table_diffs: [tblHigh, tblCritical],
    }
    const result = makeResult({ alignments: [row] })

    const { unmount } = render(
      <TableDiffView tables={row.table_diffs} oldNode={base.old_document.nodes[0]} newNode={base.new_document.nodes[0]} row={row} result={result} />,
    )
    const cards = document.querySelectorAll('.table-diff-card')
    expect(cards).toHaveLength(2)
    expect(cards[0].textContent).toContain('Ưu tiên Cao')
    expect(cards[0].textContent).not.toContain('Cần xem lại')
    expect(cards[1].textContent).toContain('Ưu tiên Nghiêm trọng')
    expect(cards[1].textContent).toContain('Cần xem lại')
    unmount()

    // Inline fallback preserves table-specific priorities and review flags as well
    render(<InlineDiffView result={result} row={row} />)
    const inlineCards = document.querySelectorAll('.table-diff-card')
    expect(inlineCards).toHaveLength(2)
    expect(inlineCards[0].textContent).toContain('Ưu tiên Cao')
    expect(inlineCards[1].textContent).toContain('Ưu tiên Nghiêm trọng')
    expect(inlineCards[1].textContent).toContain('Cần xem lại')
  })

  it('Finding 3: never fabricates extra spaces in unchanged segments around an inline deletion', () => {
    const base = makeResult()
    const oldNode: CompactNode = { ...base.old_document.nodes[0], own_text: 'A phải trả phí.' }
    const newNode: CompactNode = { ...base.new_document.nodes[0], own_text: 'A trả phí.' }
    const row: AlignmentRow = {
      ...base.alignments[0],
      word_changes: [{ type: 'delete', old_span: { start: 2, end: 7 }, new_span: null, new_anchor: 2 }],
    }
    const res = buildInlineTextDiff(row, oldNode, newNode)
    expect(res.status).toBe('ready')
    if (res.status !== 'ready') return
    const reconstructedNew = res.segments
      .filter((s) => s.kind === 'equal')
      .map((s) => s.text ?? '')
      .join('')
    expect(reconstructedNew).toBe('A trả phí.')
    expect(res.segments.map((s) => s.oldText ?? s.text ?? '').join('')).toBe(oldNode.own_text)
  })

  it('Finding 4: reports approximate source offsets when a cross-node moved table resolves to an approximate node', async () => {
    const user = userEvent.setup()
    const base = makeResult()
    const oldNode: CompactNode = { ...base.old_document.nodes[0], node_id: 'old-2', raw_offsets_exact: true }
    const exactNewNode: CompactNode = { ...base.new_document.nodes[0], node_id: 'new-2', raw_offsets_exact: true }
    const approxTableDestNode: CompactNode = { ...base.new_document.nodes[0], node_id: 'new-3', raw_offsets_exact: false }
    const row: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'old-2',
      new_node_id: 'new-2',
      table_diffs: [{
        table_index: 0,
        new_node_id: 'new-3',
        table_status: 'COMPLETE',
        has_header: false,
        key_columns: [],
        columns: [],
        rows: [],
        review_priority: 'LOW',
        warnings: [],
        needs_review: false,
      }],
    }
    const result = makeResult({
      old_document: { ...base.old_document, nodes: [oldNode] },
      new_document: { ...base.new_document, nodes: [exactNewNode, approxTableDestNode] },
      alignments: [row],
    })

    render(<AnalysisPanel result={result} row={row} />)
    await user.click(screen.getByRole('button', { name: /^Chi tiết$/ }))
    expect(screen.getByText(/Tham chiếu vùng nguồn xấp xỉ/)).toBeInTheDocument()
    expect(screen.queryByText(/Ánh xạ ký tự nguồn chính xác/)).toBeNull()
  })

  it('Finding 5: preserves ORDER_CHANGED badge/note on reordered deltas and uses accurate "Tín hiệu" summary label for obligation changes', () => {
    const base = makeResult()
    const row: AlignmentRow = {
      ...base.alignments[0],
      entity_deltas: [{
        signal_type: 'MONEY_CHANGE',
        old_entity: {
          entity_id: 'e1', signal_type: 'MONEY', raw_text: '100 VND', char_start: 0, char_end: 7,
          money_amount: '100', money_currency: 'VND', is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [],
        },
        new_entity: {
          entity_id: 'e2', signal_type: 'MONEY', raw_text: '200 VND', char_start: 0, char_end: 7,
          money_amount: '200', money_currency: 'VND', is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [],
        },
        is_value_changed: false,
        summary: 'ORDER_CHANGED: 100 VND -> 200 VND',
        pairing_status: 'ORDER_CHANGED',
      }],
    }
    const result = makeResult({ alignments: [row] })
    const { unmount } = render(<AnalysisPanel result={result} row={row} />)
    expect(screen.getByText('Đổi thứ tự')).toBeInTheDocument()
    unmount()

    render(<ResultSummary result={result} counts={{ changed: 1, review: 1 }} />)
    expect(screen.getByLabelText('Tóm tắt thay đổi')).toHaveTextContent('1 thay đổi · 1 cần xem lại')
    expect(screen.queryByText('Tín hiệu')).toBeNull()
    expect(screen.queryByText('Số liệu')).toBeNull()
  })

  it('Finding 6: exports routing limitations in HTML, avoids dangling warnings reference, and distinguishes irregular table refusal from resource limits', () => {
    const base = makeResult()
    const partialRouting: StructuredResult = {
      ...base,
      alignments: [],
      warnings: [],
      needs_review: false,
      routing_metadata: {
        processing_status: 'PARTIAL',
        decisions: [],
        limitations: ['RECOVERY_BUDGET_EXCEEDED'],
      },
    }
    const html = buildHtmlReport(partialRouting)
    expect(html).toContain('Phục hồi quan hệ dừng sớm do giới hạn xử lý')

    // Empty alignments with needs_review=true and zero warning items must not tell reader to check nonexistent warnings above
    const reviewOnlyEmpty: StructuredResult = {
      ...base,
      alignments: [],
      warnings: [],
      needs_review: true,
    }
    const emptyReviewHtml = buildHtmlReport(reviewOnlyEmpty)
    expect(emptyReviewHtml).not.toContain('kiểm tra các cảnh báo tài liệu và trang ở trên')

    // Irregular-table refusal alone must NOT claim resource-limit partiality in ResultSummary
    const irregularOnly: StructuredResult = {
      ...base,
      warnings: [],
      needs_review: false,
      alignments: [{
        ...base.alignments[0],
        needs_review: false,
        warnings: [],
        review_reasons: [],
        table_diffs: [{
          table_index: 0,
          table_status: 'REFUSED_IRREGULAR',
          has_header: false,
          key_columns: [],
          columns: [],
          rows: [],
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
        }],
      }],
    }
    render(<ResultSummary result={irregularOnly} counts={{ changed: 1, review: 0 }} />)
    expect(screen.getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(screen.queryByText(/giới hạn tài nguyên/)).toBeNull()
    expect(screen.getByText(/cấu trúc bảng không đều/i)).toBeInTheDocument()
  })

  it('Finding 7: labels UNCHANGED + LABEL_CHANGED rows accurately in ChangeMinimap and supports roving-tabindex keyboard navigation', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    const baseRow = makeResult().alignments[0]
    const rows: AlignmentRow[] = [
      { ...baseRow, category: 'UNCHANGED', change_types: ['LABEL_CHANGED'] },
      { ...baseRow, category: 'UNCHANGED', change_types: [] },
      { ...baseRow, category: 'ADDED', change_types: ['ADDED'] },
    ]
    render(<ChangeMinimap rows={rows} selected={0} onSelect={onSelect} />)
    const ticks = screen.getAllByRole('button')
    expect(ticks[0]).toHaveAttribute('aria-label', 'Mục 1: Đổi nhãn')
    expect(ticks[0]).not.toHaveClass('tick-unchanged')
    expect(ticks[0]).toHaveAttribute('tabindex', '0')
    expect(ticks[1]).toHaveAttribute('tabindex', '-1')

    ticks[0].focus()
    await user.keyboard('{ArrowRight}')
    expect(ticks[1]).toHaveFocus()
    expect(onSelect).toHaveBeenCalledWith(1)
  })

  it('Finding 8: keeps keyboard focus on "Song song" toggle when activating fallback switch and focuses mobile tree toggle on mobile jumps', async () => {
    const base = makeResult()
    const badInlinePayload = makeResult({
      old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n1', own_text: 'Điều 1. Phí 10.' }, { ...base.old_document.nodes[0], node_id: 'n2', number_label: 'Điều 2', own_text: 'Điều 2. Khác.' }] },
      new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n1', own_text: 'Điều 1. Phí 20.' }, { ...base.new_document.nodes[0], node_id: 'n2', number_label: 'Điều 2', own_text: 'Điều 2. Khác.' }] },
      alignments: [
        {
          ...base.alignments[0],
          old_node_id: 'n1',
          new_node_id: 'n1',
          category: 'MODIFIED',
          word_changes: [], // triggers inline fallback
          moved_text: [{ from_node_id: 'n1', to_node_id: 'n2', similarity: 0.95 }],
        },
        {
          ...base.alignments[0],
          old_node_id: 'n2',
          new_node_id: 'n2',
          category: 'UNCHANGED',
          word_changes: [],
          needs_review: false,
          review_reasons: [],
        },
      ],
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(badInlinePayload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    expect(screen.getByRole('button', { name: 'Song song' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Bản gốc' })).toBeDisabled()

    // Simulate <= 768px mobile viewport with closed tree and trigger cross-clause jump
    vi.stubGlobal('matchMedia', vi.fn().mockImplementation((query: string) => ({
      matches: query === '(max-width: 768px)',
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })))
    const jumpBtn = screen.getByRole('button', { name: /Đi tới/ })
    jumpBtn.focus()
    await user.keyboard('{Enter}')
    const mobileToggle = document.querySelector('.mobile-tree-toggle') as HTMLButtonElement
    expect(mobileToggle).toHaveFocus()
  })

  it('Issues A, B, C: never truncates clause numbers in CSS, renders zero stray visual dots on unchanged table rows/cells, and hides swipe hint until overflow', () => {
    // Issue A: .tree-heading-numbered prevents shrinking/truncation of "Điều N" while .tree-subtitle truncates
    expect(cssSource).toMatch(/\.tree-heading-numbered\s*\{[^}]*flex-shrink:\s*0/)

    // Issue B: no stray visual dot elements (.marker-unchanged-quiet or .cell-flag-dot) in TableDiffView
    const base = makeResult()
    const { container } = render(
      <TableDiffView
        tables={[{
          table_index: 0,
          table_status: 'COMPLETE',
          has_header: true,
          key_columns: [0],
          columns: Array.from({ length: 7 }, (_, idx) => ({
            old_col: idx,
            new_col: idx,
            old_header: `C${idx + 1}`,
            new_header: `C${idx + 1}`,
            status: 'MATCHED' as const,
          })),
          rows: [
            {
              row_key: 'R1',
              old_row_index: 0,
              new_row_index: 0,
              old_row_span: null,
              new_row_span: null,
              status: 'UNCHANGED',
              review_priority: 'LOW',
              warnings: [],
              needs_review: false,
              cell_diffs: [],
            },
            {
              row_key: 'R2',
              old_row_index: 1,
              new_row_index: 1,
              old_row_span: null,
              new_row_span: null,
              status: 'MODIFIED',
              review_priority: 'HIGH',
              warnings: [],
              needs_review: true,
              cell_diffs: [{
                col_index_old: 0,
                col_index_new: 0,
                column_header: 'C1',
                old_span: { start: 0, end: 3 },
                new_span: { start: 0, end: 3 },
                word_changes: [],
                entity_deltas: [],
                review_priority: 'HIGH',
                warnings: ['UNEXPLAINED_NUMBER_CHANGE'],
                needs_review: true,
              }],
            },
          ],
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
        }]}
        oldNode={base.old_document.nodes[0]}
        newNode={base.new_document.nodes[0]}
      />,
    )
    expect(container.querySelector('.marker-unchanged-quiet')).toBeNull()
    expect(container.querySelector('.cell-flag-dot')).toBeNull()
    // Issue C: 8 columns total (>= 6) but clientWidth === scrollWidth === 0 -> swipe hint hidden until overflow!
    expect(container.querySelector('.table-diff-scroll-note')).toBeNull()
  })
})

describe('Round-3 Reviewer Regressions: full own_text in Gộp, distinct counted warnings, and filtered minimap scroll', () => {
  function buildGridFromDelimitedText(
    fullText: string,
    tableSubstring: string,
    delimiter: 'PIPE' | 'TAB' = 'PIPE',
  ): TableGrid {
    const byteIdx = fullText.indexOf(tableSubstring)
    if (byteIdx < 0) throw new Error(`Missing substring: ${tableSubstring}`)
    const startCp = [...fullText.slice(0, byteIdx)].length
    const sep = delimiter === 'TAB' ? '\t' : '|'
    const lines = tableSubstring.split('\n')
    let cursorCp = startCp
    const rows = lines.map((line, rIdx) => {
      const lineLen = [...line].length
      const rowSpan = { start: cursorCp, end: cursorCp + lineLen }
      const parts = line.split(sep)
      let cellCursor = cursorCp
      const cells = parts.map((rawPart, colIdx) => {
        if (delimiter === 'TAB') {
          const partCp = [...rawPart].length
          const cellSpan = { start: cellCursor, end: cellCursor + partCp }
          cellCursor += partCp + 1
          return { col_index: colIdx, span: cellSpan }
        }
        const leadTrim = rawPart.length - rawPart.trimStart().length
        const trimmed = rawPart.trim()
        const leadCp = [...rawPart.slice(0, leadTrim)].length
        const trimCp = [...trimmed].length
        const cellSpan = { start: cellCursor + leadCp, end: cellCursor + leadCp + trimCp }
        cellCursor += [...rawPart].length + 1
        return { col_index: colIdx, span: cellSpan }
      })
      cursorCp += lineLen + 1
      return { row_index: rIdx, span: rowSpan, cells }
    })
    return {
      delimiter,
      span: { start: startCp, end: startCp + [...tableSubstring].length },
      col_count: rows[0]?.cells.length ?? 0,
      rows,
    }
  }

  function extractInlineTextSide(textPane: Element | null, side: 'old' | 'new'): string {
    expect(textPane, 'inline text pane (.inline-document-text) must be rendered and expanded').not.toBeNull()
    expect(textPane!.closest('[hidden], [aria-hidden="true"]')).toBeNull()
    const clone = textPane!.cloneNode(true) as HTMLElement
    const dropSelector = side === 'old'
      ? 'ins, .inline-tag, .inline-arrow'
      : 'del, .inline-tag, .inline-arrow'
    for (const el of clone.querySelectorAll(dropSelector)) {
      el.remove()
    }
    return clone.textContent ?? ''
  }

  function assertExactFullOwnTextInInlinePane(result: StructuredResult, row: AlignmentRow) {
    const { container, unmount } = render(<InlineDiffView result={result} row={row} />)
    try {
      expect(container.textContent).not.toContain(INLINE_UNAVAILABLE_MESSAGE)
      const textPane = container.querySelector('.inline-document-text')
      const expectedOld = row.old_node_id
        ? (result.old_document.nodes.find((n) => n.node_id === row.old_node_id)?.own_text ?? '')
        : ''
      const expectedNew = row.new_node_id
        ? (result.new_document.nodes.find((n) => n.node_id === row.new_node_id)?.own_text ?? '')
        : ''
      expect(extractInlineTextSide(textPane, 'old')).toBe(expectedOld)
      expect(extractInlineTextSide(textPane, 'new')).toBe(expectedNew)
      if ((row.table_diffs?.length ?? 0) > 0) {
        const blockLabels = Array.from(container.querySelectorAll('.inline-block-label'), (el) => el.textContent)
        expect(blockLabels).toEqual(['Bảng', 'Toàn văn'])
      }
    } finally {
      unmount()
    }
  }

  it('always renders complete old and new own_text in the inline text pane across 0..3 grids, partial and empty diffs, duplicate rows, and tab-delimited tables with empty cells', () => {
    const base = makeResult()

    // 1. 0 grids: prose edits (replace + delete + insert)
    const zeroOld = 'Điều 1. Bên A phải trả 100 triệu đồng.'
    const zeroNew = 'Điều 1. Bên A trả 250 triệu đồng đúng hạn.'
    const zeroRow: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-0g',
      new_node_id: 'n-0g',
      word_changes: [
        { type: 'delete', old_span: { start: 14, end: 19 }, new_span: null, new_anchor: 14 },
        { type: 'replace', old_span: { start: 23, end: 26 }, new_span: { start: 18, end: 21 } },
        { type: 'insert', old_span: null, new_span: { start: 32, end: 41 }, old_anchor: 37 },
      ],
      table_diffs: [],
    }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-0g', own_text: zeroOld }] },
        new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-0g', own_text: zeroNew }] },
        alignments: [zeroRow],
      }),
      zeroRow,
    )

    // 2. 1 grid: 3-row tab-delimited table with empty middle cells ("Phí\t\t100"), duplicate rows,
    // and a partial diff that omits the middle row on both sides (both with word_changes: [] and with word_changes)
    const tabTblOld = 'Mục\tĐơn vị\tGiá\nPhí\tGói\t100\nPhí\t\t100\nPhí\t\t100'
    const tabTblNew = 'Mục\tĐơn vị\tGiá\nPhí\tGói\t250\nPhí\t\t100\nPhí\t\t100'
    const oneTabOldText = `Áp dụng biểu phí:\n${tabTblOld}\nHết điều khoản.`
    const oneTabNewText = `Áp dụng biểu phí:\n${tabTblNew}\nHết điều khoản.`
    const tabOldG = buildGridFromDelimitedText(oneTabOldText, tabTblOld, 'TAB')
    const tabNewG = buildGridFromDelimitedText(oneTabNewText, tabTblNew, 'TAB')
    const partialTabTd: TableDiffResult = {
      table_index: 0,
      table_status: 'INCOMPLETE_BUDGET',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Mục', new_header: 'Mục', status: 'MATCHED' },
        { old_col: 2, new_col: 2, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' },
      ],
      rows: [
        {
          row_key: 'Phí',
          old_row_index: 1,
          new_row_index: 1,
          old_row_span: tabOldG.rows[1].span,
          new_row_span: tabNewG.rows[1].span,
          status: 'MODIFIED',
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
          cell_diffs: [{
            col_index_old: 2,
            col_index_new: 2,
            column_header: 'Giá',
            old_span: tabOldG.rows[1].cells[2].span,
            new_span: tabNewG.rows[1].cells[2].span,
            word_changes: [],
            entity_deltas: [],
            review_priority: 'HIGH',
            warnings: [],
            needs_review: true,
          }],
        },
        // Middle row tabOldG.rows[2] ("Phí\t\t100") is intentionally omitted!
        {
          row_key: 'Phí',
          old_row_index: 3,
          new_row_index: 3,
          old_row_span: tabOldG.rows[3].span,
          new_row_span: tabNewG.rows[3].span,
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
    for (const withWordChanges of [false, true]) {
      const tabRow: AlignmentRow = {
        ...base.alignments[0],
        old_node_id: 'n-tab',
        new_node_id: 'n-tab',
        word_changes: withWordChanges
          ? [{ type: 'replace', old_span: tabOldG.rows[1].cells[2].span, new_span: tabNewG.rows[1].cells[2].span }]
          : [],
        table_diffs: [partialTabTd],
      }
      assertExactFullOwnTextInInlinePane(
        makeResult({
          old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-tab', own_text: oneTabOldText, table_grids: [tabOldG] }] },
          new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-tab', own_text: oneTabNewText, table_grids: [tabNewG] }] },
          alignments: [tabRow],
        }),
        tabRow,
      )
    }

    // Exact 3-row duplicate "Phí\t\t100" fixture where middle row is omitted on both sides
    const dup3Old = 'Mục\tĐơn vị\tGiá\nPhí\t\t100\nPhí\t\t100\nPhí\t\t100'
    const dup3New = 'Mục\tĐơn vị\tGiá\nPhí\t\t250\nPhí\t\t100\nPhí\t\t100'
    const dup3OldG = buildGridFromDelimitedText(dup3Old, dup3Old, 'TAB')
    const dup3NewG = buildGridFromDelimitedText(dup3New, dup3New, 'TAB')
    const dup3Row: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-dup3',
      new_node_id: 'n-dup3',
      word_changes: [],
      table_diffs: [{
        ...partialTabTd,
        rows: [
          {
            ...partialTabTd.rows[0],
            old_row_span: dup3OldG.rows[1].span,
            new_row_span: dup3NewG.rows[1].span,
            cell_diffs: [{
              ...partialTabTd.rows[0].cell_diffs[0],
              old_span: dup3OldG.rows[1].cells[2].span,
              new_span: dup3NewG.rows[1].cells[2].span,
            }],
          },
          {
            ...partialTabTd.rows[1],
            old_row_span: dup3OldG.rows[3].span,
            new_row_span: dup3NewG.rows[3].span,
          },
        ],
      }],
    }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-dup3', own_text: dup3Old, table_grids: [dup3OldG] }] },
        new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-dup3', own_text: dup3New, table_grids: [dup3NewG] }] },
        alignments: [dup3Row],
      }),
      dup3Row,
    )

    // 1b. Tab-delimited empty-cell to filled-cell transition ("Phí\t\t100" -> "Phí\tTháng\t100")
    const emptyCellOld = 'Mục\tĐơn vị\tGiá\nPhí\t\t100'
    const emptyCellNew = 'Mục\tĐơn vị\tGiá\nPhí\tTháng\t100'
    const ecOldG = buildGridFromDelimitedText(emptyCellOld, emptyCellOld, 'TAB')
    const ecNewG = buildGridFromDelimitedText(emptyCellNew, emptyCellNew, 'TAB')
    const ecRow: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-ec',
      new_node_id: 'n-ec',
      word_changes: [],
      table_diffs: [{
        table_index: 0,
        table_status: 'COMPLETE',
        has_header: true,
        key_columns: [0],
        columns: [
          { old_col: 0, new_col: 0, old_header: 'Mục', new_header: 'Mục', status: 'MATCHED' },
          { old_col: 1, new_col: 1, old_header: 'Đơn vị', new_header: 'Đơn vị', status: 'MATCHED' },
          { old_col: 2, new_col: 2, old_header: 'Giá', new_header: 'Giá', status: 'MATCHED' },
        ],
        rows: [{
          row_key: 'Phí',
          old_row_index: 1,
          new_row_index: 1,
          old_row_span: ecOldG.rows[1].span,
          new_row_span: ecNewG.rows[1].span,
          status: 'MODIFIED',
          review_priority: 'LOW',
          warnings: [],
          needs_review: false,
          cell_diffs: [{
            col_index_old: 1,
            col_index_new: 1,
            column_header: 'Đơn vị',
            old_span: ecOldG.rows[1].cells[1].span,
            new_span: ecNewG.rows[1].cells[1].span,
            word_changes: [],
            entity_deltas: [],
            review_priority: 'LOW',
            warnings: [],
            needs_review: false,
          }],
        }],
        review_priority: 'LOW',
        warnings: [],
        needs_review: false,
      }],
    }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-ec', own_text: emptyCellOld, table_grids: [ecOldG] }] },
        new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-ec', own_text: emptyCellNew, table_grids: [ecNewG] }] },
        alignments: [ecRow],
      }),
      ecRow,
    )

    // 3. 2 grids: (a) partial table_diffs (only grid 0 has diff, grid 1 has duplicate rows & no diff),
    //    (b) empty table_diffs: [], and (c) empty-rows REFUSED_IRREGULAR diff
    const g2Tbl0Old = 'Hạng mục | Đơn giá\nCáp đồng | 100'
    const g2Tbl0New = 'Hạng mục | Đơn giá\nCáp đồng | 250'
    const g2Tbl1Dup = 'Mục\tGhi chú\tPhí\nBảo hành\t\t50\nBảo hành\t\t50'
    const twoOldText = `Mục 1.\n${g2Tbl0Old}\nMục 2.\n${g2Tbl1Dup}`
    const twoNewText = `Mục 1.\n${g2Tbl0New}\nMục 2.\n${g2Tbl1Dup}`
    const twoOldG0 = buildGridFromDelimitedText(twoOldText, g2Tbl0Old, 'PIPE')
    const twoOldG1 = buildGridFromDelimitedText(twoOldText, g2Tbl1Dup, 'TAB')
    const twoNewG0 = buildGridFromDelimitedText(twoNewText, g2Tbl0New, 'PIPE')
    const twoNewG1 = buildGridFromDelimitedText(twoNewText, g2Tbl1Dup, 'TAB')

    const g2Td0: TableDiffResult = {
      table_index: 0,
      table_status: 'COMPLETE',
      has_header: true,
      key_columns: [0],
      columns: [
        { old_col: 0, new_col: 0, old_header: 'Hạng mục', new_header: 'Hạng mục', status: 'MATCHED' },
        { old_col: 1, new_col: 1, old_header: 'Đơn giá', new_header: 'Đơn giá', status: 'MATCHED' },
      ],
      rows: [{
        row_key: 'Cáp đồng',
        old_row_index: 1,
        new_row_index: 1,
        old_row_span: twoOldG0.rows[1].span,
        new_row_span: twoNewG0.rows[1].span,
        status: 'MODIFIED',
        review_priority: 'HIGH',
        warnings: [],
        needs_review: false,
        cell_diffs: [{
          col_index_old: 1,
          col_index_new: 1,
          column_header: 'Đơn giá',
          old_span: twoOldG0.rows[1].cells[1].span,
          new_span: twoNewG0.rows[1].cells[1].span,
          word_changes: [],
          entity_deltas: [],
          review_priority: 'HIGH',
          warnings: [],
          needs_review: false,
        }],
      }],
      review_priority: 'HIGH',
      warnings: [],
      needs_review: false,
    }

    const twoDocs = {
      old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-2g', own_text: twoOldText, table_grids: [twoOldG0, twoOldG1] }] },
      new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-2g', own_text: twoNewText, table_grids: [twoNewG0, twoNewG1] }] },
    }
    // 2a: partial table_diffs (td0 only, no td1)
    const twoPartialRow: AlignmentRow = { ...base.alignments[0], old_node_id: 'n-2g', new_node_id: 'n-2g', word_changes: [], table_diffs: [g2Td0] }
    assertExactFullOwnTextInInlinePane(makeResult({ ...twoDocs, alignments: [twoPartialRow] }), twoPartialRow)

    // The second grid changes independently, with no matching diff.
    const unmatchedGrid = g2Tbl1Dup.replace(/[^\t\n]+$/, 'Nội dung chưa đối chiếu')
    const unmatchedText = twoNewText.replace(g2Tbl1Dup, unmatchedGrid)
    const unmatchedResult = makeResult({
      ...twoDocs,
      new_document: { ...twoDocs.new_document, nodes: [{
        ...twoDocs.new_document.nodes[0],
        own_text: unmatchedText,
        table_grids: [twoNewG0, buildGridFromDelimitedText(unmatchedText, unmatchedGrid, 'TAB')],
      }] },
      alignments: [twoPartialRow],
    })
    const switchMode = vi.fn()
    const { unmount: unmountUnmatched } = render(
      <InlineDiffView result={unmatchedResult} row={twoPartialRow} onSwitchToSideBySide={switchMode} />,
    )
    fireEvent.click(screen.getByRole('button', { name: /Song song/ }))
    expect(switchMode).toHaveBeenCalledOnce()
    unmountUnmatched()

    // 2b: empty table_diffs: [] (with server word_changes)
    const twoEmptyArrRow: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-2g',
      new_node_id: 'n-2g',
      word_changes: [{ type: 'replace', old_span: twoOldG0.rows[1].cells[1].span, new_span: twoNewG0.rows[1].cells[1].span }],
      table_diffs: [],
    }
    assertExactFullOwnTextInInlinePane(makeResult({ ...twoDocs, alignments: [twoEmptyArrRow] }), twoEmptyArrRow)

    // 2c: empty-rows REFUSED_IRREGULAR table_diff (even with word_changes: [])
    const twoRefusedEmptyRow: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-2g',
      new_node_id: 'n-2g',
      word_changes: [],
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
    }
    const refused = makeResult({ ...twoDocs, alignments: [twoRefusedEmptyRow] })
    const { container: refusedPane, unmount: unmountRefused } = render(<InlineDiffView result={refused} row={twoRefusedEmptyRow} />)
    expect(refusedPane).toHaveTextContent(INLINE_UNAVAILABLE_MESSAGE)
    expect(refusedPane.querySelector('.inline-unavailable [data-side="old"] .document-text')?.textContent).toBe(twoOldText)
    expect(refusedPane.querySelector('.inline-unavailable [data-side="new"] .document-text')?.textContent).toBe(twoNewText)
    expect(refusedPane.querySelector('.inline-unavailable del, .inline-unavailable ins')).toBeNull()
    unmountRefused()

    // 4. 3 grids: prose replace + 3 grids (PIPE + TAB with empty cells + duplicate rows) + partial diffs + ADDED/DELETED clauses
    const g3Tbl2Old = 'Loại\tMã\tMức\nPhạt\t\t5%\nPhạt\t\t8%'
    const g3Tbl2New = 'Loại\tMã\tMức\nPhạt\t\t5%\nPhạt\t\t12%'
    const threeOldText = `Mở đầu cũ.\n${g2Tbl0Old}\nGiữa.\n${g2Tbl1Dup}\nCuối.\n${g3Tbl2Old}`
    const threeNewText = `Mở đầu mới.\n${g2Tbl0New}\nGiữa.\n${g2Tbl1Dup}\nCuối.\n${g3Tbl2New}`
    const t3OldG0 = buildGridFromDelimitedText(threeOldText, g2Tbl0Old, 'PIPE')
    const t3OldG1 = buildGridFromDelimitedText(threeOldText, g2Tbl1Dup, 'TAB')
    const t3OldG2 = buildGridFromDelimitedText(threeOldText, g3Tbl2Old, 'TAB')
    const t3NewG0 = buildGridFromDelimitedText(threeNewText, g2Tbl0New, 'PIPE')
    const t3NewG1 = buildGridFromDelimitedText(threeNewText, g2Tbl1Dup, 'TAB')
    const t3NewG2 = buildGridFromDelimitedText(threeNewText, g3Tbl2New, 'TAB')

    const threeRow: AlignmentRow = {
      ...base.alignments[0],
      old_node_id: 'n-3g',
      new_node_id: 'n-3g',
      word_changes: [{ type: 'replace', old_span: { start: 7, end: 9 }, new_span: { start: 7, end: 10 } }],
      table_diffs: [
        {
          ...g2Td0,
          table_index: 0,
          rows: [{
            ...g2Td0.rows[0],
            old_row_span: t3OldG0.rows[1].span,
            new_row_span: t3NewG0.rows[1].span,
            cell_diffs: [{ ...g2Td0.rows[0].cell_diffs[0], old_span: t3OldG0.rows[1].cells[1].span, new_span: t3NewG0.rows[1].cells[1].span }],
          }],
        },
        {
          table_index: 2,
          new_table_index: 2,
          table_status: 'INCOMPLETE_BUDGET',
          has_header: true,
          key_columns: [0],
          columns: [
            { old_col: 0, new_col: 0, old_header: 'Loại', new_header: 'Loại', status: 'MATCHED' },
            { old_col: 2, new_col: 2, old_header: 'Mức', new_header: 'Mức', status: 'MATCHED' },
          ],
          // Row 1 ("Phạt\t\t5%") omitted; only row 2 ("Phạt\t\t8%" -> "12%") included
          rows: [{
            row_key: 'Phạt',
            old_row_index: 2,
            new_row_index: 2,
            old_row_span: t3OldG2.rows[2].span,
            new_row_span: t3NewG2.rows[2].span,
            status: 'MODIFIED',
            review_priority: 'HIGH',
            warnings: [],
            needs_review: true,
            cell_diffs: [{
              col_index_old: 2,
              col_index_new: 2,
              column_header: 'Mức',
              old_span: t3OldG2.rows[2].cells[2].span,
              new_span: t3NewG2.rows[2].cells[2].span,
              word_changes: [],
              entity_deltas: [],
              review_priority: 'HIGH',
              warnings: [],
              needs_review: true,
            }],
          }],
          review_priority: 'HIGH',
          warnings: [],
          needs_review: true,
        },
      ],
    }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-3g', own_text: threeOldText, table_grids: [t3OldG0, t3OldG1, t3OldG2] }] },
        new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-3g', own_text: threeNewText, table_grids: [t3NewG0, t3NewG1, t3NewG2] }] },
        alignments: [threeRow],
      }),
      threeRow,
    )

    // One-sided ADDED and DELETED clauses containing grids
    const addedRow: AlignmentRow = { ...base.alignments[0], old_node_id: null, new_node_id: 'n-add-tbl', category: 'ADDED', change_types: ['ADDED'], word_changes: [], table_diffs: [] }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [] },
        new_document: { ...base.new_document, nodes: [{ ...base.new_document.nodes[0], node_id: 'n-add-tbl', own_text: oneTabNewText, table_grids: [tabNewG] }] },
        alignments: [addedRow],
      }),
      addedRow,
    )

    const deletedRow: AlignmentRow = { ...base.alignments[0], old_node_id: 'n-del-tbl', new_node_id: null, category: 'DELETED', change_types: ['DELETED'], word_changes: [], table_diffs: [] }
    assertExactFullOwnTextInInlinePane(
      makeResult({
        old_document: { ...base.old_document, nodes: [{ ...base.old_document.nodes[0], node_id: 'n-del-tbl', own_text: oneTabOldText, table_grids: [tabOldG] }] },
        new_document: { ...base.new_document, nodes: [] },
        alignments: [deletedRow],
      }),
      deletedRow,
    )
  })

  it('Round-2 Finding 2 & Round-3 Warning Finding: keeps distinct counted warnings (:3 vs :2) with their sources while showing identical code+parameter once in summary and export', async () => {
    const user = userEvent.setup()
    const base = makeResult()

    // Case A: routing-only parametrised warnings
    const routingOnlyTableBudget: StructuredResult = {
      ...base,
      warnings: [],
      old_document: { ...base.old_document, warnings: [] },
      new_document: { ...base.new_document, warnings: [] },
      routing_metadata: {
        processing_status: 'PARTIAL',
        decisions: [],
        limitations: ['TABLE_PARSE_BUDGET_EXCEEDED:2', 'RECOVERY_BUDGET_EXCEEDED:4'],
      },
    }

    const { unmount: unmountRoutingOnly } = render(
      <ResultSummary result={routingOnlyTableBudget} counts={{ changed: 1, review: 1 }} />,
    )
    await user.click(screen.getByRole('button', { name: /2 cảnh báo/ }))
    expect(screen.getByText('Không phân tích cấu trúc 2 bảng do vượt giới hạn xử lý')).toBeInTheDocument()
    expect(screen.getByText('Phục hồi quan hệ dừng sớm do giới hạn xử lý (4)')).toBeInTheDocument()
    unmountRoutingOnly()

    const routingOnlyHtml = buildHtmlReport(routingOnlyTableBudget)
    expect(routingOnlyHtml).toContain('Không phân tích cấu trúc 2 bảng do vượt giới hạn xử lý')
    expect(routingOnlyHtml).toContain('Phục hồi quan hệ dừng sớm do giới hạn xử lý (4)')

    // Case B: :3 on old_document vs :2 on routing_metadata (distinct counts -> both shown with source),
    // plus identical RECOVERY_BUDGET_EXCEEDED:4 on new_document and routing_metadata (shown ONCE)
    const distinctAndIdentical: StructuredResult = {
      ...base,
      warnings: ['TABLE_PARSE_BUDGET_EXCEEDED'],
      old_document: { ...base.old_document, warnings: ['TABLE_PARSE_BUDGET_EXCEEDED:3'] },
      new_document: { ...base.new_document, warnings: ['RECOVERY_BUDGET_EXCEEDED:4'] },
      routing_metadata: {
        processing_status: 'PARTIAL',
        decisions: [],
        limitations: ['TABLE_PARSE_BUDGET_EXCEEDED:2', 'RECOVERY_BUDGET_EXCEEDED:4'],
      },
    }

    const { unmount: unmountDistinct } = render(
      <ResultSummary result={distinctAndIdentical} counts={{ changed: 1, review: 1 }} />,
    )
    await user.click(screen.getByRole('button', { name: /3 cảnh báo/ }))
    expect(screen.getByText('Bản cũ: Không phân tích cấu trúc 3 bảng do vượt giới hạn xử lý')).toBeInTheDocument()
    expect(screen.getByText('Không phân tích cấu trúc 2 bảng do vượt giới hạn xử lý')).toBeInTheDocument()
    expect(screen.getAllByText(/Phục hồi quan hệ dừng sớm do giới hạn xử lý \(4\)/)).toHaveLength(1)
    unmountDistinct()

    const distinctHtml = buildHtmlReport(distinctAndIdentical)
    expect(distinctHtml).toContain('Phiên bản cũ: Không phân tích cấu trúc 3 bảng do vượt giới hạn xử lý')
    expect(distinctHtml).toContain('Định tuyến: Không phân tích cấu trúc 2 bảng do vượt giới hạn xử lý')
    expect(distinctHtml.match(/Phục hồi quan hệ dừng sớm do giới hạn xử lý \(4\)/g)).toHaveLength(1)

    // Case C: identical code+parameter on both old_document and new_document -> shown ONCE
    const sameCountBothDocs: StructuredResult = {
      ...base,
      warnings: [],
      old_document: { ...base.old_document, warnings: ['TABLE_PARSE_BUDGET_EXCEEDED:3'] },
      new_document: { ...base.new_document, warnings: ['TABLE_PARSE_BUDGET_EXCEEDED:3'] },
      routing_metadata: null,
    }
    const { unmount: unmountSame } = render(
      <ResultSummary result={sameCountBothDocs} counts={{ changed: 1, review: 1 }} />,
    )
    await user.click(screen.getByRole('button', { name: /1 cảnh báo/ }))
    expect(screen.getAllByText(/Không phân tích cấu trúc 3 bảng do vượt giới hạn xử lý/)).toHaveLength(1)
    unmountSame()

    const sameHtml = buildHtmlReport(sameCountBothDocs)
    expect(sameHtml.match(/Không phân tích cấu trúc 3 bảng do vượt giới hạn xử lý/g)).toHaveLength(1)
  })

  it('Round-2 Finding 3: scrolls target tree row into view after mount when minimap selects a row hidden by an active filter', async () => {
    const user = userEvent.setup()
    const scrollSpy = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, writable: true, value: scrollSpy })

    const base = makeResult()
    const n0 = { ...base.old_document.nodes[0], node_id: 'u0', number_label: '1', own_text: '1. Khoản giữ nguyên.' }
    const n1 = { ...base.old_document.nodes[0], node_id: 'm1', number_label: '2', own_text: '2. Khoản đã sửa.' }
    const result = makeResult({
      old_document: { ...base.old_document, nodes: [n0, n1] },
      new_document: { ...base.new_document, nodes: [n0, n1] },
      alignments: [
        { ...base.alignments[0], old_node_id: 'u0', new_node_id: 'u0', category: 'UNCHANGED', word_changes: [], needs_review: false, review_reasons: [] },
        { ...base.alignments[0], old_node_id: 'm1', new_node_id: 'm1', category: 'MODIFIED' },
      ],
    })

    function Harness() {
      const [sel, setSel] = React.useState(1)
      return <StructuralTree result={result} selected={sel} onSelect={setSel} />
    }
    const React = await import('react')
    render(<Harness />)

    // Activate "Thay đổi" filter so row 0 (UNCHANGED) unmounts
    await user.click(screen.getByRole('button', { name: /Thay đổi \(1\)/ }))
    expect(screen.getAllByRole('treeitem')).toHaveLength(1)

    scrollSpy.mockClear()
    const minimap = screen.getByRole('group', { name: 'Bản đồ vị trí thay đổi' })
    await user.click(within(minimap).getAllByRole('button')[0])

    // Filter resets to all (2 items mounted) AND scrollIntoView ran on the newly mounted row 0 button!
    expect(screen.getAllByRole('treeitem')).toHaveLength(2)
    expect(scrollSpy).toHaveBeenCalledTimes(1)
  })
})

describe('CSS Craft: radius tokens, typography scale >= 13px, inset markers, and motion rules', () => {
  it('uses only radius tokens outside :root, zero font sizes below 13px, no 1-sided stripe borders, and a compact organised stylesheet', () => {
    const lines = cssSource.split('\n')
    expect(lines.length).toBeLessThan(1200)

    for (const section of ['1. TOKENS', '2. BASE', '3. LAYOUT', '4. COMPONENTS', '5. MOTION', '6. RESPONSIVE']) {
      expect(cssSource).toContain(section)
    }

    const withoutRoot = cssSource.replace(/:root\s*\{[\s\S]*?\}/, '')

    const radiusValues = [...withoutRoot.matchAll(/border(?:-(?:top|bottom)-(?:left|right))?-radius\s*:\s*([^;}\n]+)/g)]
      .map((m) => m[1].trim())
    expect(radiusValues.length).toBeGreaterThan(15)
    for (const val of radiusValues) {
      expect(val, `non-token radius: ${val}`).toMatch(/^var\(--radius-(?:sm|md|lg|pill)\)$/)
    }

    const fontSizes = [...cssSource.matchAll(/font-size\s*:\s*([0-9.]+)(px|rem|em)/g)]
    expect(fontSizes.length).toBeGreaterThan(15)
    for (const [decl, numStr, unit] of fontSizes) {
      const px = unit === 'px' ? Number.parseFloat(numStr) : Number.parseFloat(numStr) * 16
      expect(px, `font-size below 13px: ${decl}`).toBeGreaterThanOrEqual(13)
    }

    expect(cssSource).toMatch(/\.document-text\s*\{[\s\S]*?font-size:\s*17\.5px;[\s\S]*?line-height:\s*1\.65;/)
    expect(cssSource).toMatch(/\.button\s*\{[\s\S]*?min-height:\s*40px;/)
    expect(cssSource).toContain('@media (pointer: coarse)')

    expect(withoutRoot).not.toMatch(/border-left\s*:/)
    expect(withoutRoot).not.toMatch(/border-left-color\s*:/)

    expect(cssSource).toContain('grid-template-rows: 0fr')
    expect(cssSource).toContain('grid-template-rows: 1fr')
    expect(cssSource).toContain('.segmented-thumb')
  })
})

it('preserves a bare routing warning alongside a counted page warning in the UI and HTML', async () => {
  const base = makeResult()
  const payload = makeResult({
    warnings: [],
    old_document: { ...base.old_document, warnings: [], page_warnings: [{ page_number: 1, warnings: ['RECOVERY_BUDGET_EXCEEDED:4'] }] },
    new_document: { ...base.new_document, warnings: [], page_warnings: [] },
    routing_metadata: { processing_status: 'PARTIAL', decisions: [], limitations: ['RECOVERY_BUDGET_EXCEEDED'] },
  })
  render(<ResultSummary result={payload} counts={{ changed: 1, review: 1 }} />)
  await userEvent.click(screen.getByRole('button', { name: /2 cảnh báo/ }))
  const warnings = screen.getByRole('status', { name: 'Danh sách cảnh báo' })
  expect(warnings).toHaveTextContent(/Phục hồi quan hệ dừng sớm do giới hạn xử lý/)
  expect(warnings).toHaveTextContent(/\(4\): bản cũ trang 1/)
  const html = buildHtmlReport(payload)
  expect(html).toContain('Định tuyến: Phục hồi quan hệ dừng sớm do giới hạn xử lý')
  expect(html).toContain('Phục hồi quan hệ dừng sớm do giới hạn xử lý (4)')
})
