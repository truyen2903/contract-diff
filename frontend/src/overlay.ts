import { rowHasVisibleChange } from './evidence'
import type { AlignmentRow, CompactDocument, CompactNode, LayoutBox, PageDimensions, StructuredResult } from './types'

export type OverlaySide = 'old' | 'new'
export type OverlayFiles = Record<OverlaySide, File>

export const OVERLAY_WARNING = {
  pdfOnly: 'Overlay chỉ hỗ trợ hai tệp PDF gốc.',
  docx: 'Overlay không hỗ trợ DOCX.',
  dimensions: 'Thiếu kích thước trang để chồng lớp.',
  count: 'Số trang không khớp.',
  size: 'Kích thước, vùng hiển thị hoặc góc xoay của PDF không khớp.',
  layout: 'Bố cục khác hoặc chưa đủ căn cứ ghép trang.',
  boxes: 'Thiếu tọa độ hoặc vùng đánh dấu nằm ngoài trang.',
  render: 'Không hiển thị được trang PDF.',
}

export function isDocx(file: File) {
  return /\.docx$/i.test(file.name)
    || file.type === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
}

const MARKS = {
  added: { symbol: '+', label: 'Thêm' },
  deleted: { symbol: '−', label: 'Xóa' },
  modified: { symbol: '~', label: 'Sửa nội dung' },
  moved: { symbol: '↔', label: 'Di chuyển' },
} as const

function markKind(row: AlignmentRow): keyof typeof MARKS {
  if (row.category.startsWith('MOVED') || row.change_types?.includes('MOVED')) return 'moved'
  if (row.category === 'ADDED') return 'added'
  if (row.category === 'DELETED') return 'deleted'
  return 'modified'
}

export interface OverlayMark {
  index: number
  box: LayoutBox
  kind: keyof typeof MARKS
  symbol: string
  label: string
}

export interface OverlayPlan {
  pages: Record<OverlaySide, PageDimensions[]>
  marks: Record<OverlaySide, Map<number, OverlayMark[]>>
  locations: Record<OverlaySide, Map<number, number[]>>
}

const near = (a: number, b: number) => Math.abs(a - b) <= 0.01
const pageX = (page: PageDimensions) => page.x0 ?? 0
const pageTop = (page: PageDimensions) => page.top ?? 0

function sameFrame(a: PageDimensions, b: PageDimensions) {
  return near(a.width, b.width) && near(a.height, b.height)
    && near(pageX(a), pageX(b)) && near(pageTop(a), pageTop(b)) && a.rotation === b.rotation
}

export function matchesPdfPage(page: PageDimensions, view: readonly number[], rotation: number) {
  const [x0, y0, x1, y1] = view
  const quarterTurn = rotation === 90 || rotation === 270
  return sameFrame(page, {
    page_number: page.page_number, rotation,
    width: quarterTurn ? y1 - y0 : x1 - x0,
    height: quarterTurn ? x1 - x0 : y1 - y0,
    x0: quarterTurn ? y0 : x0, top: quarterTurn ? -x0 : -y0,
  })
}

export function projectBox(box: LayoutBox, page: PageDimensions, viewport: { width: number; height: number }) {
  // pdfplumber and the default pdf.js viewport both already apply the PDF's rotation.
  const sx = viewport.width / page.width
  const sy = viewport.height / page.height
  return {
    left: (box.x0 - pageX(page)) * sx, top: (box.top - pageTop(page)) * sy,
    width: (box.x1 - box.x0) * sx, height: (box.bottom - box.top) * sy,
  }
}

function readDimensions(document: CompactDocument): PageDimensions[] | undefined {
  const pages = document.page_dimensions
  if (!Array.isArray(pages) || !pages.length || pages.length !== document.page_count) return
  if (pages.every((p, i) => p && p.page_number === i + 1
    && [p.width, p.height, pageX(p), pageTop(p)].every(Number.isFinite)
    && p.width > 0 && p.height > 0 && [0, 90, 180, 270].includes(p.rotation))) return pages
}

function validBox(box: LayoutBox, pages: PageDimensions[]) {
  if (!box || !Number.isInteger(box.page)) return false
  const page = pages[box.page - 1]
  return Boolean(page && [box.x0, box.top, box.x1, box.bottom].every(Number.isFinite)
    && box.x0 >= pageX(page) && box.top >= pageTop(page)
    && box.x1 > box.x0 && box.bottom > box.top
    && box.x1 <= pageX(page) + page.width && box.bottom <= pageTop(page) + page.height)
}

function nodeBoxes(node: CompactNode, pages: PageDimensions[]) {
  const primary = node.layout_bbox
  if (!primary || !validBox(primary, pages)) return
  if (!Array.isArray(node.source_segments)) return
  if (node.layout_boxes !== undefined && !Array.isArray(node.layout_boxes)) return
  const boxes = node.layout_boxes?.length ? node.layout_boxes : [primary]
  if (!boxes.every((box) => validBox(box, pages))) return
  const sourcePages = new Set(node.source_segments.map((segment) => segment.page))
  const boxPages = new Set(boxes.map((box) => box.page))
  if (sourcePages.size !== boxPages.size || [...sourcePages].some((page) => !boxPages.has(page))) return
  return boxes
}

function uniqueTexts(document: CompactDocument) {
  const counts = new Map<string, number>()
  for (const { own_text } of document.nodes) counts.set(own_text, (counts.get(own_text) ?? 0) + 1)
  return counts
}

export function makeOverlayPlan(result: StructuredResult, files: OverlayFiles | null): OverlayPlan | string {
  if (files && (isDocx(files.old) || isDocx(files.new))) return OVERLAY_WARNING.docx
  if (!files) return OVERLAY_WARNING.pdfOnly
  const docs = { old: result.old_document, new: result.new_document }
  if (docs.old.page_count !== docs.new.page_count) return OVERLAY_WARNING.count
  const oldPages = readDimensions(docs.old)
  const newPages = readDimensions(docs.new)
  if (!oldPages || !newPages) return OVERLAY_WARNING.dimensions
  if (!oldPages.every((page, i) => sameFrame(page, newPages[i]))) return OVERLAY_WARNING.layout
  const pages = { old: oldPages, new: newPages }
  const nodes = {
    old: new Map(docs.old.nodes.map((node) => [node.node_id, node])),
    new: new Map(docs.new.nodes.map((node) => [node.node_id, node])),
  }
  const counts = { old: uniqueTexts(docs.old), new: uniqueTexts(docs.new) }
  const marks: OverlayPlan['marks'] = { old: new Map(), new: new Map() }
  const locations: OverlayPlan['locations'] = { old: new Map(), new: new Map() }
  const anchors = new Set<number>()
  let singlePageMatch = false

  for (const [index, row] of result.alignments.entries()) {
    const changed = rowHasVisibleChange(row)
    const kind = markKind(row)
    const ids = { old: row.old_node_id, new: row.new_node_id }
    const oldNode = nodes.old.get(ids.old ?? '')
    const newNode = nodes.new.get(ids.new ?? '')
    const oldBoxes = oldNode && nodeBoxes(oldNode, oldPages)
    const newBoxes = newNode && nodeBoxes(newNode, newPages)
    const boxesBySide = { old: oldBoxes, new: newBoxes }

    if (oldNode && newNode && oldBoxes && newBoxes && kind !== 'moved') {
      const sameOrigins = oldBoxes.length === newBoxes.length && oldBoxes.every((box, i) => {
        const next = newBoxes[i]
        return box.page === next.page && near(box.x0, next.x0) && near(box.top, next.top)
      })
      const sameBounds = sameOrigins && oldBoxes.every((box, i) => near(box.x1, newBoxes[i].x1) && near(box.bottom, newBoxes[i].bottom))
      const oldCoverage = [...new Set(oldBoxes.map(({ page }) => page))]
      const newCoverage = [...new Set(newBoxes.map(({ page }) => page))]
      // A different page for a stationary item, or displaced unchanged text, contradicts ordinal pairing.
      if (oldCoverage.length !== newCoverage.length || oldCoverage.some((page, i) => page !== newCoverage[i])
        || (!changed && !sameBounds)) return OVERLAY_WARNING.layout
      singlePageMatch ||= sameOrigins
      if (!changed && sameBounds && oldNode.own_text && oldNode.own_text === newNode.own_text
        && counts.old.get(oldNode.own_text) === 1 && counts.new.get(newNode.own_text) === 1) {
        for (const { page } of oldBoxes) anchors.add(page)
      }
    }

    for (const side of ['old', 'new'] as const) {
      if (ids[side] === null) continue
      const node = nodes[side].get(ids[side])
      const boxes = boxesBySide[side]
      if (boxes) locations[side].set(index, [...new Set(boxes.map(({ page }) => page))])
      if (!changed) continue
      if (!node || !boxes) return OVERLAY_WARNING.boxes
      const title = node.title || node.number_label || '#' + (index + 1)
      for (const box of boxes) {
        const items = marks[side].get(box.page) ?? []
        items.push({ index, box, kind, symbol: MARKS[kind].symbol, label: MARKS[kind].label + ' · ' + title })
        marks[side].set(box.page, items)
      }
    }
  }

  if (anchors.size !== oldPages.length && !(oldPages.length === 1 && singlePageMatch)) {
    return OVERLAY_WARNING.layout
  }
  return { pages, marks, locations }
}
