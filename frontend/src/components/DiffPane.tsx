import type { ReactNode } from 'react'
import { buildEvidenceSegments, codePointToUtf16Offsets, evidenceMarkClass } from '../evidence'
import type { AlignmentRow, CompactNode, Span, StructuredResult, TableDiffResult } from '../types'
import { nodeFor } from '../report'

function sliceSpan(node: CompactNode | null, span: Span | null | undefined): string {
  if (!node || !span) return '—'
  const offsets = codePointToUtf16Offsets(node.own_text)
  const s = Math.max(0, Math.min(span.start, offsets.length - 1))
  const e = Math.max(s, Math.min(span.end, offsets.length - 1))
  return node.own_text.slice(offsets[s], offsets[e])
}

function renderTableDiffSummary(tables: TableDiffResult[] | undefined, node: CompactNode, side: 'old' | 'new') {
  if (!tables?.length) return null
  return (
    <div className="table-diff-summary">
      {tables.map((t) => {
        const changedRows = t.rows.filter((r) => r.status !== 'UNCHANGED' || r.needs_review)
        return (
          <section key={`tbl-${t.table_index}`} className="table-diff-card">
            <header>
              <strong>Bảng #{t.table_index + 1}</strong> · {t.table_status} · {t.review_priority}
            </header>
            {changedRows.length > 0 && (
              <ul>
                {changedRows.slice(0, 50).map((r, idx) => (
                  <li key={`trow-${idx}`}>
                    <span>[{r.status}]</span>{' '}
                    {r.row_key ? <strong>{r.row_key}</strong> : `Dòng ${(side === 'old' ? r.old_row_index : r.new_row_index) ?? '—'}`}
                    {r.cell_diffs.length > 0 && (
                      <span>
                        {' · '}
                        {r.cell_diffs.map((c) => `${c.column_header ?? `Cột ${(c.col_index_old ?? c.col_index_new ?? 0) + 1}`}: ${sliceSpan(node, side === 'old' ? c.old_span : c.new_span)}`).join('; ')}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        )
      })}
    </div>
  )
}

export function DiffPane({ result, row, side, mobileActive = true }: { result: StructuredResult; row: AlignmentRow; side: 'old' | 'new'; mobileActive?: boolean }) {
  const node = nodeFor(row, side, result)
  return <article className={`diff-pane ${side} ${mobileActive ? '' : 'mobile-inactive'}`}><header><div><span className="pane-kicker">{side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}</span><h2>{node?.title ?? node?.number_label ?? 'Không có nút tương ứng'}</h2></div><span className="source-pages">{node ? sourcePages(node) : '—'}</span></header>{node ? <div className="document-text">{renderNode(node, row, side, result)}{renderTableDiffSummary(row.table_diffs, node, side)}</div> : <div className="missing-node">Nút này không xuất hiện ở phiên bản {side === 'old' ? 'cũ' : 'mới'}.</div>}<footer>{node?.raw_offsets_exact ? 'Ánh xạ nguồn chính xác' : 'Tham chiếu theo vùng nguồn'}{node?.warnings.length ? ` · ${node.warnings.join(' · ')}` : ''}</footer></article>
}

function sourcePages(node: CompactNode): string {
  const pages = [...new Set(node.source_segments.map((segment) => segment.page))]
  return pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang'
}

function renderNode(node: CompactNode, row: AlignmentRow, side: 'old' | 'new', result: StructuredResult) {
  const oppositeNode = nodeFor(row, side === 'old' ? 'new' : 'old', result)
  const segments = buildEvidenceSegments(node, side, row, result.relations ?? [], oppositeNode)
  if (segments.length === 1 && segments[0].kind === 'equal') return <p>{node.own_text}</p>
  const parts: ReactNode[] = segments.map((seg, idx) => {
    if (seg.kind === 'equal') return <span key={`eq-${idx}`}>{seg.text}</span>
    if (seg.kind === 'anchor') {
      return (
        <span
          key={`anc-${idx}`}
          className="diff-anchor"
          title={seg.tooltip}
          aria-label={seg.tooltip ?? 'Vị trí đối chiếu'}
        >
          ┆
        </span>
      )
    }
    return (
      <mark key={`mk-${idx}`} className={evidenceMarkClass(seg.kind)} title={seg.tooltip}>
        {seg.text}
      </mark>
    )
  })
  return <p>{parts}</p>
}
