import { useId, useState } from 'react'
import { ChevronDown, ExternalLink, ShieldAlert } from 'lucide-react'
import { formatEntityValue } from '../entityFormat'
import {
  ambiguityLabel,
  effectiveRowReviewItems,
  formatDeltaSummary,
  incompleteSemanticMessage,
  indexNodesById,
  indexOcrSources,
  isSemanticIncomplete,
  movedTextItemsForRow,
  priorityLabel,
  reasonLabel,
  resolveTableNewNodeId,
  shouldShowRowReview,
  signalLabel,
} from '../semanticStage'
import type { AlignmentRow, CompactNode, EntityDelta, StructuredResult } from '../types'
import { Disclosure } from './Disclosure'
import { EvidenceDrawer } from './EvidenceDrawer'
import { OcrBadge } from './OcrBadge'
import { Badge, Button } from './ui'

export function AnalysisPanel({
  result,
  row,
  onJumpToRow,
  hideMovedTextLinks = false,
}: {
  result: StructuredResult
  row: AlignmentRow
  onJumpToRow?: (rowIndex: number) => void
  hideMovedTextLinks?: boolean
}) {
  const showReview = shouldShowRowReview(row, result)
  const semanticIncomplete = isSemanticIncomplete(result)
  const rawReviewItems = showReview ? effectiveRowReviewItems(row, result) : []
  const tableShowsColAmbiguous = (row.table_diffs ?? []).some((td) =>
    (td.warnings ?? []).includes('COLUMN_ALIGNMENT_AMBIGUOUS'),
  )
  const reviewItems = tableShowsColAmbiguous && rawReviewItems.length > 1
    ? rawReviewItems.filter((code) => code !== 'COLUMN_ALIGNMENT_AMBIGUOUS')
    : rawReviewItems
  const movedItems = movedTextItemsForRow(row, result)
  const oldNodes = indexNodesById(result.old_document.nodes)
  const newNodes = indexNodesById(result.new_document.nodes)
  const usesOcr = indexOcrSources(result, oldNodes, newNodes).rowUsesOcr(row)

  const detailsId = useId()
  const [prevRow, setPrevRow] = useState(row)
  const [detailsOpen, setDetailsOpen] = useState(false)
  if (prevRow !== row) {
    setPrevRow(row)
    setDetailsOpen(false)
  }

  return (
    <div className="analysis-shell">
      {!hideMovedTextLinks && movedItems.length > 0 && (
        <div className="move-links" data-moved-text="true">
          {movedItems.map((item) => (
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

      <section className="analysis-card" aria-label="Phân tích điều khoản">
        <div className="analysis-bar">
          <div className="analysis-bar-summary">
            <Badge
              tone={row.review_priority === 'UNASSESSED' ? 'warning' : row.review_priority}
              data-priority={row.review_priority}
            >
              {priorityLabel(row.review_priority)}
            </Badge>
            <span className="provenance-line">
              <ExternalLink size={14} aria-hidden="true" /> {sourcePages(row, oldNodes, newNodes)}
              {usesOcr && <OcrBadge />}
            </span>
          </div>
          <Button
            type="button"
            variant="ghost"
            className="details-toggle"
            aria-expanded={detailsOpen}
            aria-controls={detailsId}
            onClick={() => setDetailsOpen((open) => !open)}
          >
            Chi tiết
            <ChevronDown size={15} className={`disclosure-chevron${detailsOpen ? ' open' : ''}`} aria-hidden="true" />
          </Button>
        </div>

        {semanticIncomplete ? (
          <p className="muted" style={{ marginBottom: 0 }}>{incompleteSemanticMessage}</p>
        ) : row.entity_deltas.length > 0 ? (
          <div className="delta-list">
            {row.entity_deltas.map((delta, index) => (
              <DeltaCard delta={delta} usesOcr={usesOcr} key={`${delta.signal_type}-${index}`} />
            ))}
          </div>
        ) : null}

        {showReview && (
          <div className="review-callout">
            <ShieldAlert size={17} aria-hidden="true" />
            <ul className="review-reasons-list">
              {reviewItems.length
                ? reviewItems.map((reason) => <li key={reason}>{reasonLabel(reason)}</li>)
                : <li>Cần kiểm tra thủ công.</li>}
            </ul>
          </div>
        )}

        <Disclosure id={detailsId} open={detailsOpen}>
          <EvidenceDrawer row={row} result={result} />
        </Disclosure>
      </section>
    </div>
  )
}

export function DeltaBadge({ delta }: { delta: EntityDelta }) {
  if (delta.pairing_status === 'ORDER_CHANGED') return <Badge tone="moved">Đổi thứ tự</Badge>
  if (delta.pairing_status === 'AMBIGUOUS') return <Badge tone="warning">Cần đối chiếu</Badge>
  if (delta.pairing_status === 'ADDED') return <Badge tone="added">Thêm mới</Badge>
  if (delta.pairing_status === 'DELETED') return <Badge tone="deleted">Đã xóa</Badge>
  if (!delta.is_value_changed) return <Badge tone="low">Định dạng</Badge>
  return null
}

function DeltaCard({ delta, usesOcr }: { delta: EntityDelta; usesOcr: boolean }) {
  const oldValue = formatEntityValue(delta.old_entity)
  const newValue = formatEntityValue(delta.new_entity)
  const hasEntityValues = Boolean(delta.old_entity || delta.new_entity)
  const ambiguous = delta.old_entity?.is_ambiguous || delta.new_entity?.is_ambiguous
  const arrow = delta.pairing_status === 'ORDER_CHANGED' ? '⇄' : '→'
  const showSummaryNote =
    !hasEntityValues
    || delta.pairing_status === 'ORDER_CHANGED'
    || delta.pairing_status === 'AMBIGUOUS'

  return (
    <article className="delta-card" data-signal={delta.signal_type} data-pairing={delta.pairing_status}>
      <div className="delta-type">
        <span>{signalLabel(delta.signal_type)}</span>
        <DeltaBadge delta={delta} />
        {usesOcr && <OcrBadge />}
      </div>
      {hasEntityValues && (
        <div className="delta-values">
          <span>{oldValue}</span>
          <b>{arrow}</b>
          <span>{newValue}</span>
        </div>
      )}
      {showSummaryNote && delta.summary && (
        <p className="delta-summary-note">{formatDeltaSummary(delta.summary)}</p>
      )}
      {ambiguous && (
        <div className="ambiguity">
          <ShieldAlert size={15} aria-hidden="true" />
          {ambiguityLabel(delta.old_entity?.ambiguity_reason ?? delta.new_entity?.ambiguity_reason)}
        </div>
      )}
    </article>
  )
}

function sourcePages(row: AlignmentRow, oldNodes: Map<string, CompactNode>, newNodes: Map<string, CompactNode>): string {
  const newIds = new Set<string>()
  if (row.new_node_id) newIds.add(row.new_node_id)
  for (const td of row.table_diffs ?? []) {
    const resolvedId = resolveTableNewNodeId(td, row)
    if (resolvedId) newIds.add(resolvedId)
  }
  const nodes: CompactNode[] = [
    row.old_node_id ? oldNodes.get(row.old_node_id) : undefined,
    ...[...newIds].map((id) => newNodes.get(id)),
  ].filter((node): node is CompactNode => Boolean(node))
  const pages = [...new Set(nodes.flatMap((node) => node.source_segments.map((segment) => segment.page)))]
  return pages.length ? `Nguồn trang ${pages.join(', ')}` : 'Nguồn trang chưa có'
}
