import { useEffect, useRef, type ReactNode } from 'react'
import { buildEvidenceSegments, evidenceMarkClass } from '../evidence'
import { smoothScrollBehavior } from '../motion'
import { isOcrVerifyReason, ocrReviewForRow, ocrReviewReasonLabel, ocrVerifyBadgeText, ocrVerifyChangeCount } from '../ocr'
import { nodeFor } from '../report'
import { incomingTableMovesForRow, nodeTypeLabel, reasonLabel } from '../semanticStage'
import type { AlignmentRow, CompactNode, StructuredResult } from '../types'

export function DiffPane({
  result,
  row,
  side,
  mobileActive = true,
  onJumpToRow,
}: {
  result: StructuredResult
  row: AlignmentRow
  side: 'old' | 'new'
  mobileActive?: boolean
  onJumpToRow?: (rowIndex: number) => void
}) {
  const node = nodeFor(row, side, result)
  const textRef = useRef<HTMLDivElement>(null)
  const heading = node
    ? (node.title || node.number_label || node.section_context || nodeTypeLabel(node.node_type))
    : 'Không có nút tương ứng'
  const incomingTables = side === 'new' ? incomingTableMovesForRow(row, result) : []
  // Count only the changes that really need checking (CONTRACT §4), shown once (new side, or old if no new node).
  const ownsOcrBadge = side === 'new' ? row.new_node_id !== null : row.new_node_id === null
  const ocrVerifyCount = ownsOcrBadge ? ocrVerifyChangeCount(result, result.alignments.indexOf(row)) : 0
  const footerNotes: string[] = []
  if (node && !node.raw_offsets_exact) footerNotes.push('Tham chiếu theo vùng nguồn')
  if (node?.warnings.length) footerNotes.push(...node.warnings.map(reasonLabel))

  useEffect(() => {
    const container = textRef.current
    if (!container || typeof container.scrollTo !== 'function') return
    if (container.scrollHeight <= container.clientHeight) return
    const firstMark = container.querySelector<HTMLElement>('.diff-mark, .diff-anchor')
    if (firstMark) {
      const targetTop = Math.max(0, firstMark.offsetTop - 48)
      container.scrollTo({ top: targetTop, behavior: smoothScrollBehavior() })
    }
  }, [row, side])

  return (
    <article className={`diff-pane ${side} ${mobileActive ? '' : 'mobile-inactive'}`.trim()}>
      <header>
        <div className="pane-heading-group">
          <span className="pane-side-label">{side === 'old' ? 'Bản cũ' : 'Bản mới'}</span>
          <h2>{heading}</h2>
          {ocrVerifyCount > 0 && <span className="ocr-review-pill">{ocrVerifyBadgeText(ocrVerifyCount)}</span>}
        </div>
        <span className="source-pages">
          {node ? sourcePages(node) : '—'}
        </span>
      </header>

      {incomingTables.length > 0 && (
        <div className="move-links">
          {incomingTables.map((item) => (
            <div key={item.key} className="move-link-row">
              <span>{item.text}</span>
              {item.targetRowIndex !== null && (
                <button type="button" className="button jump-btn" onClick={() => onJumpToRow?.(item.targetRowIndex!)}>
                  Đi tới {item.shortLabel}
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {node ? (
        <div ref={textRef} key={node.node_id} className="document-text">
          {renderNode(node, row, side, result)}
        </div>
      ) : (
        <div className="missing-node">
          Nút này không xuất hiện ở phiên bản {side === 'old' ? 'cũ' : 'mới'}.
        </div>
      )}

      {footerNotes.length > 0 && (
        <footer>{footerNotes.join('; ')}</footer>
      )}
    </article>
  )
}

function sourcePages(node: CompactNode): string {
  const pages = [...new Set(node.source_segments.map((segment) => segment.page))]
  return pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang'
}

function renderNode(node: CompactNode, row: AlignmentRow, side: 'old' | 'new', result: StructuredResult) {
  const oppositeNode = nodeFor(row, side === 'old' ? 'new' : 'old', result)
  const segments = buildEvidenceSegments(node, side, row, result.relations ?? [], oppositeNode)
  if (segments.length === 1 && segments[0].kind === 'equal') return <p>{node.own_text}</p>
  // Both collections are traversed in document order, in Python code-point offsets.
  const checks = ocrReviewForRow(row, result).flatMap(({ change, reason }) => {
    const edit = row.word_changes?.[change]
    const span = side === 'old' ? edit?.old_span : edit?.new_span
    return span && isOcrVerifyReason(reason) ? [{ ...span, reason }] : []
  }).sort((a, b) => a.start - b.start)
  let nextCheck = 0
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
    while (nextCheck < checks.length && checks[nextCheck].end <= seg.start) nextCheck++
    const check = checks[nextCheck]
    const verify = check && check.start < seg.end
    const tooltip = verify ? [seg.tooltip, ocrReviewReasonLabel(check.reason)].filter(Boolean).join(' · ') : seg.tooltip
    return (
      <mark key={`mk-${idx}`} className={evidenceMarkClass(seg.kind)} data-ocr-verify={verify || undefined} title={tooltip}>
        {seg.text}
      </mark>
    )
  })
  return <p>{parts}</p>
}
