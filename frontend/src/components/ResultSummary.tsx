import { memo, useEffect, useId, useRef, useState } from 'react'
import { AlertTriangle, FileDiff } from 'lucide-react'
import { excludedScanPages, hasOcrResult, OCR_RELIABILITY_WARNING } from '../ocr'
import {
  collectGlobalWarningEntries,
  documentPageWarnings,
  effectiveRowReviewItems,
  hasResultWarningsOrReview,
  isResultPartial,
  isSemanticIncomplete,
  reasonLabel,
  scanWarningOrder,
  shouldShowRowReview,
} from '../semanticStage'
import type { OcrSideScope, StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'
import { WarningMenuPanel, WarningMenuTrigger } from './WarningMenu'

export type TreeFilterMode = 'all' | 'changed' | 'review'

interface ResultSummaryProps {
  result: StructuredResult
  counts: { changed: number; semantic: number; review: number }
  hasUnaligned?: boolean
  activeFilter?: TreeFilterMode
  onFilterChange?: (next: TreeFilterMode) => void
}

const scanLanguageLabels = { vie: 'Tiếng Việt', eng: 'Tiếng Anh', 'vie+eng': 'Tiếng Việt + Tiếng Anh' }

function ScanSideSummary({ label, scope }: { label: string; scope: OcrSideScope }) {
  const excluded = excludedScanPages(scope)
  const edited = scope.pages.reduce((count, page) => count + page.edited_line_count, 0)
  const { selection, range } = scope
  return (
    <li>
      <strong>{label}</strong>{' · '}
      Trang {range.first_page}–{range.last_page} / {scope.physical_page_count}
      {(range.first_page !== selection.first_page || range.last_page !== selection.last_page)
        && ` (đã chọn ${selection.first_page}–${selection.last_page})`}
      {' · '}{'language' in selection ? scanLanguageLabels[selection.language] : 'PDF kỹ thuật số'}
      {scope.kind === 'SCAN' && ` · ${edited} dòng đã sửa`}
      {excluded.length > 0 && ` · Loại trừ trang ${excluded.join(', ')}`}
      {scope.edits_truncated && ' · Đã lược bớt trích đoạn hiệu đính'}
    </li>
  )
}

export const ResultSummary = memo(function ResultSummary({ result, counts, hasUnaligned = false, activeFilter = 'all', onFilterChange }: ResultSummaryProps) {
  const needsAttention = hasUnaligned || hasResultWarningsOrReview(result)
  const partial = isResultPartial(result)
  const semanticIncomplete = isSemanticIncomplete(result)
  const pageWarnings = documentPageWarnings(result)
  const scan = result.scan_ocr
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

  const seenMessages = new Set<string>()
  const warningEntries: { text: string; order: number }[] = []
  const pushWarning = (msg: string, order: number) => {
    if (!seenMessages.has(msg)) {
      seenMessages.add(msg)
      warningEntries.push({ text: msg, order })
    }
  }

  const summarySourcePrefix: Record<typeof globalEntries[number]['source'], string> = {
    old: 'Cũ',
    new: 'Mới',
    both_docs: 'Cũ, Mới',
    routing: 'Định tuyến',
    top: 'Tổng hợp',
  }

  for (const entry of globalEntries) {
    if (scan) {
      for (const code of entry.codes) {
        const label = reasonLabel(code)
        pushWarning(entry.showSource ? `${summarySourcePrefix[entry.source]} (${label})` : label, scanWarningOrder(code))
      }
    } else {
      const body = entry.codes.map(reasonLabel).join(', ')
      pushWarning(entry.showSource ? `${summarySourcePrefix[entry.source]} (${body})` : body, 0)
    }
  }

  const pageLocationsByCode = new Map<string, string[]>()
  for (const entry of pageWarnings) {
    const loc = `${entry.side === 'old' ? 'Cũ' : 'Mới'} trang ${entry.page}${entry.failedAttempt ? ' · lần thử lỗi' : ''}`
    for (const code of new Set(entry.warnings)) {
      const list = pageLocationsByCode.get(code)
      if (list) {
        if (!list.includes(loc)) list.push(loc)
      } else {
        pageLocationsByCode.set(code, [loc])
      }
    }
  }
  for (const [code, locations] of pageLocationsByCode) {
    pushWarning(`${reasonLabel(code)} (${locations.join(', ')})`, scanWarningOrder(code))
  }

  if (scan) warningEntries.sort((a, b) => a.order - b.order)
  const warningMessages = warningEntries.map(({ text }) => text)

  const tableStatuses = result.alignments.flatMap((r) => (r.table_diffs ?? []).map((td) => td.table_status))
  const hasResourcePartial =
    result.routing_metadata?.processing_status === 'PARTIAL'
    || (result.routing_metadata?.limitations?.length ?? 0) > 0
    || tableStatuses.includes('INCOMPLETE_BUDGET')
  const hasRefusedTable = tableStatuses.includes('REFUSED_IRREGULAR')

  const statusHeadline = needsAttention ? 'Có nội dung cần xem lại' : 'Đối chiếu hoàn tất'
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
          {scan && scan.processing_status !== 'COMPLETE' && (
            <span className="summary-incomplete-pill">Nhận dạng OCR chưa hoàn tất</span>
          )}
          <WarningMenuTrigger
            triggerRef={triggerRef}
            count={warningMessages.length}
            open={warningsOpen}
            controlsId={warningMenuId}
            onToggle={() => setWarningsOpen((open) => !open)}
          />
        </div>

        <div className="summary-stats">
          {canFilter ? (
            <button
              type="button"
              className="summary-stat"
              aria-pressed={activeFilter === 'changed'}
              onClick={() => onFilterChange?.(activeFilter === 'changed' ? 'all' : 'changed')}
            >
              <span>Thay đổi</span>
              <strong>{counts.changed}</strong>
            </button>
          ) : (
            <div className="summary-stat">
              <span>Thay đổi</span>
              <strong>{counts.changed}</strong>
            </div>
          )}

          <div className="summary-stat">
            <span>{semanticIncomplete ? 'Tín hiệu chưa đánh giá' : 'Tín hiệu'}</span>
            <strong>{semanticIncomplete ? '—' : counts.semantic}</strong>
          </div>

          {canFilter ? (
            <button
              type="button"
              className="summary-stat"
              aria-pressed={activeFilter === 'review'}
              onClick={() => onFilterChange?.(activeFilter === 'review' ? 'all' : 'review')}
            >
              <span>Cần xem lại</span>{' '}
              <strong className={counts.review ? 'critical' : undefined}>{counts.review}</strong>
            </button>
          ) : (
            <div className="summary-stat">
              <span>Cần xem lại</span>{' '}
              <strong className={counts.review ? 'critical' : undefined}>{counts.review}</strong>
            </div>
          )}
        </div>
      </div>

      {result.scope_notice && <p className="summary-scope-notice">{result.scope_notice}</p>}
      {hasOcrResult(result) && (
        <p className="summary-scope-notice"><OcrBadge /> {OCR_RELIABILITY_WARNING}</p>
      )}
      {scan && <ul className="summary-scope-notice" aria-label="Phạm vi so sánh theo phiên bản">
        <ScanSideSummary label="Phiên bản cũ" scope={scan.old} />
        <ScanSideSummary label="Phiên bản mới" scope={scan.new} />
      </ul>}
      <WarningMenuPanel id={warningMenuId} open={warningsOpen} warnings={warningMessages} announce={!scan} />
    </section>
  )
})
