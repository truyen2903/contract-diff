import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ComparisonForm } from './components/ComparisonForm'
import { DiffPane } from './components/DiffPane'
import type { EvidenceImageContext } from './components/EvidenceDrawer'
import { FullDocumentView } from './components/FullDocumentView'
import { HomePage } from './components/HomePage'
import { InlineDiffView } from './components/InlineDiffView'
import { ResultSummary, type TreeFilterMode } from './components/ResultSummary'
import { SegmentedControl, type SegmentedOption } from './components/SegmentedControl'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView, UnresolvedTableRegions } from './components/TableDiffView'
import { TopBar } from './components/TopBar'
import { Alert, Button, EmptyState } from './components/ui'
import { rowHasVisibleChange } from './evidence'
import { unalignedDocumentNodes } from './fullDocument'
import type { DiffViewMode } from './inlineDiff'
import { smoothScrollBehavior } from './motion'
import { OCR_OVERLAY_REFUSAL } from './ocr'
import { useOcrWorkspace, type OcrWorkspaceView } from './ocrWorkspace'
import type { OverlayFiles } from './overlay'
import { downloadHtmlReport, nodeFor } from './report'
import { hasResultWarningsOrReview, shouldShowRowReview } from './semanticStage'
import type { StructuredResult } from './types'

export type View = 'home' | 'new' | 'results'
type MobileSide = 'old' | 'new' | 'both'

const OverlayView = lazy(() => import('./components/OverlayView'))

const DIFF_MODE_OPTIONS: readonly SegmentedOption<DiffViewMode>[] = [
  { value: 'side-by-side', label: 'Song song' },
  { value: 'inline', label: 'Gộp' },
  { value: 'full-document', label: 'Toàn văn' },
  { value: 'overlay', label: 'Overlay' },
]

const MOBILE_SIDE_OPTIONS: readonly SegmentedOption<MobileSide>[] = [
  { value: 'old', label: 'Phiên bản cũ' },
  { value: 'new', label: 'Phiên bản mới' },
  { value: 'both', label: 'Xếp chồng' },
]

export default function App({ initialView = 'new' }: { initialView?: View } = {}) {
  const ocr = useOcrWorkspace()
  const [ocrModeActive, setOcrModeActive] = useState(false)
  const [view, setView] = useState<View>(initialView)
  const [comparison, setComparison] = useState<{ result: StructuredResult; files: OverlayFiles | null; sessions?: Record<'old' | 'new', string | undefined> } | null>(null)
  const [diffMode, setDiffMode] = useState<DiffViewMode>('full-document')
  const result = comparison?.result

  const changedCount = useMemo(
    () => (result ? result.alignments.filter(rowHasVisibleChange).length : 0),
    [result],
  )

  function onComplete(next: StructuredResult, files: OverlayFiles | null) {
    const { old, new: newer } = ocr.state.documents
    const sessions = next.scan_ocr ? { old: old.session?.session_id, new: newer.session?.session_id } : undefined
    setComparison({ result: next, files, sessions })
    setDiffMode('full-document')
    setView('results')
    window.scrollTo({ top: 0, behavior: smoothScrollBehavior() })
  }

  const imageContext: EvidenceImageContext = {}
  if (result?.scan_ocr && comparison?.sessions) {
    for (const side of ['old', 'new'] as const) {
      const { capability, session, pageDetails, needsSync, unavailable } = ocr.state.documents[side]
      if (capability && session?.kind === 'SCAN' && session.session_id === comparison.sessions[side]
        && capability.sessionId === session.session_id && session.revision === result.scan_ocr[side].revision
        && !needsSync && !unavailable && !session.active) {
        imageContext[side] = { capability, pages: pageDetails, expiresAt: session.expires_at }
      }
    }
  }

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
        {view === 'new' && <NewComparison onComplete={onComplete} ocr={ocr}
          restoreOcrMode={ocrModeActive} onOcrModeChange={setOcrModeActive} />}
        {view === 'results' && comparison && (
          <Results
            result={comparison.result}
            files={comparison.files}
            imageContext={result?.scan_ocr ? imageContext : undefined}
            diffMode={diffMode}
            onDiffModeChange={setDiffMode}
            onNew={() => setView('new')}
            onReturnToOcr={() => {
              setOcrModeActive(true)
              setView('new')
              window.scrollTo({ top: 0, behavior: smoothScrollBehavior() })
            }}
          />
        )}
      </main>
    </div>
  )
}

function NewComparison({ onComplete, ocr, restoreOcrMode, onOcrModeChange }: {
  onComplete: (result: StructuredResult, files: OverlayFiles | null) => void
  ocr: OcrWorkspaceView
  restoreOcrMode: boolean
  onOcrModeChange: (active: boolean) => void
}) {
  return (
    <div className="page-wrap form-page">
      <div className="form-page-header">
        <h1>So sánh hợp đồng</h1>
      </div>
      <ComparisonForm onComplete={onComplete} ocr={ocr} restoreOcrMode={restoreOcrMode} onOcrModeChange={onOcrModeChange} />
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

function Results({
  result,
  files,
  imageContext,
  diffMode,
  onDiffModeChange,
  onNew,
  onReturnToOcr,
}: {
  result: StructuredResult
  files: OverlayFiles | null
  imageContext?: EvidenceImageContext
  diffMode: DiffViewMode
  onDiffModeChange: (mode: DiffViewMode) => void
  onNew: () => void
  onReturnToOcr: () => void
}) {
  const resultHeading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (result.scan_ocr) resultHeading.current?.focus()
  }, [result])
  const [selected, setSelected] = useState(() => firstChangedIndex(result))
  const [filterMode, setFilterMode] = useState<TreeFilterMode>('all')
  const [mobileSide, setMobileSide] = useState<MobileSide>(() =>
    initialMobileSide(result, firstChangedIndex(result)),
  )
  const [prevResult, setPrevResult] = useState(result)
  if (prevResult !== result) {
    const initialIdx = firstChangedIndex(result)
    setPrevResult(result)
    setSelected(initialIdx)
    setFilterMode('all')
    setMobileSide(initialMobileSide(result, initialIdx))
  }

  const [focusRequest, setFocusRequest] = useState<{ index: number; seq: number } | null>(null)
  const [scrollRequest, setScrollRequest] = useState<{ index: number; seq: number } | null>(null)
  const [modeFocusSeq, setModeFocusSeq] = useState(0)
  const diffSwitchRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (modeFocusSeq === 0 || diffMode !== 'side-by-side') return
    diffSwitchRef.current?.querySelector<HTMLButtonElement>('button.active, button')?.focus()
  }, [diffMode, modeFocusSeq])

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
    setScrollRequest((prev) => ({ index: targetIndex, seq: (prev?.seq ?? 0) + 1 }))
  }, [applyMobileSideForIndex])

  const selectFromDocument = useCallback((targetIndex: number) => {
    applyMobileSideForIndex(targetIndex)
    setSelected(targetIndex)
  }, [applyMobileSideForIndex])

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
  const unalignedIndices = useMemo(() => new Set(unaligned.map(({ index }) => index)), [unaligned])
  const visibleUnaligned = diffMode === 'full-document' ? unaligned : undefined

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
    (idx: number, mode: TreeFilterMode, viewMode: DiffViewMode): boolean => {
      if (mode === 'all') {
        if (viewMode === 'full-document') {
          return (idx >= 0 && idx < result.alignments.length) || unalignedIndices.has(idx)
        }
        return idx >= 0 && idx < result.alignments.length
      }
      if (mode === 'review') {
        if (idx >= 0 && idx < result.alignments.length) {
          return shouldShowRowReview(result.alignments[idx], result)
        }
        return viewMode === 'full-document' && unalignedIndices.has(idx)
      }
      return idx >= 0 && idx < result.alignments.length && rowHasVisibleChange(result.alignments[idx])
    },
    [result, unalignedIndices],
  )

  const canSelectDocumentClause = useCallback(
    (index: number) => selectionMatchesFilter(index, filterMode, 'full-document'),
    [filterMode, selectionMatchesFilter],
  )

  const effectiveSelected = useMemo(() => {
    if (diffMode === 'full-document') return selected
    if (selectionMatchesFilter(selected, filterMode, diffMode)) return selected
    const matchIdx = firstMatchingAlignmentIndex(filterMode)
    return matchIdx >= 0 ? matchIdx : 0
  }, [diffMode, filterMode, firstMatchingAlignmentIndex, selected, selectionMatchesFilter])

  const handleFilterModeChange = useCallback((nextFilter: TreeFilterMode) => {
    if (nextFilter === 'review' && diffMode !== 'full-document') {
      const firstRev = firstMatchingAlignmentIndex('review')
      if (firstRev >= 0) {
        setFilterMode('review')
        if (!selectionMatchesFilter(selected, 'review', diffMode)) {
          selectRow(firstRev)
        }
        return
      }
      if (unaligned.length > 0) {
        setFilterMode('review')
        onDiffModeChange('full-document')
        selectRow(unaligned[0].index)
        return
      }
    }

    setFilterMode(nextFilter)
    if (!selectionMatchesFilter(selected, nextFilter, diffMode)) {
      if (nextFilter === 'review') {
        const firstRev = firstMatchingAlignmentIndex('review')
        if (firstRev >= 0) {
          selectRow(firstRev)
        } else if (diffMode === 'full-document' && unaligned.length > 0) {
          selectRow(unaligned[0].index)
        }
      } else if (nextFilter === 'changed') {
        const firstChg = firstMatchingAlignmentIndex('changed')
        if (firstChg >= 0) {
          selectRow(firstChg)
        }
      } else if (diffMode !== 'full-document' && result.alignments.length > 0) {
        selectRow(0)
      }
    }
  }, [
    diffMode,
    firstMatchingAlignmentIndex,
    onDiffModeChange,
    result.alignments.length,
    selectRow,
    selected,
    selectionMatchesFilter,
    unaligned,
  ])

  const handleDiffModeChange = useCallback((nextMode: DiffViewMode) => {
    if (nextMode !== 'full-document') {
      if (!selectionMatchesFilter(selected, filterMode, nextMode)) {
        const matchIdx = firstMatchingAlignmentIndex(filterMode)
        if (matchIdx >= 0) {
          applyMobileSideForIndex(matchIdx)
          setSelected(matchIdx)
        } else {
          setFilterMode('all')
          const fallbackIdx = firstChangedIndex(result)
          if (result.alignments.length > 0) {
            applyMobileSideForIndex(fallbackIdx)
          }
          setSelected(fallbackIdx)
        }
      }
    } else if (!selectionMatchesFilter(selected, filterMode, 'full-document')) {
      if (filterMode === 'review') {
        const matchIdx = firstMatchingAlignmentIndex('review')
        if (matchIdx >= 0) {
          setSelected(matchIdx)
        } else if (unaligned.length > 0) {
          setSelected(unaligned[0].index)
        }
      } else if (filterMode === 'changed') {
        const matchIdx = firstMatchingAlignmentIndex('changed')
        if (matchIdx >= 0) {
          setSelected(matchIdx)
        }
      }
    }
    onDiffModeChange(nextMode)
  }, [
    applyMobileSideForIndex,
    filterMode,
    firstMatchingAlignmentIndex,
    onDiffModeChange,
    result,
    selected,
    selectionMatchesFilter,
    unaligned,
  ])

  function handleSwitchFromInlineFallback() {
    handleDiffModeChange('side-by-side')
    setModeFocusSeq((seq) => seq + 1)
  }

  const row = result.alignments[effectiveSelected] ?? result.alignments[0]
  const counts = useMemo(() => {
    const summary = summarize(result)
    return { ...summary, review: summary.review + unaligned.length }
  }, [result, unaligned])
  const hasAlerts = useMemo(() => hasResultWarningsOrReview(result), [result])
  const hasDocument = result.old_document.nodes.length > 0 || result.new_document.nodes.length > 0
  const showWorkspace = row || diffMode === 'overlay' || (diffMode === 'full-document' && hasDocument)

  if (!showWorkspace && !hasAlerts && !hasDocument) {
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
        <h1 ref={resultHeading} tabIndex={result.scan_ocr ? -1 : undefined}>Kết quả phân tích</h1>
        <div className="toolbar-actions">
          {result.scan_ocr && <Button type="button" variant="secondary" onClick={onReturnToOcr}>
            Quay lại không gian OCR
          </Button>}
          <SegmentedControl
            containerRef={diffSwitchRef}
            options={DIFF_MODE_OPTIONS}
            value={diffMode}
            onChange={handleDiffModeChange}
            ariaLabel="Chế độ hiển thị"
            className="diff-mode-switch"
          />
          <Button type="button" variant="secondary" onClick={() => downloadHtmlReport(result)}>
            <Download size={16} aria-hidden="true" /> Xuất báo cáo
          </Button>
        </div>
      </div>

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
            unaligned={visibleUnaligned}
            focusRequest={focusRequest}
            filterMode={filterMode}
            onFilterModeChange={handleFilterModeChange}
            followSelectionScroll={diffMode === 'full-document' || diffMode === 'overlay'}
          />
          <section className="workspace-card">
            {diffMode === 'overlay' ? (result.scan_ocr ? <Alert>{OCR_OVERLAY_REFUSAL}</Alert> : (
              <Suspense fallback={<p role="status" className="overlay-status">Đang mở Overlay…</p>}>
                <OverlayView result={result} files={files} selected={effectiveSelected}
                  onSelect={(index) => jumpToRow(index, false)} />
              </Suspense>
            )) : diffMode === 'full-document' ? (
              <FullDocumentView
                result={result}
                selected={effectiveSelected}
                scrollRequest={scrollRequest}
                canSelectClause={filterMode === 'all' ? undefined : canSelectDocumentClause}
                onSelectClause={selectFromDocument}
                onScrollActiveClause={selectFromDocument}
                onJumpToRow={jumpToRow}
              />
            ) : !row ? null : diffMode === 'inline' ? (
              <div key={`inline-${effectiveSelected}`} className="clause-stage">
                <InlineDiffView
                  result={result}
                  row={row}
                  onJumpToRow={jumpToRow}
                  onSwitchToSideBySide={handleSwitchFromInlineFallback}
                />
                <AnalysisPanel result={result} row={row} imageContext={imageContext} onJumpToRow={jumpToRow} hideMovedTextLinks />
              </div>
            ) : (
              <>
                {row.table_diffs?.length || result.scan_ocr ? (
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

                  <AnalysisPanel result={result} row={row} imageContext={imageContext} onJumpToRow={jumpToRow} />
                </div>
              </>
            )}
          </section>
        </div>
      ) : (
        <>
          {result.scan_ocr && <UnresolvedTableRegions scan={result.scan_ocr} />}
          <EmptyState title="Không có điều khoản để đối chiếu" action={<Button onClick={onNew}>So sánh tài liệu khác</Button>}>
            Không có mục cấu trúc để hiển thị trực tiếp. Mở cảnh báo ở trên hoặc xuất báo cáo HTML để xem chi tiết.
          </EmptyState>
        </>
      )}
    </div>
  )
}

function summarize(result: StructuredResult) {
  return result.alignments.reduce(
    (summary, row) => {
      if (rowHasVisibleChange(row)) summary.changed += 1
      summary.semantic += row.entity_deltas.length
      if (shouldShowRowReview(row, result)) summary.review += 1
      return summary
    },
    { changed: 0, semantic: 0, review: 0 },
  )
}
