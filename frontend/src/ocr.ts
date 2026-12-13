import { codePointToUtf16Offsets, exactRawSpan, validNonEmptySpan } from './evidence'
import type { AlignmentRow, CompactNode, OcrProvenance, OcrSideScope, OcrSpan, Span, StructuredResult, TableDiffResult } from './types'

export const OCR_LABEL = 'OCR thử nghiệm (Experimental)'
export const OCR_RELIABILITY_WARNING =
  'Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.'

export const OCR_OVERLAY_REFUSAL =
  'Không thể chồng lớp hình học cho kết quả OCR này. Hãy dùng Toàn văn / Song song hoặc nhấn “Quay lại không gian OCR” để xem ảnh gốc.'

export type ResultSide = 'old' | 'new'

export const SOURCE_SIDE_LABELS: Record<ResultSide, string> = { old: 'Bản cũ', new: 'Bản mới' }

export interface SourcePageEvidence {
  page: number
  excerpts: { kind: OcrProvenance; text: string }[]
  fallback: boolean
  warnings: string[]
}

type ComparedPage = OcrSideScope['pages'][number]

function sourcePageEvidence(page: ComparedPage): SourcePageEvidence {
  return {
    page: page.page, excerpts: [], fallback: false,
    warnings: [...new Set([...page.warning_codes, ...page.failed_attempt_warning_codes])],
  }
}

// The comparison payload attests raw_exact against the active transcript. These
// excerpts refer to that transcript and carry no original-image coordinates.
export function scanSourceEvidence(
  scope: OcrSideScope | undefined,
  node: CompactNode | null,
  span?: Span,
): SourcePageEvidence[] {
  if (!scope || !node) return []
  const offsets = codePointToUtf16Offsets(node.own_text)
  const length = offsets.length - 1
  const target = span ?? { start: 0, end: length }
  if (!validNonEmptySpan(target, length)) return []
  const pages = new Map<number, SourcePageEvidence>()
  const slice = (start: number, end: number) => node.own_text.slice(offsets[start], offsets[end])
  for (const segment of node.source_segments) {
    const own = { start: Math.max(target.start, segment.own_start), end: Math.min(target.end, segment.own_end) }
    if (!validNonEmptySpan(own, length)) continue
    const page = scope.pages.find((entry) => entry.page === segment.page)
    if (!page || page.review_status === 'EXCLUDED') continue
    let evidence = pages.get(page.page)
    if (!evidence) {
      evidence = sourcePageEvidence(page)
      pages.set(page.page, evidence)
    }
    const raw = validNonEmptySpan({ start: segment.own_start, end: segment.own_end }, length)
      ? exactRawSpan(segment, own) : null
    if (!raw) {
      evidence.fallback = true
      continue
    }
    // Runs are ordered by offset. Start at the first run that could intersect.
    const runs = page.provenance_runs
    let low = 0
    let high = runs.length
    while (low < high) {
      const middle = Math.floor((low + high) / 2)
      if (runs[middle].span[1] <= raw.start) low = middle + 1
      else high = middle
    }
    let cursor = own.start
    for (let index = low; index < runs.length; index += 1) {
      const { kind, span: [start, end] } = runs[index]
      if (start >= raw.end) break
      if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || start >= end) continue
      const left = own.start + (Math.max(raw.start, start) - raw.start)
      const right = own.start + (Math.min(raw.end, end) - raw.start)
      if (left >= right) continue
      if (cursor < left && slice(cursor, left).trim()) evidence.fallback = true
      evidence.excerpts.push({ kind, text: slice(left, right) })
      cursor = right
    }
    if (cursor < own.end && slice(cursor, own.end).trim()) evidence.fallback = true
  }
  return [...pages.values()].sort((a, b) => a.page - b.page)
}

export function scanTableSourceEvidence(scope: OcrSideScope, node: CompactNode | null, tableIndex: number) {
  if (!node) return undefined
  const grid = node.table_grids?.[tableIndex]
  const pages = new Map((grid ? scanSourceEvidence(scope, node, grid.span) : [])
    .map((evidence) => [evidence.page, evidence] as const))
  for (const page of scope.pages) {
    if (page.review_status === 'EXCLUDED') continue
    const linked = page.tables?.filter((table) => table.node_id === node.node_id && table.table_index === tableIndex) ?? []
    if (!linked.length || (pages.has(page.page) && linked.every((table) => table.assessment === 'STRUCTURED'))) continue
    const evidence = sourcePageEvidence(page)
    evidence.fallback = true
    evidence.warnings = [...new Set([...evidence.warnings, ...linked.flatMap((table) => table.warning_codes)])]
    pages.set(page.page, evidence)
  }
  return [...pages.values()].sort((a, b) => a.page - b.page)
}

export function unresolvedTableRegions(scan: StructuredResult['scan_ocr']) {
  if (!scan) return []
  return (['old', 'new'] as const).flatMap((side) => scan[side].pages.flatMap((page) =>
    (page.tables ?? []).filter((table) => table.assessment === 'UNASSESSED')
      .map((table) => ({ ...table, side, page: page.page })),
  ))
}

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
