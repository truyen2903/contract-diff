import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeftRight,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Image as ImageIcon,
  LoaderCircle,
  X,
} from 'lucide-react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist'
import {
  buildOcrPageTextItems,
  collectSideChanges,
  fragmentRect,
  locateChanges,
  type LayoutMark,
  type LayoutMarkKind,
  type LayoutPlan,
  type LayoutSide,
  type PageFragment,
  type PageText,
  type PageTextItem,
} from '../layoutMarks'
import { smoothScrollBehavior } from '../motion'
import {
  countCorrections,
  findOcrPage,
  isOcrVerifyReason,
  ocrLineCorrectionLabel,
  ocrReviewForChanges,
  ocrReviewReasonLabel,
  summarizeOcrResult,
  wordChangeIndices,
  type OcrAttentionItem,
} from '../ocr'
import type { OverlayFiles } from '../overlay'
import { loadPdfRenderer, renderPdfPage, sizePdfCanvas } from '../pdfRendering'
import {
  effectiveRowReviewItems,
  formatNodeLocation,
  indexNodesById,
  ocrUnavailableSides,
  reasonLabel,
  sanitizeOcrMessage,
  shouldShowRowReview,
  uncomparedRowLabel,
} from '../semanticStage'
import { diffTextParts } from '../textTokenDiff'
import type { OcrCorrections, OcrLine, OcrPage, StructuredResult } from '../types'
import { SegmentedControl } from './SegmentedControl'
import { Alert } from './ui'
import './LayoutView.css'

const SIDES = [
  { value: 'old', label: 'Bản cũ' },
  { value: 'new', label: 'Bản mới' },
] as const

const ZOOM_PRESETS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const
type ZoomSetting = 'fit' | number

interface Props {
  result: StructuredResult
  files: OverlayFiles | null
  selected: number
  selectionSeq?: number
  onSelect: (index: number) => void
  onSwitchToSideBySide?: () => void
  pendingEdits?: [OcrCorrections, React.Dispatch<React.SetStateAction<OcrCorrections>>]
  onRecompare?: (corrections: OcrCorrections) => Promise<boolean>
  recomparing?: boolean
}

type PdfText = Awaited<ReturnType<PDFPageProxy['getTextContent']>>
type RawTextItem = Extract<PdfText['items'][number], { str: string }>

interface CachedPdfPage {
  pageNumber: number
  rawItems: RawTextItem[]
  styles: PdfText['styles']
  viewport: ReturnType<PDFPageProxy['getViewport']>
  view: [number, number, number, number]
}

interface PdfTextPage extends PageText {
  items: PageTextItem[]
  styles: PdfText['styles']
  viewport: ReturnType<PDFPageProxy['getViewport']>
  view: [number, number, number, number]
}

interface CachedSidePdf {
  file: File
  task: PDFDocumentLoadingTask
  pdf: PDFDocumentProxy
  rawPages: CachedPdfPage[]
}

interface LoadedSide {
  pdf: PDFDocumentProxy
  pages: PdfTextPage[]
  plan: LayoutPlan
}

interface MarkFragment {
  mark: LayoutMark
  fragment: PageFragment
}

interface ActiveOcrSelection {
  side: LayoutSide
  pageNumber: number
  lineId: string
}

interface CrossJumpIntent {
  targetSide: LayoutSide
  changeIds: string[]
  rowIndex: number
  pageNumber?: number
  ocrLineId?: string
}

/** One OCR line on one side, to crop from that side's PDF. */
interface CropTarget {
  side: LayoutSide
  pageNumber: number
  line: OcrLine
}

interface CropPane extends CropTarget {
  imageUrl: string | null
  /** Crop width in viewport px at CROP_SCALE, so both panes can be shown at the same scale. */
  cropWidth: number | null
  loading: boolean
  error: string | null
}

interface CropModalState {
  /** One pane (no counterpart), or two panes ordered old, new. */
  panes: CropPane[]
}

/** A PDF opened only to crop the side that is not on screen. */
interface CropSidePdf {
  file: File
  task: PDFDocumentLoadingTask
}

const CROP_SCALE = 2.5
const CROP_PAD_X = 28
const CROP_PAD_Y = 20

function sideLabel(value: LayoutSide): string {
  return value === 'old' ? 'Bản cũ' : 'Bản mới'
}

/** Text items of a document's OCR pages alone: enough to place changes on OCR lines
 * without reading the PDF (positions are not used, only item order and line ids). */
function ocrOnlyPages(ocrPages: readonly OcrPage[]): PageText[] {
  return ocrPages
    .filter((page) => page.lines.length > 0)
    .map((page) => ({
      pageNumber: page.page_number,
      items: buildOcrPageTextItems(page, [0, 0, page.width, page.height]),
    }))
}

function markChangeIds(mark: LayoutMark): string[] {
  return mark.changeIds ?? (mark.changeId ? [mark.changeId] : [])
}

/** Distinct OCR lines covered by `mark`'s fragments, in fragment order. */
function markOcrLines(
  mark: LayoutMark,
  pages: readonly PageText[],
  doc: StructuredResult['old_document'],
  targetSide: LayoutSide,
): CropTarget[] {
  const out: CropTarget[] = []
  for (const fragment of mark.fragments) {
    const page = pages.find((p) => p.pageNumber === fragment.pageNumber)
    const lineId = page?.items[fragment.item]?.ocrLineId
    if (!lineId) continue
    if (out.some((t) => t.pageNumber === fragment.pageNumber && t.line.id === lineId)) continue
    const line = findOcrPage(doc, fragment.pageNumber)?.lines.find((l) => l.id === lineId)
    if (line) out.push({ side: targetSide, pageNumber: fragment.pageNumber, line })
  }
  return out
}

/** The OCR line on the other version that shows the same part of `anchor`'s change as the
 * selected line (`anchorLines[lineIndex]`) does here. Pairs only with the one mark on the other
 * side that carries the same change; never borrows another change of the clause. A change
 * spread over several lines pairs line by line only when both sides cover the same number of
 * lines for exactly the same change; a change on a single line there pairs with that line, its
 * whole region. Anything else is ambiguous and yields null. */
function counterpartLine(
  anchor: LayoutMark,
  anchorLines: readonly CropTarget[],
  lineIndex: number,
  other: { pages: readonly PageText[]; plan: LayoutPlan },
  otherDoc: StructuredResult['old_document'],
  otherSide: LayoutSide,
): CropTarget | null {
  const ids = markChangeIds(anchor)
  if (ids.length === 0 || lineIndex < 0) return null
  const wanted = new Set(ids)
  const sharing = other.plan.marks.filter((mark) => markChangeIds(mark).some((id) => wanted.has(id)))
  if (sharing.length !== 1) return null
  const match = sharing[0]
  const theirs = markOcrLines(match, other.pages, otherDoc, otherSide)
  if (theirs.length === 1) return theirs[0]
  const theirIds = new Set(markChangeIds(match))
  const sameChange = theirIds.size === wanted.size && ids.every((id) => theirIds.has(id))
  if (sameChange && theirs.length === anchorLines.length) return theirs[lineIndex] ?? null
  return null
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  const tag = target.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  return Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))
}

function defaultPageView(page: PDFPageProxy, viewport: ReturnType<PDFPageProxy['getViewport']>): [number, number, number, number] {
  const maybeView = (page as unknown as { view?: number[] }).view
  if (Array.isArray(maybeView) && maybeView.length === 4 && maybeView.every((n) => typeof n === 'number' && Number.isFinite(n))) {
    return [maybeView[0], maybeView[1], maybeView[2], maybeView[3]]
  }
  return [0, 0, viewport.width, viewport.height]
}

function kindDisplayLabel(kind: LayoutMarkKind): string {
  switch (kind) {
    case 'insert': return 'Đã thêm'
    case 'delete': return 'Đã xóa'
    case 'replace': return 'Đã sửa'
    case 'moved': return 'Đã chuyển'
    case 'gone-delete': return 'Vị trí đã xóa'
    case 'gone-insert': return 'Vị trí được thêm'
    case 'uncompared': return 'Chưa so sánh được'
  }
}

function ocrLineRect(
  bbox: [number, number, number, number],
  view: readonly [number, number, number, number],
  viewport: PdfTextPage['viewport'],
) {
  const [x0, top, x1, bottom] = bbox
  const [vx0, , , vy1] = view
  const [px0, py0] = viewport.convertToViewportPoint(vx0 + x0, vy1 - top)
  const [px1, py1] = viewport.convertToViewportPoint(vx0 + x1, vy1 - bottom)
  return {
    left: Math.min(px0, px1),
    top: Math.min(py0, py1),
    width: Math.max(4, Math.abs(px1 - px0)),
    height: Math.max(8, Math.abs(py1 - py0)),
  }
}

type CropRenderResult = { imageUrl: string; cropWidth: number } | { error: string }

/** Renders a bounded, high-resolution crop around one OCR line. The PDF viewport is translated
 * straight into the crop canvas; a full page is never rasterized at CROP_SCALE.
 * Resolves to null when the crop was superseded (`isCurrent` turned false). */
async function renderOcrCrop(
  pdf: PDFDocumentProxy,
  target: CropTarget,
  track: (task: RenderTask) => void,
  isCurrent: () => boolean,
): Promise<CropRenderResult | null> {
  const cropCanvas = document.createElement('canvas')
  try {
    const pdfPage = await pdf.getPage(target.pageNumber)
    if (!isCurrent()) return null
    const viewport = pdfPage.getViewport({ scale: CROP_SCALE })
    const view = defaultPageView(pdfPage, pdfPage.getViewport({ scale: 1 }))

    const rect = ocrLineRect(target.line.bbox, view, viewport)
    const padX = CROP_PAD_X * CROP_SCALE
    const padY = CROP_PAD_Y * CROP_SCALE
    const sx = Math.max(0, Math.floor(rect.left - padX))
    const sy = Math.max(0, Math.floor(rect.top - padY))
    const sw = Math.min(viewport.width - sx, Math.ceil(rect.width + padX * 2))
    const sh = Math.min(viewport.height - sy, Math.ceil(rect.height + padY * 2))

    const { scaleX, scaleY } = sizePdfCanvas(cropCanvas, sw, sh, 1)
    const cropCtx = cropCanvas.getContext('2d')
    if (!cropCtx) return { error: 'Không tạo được vùng ảnh cắt.' }
    const task = pdfPage.render({
      canvas: cropCanvas, viewport,
      transform: [scaleX, 0, 0, scaleY, -sx * scaleX, -sy * scaleY],
    })
    track(task)
    await task.promise
    if (!isCurrent()) return null
    cropCtx.setTransform(scaleX, 0, 0, scaleY, 0, 0)
    // Highlight the exact line bbox gently on the crop
    cropCtx.strokeStyle = '#b45309'
    cropCtx.lineWidth = 2
    cropCtx.setLineDash([4, 3])
    cropCtx.strokeRect(rect.left - sx, rect.top - sy, rect.width, rect.height)

    const imageUrl = cropCanvas.toDataURL('image/png')
    pdfPage.cleanup()
    return { imageUrl, cropWidth: sw }
  } finally {
    cropCanvas.width = cropCanvas.height = 0
  }
}

export default function LayoutView({
  result,
  files,
  selected,
  selectionSeq = 0,
  onSelect,
  onSwitchToSideBySide,
  pendingEdits,
  onRecompare,
  recomparing = false,
}: Props) {
  const [side, setSide] = useState<LayoutSide>('new')
  const [zoomSetting, setZoomSetting] = useState<ZoomSetting>('fit')
  const [scrollWidth, setScrollWidth] = useState(0)
  const [showOcrReview, setShowOcrReview] = useState(true)
  const localEdits = useState<OcrCorrections>({ old: {}, new: {} })
  const [pendingCorrections, setPendingCorrections] = pendingEdits ?? localEdits
  const [loadedSides, setLoadedSides] = useState<Partial<Record<LayoutSide, CachedSidePdf>>>({})
  const [errorSides, setErrorSides] = useState<Partial<Record<LayoutSide, boolean>>>({})
  const [activeMarkKey, setActiveMarkKey] = useState<string | null>(null)
  const [activeOcr, setActiveOcr] = useState<ActiveOcrSelection | null>(null)
  const [pulseMarkKey, setPulseMarkKey] = useState<string | null>(null)
  const [currentPage, setCurrentPage] = useState(1)
  const [sheetCollapsed, setSheetCollapsed] = useState(false)
  const [cropModal, setCropModal] = useState<CropModalState | null>(null)
  const [pendingJump, setPendingJump] = useState<CrossJumpIntent | null>(null)
  const [scrollGoal, setScrollGoal] = useState<
    | { kind: 'mark'; markKey: string; pulse: boolean; seq: number }
    | { kind: 'page'; pageNumber: number; seq: number }
    | null
  >(null)
  const [prevExternalSel, setPrevExternalSel] = useState<{ selected: number; seq: number }>({
    selected,
    seq: selectionSeq,
  })

  const cacheRef = useRef<Partial<Record<LayoutSide, CachedSidePdf>>>({})
  // The other side's PDF, opened on demand for a two-version crop (no text extraction).
  const cropPdfsRef = useRef<Partial<Record<LayoutSide, CropSidePdf>>>({})
  const aliveRef = useRef(true)
  const cropTitleId = useId()
  const loadingRef = useRef<Partial<Record<LayoutSide, File>>>({})
  const scrollRef = useRef<HTMLDivElement>(null)
  const scrollPosRef = useRef<Record<LayoutSide, { top: number; left: number }>>({
    old: { top: 0, left: 0 },
    new: { top: 0, left: 0 },
  })
  const pulseTimerRef = useRef<number | null>(null)
  const lastExecutedGoalRef = useRef<number>(0)

  const isPdf = Boolean(
    files
    && result.old_document.source_type === 'PDF_DIGITAL'
    && result.new_document.source_type === 'PDF_DIGITAL',
  )

  // Clean up cached PDF tasks when files change or component unmounts
  useEffect(() => {
    const cache = cacheRef.current
    const loading = loadingRef.current
    const cropPdfs = cropPdfsRef.current
    for (const s of ['old', 'new'] as const) {
      const entry = cache[s]
      if (entry && entry.file !== files?.[s]) {
        void entry.task.destroy().catch(() => {})
        delete cache[s]
        delete loading[s]
      }
      const cropEntry = cropPdfs[s]
      if (cropEntry && cropEntry.file !== files?.[s]) {
        void cropEntry.task.destroy().catch(() => {})
        delete cropPdfs[s]
      }
    }
  }, [files])

  useEffect(() => {
    const cache = cacheRef.current
    const cropPdfs = cropPdfsRef.current
    aliveRef.current = true
    return () => {
      aliveRef.current = false
      if (pulseTimerRef.current !== null) window.clearTimeout(pulseTimerRef.current)
      for (const s of ['old', 'new'] as const) {
        const entry = cache[s]
        if (entry) {
          void entry.task.destroy().catch(() => {})
          delete cache[s]
        }
        const cropEntry = cropPdfs[s]
        if (cropEntry) {
          void cropEntry.task.destroy().catch(() => {})
          delete cropPdfs[s]
        }
      }
    }
  }, [])

  // Load the active side's PDF once and keep both sides cached in memory
  useEffect(() => {
    if (!isPdf || !files) return
    const cache = cacheRef.current
    const loading = loadingRef.current
    const targetFile = files[side]
    if (cache[side]?.file === targetFile) return
    if (loading[side] === targetFile) return

    let active = true
    let task: PDFDocumentLoadingTask | undefined
    loading[side] = targetFile

    async function readSide() {
      const openPdf = await loadPdfRenderer()
      if (!active) return
      const data = await targetFile.arrayBuffer()
      if (!active) return
      task = openPdf(data)
      const pdf = await task.promise
      if (!active) {
        void task.destroy().catch(() => {})
        return
      }
      const rawPages: CachedPdfPage[] = []
      for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
        const page = await pdf.getPage(pageNumber)
        if (!active) {
          void task.destroy().catch(() => {})
          return
        }
        const { items, styles } = await page.getTextContent()
        if (!active) {
          void task.destroy().catch(() => {})
          return
        }
        const viewport = page.getViewport({ scale: 1 })
        const view = defaultPageView(page, viewport)
        rawPages.push({
          pageNumber,
          rawItems: items.filter((item): item is RawTextItem => 'str' in item),
          styles,
          viewport,
          view,
        })
      }
      const entry: CachedSidePdf = { file: targetFile, task, pdf, rawPages }
      cache[side] = entry
      delete loading[side]
      setErrorSides((prev) => (prev[side] ? { ...prev, [side]: false } : prev))
      setLoadedSides((prev) => ({ ...prev, [side]: entry }))
    }

    void readSide().catch(() => {
      if (loading[side] === targetFile) delete loading[side]
      if (task) void task.destroy().catch(() => {})
      if (active) setErrorSides((prev) => ({ ...prev, [side]: true }))
    })

    return () => {
      active = false
      // Only cancel if still in-flight (not yet cached)
      if (!cache[side]) {
        if (loading[side] === targetFile) delete loading[side]
        if (task) void task.destroy().catch(() => {})
      }
    }
  }, [files, isPdf, side])

  // Filter loadedSides to entries matching the current files
  const loadedBySide = useMemo<Partial<Record<LayoutSide, LoadedSide>>>(() => {
    const out: Partial<Record<LayoutSide, LoadedSide>> = {}
    for (const s of ['old', 'new'] as const) {
      const cached = loadedSides[s]
      if (!cached || cached.file !== files?.[s]) continue
      const doc = s === 'old' ? result.old_document : result.new_document
      const pages: PdfTextPage[] = cached.rawPages.map((raw) => {
        const ocrPage = findOcrPage(doc, raw.pageNumber)
        if (ocrPage && ocrPage.lines.length > 0) {
          return {
            pageNumber: raw.pageNumber,
            items: buildOcrPageTextItems(ocrPage, raw.view),
            styles: { ...raw.styles, ocr: { fontFamily: 'sans-serif', ascent: 0.85, descent: -0.15, vertical: false } },
            viewport: raw.viewport,
            view: raw.view,
          }
        }
        return {
          pageNumber: raw.pageNumber,
          items: raw.rawItems,
          styles: raw.styles,
          viewport: raw.viewport,
          view: raw.view,
        }
      })
      const changes = collectSideChanges(result, s)
      const plan = locateChanges(doc.nodes, pages, changes)
      out[s] = { pdf: cached.pdf, pages, plan }
    }
    return out
  }, [files, loadedSides, result])

  const source = side === 'old' ? result.old_document : result.new_document
  const loaded = loadedBySide[side] ?? null
  const otherSide: LayoutSide = side === 'new' ? 'old' : 'new'

  // Changes placed on the other version, to find the same change's region there. Uses the
  // other side's full plan when it is loaded; otherwise its OCR lines alone (no PDF needed).
  const counterpartSource = useMemo<{ pages: readonly PageText[]; plan: LayoutPlan } | null>(() => {
    const loadedOther = loadedBySide[otherSide]
    if (loadedOther) return { pages: loadedOther.pages, plan: loadedOther.plan }
    const otherDoc = otherSide === 'old' ? result.old_document : result.new_document
    if (!isPdf || !otherDoc.ocr_pages?.length) return null
    const pages = ocrOnlyPages(otherDoc.ocr_pages)
    if (pages.length === 0) return null
    return { pages, plan: locateChanges(otherDoc.nodes, pages, collectSideChanges(result, otherSide)) }
  }, [isPdf, loadedBySide, otherSide, result])
  const loadError = Boolean(errorSides[side])

  const ocrSummary = useMemo(
    () => summarizeOcrResult(result, pendingCorrections),
    [pendingCorrections, result],
  )
  const pendingCount = countCorrections(pendingCorrections)
  const unavailableSides = useMemo(() => ocrUnavailableSides(result), [result])
  // A side without any OCR gets one chip; its per-page "OCR lỗi" chips would only repeat it.
  const attentionItems = useMemo(
    () => ocrSummary.attentionItems.filter((item) => item.kind === 'review' || !unavailableSides.includes(item.side)),
    [ocrSummary.attentionItems, unavailableSides],
  )
  const hasUncompared = useMemo(() => result.alignments.some((row) => row.category === 'UNCOMPARED'), [result])

  // Stable key for each mark on the current side
  const markEntries = useMemo(() => {
    return (loaded?.plan.marks ?? []).map((mark, idx) => ({
      key: `${side}:${mark.changeId ?? `r${mark.rowIndex}`}:${idx}`,
      mark,
      index: idx,
    }))
  }, [loaded, side])

  const byPage = useMemo(() => {
    const fragments = new Map<number, MarkFragment[]>()
    for (const { mark } of markEntries) {
      for (const fragment of mark.fragments) {
        const group = fragments.get(fragment.pageNumber)
        if (group) group.push({ mark, fragment })
        else fragments.set(fragment.pageNumber, [{ mark, fragment }])
      }
    }
    return fragments
  }, [markEntries])

  const activeEntry = useMemo(() => {
    if (activeMarkKey) {
      const exact = markEntries.find((entry) => entry.key === activeMarkKey)
      if (exact) return exact
    }
    const forRow = markEntries.find((entry) => entry.mark.rowIndex === selected)
    return forRow ?? markEntries[0] ?? null
  }, [activeMarkKey, markEntries, selected])

  const activeMark = activeEntry?.mark ?? null
  const activeMarkIndex = activeEntry ? activeEntry.index : -1

  // Compute effective zoom (default: fit container width)
  const canObserve = typeof IntersectionObserver !== 'undefined'
  const dimensions = loaded?.pages.map(({ pageNumber, viewport }) => ({
    page_number: pageNumber, width: viewport.width, height: viewport.height,
  }))
  const pagesList = canObserve ? dimensions ?? source.page_dimensions : source.page_dimensions ?? dimensions
  const totalPages = pagesList?.length ?? source.page_count ?? 0

  useEffect(() => {
    const el = scrollRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const update = () => setScrollWidth(el.clientWidth)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [isPdf])

  const effectiveZoom = useMemo(() => {
    if (zoomSetting !== 'fit') return zoomSetting
    const baseWidth = pagesList?.[0]?.width ?? 0
    if (scrollWidth > 120 && baseWidth > 0) {
      const fit = (scrollWidth - 48) / baseWidth
      return Math.min(2, Math.max(0.4, Math.round(fit * 100) / 100))
    }
    return 1
  }, [pagesList, scrollWidth, zoomSetting])

  const triggerPulse = useCallback((key: string) => {
    if (pulseTimerRef.current !== null) window.clearTimeout(pulseTimerRef.current)
    setPulseMarkKey(key)
    pulseTimerRef.current = window.setTimeout(() => {
      setPulseMarkKey((current) => (current === key ? null : current))
    }, 850)
  }, [])

  const scrollToMarkDom = useCallback((
    targetMark: LayoutMark,
    targetSideLoaded: LoadedSide,
    targetZoom: number,
  ) => {
    const root = scrollRef.current
    const firstFragment = targetMark.fragments[0]
    if (!firstFragment || !root?.scrollTo) return
    const page = targetSideLoaded.pages[firstFragment.pageNumber - 1]
    const box = root.querySelector<HTMLElement>(`[data-page-number="${firstFragment.pageNumber}"]`)
    if (!page || !box) return
    const rect = positionFragment(firstFragment, page, page.viewport)
    const sheet = root.parentElement?.querySelector<HTMLElement>('.layout-detail-card')
    const visibleHeight = sheet && getComputedStyle(sheet).position === 'absolute'
      ? Math.min(root.clientHeight, sheet.offsetTop)
      : root.clientHeight
    const pageTop = box.querySelector<HTMLElement>('.layout-page')?.offsetTop ?? 0
    root.scrollTo({
      top: Math.max(0, box.offsetTop + pageTop + rect.top * targetZoom - visibleHeight / 2),
      left: Math.max(0, box.offsetLeft + rect.left * targetZoom - root.clientWidth / 2),
      behavior: smoothScrollBehavior(),
    })
  }, [])

  const scrollToPageDom = useCallback((pageNumber: number) => {
    const root = scrollRef.current
    if (!root?.scrollTo) return
    const box = root.querySelector<HTMLElement>(`[data-page-number="${pageNumber}"]`)
    if (!box) return
    root.scrollTo({
      top: Math.max(0, box.offsetTop - 16),
      behavior: smoothScrollBehavior(),
    })
  }, [])

  // Resolve pending cross-side or OCR attention jumps during render once the target side is loaded
  if (pendingJump && pendingJump.targetSide === side && loaded) {
    const intent = pendingJump
    const nextSeq = (scrollGoal?.seq ?? 0) + 1
    setPendingJump(null)

    if (intent.ocrLineId && intent.pageNumber) {
      setActiveOcr({ side, pageNumber: intent.pageNumber, lineId: intent.ocrLineId })
      setCurrentPage(intent.pageNumber)
      setScrollGoal({ kind: 'page', pageNumber: intent.pageNumber, seq: nextSeq })
    } else if (intent.pageNumber && intent.changeIds.length === 0 && intent.rowIndex < 0) {
      setCurrentPage(intent.pageNumber)
      setScrollGoal({ kind: 'page', pageNumber: intent.pageNumber, seq: nextSeq })
    } else {
      const wantedIds = new Set(intent.changeIds)
      const matched = (wantedIds.size > 0
        ? markEntries.find(({ mark }) => {
            const ids = mark.changeIds ?? (mark.changeId ? [mark.changeId] : [])
            return ids.some((id) => wantedIds.has(id))
          })
        : undefined)
        ?? markEntries.find(({ mark }) => mark.rowIndex === intent.rowIndex)

      if (matched) {
        setActiveOcr(null)
        setActiveMarkKey(matched.key)
        const pageNum = matched.mark.fragments[0]?.pageNumber
        if (pageNum) setCurrentPage(pageNum)
        setScrollGoal({ kind: 'mark', markKey: matched.key, pulse: true, seq: nextSeq })
      } else if (intent.pageNumber) {
        setCurrentPage(intent.pageNumber)
        setScrollGoal({ kind: 'page', pageNumber: intent.pageNumber, seq: nextSeq })
      }
    }
  }

  // Sync external `selected` / `selectionSeq` changes (e.g. clicking StructuralTree) during render
  if (prevExternalSel.selected !== selected || prevExternalSel.seq !== selectionSeq) {
    const seqChanged = prevExternalSel.seq !== selectionSeq
    setPrevExternalSel({ selected, seq: selectionSeq })
    const alreadyOnRow = activeEntry && activeEntry.mark.rowIndex === selected
    if (seqChanged || !alreadyOnRow) {
      const target = markEntries.find(({ mark }) => mark.rowIndex === selected)
      if (target) {
        setActiveOcr(null)
        setActiveMarkKey(target.key)
        const pageNum = target.mark.fragments[0]?.pageNumber
        if (pageNum) setCurrentPage(pageNum)
        setScrollGoal({ kind: 'mark', markKey: target.key, pulse: true, seq: (scrollGoal?.seq ?? 0) + 1 })
      }
    }
  }

  // Execute DOM scrolling for pending scrollGoal
  useEffect(() => {
    if (!loaded || !canObserve || !scrollGoal) return
    if (lastExecutedGoalRef.current === scrollGoal.seq) return
    lastExecutedGoalRef.current = scrollGoal.seq
    if (scrollGoal.kind === 'page') {
      scrollToPageDom(scrollGoal.pageNumber)
      return
    }
    const target = markEntries.find((entry) => entry.key === scrollGoal.markKey)
    if (target) {
      scrollToMarkDom(target.mark, loaded, effectiveZoom)
      if (scrollGoal.pulse) {
        const key = target.key
        window.requestAnimationFrame(() => triggerPulse(key))
      }
    }
  }, [canObserve, effectiveZoom, loaded, markEntries, scrollGoal, scrollToMarkDom, scrollToPageDom, triggerPulse])

  // Initial scroll when first loaded (DOM side-effect only)
  const initialScrolledRef = useRef(false)
  useEffect(() => {
    if (!loaded || !canObserve || initialScrolledRef.current) return
    initialScrolledRef.current = true
    const target = markEntries.find(({ mark }) => mark.rowIndex === selected) ?? markEntries[0]
    if (target) {
      scrollToMarkDom(target.mark, loaded, effectiveZoom)
    }
  }, [canObserve, effectiveZoom, loaded, markEntries, scrollToMarkDom, selected])

  // Nearby pages IntersectionObserver + current visible page tracking
  const [nearby, setNearby] = useState<Set<number>>(() => new Set())
  useEffect(() => {
    const root = scrollRef.current
    if (!loaded || !root || !canObserve) return
    const observer = new IntersectionObserver((entries) => {
      setNearby((current) => {
        const next = new Set(current)
        for (const { target, isIntersecting } of entries) {
          const pageNumber = Number(target.getAttribute('data-page-number'))
          if (isIntersecting) next.add(pageNumber)
          else next.delete(pageNumber)
        }
        return next
      })
    }, { root, rootMargin: '400px 0px' })
    root.querySelectorAll('[data-page-number]').forEach((page) => observer.observe(page))
    return () => observer.disconnect()
  }, [canObserve, loaded, side])

  const handleScroll = useCallback(() => {
    const root = scrollRef.current
    if (!root) return
    scrollPosRef.current[side] = { top: root.scrollTop, left: root.scrollLeft }
    const center = root.scrollTop + root.clientHeight * 0.35
    const pageEls = root.querySelectorAll<HTMLElement>('[data-page-number]')
    let bestPage = 1
    let bestDist = Infinity
    pageEls.forEach((el) => {
      const pageNum = Number(el.getAttribute('data-page-number'))
      const mid = el.offsetTop + el.offsetHeight / 2
      const dist = Math.abs(mid - center)
      if (dist < bestDist) {
        bestDist = dist
        bestPage = pageNum
      }
    })
    setCurrentPage(bestPage)
  }, [side])

  // Manual toggle [Bản cũ | Bản mới] preserves scroll position without remounting
  const handleManualSideSwitch = useCallback((nextSide: LayoutSide) => {
    if (nextSide === side) return
    if (scrollRef.current) {
      scrollPosRef.current[side] = {
        top: scrollRef.current.scrollTop,
        left: scrollRef.current.scrollLeft,
      }
    }
    setSide(nextSide)
    setActiveOcr(null)
    window.requestAnimationFrame(() => {
      const root = scrollRef.current
      const saved = scrollPosRef.current[nextSide]
      if (root?.scrollTo && saved) {
        root.scrollTo({ top: saved.top, left: saved.left })
      }
    })
  }, [side])

  // "Đối chiếu bản cũ/mới" (shortcut X): switch side & jump+pulse to the SAME change
  const handleCrossCompare = useCallback(() => {
    const nextSide: LayoutSide = side === 'new' ? 'old' : 'new'
    const changeIds = activeMark
      ? (activeMark.changeIds ?? (activeMark.changeId ? [activeMark.changeId] : []))
      : []
    const rowIndex = activeMark ? activeMark.rowIndex : selected
    setSide(nextSide)
    setActiveOcr(null)
    setPendingJump({
      targetSide: nextSide,
      changeIds,
      rowIndex,
    })
  }, [activeMark, selected, side])

  const activateMark = useCallback((mark: LayoutMark, key: string, shouldScroll: boolean) => {
    setActiveOcr(null)
    setActiveMarkKey(key)
    setSheetCollapsed(false)
    const pageNum = mark.fragments[0]?.pageNumber
    if (pageNum) setCurrentPage(pageNum)
    if (mark.rowIndex !== selected) {
      onSelect(mark.rowIndex)
    }
    if (shouldScroll && loaded) {
      scrollToMarkDom(mark, loaded, effectiveZoom)
    }
    triggerPulse(key)
  }, [effectiveZoom, loaded, onSelect, scrollToMarkDom, selected, triggerPulse])

  const stepChange = useCallback((delta: -1 | 1) => {
    if (markEntries.length === 0) return
    const currentIdx = activeMarkIndex >= 0 ? activeMarkIndex : 0
    const nextIdx = Math.max(0, Math.min(markEntries.length - 1, currentIdx + delta))
    const entry = markEntries[nextIdx]
    if (!entry) return
    activateMark(entry.mark, entry.key, true)
  }, [activateMark, activeMarkIndex, markEntries])

  const handleJumpAttention = useCallback((item: OcrAttentionItem) => {
    const targetDoc = item.side === 'old' ? result.old_document : result.new_document
    const targetOcrPage = findOcrPage(targetDoc, item.pageNumber)
    const firstReviewLine = targetOcrPage?.lines.find((line) => line.needs_review)
    setSheetCollapsed(false)
    if (item.side !== side) {
      setSide(item.side)
      setPendingJump({
        targetSide: item.side,
        changeIds: [],
        rowIndex: -1,
        pageNumber: item.pageNumber,
        ocrLineId: firstReviewLine?.id,
      })
    } else {
      if (firstReviewLine) {
        setActiveOcr({ side: item.side, pageNumber: item.pageNumber, lineId: firstReviewLine.id })
      } else {
        setActiveOcr(null)
      }
      setCurrentPage(item.pageNumber)
      scrollToPageDom(item.pageNumber)
    }
  }, [result.new_document, result.old_document, scrollToPageDom, side])

  const cropTask = useRef<RenderTask | null>(null)
  const cropSequence = useRef(0)
  const cancelCrop = useCallback(() => {
    cropSequence.current += 1
    cropTask.current?.cancel()
    cropTask.current = null
  }, [])
  const closeCrop = useCallback(() => {
    cancelCrop()
    setCropModal(null)
  }, [cancelCrop])
  useEffect(() => cancelCrop, [cancelCrop])

  // Keyboard shortcuts: j (next), k (prev), x (cross-compare), Escape (close crop modal)
  useEffect(() => {
    if (!isPdf) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && cropModal) {
        event.preventDefault()
        closeCrop()
        return
      }
      if (cropModal || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
      if (isEditableElement(event.target) || isEditableElement(document.activeElement)) return
      if (event.key === 'j' || event.key === 'J') {
        event.preventDefault()
        stepChange(1)
      } else if (event.key === 'k' || event.key === 'K') {
        event.preventDefault()
        stepChange(-1)
      } else if (event.key === 'x' || event.key === 'X') {
        event.preventDefault()
        handleCrossCompare()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [closeCrop, cropModal, handleCrossCompare, isPdf, stepChange])

  // Determine which OCR line (if any) corresponds to the active selection
  let activeOcrContext: { pageNumber: number; line: OcrLine; ocrPage: OcrPage } | null = null
  if (activeOcr && activeOcr.side === side) {
    const ocrPage = findOcrPage(source, activeOcr.pageNumber)
    const line = ocrPage?.lines.find((l) => l.id === activeOcr.lineId)
    if (ocrPage && line) activeOcrContext = { pageNumber: activeOcr.pageNumber, line, ocrPage }
  } else if (activeMark && loaded) {
    for (const fragment of activeMark.fragments) {
      const page = loaded.pages[fragment.pageNumber - 1]
      const item = page?.items[fragment.item]
      if (item?.ocrLineId) {
        const ocrPage = findOcrPage(source, fragment.pageNumber)
        const line = ocrPage?.lines.find((l) => l.id === item.ocrLineId)
        if (ocrPage && line) {
          activeOcrContext = { pageNumber: fragment.pageNumber, line, ocrPage }
          break
        }
      }
    }
  }

  // The same change's OCR line on the other version, for the two-version crop
  let cropCounterpart: CropTarget | null = null
  if (activeOcrContext && loaded && counterpartSource) {
    const ocrContext = activeOcrContext
    const otherDoc = otherSide === 'old' ? result.old_document : result.new_document
    const isSelectedLine = (target: CropTarget) => (
      target.pageNumber === ocrContext.pageNumber && target.line.id === ocrContext.line.id
    )
    const anchorCandidates = activeOcr && activeOcr.side === side
      ? markEntries
        .map(({ mark }) => mark)
        .filter((mark) => mark.fragments.some((fragment) => (
          fragment.pageNumber === ocrContext.pageNumber
          && loaded.pages[fragment.pageNumber - 1]?.items[fragment.item]?.ocrLineId === ocrContext.line.id
        )))
      : activeMark ? [activeMark] : []
    const inRow = anchorCandidates.filter((mark) => mark.rowIndex === selected)
    const anchors = inRow.length > 0 ? inRow : anchorCandidates.slice(0, 1)
    // Every change on the selected line must agree on the other version's line; otherwise the
    // region there is ambiguous and only this side is shown.
    let agreed: CropTarget | null | undefined
    for (const anchor of anchors) {
      const anchorLines = markOcrLines(anchor, loaded.pages, source, side)
      const candidate = counterpartLine(
        anchor, anchorLines, anchorLines.findIndex(isSelectedLine), counterpartSource, otherDoc, otherSide,
      )
      if (agreed === undefined) agreed = candidate
      else if (!candidate || !agreed || candidate.pageNumber !== agreed.pageNumber || candidate.line.id !== agreed.line.id) {
        agreed = null
      }
      if (agreed === null) break
    }
    cropCounterpart = agreed ?? null
  }

  const handleSaveOcrEdit = useCallback((editSide: LayoutSide, lineId: string, nextText: string) => {
    setPendingCorrections((current) => ({
      ...current,
      [editSide]: { ...current[editSide], [lineId]: nextText },
    }))
  }, [setPendingCorrections])

  const handleRevertOcrEdit = useCallback((editSide: LayoutSide, lineId: string) => {
    setPendingCorrections((current) => {
      const sideCopy = { ...current[editSide] }
      delete sideCopy[lineId]
      return { ...current, [editSide]: sideCopy }
    })
  }, [setPendingCorrections])

  const handleTriggerRecompare = useCallback(async () => {
    if (!onRecompare || pendingCount === 0 || recomparing) return
    const ok = await onRecompare(pendingCorrections)
    if (ok && !pendingEdits) {
      setPendingCorrections({ old: {}, new: {} })
    }
  }, [onRecompare, pendingCorrections, pendingCount, recomparing, pendingEdits, setPendingCorrections])

  // Opens a side's PDF for cropping: the loaded one, or a crop-only copy for the side not on screen.
  const openSidePdf = useCallback(async (target: LayoutSide): Promise<PDFDocumentProxy> => {
    const file = files?.[target]
    if (!file) throw new Error('Missing PDF file')
    const cached = cacheRef.current[target]
    if (cached?.file === file) return cached.pdf
    const existing = cropPdfsRef.current[target]
    if (existing?.file === file) return existing.task.promise
    const openPdf = await loadPdfRenderer()
    const data = await file.arrayBuffer()
    const raced = cropPdfsRef.current[target]
    if (raced?.file === file) return raced.task.promise
    if (!aliveRef.current) throw new Error('Unmounted')
    const task = openPdf(data)
    cropPdfsRef.current[target] = { file, task }
    try {
      return await task.promise
    } catch (error) {
      if (cropPdfsRef.current[target]?.task === task) delete cropPdfsRef.current[target]
      void task.destroy().catch(() => {})
      throw error
    }
  }, [files])

  // Open high-resolution cropped image for an OCR line, next to the same region of the other version
  const handleOpenCrop = useCallback(async (pageNumber: number, line: OcrLine, counterpart: CropTarget | null) => {
    cancelCrop()
    const sequence = cropSequence.current
    const isCurrent = () => cropSequence.current === sequence
    const primary: CropTarget = { side, pageNumber, line }
    const targets = counterpart
      ? [primary, counterpart].sort((a, b) => (a.side === 'old' ? 0 : 1) - (b.side === 'old' ? 0 : 1))
      : [primary]
    const pending = (target: CropTarget): CropPane => ({
      ...target, imageUrl: null, cropWidth: null, loading: true, error: null,
    })
    if (!loaded) {
      setCropModal({
        panes: targets.map((target) => ({ ...pending(target), loading: false, error: 'Trang PDF chưa sẵn sàng.' })),
      })
      return
    }
    setCropModal({ panes: targets.map(pending) })
    const update = (index: number, patch: Partial<CropPane>) => {
      if (!isCurrent()) return
      setCropModal((prev) => (prev
        ? { panes: prev.panes.map((pane, i) => (i === index ? { ...pane, ...patch } : pane)) }
        : prev))
    }

    // One render at a time, so cancelCrop() always reaches the in-flight one.
    for (const [index, target] of targets.entries()) {
      let pdf: PDFDocumentProxy
      try {
        pdf = target.side === side ? loaded.pdf : await openSidePdf(target.side)
      } catch {
        update(index, { loading: false, error: 'Không đọc được tệp PDF của bản này.' })
        continue
      }
      if (!isCurrent()) return
      try {
        const rendered = await renderOcrCrop(pdf, target, (task) => { cropTask.current = task }, isCurrent)
        if (!rendered) return
        if ('error' in rendered) update(index, { loading: false, error: rendered.error })
        else update(index, { loading: false, imageUrl: rendered.imageUrl, cropWidth: rendered.cropWidth })
      } catch {
        if (!isCurrent()) return
        update(index, { loading: false, error: 'Không cắt được vùng ảnh gốc cho dòng này.' })
      } finally {
        if (isCurrent()) cropTask.current = null
      }
    }
  }, [cancelCrop, loaded, openSidePdf, side])

  const rowMarkCount = useMemo(
    () => markEntries.filter(({ mark }) => mark.rowIndex === selected).length,
    [markEntries, selected],
  )

  const cropPair = Boolean(cropModal && cropModal.panes.length > 1)
  const cropMaxWidth = Math.max(0, ...(cropModal?.panes.map((pane) => pane.cropWidth ?? 0) ?? []))

  if (!isPdf) {
    return <Alert>Chế độ Bản gốc chỉ dùng cho hai tệp PDF.</Alert>
  }

  return (
    <div className="layout-view">
      <div className="layout-toolbar" role="toolbar" aria-label="Điều khiển Bản gốc">
        <div className="layout-toolbar-group">
          <SegmentedControl
            options={SIDES}
            value={side}
            ariaLabel="Phiên bản PDF"
            onChange={handleManualSideSwitch}
          />
          <button
            type="button"
            className="layout-tool-btn"
            onClick={handleCrossCompare}
            title="Đối chiếu vị trí tương ứng ở bản kia (phím X)"
          >
            <ArrowLeftRight size={15} aria-hidden="true" />
            <span>{side === 'new' ? 'Đối chiếu bản cũ' : 'Đối chiếu bản mới'}</span>
            <kbd className="layout-kbd" aria-hidden="true">X</kbd>
          </button>
        </div>

        <div className="layout-toolbar-group">
          <div className="layout-nav-cluster" role="group" aria-label="Chuyển thay đổi">
            <button
              type="button"
              className="layout-tool-btn is-icon"
              aria-label="Thay đổi trước"
              title="Thay đổi trước (phím K)"
              disabled={markEntries.length === 0 || activeMarkIndex <= 0}
              onClick={() => stepChange(-1)}
            >
              <ChevronLeft size={16} aria-hidden="true" />
            </button>
            <span className="layout-counter tabular" aria-label="Vị trí thay đổi">
              {markEntries.length > 0 ? `${Math.max(0, activeMarkIndex) + 1}/${markEntries.length}` : '0/0'}
            </span>
            <button
              type="button"
              className="layout-tool-btn is-icon"
              aria-label="Thay đổi sau"
              title="Thay đổi sau (phím J)"
              disabled={markEntries.length === 0 || activeMarkIndex >= markEntries.length - 1}
              onClick={() => stepChange(1)}
            >
              <ChevronRight size={16} aria-hidden="true" />
            </button>
          </div>

          <span className="layout-page-counter tabular" aria-label="Trang hiện tại">
            Trang {totalPages > 0 ? Math.min(currentPage, totalPages) : 0}/{totalPages}
          </span>
        </div>

        <div className="layout-toolbar-group">
          <label className="layout-zoom-label">
            <span>Thu phóng</span>
            <select
              value={zoomSetting === 'fit' ? 'fit' : String(zoomSetting)}
              onChange={(event) => {
                const val = event.target.value
                setZoomSetting(val === 'fit' ? 'fit' : Number(val))
              }}
            >
              <option value="fit">Vừa khung</option>
              {ZOOM_PRESETS.map((scale) => (
                <option key={scale} value={String(scale)}>{Math.round(scale * 100)}%</option>
              ))}
            </select>
          </label>

          {ocrSummary.hasOcr && (
            <label className="layout-ocr-toggle">
              <input
                type="checkbox"
                checked={showOcrReview}
                onChange={(event) => setShowOcrReview(event.target.checked)}
              />
              <span>Hiện dòng cần đối chiếu</span>
            </label>
          )}

          {pendingCount > 0 && onRecompare && (
            <button
              type="button"
              className="layout-tool-btn is-primary"
              disabled={recomparing}
              onClick={() => void handleTriggerRecompare()}
            >
              {recomparing && <LoaderCircle size={14} className="spin" aria-hidden="true" />}
              <span>Cập nhật so sánh ({pendingCount} sửa)</span>
            </button>
          )}
        </div>
      </div>

      <div className="layout-meta-bar">
        <div className="doc-diff-legend layout-legend" aria-label="Chú giải thay đổi">
          <span className="doc-legend-item is-del"><b aria-hidden="true">−</b> Xoá</span>
          <span className="doc-legend-item is-add"><b aria-hidden="true">+</b> Thêm</span>
          <span className="doc-legend-item is-replace"><b aria-hidden="true">~</b> Đổi</span>
          <span className="doc-legend-item is-moved"><b aria-hidden="true">↔</b> Chuyển</span>
          {side === 'new'
            ? <span className="doc-legend-item is-del">▾ Vị trí đã xoá</span>
            : <span className="doc-legend-item is-add">▴ Vị trí được thêm</span>}
          {ocrSummary.hasOcr && (
            <span className="doc-legend-item is-ocr-verify" title="Khung chấm tím: chữ OCR cần đối chiếu với ảnh bản gốc">
              <b aria-hidden="true">⋯</b> Cần đối chiếu bản gốc
            </span>
          )}
          {hasUncompared && (
            <span className="doc-legend-item is-uncompared" title="Trang tương ứng ở bản kia chưa đọc được chữ">
              <b aria-hidden="true">?</b> Chưa so sánh được
            </span>
          )}
        </div>
        {loaded ? (
          <p className="layout-summary" role="status">
            <span className="sr-only">Đã đánh dấu {loaded.plan.marks.length} vị trí trên trang.</span>
            {loaded.plan.unlocated > 0 && (
              <span>
                {loaded.plan.unlocated} thay đổi không định vị được trên trang; xem ở chế độ Song song
                {onSwitchToSideBySide && (
                  <>
                    {' '}
                    <button type="button" className="layout-link-btn" onClick={onSwitchToSideBySide}>
                      (Mở Song song)
                    </button>
                  </>
                )}
              </span>
            )}
          </p>
        ) : loadError ? (
          <p className="layout-summary" role="status">Không đọc được nội dung PDF.</p>
        ) : (
          <p className="layout-summary" role="status">Đang đọc chữ trên trang…</p>
        )}
      </div>

      {(attentionItems.length > 0 || unavailableSides.length > 0) && (
        <div className="layout-ocr-attention" role="region" aria-label="Trang cần xử lý">
          <span className="layout-ocr-attention-title">
            <AlertTriangle size={14} aria-hidden="true" />
            Trang cần xử lý:
          </span>
          <div className="layout-ocr-attention-list">
            {unavailableSides.map((unavailableSide) => {
              const firstFailed = ocrSummary.failedPages.find((item) => item.side === unavailableSide)
              const sideText = unavailableSide === 'old' ? 'Bản cũ' : 'Bản mới'
              return (
                <button
                  key={`unavailable-${unavailableSide}`}
                  type="button"
                  className="layout-ocr-chip is-failed"
                  title={`Chưa nhận dạng được chữ cho ${sideText.toLowerCase()}. Kết quả chưa so sánh phần này.`}
                  onClick={() => {
                    if (firstFailed) handleJumpAttention(firstFailed)
                    else if (unavailableSide !== side) handleManualSideSwitch(unavailableSide)
                  }}
                >
                  {sideText} · Chưa nhận dạng được chữ
                </button>
              )
            })}
            {attentionItems.map((item) => {
              const sideText = item.side === 'old' ? 'Bản cũ' : 'Bản mới'
              const detailText = item.kind === 'failed'
                ? 'OCR lỗi'
                : item.kind === 'timeout'
                  ? 'Quá thời gian'
                  : item.reviewCount > 0
                    ? `${item.reviewCount} dòng cần đối chiếu`
                    : 'Tin cậy thấp'
              return (
                <button
                  key={`${item.side}-${item.pageNumber}-${item.kind}`}
                  type="button"
                  className={`layout-ocr-chip${item.kind !== 'review' ? ' is-failed' : ''}`}
                  onClick={() => handleJumpAttention(item)}
                >
                  {sideText} · Trang {item.pageNumber} ({detailText})
                </button>
              )
            })}
          </div>
        </div>
      )}

      {loadError ? (
        <Alert>Không đọc được nội dung PDF.</Alert>
      ) : (
        <div className="layout-workspace" inert={recomparing}>
          <div
            className="layout-scroll"
            ref={scrollRef}
            onScroll={handleScroll}
            role="region"
            aria-label="Trang PDF"
            tabIndex={0}
          >
            {pagesList?.map(({ page_number, width, height }) => {
              const ocrPage = findOcrPage(source, page_number)
              const pageMarks = byPage.get(page_number) ?? []
              const pageEntries = markEntries.filter((e) => e.mark.fragments.some((f) => f.pageNumber === page_number))
              const pageMarkKeyMap = new Map(pageEntries.map((e) => [e.mark, e.key]))
              return (
                <div
                  className="layout-page-frame"
                  key={`${side}-${page_number}`}
                  data-page-number={page_number}
                  style={{ width: width * effectiveZoom }}
                >
                  {ocrPage && (
                    <OcrPageStatusBar
                      ocrPage={ocrPage}
                      pendingForSide={pendingCorrections[side]}
                    />
                  )}
                  <div
                    className="layout-page"
                    style={{ width: width * effectiveZoom, height: height * effectiveZoom }}
                  >
                    <span className="layout-page-badge" aria-hidden="true">
                      Trang {page_number}/{totalPages}
                    </span>
                    {canObserve && loaded && nearby.has(page_number) && (
                      <LayoutCanvas
                        key={`${side}-${page_number}-${effectiveZoom}`}
                        pdf={loaded.pdf}
                        page={loaded.pages[page_number - 1]}
                        marks={pageMarks}
                        markKeyMap={pageMarkKeyMap}
                        zoom={effectiveZoom}
                        selected={selected}
                        side={side}
                        currentMarkKey={activeOcr?.side === side ? null : activeEntry?.key ?? null}
                        pulseMarkKey={pulseMarkKey}
                        outlineRow={rowMarkCount <= 30}
                        ocrPage={ocrPage}
                        showOcrReview={showOcrReview}
                        activeOcrLineId={activeOcr?.side === side && activeOcr.pageNumber === page_number ? activeOcr.lineId : null}
                        pendingForSide={pendingCorrections[side]}
                        onActivate={(mark, key) => activateMark(mark, key, false)}
                        onSelectOcrLine={(line) => {
                          setActiveOcr({ side, pageNumber: page_number, lineId: line.id })
                          setSheetCollapsed(false)
                        }}
                      />
                    )}
                    {ocrPage && (ocrPage.status === 'failed' || ocrPage.status === 'timeout') && (
                      <div className="layout-ocr-failed-overlay" role="status">
                        <div className="layout-ocr-failed-card">
                          <strong>
                            Chưa xử lý được trang này ({ocrPage.status === 'timeout' ? 'OCR quá thời gian' : 'OCR lỗi'})
                          </strong>
                          {sanitizeOcrMessage(ocrPage.message) && <p>{sanitizeOcrMessage(ocrPage.message)}</p>}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>

          <LayoutDetailCard
            result={result}
            side={side}
            selected={selected}
            activeMark={activeOcr?.side === side ? null : activeMark}
            activeOcrContext={activeOcrContext}
            pendingForSide={pendingCorrections[side]}
            savingOcrCorrections={recomparing}
            collapsed={sheetCollapsed}
            onToggleCollapse={() => setSheetCollapsed((c) => !c)}
            onCrossCompare={handleCrossCompare}
            cropCounterpart={cropCounterpart}
            onOpenCrop={handleOpenCrop}
            onSaveOcrEdit={(lineId, text) => handleSaveOcrEdit(side, lineId, text)}
            onRevertOcrEdit={(lineId) => handleRevertOcrEdit(side, lineId)}
          />
        </div>
      )}

      {cropModal && (
        <div
          className="ocr-crop-backdrop"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeCrop()
          }}
        >
          <div
            className={`ocr-crop-dialog${cropPair ? ' is-pair' : ''}`}
            role="dialog"
            aria-modal="true"
            aria-label="Vùng ảnh gốc OCR"
          >
            <div className="ocr-crop-header">
              <h3>
                {cropPair
                  ? 'Vùng ảnh gốc · Bản cũ và bản mới'
                  : `Vùng ảnh gốc · ${sideLabel(cropModal.panes[0].side)} · Trang ${cropModal.panes[0].pageNumber}`}
              </h3>
              <button
                type="button"
                className="layout-tool-btn is-icon"
                aria-label="Đóng vùng ảnh gốc"
                onClick={closeCrop}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <div className="ocr-crop-body">
              <div className="ocr-crop-panes">
                {cropModal.panes.map((pane) => {
                  const paneTitle = `${sideLabel(pane.side)} · Trang ${pane.pageNumber}`
                  const titleId = `${cropTitleId}-${pane.side}`
                  const widthPct = cropPair && pane.cropWidth && cropMaxWidth > 0
                    ? `${(pane.cropWidth / cropMaxWidth) * 100}%`
                    : undefined
                  return (
                    <div
                      key={pane.side}
                      className="ocr-crop-pane"
                      role={cropPair ? 'group' : undefined}
                      aria-labelledby={cropPair ? titleId : undefined}
                    >
                      {cropPair && <h4 id={titleId} className="ocr-crop-pane-title">{paneTitle}</h4>}
                      <div className="ocr-crop-image-wrap">
                        {pane.loading ? (
                          <p role="status">Đang cắt vùng ảnh gốc độ phân giải cao…</p>
                        ) : pane.imageUrl ? (
                          <img
                            src={pane.imageUrl}
                            alt={cropPair
                              ? `Vùng ảnh gốc dòng OCR ${sideLabel(pane.side).toLowerCase()} trang ${pane.pageNumber}`
                              : `Vùng ảnh gốc dòng OCR trang ${pane.pageNumber}`}
                            style={widthPct ? { width: widthPct } : undefined}
                          />
                        ) : (
                          <p role="status">{pane.error ?? 'Không hiển thị được vùng ảnh gốc.'}</p>
                        )}
                      </div>
                      <div className="ocr-crop-compare">
                        <strong>
                          Chữ nhận dạng (độ tin cậy {Math.round(pane.line.confidence * 100)}%)
                        </strong>
                        <div>{pendingCorrections[pane.side][pane.line.id] ?? pane.line.text}</div>
                      </div>
                    </div>
                  )
                })}
              </div>
              {!cropPair && (
                <p className="ocr-crop-note">Không xác định được vùng tương ứng ở bản kia.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function OcrPageStatusBar({
  ocrPage,
  pendingForSide,
}: {
  ocrPage: OcrPage
  pendingForSide: Record<string, string>
}) {
  const isFailed = ocrPage.status === 'failed' || ocrPage.status === 'timeout'
  const reviewCount = ocrPage.lines.filter((line) => line.needs_review).length
  const correctionLabels = new Set(
    ocrPage.lines
      .map((line) => ocrLineCorrectionLabel(line, pendingForSide[line.id]))
      .filter((label): label is string => label !== null),
  )
  const isAmber = !isFailed && (reviewCount > 0 || ocrPage.status === 'low_confidence')
  const pct = ocrPage.mean_confidence != null ? Math.round(ocrPage.mean_confidence * 100) : null

  let statusLabel: string
  if (ocrPage.status === 'timeout') {
    statusLabel = 'OCR quá thời gian'
  } else if (ocrPage.status === 'failed') {
    statusLabel = 'OCR lỗi'
  } else if (reviewCount > 0) {
    statusLabel = `OCR · ${reviewCount} dòng cần đối chiếu${pct !== null ? ` · tin cậy ${pct}%` : ''}`
  } else if (ocrPage.status === 'low_confidence') {
    statusLabel = pct !== null ? `OCR · tin cậy ${pct}% (cần đối chiếu)` : 'OCR · cần đối chiếu'
  } else {
    statusLabel = pct !== null ? `OCR · tin cậy ${pct}%` : 'OCR'
  }

  return (
    <div
      className={`layout-ocr-page-bar${isFailed ? ' is-failed' : isAmber ? ' is-amber' : ''}`}
      data-ocr-status={ocrPage.status}
    >
      <span className="layout-ocr-page-status">
        {(isFailed || isAmber) && <AlertTriangle size={13} aria-hidden="true" />}
        <span>{statusLabel}</span>
      </span>
      {[...correctionLabels].map((label) => (
        <span key={label} className="layout-ocr-corrected-pill">{label}</span>
      ))}
    </div>
  )
}

const MAX_VISIBLE_REASONS = 3

function LayoutDetailCard({
  result,
  side,
  selected,
  activeMark,
  activeOcrContext,
  pendingForSide,
  savingOcrCorrections,
  collapsed,
  onToggleCollapse,
  onCrossCompare,
  cropCounterpart,
  onOpenCrop,
  onSaveOcrEdit,
  onRevertOcrEdit,
}: {
  result: StructuredResult
  side: LayoutSide
  selected: number
  activeMark: LayoutMark | null
  activeOcrContext: { pageNumber: number; line: OcrLine; ocrPage: OcrPage } | null
  pendingForSide: Record<string, string>
  savingOcrCorrections: boolean
  collapsed: boolean
  onToggleCollapse: () => void
  onCrossCompare: () => void
  cropCounterpart: CropTarget | null
  onOpenCrop: (pageNumber: number, line: OcrLine, counterpart: CropTarget | null) => void
  onSaveOcrEdit: (lineId: string, text: string) => void
  onRevertOcrEdit: (lineId: string) => void
}) {
  const headingId = useId()
  const [expandedText, setExpandedText] = useState(false)
  const [showAllReasons, setShowAllReasons] = useState(false)

  const rowIndex = activeMark ? activeMark.rowIndex : selected
  const row = result.alignments[rowIndex]
  const oldNodes = useMemo(() => indexNodesById(result.old_document.nodes), [result.old_document.nodes])
  const newNodes = useMemo(() => indexNodesById(result.new_document.nodes), [result.new_document.nodes])
  const oldNode = row?.old_node_id ? oldNodes.get(row.old_node_id) ?? null : null
  const newNode = row?.new_node_id ? newNodes.get(row.new_node_id) ?? null : null
  const primaryNode = side === 'new' ? (newNode ?? oldNode) : (oldNode ?? newNode)
  const primaryNodesMap = side === 'new' ? (newNode ? newNodes : oldNodes) : (oldNode ? oldNodes : newNodes)
  const clauseTitle = primaryNode && (activeMark || !activeOcrContext) ? formatNodeLocation(primaryNode, primaryNodesMap) : null

  const reviewItems = row && shouldShowRowReview(row, result)
    ? effectiveRowReviewItems(row, result)
    : []
  // OCR reasons belong to the selected change only (ocr_review.change = index in row.word_changes).
  const changeOcrItems = activeMark
    ? ocrReviewForChanges(
      result,
      activeMark.rowIndex,
      wordChangeIndices(activeMark.changeIds ?? (activeMark.changeId ? [activeMark.changeId] : []), activeMark.rowIndex),
    )
    : []
  const ocrVerifyItems = changeOcrItems.filter((item) => isOcrVerifyReason(item.reason))
  const changeFromOcr = changeOcrItems.length > 0
  const needsOcrVerify = ocrVerifyItems.length > 0
  const reasons = [
    ...[...new Set(ocrVerifyItems.map((item) => ocrReviewReasonLabel(item.reason)))],
    // Row-level reasons come from the whole clause; next to an OCR reason, say so, so that a case-only
    // OCR difference is not read as "this change is a money/date change".
    ...(row?.category === 'UNCOMPARED' ? [] : reviewItems.map(reasonLabel)
      .map((label) => (needsOcrVerify ? `Trong điều khoản: ${label.charAt(0).toLowerCase()}${label.slice(1)}` : label))),
  ].filter((label, index, list) => list.indexOf(label) === index)
  const visibleReasons = showAllReasons ? reasons : reasons.slice(0, MAX_VISIBLE_REASONS)
  const hiddenReasonCount = reasons.length - visibleReasons.length

  // Reset per-change UI state when the active mark changes
  const markIdentity = activeMark ? `${activeMark.rowIndex}:${activeMark.changeId ?? activeMark.label}` : `row:${selected}`
  const ocrIdentity = `${markIdentity}|${activeOcrContext?.line.id ?? ''}`
  const ocrOpenByDefault = activeMark ? needsOcrVerify : Boolean(activeOcrContext)
  const [prevMarkId, setPrevMarkId] = useState(markIdentity)
  const [prevOcrId, setPrevOcrId] = useState(ocrIdentity)
  const [ocrOpen, setOcrOpen] = useState(ocrOpenByDefault)
  if (prevMarkId !== markIdentity) {
    setPrevMarkId(markIdentity)
    setExpandedText(false)
    setShowAllReasons(false)
  }
  if (prevOcrId !== ocrIdentity) {
    setPrevOcrId(ocrIdentity)
    setOcrOpen(ocrOpenByDefault)
  }

  // OCR textarea draft state tied to active OCR line
  const ocrLine = activeOcrContext?.line ?? null
  const ocrLineKey = ocrLine ? `${side}:${ocrLine.id}` : ''
  const currentLineText = ocrLine ? (pendingForSide[ocrLine.id] ?? ocrLine.text) : ''
  const [draftKey, setDraftKey] = useState(ocrLineKey)
  const [draftText, setDraftText] = useState(currentLineText)
  if (draftKey !== ocrLineKey) {
    setDraftKey(ocrLineKey)
    setDraftText(currentLineText)
  }

  const hasPendingEdit = Boolean(ocrLine && Object.hasOwn(pendingForSide, ocrLine.id))
  const correctionLabel = ocrLine ? ocrLineCorrectionLabel(ocrLine, pendingForSide[ocrLine.id]) : null
  const isEdited = Boolean(ocrLine) && draftText !== currentLineText

  // Compute old/new texts for the diff preview
  const diffDisplay = useMemo(() => {
    if (!activeMark) return null
    const ownText = activeMark.text ?? ''
    const otherText = activeMark.otherText
    let oldText: string | null = null
    let newText: string | null = null
    let prefix: string | null = null

    if (activeMark.kind === 'replace') {
      oldText = side === 'new' ? otherText : ownText
      newText = side === 'new' ? ownText : otherText
    } else if (activeMark.kind === 'insert') {
      newText = ownText
      prefix = 'Văn bản được thêm'
    } else if (activeMark.kind === 'gone-insert') {
      newText = otherText
      prefix = 'Văn bản được thêm'
    } else if (activeMark.kind === 'delete') {
      oldText = ownText
      prefix = 'Văn bản đã xoá'
    } else if (activeMark.kind === 'gone-delete') {
      oldText = otherText
      prefix = 'Văn bản đã xoá'
    } else if (activeMark.kind === 'moved') {
      oldText = ownText
      newText = ownText
      prefix = 'Văn bản đã chuyển vị trí'
    } else if (activeMark.kind === 'uncompared') {
      prefix = side === 'new' ? 'Văn bản bản mới (chưa so sánh)' : 'Văn bản bản cũ (chưa so sánh)'
    }

    const plainText = activeMark.kind === 'uncompared' ? ownText : null
    const totalLen = (oldText?.length ?? 0) + (newText?.length ?? 0) + (plainText?.length ?? 0)
    const lineBreaks = ((oldText ?? '') + (newText ?? '') + (plainText ?? '')).split('\n').length - 1
    const isLong = totalLen > 220 || lineBreaks >= 5
    const segments = typeof oldText === 'string' && typeof newText === 'string'
      && oldText.length > 0 && newText.length > 0 && activeMark.kind === 'replace'
      ? diffTextParts(oldText, [newText], true)
      : null

    return { oldText, newText, plainText, prefix, isLong, segments }
  }, [activeMark, side])

  const pageNumber = activeOcrContext?.pageNumber ?? activeMark?.fragments[0]?.pageNumber ?? null
  const isUncompared = activeMark?.kind === 'uncompared' && row?.category === 'UNCOMPARED'

  return (
    <aside
      className={`layout-detail-card${collapsed ? ' is-collapsed' : ''}`}
      role="region"
      aria-labelledby={headingId}
    >
      <div className="layout-detail-header">
        <div className="layout-detail-heading">
          <h2 id={headingId} className="layout-detail-title">
            {activeOcrContext && !activeMark ? 'Chi tiết dòng OCR' : 'Chi tiết thay đổi'}
          </h2>
          {clauseTitle && <div className="detail-clause-ref" title={clauseTitle}>{clauseTitle}</div>}
        </div>
        <button
          type="button"
          className="layout-detail-collapse-btn"
          aria-expanded={!collapsed}
          onClick={onToggleCollapse}
        >
          {collapsed ? (
            <>Mở chi tiết <ChevronUp size={14} aria-hidden="true" /></>
          ) : (
            <>Thu gọn <ChevronDown size={14} aria-hidden="true" /></>
          )}
        </button>
      </div>

      <div className="layout-detail-body" key={`${side}:${ocrIdentity}`}>
        {activeMark ? (
          <>
            <div className="detail-kind-row">
              <span className={`detail-kind-badge is-${activeMark.kind}`}>
                {isUncompared && row ? uncomparedRowLabel(row) : kindDisplayLabel(activeMark.kind)}
              </span>
              {pageNumber !== null && <span className="detail-page-ref">Trang {pageNumber}</span>}
            </div>

            {diffDisplay && (
              <div className="detail-diff-box">
                <span className="detail-diff-label">
                  <span>{diffDisplay.prefix ?? 'Văn bản cũ → mới'}</span>
                  {changeFromOcr && (
                    <span className="detail-ocr-source" title="Chữ lấy từ OCR, cần đối chiếu bản gốc khi có nghi ngờ">
                      Nguồn: OCR
                    </span>
                  )}
                </span>
                <div className={`detail-diff-content${diffDisplay.isLong && !expandedText ? ' is-clamped' : ''}`}>
                  {diffDisplay.segments ? (
                    diffDisplay.segments.map((seg, i) => {
                      if (seg.kind === 'delete') {
                        return <del key={i} className="detail-diff-del">{seg.oldText}</del>
                      }
                      if (seg.kind === 'insert') {
                        return <ins key={i} className="detail-diff-ins">{seg.newText}</ins>
                      }
                      return <span key={i}>{seg.text}</span>
                    })
                  ) : diffDisplay.plainText !== null ? (
                    <span>{diffDisplay.plainText}</span>
                  ) : diffDisplay.oldText && !diffDisplay.newText ? (
                    <del className="detail-diff-del">{diffDisplay.oldText}</del>
                  ) : diffDisplay.newText && !diffDisplay.oldText ? (
                    <ins className="detail-diff-ins">{diffDisplay.newText}</ins>
                  ) : (
                    <span>{diffDisplay.newText ?? diffDisplay.oldText ?? activeMark.label}</span>
                  )}
                </div>
                {diffDisplay.isLong && (
                  <button
                    type="button"
                    className="detail-expand-btn"
                    onClick={() => setExpandedText((exp) => !exp)}
                  >
                    {expandedText ? 'Thu gọn' : 'Xem thêm'}
                  </button>
                )}
              </div>
            )}

            {isUncompared && (
              <p className="detail-uncompared-note">
                Trang tương ứng ở bản kia chưa đọc được chữ, nên chưa biết đoạn này có thay đổi hay không.
                Hãy đối chiếu trực tiếp trên bản gốc.
              </p>
            )}

            {reasons.length > 0 && (
              <div className={`detail-review-box${needsOcrVerify ? ' has-ocr-verify' : ''}`}>
                <strong>{needsOcrVerify ? 'Cần đối chiếu bản gốc' : 'Vì sao cần xem'}</strong>
                <ul>
                  {visibleReasons.map((label) => <li key={label}>{label}</li>)}
                </ul>
                {(hiddenReasonCount > 0 || showAllReasons) && reasons.length > MAX_VISIBLE_REASONS && (
                  <button
                    type="button"
                    className="detail-expand-btn"
                    aria-expanded={showAllReasons}
                    onClick={() => setShowAllReasons((value) => !value)}
                  >
                    {showAllReasons ? 'Thu gọn' : `Xem thêm (${hiddenReasonCount})`}
                  </button>
                )}
              </div>
            )}

            <div className="detail-actions">
              <button
                type="button"
                className="layout-tool-btn"
                onClick={onCrossCompare}
              >
                <ArrowLeftRight size={14} aria-hidden="true" />
                <span>{side === 'new' ? 'Xem vị trí ở bản cũ' : 'Xem vị trí ở bản mới'}</span>
              </button>
            </div>
          </>
        ) : !ocrLine ? (
          <p className="detail-empty">Chọn một thay đổi trên trang hoặc trong cây điều khoản để xem chi tiết.</p>
        ) : null}

        {ocrLine && activeOcrContext && (
          <details
            className={`detail-ocr-box${needsOcrVerify || (!activeMark && ocrLine.needs_review && !correctionLabel) ? ' needs-verify' : ''}`}
            data-ocr-line-id={ocrLine.id}
            open={ocrOpen}
            onToggle={(event) => setOcrOpen((event.currentTarget as HTMLDetailsElement).open)}
          >
            <summary className="detail-ocr-head">
              <span>Chữ OCR · tin cậy {Math.round(ocrLine.confidence * 100)}%</span>
              <span className="detail-ocr-head-pills">
                {correctionLabel && <span className="layout-ocr-corrected-pill">{correctionLabel}</span>}
                {ocrLine.needs_review && !correctionLabel && (
                  <span className="ocr-review-pill is-compact">Cần đối chiếu bản gốc</span>
                )}
              </span>
            </summary>

            {ocrLine.ocr_text && ocrLine.ocr_text !== ocrLine.text && (
              <p className="detail-ocr-original">OCR gốc: {ocrLine.ocr_text}</p>
            )}
            {ocrLine.cross_checked && (
              <p className="detail-ocr-original" data-testid="ocr-cross-checked">
                Đã đối chiếu ảnh hai bản: OCR đọc hai bản khác nhau ở dòng này; đọc lại cùng vùng ảnh ở cả hai bản
                ủng hộ một trong hai cách đọc, nên dòng này dùng cách đọc đó. Cách đọc ban đầu ở trên. Nếu nghi ngờ,
                hãy mở ảnh gốc để kiểm tra.
              </p>
            )}
            {ocrLine.second_reading && ocrLine.second_reading !== ocrLine.text && (
              <p className="detail-ocr-original">Lần đọc lại cho ra: {ocrLine.second_reading}</p>
            )}

            <div>
              <button
                type="button"
                className="layout-tool-btn"
                onClick={() => onOpenCrop(activeOcrContext.pageNumber, ocrLine, cropCounterpart)}
              >
                <ImageIcon size={14} aria-hidden="true" />
                <span>{cropCounterpart ? 'Mở vùng ảnh hai bản' : 'Mở vùng ảnh gốc'}</span>
              </button>
            </div>

            {ocrLine.cell_boxes?.length === draftText.split('\t').length ? (
              <fieldset className="detail-ocr-cell-fields">
                <legend>Sửa chữ theo ô</legend>
                {draftText.split('\t').map((cell, index) => (
                  <label className="detail-ocr-edit-label" key={index}>
                    <span>Cột {index + 1}</span>
                    <input
                      className="detail-ocr-cell-input"
                      value={cell}
                      onChange={(event) => {
                        const cells = draftText.split('\t')
                        cells[index] = event.target.value.replace(/[\t\r\n]/gu, ' ')
                        setDraftText(cells.join('\t'))
                      }}
                    />
                  </label>
                ))}
              </fieldset>
            ) : (
              <label className="detail-ocr-edit-label">
                <span>Sửa chữ nhận dạng</span>
                <textarea
                  className="detail-ocr-textarea"
                  aria-label="Sửa chữ nhận dạng"
                  value={draftText}
                  onChange={(event) => setDraftText(event.target.value)}
                />
              </label>
            )}

            <div className="detail-ocr-actions">
              {isEdited ? (
                <>
                  <button
                    type="button"
                    className="layout-tool-btn is-primary"
                    disabled={savingOcrCorrections}
                    onClick={() => onSaveOcrEdit(ocrLine.id, draftText)}
                  >
                    Lưu sửa
                  </button>
                  <button
                    type="button"
                    className="layout-tool-btn"
                    onClick={() => setDraftText(currentLineText)}
                  >
                    Bỏ thay đổi
                  </button>
                </>
              ) : !correctionLabel ? (
                <button
                  type="button"
                  className="layout-tool-btn"
                  disabled={savingOcrCorrections}
                  title="Chữ nhận dạng khớp ảnh bản gốc: đánh dấu là đúng, không cần sửa"
                  onClick={() => onSaveOcrEdit(ocrLine.id, ocrLine.text)}
                >
                  <Check size={14} aria-hidden="true" />
                  <span>Xác nhận đúng</span>
                </button>
              ) : null}
              {hasPendingEdit && !isEdited && (
                <button
                  type="button"
                  className="layout-tool-btn"
                  disabled={savingOcrCorrections}
                  onClick={() => {
                    onRevertOcrEdit(ocrLine.id)
                    setDraftText(ocrLine.text)
                  }}
                >
                  Hoàn tác
                </button>
              )}
            </div>
          </details>
        )}
      </div>
    </aside>
  )
}

let measureContext: CanvasRenderingContext2D | null | undefined

function positionFragment(fragment: PageFragment, page: PdfTextPage, viewport: PdfTextPage['viewport']) {
  const item = page.items[fragment.item]
  if (measureContext === undefined) measureContext = document.createElement('canvas').getContext('2d')
  const ctx = measureContext
  if (ctx) {
    const family = item.fontName ? page.styles[item.fontName]?.fontFamily : undefined
    ctx.font = '100px ' + (family ?? 'serif')
  }
  const measure = ctx ? (text: string) => ctx.measureText(text).width : undefined
  const [pdfX0, pdfY0, pdfX1, pdfY1] = fragmentRect(item, fragment.start, fragment.end, measure)
  const [x0, y0] = viewport.convertToViewportPoint(pdfX0, pdfY0)
  const [x1, y1] = viewport.convertToViewportPoint(pdfX1, pdfY1)
  return {
    left: Math.min(x0, x1),
    top: Math.min(y0, y1),
    width: Math.abs(x1 - x0),
    height: Math.abs(y1 - y0),
  }
}

function otherTextLabel(mark: LayoutMark, side: LayoutSide) {
  if (!mark.otherText) return mark.label
  if (mark.kind === 'gone-delete') return 'Văn bản đã xoá: ' + mark.otherText
  if (mark.kind === 'gone-insert') return 'Văn bản được thêm: ' + mark.otherText
  return (side === 'new' ? 'Bản cũ: ' : 'Bản mới: ') + mark.otherText
}

interface ChangeBarGroup {
  top: number
  bottom: number
  mark: LayoutMark
  key: string
  isActive: boolean
}

function LayoutCanvas({
  pdf,
  page,
  marks,
  markKeyMap,
  zoom,
  selected,
  side,
  currentMarkKey,
  pulseMarkKey,
  outlineRow,
  ocrPage,
  showOcrReview,
  activeOcrLineId,
  pendingForSide,
  onActivate,
  onSelectOcrLine,
}: {
  pdf: PDFDocumentProxy
  page: PdfTextPage
  marks: MarkFragment[]
  markKeyMap: Map<LayoutMark, string>
  zoom: number
  selected: number
  side: LayoutSide
  currentMarkKey: string | null
  pulseMarkKey: string | null
  outlineRow: boolean
  ocrPage?: OcrPage
  showOcrReview: boolean
  activeOcrLineId: string | null
  pendingForSide: Record<string, string>
  onActivate: (mark: LayoutMark, key: string) => void
  onSelectOcrLine: (line: OcrLine) => void
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [viewport, setViewport] = useState<PdfTextPage['viewport'] | 'error' | null>(null)
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    let active = true
    let pdfPage: PDFPageProxy | undefined
    let task: RenderTask | undefined

    async function paint(canvasEl: HTMLCanvasElement) {
      pdfPage = await pdf.getPage(page.pageNumber)
      if (!active) return
      const view = pdfPage.getViewport({ scale: zoom })
      task = renderPdfPage(pdfPage, canvasEl, view)
      await task.promise
      if (active) setViewport(view)
    }

    void paint(canvas).catch(() => {
      if (active) setViewport('error')
    })
    return () => {
      active = false
      task?.cancel()
      pdfPage?.cleanup()
      canvas.width = 0
      canvas.height = 0
    }
  }, [pdf, page.pageNumber, zoom])

  const positioned = useMemo(() => {
    if (!viewport || viewport === 'error') return []
    return marks.map(({ mark, fragment }) => ({
      mark,
      key: markKeyMap.get(mark) ?? `${side}:${mark.rowIndex}`,
      caret: fragment.start === fragment.end,
      rect: positionFragment(fragment, page, viewport),
    }))
  }, [markKeyMap, marks, page, side, viewport])

  // Word-style clickable margin change bars grouped by line band
  const changeBars = useMemo<ChangeBarGroup[]>(() => {
    const sorted = [...positioned].sort((a, b) => a.rect.top - b.rect.top)
    const groups: ChangeBarGroup[] = []
    for (const item of sorted) {
      const top = item.rect.top
      const bottom = item.rect.top + Math.max(item.rect.height, 12)
      const isActive = item.key === currentMarkKey || item.mark.rowIndex === selected
      const last = groups.at(-1)
      if (last && top <= last.bottom + 4) {
        last.bottom = Math.max(last.bottom, bottom)
        if (isActive && !last.isActive) {
          last.mark = item.mark
          last.key = item.key
          last.isActive = true
        }
      } else {
        groups.push({ top, bottom, mark: item.mark, key: item.key, isActive })
      }
    }
    return groups
  }, [currentMarkKey, positioned, selected])

  // OCR needs_review (and corrected) line overlays
  const ocrLineBoxes = useMemo(() => {
    if (!showOcrReview || !ocrPage || !viewport || viewport === 'error') return []
    return ocrPage.lines
      .filter((line) => line.needs_review || line.corrected || Object.hasOwn(pendingForSide, line.id))
      .map((line) => ({
        line,
        rect: ocrLineRect(line.bbox, page.view, viewport),
        correctionLabel: ocrLineCorrectionLabel(line, pendingForSide[line.id]),
      }))
  }, [ocrPage, page.view, pendingForSide, showOcrReview, viewport])

  if (viewport === 'error') return <Alert>Không hiển thị được trang PDF.</Alert>
  return (
    <>
      <canvas ref={canvasRef} aria-label={'PDF · Trang ' + page.pageNumber} />

      {changeBars.map((bar, index) => (
        <button
          key={`bar-${index}`}
          type="button"
          className={`layout-change-bar is-${bar.mark.kind}${bar.isActive ? ' is-active' : ''}`}
          style={{ top: bar.top, height: Math.max(12, bar.bottom - bar.top) }}
          aria-label={`Thanh đánh dấu lề: ${bar.mark.label}`}
          title={bar.mark.label}
          onClick={() => onActivate(bar.mark, bar.key)}
        />
      ))}

      {ocrLineBoxes.map(({ line, rect, correctionLabel }) => {
        const isCorrected = correctionLabel !== null
        return (
        <button
          key={`ocr-${line.id}`}
          type="button"
          className={`layout-ocr-line${isCorrected ? ' is-corrected' : ''}${activeOcrLineId === line.id ? ' is-active' : ''}`}
          style={rect}
          aria-label={`${correctionLabel ?? 'Dòng OCR cần đối chiếu'} (${Math.round(line.confidence * 100)}%): ${line.text}`}
          aria-pressed={activeOcrLineId === line.id}
          title={`OCR · tin cậy ${Math.round(line.confidence * 100)}% · ${correctionLabel ?? 'Cần đối chiếu bản gốc'}`}
          onClick={() => onSelectOcrLine(line)}
        />
        )
      })}

      {positioned.map(({ mark, key, caret, rect }, index) => {
        const isCurrent = key === currentMarkKey
        const isRowFocus = outlineRow && selected === mark.rowIndex
        const isPulse = key === pulseMarkKey
        return (
          <button
            key={index}
            type="button"
            className={
              `layout-mark is-${mark.kind}`
              + (caret ? ' layout-caret' : '')
              + (isCurrent ? ' is-current' : '')
              + (isRowFocus ? ' is-row-focus' : '')
              + (isPulse ? ' is-pulse' : '')
            }
            style={caret ? { left: rect.left, top: rect.top, height: Math.max(rect.height, 12) } : rect}
            aria-label={mark.label}
            aria-pressed={selected === mark.rowIndex}
            title={otherTextLabel(mark, side)}
            onClick={() => onActivate(mark, key)}
          >
            {caret && (
              <span className="layout-caret-badge" aria-hidden="true">
                {mark.kind === 'gone-delete' ? '▾' : '▴'}
              </span>
            )}
          </button>
        )
      })}
    </>
  )
}
