import { formatEntityValue } from './entityFormat'
import { renderEvidenceHtml, rowHasVisibleChange } from './evidence'
import {
  excludedScanPages, hasOcrResult, nodeUsesOcr, OCR_CRITICAL_LABELS, OCR_LABEL, OCR_LANGUAGE_LABELS,
  OCR_RELIABILITY_WARNING, OCR_SOURCE_LABELS, ocrPages, scanEntityEvidence, scanMovedTableTargets,
  scanRowEvidence, scopedCriticalLabel, SOURCE_SIDE_LABELS, type ScopedEvidence, type SourcePageEvidence, type ResultSide,
} from './ocr'
import { categoryLabel, changeTypeLabel, collectGlobalWarningEntries, documentPageWarnings, effectiveRowReviewItems, formatDeltaSummary, hasResultWarningsOrReview, incomingTableMovesForRow, incompleteSemanticMessage, isSemanticIncomplete, movedTextItemsForRow, nodeTypeLabel, priorityLabel, reasonLabel, scanWarningOrder, shouldShowRowReview, signalLabel } from './semanticStage'
import { buildTableViews, type TableDiffCellView } from './tableDiff'
import type { AlignmentRow, CompactNode, EntityDelta, ReviewPriority, StructuredResult } from './types'

export const MAX_B3_HTML_BYTES = 4 * 1024 * 1024
const reportPriorities = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'UNASSESSED'] as const

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character] ?? character))
}

function tableChipsHtml(chips: TableDiffCellView['chips']): string {
  return chips.map(({ code, label, tone }) =>
    `<span class="table-chip table-chip-${escapeHtml(tone)}" data-status="${escapeHtml(code)}">${escapeHtml(label)}</span>`,
  ).join(' ')
}

function tableValuesHtml({ oldText, newText, changed }: Omit<TableDiffCellView, 'chips'>): string {
  if (!changed) return escapeHtml(newText ?? oldText ?? '—')
  const oldValue = oldText != null ? `<span><small>Cũ</small><del class="diff-mark deleted">${escapeHtml(oldText || 'Trống')}</del></span>` : ''
  const newValue = newText != null ? `<span><small>Mới</small><ins class="diff-mark inserted">${escapeHtml(newText || 'Trống')}</ins></span>` : ''
  return `<div class="table-values">${oldValue}${newValue}</div>`
}

function tableCellHtml(cell: TableDiffCellView): string {
  return `<td${cell.chips.length ? ' class="table-emphasis"' : ''}>${tableValuesHtml(cell)}${tableChipsHtml(cell.chips)}</td>`
}

function moveNoteHtml(
  text: string,
  shortLabel: string,
  targetRowIndex: number | null,
  linkableIndices: ReadonlySet<number>,
): string {
  const canLink = targetRowIndex !== null && Number.isInteger(targetRowIndex) && targetRowIndex >= 0 && linkableIndices.has(targetRowIndex)
  const jumpHtml = canLink ? ` · <a href="#alignment-${targetRowIndex}">Đi tới ${escapeHtml(shortLabel)}</a>` : ''
  return `<p class="move-note">${escapeHtml(text)}${jumpHtml}</p>`
}

function tableDiffsHtml(
  row: AlignmentRow,
  result: StructuredResult,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
  linkableIndices: ReadonlySet<number>,
): string {
  return buildTableViews(row.table_diffs, oldNode, newNode, { row, result }).map((table) => {
    const ocrLabel = table.usesOcr ? `<small><strong class="review-flag">${escapeHtml(OCR_LABEL)}</strong></small>` : ''
    const heading = `<h3>${escapeHtml(table.title)}</h3>${ocrLabel}${table.mapping ? `<small>${escapeHtml(table.mapping)}</small>` : ''}${tableChipsHtml(table.chips)}`
    const provenance = table.provenance ? (['old', 'new'] as const).flatMap((side) =>
      (table.provenance?.[side] ?? []).map((page) =>
        `<p class="table-provenance">${escapeHtml(scopedPageLabel(page, side))}</p>`)).join('') : ''
    const movedNote = table.movedTo
      ? moveNoteHtml(table.movedTo.text, table.movedTo.shortLabel, table.movedTo.rowIndex, linkableIndices)
      : ''
    const warning = table.warning ? `<p class="warnings" role="status">${escapeHtml(table.warning)}</p>` : ''
    if (!table.rows.length && !table.columns.length) {
      return `<section class="table-diff">${heading}${provenance}${movedNote}${warning || '<p>Chưa có dữ liệu hàng để hiển thị.</p>'}</section>`
    }
    const headers = table.columns.map((column) => {
      const label = column.values.oldText || column.values.newText ? tableValuesHtml(column.values) : escapeHtml(column.label)
      return `<th scope="col">${label}${column.mapping ? `<small>${escapeHtml(column.mapping)}</small>` : ''}${tableChipsHtml(column.chips)}</th>`
    }).join('')
    const rows = table.rows.map((tableRow) => {
      const label = tableRow.key ? `<strong>${escapeHtml(tableRow.key)}</strong>` : ''
      return `<tr><th scope="row">${label}<small>${escapeHtml(tableRow.mapping)}</small>${tableChipsHtml([tableRow.status, ...tableRow.chips])}</th>${tableRow.cells.map(tableCellHtml).join('')}${table.hasFallback ? tableCellHtml(tableRow.fallback) : ''}</tr>`
    }).join('')
    return `<section class="table-diff">${heading}${provenance}${movedNote}${warning}<div class="table-scroll"><table aria-label="${escapeHtml(table.shortTitle)}"><thead><tr><th scope="col">Hàng</th>${headers}${table.hasFallback ? '<th scope="col">Nội dung hàng</th>' : ''}</tr></thead><tbody>${rows}</tbody></table></div></section>`
  }).join('')
}

const tableReportCss = `
.table-diff { margin-top: 16px; font-size: 13px; }
.table-diff h3 { margin: 0 0 6px; }
.table-diff small { display: block; font-weight: normal; }
.table-scroll { overflow-x: auto; }
.table-diff table { width: 100%; border-collapse: collapse; margin-top: 8px; }
.table-diff th, .table-diff td { border: 1px solid #d6dfe9; padding: 6px; min-width: 6rem; text-align: left; vertical-align: top; white-space: pre-wrap; overflow-wrap: anywhere; }
.table-diff th { background: #f0f5fe; }
.table-diff ins { text-decoration: none; }
.table-values { display: flex; gap: 5px; }
.table-values > span { flex: 1; min-width: 0; }
.table-chip { display: inline-block; font-size: .85em; padding: 1px 5px; margin-top: 2px; border: 1px solid currentColor; border-radius: 4px; font-weight: 600; }
.table-chip-added { color: #2c6840; }
.table-chip-deleted, .table-chip-critical { color: #8e3f42; }
.table-chip-modified, .table-chip-high { color: #865d1c; }
.table-chip-moved, .table-chip-moved_and_modified { color: #5c4da5; }
.table-emphasis { background: #fff7e8; font-variant-numeric: tabular-nums; }
.table-emphasis .table-values { font-weight: 700; }
.move-notes { display: grid; gap: 4px; margin: 8px 0; }
.move-note { margin: 6px 0; padding: 6px 10px; border-radius: 6px; background: #f4f2fc; border: 1px solid #e2dcf8; color: #4a3d8f; font-size: 13px; overflow-wrap: anywhere; }
.move-notes .move-note { margin: 0; }
.move-note a { color: #2f6fed; font-weight: 600; text-decoration: underline; }
@media print {
  article:has(.table-diff) { break-inside: auto; }
  .table-diff h3 { break-after: avoid; }
  .table-scroll { overflow: visible; }
  .table-diff table { table-layout: fixed; font-size: 8pt; }
  .table-diff thead { display: table-header-group; }
  .table-diff tr { break-inside: avoid; }
  .table-diff th, .table-diff td { min-width: 0; padding: 3px; }
  .table-values { display: block; }
  .table-values > span { display: block; }
}
`

function deltaHtml(delta: EntityDelta, evidenceLabels: string[] = []): string {
  const formattedSummary = formatDeltaSummary(delta.summary)
  const summary = formattedSummary ? ` — ${escapeHtml(formattedSummary)}` : ''
  return `<li data-signal="${escapeHtml(delta.signal_type)}"><strong>${escapeHtml(signalLabel(delta.signal_type))}</strong> · ${escapeHtml(formatEntityValue(delta.old_entity))} → ${escapeHtml(formatEntityValue(delta.new_entity))}${summary}${delta.old_entity?.is_ambiguous || delta.new_entity?.is_ambiguous ? ' <em>cần xem lại</em>' : ''}${evidenceLabels.length ? ` · ${escapeHtml(evidenceLabels.join(' · '))}` : ''}</li>`
}

function indexNodes(nodes: CompactNode[]): Map<string, CompactNode> {
  return new Map(nodes.map((node) => [node.node_id, node]))
}

function rowLabel(node: CompactNode, nodes: Map<string, CompactNode>): string {
  const parent = node.parent_id ? nodes.get(node.parent_id) : undefined
  const article = parent?.node_type === 'ARTICLE' ? parent : undefined
  const section = node.section_context || article?.section_context
  const number = node.node_type === 'CLAUSE' && node.number_label
    ? `khoản ${node.number_label}`
    : node.number_label
  const label = [article?.number_label, number].filter(Boolean).join(', ')
  const title = node.title === node.number_label || node.title === label || node.title === section ? null : node.title
  return [section, label === section ? null : label, title].filter(Boolean).join(' · ') || nodeTypeLabel(node.node_type)
}

function pageLabel(node: CompactNode | null, ocrPageNumbers: ReadonlySet<number>): string {
  if (!node) return 'Không có nguồn tương ứng'
  const pages = [...new Set(node.source_segments.map((segment) => segment.page))]
  const label = pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang nguồn'
  return nodeUsesOcr(node, ocrPageNumbers) ? `${label} · ${OCR_LABEL}` : label
}

export function buildHtmlReport(result: StructuredResult, timestamp = ''): string {
  const scan = result.scan_ocr
  const oldOcrPages = ocrPages(result, 'old')
  const newOcrPages = ocrPages(result, 'new')
  const oldNodes = indexNodes(result.old_document.nodes)
  const newNodes = indexNodes(result.new_document.nodes)
  const findNode = (nodes: Map<string, CompactNode>, id: string | null) => nodes.get(id ?? '') ?? null
  const scanRows = new Map<AlignmentRow, ScopedEvidence[]>()
  if (scan) for (const row of result.alignments) {
    scanRows.set(row, scanRowEvidence(scan, findNode(oldNodes, row.old_node_id), findNode(newNodes, row.new_node_id),
      scanMovedTableTargets(row, newNodes)))
  }
  const reviewRow = (row: AlignmentRow) => shouldShowRowReview(row, result)
    || Boolean(scanRows.get(row)?.some(({ critical, warnings, failedWarnings }) => critical.length || warnings.length || failedWarnings.length))
  const crossTableDestNewIds = new Set<string>()
  for (const row of result.alignments) {
    for (const td of row.table_diffs ?? []) {
      if (td.new_node_id != null && td.new_node_id !== row.new_node_id) {
        crossTableDestNewIds.add(td.new_node_id)
      }
    }
  }
  const reportEntries = result.alignments
    .map((row, alignmentIndex) => ({ row, alignmentIndex }))
    .filter(({ row }) =>
      rowHasVisibleChange(row)
      || reviewRow(row)
      || Boolean(scanRows.get(row)?.some(({ fallback, excerpts }) => fallback || excerpts.some(({ kind }) => kind !== 'PDF_TEXT')))
      || Boolean(row.table_diffs?.length)
      || Boolean(row.moved_text?.length)
      || (row.new_node_id !== null && crossTableDestNewIds.has(row.new_node_id)),
    )
  const renderedIndices = new Set(reportEntries.map(({ alignmentIndex }) => alignmentIndex))
  const jumpTargetIndices = new Set<number>()
  for (const { row } of reportEntries) {
    for (const item of movedTextItemsForRow(row, result)) {
      if (item.targetRowIndex !== null && renderedIndices.has(item.targetRowIndex)) jumpTargetIndices.add(item.targetRowIndex)
    }
    for (const item of incomingTableMovesForRow(row, result)) {
      if (item.targetRowIndex !== null && renderedIndices.has(item.targetRowIndex)) jumpTargetIndices.add(item.targetRowIndex)
    }
    for (const td of row.table_diffs ?? []) {
      if (td.new_node_id != null && td.new_node_id !== row.new_node_id) {
        const targetIdx = result.alignments.findIndex((r) => r.new_node_id === td.new_node_id)
        if (targetIdx >= 0 && renderedIndices.has(targetIdx)) jumpTargetIndices.add(targetIdx)
      }
    }
  }
  const changedCount = result.alignments.filter((row) => rowHasVisibleChange(row)).length
  const reviewCount = result.alignments.filter(reviewRow).length
  const pageWarnings = documentPageWarnings(result)
  if (scan) for (const side of ['old', 'new'] as const) {
    for (const page of scan[side].pages) {
      const tableCodes = new Set((page.tables ?? []).flatMap((table) => table.warning_codes))
      const existing = pageWarnings.find((entry) => entry.side === side && entry.page === page.page && !entry.failedAttempt)
      if (tableCodes.size && existing) existing.warnings = [...new Set([...existing.warnings, ...tableCodes])]
      else if (tableCodes.size) pageWarnings.push({ side, page: page.page, warnings: [...tableCodes] })
    }
  }
  const pageCodeSet = new Set<string>(pageWarnings.flatMap((entry) => entry.warnings))
  const globalEntries = collectGlobalWarningEntries(result, { pageCodes: pageCodeSet })
  const reportSourcePrefix: Record<typeof globalEntries[number]['source'], string> = {
    old: 'Phiên bản cũ',
    new: 'Phiên bản mới',
    both_docs: 'Phiên bản cũ, Phiên bản mới',
    routing: 'Định tuyến',
    top: 'Tổng hợp',
  }
  const warningItems = [
    ...globalEntries.map((entry) => {
      const body = escapeHtml(entry.codes.map(reasonLabel).join(' · '))
      return entry.showSource
        ? `<li>${reportSourcePrefix[entry.source]}: ${body}</li>`
        : `<li>${body}</li>`
    }),
    ...pageWarnings.map((entry) => `<li>${entry.side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'} · Trang ${escapeHtml(String(entry.page))}: ${escapeHtml(entry.warnings.map(reasonLabel).join(' · '))}</li>`),
  ]
  const warningsHtml = !scan && warningItems.length ? `<section class="warnings"><h2>Cảnh báo tài liệu và trang</h2><ul>${warningItems.join('')}</ul></section>` : ''
  const emptyListMessage = scan
    ? '<p>Không có bản ghi điều khoản trong báo cáo. Hãy kiểm tra phạm vi và cảnh báo ở trên.</p>'
    : hasResultWarningsOrReview(result)
    ? warningItems.length > 0
      ? '<p>Không có bản ghi điều khoản để đối chiếu; vui lòng kiểm tra các cảnh báo tài liệu và trang ở trên.</p>'
      : '<p>Không có bản ghi điều khoản để đối chiếu trực tiếp; kết quả cần kiểm tra thủ công.</p>'
    : '<p>Hai phiên bản không có thay đổi và không có mục cần xem lại.</p>'
  const encoder = new TextEncoder()
  const articleChunks = reportEntries.map(({ row, alignmentIndex }) => {
    const oldNode = row.old_node_id ? oldNodes.get(row.old_node_id) ?? null : null
    const newNode = row.new_node_id ? newNodes.get(row.new_node_id) ?? null : null
    const showReview = reviewRow(row)
    const reviewItems = showReview ? effectiveRowReviewItems(row, result) : []
    const scoped = scanRows.get(row) ?? []
    const sourceHtml = scoped.length
      ? `<ul aria-label="Bằng chứng nguồn">${scoped.map((page) => `<li>${escapeHtml(scopedPageLabel(page, page.side))}${page.critical.length
        ? ` <strong class="review-flag">${escapeHtml(scopedCriticalLabel(page))}</strong>` : ''}</li>`).join('')}</ul>`
      : ''
    const reviewHtml = showReview
      ? `<p class="review-reasons"><strong>Cần xem lại:</strong> ${escapeHtml(reviewItems.length ? reviewItems.map(reasonLabel).join(' · ') : 'Cần kiểm tra thủ công.')}</p>`
      : ''
    const rowMoveNotes = [
      ...movedTextItemsForRow(row, result),
      ...incomingTableMovesForRow(row, result),
    ].map((item) => moveNoteHtml(item.text, item.shortLabel, item.targetRowIndex, renderedIndices))
    const moveNotesHtml = rowMoveNotes.length ? `<div class="move-notes">${rowMoveNotes.join('')}</div>` : ''
    const rowChangeTypes = row.change_types ?? []
    const typeNote = row.category === 'UNCHANGED' && rowChangeTypes.length > 0
      ? ` (${rowChangeTypes.map(changeTypeLabel).join(', ')})`
      : ''
    const changeTypeAttr = rowChangeTypes.length > 0
      ? ` data-change-types="${escapeHtml(rowChangeTypes.join(','))}"`
      : ''
    const articleIdAttr = jumpTargetIndices.has(alignmentIndex) ? ` id="alignment-${alignmentIndex}"` : ''
    const label = oldNode ? rowLabel(oldNode, oldNodes) : newNode ? rowLabel(newNode, newNodes) : nodeTypeLabel(row.node_type)
    const deltaList = row.entity_deltas.map((delta) => {
      if (!scan) return deltaHtml(delta)
      const evidence = [
        ...scanEntityEvidence('old', scan.old, delta.old_entity, oldNodes),
        ...scanEntityEvidence('new', scan.new, delta.new_entity, newNodes),
      ]
      const labels = evidence.flatMap((page) => [
        scopedPageLabel(page, page.side),
        ...(page.critical.length ? [scopedCriticalLabel(page)] : []),
      ])
      return deltaHtml(delta, labels)
    })
    const html = `<article${articleIdAttr}><h2>${escapeHtml(label)}</h2><p><strong data-category="${escapeHtml(row.category)}"${changeTypeAttr}>${escapeHtml(categoryLabel(row.category) + typeNote)}</strong> · <span data-priority="${escapeHtml(row.review_priority)}">${escapeHtml(priorityLabel(row.review_priority))}</span>${showReview ? ' · <span class="review-flag">cần xem lại</span>' : ''}</p>${reviewHtml}${sourceHtml}${moveNotesHtml}<div class="side-by-side"><section><h3>Phiên bản cũ · ${escapeHtml(pageLabel(oldNode, oldOcrPages))}</h3><pre>${renderEvidenceHtml(oldNode, 'old', row, result.relations, escapeHtml, newNode)}</pre></section><section><h3>Phiên bản mới · ${escapeHtml(pageLabel(newNode, newOcrPages))}</h3><pre>${renderEvidenceHtml(newNode, 'new', row, result.relations, escapeHtml, oldNode)}</pre></section></div>${tableDiffsHtml(row, result, oldNode, newNode, renderedIndices)}${deltaList.length ? `<ul>${deltaList.join('')}</ul>` : ''}</article>`
    return { html, alignmentIndex, bytes: encoder.encode(html).length, priority: row.review_priority, kept: false }
  })
  const tableStatuses = result.alignments.flatMap((r) => (r.table_diffs ?? []).map((td) => td.table_status))
  const hasResourcePartial =
    result.routing_metadata?.processing_status === 'PARTIAL'
    || (result.routing_metadata?.limitations?.length ?? 0) > 0
    || tableStatuses.includes('INCOMPLETE_BUDGET')
  const hasRefusedTable = tableStatuses.includes('REFUSED_IRREGULAR')
  const partialDisclaimer = isSemanticIncomplete(result)
    ? `<p class="disclaimer">${escapeHtml(incompleteSemanticMessage)}</p>`
    : hasResourcePartial && hasRefusedTable
      ? '<p class="disclaimer">Chỉ xử lý một phần do giới hạn tài nguyên và có bảng cấu trúc không đều; cần kiểm tra thủ công.</p>'
      : hasResourcePartial
        ? '<p class="disclaimer">Chỉ xử lý một phần do giới hạn tài nguyên; cần kiểm tra thủ công.</p>'
        : hasRefusedTable
          ? '<p class="disclaimer">Có bảng chưa đối chiếu đầy đủ do cấu trúc bảng không đều; cần kiểm tra thủ công.</p>'
          : ''
  const scopeDisclaimer = result.scope_notice ? `<p class="disclaimer">${escapeHtml(scan ? result.scope_notice.slice(0, 2048) : result.scope_notice)}</p>` : ''
  const ocrDisclaimer = hasOcrResult(result)
    ? `<p class="disclaimer"><strong>${escapeHtml(OCR_LABEL)}</strong> · ${escapeHtml(OCR_RELIABILITY_WARNING)}</p>`
    : ''
  const scopedMetadata = scan ? scanMetadataHtml(scan) : ''
  const escapedMetadata = (value: string) => escapeHtml(scan ? value.slice(0, 256) : value)
  const prefix = `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><meta name="referrer" content="no-referrer"><title>ContractDiff · Báo cáo so sánh</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#141d2b}article{border:1px solid #dde3ec;border-radius:10px;padding:16px;margin:12px 0;break-inside:avoid}em,.review-flag{color:#694108;font-weight:600}.disclaimer,.warnings{background:#fef6e6;border:1px solid #e5c67e;color:#694108;padding:12px;border-radius:8px;font-size:13px;margin:12px 0}.warnings h2{font-size:14px;margin:0 0 6px}.warnings ul{margin:0;padding-left:18px}.review-reasons{background:#fef6e6;border:1px solid #e5c67e;border-radius:6px;padding:8px 10px;font-size:13px;color:#694108}.side-by-side{display:grid;grid-template-columns:1fr 1fr;gap:12px}.side-by-side section{border:1px solid #dde3ec;border-radius:8px;padding:12px}.side-by-side h3{font-size:13px;margin:0 0 8px}.side-by-side pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.6 ui-monospace,monospace;margin:0;color:#141d2b}.diff-mark{padding:1px 2px;border-radius:2px}.diff-mark.deleted{background:#fce8e9;color:#881d24;text-decoration:line-through}.diff-mark.inserted{background:#e6f4ea;color:#14532d;border-bottom:1.5px solid #2b8a4b}.diff-mark.modified{background:#fef2d6;color:#694108;border-bottom:1.5px dotted #b8740f}.diff-mark.label{background:#e6f0fb;color:#184575;font-weight:600}.diff-mark.format{background:#edf0f4;color:#3e4c5e;border-bottom:1px dashed #697a91}.diff-mark.move,.diff-mark.split-merge{background:#edeafd;color:#3d2c85}.diff-anchor{display:inline-block;color:#1d56b8;font-weight:700;padding:0 1px}@media(max-width:700px){.side-by-side{grid-template-columns:1fr}}@media print{body{margin:0;max-width:none;padding:0;color:#000}article,.warnings,.disclaimer,.review-reasons{break-inside:avoid}}${tableReportCss}</style></head><body><h1>ContractDiff · Báo cáo so sánh</h1><p>${changedCount} thay đổi · ${reviewCount} cần xem lại · schema ${escapedMetadata(result.b3_schema_version)}${timestamp ? ` · ${escapedMetadata(timestamp)}` : ''}</p><p class="disclaimer">Phân loại review chỉ là tín hiệu kỹ thuật, không phải tư vấn pháp lý.</p>${scopeDisclaimer}${ocrDisclaimer}${partialDisclaimer}${scopedMetadata}${warningsHtml}`
  const suffix = `<footer><small>Entity rules ${escapedMetadata(result.entity_rules_version)} · Priority rules ${escapedMetadata(result.priority_rules_version)}</small></footer></body></html>`
  if (scan) {
    const warnings = [
      ...globalEntries.flatMap((entry) => entry.codes.map((code) => ({
        code, location: entry.showSource ? reportSourcePrefix[entry.source] : '',
      }))),
      ...pageWarnings.flatMap((entry) => entry.warnings.map((code) => ({
        code,
        location: `${SOURCE_SIDE_LABELS[entry.side]} · Trang ${entry.page}${entry.failedAttempt ? ' · Lần thử không thành công' : ''}`,
      }))),
    ]
    return fitScopedReport(scan, prefix, suffix, articleChunks, warnings, emptyListMessage, encoder)
  }
  return fitArticles(prefix, suffix, articleChunks, emptyListMessage, encoder)
}

interface ReportArticle {
  html: string
  alignmentIndex: number
  bytes: number
  priority: ReviewPriority
  kept: boolean
}

function fitArticles(prefix: string, suffix: string, articleChunks: ReportArticle[], emptyListMessage: string, encoder: TextEncoder): string {
  if (!articleChunks.length) return `${prefix}${emptyListMessage}${suffix}`

  const availableBytes = MAX_B3_HTML_BYTES - encoder.encode(prefix).length - encoder.encode(suffix).length
  if (articleChunks.reduce((size, chunk) => size + chunk.bytes, 0) <= availableBytes) {
    return `${prefix}${articleChunks.map(({ html }) => html).join('')}${suffix}`
  }

  const omitted: Record<ReviewPriority, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, UNASSESSED: 0 }
  const truncationNotice = () => {
    const counts = reportPriorities.map((priority) => `${priority} ${omitted[priority]}`).join(' · ')
    return `<p class="warnings">Báo cáo HTML đã đạt giới hạn 4 MiB. Số mục bị lược bỏ theo mức ưu tiên: ${counts}. Vui lòng xem chi tiết trực tiếp trên giao diện.</p>`
  }
  for (const chunk of articleChunks) omitted[chunk.priority]++
  // Reserve space using the largest possible count for each priority.
  let remainingBytes = availableBytes - encoder.encode(truncationNotice()).length
  for (const priority of reportPriorities) {
    for (const chunk of articleChunks) {
      if (chunk.priority !== priority || chunk.bytes > remainingBytes) continue
      chunk.kept = true
      remainingBytes -= chunk.bytes
      omitted[priority]--
    }
    if (omitted[priority]) break
  }
  const keptIndices = new Set(articleChunks.filter(({ kept }) => kept).map(({ alignmentIndex }) => alignmentIndex))
  const keptHtml = articleChunks
    .filter(({ kept }) => kept)
    .map(({ html }) => html.replace(/ · <a href="#alignment-(\d+)">[^<]*<\/a>/g, (match, idText) => (keptIndices.has(Number(idText)) ? match : '')))
    .join('')
  return `${prefix}${keptHtml}${truncationNotice()}${suffix}`
}

function scopedPageLabel(page: SourcePageEvidence, side: ResultSide): string {
  const sources = [...new Set(page.excerpts.map(({ kind }) => OCR_SOURCE_LABELS[kind]))]
  if (page.fallback || !sources.length) sources.push('Tham chiếu theo trang')
  return [SOURCE_SIDE_LABELS[side], `Trang ${page.page}`, ...sources].join(' · ')
}

type Scan = NonNullable<StructuredResult['scan_ocr']>

const reviewLabels = {
  CHECKED_AGAINST_IMAGE: 'Đã đối chiếu ảnh gốc',
  CONFIRMED_BLANK: 'Đã xác nhận trang trống',
  EXCLUDED: 'Đã loại trừ',
  UNREVIEWED: 'Chưa đối chiếu',
}
const statusLabels = { COMPLETE: 'Hoàn tất', PARTIAL: 'Chưa hoàn tất', FAILED: 'Lỗi', CANCELLED: 'Đã hủy' }

function scanMetadataHtml(scan: Scan): string {
  const rangeLabel = ({ first_page, last_page }: Scan['old']['range']) =>
    first_page === last_page ? String(first_page) : `${first_page}–${last_page}`
  const sides = (['old', 'new'] as const).map((side) => {
    const { selection, range, physical_page_count, pages, edits_truncated } = scan[side]
    const excluded = excludedScanPages(scan[side])
    const edited = pages.reduce((count, page) => count + page.edited_line_count, 0)
    const language = 'language' in selection ? OCR_LANGUAGE_LABELS[selection.language] : 'PDF kỹ thuật số'
    const summary = [
      `Đã chọn trang ${rangeLabel(selection)}`, `So sánh trang ${rangeLabel(range)} / ${physical_page_count}`, language,
      ...('language' in selection ? [`${edited} dòng đã sửa`] : []),
      ...(excluded.length ? [`Đã loại trừ trang ${excluded.join(', ')}`] : []),
    ]
    const rows = pages.map((page) => {
      const labels = [
        page.review_status && reviewLabels[page.review_status],
        page.recognition_status && statusLabels[page.recognition_status],
        page.recognition_source && `Nguồn nhận dạng ban đầu · ${OCR_SOURCE_LABELS[page.recognition_source]}`,
        ...new Set(page.provenance_runs.map(({ kind }) => OCR_SOURCE_LABELS[kind])),
        page.edited_line_count > 0 && `${page.edited_line_count} dòng đã sửa`,
        (page.excluded_line_ids?.length ?? 0) > 0 && `${page.excluded_line_ids.length} dòng đã loại trừ`,
      ].filter(Boolean)
      const critical = [...new Set((page.critical_spans ?? []).map(({ kind }) => OCR_CRITICAL_LABELS[kind]))]
      if (critical.length) labels.push(`Cần đối chiếu ${critical.join(', ')} với ảnh gốc`)
      const tables = page.tables ?? []
      const unassessed = tables.filter(({ assessment }) => assessment === 'UNASSESSED').length
      if (unassessed) labels.push(`Vùng bảng chưa đối chiếu · ${unassessed}`)
      const structured = tables.filter(({ assessment }) => assessment === 'STRUCTURED').length
      if (structured) labels.push(`Vùng bảng có cấu trúc · ${structured}`)
      return `<li>Trang ${escapeHtml(String(page.page))}${labels.length ? ` · ${escapeHtml(labels.join(' · '))}` : ''}</li>`
    })
    return `<h3>${SOURCE_SIDE_LABELS[side]}</h3><p>${escapeHtml(summary.join(' · '))}</p><ul>${rows.join('')}</ul>${edits_truncated
      ? '<p class="warnings">Đoạn hiệu đính đã bị lược bớt trong dữ liệu so sánh.</p>' : ''}`
  })
  return `<section><h2>Phạm vi so sánh OCR</h2>${scan.processing_status !== 'COMPLETE'
    ? '<p class="warnings">Nhận dạng OCR chưa hoàn tất.</p>' : ''}${sides.join('')}</section>`
}

function fitScopedReport(
  scan: Scan,
  prefix: string,
  suffix: string,
  articles: ReportArticle[],
  warnings: { code: string; location: string }[],
  emptyListMessage: string,
  encoder: TextEncoder,
): string {
  const bytes = (value: string) => encoder.encode(value).length
  const warningsStart = '<section class="warnings"><h2>Cảnh báo tài liệu và trang</h2><ul>'
  const warningsEnd = '</ul></section>'
  const warningOmitted = '<li>Một số chi tiết cảnh báo đã bị lược bớt do giới hạn 4 MiB.</li>'
  const auditStart = '<section><h2>OCR gốc → Đã sửa</h2><ul>'
  const auditEnd = '</ul></section>'
  const auditNotice = (count: number) => `<p class="warnings">Đã lược bỏ ${count} đoạn hiệu đính do giới hạn 4 MiB.</p>`
  const audit = (['old', 'new'] as const).flatMap((side) => scan[side].pages.flatMap((page) =>
    (page.edits ?? []).map(({ before, after, transcript_span }) => ({
      side, page: page.page, source: page.recognition_source, before, after, pageOnly: !transcript_span,
    }))))
  const reservedAudit = audit.length ? bytes(auditNotice(audit.length)) : 0
  const availableWarnings = MAX_B3_HTML_BYTES - bytes(prefix + suffix + warningsStart + warningsEnd + warningOmitted)
    - reservedAudit - bytes(emptyListMessage) - (articles.length ? 1024 : 0)
  let warningBytes = 0
  let skippedWarning = false
  const keptWarnings: string[] = []
  for (const { code, location } of warnings.sort((a, b) => scanWarningOrder(a.code) - scanWarningOrder(b.code))) {
    const html = `<li>${escapeHtml(location ? `${location} · ${reasonLabel(code)}` : reasonLabel(code))}</li>`
    const size = bytes(html)
    if (warningBytes + size > availableWarnings) {
      skippedWarning = true
      continue
    }
    warningBytes += size
    keptWarnings.push(html)
  }
  const header = warnings.length && availableWarnings > 0 ? prefix + warningsStart + keptWarnings.join('')
    + (skippedWarning ? warningOmitted : '') + warningsEnd : prefix
  // Reserve space for an explicit audit notice before admitting any article.
  const placeholder = audit.length ? auditNotice(audit.length) : ''
  const main = fitArticles(header, placeholder + suffix, articles, emptyListMessage, encoder)
  if (bytes(main) > MAX_B3_HTML_BYTES) {
    throw new Error('Phạm vi báo cáo OCR vượt quá giới hạn 4 MiB.')
  }
  if (!audit.length) return main
  const body = main.slice(0, -(placeholder.length + suffix.length))
  let availableAudit = MAX_B3_HTML_BYTES - bytes(main) - bytes(auditStart + auditEnd)
  const keptAudit: string[] = []
  for (const { side, page, source, before, after, pageOnly } of audit) {
    const context = (pageOnly ? ' · Tham chiếu theo trang' : '')
      + (source === 'PDF_TEXT' ? ' · Nguồn ban đầu trích xuất trực tiếp' : '')
    const html = `<li>${SOURCE_SIDE_LABELS[side]} · Trang ${escapeHtml(String(page))}${context} <q style="white-space:pre-wrap;overflow-wrap:anywhere">${escapeHtml(before || 'Trống')}</q> → <q style="white-space:pre-wrap;overflow-wrap:anywhere">${escapeHtml(after || 'Trống')}</q></li>`
    const size = bytes(html)
    if (size > availableAudit) continue
    availableAudit -= size
    keptAudit.push(html)
  }
  const omitted = audit.length - keptAudit.length
  const auditHtml = keptAudit.length ? auditStart + keptAudit.join('') + auditEnd : ''
  return body + auditHtml + (omitted ? auditNotice(omitted) : '') + suffix
}

export function downloadHtmlReport(result: StructuredResult): void {
  if (!window.confirm('Báo cáo HTML chứa nội dung kết quả so sánh. Bạn có muốn tải xuống không?')) return
  const html = buildHtmlReport(result)
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'contractdiff-report.html'
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

export function nodeFor(row: AlignmentRow, side: 'old' | 'new', result: StructuredResult): CompactNode | null {
  const id = side === 'old' ? row.old_node_id : row.new_node_id
  const document = side === 'old' ? result.old_document : result.new_document
  return document.nodes.find((node) => node.node_id === id) ?? null
}
