import { formatEntityValue } from './entityFormat'
import { codePointToUtf16Offsets, renderEvidenceHtml, rowHasVisibleChange } from './evidence'
import { documentPageWarnings, documentWarnings, hasResultWarningsOrReview, incompleteSemanticMessage, isSemanticIncomplete, priorityLabel, reasonLabel, rowReviewItems } from './semanticStage'
import type { AlignmentRow, CompactNode, EntityDelta, Span, StructuredResult, TableDiffResult } from './types'

export const MAX_B3_HTML_BYTES = 4 * 1024 * 1024

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character] ?? character))
}

function sliceSpanText(node: CompactNode | null, span: Span | null | undefined): string {
  if (!node || !span) return '—'
  const offsets = codePointToUtf16Offsets(node.own_text)
  const s = Math.max(0, Math.min(span.start, offsets.length - 1))
  const e = Math.max(s, Math.min(span.end, offsets.length - 1))
  return node.own_text.slice(offsets[s], offsets[e])
}

function tableDiffsHtml(tables: TableDiffResult[] | undefined, oldNode: CompactNode | null, newNode: CompactNode | null): string {
  if (!tables?.length) return ''
  return tables.map((table) => {
    const changedRows = table.rows.filter((r) => r.status !== 'UNCHANGED' || r.needs_review)
    const colNotes = table.columns
      .filter((c) => c.status !== 'MATCHED')
      .map((c) => `${escapeHtml(c.status)}: ${escapeHtml(c.old_header ?? c.new_header ?? `Cột ${(c.old_col ?? c.new_col ?? 0) + 1}`)}`)
    const rowItems = changedRows.map((r) => {
      const keyLabel = r.row_key ? escapeHtml(r.row_key) : `Dòng ${escapeHtml(String((r.old_row_index ?? r.new_row_index ?? 0) + 1))}`
      const cells = r.cell_diffs.map((c) => {
        const hdr = escapeHtml(c.column_header ?? `Cột ${(c.col_index_old ?? c.col_index_new ?? 0) + 1}`)
        const oldVal = escapeHtml(sliceSpanText(oldNode, c.old_span))
        const newVal = escapeHtml(sliceSpanText(newNode, c.new_span))
        return `${hdr}: ${oldVal} → ${newVal}`
      }).join('; ')
      return `<li><strong>${escapeHtml(r.status)}</strong> · ${keyLabel} · ${escapeHtml(priorityLabel(r.review_priority))}${cells ? ` — ${cells}` : ''}</li>`
    }).join('')
    return `<section class="table-diff"><h3>Bảng #${escapeHtml(String(table.table_index + 1))} · ${escapeHtml(table.table_status)} · ${escapeHtml(priorityLabel(table.review_priority))}</h3>${colNotes.length ? `<p>Thay đổi cột: ${colNotes.join(' · ')}</p>` : ''}${rowItems ? `<ul>${rowItems}</ul>` : ''}</section>`
  }).join('')
}


function deltaHtml(delta: EntityDelta): string {
  const summary = delta.summary ? ` — ${escapeHtml(delta.summary)}` : ''
  return `<li><strong>${escapeHtml(delta.signal_type)}</strong> · ${escapeHtml(formatEntityValue(delta.old_entity))} → ${escapeHtml(formatEntityValue(delta.new_entity))}${summary}${delta.old_entity?.is_ambiguous || delta.new_entity?.is_ambiguous ? ' <em>cần xem lại</em>' : ''}</li>`
}

function indexNodes(nodes: CompactNode[]): Map<string, CompactNode> {
  return new Map(nodes.map((node) => [node.node_id, node]))
}

function rowLabel(row: AlignmentRow, oldNode: CompactNode | null, newNode: CompactNode | null): string {
  return oldNode?.title ?? newNode?.title ?? oldNode?.number_label ?? newNode?.number_label ?? row.node_type
}

function pageLabel(node: CompactNode | null): string {
  if (!node) return 'Không có nguồn tương ứng'
  const pages = [...new Set(node.source_segments.map((segment) => segment.page))]
  return pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang nguồn'
}

export function buildHtmlReport(result: StructuredResult, timestamp = ''): string {
  const oldNodes = indexNodes(result.old_document.nodes)
  const newNodes = indexNodes(result.new_document.nodes)
  const rows = result.alignments.filter((row) => rowHasVisibleChange(row) || row.needs_review)
  const changedCount = result.alignments.filter((row) => rowHasVisibleChange(row)).length
  const reviewCount = result.alignments.filter((row) => row.needs_review).length
  const pageWarnings = documentPageWarnings(result)
  const docSideWarnings = documentWarnings(result)
  const docWarnings = [...new Set(result.warnings ?? [])]
  const warningItems = [
    ...docWarnings.map((code) => `<li>${escapeHtml(reasonLabel(code))}</li>`),
    ...docSideWarnings.map((entry) => `<li>${entry.side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}: ${escapeHtml(entry.warnings.map(reasonLabel).join(' · '))}</li>`),
    ...pageWarnings.map((entry) => `<li>${entry.side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'} · Trang ${escapeHtml(String(entry.page))}: ${escapeHtml(entry.warnings.map(reasonLabel).join(' · '))}</li>`),
  ]
  const warningsHtml = warningItems.length ? `<section class="warnings"><h2>Cảnh báo tài liệu và trang</h2><ul>${warningItems.join('')}</ul></section>` : ''
  const emptyListMessage = hasResultWarningsOrReview(result)
    ? '<p>Không có bản ghi điều khoản để đối chiếu; vui lòng kiểm tra các cảnh báo tài liệu và trang ở trên.</p>'
    : '<p>Hai phiên bản không có thay đổi và không có mục cần xem lại.</p>'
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
    return `<article><h2>${escapeHtml(rowLabel(row, oldNode, newNode))}</h2><p><strong>${escapeHtml(row.category + typeNote)}</strong> · ${escapeHtml(priorityLabel(row.review_priority))}${row.needs_review ? ' · <span class="review-flag">cần xem lại</span>' : ''}</p>${reviewHtml}<div class="side-by-side"><section><h3>Phiên bản cũ · ${escapeHtml(pageLabel(oldNode))}</h3><pre>${renderEvidenceHtml(oldNode, 'old', row, result.relations, escapeHtml, newNode)}</pre></section><section><h3>Phiên bản mới · ${escapeHtml(pageLabel(newNode))}</h3><pre>${renderEvidenceHtml(newNode, 'new', row, result.relations, escapeHtml, oldNode)}</pre></section></div>${tableDiffsHtml(row.table_diffs, oldNode, newNode)}${row.entity_deltas.length ? `<ul>${row.entity_deltas.map(deltaHtml).join('')}</ul>` : ''}</article>`
  })
  const prefix = `<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><meta name="referrer" content="no-referrer"><title>ContractDiff · Báo cáo so sánh</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#172033}article{border:1px solid #e4e8ef;border-radius:12px;padding:16px;margin:12px 0;break-inside:avoid}em,.review-flag{color:#9a5a00;font-weight:600}.disclaimer,.warnings{background:#fff7e8;border:1px solid #f1dfb7;padding:12px;border-radius:8px;font-size:13px;margin:12px 0}.warnings h2{font-size:14px;margin:0 0 6px}.warnings ul{margin:0;padding-left:18px}.review-reasons{background:#fff4ed;border:1px solid #f4decd;border-radius:6px;padding:8px 10px;font-size:13px;color:#8d5c27}.side-by-side{display:grid;grid-template-columns:1fr 1fr;gap:12px}.side-by-side section{border:1px solid #edf0f5;border-radius:8px;padding:12px}.side-by-side h3{font-size:13px;margin:0 0 8px}.side-by-side pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.6 ui-monospace,monospace;margin:0;color:#34445d}.diff-mark{padding:1px 2px;border-radius:2px}.diff-mark.deleted{background:#fbe4e5;color:#8e3f42;text-decoration:line-through}.diff-mark.inserted{background:#e2f4e6;color:#2c6840}.diff-mark.modified{background:#fff0d1;color:#865d1c}.diff-mark.label{background:#e8f1fb;color:#2c5684;font-weight:600}.diff-mark.format{background:#eef3fa;color:#4a5d75;border-bottom:1px dashed #8da1bb}.diff-mark.move,.diff-mark.split-merge{background:#eeeafe;color:#5c4da5}.diff-anchor{display:inline-block;color:#2f6fed;font-weight:700;padding:0 1px}@media(max-width:700px){.side-by-side{grid-template-columns:1fr}}@media print{body{margin:0;max-width:none;padding:0;color:#000}article,.warnings,.disclaimer,.review-reasons{break-inside:avoid}}</style></head><body><h1>ContractDiff · Báo cáo so sánh</h1><p>${changedCount} thay đổi · ${reviewCount} cần xem lại · schema ${escapeHtml(result.b3_schema_version)}${timestamp ? ` · ${escapeHtml(timestamp)}` : ''}</p><p class="disclaimer">Phân loại review chỉ là tín hiệu kỹ thuật, không phải tư vấn pháp lý.</p>${isSemanticIncomplete(result) ? `<p class="disclaimer">${escapeHtml(incompleteSemanticMessage)}</p>` : ''}${warningsHtml}`
  const suffix = `<footer><small>Entity rules ${escapeHtml(result.entity_rules_version)} · Priority rules ${escapeHtml(result.priority_rules_version)}</small></footer></body></html>`
  const encoder = new TextEncoder()
  const truncationNotice = '<p class="warnings">Báo cáo HTML đã đạt giới hạn 4 MiB; một số điều khoản phía sau đã được rút gọn. Vui lòng xem chi tiết trực tiếp trên giao diện.</p>'
  const baseBytes = encoder.encode(prefix).length + encoder.encode(suffix).length + encoder.encode(truncationNotice).length
  const kept: string[] = []
  let usedBytes = baseBytes
  let truncated = false
  for (const chunk of articleChunks) {
    const chunkBytes = encoder.encode(chunk).length
    if (usedBytes + chunkBytes > MAX_B3_HTML_BYTES) {
      truncated = true
      break
    }
    kept.push(chunk)
    usedBytes += chunkBytes
  }
  const body = articleChunks.length ? `${kept.join('')}${truncated ? truncationNotice : ''}` : emptyListMessage
  return `${prefix}${body}${suffix}`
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
