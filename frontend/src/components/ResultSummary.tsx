import { memo, useEffect, useId, useRef, useState } from 'react'
import { AlertTriangle, FileDiff } from 'lucide-react'
import {
  buildSummaryWarnings,
  collectGlobalWarningEntries,
  documentPageWarnings,
  effectiveRowReviewItems,
  hasResultWarningsOrReview,
  isResultPartial,
  isSemanticIncomplete,
  ocrUnavailableMessage,
  ocrUnavailableSides,
  shouldShowRowReview,
} from '../semanticStage'
import type { StructuredResult } from '../types'
import { WarningMenuPanel, WarningMenuTrigger } from './WarningMenu'

export type TreeFilterMode = 'all' | 'changed' | 'review'

interface ResultSummaryProps {
  result: StructuredResult
  /** changed: rows with a real change (UNCOMPARED excluded); review: rows to look at; ocrVerify: changes to check on the original; uncompared: rows not compared. */
  counts: { changed: number; review: number; ocrVerify?: number; uncompared?: number }
  hasUnaligned?: boolean
  activeFilter?: TreeFilterMode
  onFilterChange?: (next: TreeFilterMode) => void
}

export const ResultSummary = memo(function ResultSummary({ result, counts, hasUnaligned = false, activeFilter = 'all', onFilterChange }: ResultSummaryProps) {
  const needsAttention = hasUnaligned || hasResultWarningsOrReview(result)
  const partial = isResultPartial(result)
  const semanticIncomplete = isSemanticIncomplete(result)
  const pageWarnings = documentPageWarnings(result)
  const triggerRef = useRef<HTMLButtonElement>(null)

  const warningMenuId = useId()
  const [prevResult, setPrevResult] = useState(result)
  const [warningsOpen, setWarningsOpen] = useState(false)
  if (prevResult !== result) {
    setPrevResult(result)
    setWarningsOpen(false)
  }

  useEffect(() => {
    if (!warningsOpen) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      const panel = document.getElementById(warningMenuId)
      if (panel?.contains(document.activeElement)) triggerRef.current?.focus()
      setWarningsOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [warningMenuId, warningsOpen])

  const rowLevelCodes = new Set<string>()
  if (result.alignments.length > 0) {
    for (const row of result.alignments) {
      if (shouldShowRowReview(row, result)) {
        for (const code of effectiveRowReviewItems(row, result)) rowLevelCodes.add(code)
      }
      for (const td of row.table_diffs ?? []) {
        for (const code of td.warnings ?? []) rowLevelCodes.add(code)
      }
    }
  }

  const pageCodeSet = new Set<string>(pageWarnings.flatMap((entry) => entry.warnings))
  const excludedSummaryCodes = new Set<string>([...rowLevelCodes, ...pageCodeSet])
  const summaryOptions = { pageCodes: pageCodeSet, suppressIncompleteSemantic: semanticIncomplete }
  const deduplicatedEntries = collectGlobalWarningEntries(result, {
    ...summaryOptions, excludeCodes: excludedSummaryCodes,
  })
  const globalEntries = deduplicatedEntries.length || pageWarnings.length
    ? deduplicatedEntries
    : collectGlobalWarningEntries(result, { ...summaryOptions, excludeCodes: pageCodeSet })

  const summaryWarnings = buildSummaryWarnings(globalEntries, pageWarnings)
  const warningMessages = summaryWarnings.map((warning) => warning.text)
  const unavailableSides = ocrUnavailableSides(result)
  const uncomparedCount = counts.uncompared ?? 0
  const ocrVerifyCount = counts.ocrVerify ?? 0
  const blockingLines = [
    ...unavailableSides.map(ocrUnavailableMessage),
    ...(uncomparedCount > 0 ? [`${uncomparedCount} đoạn chưa so sánh được vì trang tương ứng ở bản kia OCR lỗi.`] : []),
  ]
  const isBlocked = blockingLines.length > 0 || summaryWarnings.some((warning) => warning.blocking)
  const menuWarnings = warningMessages.filter((text) => !blockingLines.includes(text))

  const tableStatuses = result.alignments.flatMap((r) => (r.table_diffs ?? []).map((td) => td.table_status))
  const hasResourcePartial =
    result.routing_metadata?.processing_status === 'PARTIAL'
    || (result.routing_metadata?.limitations?.length ?? 0) > 0
    || tableStatuses.includes('INCOMPLETE_BUDGET')
  const hasRefusedTable = tableStatuses.includes('REFUSED_IRREGULAR')

  const statusHeadline = isBlocked
    ? 'Chưa so sánh đầy đủ'
    : needsAttention ? 'Có nội dung cần xem lại' : 'Đối chiếu hoàn tất'
  const incompleteNote = semanticIncomplete
    ? 'Phân tích tín hiệu chưa hoàn tất'
    : hasResourcePartial && hasRefusedTable
      ? 'Chỉ xử lý một phần do giới hạn tài nguyên và cấu trúc bảng không đều'
      : hasResourcePartial
        ? 'Chỉ xử lý một phần do giới hạn tài nguyên'
        : hasRefusedTable
          ? 'Có bảng chưa đối chiếu đầy đủ do cấu trúc bảng không đều'
          : partial
            ? 'Đối chiếu bảng chưa hoàn tất'
            : null

  const canFilter = Boolean(onFilterChange && (result.alignments.length > 0 || hasUnaligned))

  return (
    <section
      className={`summary-strip${needsAttention ? ' summary-attention' : ''}`}
      aria-label="Tổng hợp trạng thái kết quả"
    >
      <div className="summary-line">
        <div className="summary-status">
          <span className="summary-dot" aria-hidden="true">
            {needsAttention ? <AlertTriangle size={16} /> : <FileDiff size={16} />}
          </span>
          <strong className="summary-headline">{statusHeadline}</strong>
          {incompleteNote && <span className="summary-incomplete-pill">{incompleteNote}</span>}
          <WarningMenuTrigger
            triggerRef={triggerRef}
            count={menuWarnings.length}
            open={warningsOpen}
            controlsId={warningMenuId}
            onToggle={() => setWarningsOpen((open) => !open)}
          />
        </div>

        <p className="summary-stats" aria-label="Tóm tắt thay đổi">
          {canFilter ? (
            <button
              type="button"
              className="summary-stat"
              aria-pressed={activeFilter === 'changed'}
              title="Lọc: chỉ điều khoản có thay đổi"
              onClick={() => onFilterChange?.(activeFilter === 'changed' ? 'all' : 'changed')}
            >
              <strong>{counts.changed}</strong> thay đổi
            </button>
          ) : (
            <span className="summary-stat"><strong>{counts.changed}</strong> thay đổi</span>
          )}
          <span className="summary-sep" aria-hidden="true"> · </span>
          {canFilter ? (
            <button
              type="button"
              className="summary-stat"
              aria-pressed={activeFilter === 'review'}
              title="Lọc: chỉ điều khoản cần xem lại"
              onClick={() => onFilterChange?.(activeFilter === 'review' ? 'all' : 'review')}
            >
              <strong className={counts.review ? 'critical' : undefined}>{counts.review}</strong> cần xem lại
            </button>
          ) : (
            <span className="summary-stat">
              <strong className={counts.review ? 'critical' : undefined}>{counts.review}</strong> cần xem lại
            </span>
          )}
          {ocrVerifyCount > 0 && (
            <>
              <span className="summary-sep" aria-hidden="true"> · </span>
              <span className="summary-stat is-ocr"><strong>{ocrVerifyCount}</strong> cần đối chiếu bản gốc</span>
            </>
          )}
          {uncomparedCount > 0 && (
            <>
              <span className="summary-sep" aria-hidden="true"> · </span>
              <span className="summary-stat is-uncompared"><strong>{uncomparedCount}</strong> chưa so sánh được</span>
            </>
          )}
        </p>
      </div>

      {blockingLines.length > 0 && (
        <div className="summary-blocking" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            {blockingLines.map((line) => <p key={line}>{line}</p>)}
          </div>
        </div>
      )}

      {result.scope_notice && <p className="summary-scope-notice">{result.scope_notice}</p>}
      <WarningMenuPanel id={warningMenuId} open={warningsOpen} warnings={menuWarnings} />
    </section>
  )
})
