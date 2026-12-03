import type { ReactNode } from 'react'
import { buildEvidenceSegments, evidenceMarkClass } from '../evidence'
import type { AlignmentRow, CompactNode, StructuredResult } from '../types'
import { nodeFor } from '../report'

export function DiffPane({ result, row, side, mobileActive = true }: { result: StructuredResult; row: AlignmentRow; side: 'old' | 'new'; mobileActive?: boolean }) {
  const node = nodeFor(row, side, result)
  return <article className={`diff-pane ${side} ${mobileActive ? '' : 'mobile-inactive'}`}><header><div><span className="pane-kicker">{side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}</span><h2>{node?.title ?? node?.number_label ?? 'Không có nút tương ứng'}</h2></div><span className="source-pages">{node ? sourcePages(node) : '—'}</span></header>{node ? <div className="document-text">{renderNode(node, row, side, result)}</div> : <div className="missing-node">Nút này không xuất hiện ở phiên bản {side === 'old' ? 'cũ' : 'mới'}.</div>}<footer>{node?.raw_offsets_exact ? 'Ánh xạ nguồn chính xác' : 'Tham chiếu theo vùng nguồn'}{node?.warnings.length ? ` · ${node.warnings.join(' · ')}` : ''}</footer></article>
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
