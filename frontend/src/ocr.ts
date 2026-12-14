import { codePointToUtf16Offsets, exactRawSpan, intersectSpan, ocrSpan, projectOcrBox, sliceCodePoints, validNonEmptySpan, validOcrTransform } from './evidence'
import type { AlignmentRow, CompactNode, Entity, OcrCriticalKind, OcrPageDetail, OcrPreview, OcrProvenance, OcrRecognition, OcrSideScope, OcrSpan, Span, StructuredResult, TableDiffResult } from './types'

export const OCR_LABEL = 'OCR thử nghiệm (Experimental)'
export const OCR_RELIABILITY_WARNING =
  'Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định, hoặc báo thay đổi không có thật. Hãy đối chiếu với các trang gốc.'

export const OCR_OVERLAY_REFUSAL =
  'Không thể chồng lớp hình học cho kết quả OCR này. Hãy dùng Toàn văn / Song song hoặc nhấn “Quay lại không gian OCR” để xem ảnh gốc.'

export type ResultSide = 'old' | 'new'

export const SOURCE_SIDE_LABELS: Record<ResultSide, string> = { old: 'Bản cũ', new: 'Bản mới' }

export const OCR_SOURCE_LABELS: Record<OcrProvenance, string> = {
  PDF_TEXT: 'Trích xuất trực tiếp', OCR: 'OCR thử nghiệm', USER_EDITED: 'Đã chỉnh sửa thủ công',
}

export const OCR_CRITICAL_LABELS: Record<OcrCriticalKind, string> = {
  money: 'Tiền tệ', date: 'Ngày tháng', number: 'Số liệu', percent: 'Phần trăm', negation: 'Phủ định',
}

export const OCR_LANGUAGE_LABELS = { vie: 'Tiếng Việt', eng: 'Tiếng Anh', 'vie+eng': 'Tiếng Việt + Tiếng Anh' }

interface SourceExcerpt {
  kind: OcrProvenance
  text: string
  raw: Span
  recognition: Span | null
}

export interface SourcePageEvidence {
  page: number
  excerpts: SourceExcerpt[]
  fallback: boolean
  warnings: string[]
  failedWarnings: string[]
}

type ComparedPage = OcrSideScope['pages'][number]

function sourcePageEvidence(page: ComparedPage): SourcePageEvidence {
  return {
    page: page.page, excerpts: [], fallback: false,
    warnings: [...new Set(page.warning_codes)],
    failedWarnings: [...new Set(page.failed_attempt_warning_codes)],
  }
}

// The comparison payload attests raw_exact against the active transcript. These
// excerpts refer to that transcript. A recognition offset is a candidate for a
// separate match against the committed review and original page artifacts.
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
      const { kind, span: [start, end], recognition_span } = runs[index]
      if (start >= raw.end) break
      if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || start >= end) continue
      const left = own.start + (Math.max(raw.start, start) - raw.start)
      const right = own.start + (Math.min(raw.end, end) - raw.start)
      if (left >= right) continue
      if (cursor < left && slice(cursor, left).trim()) evidence.fallback = true
      const part = { start: Math.max(raw.start, start), end: Math.min(raw.end, end) }
      const [origin, limit] = recognition_span ?? [NaN, NaN]
      const recognition = kind !== 'USER_EDITED' && Number.isSafeInteger(origin) && Number.isSafeInteger(limit)
        && origin >= 0 && limit - origin === end - start
        ? { start: origin + (part.start - start), end: origin + (part.end - start) } : null
      evidence.excerpts.push({ kind, text: slice(left, right), raw: part, recognition })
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
    if (!linked.length) continue
    const exact = linked.every((table) => table.assessment === 'STRUCTURED') ? pages.get(page.page) : undefined
    const evidence = exact ?? { ...sourcePageEvidence(page), fallback: true }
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

type EditExcerpt = ComparedPage['edits'][number]

export interface ScopedEvidence extends SourcePageEvidence {
  side: ResultSide
  context: ComparedPage
  critical: OcrCriticalKind[]
  edits: EditExcerpt[]
}

function scopedEvidence(side: ResultSide, scope: OcrSideScope, sources: SourcePageEvidence[], includeEdits: boolean): ScopedEvidence[] {
  return sources.flatMap((source) => {
    const context = scope.pages.find((page) => page.page === source.page && page.review_status !== 'EXCLUDED')
    if (!context) return []
    const intersects = (span: OcrSpan) => source.excerpts.some(({ raw }) => intersectSpan(raw, ocrSpan(span)))
    const critical = [...new Set((context.critical_spans ?? []).filter(({ span }) => intersects(span)).map(({ kind }) => kind))]
    const edits = includeEdits ? (context.edits ?? []).filter(({ transcript_span }) => !transcript_span || intersects(transcript_span)) : []
    return [{ ...source, side, context, critical, edits }]
  })
}

export function scanRowEvidence(
  scan: StructuredResult['scan_ocr'],
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  movedTables: { node: CompactNode; tableIndex: number }[] = [],
): ScopedEvidence[] {
  if (!scan) return []
  const old = scanSourceEvidence(scan.old, oldNode)
  const next = new Map(scanSourceEvidence(scan.new, newNode).map((entry) => [entry.page, entry]))
  for (const { node, tableIndex } of movedTables) {
    for (const entry of scanTableSourceEvidence(scan.new, node, tableIndex) ?? []) {
      const existing = next.get(entry.page)
      next.set(entry.page, existing ? {
        page: entry.page, excerpts: [...existing.excerpts, ...entry.excerpts],
        fallback: existing.fallback || entry.fallback,
        warnings: [...new Set([...existing.warnings, ...entry.warnings])],
        failedWarnings: [...new Set([...existing.failedWarnings, ...entry.failedWarnings])],
      } : entry)
    }
  }
  return [
    ...scopedEvidence('old', scan.old, old, true),
    ...scopedEvidence('new', scan.new, [...next.values()].sort((a, b) => a.page - b.page), true),
  ]
}

export function scanEntityEvidence(
  side: ResultSide, scope: OcrSideScope, entity: Entity | null, nodes: ReadonlyMap<string, CompactNode>,
): ScopedEvidence[] {
  if (!entity) return []
  const pages = new Map<number, SourcePageEvidence>()
  const target = { start: entity.char_start, end: entity.char_end }
  for (const evidence of entity.source_evidence) {
    const page = scope.pages.find((entry) => entry.page === evidence.page && entry.review_status !== 'EXCLUDED')
    if (!page) continue
    const source = pages.get(page.page) ?? sourcePageEvidence(page)
    pages.set(page.page, source)
    const node = nodes.get(evidence.source_node_id ?? '')
    const exactSegment = node && evidence.raw_exact && entity.evidence_scope === 'EXPLICIT'
      && node.source_segments.find((segment) => {
        if (segment.page !== page.page || !exactRawSpan(segment, { start: segment.own_start, end: segment.own_end })) return false
        const own = intersectSpan(target, { start: segment.own_start, end: segment.own_end })
        if (!own) return false
        const raw = exactRawSpan(segment, own)
        return raw?.start === evidence.raw_start && raw.end === evidence.raw_end
          && segment.clean_start + (own.start - segment.own_start) === evidence.clean_start
          && segment.clean_start + (own.end - segment.own_start) === evidence.clean_end
      })
    if (!node || !exactSegment || sliceCodePoints(node.own_text, codePointToUtf16Offsets(node.own_text), target) !== entity.raw_text) {
      source.fallback = true
      continue
    }
    const projected = scanSourceEvidence(scope, { ...node, source_segments: [exactSegment] }, target)[0]
    source.excerpts.push(...(projected?.excerpts ?? []))
    source.fallback ||= !projected?.excerpts.length || projected.fallback
  }
  return scopedEvidence(side, scope, [...pages.values()], false)
}

export function scopedCriticalLabel({ side, page, critical }: ScopedEvidence): string {
  return `${SOURCE_SIDE_LABELS[side]} · Trang ${page} · ${critical.map((kind) => OCR_CRITICAL_LABELS[kind]).join(', ')} cần đối chiếu với ảnh gốc.`
}

interface OriginalLineContext {
  preview: OcrPreview
  line: OcrRecognition['lines'][number]
  lineNumber: number
  edited: boolean
}

function contains(outer: Span, inner: Span): boolean {
  return inner.start >= outer.start && inner.end <= outer.end
}

// Offsets and text must agree in both immutable recognition and the committed review.
export function originalLineContext(
  page: ScopedEvidence, detail: OcrPageDetail | undefined, item: SourceExcerpt | EditExcerpt,
): OriginalLineContext | null {
  const { context } = page
  const preview = detail?.preview
  const recognition = detail?.recognition
  const review = detail?.review
  if (!preview || !recognition || !review || !detail.state.preview_ready
    || context.review_status !== 'CHECKED_AGAINST_IMAGE' || review.disposition !== context.review_status
    || detail.state.review_status !== context.review_status
    || detail.state.page !== page.page || preview.page !== page.page || recognition.page !== page.page
    || !context.recognition_revision || recognition.recognition_revision !== context.recognition_revision
    || review.recognition_revision !== context.recognition_revision || detail.state.recognition_revision !== context.recognition_revision
    || !context.review_revision || review.review_revision !== context.review_revision
    || detail.state.review_revision !== context.review_revision
    || recognition.source !== context.recognition_source
    || (recognition.status !== 'COMPLETE' && recognition.status !== 'PARTIAL')
    || recognition.status !== context.recognition_status
    || !validOcrTransform(preview, preview.width_px, preview.height_px)) return null

  const edited = 'before' in item
  const origin = edited ? item.recognition_span && ocrSpan(item.recognition_span) : item.recognition
  const active = edited ? item.transcript_span && ocrSpan(item.transcript_span) : item.raw
  const before = edited ? item.before : item.text
  const after = edited ? item.after : item.text
  if (!origin || !active || !before || !after || before.includes('\n') || after.includes('\n')) return null
  const activeOffsets = codePointToUtf16Offsets(review.text)
  if (sliceCodePoints(review.text, activeOffsets, active) !== after
    || sliceCodePoints(recognition.text, codePointToUtf16Offsets(recognition.text), origin) !== before) return null
  if (edited) {
    // Edit windows are context only. Require complete single lines on both sides.
    const left = activeOffsets[active.start]
    const right = activeOffsets[active.end]
    if ((left > 0 && review.text[left - 1] !== '\n')
      || (right < review.text.length && review.text[right] !== '\n')
      || !review.provenance_runs.some((run) => run.kind === 'USER_EDITED'
        && run.span[0] === active.start && run.span[1] === active.end)) return null
  } else if (!review.provenance_runs.some((run) => {
    const mapped = run.recognition_span && ocrSpan(run.recognition_span)
    return run.kind === item.kind && mapped && contains(ocrSpan(run.span), active)
      && mapped.end - mapped.start === run.span[1] - run.span[0]
      && mapped.start + (active.start - run.span[0]) === origin.start
      && contains(mapped, origin)
  })) return null
  const lines = recognition.lines.filter((line) => {
    const lineSpan = ocrSpan(line.span)
    return edited ? lineSpan.start === origin.start && lineSpan.end === origin.end
      : line.source === item.kind && contains(lineSpan, origin)
  })
  const line = lines[0]
  if (lines.length !== 1 || review.excluded_line_ids.includes(line.line_id)
    || !projectOcrBox(line.box, preview)) return null
  return { preview, line, lineNumber: recognition.lines.indexOf(line) + 1, edited }
}

export function scanMovedTableTargets(row: AlignmentRow, newNodes: ReadonlyMap<string, CompactNode>) {
  return (row.table_diffs ?? []).flatMap((table) => {
    const node = newNodes.get(table.new_node_id ?? '')
    return node && node.node_id !== row.new_node_id
      ? [{ node, tableIndex: table.new_table_index ?? table.table_index }] : []
  })
}
