import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { AnalysisPanel } from './components/AnalysisPanel'
import { ComparisonForm } from './components/ComparisonForm'
import { DiffPane } from './components/DiffPane'
import { FullDocumentView } from './components/FullDocumentView'
import { InlineDiffView } from './components/InlineDiffView'
import { ResultSummary, type TreeFilterMode } from './components/ResultSummary'
import { SegmentedControl, type SegmentedOption } from './components/SegmentedControl'
import { StructuralTree } from './components/StructuralTree'
import { TableDiffView } from './components/TableDiffView'
import { TopBar } from './components/TopBar'
import { Button, EmptyState } from './components/ui'
import { rowHasVisibleChange } from './evidence'
import { unalignedDocumentNodes } from './fullDocument'
import type { DiffViewMode } from './inlineDiff'
import { smoothScrollBehavior } from './motion'
import { downloadHtmlReport, nodeFor } from './report'
import { hasResultWarningsOrReview, shouldShowRowReview } from './semanticStage'
import type { StructuredResult } from './types'

type View = 'new' | 'results'
type MobileSide = 'old' | 'new' | 'both'

const DIFF_MODE_OPTIONS: readonly SegmentedOption<DiffViewMode>[] = [
  { value: 'side-by-side', label: 'Song song' },
  { value: 'inline', label: 'Gộp' },
  { value: 'full-document', label: 'Toàn văn' },
]

const MOBILE_SIDE_OPTIONS: readonly SegmentedOption<MobileSide>[] = [
  { value: 'old', label: 'Phiên bản cũ' },
  { value: 'new', label: 'Phiên bản mới' },
  { value: 'both', label: 'Xếp chồng' },
]

export default function App() {
  const [view, setView] = useState<View>('new')
  const [result, setResult] = useState<StructuredResult | null>(null)
  const [diffMode, setDiffMode] = useState<DiffViewMode>('full-document')

  const changedCount = useMemo(
    () => (result ? result.alignments.filter(rowHasVisibleChange).length : 0),
    [result],
  )

  function onComplete(next: StructuredResult) {
    setResult(next)
    setDiffMode('full-document')
    setView('results')
    window.scrollTo({ top: 0, behavior: smoothScrollBehavior() })
  }

  return (
    <div className="app-shell">
      <TopBar
        view={view}
        hasResult={Boolean(result)}
        changedCount={changedCount}
        onNew={() => setView('new')}
        onResults={() => result && setView('results')}
      />
      <main className="main-content">
        {view === 'new' && <NewComparison onComplete={onComplete} />}
        {view === 'results' && result && (
          <Results
            result={result}
            diffMode={diffMode}
            onDiffModeChange={setDiffMode}
            onNew={() => setView('new')}
          />
        )}
      </main>
    </div>
  )
}

function NewComparison({ onComplete }: { onComplete: (result: StructuredResult) => void }) {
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

function Results({
  result,
  diffMode,
  onDiffModeChange,
  onNew,
}: {
  result: StructuredResult
  diffMode: DiffViewMode
  onDiffModeChange: (mode: DiffViewMode) => void
  onNew: () => void
}) {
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

  const jumpToRow = useCallback((targetIndex: number) => {
    const target = result.alignments[targetIndex]
    if (!target) return
    setFilterMode((current) => {
      if ((current === 'changed' && !rowHasVisibleChange(target))
        || (current === 'review' && !shouldShowRowReview(target, result))) return 'all'
      return current
    })
    selectRow(targetIndex)
    setFocusRequest((prev) => ({ index: targetIndex, seq: (prev?.seq ?? 0) + 1 }))
  }, [result, selectRow])

  function handleSwitchFromInlineFallback() {
    onDiffModeChange('side-by-side')
    setModeFocusSeq((seq) => seq + 1)
  }

  const row = result.alignments[selected] ?? result.alignments[0]
  const unaligned = useMemo(() => unalignedDocumentNodes(result), [result])
  const visibleUnaligned = diffMode === 'full-document' ? unaligned : undefined
  const counts = useMemo(() => {
    const summary = summarize(result)
    return { ...summary, review: summary.review + (visibleUnaligned?.length ?? 0) }
  }, [result, visibleUnaligned])
  const hasAlerts = useMemo(() => hasResultWarningsOrReview(result), [result])
  const hasDocument = result.old_document.nodes.length > 0 || result.new_document.nodes.length > 0
  const showWorkspace = row || (diffMode === 'full-document' && hasDocument)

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
        <h1>Kết quả phân tích</h1>
        <div className="toolbar-actions">
          <SegmentedControl
            containerRef={diffSwitchRef}
            options={DIFF_MODE_OPTIONS}
            value={diffMode}
            onChange={onDiffModeChange}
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
        hasUnaligned={Boolean(visibleUnaligned?.length)}
        activeFilter={filterMode}
        onFilterChange={setFilterMode}
      />

      {showWorkspace ? (
        <div className="review-grid">
          <StructuralTree
            result={result}
            selected={selected}
            onSelect={selectRow}
            unaligned={visibleUnaligned}
            focusRequest={focusRequest}
            filterMode={filterMode}
            onFilterModeChange={setFilterMode}
            followSelectionScroll={diffMode === 'full-document'}
          />
          <section className="workspace-card">
            {diffMode === 'full-document' ? (
              <FullDocumentView
                result={result}
                selected={selected}
                scrollRequest={scrollRequest}
                onSelectClause={selectFromDocument}
                onScrollActiveClause={selectFromDocument}
                onJumpToRow={jumpToRow}
              />
            ) : !row ? null : diffMode === 'inline' ? (
              <div key={`inline-${selected}`} className="clause-stage">
                <InlineDiffView
                  result={result}
                  row={row}
                  onJumpToRow={jumpToRow}
                  onSwitchToSideBySide={handleSwitchFromInlineFallback}
                />
                <AnalysisPanel result={result} row={row} onJumpToRow={jumpToRow} hideMovedTextLinks />
              </div>
            ) : (
              <>
                {row.table_diffs?.length ? (
                  <TableDiffView
                    key={`tbl-${selected}`}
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

                <div key={`sbs-${selected}`} className="clause-stage">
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
