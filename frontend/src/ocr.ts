import type { AlignmentRow, CompactNode, StructuredResult, TableDiffResult } from './types'

export const OCR_LABEL = 'OCR thử nghiệm (Experimental)'
export const OCR_RELIABILITY_WARNING =
  'Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.'

const ocrEngineWarnings = new Set([
  'DPI_CLAMPED_BY_PIXEL_CAP',
  'EMPTY_RESULT',
  'LOW_CONFIDENCE',
  'VERIFICATION_BUDGET_REACHED',
  'VERIFICATION_PASS_DEGRADED',
  'VERIFICATION_TIMEOUT_DEGRADED',
])

export function isOcrWarning(warning: string): boolean {
  const code = warning.split(/[:\s]/u, 1)[0]
  return /(?:^|_)OCR(?:_|$)/u.test(code) || ocrEngineWarnings.has(code)
}

export function ocrPages(result: Pick<StructuredResult, 'old_document' | 'new_document' | 'ocr'>, side: 'old' | 'new'): ReadonlySet<number> {
  const doc = side === 'old' ? result.old_document : result.new_document
  const summaryPages = side === 'old' ? result.ocr?.old_pages : result.ocr?.new_pages
  const pages = new Set([...(doc.ocr_pages ?? []), ...(summaryPages ?? [])])
  for (const entry of doc.page_warnings ?? []) {
    if (entry.warnings.some(isOcrWarning)) pages.add(entry.page_number)
  }
  return pages
}

export function nodeUsesOcr(node: CompactNode | null, pages: ReadonlySet<number>): boolean {
  return Boolean(node?.warnings?.some(isOcrWarning) || node?.source_segments?.some(({ page }) => pages.has(page)))
}

export function rowHasOcrWarning(row: Partial<Pick<AlignmentRow, 'warnings' | 'review_reasons'>>): boolean {
  return Boolean(row.warnings?.some(isOcrWarning) || row.review_reasons?.some(isOcrWarning))
}

export function tableHasOcrWarning(table: TableDiffResult): boolean {
  return Boolean(table.warnings?.some(isOcrWarning))
}

export function hasOcrResult(result: StructuredResult): boolean {
  return Boolean(result.ocr)
    || Boolean(result.warnings?.some(isOcrWarning))
    || ocrPages(result, 'old').size > 0
    || ocrPages(result, 'new').size > 0
    || [result.old_document, result.new_document].some((doc) =>
      doc.warnings?.some(isOcrWarning) || doc.nodes.some((node) => node.warnings?.some(isOcrWarning)))
    || result.alignments.some((row) => rowHasOcrWarning(row) || row.table_diffs?.some(tableHasOcrWarning))
}
