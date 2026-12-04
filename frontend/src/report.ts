import { formatEntityValue } from './entityFormat'
import { renderEvidenceHtml, rowHasVisibleChange } from './evidence'
import { documentPageWarnings, documentWarnings, hasResultWarningsOrReview, incompleteSemanticMessage, isSemanticIncomplete, priorityLabel, reasonLabel, rowReviewItems, tableParseBudgetWarning } from './semanticStage'
import { buildTableViews, type TableDiffCellView } from './tableDiff'
import type { AlignmentRow, CompactNode, EntityDelta, ReviewPriority, StructuredResult, TableDiffResult } from './types'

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

function tableDiffsHtml(tables: TableDiffResult[] | undefined, oldNode: CompactNode | null, newNode: CompactNode | null): string {
  return buildTableViews(tables, oldNode, newNode).map((table) => {
    const heading = `<h3>${escapeHtml(table.title)}</h3>${table.mapping ? `<small>${escapeHtml(table.mapping)}</small>` : ''}${tableChipsHtml(table.chips)}`
    const warning = table.warning ? `<p class="warnings" role="status">${escapeHtml(table.warning)}</p>` : ''
    if (!table.rows.length && !table.columns.length) {
      return `<section class="table-diff">${heading}${warning || '<p>Chưa có dữ liệu hàng để hiển thị.</p>'}</section>`
    }
    const headers = table.columns.map((column) => {
      const label = column.values.oldText || column.values.newText ? tableValuesHtml(column.values) : escapeHtml(column.label)
      return `<th scope="col">${label}${column.mapping ? `<small>${escapeHtml(column.mapping)}</small>` : ''}${tableChipsHtml(column.chips)}</th>`
    }).join('')
    const rows = table.rows.map((row) => {
      const label = row.key ? `<strong>${escapeHtml(row.key)}</strong>` : ''
      return `<tr><th scope="row">${label}<small>${escapeHtml(row.mapping)}</small>${tableChipsHtml([row.status, ...row.chips])}</th>${row.cells.map(tableCellHtml).join('')}${table.hasFallback ? tableCellHtml(row.fallback) : ''}</tr>`
    }).join('')
    return `<section class="table-diff">${heading}${warning}<div class="table-scroll"><table aria-label="${escapeHtml(table.title)}"><thead><tr><th scope="col">Hàng</th>${headers}${table.hasFallback ? '<th scope="col">Nội dung hàng</th>' : ''}</tr></thead><tbody>${rows}</tbody></table></div></section>`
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

function deltaHtml(delta: EntityDelta): string {
  const summary = delta.summary ? ` — ${escapeHtml(delta.summary)}` : ''
  return `<li><strong>${escapeHtml(delta.signal_type)}</strong> · ${escapeHtml(formatEntityValue(delta.old_entity))} → ${escapeHtml(formatEntityValue(delta.new_entity))}${summary}${delta.old_entity?.is_ambiguous || delta.new_entity?.is_ambiguous ? ' <em>cần xem lại</em>' : ''}</li>`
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
  return [section, label === section ? null : label, title].filter(Boolean).join(' · ') || node.node_type
}

function pageLabel(node: CompactNode | null): string {
  if (!node) return 'Không có nguồn tương ứng'
  const pages = [...new Set(node.source_segments.map((segment) => segment.page))]
  return pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang nguồn'
}

export function buildHtmlReport(result: StructuredResult, timestamp = ''): string {
  const oldNodes = indexNodes(result.old_document.nodes)
  const newNodes = indexNodes(result.new_document.nodes)
  const rows = result.alignments.filter((row) => rowHasVisibleChange(row) || row.needs_review || row.table_diffs?.length)
  const changedCount = result.alignments.filter((row) => rowHasVisibleChange(row)).length
  const reviewCount = result.alignments.filter((row) => row.needs_review).length
  const pageWarnings = documentPageWarnings(result)
  const docSideWarnings = documentWarnings(result)
  const docWarnings = [...new Set(result.warnings ?? [])].filter((code) => !tableParseBudgetWarning.test(code))
  const warningItems = [
    ...docWarnings.map((code) => `<li>${escapeHtml(reasonLabel(code))}</li>`),
    ...docSideWarnings.map((entry) => `<li>${entry.side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}: ${escapeHtml(entry.warnings.map(reasonLabel).join(' · '))}</li>`),
    ...pageWarnings.map((entry) => `<li>${entry.side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'} · Trang ${escapeHtml(String(entry.page))}: ${escapeHtml(entry.warnings.map(reasonLabel).join(' · '))}</li>`),
  ]
  const warningsHtml = warningItems.length ? `<section class="warnings"><h2>Cảnh báo tài liệu và trang</h2><ul>${warningItems.join('')}</ul></section>` : ''
  const emptyListMessage = hasResultWarningsOrReview(result)
    ? '<p>Không có bản ghi điều khoản để đối chiếu; vui lòng kiểm tra các cảnh báo tài liệu và trang ở trên.</p>'
    : '<p>Hai phiên bản không có thay đổi và không có mục cần xem lại.</p>'
  const encoder = new TextEncoder()
  const articleChunks = rows.map((row) => {
    const oldNode = row.old_node_id ? oldNodes.get(row.old_node_id) ?? null : null
    const newNode = row.new_node_id ? newNodes.get(row.new_node_id) ?? null : null
    const reviewItems = row.needs_review ? rowReviewItems(row) : []
    const reviewHtml = row.needs_review
      ? `<p class="review-reasons"><strong>Cần xem lại:</strong> ${escapeHtml(reviewItems.length ? reviewItems.map(reasonLabel).join(' · ') : 'Có cảnh báo từ pipeline.')}</p>`
      : ''
    const rowChangeTypes = row.change_types ?? []
    const typeNote = row.category === 'UNCHANGED' && rowChangeTypes.length > 0
      ? ` (${rowChangeTypes.join(', ')})`
      : ''
    const label = oldNode ? rowLabel(oldNode, oldNodes) : newNode ? rowLabel(newNode, newNodes) : row.node_type
    const html = `<article><h2>${escapeHtml(label)}</h2><p><strong>${escapeHtml(row.category + typeNote)}</strong> · ${escapeHtml(priorityLabel(row.review_priority))}${row.needs_review ? ' · <span class="review-flag">cần xem lại</span>' : ''}</p>${reviewHtml}<div class="side-by-side"><section><h3>Phiên bản cũ · ${escapeHtml(pageLabel(oldNode))}</h3><pre>${renderEvidenceHtml(oldNode, 'old', row, result.relations, escapeHtml, newNode)}</pre></section><section><h3>Phiên bản mới · ${escapeHtml(pageLabel(newNode))}</h3><pre>${renderEvidenceHtml(newNode, 'new', row, result.relations, escapeHtml, oldNode)}</pre></section></div>${tableDiffsHtml(row.table_diffs, oldNode, newNode)}${row.entity_deltas.length ? `<ul>${row.entity_deltas.map(deltaHtml).join('')}</ul>` : ''}</article>`
    return { html, bytes: encoder.encode(html).length, priority: row.review_priority, kept: false }
  })
  const prefix = `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><meta name="referrer" content="no-referrer"><title>ContractDiff · Báo cáo so sánh</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#172033}article{border:1px solid #e4e8ef;border-radius:12px;padding:16px;margin:12px 0;break-inside:avoid}em,.review-flag{color:#9a5a00;font-weight:600}.disclaimer,.warnings{background:#fff7e8;border:1px solid #f1dfb7;padding:12px;border-radius:8px;font-size:13px;margin:12px 0}.warnings h2{font-size:14px;margin:0 0 6px}.warnings ul{margin:0;padding-left:18px}.review-reasons{background:#fff4ed;border:1px solid #f4decd;border-radius:6px;padding:8px 10px;font-size:13px;color:#8d5c27}.side-by-side{display:grid;grid-template-columns:1fr 1fr;gap:12px}.side-by-side section{border:1px solid #edf0f5;border-radius:8px;padding:12px}.side-by-side h3{font-size:13px;margin:0 0 8px}.side-by-side pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.6 ui-monospace,monospace;margin:0;color:#34445d}.diff-mark{padding:1px 2px;border-radius:2px}.diff-mark.deleted{background:#fbe4e5;color:#8e3f42;text-decoration:line-through}.diff-mark.inserted{background:#e2f4e6;color:#2c6840}.diff-mark.modified{background:#fff0d1;color:#865d1c}.diff-mark.label{background:#e8f1fb;color:#2c5684;font-weight:600}.diff-mark.format{background:#eef3fa;color:#4a5d75;border-bottom:1px dashed #8da1bb}.diff-mark.move,.diff-mark.split-merge{background:#eeeafe;color:#5c4da5}.diff-anchor{display:inline-block;color:#2f6fed;font-weight:700;padding:0 1px}@media(max-width:700px){.side-by-side{grid-template-columns:1fr}}@media print{body{margin:0;max-width:none;padding:0;color:#000}article,.warnings,.disclaimer,.review-reasons{break-inside:avoid}}${tableReportCss}</style></head><body><h1>ContractDiff · Báo cáo so sánh</h1><p>${changedCount} thay đổi · ${reviewCount} cần xem lại · schema ${escapeHtml(result.b3_schema_version)}${timestamp ? ` · ${escapeHtml(timestamp)}` : ''}</p><p class="disclaimer">Phân loại review chỉ là tín hiệu kỹ thuật, không phải tư vấn pháp lý.</p>${isSemanticIncomplete(result) ? `<p class="disclaimer">${escapeHtml(incompleteSemanticMessage)}</p>` : ''}${warningsHtml}`
  const suffix = `<footer><small>Entity rules ${escapeHtml(result.entity_rules_version)} · Priority rules ${escapeHtml(result.priority_rules_version)}</small></footer></body></html>`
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
  return `${prefix}${articleChunks.filter(({ kept }) => kept).map(({ html }) => html).join('')}${truncationNotice()}${suffix}`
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
