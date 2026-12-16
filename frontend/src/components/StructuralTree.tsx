import { AlertTriangle, ChevronDown, ChevronRight, ChevronUp, ListFilter } from 'lucide-react'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { rowHasVisibleChange } from '../evidence'
import { UNALIGNED_CLAUSE_LABEL, type UnalignedDocumentNode } from '../fullDocument'
import { smoothScrollBehavior } from '../motion'
import { ocrVerifyBadgeText, ocrVerifyChangeCount } from '../ocr'
import { categoryLabel, categorySymbol, nodeTypeLabel, rowCategoryLabel, shouldShowRowReview, treeNodeLabels, UNCOMPARED_LABEL } from '../semanticStage'
import type { AlignmentRow, CompactNode, StructuredResult } from '../types'
import { ChangeMinimap } from './ChangeMinimap'
import type { TreeFilterMode } from './ResultSummary'
import { SegmentedControl, type SegmentedOption } from './SegmentedControl'
import { Button, Card } from './ui'

interface StructuralTreeProps {
  result: StructuredResult
  selected: number
  onSelect: (index: number) => void
  unaligned?: UnalignedDocumentNode[]
  focusRequest?: { index: number; seq: number } | null
  filterMode?: TreeFilterMode
  onFilterModeChange?: (mode: TreeFilterMode) => void
  followSelectionScroll?: boolean
  disableKeyboardNav?: boolean
}

/** A real change; UNCOMPARED rows are "not compared", not changes (same rule as the result header). */
function isCountedChange(row: AlignmentRow): boolean {
  return row.category !== 'UNCOMPARED' && rowHasVisibleChange(row)
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  const tag = target.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  return Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))
}

export function StructuralTree({
  result,
  selected,
  onSelect,
  unaligned,
  focusRequest,
  filterMode,
  onFilterModeChange,
  followSelectionScroll = false,
  disableKeyboardNav = false,
}: StructuralTreeProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [internalFilter, setInternalFilter] = useState<TreeFilterMode>('all')
  const [mobileOpen, setMobileOpen] = useState(false)
  const activeFilter = filterMode ?? internalFilter
  const setFilter = useCallback((next: TreeFilterMode) => {
    setInternalFilter(next)
    onFilterModeChange?.(next)
  }, [onFilterModeChange])

  const rowRefs = useRef<Map<number, HTMLButtonElement>>(new Map())
  const treeListRef = useRef<HTMLDivElement>(null)
  const mobileToggleRef = useRef<HTMLButtonElement>(null)
  const pendingFocusIndex = useRef<number | null>(null)
  const pendingScrollIndex = useRef<number | null>(null)
  const initialScrolledResult = useRef<StructuredResult | null>(null)
  const rows = result.alignments

  const { oldNodesById, newNodesById, parentArticleByIndex } = useMemo(() => {
    const oldNodes = new Map<string, CompactNode>()
    const oldParentById = new Map<string, string | null>()
    for (const node of result.old_document.nodes) {
      oldNodes.set(node.node_id, node)
      oldParentById.set(node.node_id, node.parent_id)
    }
    const newNodes = new Map<string, CompactNode>()
    const newParentById = new Map<string, string | null>()
    for (const node of result.new_document.nodes) {
      newNodes.set(node.node_id, node)
      newParentById.set(node.node_id, node.parent_id)
    }
    const articleKeyByOldId = new Map<string, string>()
    const articleKeyByNewId = new Map<string, string>()
    for (const row of rows) {
      if (row.node_type === 'ARTICLE') {
        const key = `${row.old_node_id ?? ''}:${row.new_node_id ?? ''}`
        if (row.old_node_id) articleKeyByOldId.set(row.old_node_id, key)
        if (row.new_node_id) articleKeyByNewId.set(row.new_node_id, key)
      }
    }

    let fallbackArticleKey: string | null = null
    const parents: (string | null)[] = []
    for (let index = 0; index < rows.length; index += 1) {
      const row = rows[index]
      const key = `${row.old_node_id ?? ''}:${row.new_node_id ?? ''}`
      if (row.node_type === 'ARTICLE') {
        fallbackArticleKey = key
        parents.push(null)
        continue
      }
      let parentArticleKey: string | null = null
      if (row.node_type === 'CLAUSE') {
        const oldPid = row.old_node_id ? oldParentById.get(row.old_node_id) ?? null : null
        const newPid = row.new_node_id ? newParentById.get(row.new_node_id) ?? null : null
        if (oldPid && articleKeyByOldId.has(oldPid)) {
          parentArticleKey = articleKeyByOldId.get(oldPid) ?? null
        } else if (newPid && articleKeyByNewId.has(newPid)) {
          parentArticleKey = articleKeyByNewId.get(newPid) ?? null
        } else if (oldPid === null && newPid === null) {
          parentArticleKey = fallbackArticleKey
        }
      }
      parents.push(parentArticleKey)
    }
    return { oldNodesById: oldNodes, newNodesById: newNodes, parentArticleByIndex: parents }
  }, [result, rows])

  const changedIndices = useMemo(() => {
    const indices: number[] = []
    for (let index = 0; index < rows.length; index += 1) {
      if (isCountedChange(rows[index])) indices.push(index)
    }
    return indices
  }, [rows])

  const reviewCount = useMemo(
    () => rows.filter((row) => shouldShowRowReview(row, result)).length + (unaligned?.length ?? 0),
    [result, rows, unaligned],
  )
  const totalRows = rows.length + (unaligned?.length ?? 0)
  const unalignedVisible = activeFilter !== 'changed' ? unaligned : undefined

  const filterOptions = useMemo<SegmentedOption<TreeFilterMode>[]>(() => {
    const opts: SegmentedOption<TreeFilterMode>[] = [
      { value: 'all', label: `Tất cả (${totalRows})` },
      { value: 'changed', label: `Thay đổi (${changedIndices.length})` },
    ]
    if (reviewCount > 0) {
      opts.push({ value: 'review', label: `Cần xem (${reviewCount})` })
    }
    return opts
  }, [changedIndices.length, reviewCount, totalRows])

  const rowMatchesFilter = useCallback((row: AlignmentRow, mode: TreeFilterMode): boolean => {
    if (mode === 'changed') return isCountedChange(row)
    if (mode === 'review') return shouldShowRowReview(row, result)
    return true
  }, [result])

  const { prevChangeIndex, nextChangeIndex, currentChangePosition } = useMemo(() => {
    let prev: number | null = null
    let next: number | null = null
    let position = -1
    for (let i = 0; i < changedIndices.length; i += 1) {
      const idx = changedIndices[i]
      if (idx < selected) prev = idx
      else if (idx === selected) position = i
      else if (next === null && idx > selected) next = idx
    }
    return { prevChangeIndex: prev, nextChangeIndex: next, currentChangePosition: position }
  }, [changedIndices, selected])

  const visibleRows = useMemo(() => {
    const list: {
      row: AlignmentRow; index: number; key: string
      oldNode: CompactNode | null; newNode: CompactNode | null
      showWarning: boolean; ocrVerifyCount: number; showToggle: boolean
    }[] = []
    for (let index = 0; index < rows.length; index += 1) {
      const row = rows[index]
      const key = `${row.old_node_id ?? ''}:${row.new_node_id ?? ''}`
      const parent = parentArticleByIndex[index]
      const visible = activeFilter === 'all' ? !parent || expanded[parent] !== false : rowMatchesFilter(row, activeFilter)
      if (!visible) continue
      const oldNode = row.old_node_id ? oldNodesById.get(row.old_node_id) ?? null : null
      const newNode = row.new_node_id ? newNodesById.get(row.new_node_id) ?? null : null
      list.push({
        row, index, key, oldNode, newNode,
        showWarning: shouldShowRowReview(row, result),
        ocrVerifyCount: ocrVerifyChangeCount(result, index),
        showToggle: row.node_type === 'ARTICLE' && activeFilter === 'all',
      })
    }
    return list
  }, [activeFilter, expanded, newNodesById, oldNodesById, parentArticleByIndex, result, rowMatchesFilter, rows])

  const selectTreeRow = useCallback((index: number) => {
    onSelect(index)
    setMobileOpen(false)
  }, [onSelect])

  const toggleArticle = useCallback((key: string) => {
    setExpanded((current) => ({ ...current, [key]: !(current[key] ?? true) }))
  }, [])

  const setButtonRef = useCallback((index: number, element: HTMLButtonElement | null) => {
    if (element) rowRefs.current.set(index, element)
    else rowRefs.current.delete(index)
  }, [])

  const focusRowOrMobileToggle = useCallback((targetIndex: number): boolean => {
    const listHidden =
      !mobileOpen
      && (
        (typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 768px)').matches)
        || (treeListRef.current !== null && window.getComputedStyle(treeListRef.current).display === 'none')
      )
    if (listHidden && mobileToggleRef.current) {
      mobileToggleRef.current.focus()
      mobileToggleRef.current.scrollIntoView?.({ block: 'nearest', behavior: smoothScrollBehavior() })
      return true
    }
    const targetButton = rowRefs.current.get(targetIndex)
    if (!targetButton) return false
    targetButton.focus()
    if (document.activeElement !== targetButton && mobileToggleRef.current) {
      mobileToggleRef.current.focus()
    }
    targetButton.scrollIntoView?.({ block: 'nearest', behavior: smoothScrollBehavior() })
    return true
  }, [mobileOpen])

  const revealAndSelect = useCallback((targetIndex: number) => {
    const targetRow = rows[targetIndex]
    if (targetRow && activeFilter !== 'all' && !rowMatchesFilter(targetRow, activeFilter)) {
      setFilter('all')
    }
    const parentKey = parentArticleByIndex[targetIndex]
    if (parentKey && expanded[parentKey] === false) {
      setExpanded((current) => ({ ...current, [parentKey]: true }))
    }
    onSelect(targetIndex)
  }, [activeFilter, expanded, onSelect, parentArticleByIndex, rowMatchesFilter, rows, setFilter])

  const navigateToChange = useCallback((targetIndex: number | null) => {
    if (targetIndex === null) return
    revealAndSelect(targetIndex)
    pendingFocusIndex.current = targetIndex
    if (focusRowOrMobileToggle(targetIndex)) {
      pendingFocusIndex.current = null
    }
  }, [focusRowOrMobileToggle, revealAndSelect])

  const selectFromMinimap = useCallback((targetIndex: number) => {
    revealAndSelect(targetIndex)
    const existing = rowRefs.current.get(targetIndex)
    if (existing) {
      pendingScrollIndex.current = null
      existing.scrollIntoView?.({ block: 'nearest', behavior: smoothScrollBehavior() })
    } else {
      pendingScrollIndex.current = targetIndex
    }
  }, [revealAndSelect])

  const [prevFocusSeq, setPrevFocusSeq] = useState(0)
  if (focusRequest && focusRequest.seq !== prevFocusSeq) {
    setPrevFocusSeq(focusRequest.seq)
    const targetRow = rows[focusRequest.index]
    if (targetRow && activeFilter !== 'all' && !rowMatchesFilter(targetRow, activeFilter)) {
      setInternalFilter('all')
    }
    const parentKey = parentArticleByIndex[focusRequest.index]
    if (parentKey && expanded[parentKey] === false) {
      setExpanded((current) => ({ ...current, [parentKey]: true }))
    }
  }

  const lastFocusedSeq = useRef(0)
  useEffect(() => {
    if (focusRequest && focusRequest.seq !== lastFocusedSeq.current) {
      const targetRow = rows[focusRequest.index]
      if (targetRow && activeFilter !== 'all' && !rowMatchesFilter(targetRow, activeFilter)) {
        onFilterModeChange?.('all')
        return
      }
      if (focusRowOrMobileToggle(focusRequest.index)) {
        lastFocusedSeq.current = focusRequest.seq
      }
    }
  }, [focusRequest, expanded, activeFilter, focusRowOrMobileToggle, onFilterModeChange, rowMatchesFilter, rows])

  useEffect(() => {
    if (pendingFocusIndex.current !== null) {
      if (focusRowOrMobileToggle(pendingFocusIndex.current)) {
        pendingFocusIndex.current = null
      }
    }
    if (pendingScrollIndex.current !== null) {
      const targetButton = rowRefs.current.get(pendingScrollIndex.current)
      if (targetButton) {
        pendingScrollIndex.current = null
        targetButton.scrollIntoView?.({ block: 'nearest', behavior: smoothScrollBehavior() })
      }
    }
  }, [selected, expanded, activeFilter, focusRowOrMobileToggle])

  const lastFollowed = useRef<{ result: StructuredResult; selected: number } | null>(null)
  useEffect(() => {
    if (!followSelectionScroll) {
      lastFollowed.current = null
      return
    }
    if (lastFollowed.current?.result === result && lastFollowed.current.selected === selected) return
    const parentKey = parentArticleByIndex[selected]
    if (parentKey && expanded[parentKey] === false) {
      const frame = window.requestAnimationFrame(() => {
        setExpanded((current) => ({ ...current, [parentKey]: true }))
      })
      return () => window.cancelAnimationFrame(frame)
    }
    const list = treeListRef.current
    const button = rowRefs.current.get(selected)
    if (!list || !button) return
    lastFollowed.current = { result, selected }
    if (list.scrollHeight <= list.clientHeight) return
    const viewport = list.getBoundingClientRect()
    const row = button.getBoundingClientRect()
    if (row.top < viewport.top) list.scrollTop += row.top - viewport.top
    else if (row.bottom > viewport.bottom) list.scrollTop += row.bottom - viewport.bottom
  }, [expanded, followSelectionScroll, parentArticleByIndex, result, selected, visibleRows])

  useEffect(() => {
    if (initialScrolledResult.current === result) return
    initialScrolledResult.current = result
    if (!followSelectionScroll && selected > 0) {
      rowRefs.current.get(selected)?.scrollIntoView?.({ block: 'nearest', behavior: smoothScrollBehavior() })
    }
  }, [followSelectionScroll, result, selected])

  useEffect(() => {
    if (disableKeyboardNav) return
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
      if (isEditableElement(event.target) || isEditableElement(document.activeElement)) return
      if (event.key === 'j' || event.key === 'n') {
        if (nextChangeIndex !== null) {
          event.preventDefault()
          navigateToChange(nextChangeIndex)
        }
      } else if (event.key === 'k' || event.key === 'p') {
        if (prevChangeIndex !== null) {
          event.preventDefault()
          navigateToChange(prevChangeIndex)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [disableKeyboardNav, navigateToChange, nextChangeIndex, prevChangeIndex])

  const changeCounterText = changedIndices.length === 0
    ? '0'
    : currentChangePosition >= 0
      ? `${currentChangePosition + 1} / ${changedIndices.length}`
      : `${changedIndices.length}`

  const currentRow = rows[selected]
  const currentOld = currentRow?.old_node_id ? oldNodesById.get(currentRow.old_node_id) ?? null : null
  const currentNew = currentRow?.new_node_id ? newNodesById.get(currentRow.new_node_id) ?? null : null
  const currentUnaligned = unaligned?.find((item) => item.index === selected)
  const currentLabel = currentRow
    ? treeNodeLabels(currentRow, selected, currentOld, currentNew).heading
    : currentUnaligned?.heading ?? 'Mục lục'

  return (
    <Card className={`tree-card${mobileOpen ? ' mobile-tree-open' : ''}`}>
      <div className="tree-nav" role="group" aria-label="Điều hướng thay đổi">
        <div className="tree-nav-top">
          <div className="tree-nav-buttons">
            <Button
              type="button"
              variant="secondary"
              className="tree-nav-btn"
              aria-label="Thay đổi trước"
              disabled={prevChangeIndex === null}
              onClick={() => navigateToChange(prevChangeIndex)}
            >
              <ChevronUp size={15} aria-hidden="true" /> Trước
            </Button>
            <Button
              type="button"
              variant="secondary"
              className="tree-nav-btn"
              aria-label="Thay đổi sau"
              disabled={nextChangeIndex === null}
              onClick={() => navigateToChange(nextChangeIndex)}
            >
              Sau <ChevronDown size={15} aria-hidden="true" />
            </Button>
          </div>
          <span className="tree-nav-counter">{changeCounterText}</span>
        </div>
        <ChangeMinimap rows={rows} selected={selected} onSelect={selectFromMinimap} />
      </div>

      <button
        ref={mobileToggleRef}
        type="button"
        className="mobile-tree-toggle"
        aria-expanded={mobileOpen}
        onClick={() => setMobileOpen((open) => !open)}
      >
        <span><ListFilter size={15} aria-hidden="true" /> {currentLabel} ({totalRows})</span>
        {mobileOpen ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
      </button>

      <div className="tree-filters">
        <SegmentedControl
          options={filterOptions}
          value={activeFilter}
          onChange={setFilter}
          ariaLabel="Lọc danh sách điều khoản"
        />
      </div>

      <div ref={treeListRef} className="tree-list" role="tree" aria-label="Cây điều khoản">
        {visibleRows.length === 0 && !unalignedVisible?.length ? (
          <div className="tree-empty-filter">Không có điều khoản khớp bộ lọc.</div>
        ) : (
          visibleRows.map(({ key, ...props }) => (
            <TreeRow
              key={`${props.index}:${key}`}
              {...props}
              selected={props.index === selected}
              expanded={expanded[key] ?? true}
              rowKey={key}
              onToggle={toggleArticle}
              onSelect={selectTreeRow}
              setButtonRef={setButtonRef}
            />
          ))
        )}
        {unalignedVisible?.map(({ index, heading, side }) => (
          <div key={index} className={`tree-row${selected === index ? ' selected' : ''}`}
            role="treeitem" aria-level={1} aria-selected={selected === index}
          >
            <span className="tree-spacer" aria-hidden="true" />
            <button ref={(element) => setButtonRef(index, element)} type="button"
              className="tree-content" onClick={() => selectTreeRow(index)}
            >
              <span className="tree-label-group">
                <span className="tree-heading">{heading}</span>
                <span className="tree-subtitle">{side === 'old' ? 'Bản cũ' : 'Bản mới'} · {UNALIGNED_CLAUSE_LABEL}</span>
              </span>
              <AlertTriangle size={14} className="warning-icon" aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </Card>
  )
}

const TreeRow = memo(function TreeRow({
  row,
  index,
  oldNode,
  newNode,
  showWarning,
  ocrVerifyCount,
  showToggle,
  selected,
  expanded,
  rowKey,
  onToggle,
  onSelect,
  setButtonRef,
}: {
  row: AlignmentRow
  index: number
  oldNode: CompactNode | null
  newNode: CompactNode | null
  showWarning: boolean
  ocrVerifyCount: number
  showToggle: boolean
  selected: boolean
  expanded: boolean
  rowKey: string
  onToggle: (key: string) => void
  onSelect: (index: number) => void
  setButtonRef: (index: number, element: HTMLButtonElement | null) => void
}) {
  const typeLabel = nodeTypeLabel(row.node_type)
  const buttonRef = useCallback((element: HTMLButtonElement | null) => setButtonRef(index, element), [index, setButtonRef])
  const { heading } = treeNodeLabels(row, index, oldNode, newNode)
  const primary = newNode ?? oldNode
  const subtitle = primary?.title && primary.title !== heading ? primary.title : null
  const hasNumberLabel = Boolean(primary?.number_label || row.label_change?.old_label || row.label_change?.new_label)
  const level = row.node_type === 'ARTICLE' ? 1 : 2
  const isChanged = rowHasVisibleChange(row)

  let markerTone = row.category.toLowerCase()
  let markerLabel: string | null = null
  let markerGlyph = ''
  if (row.category !== 'UNCHANGED') {
    markerLabel = rowCategoryLabel(row)
    markerGlyph = categorySymbol(row.category)
  } else if (isChanged) {
    markerTone = 'format'
    markerLabel = 'Thay đổi định dạng'
    markerGlyph = '~'
  }

  // At most one badge per row, by importance: not compared > OCR verify count > needs review.
  const badge: { kind: 'uncompared' | 'ocr'; text: string; title: string } | null = row.category === 'UNCOMPARED'
    ? { kind: 'uncompared', text: UNCOMPARED_LABEL, title: rowCategoryLabel(row) }
    : ocrVerifyCount > 0
      ? { kind: 'ocr', text: ocrVerifyBadgeText(ocrVerifyCount), title: `${ocrVerifyBadgeText(ocrVerifyCount)}: hãy đối chiếu với bản gốc` }
      : null
  const showReviewIcon = showWarning && !badge

  return (
    <div
      className={`tree-row${selected ? ' selected' : ''}${isChanged ? ' is-changed' : ''} tree-${row.node_type.toLowerCase()}`}
      role="treeitem"
      aria-level={level}
      aria-selected={selected}
      data-node-type={row.node_type}
      data-category={row.category}
      data-old-node-id={row.old_node_id ?? undefined}
      data-new-node-id={row.new_node_id ?? undefined}
    >
      {showToggle ? (
        <button
          type="button"
          className="tree-toggle"
          tabIndex={-1}
          aria-label={`${expanded ? 'Thu gọn' : 'Mở rộng'} ${typeLabel} ${index + 1}`}
          aria-expanded={expanded}
          onClick={() => onToggle(rowKey)}
        >
          {expanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        </button>
      ) : (
        <span className="tree-spacer" aria-hidden="true" />
      )}
      <button ref={buttonRef} type="button" className="tree-content" onClick={() => onSelect(index)}>
        <span className={`tree-label-group${badge ? ' has-ocr-pill' : ''}`}>
          {badge ? (
            <>
              <span className="tree-label-main">
                <span className={`tree-heading${hasNumberLabel ? ' tree-heading-numbered' : ''}`}>{heading}</span>
                {subtitle && <span className="tree-subtitle">{subtitle}</span>}
              </span>
              <span
                className={`ocr-review-pill is-compact${badge.kind === 'uncompared' ? ' is-uncompared' : ''}`}
                title={badge.title}
              >
                {badge.text}
              </span>
            </>
          ) : (
            <>
              <span className={`tree-heading${hasNumberLabel ? ' tree-heading-numbered' : ''}`}>{heading}</span>
              {subtitle && <span className="tree-subtitle">{subtitle}</span>}
            </>
          )}
        </span>
        {!markerLabel && (
          <span
            className="sr-only"
            role="img"
            aria-label={categoryLabel('UNCHANGED')}
            data-category="UNCHANGED"
          />
        )}
        {(showReviewIcon || markerLabel) && (
          <span className="tree-indicators">
            {showReviewIcon && <AlertTriangle size={14} className="warning-icon" aria-label="Cần xem lại" />}
            {markerLabel && (
              <span
                className={`tree-marker tree-marker-${markerTone}`}
                data-category={row.category}
                role="img"
                aria-label={markerLabel}
                title={markerLabel}
              >
                <span aria-hidden="true">{markerGlyph}</span>
              </span>
            )}
          </span>
        )}
      </button>
    </div>
  )
})
