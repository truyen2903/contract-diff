import { lazy, Suspense, useCallback, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Download, FileScan, LoaderCircle, ShieldAlert } from 'lucide-react'
import { comparePdf, formatApiError, type UserFacingError } from './api'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ComparisonForm } from './components/ComparisonForm'
import { DiffPane } from './components/DiffPane'
import { HomePage } from './components/HomePage'
import { ResultSummary, type TreeFilterMode } from './components/ResultSummary'
import { SegmentedControl, type SegmentedOption } from './components/SegmentedControl'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { TopBar } from './components/TopBar'
import { Alert, Button, EmptyState } from './components/ui'
import { rowHasVisibleChange } from './evidence'
import { unalignedDocumentNodes, type UnalignedDocumentNode } from './fullDocument'
import { smoothScrollBehavior } from './motion'
import { countCorrections, mergeCorrections, reconcileCorrections, summarizeOcrResult, ocrVerifyChangeCount } from './ocr'
import type { OverlayFiles } from './overlay'
import { downloadHtmlReport, nodeFor } from './report'
import { hasResultWarningsOrReview, nodeTypeLabel, reasonLabel, shouldShowRowReview } from './semanticStage'
import type { OcrCorrections, StructuredResult } from './types'
import './components/OcrUi.css'

export type View = 'home' | 'new' | 'results'
export type ResultDiffMode = 'layout' | 'side-by-side'
type MobileSide = 'old' | 'new' | 'both'

const LayoutView = lazy(() => import('./components/LayoutView'))

const EMPTY_CORRECTIONS: OcrCorrections = { old: {}, new: {} }

const MOBILE_SIDE_OPTIONS: readonly SegmentedOption<MobileSide>[] = [
  { value: 'old', label: 'Phiên bản cũ' },
  { value: 'new', label: 'Phiên bản mới' },
  { value: 'both', label: 'Xếp chồng' },
]

function isPdfResult(result: StructuredResult, files: OverlayFiles | null): boolean {
  return Boolean(
    files
    && result.old_document.source_type === 'PDF_DIGITAL'
    && result.new_document.source_type === 'PDF_DIGITAL',
  )
}

export default function App({ initialView = 'new' }: { initialView?: View } = {}) {
  const [view, setView] = useState<View>(initialView)
  const [comparison, setComparison] = useState<{
    id: number
    result: StructuredResult
    files: OverlayFiles | null
  } | null>(null)
  const [diffMode, setDiffMode] = useState<ResultDiffMode>('side-by-side')
  const [ocrCorrections, setOcrCorrections] = useState<OcrCorrections>(EMPTY_CORRECTIONS)
  const pendingEdits = useState<OcrCorrections>(EMPTY_CORRECTIONS)
  const [, setPending] = pendingEdits
  const [recomparing, setRecomparing] = useState(false)
  const [recompareError, setRecompareError] = useState<UserFacingError | null>(null)
  const comparisonIdRef = useRef(0)
  const result = comparison?.result

  const changedCount = useMemo(
    () => (result ? result.alignments.filter(rowHasVisibleChange).length : 0),
    [result],
  )

  function onComplete(next: StructuredResult, files: OverlayFiles | null) {
    comparisonIdRef.current += 1
    setComparison({ id: comparisonIdRef.current, result: next, files })
    setOcrCorrections(EMPTY_CORRECTIONS)
    setPending(EMPTY_CORRECTIONS)
    setRecomparing(false)
    setRecompareError(null)
    setDiffMode(isPdfResult(next, files) ? 'layout' : 'side-by-side')
    setView('results')
    window.scrollTo({ top: 0, behavior: smoothScrollBehavior() })
  }

  const handleRecompare = useCallback(async (pending: OcrCorrections): Promise<boolean> => {
    if (!comparison?.files || recomparing) return false
    const merged = mergeCorrections(ocrCorrections, pending)
    setRecomparing(true)
    setRecompareError(null)
    try {
      const next = await comparePdf(comparison.files.old, comparison.files.new, undefined, merged)
      if (comparisonIdRef.current !== comparison.id) return false
      const acknowledged = reconcileCorrections(merged, next)
      setOcrCorrections(acknowledged.applied)
      setPending(acknowledged.pending)
      const remaining = countCorrections(acknowledged.pending)
      if (remaining > 0) {
        setRecompareError({ message: 'Kết quả chưa áp dụng hết các dòng OCR đã sửa. Các dòng này vẫn được giữ để thử lại.' })
      }
      setComparison((current) => (current ? { ...current, result: next } : current))
      return remaining === 0
    } catch (caught) {
      if (comparisonIdRef.current !== comparison.id) return false
      setRecompareError(formatApiError(caught, {
        old: comparison.files.old.name,
        new: comparison.files.new.name,
      }))
      return false
    } finally {
      if (comparisonIdRef.current === comparison.id) setRecomparing(false)
    }
  }, [comparison, ocrCorrections, recomparing, setPending])

  return (
    <div className="app-shell">
      <TopBar
        view={view}
        hasResult={Boolean(result)}
        changedCount={changedCount}
        onHome={() => setView('home')}
        onNew={() => setView('new')}
        onResults={() => result && setView('results')}
      />
      <main className="main-content">
        {view === 'home' && <HomePage onStart={() => { setView('new'); window.scrollTo({ top: 0, behavior: smoothScrollBehavior() }) }} />}
        {view === 'new' && <NewComparison onComplete={onComplete} />}
        {view === 'results' && comparison && (
          <Results
            comparisonId={comparison.id}
            result={comparison.result}
            files={comparison.files}
            diffMode={diffMode}
            onDiffModeChange={setDiffMode}
            pendingEdits={pendingEdits}
            onRecompare={handleRecompare}
            recomparing={recomparing}
            recompareError={recompareError}
            onNew={() => setView('new')}
          />
        )}
      </main>
    </div>
  )
}

function NewComparison({ onComplete }: {
  onComplete: (result: StructuredResult, files: OverlayFiles | null) => void
}) {
  return (
    <div className="page-wrap form-page">
      <div className="form-page-header">
        <h1>So sánh hợp đồng</h1>
      </div>
      <ComparisonForm onComplete={onComplete} />
    </div>
  )
}

function firstChangedIndex(result: StructuredResult): number {
  const index = result.alignments.findIndex(rowHasVisibleChange)
  return index >= 0 ? index : 0
}

function initialMobileSide(result: StructuredResult, index: number): MobileSide {
  const target = result.alignments[index]
  if (target && target.old_node_id === null && target.new_node_id !== null) return 'new'
  if (target && target.new_node_id === null && target.old_node_id !== null) return 'old'
  return 'old'
}

function preserveSelectionAcrossRecompare(
  prevResult: StructuredResult,
  nextResult: StructuredResult,
  prevSelected: number,
): number {
  const prevRow = prevSelected >= 0 ? prevResult.alignments[prevSelected] : undefined
  if (prevRow) {
    const exactMatch = nextResult.alignments.findIndex(
      (r) => r.old_node_id === prevRow.old_node_id && r.new_node_id === prevRow.new_node_id,
    )
    if (exactMatch >= 0) return exactMatch
    if (prevRow.new_node_id) {
      const newMatch = nextResult.alignments.findIndex((r) => r.new_node_id === prevRow.new_node_id)
      if (newMatch >= 0) return newMatch
    }
    if (prevRow.old_node_id) {
      const oldMatch = nextResult.alignments.findIndex((r) => r.old_node_id === prevRow.old_node_id)
      if (oldMatch >= 0) return oldMatch
    }
    if (prevSelected < nextResult.alignments.length) return prevSelected
  }
  return firstChangedIndex(nextResult)
}

function Results({
  comparisonId,
  result,
  files,
  diffMode,
  onDiffModeChange,
  pendingEdits,
  onRecompare,
  recomparing,
  recompareError,
  onNew,
}: {
  comparisonId: number
  result: StructuredResult
  files: OverlayFiles | null
  diffMode: ResultDiffMode
  onDiffModeChange: (mode: ResultDiffMode) => void
  pendingEdits: [OcrCorrections, React.Dispatch<React.SetStateAction<OcrCorrections>>]
  onRecompare: (pending: OcrCorrections) => Promise<boolean>
  recomparing: boolean
  recompareError: UserFacingError | null
  onNew: () => void
}) {
  const [selected, setSelected] = useState(() => firstChangedIndex(result))
  const [selectionSeq, setSelectionSeq] = useState(0)
  const [filterMode, setFilterMode] = useState<TreeFilterMode>('all')
  const [mobileSide, setMobileSide] = useState<MobileSide>(() =>
    initialMobileSide(result, firstChangedIndex(result)),
  )
  const [prevComparisonId, setPrevComparisonId] = useState(comparisonId)
  const [prevResult, setPrevResult] = useState(result)
  if (prevComparisonId !== comparisonId) {
    const initialIdx = firstChangedIndex(result)
    setPrevComparisonId(comparisonId)
    setPrevResult(result)
    setSelected(initialIdx)
    setFilterMode('all')
    setMobileSide(initialMobileSide(result, initialIdx))
  } else if (prevResult !== result) {
    const nextIdx = preserveSelectionAcrossRecompare(prevResult, result, selected)
    setPrevResult(result)
    setSelected(nextIdx)
    setMobileSide(initialMobileSide(result, nextIdx))
  }

  const [focusRequest, setFocusRequest] = useState<{ index: number; seq: number } | null>(null)
  const diffSwitchRef = useRef<HTMLDivElement>(null)

  const canUseLayout = isPdfResult(result, files)
  const activeDiffMode: ResultDiffMode = canUseLayout ? diffMode : 'side-by-side'

  const diffModeOptions = useMemo<readonly SegmentedOption<ResultDiffMode>[]>(() => [
    {
      value: 'layout',
      label: 'Bản gốc',
      disabled: !canUseLayout,
      title: canUseLayout ? 'Xem trên trang PDF gốc' : 'Bản gốc chỉ khả dụng khi so sánh hai tệp PDF',
    },
    {
      value: 'side-by-side',
      label: 'Song song',
      title: 'Đối chiếu văn bản hai cột',
    },
  ], [canUseLayout])

  const applyMobileSideForIndex = useCallback((targetIndex: number) => {
    const side = initialMobileSide(result, targetIndex)
    const target = result.alignments[targetIndex]
    if (target && ((target.old_node_id === null) !== (target.new_node_id === null))) {
      setMobileSide((current) => current === 'both' ? current : side)
    }
  }, [result])

  const selectRow = useCallback((targetIndex: number) => {
    applyMobileSideForIndex(targetIndex)
    setSelected(targetIndex)
    setSelectionSeq((seq) => seq + 1)
  }, [applyMobileSideForIndex])

  const selectFromLayout = useCallback((targetIndex: number) => {
    const target = result.alignments[targetIndex]
    if (!target) return
    setFilterMode((current) => {
      if ((current === 'changed' && !rowHasVisibleChange(target))
        || (current === 'review' && !shouldShowRowReview(target, result))) return 'all'
      return current
    })
    applyMobileSideForIndex(targetIndex)
    setSelected(targetIndex)
  }, [applyMobileSideForIndex, result])

  const jumpToRow = useCallback((targetIndex: number, focus = true) => {
    const target = result.alignments[targetIndex]
    if (!target) return
    setFilterMode((current) => {
      if ((current === 'changed' && !rowHasVisibleChange(target))
        || (current === 'review' && !shouldShowRowReview(target, result))) return 'all'
      return current
    })
    selectRow(targetIndex)
    if (focus) setFocusRequest((prev) => ({ index: targetIndex, seq: (prev?.seq ?? 0) + 1 }))
  }, [result, selectRow])

  const unaligned = useMemo(() => unalignedDocumentNodes(result), [result])
  const unalignedByIndex = useMemo(() => new Map(unaligned.map((item) => [item.index, item])), [unaligned])

  const firstMatchingAlignmentIndex = useCallback((mode: TreeFilterMode): number => {
    if (result.alignments.length === 0) return -1
    if (mode === 'review') {
      return result.alignments.findIndex((r) => shouldShowRowReview(r, result))
    }
    if (mode === 'changed') {
      return result.alignments.findIndex((r) => rowHasVisibleChange(r))
    }
    return 0
  }, [result])

  const selectionMatchesFilter = useCallback(
    (idx: number, mode: TreeFilterMode): boolean => {
      if (mode === 'all') {
        return (idx >= 0 && idx < result.alignments.length) || unalignedByIndex.has(idx)
      }
      if (mode === 'review') {
        if (idx >= 0 && idx < result.alignments.length) {
          return shouldShowRowReview(result.alignments[idx], result)
        }
        return unalignedByIndex.has(idx)
      }
      return idx >= 0 && idx < result.alignments.length && rowHasVisibleChange(result.alignments[idx])
    },
    [result, unalignedByIndex],
  )

  const effectiveSelected = useMemo(() => {
    if (selectionMatchesFilter(selected, filterMode)) return selected
    const matchIdx = firstMatchingAlignmentIndex(filterMode)
    if (matchIdx >= 0) return matchIdx
    if (filterMode === 'review' && unaligned.length > 0) return unaligned[0].index
    if (filterMode === 'all' && unaligned.length > 0 && result.alignments.length === 0) return unaligned[0].index
    return 0
  }, [filterMode, firstMatchingAlignmentIndex, result.alignments.length, selected, selectionMatchesFilter, unaligned])

  const handleFilterModeChange = useCallback((nextFilter: TreeFilterMode) => {
    setFilterMode(nextFilter)
    if (!selectionMatchesFilter(selected, nextFilter)) {
      if (nextFilter === 'review') {
        const firstRev = firstMatchingAlignmentIndex('review')
        if (firstRev >= 0) {
          selectRow(firstRev)
        } else if (unaligned.length > 0) {
          selectRow(unaligned[0].index)
        }
      } else if (nextFilter === 'changed') {
        const firstChg = firstMatchingAlignmentIndex('changed')
        if (firstChg >= 0) {
          selectRow(firstChg)
        }
      } else if (result.alignments.length > 0) {
        selectRow(0)
      } else if (unaligned.length > 0) {
        selectRow(unaligned[0].index)
      }
    }
  }, [
    firstMatchingAlignmentIndex,
    result.alignments.length,
    selectRow,
    selected,
    selectionMatchesFilter,
    unaligned,
  ])

  const handleDiffModeChange = useCallback((nextMode: ResultDiffMode) => {
    if (nextMode === 'layout' && !canUseLayout) return
    onDiffModeChange(nextMode)
  }, [canUseLayout, onDiffModeChange])

  const selectedUnaligned = unalignedByIndex.get(effectiveSelected) ?? null
  const row = effectiveSelected >= 0 ? (result.alignments[effectiveSelected] ?? result.alignments[0]) : undefined
  const counts = useMemo(() => {
    const summary = summarize(result)
    return { ...summary, review: summary.review + unaligned.length }
  }, [result, unaligned])
  const pendingCount = countCorrections(pendingEdits[0])
  const ocrSummary = useMemo(() => summarizeOcrResult(result), [result])
  const hasAlerts = useMemo(() => hasResultWarningsOrReview(result), [result])
  const hasDocument = result.old_document.nodes.length > 0 || result.new_document.nodes.length > 0
  const showWorkspace = Boolean(row || selectedUnaligned || activeDiffMode === 'layout')

  if (!showWorkspace && !hasAlerts && !hasDocument && !pendingCount) {
    return (
      <div className="page-wrap">
        <EmptyState title="Chưa có kết quả" action={<Button onClick={onNew}>So sánh tài liệu</Button>}>
          Không có điều khoản để hiển thị.
        </EmptyState>
      </div>
    )
  }

  return (
    <div className="results-page">
      <div className="results-toolbar">
        <h1>Kết quả phân tích</h1>
        <div className="toolbar-actions">
          <div className="diff-mode-group">
            <SegmentedControl
              containerRef={diffSwitchRef}
              options={diffModeOptions}
              value={activeDiffMode}
              onChange={handleDiffModeChange}
              ariaLabel="Chế độ hiển thị"
              className="diff-mode-switch"
            />
            {!canUseLayout && (
              <span className="diff-mode-hint">Bản gốc: chỉ cho PDF</span>
            )}
          </div>
          <Button type="button" variant="secondary" onClick={() => downloadHtmlReport(result)}>
            <Download size={16} aria-hidden="true" /> Xuất báo cáo
          </Button>
        </div>
      </div>

      {recomparing && (
        <div className="recompare-banner" role="status" aria-live="polite">
          <LoaderCircle size={16} className="spin" aria-hidden="true" />
          <span>Đang cập nhật so sánh với các nội dung OCR đã sửa…</span>
        </div>
      )}

      {recompareError && pendingCount > 0 && (
        <Alert tone="danger">
          {recompareError.message}{' '}
          <Button type="button" variant="secondary" disabled={recomparing} onClick={() => void onRecompare(pendingEdits[0])}>
            Thử lại cập nhật OCR ({pendingCount} dòng)
          </Button>
        </Alert>
      )}

      <ResultSummary
        result={result}
        counts={counts}
        hasUnaligned={unaligned.length > 0}
        activeFilter={filterMode}
        onFilterChange={handleFilterModeChange}
      />

      {showWorkspace ? (
        <div className="review-grid">
          <StructuralTree
            result={result}
            selected={effectiveSelected}
            onSelect={selectRow}
            unaligned={unaligned}
            focusRequest={focusRequest}
            filterMode={filterMode}
            onFilterModeChange={handleFilterModeChange}
            followSelectionScroll={activeDiffMode === 'layout'}
            disableKeyboardNav={activeDiffMode === 'layout'}
          />
          <section className="workspace-card">
            {activeDiffMode === 'layout' ? (
              <Suspense fallback={<p role="status">Đang mở Bản gốc…</p>}>
                <LayoutView
                  result={result}
                  files={files}
                  selected={effectiveSelected}
                  selectionSeq={selectionSeq}
                  onSelect={selectFromLayout}
                  onSwitchToSideBySide={() => handleDiffModeChange('side-by-side')}
                  pendingEdits={pendingEdits}
                  onRecompare={onRecompare}
                  recomparing={recomparing}
                />
              </Suspense>
            ) : (
              <>
                {ocrSummary.hasOcr && (
                  <div className={`ocr-sbs-banner${ocrSummary.failedPages.length ? ' is-failed' : !ocrSummary.attentionItems.length && !pendingCount ? ' is-quiet' : ''}`} role="region" aria-label="Tóm tắt OCR">
                    <div className="ocr-sbs-banner-body">
                      <span className="ocr-sbs-banner-icon" aria-hidden="true">
                        {ocrSummary.attentionItems.length > 0
                          ? <AlertTriangle size={16} />
                          : <FileScan size={16} />}
                      </span>
                      <div className="ocr-sbs-banner-text">
                        <strong>Tài liệu có trang nhận dạng OCR ({ocrSummary.totalOcrPages} trang)</strong>
                        <span>
                          {ocrSummary.failedPages.length > 0 && `${ocrSummary.failedPages.length} trang chưa xử lý được`}
                          {ocrSummary.failedPages.length > 0 && ocrSummary.totalReviewLines > 0 && ' · '}
                          {ocrSummary.totalReviewLines > 0 && `${ocrSummary.totalReviewLines} dòng cần đối chiếu`}
                          {ocrSummary.attentionItems.length === 0 && 'Chưa phát hiện dòng OCR cần đối chiếu.'}
                        </span>
                        {ocrSummary.reviewPages.some((page) => page.reviewCount === 0) && <span>Có trang OCR độ tin cậy thấp.</span>}
                        {row && ocrVerifyChangeCount(result, effectiveSelected) > 0 && (
                          <span className="ocr-check-key">Viền tím đánh dấu thay đổi cần đối chiếu với bản gốc.</span>
                        )}
                        {pendingCount > 0 && <strong>{pendingCount} dòng đã lưu sửa. Mở Bản gốc để cập nhật kết quả.</strong>}
                      </div>
                    </div>
                    {canUseLayout && (
                      <Button
                        type="button"
                        variant="secondary"
                        className="ocr-sbs-open-btn"
                        onClick={() => handleDiffModeChange('layout')}
                      >
                        Mở trong Bản gốc
                      </Button>
                    )}
                  </div>
                )}

                {selectedUnaligned ? (
                  <UnalignedSideBySide item={selectedUnaligned} mobileSide={mobileSide} onMobileSideChange={setMobileSide} />
                ) : row ? (
                  <>
                    {row.table_diffs?.length ? (
                      <TableDiffView
                        key={`tbl-${effectiveSelected}`}
                        tables={row.table_diffs}
                        oldNode={nodeFor(row, 'old', result)}
                        newNode={nodeFor(row, 'new', result)}
                        row={row}
                        result={result}
                        onJumpToRow={jumpToRow}
                      />
                    ) : null}

                    <SegmentedControl
                      options={MOBILE_SIDE_OPTIONS}
                      value={mobileSide}
                      onChange={setMobileSide}
                      ariaLabel="Chọn phiên bản hiển thị"
                      className="mobile-side-tabs"
                    />

                    <div key={`sbs-${effectiveSelected}`} className="clause-stage">
                      <div className="comparison-panes">
                        <DiffPane
                          result={result}
                          row={row}
                          side="old"
                          mobileActive={mobileSide === 'old' || mobileSide === 'both'}
                          onJumpToRow={jumpToRow}
                        />
                        <div className="pane-divider" aria-hidden="true" />
                        <DiffPane
                          result={result}
                          row={row}
                          side="new"
                          mobileActive={mobileSide === 'new' || mobileSide === 'both'}
                          onJumpToRow={jumpToRow}
                        />
                      </div>

                      <AnalysisPanel result={result} row={row} onJumpToRow={jumpToRow} />
                    </div>
                  </>
                ) : null}
              </>
            )}
          </section>
        </div>
      ) : (
        <EmptyState title="Không có điều khoản để đối chiếu" action={<Button onClick={onNew}>So sánh tài liệu khác</Button>}>
          Không có mục cấu trúc để hiển thị trực tiếp. Mở cảnh báo ở trên hoặc xuất báo cáo HTML để xem chi tiết.
        </EmptyState>
      )}
    </div>
  )
}

function UnalignedSideBySide({
  item,
  mobileSide,
  onMobileSideChange,
}: {
  item: UnalignedDocumentNode
  mobileSide: MobileSide
  onMobileSideChange: (next: MobileSide) => void
}) {
  const { node, side } = item
  const pages = [...new Set(node.source_segments.map((seg) => seg.page))]
  const pageText = pages.length ? `Trang ${pages.join(', ')}` : 'Không có trang'
  const heading = node.title || node.number_label || node.section_context || nodeTypeLabel(node.node_type)
  const warnings = node.warnings.length > 0
    ? node.warnings.map(reasonLabel)
    : ['Chưa có đối chiếu cho mục này. Cần kiểm tra thủ công.']

  return (
    <>
      <SegmentedControl
        options={MOBILE_SIDE_OPTIONS}
        value={mobileSide}
        onChange={onMobileSideChange}
        ariaLabel="Chọn phiên bản hiển thị"
        className="mobile-side-tabs"
      />
      <div className="clause-stage">
        <div className="comparison-panes">
          <article className={`diff-pane old ${mobileSide === 'old' || mobileSide === 'both' ? '' : 'mobile-inactive'}`.trim()}>
            <header>
              <div className="pane-heading-group">
                <span className="pane-side-label">Bản cũ</span>
                <h2>{side === 'old' ? heading : 'Chưa có đối chiếu'}</h2>
              </div>
              <span className="source-pages">{side === 'old' ? pageText : '—'}</span>
            </header>
            {side === 'old' ? (
              <div className="document-text"><p>{node.own_text}</p></div>
            ) : (
              <div className="missing-node">Mục này chưa có bản ghi đối chiếu ở phiên bản cũ.</div>
            )}
          </article>
          <div className="pane-divider" aria-hidden="true" />
          <article className={`diff-pane new ${mobileSide === 'new' || mobileSide === 'both' ? '' : 'mobile-inactive'}`.trim()}>
            <header>
              <div className="pane-heading-group">
                <span className="pane-side-label">Bản mới</span>
                <h2>{side === 'new' ? heading : 'Chưa có đối chiếu'}</h2>
              </div>
              <span className="source-pages">{side === 'new' ? pageText : '—'}</span>
            </header>
            {side === 'new' ? (
              <div className="document-text"><p>{node.own_text}</p></div>
            ) : (
              <div className="missing-node">Mục này chưa có bản ghi đối chiếu ở phiên bản mới.</div>
            )}
          </article>
        </div>
        <section className="analysis-card" aria-label="Phân tích điều khoản chưa đối chiếu">
          <div className="review-callout">
            <ShieldAlert size={17} aria-hidden="true" />
            <ul className="review-reasons-list">
              {warnings.map((msg) => <li key={msg}>{msg}</li>)}
            </ul>
          </div>
        </section>
      </div>
    </>
  )
}

function summarize(result: StructuredResult) {
  const summary = result.alignments.reduce(
    (acc, row) => {
      if (row.category === 'UNCOMPARED') acc.uncompared += 1
      else if (rowHasVisibleChange(row)) acc.changed += 1
      if (shouldShowRowReview(row, result)) acc.review += 1
      return acc
    },
    { changed: 0, review: 0, uncompared: 0, ocrVerify: 0 },
  )
  // Same unit as the other header counts: clauses (rows), not individual word changes.
  summary.ocrVerify = result.alignments.filter((_, index) => ocrVerifyChangeCount(result, index) > 0).length
  return summary
}
