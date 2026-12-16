import type { AlignmentRow, CompactDocument, CompactNode, OcrCorrections, OcrLine, OcrPage, OcrReviewItem, OcrReviewReason, StructuredResult } from './types'

export interface OcrAttentionItem {
  side: 'old' | 'new'
  pageNumber: number
  kind: 'failed' | 'timeout' | 'review'
  reviewCount: number
  meanConfidence: number | null
  message?: string
}

export interface OcrSummary {
  hasOcr: boolean
  oldPageCount: number
  newPageCount: number
  totalOcrPages: number
  failedPages: OcrAttentionItem[]
  reviewPages: OcrAttentionItem[]
  attentionItems: OcrAttentionItem[]
  totalReviewLines: number
  totalCorrectedLines: number
}

export function normalizeOcrMatchText(text: string): string {
  return text.normalize('NFKC').replace(/\s+/gu, ' ').trim().toLocaleLowerCase('vi-VN')
}

export function findOcrPage(doc: CompactDocument, pageNumber: number): OcrPage | undefined {
  return doc.ocr_pages?.find((page) => page.page_number === pageNumber)
}

export function summarizeOcrResult(
  result: StructuredResult,
  pendingCorrections?: OcrCorrections,
): OcrSummary {
  const oldPages = result.old_document.ocr_pages ?? []
  const newPages = result.new_document.ocr_pages ?? []
  const failedPages: OcrAttentionItem[] = []
  const reviewPages: OcrAttentionItem[] = []
  let totalReviewLines = 0
  let totalCorrectedLines = 0

  for (const [side, pages] of [['old', oldPages], ['new', newPages]] as const) {
    const sidePending = pendingCorrections?.[side] ?? {}
    for (const page of pages) {
      if (page.status === 'failed' || page.status === 'timeout') {
        failedPages.push({
          side,
          pageNumber: page.page_number,
          kind: page.status,
          reviewCount: 0,
          meanConfidence: page.mean_confidence,
          message: page.message,
        })
        continue
      }
      let reviewCount = 0
      for (const line of page.lines) {
        const isPendingCorrected = Object.hasOwn(sidePending, line.id)
        if (line.corrected || isPendingCorrected) totalCorrectedLines += 1
        if (line.needs_review) reviewCount += 1
      }
      totalReviewLines += reviewCount
      if (reviewCount > 0 || page.status === 'low_confidence') {
        reviewPages.push({
          side,
          pageNumber: page.page_number,
          kind: 'review',
          reviewCount,
          meanConfidence: page.mean_confidence,
          message: page.message,
        })
      }
    }
  }

  const attentionItems = [...failedPages, ...reviewPages]
  const totalOcrPages = oldPages.length + newPages.length

  return {
    hasOcr: totalOcrPages > 0,
    oldPageCount: oldPages.length,
    newPageCount: newPages.length,
    totalOcrPages,
    failedPages,
    reviewPages,
    attentionItems,
    totalReviewLines,
    totalCorrectedLines,
  }
}

export function ocrLinesForNode(node: CompactNode | null, doc: CompactDocument): OcrLine[] {
  if (!node || !doc.ocr_pages?.length) return []
  const nodeNorm = normalizeOcrMatchText(node.own_text)
  if (!nodeNorm) return []
  const nodePages = new Set(node.source_segments.map((seg) => seg.page))
  const candidatePages = nodePages.size > 0
    ? doc.ocr_pages.filter((page) => nodePages.has(page.page_number))
    : doc.ocr_pages

  const matched: OcrLine[] = []
  for (const page of candidatePages) {
    for (const line of page.lines) {
      const lineNorm = normalizeOcrMatchText(line.text)
      if (lineNorm.length < 2) continue
      if (nodeNorm.includes(lineNorm) || (nodeNorm.length >= 2 && lineNorm.includes(nodeNorm))) {
        matched.push(line)
      }
    }
  }
  return matched
}

export function nodeHasOcrNeedsReview(node: CompactNode | null, doc: CompactDocument): boolean {
  return ocrLinesForNode(node, doc).some((line) => line.needs_review)
}

/** Backend classification of this row's word changes that touch OCR lines (CONTRACT §4). */
export function ocrReviewForRow(row: AlignmentRow, result: StructuredResult): OcrReviewItem[] {
  if (!result.ocr_review?.length) return []
  const index = result.alignments.indexOf(row)
  return index < 0 ? [] : ocrReviewForRowIndex(result, index)
}

export function ocrReviewForRowIndex(result: StructuredResult, rowIndex: number): OcrReviewItem[] {
  if (!result.ocr_review?.length) return []
  const row = result.alignments[rowIndex]
  if (!row) return []
  return result.ocr_review.filter((item) => item.row === rowIndex && isPlausibleOcrItem(row, item))
}

/** Only these two reasons mean "Cần đối chiếu bản gốc"; `ocr_source` is informational. */
export function isOcrVerifyReason(reason: OcrReviewReason): boolean {
  return reason === 'ocr_variant' || reason === 'ocr_low_confidence'
}

/**
 * Defensive check: an `ocr_variant` ("may be an OCR misreading") only makes sense for a
 * replacement — a pure insert/delete (e.g. "không" removed) is a real change, never a misreading.
 * Items pointing at a missing word change are dropped.
 */
function isPlausibleOcrItem(row: AlignmentRow, item: OcrReviewItem): boolean {
  const change = row.word_changes?.[item.change]
  if (!change) return false
  if (item.reason === 'ocr_variant') {
    return change.type === 'replace' && change.old_span !== null && change.new_span !== null
  }
  return true
}

/** Parse word-change indices of a layout mark's change ids ("r3:w1" → row 3, change 1). */
export function wordChangeIndices(changeIds: readonly string[], rowIndex: number): number[] {
  const out: number[] = []
  for (const id of changeIds) {
    const match = /^r(\d+):w(\d+)$/u.exec(id)
    if (match && Number(match[1]) === rowIndex) out.push(Number(match[2]))
  }
  return out
}

/** ocr_review items for exactly the given word changes of a row (the selected change). */
export function ocrReviewForChanges(result: StructuredResult, rowIndex: number, changeIndices: readonly number[]): OcrReviewItem[] {
  if (changeIndices.length === 0) return []
  const wanted = new Set(changeIndices)
  return ocrReviewForRowIndex(result, rowIndex).filter((item) => wanted.has(item.change))
}

/** Number of word changes in the row that need checking against the original (variant / low confidence). */
export function ocrVerifyChangeCount(result: StructuredResult, rowIndex: number): number {
  const changes = new Set<number>()
  for (const item of ocrReviewForRowIndex(result, rowIndex)) {
    if (isOcrVerifyReason(item.reason)) changes.add(item.change)
  }
  return changes.size
}

export function totalOcrVerifyChangeCount(result: StructuredResult): number {
  let total = 0
  for (let index = 0; index < result.alignments.length; index += 1) total += ocrVerifyChangeCount(result, index)
  return total
}

export function ocrReviewReasonLabel(reason: OcrReviewReason): string {
  switch (reason) {
    case 'ocr_variant': return 'Có thể chỉ do OCR đọc nhầm (khác dấu, chữ hoa, dấu câu hoặc một chữ cái)'
    case 'ocr_low_confidence': return 'Chữ OCR độ tin cậy thấp ở vị trí thay đổi'
    case 'ocr_source': return 'Chữ lấy từ OCR'
  }
}

/** Row has at least one change that needs checking against the original image. */
export function rowHasOcrNeedsReview(row: AlignmentRow, result: StructuredResult): boolean {
  const index = result.alignments.indexOf(row)
  return index >= 0 && ocrVerifyChangeCount(result, index) > 0
}

export function ocrVerifyBadgeText(count: number): string {
  return `${count} thay đổi cần đối chiếu OCR`
}

/** CONTRACT §5: a corrected line whose text equals the OCR text was confirmed, not edited. */
export function ocrLineCorrectionLabel(line: Pick<OcrLine, 'text' | 'ocr_text' | 'corrected'>, pendingText?: string): string | null {
  const text = pendingText ?? (line.corrected ? line.text : undefined)
  if (text === undefined) return null
  const original = line.ocr_text ?? line.text
  return text.normalize('NFC') === original.normalize('NFC') ? 'Đã xác nhận' : 'Chữ OCR đã sửa'
}

export function countCorrections(corrections: OcrCorrections): number {
  return Object.keys(corrections.old).length + Object.keys(corrections.new).length
}

export function mergeCorrections(base: OcrCorrections, next: OcrCorrections): OcrCorrections {
  return {
    old: { ...base.old, ...next.old },
    new: { ...base.new, ...next.new },
  }
}

// Match parse_corrections on the server. Preserve case, signs, diacritics and punctuation.
function correctionText(text: string): string {
  // Python str.split() additionally treats U+001C–001F as whitespace.
  // oxlint-disable-next-line no-control-regex
  return text.normalize('NFC').replace(/[\p{White_Space}\u001c-\u001f]+/gu, ' ').replace(/^ | $/gu, '')
}

/** A 200 response can contain failed pages or omit lines. Only retire explicitly applied edits. */
export function reconcileCorrections(sent: OcrCorrections, result: StructuredResult) {
  const applied: OcrCorrections = { old: {}, new: {} }
  const pending: OcrCorrections = { old: { ...sent.old }, new: { ...sent.new } }
  for (const side of ['old', 'new'] as const) {
    const doc = side === 'old' ? result.old_document : result.new_document
    for (const page of doc.ocr_pages ?? []) {
      if (page.status === 'failed' || page.status === 'timeout') continue
      for (const line of page.lines) {
        if (!line.corrected || !Object.hasOwn(pending[side], line.id)) continue
        const edit = pending[side][line.id]
        const normalize = line.cell_boxes
          ? (text: string) => text.split('\t').map(correctionText).join('\t')
          : correctionText
        if (normalize(line.text) !== normalize(edit)) continue
        applied[side][line.id] = edit
        delete pending[side][line.id]
      }
    }
  }
  return { applied, pending }
}
