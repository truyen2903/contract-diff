import { useId, useState } from 'react'
import { ChevronDown, ExternalLink, ShieldAlert } from 'lucide-react'
import { OCR_CRITICAL_LABELS, OCR_SOURCE_LABELS, scanEntityEvidence, scanMovedTableTargets, scanRowEvidence,
  scopedCriticalLabel, SOURCE_SIDE_LABELS, type ScopedEvidence } from '../ocr'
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
  scanWarningOrder,
  shouldShowRowReview,
  signalLabel,
} from '../semanticStage'
import type { AlignmentRow, CompactNode, EntityDelta, StructuredResult } from '../types'
import { Disclosure } from './Disclosure'
import { EvidenceDrawer, type EvidenceImageContext } from './EvidenceDrawer'
import { OcrBadge } from './OcrBadge'
import { Badge, Button } from './ui'

export function AnalysisPanel({
  result,
  row,
  onJumpToRow,
  hideMovedTextLinks = false,
  imageContext,
}: {
  result: StructuredResult
  row: AlignmentRow
  onJumpToRow?: (rowIndex: number) => void
  hideMovedTextLinks?: boolean
  imageContext?: EvidenceImageContext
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
  const scan = result.scan_ocr
  const scoped = scanRowEvidence(scan, oldNodes.get(row.old_node_id ?? '') ?? null,
    newNodes.get(row.new_node_id ?? '') ?? null, scan ? scanMovedTableTargets(row, newNodes) : [])
  const deltaSources = scan ? row.entity_deltas.map((delta) => [
    ...scanEntityEvidence('old', scan.old, delta.old_entity, oldNodes),
    ...scanEntityEvidence('new', scan.new, delta.new_entity, newNodes),
  ]) : undefined
  const criticalPages = scoped.filter((entry) => entry.critical.length)
  const scopedWarnings = scoped.flatMap((page) => [
    ...page.warnings.map((code) => ({ page, code, failed: false })),
    ...page.failedWarnings.map((code) => ({ page, code, failed: true })),
  ])
    .sort((a, b) => scanWarningOrder(a.code) - scanWarningOrder(b.code))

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

      <section className="analysis-card" aria-label="Phân tích điều khoản" onKeyDown={scan ? (event) => {
        if (event.key === 'Escape' && detailsOpen) {
          event.stopPropagation()
          setDetailsOpen(false)
          event.currentTarget.querySelector<HTMLButtonElement>('.details-toggle')?.focus()
        }
      } : undefined}>
        <div className="analysis-bar">
          <div className="analysis-bar-summary">
            <Badge
              tone={row.review_priority === 'UNASSESSED' ? 'warning' : row.review_priority}
              data-priority={row.review_priority}
            >
              {priorityLabel(row.review_priority)}
            </Badge>
            <span className="provenance-line">
              <ExternalLink size={14} aria-hidden="true" /> {scan && scoped.length
                ? scoped.map(({ side, page }) => `${SOURCE_SIDE_LABELS[side]} · Trang ${page}`).join(' · ')
                : sourcePages(row, oldNodes, newNodes)}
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
              <DeltaCard delta={delta} usesOcr={!scan && usesOcr} scoped={deltaSources?.[index]} key={`${delta.signal_type}-${index}`} />
            ))}
          </div>
        ) : null}

        {(showReview || criticalPages.length > 0 || scopedWarnings.length > 0) && (
          <div className="review-callout">
            <ShieldAlert size={17} aria-hidden="true" />
            <ul className="review-reasons-list">
              {scopedWarnings.filter(({ code }) => scanWarningOrder(code) < 2).map(({ page, code, failed }) =>
                <li key={`${page.side}-${page.page}-${code}-${failed}`}>{scopedWarningLabel(page, code, failed)}</li>)}
              {criticalPages.map((page) => <li key={`${page.side}-${page.page}`}>{scopedCriticalLabel(page)}</li>)}
              {scopedWarnings.filter(({ code }) => scanWarningOrder(code) >= 2).map(({ page, code, failed }) =>
                <li key={`${page.side}-${page.page}-${code}-${failed}`}>{scopedWarningLabel(page, code, failed)}</li>)}
              {reviewItems.filter((reason) => !scopedWarnings.some(({ code }) => code === reason))
                .map((reason) => <li key={reason}>{reasonLabel(reason)}</li>)}
              {!reviewItems.length && !criticalPages.length && !scopedWarnings.length && <li>Cần kiểm tra thủ công.</li>}
            </ul>
          </div>
        )}

        <Disclosure id={detailsId} open={detailsOpen}>
          <EvidenceDrawer row={row} result={result} scoped={scoped} deltaSources={deltaSources?.flat()} imageContext={imageContext} />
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

function scopedWarningLabel({ side, page }: ScopedEvidence, code: string, failed: boolean) {
  const attempt = failed ? ' · Lần thử không thành công' : ''
  return `${SOURCE_SIDE_LABELS[side]} · Trang ${page}${attempt} · ${reasonLabel(code)}`
}

function DeltaCard({ delta, usesOcr, scoped }: { delta: EntityDelta; usesOcr: boolean; scoped?: ScopedEvidence[] }) {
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
      {scoped?.map(({ side, page, excerpts, critical, fallback, warnings, failedWarnings }) => {
        const sources = [...new Set(excerpts.map(({ kind }) => OCR_SOURCE_LABELS[kind]))]
        const labels = [...sources, ...critical.map((kind) => `${OCR_CRITICAL_LABELS[kind]} cần đối chiếu`)]
        if (fallback || !sources.length) labels.push('Tham chiếu theo trang')
        const pageWarnings = [
          ...warnings.map((code) => ({ code, failed: false })),
          ...failedWarnings.map((code) => ({ code, failed: true })),
        ].sort((a, b) => scanWarningOrder(a.code) - scanWarningOrder(b.code))
        for (const { code, failed } of pageWarnings) {
          // The page-wide critical warning does not describe the entity's value.
          if (code !== 'OCR_CRITICAL_TOKEN_UNVERIFIED' || critical.length) {
            labels.push(failed ? `Lần thử không thành công · ${reasonLabel(code)}` : reasonLabel(code))
          }
        }
        return <p className="delta-summary-note" key={`${side}-${page}`}>{SOURCE_SIDE_LABELS[side]} · Trang {page} · {labels.join(' · ')}</p>
      })}
      {scoped && !scoped.length && hasEntityValues && <p className="delta-summary-note">Chưa xác định vị trí nguồn của giá trị.</p>}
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
