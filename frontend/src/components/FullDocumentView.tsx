import { AlertTriangle, ChevronDown, ExternalLink, ShieldAlert } from 'lucide-react'
import { Fragment, memo, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { formatEntityValue } from '../entityFormat'
import { buildFullDocumentEntries, FULL_DOCUMENT_FALLBACK, type FullDocumentEntry, type FullDocumentFallbackPart } from '../fullDocument'
import { smoothScrollBehavior } from '../motion'
import {
  ambiguityLabel,
  categoryLabel,
  changeTypeLabel,
  formatDeltaSummary,
  incompleteSemanticMessage,
  isSemanticIncomplete,
  priorityLabel,
  signalLabel,
} from '../semanticStage'
import type { EntityDelta, StructuredResult } from '../types'
import { DeltaBadge } from './AnalysisPanel'
import { Disclosure } from './Disclosure'
import { EvidenceDrawer } from './EvidenceDrawer'
import { INLINE_UNAVAILABLE_MESSAGE } from '../inlineDiff'
import { InlineSegment } from './InlineDiffView'
import { TableCard } from './TableDiffView'
import { Alert, Badge, Button } from './ui'

export interface FullDocumentViewProps {
  result: StructuredResult
  selected: number
  scrollRequest?: { index: number; seq: number } | null
  onSelectClause: (index: number) => void
  onScrollActiveClause: (index: number) => void
  onJumpToRow: (index: number) => void
}

export function FullDocumentView({
  result,
  selected,
  scrollRequest,
  onSelectClause,
  onScrollActiveClause,
  onJumpToRow,
}: FullDocumentViewProps) {
  const entries = useMemo(() => buildFullDocumentEntries(result), [result])
  const semanticIncomplete = isSemanticIncomplete(result)

  const streamRef = useRef<HTMLElement>(null)
  const clauseRefs = useRef(new Map<number, HTMLElement>())
  const selectableIndices = useMemo(() => entries.map((entry) => entry.alignmentIndex), [entries])
  const programmaticTarget = useRef<{ index: number; settledTop?: number } | null>(null)
  const initialScrolledResult = useRef<StructuredResult | null>(null)
  const lastScrollSeq = useRef(0)
  const latestSelected = useRef(selected)

  useEffect(() => {
    latestSelected.current = selected
  }, [selected])

  const setClauseRef = useCallback((alignmentIndex: number, el: HTMLElement | null) => {
    if (el) clauseRefs.current.set(alignmentIndex, el)
    else clauseRefs.current.delete(alignmentIndex)
  }, [])

  const scrollToClause = useCallback((index: number) => {
    const target = clauseRefs.current.get(index)
    if (typeof target?.scrollIntoView === 'function') {
      programmaticTarget.current = { index }
      target.scrollIntoView({ block: 'start', behavior: smoothScrollBehavior() })
    }
  }, [])

  useEffect(() => {
    if (initialScrolledResult.current === result) return
    initialScrolledResult.current = result
    programmaticTarget.current = null
    if (selected !== 0) scrollToClause(selected)
  }, [result, selected, scrollToClause])

  useEffect(() => {
    if (!scrollRequest || scrollRequest.seq === lastScrollSeq.current) return
    lastScrollSeq.current = scrollRequest.seq
    scrollToClause(scrollRequest.index)
  }, [scrollRequest, scrollToClause])

  useEffect(() => {
    let rafId: number | null = null
    const stream = streamRef.current
    const syncTreeFromScroll = () => {
      if (!selectableIndices.length) return
      const target = programmaticTarget.current
      if (target) {
        if (target.settledTop === undefined || target.settledTop === window.scrollY) return
        programmaticTarget.current = null
      }

      const readingLineY = 160
      // Clause tops are in DOM order. Only inspect the boxes needed to find
      // the last clause above the reading line, including with content-visibility.
      let low = 0
      let high = selectableIndices.length
      while (low < high) {
        const mid = Math.floor((low + high) / 2)
        const rect = clauseRefs.current.get(selectableIndices[mid])?.getBoundingClientRect()
        if (!rect || (!rect.height && !rect.top && !rect.bottom)) return
        if (rect.top <= readingLineY) low = mid + 1
        else high = mid
      }

      const candidate = selectableIndices[Math.max(0, low - 1)]
      if (candidate !== latestSelected.current) {
        latestSelected.current = candidate
        onScrollActiveClause(candidate)
      }
    }
    const onScroll = () => {
      if (rafId !== null) return
      rafId = -1
      const requested = window.requestAnimationFrame(() => {
        rafId = null
        syncTreeFromScroll()
      })
      if (rafId !== null) rafId = requested
    }
    const settleJump = () => {
      if (programmaticTarget.current) programmaticTarget.current.settledTop = window.scrollY
    }
    const resumeTracking = () => { programmaticTarget.current = null }
    const onKeyDown = (event: KeyboardEvent) => {
      if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(event.key)) resumeTracking()
    }
    const onFocus = (event: FocusEvent) => {
      const clause = (event.target as HTMLElement).closest('[data-alignment-index]')
      if (clause && Number(clause.getAttribute('data-alignment-index')) !== programmaticTarget.current?.index) resumeTracking()
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('scrollend', settleJump)
    window.addEventListener('wheel', resumeTracking, { passive: true })
    window.addEventListener('touchmove', resumeTracking, { passive: true })
    window.addEventListener('pointerdown', resumeTracking, { passive: true })
    window.addEventListener('keydown', onKeyDown)
    stream?.addEventListener('scroll', onScroll, { passive: true })
    stream?.addEventListener('focusin', onFocus)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('scrollend', settleJump)
      window.removeEventListener('wheel', resumeTracking)
      window.removeEventListener('touchmove', resumeTracking)
      window.removeEventListener('pointerdown', resumeTracking)
      window.removeEventListener('keydown', onKeyDown)
      stream?.removeEventListener('scroll', onScroll)
      stream?.removeEventListener('focusin', onFocus)
      if (rafId !== null) window.cancelAnimationFrame(rafId)
    }
  }, [onScrollActiveClause, selectableIndices])

  return (
    <section
      ref={streamRef}
      className="full-document-view"
      aria-label="Toàn văn tài liệu đối chiếu"
    >
      {entries.map((entry) => (
        <FullDocumentClauseBlock
          key={entry.key}
          entry={entry}
          result={result}
          semanticIncomplete={semanticIncomplete}
          isSelected={entry.alignmentIndex === selected}
          onSelectClause={onSelectClause}
          onJumpToRow={onJumpToRow}
          setClauseRef={setClauseRef}
        />
      ))}
    </section>
  )
}

interface ClauseBlockProps {
  entry: FullDocumentEntry
  result: StructuredResult
  semanticIncomplete: boolean
  isSelected: boolean
  onSelectClause: (index: number) => void
  onJumpToRow: (index: number) => void
  setClauseRef: (alignmentIndex: number, el: HTMLElement | null) => void
}

const FullDocumentClauseBlock = memo(function FullDocumentClauseBlock({
  entry,
  result,
  semanticIncomplete,
  isSelected,
  onSelectClause,
  onJumpToRow,
  setClauseRef,
}: ClauseBlockProps) {
  const detailsId = useId()
  const notesId = useId()
  const headingId = useId()
  const articleRef = useCallback((el: HTMLElement | null) => setClauseRef(entry.alignmentIndex, el), [entry.alignmentIndex, setClauseRef])
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [notesExpanded, setNotesExpanded] = useState<boolean | null>(null)

  const { row } = entry
  const hasDeltas = !semanticIncomplete && row.entity_deltas.length > 0
  const hasHighPriority =
    row.review_priority === 'CRITICAL'
    || row.review_priority === 'HIGH'
    || row.review_priority === 'UNASSESSED'

  const isQuietUnchanged =
    !entry.hasChange
    && !entry.showReview
    && !hasDeltas
    && entry.moveBadges.length === 0
    && entry.nodeNotes.length === 0

  const extraFormatTypes =
    row.category === 'UNCHANGED' && (row.change_types?.length ?? 0) > 0
      ? (row.change_types ?? [])
      : []

  const showCategoryBadge =
    row.category === 'ADDED'
    || row.category === 'DELETED'
    || row.category === 'MOVED'
    || row.category === 'MOVED_AND_MODIFIED'
    || row.category === 'RENUMBERED'

  const showMultiPageProvenance =
    isSelected && (entry.sourcePagesLabel.includes(',') || Boolean(row.table_diffs?.some((t) => t.new_node_id)))

  const showInlineReviewBlock = notesExpanded ?? isSelected
  const hasNotes = !entry.missingAlignment && (entry.showReview || hasDeltas || entry.nodeNotes.length > 0)
  const hasAmbiguousPairing = hasDeltas && row.entity_deltas.some((delta) => delta.pairing_status === 'AMBIGUOUS')
  const reviewLabel = hasAmbiguousPairing ? 'Cần đối chiếu'
    : entry.reviewItems[0] ?? (hasDeltas ? signalLabel(row.entity_deltas[0].signal_type) : entry.nodeNotes[0] ?? 'Xem lưu ý')
  const Heading = entry.isArticle ? 'h2' : 'h3'

  const renderTable = (index: number) => {
    const table = entry.tableSlots[index].view
    if (!table) return null
    return (
      <div key={index} className="full-clause-tables">
        <TableCard
          table={table}
          row={row}
          result={result}
          renderedTableCount={entry.tableSlots.length}
          onJumpToRow={onJumpToRow}
          showAll
        />
      </div>
    )
  }

  const renderFallbackSide = (parts: FullDocumentFallbackPart[], side: 'old' | 'new') => {
    if (!parts.length) return null
    return (
      <div className="full-fallback-side" data-side={side}>
        <div className="full-fallback-label">{side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}</div>
        {parts.map((part, index) => part.tableSlot !== undefined ? (
          <Fragment key={index}>{renderTable(part.tableSlot)}</Fragment>
        ) : (
          <div className={`document-text full-clause-text full-clause-${side}`} key={index}><p>{part.text}</p></div>
        ))}
      </div>
    )
  }

  let textContent
  if (entry.textDiff.status === 'unavailable') {
    textContent = (
      <div className="full-clause-fallback">
        <Alert tone="warning">{entry.textDiff.reason === INLINE_UNAVAILABLE_MESSAGE ? FULL_DOCUMENT_FALLBACK : entry.textDiff.reason}</Alert>
        {entry.tableNotes.map((note) => <p key={note} className="full-node-notes">{note}</p>)}
        <div className="full-fallback-versions">
          {renderFallbackSide(entry.fallbackOld, 'old')}
          {renderFallbackSide(entry.fallbackNew, 'new')}
        </div>
      </div>
    )
  } else {
    const blocks = []
    let spans = []
    for (const [index, seg] of entry.textDiff.segments.entries()) {
      if (seg.tableSlot === undefined) {
        spans.push(<InlineSegment key={index} seg={seg} />)
        continue
      }
      if (spans.length) {
        blocks.push(<div key={`text-before-${index}`} className="document-text full-clause-text"><p>{spans}</p></div>)
        spans = []
      }
      const table = renderTable(seg.tableSlot)
      if (table) blocks.push(table)
    }
    if (spans.length) blocks.push(<div key="text-tail" className="document-text full-clause-text"><p>{spans}</p></div>)
    textContent = entry.textDiff.segments.length ? blocks : (
      <div className="document-text full-clause-text"><p className="muted">Không có nội dung văn bản.</p></div>
    )
  }

  return (
    <>
      {entry.pagesBefore.map((page) => (
        <div
          key={`p-before-${entry.key}-${page}`}
          className="doc-page-separator"
          role="separator"
          aria-label={`Trang ${page}`}
          data-page={page}
        >
          <span>Trang {page}</span>
        </div>
      ))}

      <article
        ref={articleRef}
        aria-labelledby={headingId}
        id={`full-clause-${entry.alignmentIndex}`}
        data-alignment-index={entry.alignmentIndex}
        data-category={entry.missingAlignment ? undefined : row.category}
        className={[
          'full-clause',
          isSelected ? 'is-selected' : '',
          entry.missingAlignment ? '' : entry.hasChange ? 'is-changed' : 'is-unchanged',
          entry.isArticle ? 'is-article' : '',
          row.category === 'ADDED' ? 'is-added' : '',
          row.category === 'DELETED' ? 'is-deleted' : '',
        ].filter(Boolean).join(' ')}
        onClick={(event) => {
          const target = event.target as HTMLElement
          if (target.closest('button, a, summary')) return
          onSelectClause(entry.alignmentIndex)
        }}
      >
        <Heading id={headingId} className="sr-only">{entry.heading}</Heading>
        {entry.moveBadges.length > 0 && (
          <div className="move-links full-move-links" data-moved-text="true">
            {entry.moveBadges.map((item) => (
              <div key={item.key} className="move-link-row">
                <span className="move-link-copy">
                  <b className="inline-move-symbol" aria-hidden="true">↪</b>
                  <span>{item.text}</span>
                </span>
                {item.targetRowIndex !== null && item.shortLabel && (
                  <button
                    type="button"
                    className="button jump-btn"
                    onClick={() => onJumpToRow(item.targetRowIndex!)}
                  >
                    Đi tới {item.shortLabel}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {!isQuietUnchanged && (
          <div className="full-clause-meta">
            <div className="full-clause-badges">
              {showCategoryBadge && (
                <Badge tone={row.category} data-category={row.category}>
                  {categoryLabel(row.category)}
                </Badge>
              )}
              {extraFormatTypes.map((ct) => (
                <Badge key={ct} tone="neutral" data-change-type={ct}>
                  {changeTypeLabel(ct)}
                </Badge>
              ))}
              {(entry.showReview || hasHighPriority) && (
                <Badge
                  tone={row.review_priority === 'UNASSESSED' ? 'warning' : row.review_priority}
                  data-priority={row.review_priority}
                >
                  {priorityLabel(row.review_priority)}
                </Badge>
              )}
              {entry.oldPagesNote && (
                <span className="full-clause-page-note">{entry.oldPagesNote}</span>
              )}
              {showMultiPageProvenance && (
                <span className="provenance-line">
                  <ExternalLink size={13} aria-hidden="true" /> {entry.sourcePagesLabel}
                </span>
              )}
              {hasNotes && (
                <button
                  type="button"
                  className="clause-review-pill"
                  aria-label={reviewLabel}
                  aria-expanded={showInlineReviewBlock}
                  aria-controls={notesId}
                  onClick={() => setNotesExpanded(!showInlineReviewBlock)}
                >
                  <AlertTriangle size={13} aria-hidden="true" />
                  {!showInlineReviewBlock && <span>{reviewLabel}</span>}
                </button>
              )}
            </div>

            {!entry.missingAlignment && (
              <Button
                type="button"
                variant="ghost"
                className={isSelected ? 'details-toggle' : 'icon-btn full-clause-expand-btn'}
                aria-label={isSelected ? 'Chi tiết' : `Chi tiết ${entry.heading}`}
                aria-expanded={detailsOpen}
                aria-controls={detailsId}
                onClick={() => {
                  setDetailsOpen((open) => !open)
                  if (!detailsOpen) setNotesExpanded(true)
                }}
              >
                {isSelected && 'Chi tiết'}
                <ChevronDown size={15} className={`disclosure-chevron${detailsOpen ? ' open' : ''}`} aria-hidden="true" />
              </Button>
            )}
          </div>
        )}

        {entry.spanningPages.length > 1 && (
          <p className="full-clause-page-note full-clause-page-span">Trang {entry.spanningPages.join(', ')}</p>
        )}

        {textContent}

        {hasNotes && (
          <div id={notesId} hidden={!showInlineReviewBlock} className="full-clause-insights">
            {showInlineReviewBlock && (
              <>
                {semanticIncomplete && entry.hasChange && (
                  <p className="muted" style={{ margin: 0 }}>{incompleteSemanticMessage}</p>
                )}
                {hasDeltas && (
                  <div className="full-delta-strip">
                    {row.entity_deltas.map((delta, dIdx) => (
                      <CompactDeltaItem key={`${delta.signal_type}-${dIdx}`} delta={delta} />
                    ))}
                  </div>
                )}
                {entry.showReview && (
                  <div className="review-callout full-review-callout">
                    <ShieldAlert size={16} aria-hidden="true" />
                    <ul className="review-reasons-list">
                      {entry.reviewItems.length > 0
                        ? entry.reviewItems.map((reason) => <li key={reason}>{reason}</li>)
                        : <li>Cần kiểm tra thủ công.</li>}
                    </ul>
                  </div>
                )}
                {entry.nodeNotes.length > 0 && (
                  <p className="full-node-notes">{entry.nodeNotes.join('; ')}</p>
                )}
              </>
            )}
          </div>
        )}
        {semanticIncomplete && entry.hasChange && !hasNotes && isSelected && <p className="muted">{incompleteSemanticMessage}</p>}

        {!isQuietUnchanged && !entry.missingAlignment && (
          <Disclosure id={detailsId} open={detailsOpen}>
            <div className="full-clause-drawer">
              <EvidenceDrawer row={row} result={result} />
            </div>
          </Disclosure>
        )}
      </article>

      {entry.pagesAfter.map((page) => (
        <div
          key={`p-after-${entry.key}-${page}`}
          className="doc-page-separator"
          role="separator"
          aria-label={`Trang ${page}`}
          data-page={page}
        >
          <span>Trang {page}</span>
        </div>
      ))}
    </>
  )
})

function CompactDeltaItem({ delta }: { delta: EntityDelta }) {
  const oldVal = formatEntityValue(delta.old_entity)
  const newVal = formatEntityValue(delta.new_entity)
  const hasVals = Boolean(delta.old_entity || delta.new_entity)
  const ambiguous = delta.old_entity?.is_ambiguous || delta.new_entity?.is_ambiguous
  const paired = delta.pairing_status === 'PAIRED'
  const reordered = delta.pairing_status === 'ORDER_CHANGED'
  const showSummary = !hasVals || reordered || delta.pairing_status === 'AMBIGUOUS'

  return (
    <div className="full-delta-pill" data-signal={delta.signal_type} data-pairing={delta.pairing_status}>
      <span className="full-delta-label">{signalLabel(delta.signal_type)}</span>
      <DeltaBadge delta={delta} />
      {hasVals && (
        <span className="full-delta-vals">
          {delta.old_entity && <span>{oldVal}</span>}
          {delta.old_entity && delta.new_entity && (
            <b aria-hidden="true">{reordered ? '⇄' : paired && delta.is_value_changed ? '→' : '/'}</b>
          )}
          {delta.new_entity && <span>{newVal}</span>}
        </span>
      )}
      {showSummary && delta.summary && (
        <span className="full-delta-vals">{formatDeltaSummary(delta.summary)}</span>
      )}
      {ambiguous && (
        <span className="full-delta-ambig">
          ({ambiguityLabel(delta.old_entity?.ambiguity_reason ?? delta.new_entity?.ambiguity_reason)})
        </span>
      )}
    </div>
  )
}
