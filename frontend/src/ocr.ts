import type { AlignmentRow, CompactDocument, CompactNode, OcrCorrections, OcrLine, OcrPage, OcrReviewItem, StructuredResult } from './types'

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

/** Backend classification of this row's word changes that may come from OCR (accent/case variants, low confidence). */
export function ocrReviewForRow(row: AlignmentRow, result: StructuredResult): OcrReviewItem[] {
  if (!result.ocr_review?.length) return []
  const index = result.alignments.indexOf(row)
  return index < 0 ? [] : result.ocr_review.filter((item) => item.row === index)
}

export function ocrReviewReasonLabel(reason: OcrReviewItem['reason']): string {
  return reason === 'ocr_variant'
    ? 'Có thể chỉ do OCR đọc nhầm (khác dấu, chữ hoa, dấu câu hoặc một chữ cái)'
    : 'Chữ OCR độ tin cậy thấp ở vị trí thay đổi'
}

export function rowHasOcrNeedsReview(row: AlignmentRow, result: StructuredResult): boolean {
  if (ocrReviewForRow(row, result).length > 0) return true
  const oldNode = row.old_node_id
    ? result.old_document.nodes.find((node) => node.node_id === row.old_node_id) ?? null
    : null
  const newNode = row.new_node_id
    ? result.new_document.nodes.find((node) => node.node_id === row.new_node_id) ?? null
    : null
  return nodeHasOcrNeedsReview(oldNode, result.old_document)
    || nodeHasOcrNeedsReview(newNode, result.new_document)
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
