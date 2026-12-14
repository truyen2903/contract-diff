import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import type { getDocument, PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import {
  makeOverlayPlan, matchesPdfPage, OVERLAY_WARNING, projectBox,
  type OverlayFiles, type OverlayMark, type OverlayPlan, type OverlaySide,
} from '../overlay'
import { OCR_OVERLAY_REFUSAL } from '../ocr'
import { indexOcrSources } from '../semanticStage'
import type { PageDimensions, StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'
import { SegmentedControl } from './SegmentedControl'
import { Alert, Button } from './ui'
import './OverlayView.css'

// The renderer's optional font, CMap and decoder lookups can only address bundled assets.
const PDF_ASSETS = import.meta.glob<string>(
  '/node_modules/pdfjs-dist/{cmaps/*.bcmap,standard_fonts/*.{pfb,ttf},wasm/{openjpeg,jbig2}.wasm}',
  { eager: true, import: 'default', query: '?url&no-inline' },
)
const ASSET_DIR: Record<string, string> = {
  cMapUrl: 'cmaps', standardFontDataUrl: 'standard_fonts', wasmUrl: 'wasm',
}

class LocalPdfAssets {
  async fetch({ kind, filename }: { kind: string; filename: string }) {
    const path = '/node_modules/pdfjs-dist/' + ASSET_DIR[kind] + '/' + filename
    if (!Object.hasOwn(PDF_ASSETS, path)) throw new Error('Missing bundled PDF asset')
    const response = await fetch(PDF_ASSETS[path])
    if (!response.ok) throw new Error('Could not read bundled PDF asset')
    return new Uint8Array(await response.arrayBuffer())
  }
}

const SIDES = [
  { value: 'old', label: 'Bản cũ' },
  { value: 'new', label: 'Bản mới' },
] as const

interface Props {
  result: StructuredResult
  files: OverlayFiles | null
  selected: number
  onSelect: (index: number) => void
}

export default function OverlayView({ result, files, selected, onSelect }: Props) {
  const plan = useMemo(() => result.scan_ocr ? OCR_OVERLAY_REFUSAL : makeOverlayPlan(result, files), [result, files])
  if (!files || typeof plan === 'string') {
    return <Alert>{typeof plan === 'string' ? plan : OVERLAY_WARNING.pdfOnly}</Alert>
  }
  return <VerifiedOverlay files={files} plan={plan} result={result} selected={selected} onSelect={onSelect} />
}

function VerifiedOverlay({ files, plan, result, selected, onSelect }: {
  files: OverlayFiles
  plan: OverlayPlan
  result: StructuredResult
  selected: number
  onSelect: Props['onSelect']
}) {
  const [loaded, setLoaded] = useState<Record<OverlaySide, PDFDocumentProxy> | string | null>(null)
  useEffect(() => {
    let active = true
    const tasks: PDFDocumentLoadingTask[] = []

    async function load(side: OverlaySide, openPdf: typeof getDocument) {
      const data = await files[side].arrayBuffer()
      if (!active) return
      const task = openPdf({
        data, BinaryDataFactory: LocalPdfAssets, useWorkerFetch: false,
        stopAtErrors: true, canvasMaxAreaInBytes: 16 * 1024 * 1024,
      })
      tasks.push(task)
      const pdf = await task.promise
      const pages = plan.pages[side]
      if (pdf.numPages !== pages.length) throw new Error(OVERLAY_WARNING.count)
      // Inspect every page frame before rendering; no other page is rasterized.
      for (const expected of pages) {
        if (!active) return
        const page = await pdf.getPage(expected.page_number)
        if (!matchesPdfPage(expected, page.view, page.rotate)) throw new Error(OVERLAY_WARNING.size)
      }
      return pdf
    }

    // Sequential opening keeps the PDF bytes and lifecycle tied to the matching version.
    async function verify() {
      const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist/legacy/build/pdf.mjs')
      if (!active) return
      GlobalWorkerOptions.workerSrc = workerUrl
      const old = await load('old', getDocument)
      if (!active) return
      const next = await load('new', getDocument)
      if (active && old && next) setLoaded({ old, new: next })
    }
    void verify().catch((error: unknown) => {
      if (!active) return
      const message = error instanceof Error ? error.message : ''
      setLoaded(message === OVERLAY_WARNING.count || message === OVERLAY_WARNING.size ? message : OVERLAY_WARNING.render)
      dispose()
    })

    function dispose() {
      active = false
      for (const task of tasks.splice(0)) void task.destroy().catch(() => {})
    }
    return dispose
  }, [files, plan])

  if (typeof loaded === 'string') return <Alert>{loaded}</Alert>
  if (!loaded) return <p role="status" className="overlay-status">Đang kiểm tra PDF…</p>
  return <OverlayControls documents={loaded} plan={plan} result={result} selected={selected} onSelect={onSelect} />
}

function OverlayControls({ documents, plan, result, selected, onSelect }: {
  documents: Record<OverlaySide, PDFDocumentProxy>
  plan: OverlayPlan
  result: StructuredResult
  selected: number
  onSelect: Props['onSelect']
}) {
  const [zoom, setZoom] = useState(1)
  const [opacity, setOpacity] = useState(35)
  const [navigation, setNavigation] = useState(() => {
    const side: OverlaySide = !plan.locations.old.has(selected) && plan.locations.new.has(selected) ? 'new' : 'old'
    return { side, page: plan.locations[side].get(selected)?.[0] ?? 1, index: selected }
  })
  const { side, page } = navigation
  if (navigation.index !== selected) {
    const targetSide = plan.locations[side].has(selected) ? side : side === 'old' ? 'new' : 'old'
    const targetPage = plan.locations[targetSide].get(selected)?.[0]
    setNavigation({ side: targetPage ? targetSide : side, page: targetPage ?? page, index: selected })
  }
  const count = plan.pages[side].length
  const { oldOcrPages, newOcrPages, rowUsesOcr } = useMemo(() => indexOcrSources(result), [result])
  const marks = plan.marks[side].get(page) ?? []
  const usesOcr = (side === 'old' ? oldOcrPages : newOcrPages).has(page)
    || marks.some(({ index }) => rowUsesOcr(result.alignments[index]))
  const changePage = (next: number) => setNavigation({ ...navigation, page: next })

  return (
    <div className="overlay-view">
      <div className="overlay-controls">
        <SegmentedControl options={SIDES} value={side} ariaLabel="Phiên bản PDF" onChange={(next) => {
          const pages = plan.locations[next].get(selected)
          const paired = plan.locations[side].get(selected)
          const target = paired?.includes(page) && pages && !pages.includes(page) ? pages[0] : page
          setNavigation({ ...navigation, side: next, page: target })
        }} />
        <div className="overlay-pagination" aria-label="Trang PDF">
          <Button type="button" variant="ghost" aria-label="Trang trước" disabled={page === 1}
            onClick={() => changePage(page - 1)}>‹</Button>
          <span aria-live="polite">{page} / {count}</span>
          <Button type="button" variant="ghost" aria-label="Trang sau" disabled={page === count}
            onClick={() => changePage(page + 1)}>›</Button>
        </div>
        {usesOcr && <OcrBadge />}
        <label>Thu phóng
          <select value={zoom} onChange={(event) => setZoom(Number(event.target.value))}>
            {[0.5, 0.75, 1, 1.25, 1.5, 2].map((scale) => <option key={scale} value={scale}>{scale * 100}%</option>)}
          </select>
        </label>
        <label>Độ đậm
          <input type="range" min="0" max="100" value={opacity} onChange={(event) => setOpacity(Number(event.target.value))} />
        </label>
      </div>
      <OverlayPage
        key={side + '/' + page + '/' + zoom}
        document={documents[side]}
        dimensions={plan.pages[side][page - 1]}
        marks={marks}
        selected={selected}
        onSelect={(index) => {
          setNavigation({ ...navigation, index })
          onSelect(index)
        }}
        zoom={zoom}
        opacity={opacity / 100}
      />
    </div>
  )
}

const MAX_CANVAS_PIXELS = 4 * 1024 * 1024
const MAX_CANVAS_EDGE = 4096

function OverlayPage({ document, dimensions, marks, selected, onSelect, zoom, opacity }: {
  document: PDFDocumentProxy
  dimensions: PageDimensions
  marks: OverlayMark[]
  selected: number
  onSelect: Props['onSelect']
  zoom: number
  opacity: number
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [viewport, setViewport] = useState<{ width: number; height: number } | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    let active = true
    let renderTask: RenderTask | undefined
    let page: PDFPageProxy | undefined
    async function renderPage(canvas: HTMLCanvasElement) {
      page = await document.getPage(dimensions.page_number)
      if (!active) return
      const viewport = page.getViewport({ scale: zoom })
      const { width, height } = viewport
      if (![width, height].every((size) => Number.isFinite(size) && size > 0)) throw new Error('Invalid page viewport')
      const scale = Math.min(
        window.devicePixelRatio || 1, MAX_CANVAS_EDGE / width, MAX_CANVAS_EDGE / height,
        Math.sqrt(MAX_CANVAS_PIXELS / width / height),
      )
      canvas.width = Math.max(1, Math.floor(width * scale))
      canvas.height = Math.max(1, Math.floor(height * scale))
      renderTask = page.render({
        canvas, viewport, transform: [canvas.width / width, 0, 0, canvas.height / height, 0, 0],
      })
      await renderTask.promise
      if (active) setViewport(viewport)
    }
    void renderPage(canvas).catch(() => {
      if (active) setFailed(true)
    })
    return () => {
      active = false
      renderTask?.cancel()
      page?.cleanup()
      canvas.width = 0
      canvas.height = 0
    }
  }, [document, dimensions, zoom])

  if (failed) return <Alert>{OVERLAY_WARNING.render}</Alert>
  return (
    <>
      {!viewport && <p role="status" className="overlay-status">Đang vẽ trang…</p>}
      <div className="overlay-scroll" hidden={!viewport}>
        <div className="overlay-page" style={viewport ? { width: viewport.width, height: viewport.height } : undefined}>
          <canvas ref={canvasRef} aria-label={'PDF · Trang ' + dimensions.page_number} />
          {viewport && marks.map((mark, i) => (
            <button key={i} type="button" className={'overlay-mark is-' + mark.kind}
              style={{ ...projectBox(mark.box, dimensions, viewport), '--overlay-opacity': opacity } as CSSProperties}
              aria-pressed={selected === mark.index} aria-label={mark.label} title={mark.label}
              onClick={() => onSelect(mark.index)}>
              <span aria-hidden="true">{mark.symbol}</span>
            </button>
          ))}
        </div>
      </div>
    </>
  )
}
