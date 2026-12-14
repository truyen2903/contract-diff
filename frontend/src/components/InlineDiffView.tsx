import { useEffect, useMemo, useRef } from 'react'
import {
  buildInlineClauseDiff,
  INLINE_UNAVAILABLE_MESSAGE,
  type InlineDiffSegment,
  type InlineTableEntry,
} from '../inlineDiff'
import { smoothScrollBehavior } from '../motion'
import { scanSourceEvidence } from '../ocr'
import { nodeFor } from '../report'
import { categoryLabel, changeTypeLabel, indexOcrSources } from '../semanticStage'
import { visibleTableHeaderChips } from '../tableDiff'
import type { AlignmentRow, StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'
import { SourceProvenance } from './SourceProvenance'
import { TableDiffView, TableSourceEvidence, UnresolvedTableRegions } from './TableDiffView'
import { Alert, Badge, Button, Card } from './ui'

export interface InlineDiffViewProps {
  result: StructuredResult
  row: AlignmentRow
  onJumpToRow?: (rowIndex: number) => void
  onSwitchToSideBySide?: () => void
}

export function InlineDiffView({
  result,
  row,
  onJumpToRow,
  onSwitchToSideBySide,
}: InlineDiffViewProps) {
  const inline = useMemo(() => buildInlineClauseDiff(result, row), [result, row])
  const oldNode = useMemo(() => nodeFor(row, 'old', result), [result, row])
  const newNode = useMemo(() => nodeFor(row, 'new', result), [result, row])
  const textRef = useRef<HTMLDivElement>(null)

  const extraChangeTypes = row.category === 'UNCHANGED' ? (row.change_types ?? []) : []
  const textUnavailable = inline.textDiff.status === 'unavailable'
  const hasTables = inline.tables.length > 0
  const usesOcr = useMemo(() => indexOcrSources(result).rowUsesOcr(row), [result, row])

  useEffect(() => {
    const container = textRef.current
    if (!container || typeof container.scrollTo !== 'function') return
    if (container.scrollHeight <= container.clientHeight) return
    const firstMark = container.querySelector<HTMLElement>('.diff-mark')
    if (firstMark) {
      const targetTop = Math.max(0, firstMark.offsetTop - 48)
      container.scrollTo({ top: targetTop, behavior: smoothScrollBehavior() })
    }
  }, [row])

  const header = (
    <header>
      <div className="pane-heading-group">
        <span className="pane-side-label">Gộp</span>
        <h2>{inline.heading}</h2>
        {!result.scan_ocr && usesOcr && <OcrBadge />}
        {row.category !== 'UNCHANGED' && (
          <Badge tone={row.category} data-category={row.category}>
            {categoryLabel(row.category)}
          </Badge>
        )}
        {extraChangeTypes.map((ct) => (
          <Badge key={ct} tone="neutral" data-change-type={ct}>
            {changeTypeLabel(ct)}
          </Badge>
        ))}
      </div>
      <span className="source-pages">{inline.pagesLabel}</span>
    </header>
  )

  return (
    <article className="diff-pane inline-diff-pane" aria-label={`Đối chiếu gộp: ${inline.heading}`}>
      {result.scan_ocr ? <>
        {header}
        {oldNode && <SourceProvenance side="old" pages={scanSourceEvidence(result.scan_ocr.old, oldNode)} />}
        {newNode && <SourceProvenance side="new" pages={scanSourceEvidence(result.scan_ocr.new, newNode)} />}
        <UnresolvedTableRegions scan={result.scan_ocr} />
      </> : header}

      {inline.movedTextLinks.length > 0 && (
        <div className="move-links" data-moved-text="true">
          {inline.movedTextLinks.map((item) => {
            const targetIdx = item.targetRowIndex
            return (
              <div key={item.key} className="move-link-row">
                <span className="move-link-copy">
                  <b className="inline-move-symbol" aria-hidden="true">↪</b>
                  <span>{item.text}</span>
                </span>
                {targetIdx !== null && (
                  <button
                    type="button"
                    className="button jump-btn"
                    onClick={() => onJumpToRow?.(targetIdx)}
                  >
                    Đi tới {item.shortLabel}
                  </button>
                )}
              </div>
            )
          })}
        </div>
      )}

      {inline.incomingTableMoves.length > 0 && (
        <div className="move-links">
          {inline.incomingTableMoves.map((item) => {
            const targetIdx = item.targetRowIndex
            return (
              <div key={item.key} className="move-link-row">
                <span className="move-link-copy">
                  <b className="inline-move-symbol" aria-hidden="true">↪</b>
                  <span>{item.text}</span>
                </span>
                {targetIdx !== null && (
                  <button
                    type="button"
                    className="button jump-btn"
                    onClick={() => onJumpToRow?.(targetIdx)}
                  >
                    Đi tới {item.shortLabel}
                  </button>
                )}
              </div>
            )
          })}
        </div>
      )}

      {hasTables && (
        <div className="inline-tables-wrap">
          <div className="inline-block-label">Bảng</div>
          {inline.tables.map((entry) => (
            <InlineTableSection
              key={`inline-tbl-${entry.tableIndex}`}
              entry={entry}
              oldNode={oldNode}
              newNode={newNode}
              row={row}
              result={result}
              showSwitchAction={!textUnavailable}
              onJumpToRow={onJumpToRow}
              onSwitchToSideBySide={onSwitchToSideBySide}
            />
          ))}
        </div>
      )}

      {inline.textDiff.status === 'unavailable' ? (
        <div className="inline-unavailable">
          <Alert tone="warning">{inline.textDiff.reason}</Alert>
          {onSwitchToSideBySide && (
            <Button type="button" variant="secondary" onClick={onSwitchToSideBySide}>
              Chuyển sang Song song
            </Button>
          )}
          <div className="full-fallback-versions">
            {([['old', 'Phiên bản cũ', oldNode], ['new', 'Phiên bản mới', newNode]] as const)
              .map(([side, label, node]) => node && (
                <div key={side} data-side={side} className="full-fallback-side">
                  <div className="full-fallback-label">{label}</div>
                  <div className="document-text"><p>{node.own_text}</p></div>
                </div>
              ))}
          </div>
        </div>
      ) : (
        <div className="inline-text-wrap">
          {hasTables && <div className="inline-block-label">Toàn văn</div>}
          <div ref={textRef} className="document-text inline-document-text">
            {inline.textDiff.segments.length === 0 ? (
              <p className="muted">Không có nội dung văn bản.</p>
            ) : (
              <p>
                {inline.textDiff.segments.map((seg, idx) => (
                  <InlineSegment key={idx} seg={seg} />
                ))}
              </p>
            )}
          </div>
        </div>
      )}

      {inline.footerNotes.length > 0 && (
        <footer>{inline.footerNotes.join('; ')}</footer>
      )}
    </article>
  )
}

function InlineTableSection({
  entry,
  oldNode,
  newNode,
  row,
  result,
  showSwitchAction,
  onJumpToRow,
  onSwitchToSideBySide,
}: {
  entry: InlineTableEntry
  oldNode: ReturnType<typeof nodeFor>
  newNode: ReturnType<typeof nodeFor>
  row: AlignmentRow
  result: StructuredResult
  showSwitchAction: boolean
  onJumpToRow?: (rowIndex: number) => void
  onSwitchToSideBySide?: () => void
}) {
  if (entry.status === 'ready') {
    return (
      <TableDiffView
        tables={[entry.table]}
        oldNode={oldNode}
        newNode={newNode}
        row={row}
        result={result}
        headingLevel="h3"
        onJumpToRow={onJumpToRow}
        showUnresolved={false}
      />
    )
  }

  const { view } = entry
  const movedRowIndex = view.movedTo?.rowIndex ?? null
  const tableNotes = visibleTableHeaderChips(view.chips, row, result)

  return (
    <Card className="table-diff-card">
      <header className="table-diff-heading">
        <div className="table-title-line">
          <h3>{view.title}</h3>
          {view.usesOcr && <OcrBadge />}
          {view.mapping && <span className="table-inline-note">{view.mapping}</span>}
          {tableNotes.map(({ code, label }) => (
            <span key={code} className="table-inline-note is-warning" data-status={code} tabIndex={0}>
              {label}
            </span>
          ))}
        </div>
      </header>
      <TableSourceEvidence table={view} />
      {view.movedTo && (
        <div className="move-links">
          <div className="move-link-row" data-moved-table={view.movedTo.nodeId}>
            <span>{view.movedTo.text}</span>
            {movedRowIndex !== null && (
              <button
                type="button"
                className="button jump-btn"
                onClick={() => onJumpToRow?.(movedRowIndex)}
              >
                Đi tới {view.movedTo.shortLabel}
              </button>
            )}
          </div>
        </div>
      )}
      {view.warning && <Alert>{view.warning}</Alert>}
      {showSwitchAction ? (
        <div className="inline-unavailable">
          <Alert tone="warning">{entry.reason ?? INLINE_UNAVAILABLE_MESSAGE}</Alert>
          {onSwitchToSideBySide && (
            <Button type="button" variant="secondary" onClick={onSwitchToSideBySide}>
              Chuyển sang Song song
            </Button>
          )}
        </div>
      ) : (
        <p className="table-diff-hint">Không thể dựng bảng gộp do dữ liệu vị trí đối chiếu không hợp lệ.</p>
      )}
    </Card>
  )
}

export function InlineSegment({ seg }: { seg: InlineDiffSegment }) {
  if (seg.kind === 'equal') {
    if (seg.relationMark === 'move') {
      return (
        <mark
          className="diff-mark move inline-rel-mark"
          data-diff="moved"
          title={seg.tooltip ?? 'Đã chuyển'}
        >
          <span className="inline-tag" aria-hidden="true">↪</span>
          <span>{seg.text}</span>
        </mark>
      )
    }
    if (seg.relationMark === 'split_merge') {
      return (
        <mark
          className="diff-mark split-merge inline-rel-mark"
          data-diff="split-merge"
          title={seg.tooltip}
        >
          <span className="inline-tag" aria-hidden="true">⇄</span>
          <span>{seg.text}</span>
        </mark>
      )
    }
    return <span>{seg.text}</span>
  }

  if (seg.kind === 'insert') {
    return (
      <span
        className={`inline-seg inline-added${seg.moved ? ' is-moved' : ''}`}
        data-diff="added"
        data-moved={seg.moved ? 'true' : undefined}
      >
        <span className="inline-tag" aria-hidden="true">{seg.moved ? '↪+' : '+'}</span>
        <ins className="diff-mark inserted" title={seg.tooltip}>{seg.newText}</ins>
      </span>
    )
  }

  if (seg.kind === 'delete') {
    return (
      <span
        className={`inline-seg inline-deleted${seg.moved ? ' is-moved' : ''}`}
        data-diff="deleted"
        data-moved={seg.moved ? 'true' : undefined}
      >
        <span className="inline-tag" aria-hidden="true">{seg.moved ? '↪−' : '−'}</span>
        <del className="diff-mark deleted" title={seg.tooltip}>{seg.oldText}</del>
      </span>
    )
  }

  if (seg.kind === 'replace') {
    return (
      <span
        className={`inline-seg inline-modified${seg.moved ? ' is-moved' : ''}`}
        data-diff="modified"
        data-moved={seg.moved ? 'true' : undefined}
      >
        <span className="inline-tag" aria-hidden="true">{seg.moved ? '↪~' : '~'}</span>
        <del className="diff-mark deleted" title={seg.tooltip}>{seg.oldText}</del>
        <span className="inline-arrow" aria-hidden="true">→</span>
        <ins className="diff-mark modified" title={seg.tooltip}>{seg.newText}</ins>
      </span>
    )
  }

  if (seg.kind === 'label') {
    return (
      <span
        className={`inline-seg inline-label${seg.moved ? ' is-moved' : ''}`}
        data-diff="label"
        data-moved={seg.moved ? 'true' : undefined}
        title={seg.tooltip}
      >
        <span className="inline-tag" aria-hidden="true">#</span>
        {seg.text !== undefined && <mark className="diff-mark label">{seg.text}</mark>}
        {seg.oldText !== undefined && <del className="diff-mark deleted">{seg.oldText}</del>}
        {seg.oldText !== undefined && seg.newText !== undefined && (
          <span className="inline-arrow" aria-hidden="true">→</span>
        )}
        {seg.newText !== undefined && <ins className="diff-mark label">{seg.newText}</ins>}
      </span>
    )
  }

  return (
    <span
      className={`inline-seg inline-format${seg.moved ? ' is-moved' : ''}`}
      data-diff="format"
      data-moved={seg.moved ? 'true' : undefined}
      title={seg.tooltip}
    >
      <span className="inline-tag" aria-hidden="true">~</span>
      {seg.oldText !== undefined && <del className="diff-mark deleted">{seg.oldText}</del>}
      {seg.oldText !== undefined && seg.newText !== undefined && (
        <span className="inline-arrow" aria-hidden="true">→</span>
      )}
      {seg.newText !== undefined && <ins className="diff-mark format">{seg.newText}</ins>}
    </span>
  )
}
