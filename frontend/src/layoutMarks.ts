// Changes drawn on the original PDF pages ("Bản gốc" view).
//
// The backend compares cleaned clause text (own_text) and reports changes as
// code-point spans on it. pdf.js reads the same characters, with positions,
// straight from the uploaded PDF. This module lines the two character streams
// up (ignoring whitespace, which differs between the two readers) and turns
// each change into fragments of pdf.js text items, so the view can draw a box
// on the exact words. Nothing here touches the comparison itself.

import type { CompactNode, OcrPage, StructuredResult } from './types'

export type LayoutSide = 'old' | 'new'

/** insert/delete/replace/moved: text present on this side.
 * gone-delete: text deleted from the old version, marked by a caret on the new side.
 * gone-insert: text added in the new version, marked by a caret on the old side. */
export type LayoutMarkKind = 'insert' | 'delete' | 'replace' | 'moved' | 'gone-delete' | 'gone-insert' | 'uncompared'

/** A change on one side, in own_text code points of one node. */
export interface SideChange {
  nodeId: string
  start: number
  /** Equal to start for a caret (gone-*). */
  end: number
  kind: LayoutMarkKind
  rowIndex: number
  /** Text on the other side: replaced, deleted or inserted words. Null when none. */
  otherText: string | null
  /** Stable identifier shared by the corresponding change on old and new sides. */
  changeId?: string
  /** All changeIds merged into this span. */
  changeIds?: string[]
}

/** One pdf.js text item, as returned by page.getTextContent(). */
export interface PageTextItem {
  str: string
  transform: number[]
  width: number
  height: number
  fontName?: string
  ocrLineId?: string
}

export interface PageText {
  pageNumber: number
  items: PageTextItem[]
}

/** Code points [start, end) of one text item; start === end is a caret before `start`. */
export interface PageFragment {
  pageNumber: number
  item: number
  start: number
  end: number
}

export interface LayoutMark {
  kind: LayoutMarkKind
  rowIndex: number
  /** Short Vietnamese description for title/aria-label, e.g. "Thêm: và 158". */
  label: string
  /** Matched text on this side (empty string for gone-* carets). */
  text?: string
  otherText: string | null
  /** Stable identifier(s) shared with the opposite side for cross-side jump. */
  changeId?: string
  changeIds?: string[]
  fragments: PageFragment[]
}

/** Builds pdf.js-compatible text items from OCR lines on a scanned page.
 *  bbox is [x0, top, x1, bottom] in PDF points from TOP-LEFT of CropBox (unrotated). */
export function buildOcrPageTextItems(
  ocrPage: OcrPage,
  view: readonly [number, number, number, number],
): (PageTextItem & { fontName: string; ocrLineId: string })[] {
  const [vx0, , , vy1] = view
  return ocrPage.lines.map((line) => {
    const [x0, top, x1, bottom] = line.bbox
    const h = Math.max(1, bottom - top)
    const width = Math.max(0, x1 - x0)
    return {
      str: line.text,
      transform: [h, 0, 0, h, vx0 + x0, vy1 - bottom],
      width,
      height: h,
      fontName: 'ocr',
      ocrLineId: line.id,
    }
  })
}

export interface LayoutPlan {
  marks: LayoutMark[]
  /** Changes that could not be placed on the page (text not found). */
  unlocated: number
}

const LABEL_LIMIT = 80

function cps(text: string): string[] {
  return Array.from(text)
}

function shorten(text: string): string {
  const flat = text.replace(/\s+/gu, ' ').trim()
  const chars = cps(flat)
  return chars.length > LABEL_LIMIT ? `${chars.slice(0, LABEL_LIMIT - 1).join('')}…` : flat
}

function labelFor(kind: LayoutMarkKind, text: string, otherText: string | null): string {
  switch (kind) {
    case 'insert': return `Thêm: ${shorten(text)}`
    case 'delete': return `Xoá: ${shorten(text)}`
    case 'replace': return `Đổi: ${shorten(text)} ↔ ${shorten(otherText ?? '')}`
    case 'moved': return `Chuyển: ${shorten(text)}`
    case 'gone-delete': return `Đã xoá tại đây: ${shorten(otherText ?? '')}`
    case 'gone-insert': return `Đã thêm tại đây: ${shorten(otherText ?? '')}`
    case 'uncompared': return `Chưa so sánh được: ${shorten(text)}`
  }
}

/** Collects the changes visible on one side, from row.word_changes, table rows
 * added or deleted, and whole added, deleted or moved clauses. */
export function collectSideChanges(result: StructuredResult, side: LayoutSide): SideChange[] {
  const doc = side === 'old' ? result.old_document : result.new_document
  const otherDoc = side === 'old' ? result.new_document : result.old_document
  const texts = new Map(doc.nodes.map((node) => [node.node_id, cps(node.own_text)]))
  const otherTexts = new Map(otherDoc.nodes.map((node) => [node.node_id, cps(node.own_text)]))
  const changes: SideChange[] = []

  result.alignments.forEach((row, rowIndex) => {
    const nodeId = side === 'old' ? row.old_node_id : row.new_node_id
    const otherId = side === 'old' ? row.new_node_id : row.old_node_id
    if (nodeId === null) return
    const own = texts.get(nodeId)
    if (!own) return
    const other = otherId === null ? null : otherTexts.get(otherId) ?? null
    const slice = (chars: string[] | null, span: { start: number; end: number } | null) =>
      chars && span ? chars.slice(span.start, span.end).join('') : null
    const valid = (start: number, end: number) => start >= 0 && end <= own.length && start <= end

    if (row.category === 'UNCOMPARED') {
      // CONTRACT §3: the other side's page could not be read; never draw this as an insert/delete.
      const changeId = `r${rowIndex}:uncompared`
      changes.push({ nodeId, start: 0, end: own.length, kind: 'uncompared', rowIndex, otherText: null, changeId, changeIds: [changeId] })
      return
    }
    const whole = side === 'old' ? row.category === 'DELETED' : row.category === 'ADDED'
    if (whole) {
      const changeId = `r${rowIndex}:whole`
      changes.push({ nodeId, start: 0, end: own.length, kind: side === 'old' ? 'delete' : 'insert', rowIndex, otherText: null, changeId, changeIds: [changeId] })
      return
    }
    if (row.category === 'MOVED' && !(row.word_changes ?? []).length) {
      const changeId = `r${rowIndex}:moved`
      changes.push({ nodeId, start: 0, end: own.length, kind: 'moved', rowIndex, otherText: null, changeId, changeIds: [changeId] })
      return
    }

    const local: SideChange[] = []
    ;(row.word_changes ?? []).forEach((change, wordIndex) => {
      const mine = side === 'old' ? change.old_span : change.new_span
      const theirs = side === 'old' ? change.new_span : change.old_span
      const anchor = side === 'old' ? change.old_anchor : change.new_anchor
      const changeId = `r${rowIndex}:w${wordIndex}`
      if (mine) {
        if (!valid(mine.start, mine.end) || mine.start === mine.end) return
        const kind: LayoutMarkKind = change.type === 'replace' ? 'replace' : side === 'old' ? 'delete' : 'insert'
        local.push({ nodeId, start: mine.start, end: mine.end, kind, rowIndex, otherText: slice(other, theirs), changeId, changeIds: [changeId] })
      } else if (anchor != null && theirs && valid(anchor, anchor)) {
        const kind: LayoutMarkKind = side === 'old' ? 'gone-insert' : 'gone-delete'
        local.push({ nodeId, start: anchor, end: anchor, kind, rowIndex, otherText: slice(other, theirs), changeId, changeIds: [changeId] })
      }
    })
    ;(row.table_diffs ?? []).forEach((table, tableIndex) => {
      ;(table.rows ?? []).forEach((tableRow, tableRowIndex) => {
        const span = side === 'old' ? tableRow.old_row_span : tableRow.new_row_span
        const gone = side === 'old' ? tableRow.status === 'DELETED' : tableRow.status === 'ADDED'
        if (gone && span && valid(span.start, span.end) && span.start < span.end) {
          const changeId = `r${rowIndex}:t${tableIndex}:${tableRowIndex}`
          local.push({ nodeId, start: span.start, end: span.end, kind: side === 'old' ? 'delete' : 'insert', rowIndex, otherText: null, changeId, changeIds: [changeId] })
        }
      })
    })
    changes.push(...mergeNearby(local, own))
  })
  return changes
}

/** Joins ranges of the same kind separated only by whitespace, so a rewritten
 * phrase is one box run instead of a box per word; drops exact duplicates. */
function mergeNearby(changes: SideChange[], own: string[]): SideChange[] {
  const sorted = [...changes].sort((a, b) => a.start - b.start || a.end - b.end)
  const merged: SideChange[] = []
  for (const change of sorted) {
    const last = merged.at(-1)
    if (last && last.start === change.start && last.end === change.end && last.kind === change.kind) {
      if (change.changeIds?.length) {
        last.changeIds = [...new Set([...(last.changeIds ?? []), ...change.changeIds])]
      }
      continue
    }
    const gap = last ? own.slice(last.end, change.start).join('') : null
    if (last && last.kind === change.kind && change.start > last.start && last.end <= change.start
      && last.start !== last.end && change.start !== change.end && gap !== null && !gap.trim()) {
      last.end = change.end
      last.otherText = [last.otherText, change.otherText].filter(Boolean).join(' ') || null
      if (change.changeIds?.length) {
        last.changeIds = [...new Set([...(last.changeIds ?? []), ...change.changeIds])]
      }
      continue
    }
    merged.push({ ...change, changeIds: change.changeIds ? [...change.changeIds] : undefined })
  }
  return merged
}

interface Stream {
  text: string
  /** Owner of each UTF-16 unit of `text`: node or (page, item) index. */
  owner: Int32Array
  item: Int32Array
  cpStart: Int32Array
  cpEnd: Int32Array
}

/** Whitespace-free, NFKC-normalised characters of several texts, remembering
 * which code points of which text each unit came from. Combining marks stay
 * with their base letter, so NFC and NFD sources line up. */
function buildStream(texts: { owner: number; item: number; text: string }[]): Stream {
  let text = ''
  const owner: number[] = []
  const item: number[] = []
  const cpStart: number[] = []
  const cpEnd: number[] = []
  for (const source of texts) {
    const chars = cps(source.text)
    let i = 0
    while (i < chars.length) {
      let j = i + 1
      while (j < chars.length && /\p{M}/u.test(chars[j])) j += 1
      const key = chars.slice(i, j).join('').normalize('NFKC').replace(/\s+/gu, '')
      for (let u = 0; u < key.length; u += 1) {
        owner.push(source.owner)
        item.push(source.item)
        cpStart.push(i)
        cpEnd.push(j)
      }
      text += key
      i = j
    }
  }
  return { text, owner: Int32Array.from(owner), item: Int32Array.from(item), cpStart: Int32Array.from(cpStart), cpEnd: Int32Array.from(cpEnd) }
}

const SYNC_LENGTH = 8
const SYNC_WINDOW = 4000

/** Greedy alignment with resynchronisation: page-only text (running headers,
 * page numbers) and clause-only text are skipped by finding the next
 * SYNC_LENGTH characters ahead on the other stream. Linear in practice. */
function alignStreams(a: string, b: string): Int32Array {
  const map = new Int32Array(a.length).fill(-1)
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      map[i] = j
      i += 1
      j += 1
      continue
    }
    const needle = a.slice(i, i + SYNC_LENGTH)
    const inB = b.slice(j, j + SYNC_WINDOW + needle.length).indexOf(needle)
    const back = b.slice(j, j + SYNC_LENGTH)
    const inA = a.slice(i, i + SYNC_WINDOW + back.length).indexOf(back)
    if (inB > 0 && (inA <= 0 || inB <= inA)) j += inB
    else if (inA > 0) i += inA
    else {
      i += 1
      j += 1
    }
  }
  return map
}

/** Places changes on the pages of one side. `nodes` in document order, `pages` in page order. */
export function locateChanges(nodes: CompactNode[], pages: PageText[], changes: SideChange[]): LayoutPlan {
  const nodeStream = buildStream(nodes.map((node, index) => ({ owner: index, item: 0, text: node.own_text })))
  const pageStream = buildStream(pages.flatMap((page, pageIndex) =>
    page.items.map((item, itemIndex) => ({ owner: pageIndex, item: itemIndex, text: item.str }))))
  const map = alignStreams(nodeStream.text, pageStream.text)

  const nodeIndex = new Map(nodes.map((node, index) => [node.node_id, index]))
  const first = new Int32Array(nodes.length + 1).fill(-1)
  for (let k = nodeStream.owner.length - 1; k >= 0; k -= 1) first[nodeStream.owner[k]] = k
  const bounds = (n: number): [number, number] => {
    const start = first[n]
    if (start < 0) return [0, 0]
    let end = start
    while (end < nodeStream.owner.length && nodeStream.owner[end] === n) end += 1
    return [start, end]
  }
  const nodeTexts = nodes.map((node) => cps(node.own_text))

  const marks: LayoutMark[] = []
  let unlocated = 0
  for (const change of changes) {
    const n = nodeIndex.get(change.nodeId)
    if (n === undefined) {
      unlocated += 1
      continue
    }
    const text = nodeTexts[n].slice(change.start, change.end).join('')
    const [from, to] = bounds(n)
    const fragments: PageFragment[] = []
    if (change.start === change.end) {
      const caret = locateCaret(change.start, from, to, nodeStream, map, pageStream, pages)
      if (caret) fragments.push(caret)
    } else {
      if (!text.replace(/\s+/gu, '')) continue
      for (let k = from; k < to; k += 1) {
        const cp = nodeStream.cpStart[k]
        if (cp < change.start || cp >= change.end) continue
        const p = map[k]
        if (p < 0) continue
        const pageNumber = pages[pageStream.owner[p]].pageNumber
        const item = pageStream.item[p]
        const last = fragments.at(-1)
        if (last && last.pageNumber === pageNumber && last.item === item && pageStream.cpStart[p] >= last.start) {
          last.end = Math.max(last.end, pageStream.cpEnd[p])
        } else {
          fragments.push({ pageNumber, item, start: pageStream.cpStart[p], end: pageStream.cpEnd[p] })
        }
      }
    }
    if (change.start !== change.end) {
      // The in-order pass can lose part of a change (table cells, page numbers):
      // keep whichever placement covers more of the changed characters.
      const wanted = text.normalize('NFKC').replace(/\s+/gu, '').length
      const covered = (list: PageFragment[]) => list.reduce((sum, f) => sum + coveredUnits(f, pages), 0)
      if (covered(fragments) < wanted) {
        const found = searchLines(text, hintFor(change.start, from, to, nodeStream, map), pageStream, pages)
        if (covered(found) > covered(fragments)) fragments.splice(0, fragments.length, ...found)
      }
    }
    if (!fragments.length) {
      unlocated += 1
      continue
    }
    marks.push({
      kind: change.kind,
      rowIndex: change.rowIndex,
      label: labelFor(change.kind, text, change.otherText),
      text,
      otherText: change.otherText,
      changeId: change.changeId,
      changeIds: change.changeIds,
      fragments,
    })
  }
  return { marks, unlocated }
}

/** Normalised, whitespace-free length of the item text a fragment covers. */
function coveredUnits(fragment: PageFragment, pages: PageText[]): number {
  const page = pages.find((p) => p.pageNumber === fragment.pageNumber)
  const str = page?.items[fragment.item]?.str ?? ''
  return cps(str).slice(fragment.start, fragment.end).join('').normalize('NFKC').replace(/\s+/gu, '').length
}

/** Page-stream position of the last located character before `at`, used to
 * pick the nearest of several matches. */
function hintFor(at: number, from: number, to: number, nodeStream: Stream, map: Int32Array): number {
  for (let k = to - 1; k >= from; k -= 1) {
    if (nodeStream.cpStart[k] < at && map[k] >= 0) return map[k]
  }
  for (let k = from; k < to; k += 1) if (map[k] >= 0) return map[k]
  return 0
}

/** Fallback for text the in-order pass could not place. Tables are the usual
 * case: the backend reads a table row by row across cells, pdf.js cell by
 * cell, so the two orders differ. Each line of the changed text is searched
 * on its own, and the match nearest the surrounding located text wins. */
function searchLines(text: string, hint: number, pageStream: Stream, pages: PageText[]): PageFragment[] {
  const fragments: PageFragment[] = []
  for (const line of text.split(/\n+/u)) {
    const key = line.normalize('NFKC').replace(/\s+/gu, '')
    if (key.length < 2) continue
    let best = -1
    for (let at = pageStream.text.indexOf(key); at >= 0; at = pageStream.text.indexOf(key, at + 1)) {
      if (best < 0 || Math.abs(at - hint) < Math.abs(best - hint)) best = at
    }
    if (best < 0) continue
    for (let p = best; p < best + key.length; p += 1) {
      const pageNumber = pages[pageStream.owner[p]].pageNumber
      const item = pageStream.item[p]
      const last = fragments.at(-1)
      if (last && last.pageNumber === pageNumber && last.item === item && pageStream.cpStart[p] >= last.start) {
        last.end = Math.max(last.end, pageStream.cpEnd[p])
      } else {
        fragments.push({ pageNumber, item, start: pageStream.cpStart[p], end: pageStream.cpEnd[p] })
      }
    }
  }
  return fragments
}

function locateCaret(
  at: number, from: number, to: number, nodeStream: Stream, map: Int32Array, pageStream: Stream, pages: PageText[],
): PageFragment | null {
  const fragment = (p: number, after: boolean): PageFragment => {
    const cp = after ? pageStream.cpEnd[p] : pageStream.cpStart[p]
    return { pageNumber: pages[pageStream.owner[p]].pageNumber, item: pageStream.item[p], start: cp, end: cp }
  }
  for (let k = from; k < to; k += 1) {
    if (nodeStream.cpStart[k] >= at && map[k] >= 0) return fragment(map[k], false)
  }
  for (let k = to - 1; k >= from; k -= 1) {
    if (nodeStream.cpStart[k] < at && map[k] >= 0) return fragment(map[k], true)
  }
  return null
}

/** Rectangle [x0, y0, x1, y1] in PDF user space covering code points [start, end)
 * of a text item; a caret (start === end) gives a zero-width rectangle.
 * `measure` returns the width of a string in the item's font at any size; when
 * absent, characters share the item width equally.
 * Convert to CSS pixels with viewport.convertToViewportRectangle(). */
export function fragmentRect(
  item: PageTextItem,
  start: number,
  end: number,
  measure?: (text: string) => number,
): [number, number, number, number] {
  const chars = cps(item.str)
  const widths = chars.map((ch) => {
    const width = measure ? measure(ch) : 1
    return Number.isFinite(width) && width > 0 ? width : 0
  })
  const total = widths.reduce((sum, width) => sum + width, 0)
  const offset = (index: number) => {
    const clamped = Math.max(0, Math.min(chars.length, index))
    if (!chars.length) return 0
    if (total <= 0) return (clamped / chars.length) * item.width
    let sum = 0
    for (let k = 0; k < clamped; k += 1) sum += widths[k]
    return (sum / total) * item.width
  }
  const [a, b, c, d, e, f] = item.transform
  const along = Math.hypot(a, b) || 1
  const up = Math.hypot(c, d) || 1
  const ux = a / along
  const uy = b / along
  const vx = c / up
  const vy = d / up
  const size = item.height > 0 ? item.height : up
  const x0 = offset(start)
  const x1 = offset(end)
  const corners = [
    [e + ux * x0 - vx * size * 0.25, f + uy * x0 - vy * size * 0.25],
    [e + ux * x1 - vx * size * 0.25, f + uy * x1 - vy * size * 0.25],
    [e + ux * x0 + vx * size * 0.95, f + uy * x0 + vy * size * 0.95],
    [e + ux * x1 + vx * size * 0.95, f + uy * x1 + vy * size * 0.95],
  ]
  const xs = corners.map(([x]) => x)
  const ys = corners.map(([, y]) => y)
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
}
