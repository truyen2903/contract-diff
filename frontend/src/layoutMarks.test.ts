import { describe, expect, it } from 'vitest'
import { buildOcrPageTextItems, collectSideChanges, fragmentRect, locateChanges, type PageText, type PageTextItem } from './layoutMarks'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, OcrPage } from './types'

function node(id: string, ownText: string): CompactNode {
  return { ...makeResult().old_document.nodes[0], node_id: id, own_text: ownText }
}

function item(str: string, x = 0, y = 700, width = str.length * 5, height = 10): PageTextItem {
  return { str, transform: [height, 0, 0, height, x, y], width, height }
}

function resultWith(oldText: string, newText: string, row: Partial<AlignmentRow>) {
  const base = makeResult()
  return makeResult({
    old_document: { ...base.old_document, nodes: [node('n1', oldText)] },
    new_document: { ...base.new_document, nodes: [node('n1', newText)] },
    alignments: [{ ...base.alignments[0], old_node_id: 'n1', new_node_id: 'n1', category: 'MODIFIED', ...row }],
  })
}

describe('collectSideChanges', () => {
  const oldText = 'Bên A trả 100 đồng cho B.'
  const newText = 'Bên A trả 200 đồng ngay cho B.'
  const result = resultWith(oldText, newText, {
    word_changes: [
      { type: 'replace', old_span: { start: 10, end: 13 }, new_span: { start: 10, end: 13 } },
      { type: 'insert', old_span: null, new_span: { start: 19, end: 23 }, old_anchor: 19 },
    ],
  })

  it('marks words present on the new side and carets for nothing deleted with shared changeIds', () => {
    expect(collectSideChanges(result, 'new')).toEqual([
      { nodeId: 'n1', start: 10, end: 13, kind: 'replace', rowIndex: 0, otherText: '100', changeId: 'r0:w0', changeIds: ['r0:w0'] },
      { nodeId: 'n1', start: 19, end: 23, kind: 'insert', rowIndex: 0, otherText: null, changeId: 'r0:w1', changeIds: ['r0:w1'] },
    ])
  })

  it('marks a caret on the old side where words were added with matching changeId', () => {
    expect(collectSideChanges(result, 'old')).toEqual([
      { nodeId: 'n1', start: 10, end: 13, kind: 'replace', rowIndex: 0, otherText: '200', changeId: 'r0:w0', changeIds: ['r0:w0'] },
      { nodeId: 'n1', start: 19, end: 19, kind: 'gone-insert', rowIndex: 0, otherText: 'ngay', changeId: 'r0:w1', changeIds: ['r0:w1'] },
    ])
  })

  it('joins same-kind words separated only by spaces and preserves merged changeIds', () => {
    const r = resultWith('a b c d', 'a x y d', {
      word_changes: [
        { type: 'insert', old_span: null, new_span: { start: 2, end: 3 }, old_anchor: 2 },
        { type: 'insert', old_span: null, new_span: { start: 4, end: 5 }, old_anchor: 2 },
      ],
    })
    expect(collectSideChanges(r, 'new')).toEqual([
      { nodeId: 'n1', start: 2, end: 5, kind: 'insert', rowIndex: 0, otherText: null, changeId: 'r0:w0', changeIds: ['r0:w0', 'r0:w1'] },
    ])
  })

  it('marks whole added clauses and deleted table rows', () => {
    const base = makeResult()
    const r = makeResult({
      old_document: { ...base.old_document, nodes: [node('o1', 'Mã\tGiá\nK1\t5')] },
      new_document: { ...base.new_document, nodes: [node('n9', 'Điều mới.')] },
      alignments: [
        { ...base.alignments[0], old_node_id: null, new_node_id: 'n9', category: 'ADDED', word_changes: [] },
        {
          ...base.alignments[0], old_node_id: 'o1', new_node_id: null, category: 'MODIFIED', word_changes: [],
          table_diffs: [{
            table_index: 0, table_status: 'COMPLETE', has_header: true, key_columns: [], columns: [],
            review_priority: 'LOW', warnings: [], needs_review: false,
            rows: [{
              row_key: 'K1', old_row_index: 1, new_row_index: null, old_row_span: { start: 7, end: 11 }, new_row_span: null,
              status: 'DELETED', review_priority: 'LOW', cell_diffs: [], warnings: [], needs_review: false,
            }],
          }],
        },
      ],
    })
    expect(collectSideChanges(r, 'new')).toEqual([{ nodeId: 'n9', start: 0, end: 9, kind: 'insert', rowIndex: 0, otherText: null, changeId: 'r0:whole', changeIds: ['r0:whole'] }])
    expect(collectSideChanges(r, 'old')).toEqual([{ nodeId: 'o1', start: 7, end: 11, kind: 'delete', rowIndex: 1, otherText: null, changeId: 'r1:t0:0', changeIds: ['r1:t0:0'] }])
  })
})

describe('locateChanges', () => {
  it('finds changed words across items, skipping running headers and whitespace differences', () => {
    const text = 'Bên A trả 200 đồng\nngay cho B.'
    const pages: PageText[] = [{
      pageNumber: 3,
      items: [
        item('BÁO CÁO ĐỒ ÁN TỐT NGHIỆP'),
        item('Bên A trả 200 đồng'),
        item('ngay  cho B.'),
        item('12'),
      ],
    }]
    const plan = locateChanges([node('n1', text)], pages, [
      { nodeId: 'n1', start: 10, end: 13, kind: 'replace', rowIndex: 0, otherText: '100' },
      { nodeId: 'n1', start: 19, end: 23, kind: 'insert', rowIndex: 0, otherText: null },
    ])
    expect(plan.unlocated).toBe(0)
    expect(plan.marks.map((m) => [m.kind, m.label, m.fragments])).toEqual([
      ['replace', 'Đổi: 200 ↔ 100', [{ pageNumber: 3, item: 1, start: 10, end: 13 }]],
      ['insert', 'Thêm: ngay', [{ pageNumber: 3, item: 2, start: 0, end: 4 }]],
    ])
  })

  it('splits a change that runs onto the next page', () => {
    const pages: PageText[] = [
      { pageNumber: 1, items: [item('Phần đầu dài thêm chữ')] },
      { pageNumber: 2, items: [item('Trang 2'), item('chữ ở trang sau.')] },
    ]
    const text = 'Phần đầu dài thêm chữ chữ ở trang sau.'
    const plan = locateChanges([node('n1', text)], pages, [
      { nodeId: 'n1', start: 13, end: 30, kind: 'insert', rowIndex: 0, otherText: null },
    ])
    expect(plan.marks[0].fragments).toEqual([
      { pageNumber: 1, item: 0, start: 13, end: 21 },
      { pageNumber: 2, item: 1, start: 0, end: 8 },
    ])
  })

  it('matches NFD page text against NFC clause text', () => {
    const nfc = 'Thời hạn đồng ý.'
    const nfd = nfc.normalize('NFD')
    const plan = locateChanges([node('n1', nfc)], [{ pageNumber: 1, items: [item(nfd)] }], [
      { nodeId: 'n1', start: 9, end: 13, kind: 'replace', rowIndex: 0, otherText: 'x' },
    ])
    const [fragment] = plan.marks[0].fragments
    expect(Array.from(nfd).slice(fragment.start, fragment.end).join('').normalize('NFC')).toBe('đồng')
  })

  it('puts a caret before the next located character, or after the last one at the end', () => {
    const pages: PageText[] = [{ pageNumber: 1, items: [item('Trả tiền cho B.')] }]
    const nodes = [node('n1', 'Trả tiền cho B.')]
    const plan = locateChanges(nodes, pages, [
      { nodeId: 'n1', start: 4, end: 4, kind: 'gone-delete', rowIndex: 0, otherText: 'đủ' },
      { nodeId: 'n1', start: 15, end: 15, kind: 'gone-delete', rowIndex: 0, otherText: 'ngay' },
    ])
    expect(plan.marks.map((m) => [m.label, m.fragments[0]])).toEqual([
      ['Đã xoá tại đây: đủ', { pageNumber: 1, item: 0, start: 4, end: 4 }],
      ['Đã xoá tại đây: ngay', { pageNumber: 1, item: 0, start: 15, end: 15 }],
    ])
  })

  it('finds table cell text that pdf.js reads in a different order', () => {
    // The backend joins a table row across cells line by line; pdf.js gives
    // each cell as its own run, so the in-order pass loses the inserted words.
    const left = ['Kiểm thử trên trình', 'Playwright, Google', 'Quản lý phiên bản']
    const right = ['Chạy kịch bản trên trình', 'duyệt Chrome 157 và 158', 'thật, chụp ảnh giao diện']
    const text = left.map((cell, i) => `${cell} ${right[i]}`).join('\n')
    const pages: PageText[] = [{ pageNumber: 2, items: [...left, ...right].map((cell) => item(cell)) }]
    const start = Array.from(text).join('').indexOf('và 158')
    const plan = locateChanges([node('n1', text)], pages, [
      { nodeId: 'n1', start, end: start + 6, kind: 'insert', rowIndex: 0, otherText: null },
    ])
    expect(plan.unlocated).toBe(0)
    const [fragment] = plan.marks[0].fragments
    expect(fragment.item).toBe(4)
    expect(Array.from(pages[0].items[fragment.item].str).slice(fragment.start, fragment.end).join('')).toBe('và 158')
  })

  it('counts changes whose text is not on the pages', () => {
    const plan = locateChanges([node('n1', 'Văn bản không có trên trang')], [{ pageNumber: 1, items: [item('Hoàn toàn khác biệt')] }], [
      { nodeId: 'n1', start: 0, end: 7, kind: 'insert', rowIndex: 0, otherText: null },
      { nodeId: 'missing', start: 0, end: 1, kind: 'insert', rowIndex: 1, otherText: null },
    ])
    expect(plan.unlocated).toBe(2)
    expect(plan.marks).toEqual([])
  })
})

describe('fragmentRect', () => {
  it('covers the measured characters of a horizontal item', () => {
    const it10 = item('abcd', 100, 500, 40, 10)
    expect(fragmentRect(it10, 1, 3)).toEqual([110, 497.5, 130, 509.5])
    // Wider "m": proportional to measured widths.
    const measured = fragmentRect(item('im', 0, 0, 30, 10), 1, 2, (ch) => (ch === 'm' ? 2 : 1))
    expect(measured[0]).toBeCloseTo(10)
    expect(measured[2]).toBeCloseTo(30)
  })

  it('gives a zero-width caret and follows rotated text', () => {
    const caret = fragmentRect(item('abcd', 100, 500, 40, 10), 2, 2)
    expect(caret[0]).toBe(caret[2])
    // Text running upwards (90° rotation): width grows along y.
    const rotated = fragmentRect({ str: 'ab', transform: [0, 10, -10, 0, 50, 50], width: 20, height: 10 }, 0, 2)
    expect(rotated[1]).toBeCloseTo(50)
    expect(rotated[3]).toBeCloseTo(70)
  })
})

describe('buildOcrPageTextItems', () => {
  it('builds pdf.js-compatible PageTextItem entries from OCR lines and locates changes on scanned pages', () => {
    const ocrPage: OcrPage = {
      page_number: 2,
      status: 'low_confidence',
      engine: 'paddleocr',
      mean_confidence: 0.82,
      width: 595,
      height: 842,
      lines: [
        {
          id: 'p2-l1',
          text: 'Giá trị dịch vụ là 15.000.000 đồng.',
          bbox: [72, 120, 322, 134],
          confidence: 0.94,
          needs_review: false,
          corrected: false,
        },
        {
          id: 'p2-l2',
          text: 'Thời hạn thanh toán là 30 ngày.',
          bbox: [72, 150, 300, 164],
          confidence: 0.68,
          needs_review: true,
          corrected: false,
        },
      ],
    }

    const view: [number, number, number, number] = [10, 0, 605, 842]
    const items = buildOcrPageTextItems(ocrPage, view)
    expect(items).toHaveLength(2)
    expect(items[0]).toEqual({
      str: 'Giá trị dịch vụ là 15.000.000 đồng.',
      transform: [14, 0, 0, 14, 82, 708], // view[0]+72 = 82, view[3]-134 = 708
      width: 250,
      height: 14,
      fontName: 'ocr',
      ocrLineId: 'p2-l1',
    })
    expect(items[1]).toMatchObject({
      str: 'Thời hạn thanh toán là 30 ngày.',
      transform: [14, 0, 0, 14, 82, 678],
      width: 228,
      height: 14,
      ocrLineId: 'p2-l2',
    })

    const clause = node('n1', 'Giá trị dịch vụ là 15.000.000 đồng.\nThời hạn thanh toán là 30 ngày.')
    const start30 = clause.own_text.indexOf('30')
    const plan = locateChanges([clause], [{ pageNumber: 2, items }], [
      { nodeId: 'n1', start: start30, end: start30 + 2, kind: 'replace', rowIndex: 0, otherText: '15', changeId: 'r0:w0' },
    ])
    expect(plan.unlocated).toBe(0)
    expect(plan.marks).toHaveLength(1)
    expect(plan.marks[0].fragments).toEqual([{ pageNumber: 2, item: 1, start: 23, end: 25 }])
    expect(plan.marks[0].text).toBe('30')
  })
})
