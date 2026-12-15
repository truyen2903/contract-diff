import { useEffect, useMemo, useRef, useState } from 'react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist'
import {
  collectSideChanges, fragmentRect, locateChanges,
  type LayoutMark, type LayoutPlan, type LayoutSide, type PageFragment, type PageText,
} from '../layoutMarks'
import { smoothScrollBehavior } from '../motion'
import type { OverlayFiles } from '../overlay'
import { loadPdfRenderer, renderPdfPage } from '../pdfRendering'
import type { StructuredResult } from '../types'
import { SegmentedControl } from './SegmentedControl'
import { Alert } from './ui'
import './LayoutView.css'

const SIDES = [
  { value: 'old', label: 'Bản cũ' },
  { value: 'new', label: 'Bản mới' },
] as const
const ZOOM_LEVELS = [0.5, 0.75, 1, 1.25, 1.5, 2]

interface Props {
  result: StructuredResult
  files: OverlayFiles | null
  selected: number
  onSelect: (index: number) => void
}

type PdfText = Awaited<ReturnType<PDFPageProxy['getTextContent']>>
type TextItem = Extract<PdfText['items'][number], { str: string }>

interface PdfTextPage extends PageText {
  items: TextItem[]
  styles: PdfText['styles']
  viewport: ReturnType<PDFPageProxy['getViewport']>
}

interface MarkFragment {
  mark: LayoutMark
  fragment: PageFragment
}

interface LoadedLayout {
  pdf: PDFDocumentProxy
  pages: PdfTextPage[]
  plan: LayoutPlan
}

export default function LayoutView({ result, files, selected, onSelect }: Props) {
  const [side, setSide] = useState<LayoutSide>('new')
  const [zoom, setZoom] = useState(1)
  const [textCache] = useState(() => new WeakMap<File, PdfTextPage[]>())
  if (!files || result.old_document.source_type !== 'PDF_DIGITAL' || result.new_document.source_type !== 'PDF_DIGITAL') {
    return <Alert>Chế độ Bản gốc chỉ dùng cho hai tệp PDF.</Alert>
  }
  return (
    <div className="layout-view">
      <div className="layout-controls">
        <SegmentedControl options={SIDES} value={side} ariaLabel="Phiên bản PDF" onChange={setSide} />
        <label>Thu phóng
          <select value={zoom} onChange={(event) => setZoom(Number(event.target.value))}>
            {ZOOM_LEVELS.map((scale) => <option key={scale} value={scale}>{scale * 100}%</option>)}
          </select>
        </label>
      </div>
      <div className="doc-diff-legend layout-legend" aria-label="Chú giải thay đổi">
        <span className="doc-legend-item is-del"><b aria-hidden="true">−</b> Xoá</span>
        <span className="doc-legend-item is-add"><b aria-hidden="true">+</b> Thêm</span>
        <span className="doc-legend-item is-replace"><b aria-hidden="true">~</b> Đổi</span>
        <span className="doc-legend-item is-moved"><b aria-hidden="true">↔</b> Chuyển</span>
        {side === 'new'
          ? <span className="doc-legend-item is-del">▾ Vị trí đã xoá</span>
          : <span className="doc-legend-item is-add">▴ Vị trí được thêm</span>}
      </div>
      <LayoutDocument key={side} file={files[side]} side={side} result={result} textCache={textCache}
        zoom={zoom} selected={selected} onSelect={onSelect} />
    </div>
  )
}

function LayoutDocument({ file, side, result, textCache, zoom, selected, onSelect }: Omit<Props, 'files'> & {
  file: File
  side: LayoutSide
  textCache: WeakMap<File, PdfTextPage[]>
  zoom: number
}) {
  const source = side === 'old' ? result.old_document : result.new_document
  const [loaded, setLoaded] = useState<LoadedLayout | 'error' | null>(null)
  useEffect(() => {
    let active = true
    let task: PDFDocumentLoadingTask | undefined

    async function readDocument() {
      const openPdf = await loadPdfRenderer()
      if (!active) return
      const data = await file.arrayBuffer()
      if (!active) return
      task = openPdf(data)
      const pdf = await task.promise
      if (!active) return

      const pages = textCache.get(file) ?? []
      textCache.set(file, pages)
      for (let pageNumber = pages.length + 1; pageNumber <= pdf.numPages; pageNumber += 1) {
        const page = await pdf.getPage(pageNumber)
        if (!active) return
        const { items, styles } = await page.getTextContent()
        if (!active) return
        pages.push({
          pageNumber, items: items.filter((item): item is TextItem => 'str' in item), styles,
          viewport: page.getViewport({ scale: 1 }),
        })
      }
      const changes = collectSideChanges(result, side)
      const plan = locateChanges(source.nodes, pages, changes)
      setLoaded({ pdf, pages, plan })
    }

    function dispose() {
      active = false
      const currentTask = task
      task = undefined
      if (currentTask) void currentTask.destroy().catch(() => {})
    }

    void readDocument().catch(() => {
      if (active) setLoaded('error')
      dispose()
    })
    return dispose
  }, [file, result, side, source.nodes, textCache])

  if (loaded === 'error') return <Alert>Không đọc được nội dung PDF.</Alert>
  return <LayoutPages source={source} loaded={loaded} zoom={zoom} selected={selected} onSelect={onSelect} />
}

function LayoutPages({ source, loaded, zoom, selected, onSelect }: {
  source: StructuredResult['old_document']
  loaded: LoadedLayout | null
  zoom: number
  selected: number
  onSelect: Props['onSelect']
}) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [nearby, setNearby] = useState<Set<number>>(() => new Set())
  const [detail, setDetail] = useState<LayoutMark | null>(null)
  const rowMarkCount = useMemo(
    () => (loaded?.plan.marks ?? []).filter((mark) => mark.rowIndex === selected).length,
    [loaded, selected],
  )
  const byPage = useMemo(() => {
    const fragments = new Map<number, MarkFragment[]>()
    for (const mark of loaded?.plan.marks ?? []) {
      for (const fragment of mark.fragments) {
        const group = fragments.get(fragment.pageNumber)
        if (group) group.push({ mark, fragment })
        else fragments.set(fragment.pageNumber, [{ mark, fragment }])
      }
    }
    return fragments
  }, [loaded])

  const canObserve = typeof IntersectionObserver !== 'undefined'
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
  }, [canObserve, loaded])

  useEffect(() => {
    const root = scrollRef.current
    if (!canObserve || !loaded || !root?.scrollTo) return
    for (const page of loaded.pages) {
      const first = byPage.get(page.pageNumber)?.find(({ mark }) => mark.rowIndex === selected)
      if (!first) continue
      const box = root.querySelector<HTMLElement>(`[data-page-number="${page.pageNumber}"]`)
      if (!box) return
      // The page can be outside the observer's range. Use its text and viewport before a canvas exists.
      const rect = positionFragment(first.fragment, page, page.viewport)
      root.scrollTo({
        top: box.offsetTop + rect.top * zoom - root.clientHeight / 2,
        left: box.offsetLeft + rect.left * zoom - root.clientWidth / 2,
        behavior: smoothScrollBehavior(),
      })
      return
    }
  }, [byPage, canObserve, loaded, selected, zoom])

  const dimensions = loaded?.pages.map(({ pageNumber, viewport }) => ({
    page_number: pageNumber, width: viewport.width, height: viewport.height,
  }))
  const pages = canObserve ? dimensions ?? source.page_dimensions : source.page_dimensions ?? dimensions

  return (
    <>
      {loaded ? (
        <p className="layout-summary" role="status">
          <span>{loaded.plan.marks.length} thay đổi được đánh dấu.</span>
          {loaded.plan.unlocated > 0 && (
            <span>{loaded.plan.unlocated} thay đổi không định vị được trên trang; xem ở chế độ Toàn văn.</span>
          )}
        </p>
      ) : <p className="layout-summary" role="status">Đang đọc chữ trên trang…</p>}
      {detail?.rowIndex === selected && (detail.otherText || detail.kind !== 'moved') && (
        <p className="layout-detail" role="status">{otherTextLabel(detail, source.side)}</p>
      )}
      <div className="layout-scroll" ref={scrollRef} role="region" aria-label="Trang PDF" tabIndex={0}>
        {pages?.map(({ page_number, width, height }) => (
          <div className="layout-page" key={page_number} data-page-number={page_number}
            style={{ width: width * zoom, height: height * zoom }}>
            {canObserve && loaded && nearby.has(page_number) && (
              <LayoutCanvas key={zoom} pdf={loaded.pdf} page={loaded.pages[page_number - 1]}
                marks={byPage.get(page_number) ?? []} zoom={zoom} selected={selected} side={source.side}
                current={detail} outlineRow={rowMarkCount <= 30}
                onActivate={(mark) => {
                  setDetail(mark)
                  onSelect(mark.rowIndex)
                }} />
            )}
          </div>
        ))}
      </div>
    </>
  )
}

let measureContext: CanvasRenderingContext2D | null | undefined

function positionFragment(fragment: PageFragment, page: PdfTextPage, viewport: PdfTextPage['viewport']) {
  const item = page.items[fragment.item]
  if (measureContext === undefined) measureContext = document.createElement('canvas').getContext('2d')
  const ctx = measureContext
  if (ctx) ctx.font = '100px ' + (page.styles[item.fontName]?.fontFamily ?? 'serif')
  const measure = ctx ? (text: string) => ctx.measureText(text).width : undefined
  const [pdfX0, pdfY0, pdfX1, pdfY1] = fragmentRect(item, fragment.start, fragment.end, measure)
  // pdf.js 6 exposes point conversion. The default viewport only rotates in quarter turns.
  const [x0, y0] = viewport.convertToViewportPoint(pdfX0, pdfY0)
  const [x1, y1] = viewport.convertToViewportPoint(pdfX1, pdfY1)
  return {
    left: Math.min(x0, x1), top: Math.min(y0, y1),
    width: Math.abs(x1 - x0), height: Math.abs(y1 - y0),
  }
}

function otherTextLabel(mark: LayoutMark, side: LayoutSide) {
  if (!mark.otherText) return mark.label
  if (mark.kind === 'gone-delete') return 'Văn bản đã xoá: ' + mark.otherText
  if (mark.kind === 'gone-insert') return 'Văn bản được thêm: ' + mark.otherText
  return (side === 'new' ? 'Bản cũ: ' : 'Bản mới: ') + mark.otherText
}

function LayoutCanvas({ pdf, page, marks, zoom, selected, side, current, outlineRow, onActivate }: {
  pdf: PDFDocumentProxy
  page: PdfTextPage
  marks: MarkFragment[]
  zoom: number
  selected: number
  side: LayoutSide
  current: LayoutMark | null
  outlineRow: boolean
  onActivate: (mark: LayoutMark) => void
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [viewport, setViewport] = useState<PdfTextPage['viewport'] | 'error' | null>(null)
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    let active = true
    let pdfPage: PDFPageProxy | undefined
    let task: RenderTask | undefined

    async function paint(canvas: HTMLCanvasElement) {
      pdfPage = await pdf.getPage(page.pageNumber)
      if (!active) return
      const view = pdfPage.getViewport({ scale: zoom })
      task = renderPdfPage(pdfPage, canvas, view)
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
      mark, caret: fragment.start === fragment.end, rect: positionFragment(fragment, page, viewport),
    }))
  }, [marks, page, viewport])

  if (viewport === 'error') return <Alert>Không hiển thị được trang PDF.</Alert>
  return (
    <>
      <canvas ref={canvasRef} aria-label={'PDF · Trang ' + page.pageNumber} />
      {positioned.map(({ mark, caret, rect }, index) => (
        <button key={index} type="button"
          className={'layout-mark is-' + mark.kind + (caret ? ' layout-caret' : '')
            + (mark === current ? ' is-current' : '') + (outlineRow && selected === mark.rowIndex ? ' is-row-focus' : '')}
          style={caret ? { left: rect.left, top: rect.top, height: Math.max(rect.height, 12) } : rect}
          aria-label={mark.label} aria-pressed={selected === mark.rowIndex} title={otherTextLabel(mark, side)}
          onClick={() => onActivate(mark)}>
          {caret && <span aria-hidden="true">{mark.kind === 'gone-delete' ? '▾' : '▴'}</span>}
        </button>
      ))}
    </>
  )
}
