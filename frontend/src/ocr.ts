import type { AlignmentRow, CompactNode, OcrSideScope, OcrSpan, StructuredResult, TableDiffResult } from './types'

export const OCR_LABEL = 'OCR thử nghiệm (Experimental)'
export const OCR_RELIABILITY_WARNING =
  'Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.'

export const OCR_OVERLAY_REFUSAL =
  'Không thể chồng lớp hình học cho kết quả OCR này. Hãy dùng Toàn văn / Song song hoặc nhấn “Quay lại không gian OCR” để xem ảnh gốc.'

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

type OcrPageSources = ReadonlySet<number> & { scanSpans?: ReadonlyMap<number, OcrSpan[]> }

export function ocrPages(
  result: Pick<StructuredResult, 'old_document' | 'new_document' | 'ocr' | 'scan_ocr'>,
  side: 'old' | 'new',
): OcrPageSources {
  if (result.scan_ocr) {
    const scanSpans = new Map<number, OcrSpan[]>()
    for (const page of result.scan_ocr[side].pages) {
      if (page.review_status === 'EXCLUDED') continue
      const spans = page.provenance_runs.filter((run) => run.kind === 'OCR').map((run) => run.span)
      if (spans.length) scanSpans.set(page.page, spans)
    }
    return Object.assign(new Set(scanSpans.keys()), { scanSpans })
  }
  const doc = side === 'old' ? result.old_document : result.new_document
  const summaryPages = side === 'old' ? result.ocr?.old_pages : result.ocr?.new_pages
  const pages = new Set([...(doc.ocr_pages ?? []), ...(summaryPages ?? [])])
  for (const entry of doc.page_warnings ?? []) {
    if (entry.warnings.some(isOcrWarning)) pages.add(entry.page_number)
  }
  return pages
}

export function nodeUsesOcr(node: CompactNode | null, pages: OcrPageSources): boolean {
  if (pages.scanSpans) {
    const { scanSpans } = pages
    return Boolean(node?.source_segments?.some((segment) =>
      segment.raw_exact && segment.raw_start < segment.raw_end
      && scanSpans.get(segment.page)?.some(([start, end]) => start < segment.raw_end && end > segment.raw_start)))
  }
  return Boolean(node?.warnings?.some(isOcrWarning) || node?.source_segments?.some(({ page }) => pages.has(page)))
}

export function rowHasOcrWarning(row: Partial<Pick<AlignmentRow, 'warnings' | 'review_reasons'>>): boolean {
  return Boolean(row.warnings?.some(isOcrWarning) || row.review_reasons?.some(isOcrWarning))
}

export function tableHasOcrWarning(table: TableDiffResult): boolean {
  return Boolean(table.warnings?.some(isOcrWarning))
}

export function hasOcrResult(result: StructuredResult): boolean {
  return Boolean(result.scan_ocr || result.ocr)
    || Boolean(result.warnings?.some(isOcrWarning))
    || ocrPages(result, 'old').size > 0
    || ocrPages(result, 'new').size > 0
    || [result.old_document, result.new_document].some((doc) =>
      doc.warnings?.some(isOcrWarning) || doc.nodes.some((node) => node.warnings?.some(isOcrWarning)))
    || result.alignments.some((row) => rowHasOcrWarning(row) || row.table_diffs?.some(tableHasOcrWarning))
}


export function excludedScanPages(scope: OcrSideScope): number[] {
  return scope.pages.filter((page) => page.review_status === 'EXCLUDED').map((page) => page.page)
}
