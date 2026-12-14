import { diffTextParts } from '../textTokenDiff'
import { AlertTriangle } from 'lucide-react'
import { memo, useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  buildFullDocumentEntries,
  FULL_DOCUMENT_FALLBACK,
  groupFullDocumentStream,
  type FullDocumentEntry,
  type FullDocumentFallbackPart,
  type FullDocumentMoveJump,
  type FullDocumentMoveStub,
} from '../fullDocument'
import { INLINE_UNAVAILABLE_MESSAGE, type InlineDiffSegment } from '../inlineDiff'
import { smoothScrollBehavior } from '../motion'
import { OCR_LABEL } from '../ocr'
import type { StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'
import { SourceProvenance } from './SourceProvenance'
import { TableCard, UnresolvedTableRegions } from './TableDiffView'
import { Alert } from './ui'

export interface FullDocumentViewProps {
  result: StructuredResult
  selected: number
  scrollRequest?: { index: number; seq: number } | null
  canSelectClause?: (index: number) => boolean
  onSelectClause: (index: number) => void
  onScrollActiveClause: (index: number) => void
  onJumpToRow: (index: number) => void
}

export function FullDocumentView({
  result,
  selected,
  scrollRequest,
  canSelectClause,
  onSelectClause,
  onScrollActiveClause,
  onJumpToRow,
}: FullDocumentViewProps) {
  const entries = useMemo(() => buildFullDocumentEntries(result), [result])

  const [changesOnly, setChangesOnly] = useState(false)
  const [expandedRuns, setExpandedRuns] = useState<ReadonlySet<number>>(() => new Set())
  const [revealedIndex, setRevealedIndex] = useState<number | null>(() => (selected !== 0 ? selected : null))
  const [prevResult, setPrevResult] = useState(result)
  if (prevResult !== result) {
    setPrevResult(result)
    setChangesOnly(false)
    setExpandedRuns(new Set())
    setRevealedIndex(selected !== 0 ? selected : null)
  }

  // If external jump/scroll targets an unchanged clause while "Chỉ hiện chỗ thay đổi" is active, reveal it.
  const [prevScrollSeqState, setPrevScrollSeqState] = useState(0)
  if (scrollRequest && scrollRequest.seq !== prevScrollSeqState) {
    setPrevScrollSeqState(scrollRequest.seq)
    setRevealedIndex(scrollRequest.index)
    const targetIdx = entries.findIndex((e) => e.alignmentIndex === scrollRequest.index)
    if (targetIdx >= 0 && entries[targetIdx].collapsible && changesOnly) {
      setChangesOnly(false)
    }
  }

  const streamItems = useMemo(
    () =>
      groupFullDocumentStream(entries, {
        contextSize: 2,
        minCollapseRun: 2,
        changesOnly,
        expandedGroupStarts: expandedRuns,
        forceVisibleAlignmentIndex: revealedIndex,
      }),
    [changesOnly, entries, expandedRuns, revealedIndex],
  )

  const visibleSelectableIndices = useMemo(
    () =>
      streamItems.flatMap((item) =>
        item.kind === 'entry' && (!canSelectClause || canSelectClause(item.entry.alignmentIndex))
          ? [item.entry.alignmentIndex]
          : [],
      ),
    [canSelectClause, streamItems],
  )

  const selectClause = useCallback((index: number) => {
    if (!canSelectClause || canSelectClause(index)) onSelectClause(index)
  }, [canSelectClause, onSelectClause])

  const streamRef = useRef<HTMLElement>(null)
  const clauseRefs = useRef(new Map<number, HTMLElement>())
  const pendingExpandFocusIndex = useRef<number | null>(null)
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

  const expandRun = useCallback((startIndex: number) => {
    pendingExpandFocusIndex.current = entries[startIndex]?.alignmentIndex ?? null
    setExpandedRuns((prev) => {
      const next = new Set(prev)
      next.add(startIndex)
      return next
    })
  }, [entries])

  const handleMoveJump = useCallback((jump: FullDocumentMoveJump) => {
    if (jump.stubId) {
      const stubEl = document.getElementById(jump.stubId)
      if (stubEl) {
        if (typeof stubEl.scrollIntoView === 'function') {
          stubEl.scrollIntoView({ block: 'center', behavior: smoothScrollBehavior() })
        }
        stubEl.querySelector<HTMLButtonElement>('button')?.focus()
        return
      }
    }
    if (jump.targetRowIndex !== null) {
      onJumpToRow(jump.targetRowIndex)
    }
  }, [onJumpToRow])

  const handleStubJump = useCallback((targetAlignmentIndex: number) => {
    onJumpToRow(targetAlignmentIndex)
    scrollToClause(targetAlignmentIndex)
  }, [onJumpToRow, scrollToClause])

  useEffect(() => {
    if (initialScrolledResult.current === result) return
    initialScrolledResult.current = result
    programmaticTarget.current = null
    if (selected !== 0) scrollToClause(selected)
  }, [result, selected, scrollToClause])

  useEffect(() => {
    const targetIdx = pendingExpandFocusIndex.current
    if (targetIdx === null) return
    const targetEl = clauseRefs.current.get(targetIdx)
    if (targetEl) {
      pendingExpandFocusIndex.current = null
      targetEl.focus({ preventScroll: true })
    }
  }, [streamItems])

  useEffect(() => {
    if (!scrollRequest || scrollRequest.seq === lastScrollSeq.current) return
    lastScrollSeq.current = scrollRequest.seq
    scrollToClause(scrollRequest.index)
  }, [scrollRequest, scrollToClause])

  useEffect(() => {
    let rafId: number | null = null
    const stream = streamRef.current
    const syncTreeFromScroll = () => {
      if (!visibleSelectableIndices.length) return
      const target = programmaticTarget.current
      if (target) {
        if (target.settledTop === undefined || target.settledTop === window.scrollY) return
        programmaticTarget.current = null
      }

      const readingLineY = 160
      // Clause tops are in DOM order. Only inspect the boxes needed to find
      // the last clause above the reading line, including with content-visibility.
      let low = 0
      let high = visibleSelectableIndices.length
      while (low < high) {
        const mid = Math.floor((low + high) / 2)
        const rect = clauseRefs.current.get(visibleSelectableIndices[mid])?.getBoundingClientRect()
        if (!rect || (!rect.height && !rect.top && !rect.bottom)) return
        if (rect.top <= readingLineY) low = mid + 1
        else high = mid
      }

      const candidate = visibleSelectableIndices[Math.max(0, low - 1)]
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
  }, [onScrollActiveClause, visibleSelectableIndices])

  const toolbar = (
    <header className="doc-diff-toolbar">
      <div className="doc-diff-legend" aria-label="Chú giải thay đổi">
        <span className="doc-legend-item is-del">
          <b aria-hidden="true">-</b>
          <span className="doc-legend-del-text">Xoá</span>
        </span>
        <span className="doc-legend-item is-add">
          <b aria-hidden="true">+</b>
          <span className="doc-legend-add-text">Thêm</span>
        </span>
        <span className="doc-legend-item is-move">
          <b aria-hidden="true">↔</b>
          <span>Chuyển</span>
        </span>
        <span className="doc-legend-item is-mod">
          <b aria-hidden="true">~</b>
          <span>Đổi</span>
        </span>
      </div>

      <button
        type="button"
        role="switch"
        aria-checked={changesOnly}
        className={`doc-changes-switch${changesOnly ? ' is-active' : ''}`}
        onClick={() => setChangesOnly((prev) => !prev)}
      >
        <span className="doc-switch-track" aria-hidden="true">
          <span className="doc-switch-thumb" />
        </span>
        <span>Chỉ hiện chỗ thay đổi</span>
      </button>
    </header>
  )

  return (
    <section
      ref={streamRef}
      className="full-document-view"
      aria-label="Toàn văn tài liệu đối chiếu"
    >
      {result.scan_ocr ? <>
        {toolbar}
        <UnresolvedTableRegions scan={result.scan_ocr} />
      </> : toolbar}

      {streamItems.length === 0 ? (
        <p className="doc-empty-changes muted">Không có chỗ thay đổi.</p>
      ) : (
        streamItems.map((item) => {
          if (item.kind === 'page') {
            return (
              <div
                key={item.key}
                className="doc-page-separator"
                role="separator"
                aria-label={`Trang ${item.page}${item.usesOcr ? ` · ${OCR_LABEL}` : ''}`}
                data-page={item.page}
              >
                <span>Trang {item.page}</span>
                {item.usesOcr && <OcrBadge />}
              </div>
            )
          }

          if (item.kind === 'collapsed') {
            return (
              <div key={item.key} className="doc-collapsed-run">
                <button
                  type="button"
                  className="doc-collapsed-btn"
                  aria-expanded={false}
                  onClick={() => expandRun(item.startIndex)}
                >
                  … {item.count} đoạn không đổi
                </button>
              </div>
            )
          }

          if (item.kind === 'stub') {
            return (
              <MoveSourceStubLine
                key={item.stub.key}
                stub={item.stub}
                onJump={handleStubJump}
              />
            )
          }

          return (
            <FullDocumentClauseBlock
              key={item.entry.key}
              entry={item.entry}
              result={result}
              isSelected={item.entry.alignmentIndex === selected}
              onSelectClause={selectClause}
              onJumpToRow={onJumpToRow}
              onMoveJump={handleMoveJump}
              setClauseRef={setClauseRef}
            />
          )
        })
      )}
    </section>
  )
}

const MoveSourceStubLine = memo(function MoveSourceStubLine({
  stub,
  onJump,
}: {
  stub: FullDocumentMoveStub
  onJump: (targetAlignmentIndex: number) => void
}) {
  return (
    <div
      id={stub.id}
      className="doc-move-stub"
      data-move-stub={stub.targetAlignmentIndex}
    >
      <span className="doc-gutter is-moved" aria-hidden="true" data-gutter="↔">↔</span>
      <span className="sr-only">di chuyển: </span>
      <span>
        <span className="doc-move-stub-preview">{stub.previewText}</span>
        {stub.usesOcr && <> <OcrBadge /></>}
      </span>
      <button
        type="button"
        className="doc-move-jump"
        onClick={() => onJump(stub.targetAlignmentIndex)}
      >
        chuyển đến {stub.destinationLabel}
      </button>
    </div>
  )
})

interface ClauseBlockProps {
  entry: FullDocumentEntry
  result: StructuredResult
  isSelected: boolean
  onSelectClause: (index: number) => void
  onJumpToRow: (index: number) => void
  onMoveJump: (jump: FullDocumentMoveJump) => void
  setClauseRef: (alignmentIndex: number, el: HTMLElement | null) => void
}

const FullDocumentClauseBlock = memo(function FullDocumentClauseBlock({
  entry,
  result,
  isSelected,
  onSelectClause,
  onJumpToRow,
  onMoveJump,
  setClauseRef,
}: ClauseBlockProps) {
  const headingId = useId()
  const articleRef = useCallback(
    (el: HTMLElement | null) => setClauseRef(entry.alignmentIndex, el),
    [entry.alignmentIndex, setClauseRef],
  )

  const { row } = entry
  const Heading = entry.isArticle ? 'h2' : 'h3'
  const tableHeadingLevel = entry.isArticle ? 'h3' : 'h4'

  const renderTable = (index: number) => {
    const slot = entry.tableSlots[index]
    if (!slot?.view) return null
    const { view: table, extraOld = '', extraNew = '' } = slot
    const sourceDetails = extraOld || extraNew ? diffTextParts(extraOld, [extraNew]) : []
    return (
      <div key={`tbl-${index}`} className="full-clause-tables">
        <TableCard
          table={table}
          row={row}
          result={result}
          renderedTableCount={entry.tableSlots.length}
          onJumpToRow={onJumpToRow}
          showAll
          documentMode
          headingLevel={tableHeadingLevel}
        />
        {sourceDetails.length > 0 && (
          <div className="document-text full-clause-text full-table-source-text">
            <p>{sourceDetails.map((seg, i) => (
              <DocumentDiffSegment key={i} seg={seg} isMovedBlock={false} />
            ))}</p>
          </div>
        )}
      </div>
    )
  }

  const renderFallbackSide = (parts: FullDocumentFallbackPart[], side: 'old' | 'new') => {
    if (!parts.length) return null
    return (
      <div className="full-fallback-side" data-side={side}>
        <div className="full-fallback-label">{side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'}</div>
        {parts.map((part, index) => 'rows' in part ? (
          <div className="table-diff-scroll" key={index}>
            <table><tbody>
              {part.rows.map((cells, rowIndex) => (
                <tr key={rowIndex}>{cells.map((text, cellIndex) => <td key={cellIndex}>{text}</td>)}</tr>
              ))}
            </tbody></table>
          </div>
        ) : (
          <div className={`document-text full-clause-text full-clause-${side}`} key={index}>
            <p>{part.text}</p>
          </div>
        ))}
      </div>
    )
  }

  let textContent
  if (entry.textDiff.status === 'unavailable') {
    textContent = (
      <div className="full-clause-fallback">
        <Alert tone="warning">
          {entry.textDiff.reason === INLINE_UNAVAILABLE_MESSAGE ? FULL_DOCUMENT_FALLBACK : entry.textDiff.reason}
        </Alert>
        {entry.tableNotes.map((note) => <p key={note} className="full-node-notes">{note}</p>)}
        <div className="full-fallback-versions">
          {renderFallbackSide(entry.fallbackOld, 'old')}
          {renderFallbackSide(entry.fallbackNew, 'new')}
        </div>
      </div>
    )
  } else {
    const blocks: ReactNode[] = []
    let spans: ReactNode[] = []
    for (const [index, seg] of entry.textDiff.segments.entries()) {
      if (seg.tableSlot === undefined) {
        spans.push(
          <DocumentDiffSegment
            key={index}
            seg={seg}
            isMovedBlock={entry.isMovedBlock}
          />,
        )
        continue
      }
      if (spans.length) {
        blocks.push(
          <div
            key={`text-before-${index}`}
            className="document-text full-clause-text"
          >
            <p>{spans}</p>
          </div>,
        )
        spans = []
      }
      const table = renderTable(seg.tableSlot)
      if (table) blocks.push(table)
    }
    if (spans.length) {
      blocks.push(
        <div
          key="text-tail"
          className="document-text full-clause-text"
        >
          <p>{spans}</p>
        </div>,
      )
    }
    const onlyMovedOutTable =
      blocks.length === 0
      && entry.isMoveSourceStub
      && entry.tableSlots.length > 0
    textContent = blocks.length ? blocks : onlyMovedOutTable ? (
      <div className="document-text full-clause-text">
        <p>{entry.heading}</p>
      </div>
    ) : (
      <div className="document-text full-clause-text">
        <p className="muted">Không có nội dung văn bản.</p>
      </div>
    )
  }

  const gutterToneClass = entry.missingAlignment
    ? 'is-unaligned'
    : entry.isMovedBlock || entry.isMoveSourceStub
      ? 'is-moved'
      : row.category === 'DELETED'
        ? 'is-deleted'
        : row.category === 'ADDED'
          ? 'is-added'
          : entry.hasChange
            ? 'is-modified'
            : ''

  return (
    <article
      ref={articleRef}
      tabIndex={-1}
      aria-labelledby={headingId}
      id={`full-clause-${entry.alignmentIndex}`}
      data-alignment-index={entry.alignmentIndex}
      data-category={entry.missingAlignment ? undefined : row.category}
      className={[
        'full-clause',
        isSelected ? 'is-selected' : '',
        entry.missingAlignment ? 'is-unaligned' : entry.hasChange ? 'is-changed' : 'is-unchanged',
        entry.isArticle ? 'is-article' : '',
        entry.isMoveSourceStub ? 'is-move-source' : '',
        entry.isMovedBlock ? 'is-moved' : '',
        !entry.isMovedBlock && !entry.isMoveSourceStub && row.category === 'ADDED' ? 'is-added' : '',
        !entry.isMovedBlock && !entry.isMoveSourceStub && row.category === 'DELETED' ? 'is-deleted' : '',
      ].filter(Boolean).join(' ')}
      onClick={(event) => {
        const target = event.target as HTMLElement
        if (target.closest('button, a, summary')) return
        onSelectClause(entry.alignmentIndex)
      }}
    >
      <Heading id={headingId} className="sr-only">{entry.heading}</Heading>

      <span
        className={`doc-gutter${gutterToneClass ? ` ${gutterToneClass}` : ''}`}
        aria-hidden="true"
        data-gutter={entry.gutterMark || undefined}
      >
        {entry.gutterMark}
      </span>
      {entry.isMovedBlock && <span className="sr-only">di chuyển: </span>}

      {entry.moveFromLinks.length > 0 && (
        <div className="doc-move-origin" data-moved-text="true">
          {entry.moveFromLinks.map((link) =>
            link.stubId || link.targetRowIndex !== null ? (
              <button
                key={link.key}
                type="button"
                className="doc-move-label-btn"
                onClick={() => onMoveJump(link)}
              >
                chuyển từ {link.positionLabel}
              </button>
            ) : (
              <span key={link.key} className="doc-move-label">
                chuyển từ {link.positionLabel}
              </span>
            ),
          )}
        </div>
      )}

      {entry.provenance ? <>
        <SourceProvenance side="old" pages={entry.provenance.old} />
        <SourceProvenance side="new" pages={entry.provenance.new} />
      </> : entry.usesOcr && <OcrBadge />}
      {textContent}

      {entry.moveToLinks.length > 0 && (
        <div className="doc-move-dest" data-moved-text="true">
          {entry.moveToLinks.map((link) =>
            link.targetRowIndex !== null ? (
              <button
                key={link.key}
                type="button"
                className="doc-move-jump"
                onClick={() => onMoveJump(link)}
              >
                chuyển đến {link.positionLabel}
              </button>
            ) : (
              <span key={link.key} className="doc-move-label">
                chuyển đến {link.positionLabel}
              </span>
            ),
          )}
        </div>
      )}

      {entry.clauseWarnings.length > 0 && (
        <div className="doc-clause-warnings">
          {entry.clauseWarnings.map((warning) => (
            <span key={warning} className="doc-clause-warning">
              <AlertTriangle size={13} aria-hidden="true" />
              <span>{warning}</span>
            </span>
          ))}
        </div>
      )}

      {entry.spanningPages.length > 1 && (
        <p className="full-clause-page-note full-clause-page-span">
          Trang {entry.spanningPages.join(', ')}
        </p>
      )}
    </article>
  )
})

function DocumentDiffSegment({
  seg,
  isMovedBlock,
}: {
  seg: InlineDiffSegment
  isMovedBlock: boolean
}) {
  if (seg.kind === 'equal') {
    if (seg.relationMark === 'move' && !isMovedBlock) {
      return (
        <mark className="doc-diff-move" data-diff="moved" title={seg.tooltip}>
          <span className="sr-only">di chuyển: </span>
          <span className="doc-move-symbol" aria-hidden="true">↔</span>
          <span>{seg.text}</span>
        </mark>
      )
    }
    return <span>{seg.text}</span>
  }

  if (seg.kind === 'insert') {
    const movedInsert = seg.relationMark === 'move'
    if (movedInsert) {
      return (
        <span className="doc-diff-item is-moved-item" data-diff="moved">
          <span className="sr-only">di chuyển: </span>
          <span className="doc-move-symbol" aria-hidden="true">↔</span>
          <ins className="doc-diff-ins is-moved-ins" title={seg.tooltip}>
            {seg.newText}
          </ins>
        </span>
      )
    }
    return (
      <span className="doc-diff-item" data-diff="added">
        <span className="sr-only">thêm: </span>
        <ins className="doc-diff-ins" title={seg.tooltip}>
          {seg.newText}
        </ins>
      </span>
    )
  }

  if (seg.kind === 'delete') {
    const movedDelete = seg.relationMark === 'move'
    if (movedDelete) {
      return (
        <span className="doc-diff-item is-moved-item" data-diff="moved-source">
          <span className="sr-only">di chuyển: </span>
          <span className="doc-move-symbol" aria-hidden="true">↔</span>
          <del className="doc-diff-del is-moved-del" title={seg.tooltip}>
            {seg.oldText}
          </del>
        </span>
      )
    }
    return (
      <span className="doc-diff-item" data-diff="deleted">
        <span className="sr-only">đã xóa: </span>
        <del className="doc-diff-del" title={seg.tooltip}>
          {seg.oldText}
        </del>
      </span>
    )
  }

  if (seg.kind === 'replace') {
    return (
      <span className="doc-diff-pair" data-diff="modified">
        <span className="doc-diff-item" data-diff="deleted">
          <span className="sr-only">đã xóa: </span>
          <del className="doc-diff-del" title={seg.tooltip}>{seg.oldText}</del>
        </span>
        <span className="doc-diff-item" data-diff="added">
          <span className="sr-only">thêm: </span>
          <ins className="doc-diff-ins" title={seg.tooltip}>{seg.newText}</ins>
        </span>
      </span>
    )
  }

  if (seg.kind === 'label' || seg.kind === 'format') {
    if (seg.oldText !== undefined || seg.newText !== undefined) {
      return (
        <span className="doc-diff-pair" data-diff={seg.kind} title={seg.tooltip}>
          {seg.oldText !== undefined && (
            <span className="doc-diff-item" data-diff="deleted">
              <span className="sr-only">đã xóa: </span>
              <del className="doc-diff-del">{seg.oldText}</del>
            </span>
          )}
          {seg.newText !== undefined && (
            <span className="doc-diff-item" data-diff="added">
              <span className="sr-only">thêm: </span>
              <ins className="doc-diff-ins">{seg.newText}</ins>
            </span>
          )}
        </span>
      )
    }
    return <span>{seg.text}</span>
  }

  return null
}
