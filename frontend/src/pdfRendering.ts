import type { PDFPageProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'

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

export async function loadPdfRenderer() {
  const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist/legacy/build/pdf.mjs')
  GlobalWorkerOptions.workerSrc = workerUrl
  return (data: ArrayBuffer) => getDocument({
    data, BinaryDataFactory: LocalPdfAssets, useWorkerFetch: false,
    stopAtErrors: true, canvasMaxAreaInBytes: 16 * 1024 * 1024,
  })
}

const MAX_CANVAS_PIXELS = 4 * 1024 * 1024
const MAX_CANVAS_EDGE = 4096

export function sizePdfCanvas(canvas: HTMLCanvasElement, width: number, height: number, pixelRatio: number) {
  if (![width, height].every((size) => Number.isFinite(size) && size > 0)) throw new Error('Invalid page viewport')
  const scale = Math.min(
    pixelRatio, MAX_CANVAS_EDGE / width, MAX_CANVAS_EDGE / height,
    Math.sqrt(MAX_CANVAS_PIXELS / width / height),
  )
  canvas.width = Math.max(1, Math.floor(width * scale))
  canvas.height = Math.max(1, Math.floor(height * scale))
  return { scaleX: canvas.width / width, scaleY: canvas.height / height }
}

export function renderPdfPage(page: PDFPageProxy, canvas: HTMLCanvasElement, viewport: ReturnType<PDFPageProxy['getViewport']>) {
  const { scaleX, scaleY } = sizePdfCanvas(canvas, viewport.width, viewport.height, window.devicePixelRatio || 1)
  return page.render({
    canvas, viewport, transform: [scaleX, 0, 0, scaleY, 0, 0],
  })
}
