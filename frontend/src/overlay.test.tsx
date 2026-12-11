import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { makeOverlayPlan, matchesPdfPage, OVERLAY_WARNING, projectBox, type OverlayFiles } from './overlay'
import { makeResult } from './test/fixtures'
import type { CompactNode, PageDimensions, StructuredResult } from './types'

const pdfJs = vi.hoisted(() => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }))
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => pdfJs)

const geometry: PageDimensions = { page_number: 1, width: 600, height: 800, rotation: 0 }
const box = { page: 1, x0: 10, top: 20, x1: 70, bottom: 40 }
const files: OverlayFiles = {
  old: new File(['old'], 'old.pdf', { type: 'application/pdf' }),
  new: new File(['new'], 'new.pdf', { type: 'application/pdf' }),
}

function result(): StructuredResult {
  const base = makeResult()
  const oldNode = { ...base.old_document.nodes[0], title: 'Khoản một', layout_bbox: box }
  const added: CompactNode = {
    ...oldNode, node_id: 'new-2', title: 'Khoản hai',
    layout_bbox: { ...box, top: 60, bottom: 80 },
  }
  return {
    ...base,
    old_document: {
      ...base.old_document, source_type: 'PDF_DIGITAL', page_count: 1,
      page_dimensions: [geometry], nodes: [oldNode],
    },
    new_document: {
      ...base.new_document, source_type: 'PDF_DIGITAL', page_count: 1,
      page_dimensions: [geometry], nodes: [{ ...oldNode, layout_bbox: { ...box, x1: 90 } }, added],
    },
    alignments: [
      base.alignments[0],
      { ...base.alignments[0], category: 'ADDED', old_node_id: null, new_node_id: added.node_id },
    ],
  }
}

function pdfPage(width = 600) {
  return {
    view: [0, 0, width, 800], rotate: 0,
    getViewport: ({ scale }: { scale: number }) => ({ width: width * scale, height: 800 * scale }),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
    cleanup: vi.fn(),
  }
}

function mockUpload(width = 600, count = 1, pages = [pdfPage(width)]) {
  const page = pages[0]
  const destroy = vi.fn(async () => {})
  const getPage = vi.fn(async (index: number) => pages[index - 1])
  pdfJs.getDocument.mockReturnValueOnce({
    promise: Promise.resolve({ numPages: count, getPage }), destroy,
  })
  return { page, destroy, getPage }
}

async function openOverlay(payload: StructuredResult, picked = files) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload))))
  render(<App />)
  fireEvent.click(screen.getByRole('tab', { name: 'PDF kỹ thuật số' }))
  fireEvent.change(screen.getByLabelText(/Phiên bản cũ/), { target: { files: [picked.old] } })
  fireEvent.change(screen.getByLabelText(/Phiên bản mới/), { target: { files: [picked.new] } })
  fireEvent.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'Overlay' }))
  // Let Suspense resolve the cold import before starting the UI assertions.
  await act(() => vi.dynamicImportSettled())
}

beforeEach(() => {
  pdfJs.getDocument.mockReset()
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it.each([0, 90, 180, 270])('projects in the displayed PDF frame at rotation %i', (rotation) => {
  const quarterTurn = rotation === 90 || rotation === 270
  const page = { ...geometry, width: quarterTurn ? 800 : 600, height: quarterTurn ? 600 : 800, rotation }
  for (const zoom of [0.5, 1, 2]) {
    expect(projectBox(box, page, { width: page.width * zoom, height: page.height * zoom }))
      .toEqual({ left: 10 * zoom, top: 20 * zoom, width: 60 * zoom, height: 20 * zoom })
  }
  expect(matchesPdfPage(page, [0, 0, 600, 800], rotation)).toBe(true)
  expect(matchesPdfPage(page, [5, 0, 605, 800], rotation)).toBe(false)
})

it('uses the extracted origin when the MediaBox is offset', () => {
  const page = { ...geometry, x0: 10, top: -20 }
  expect(matchesPdfPage(page, [10, 20, 610, 820], 0)).toBe(true)
  expect(projectBox(box, page, { width: 300, height: 400 }))
    .toEqual({ left: 0, top: 20, width: 30, height: 10 })
})

it('refuses missing dimensions, DOCX, missing boxes, out-of-page boxes and unpaired layouts', () => {
  const data = result()
  expect(makeOverlayPlan(data, files)).toHaveProperty('pages')
  expect(makeOverlayPlan(data, { ...files, old: new File([], 'old.docx') })).toBe(OVERLAY_WARNING.docx)
  const old = data.old_document
  old.page_dimensions = undefined
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.dimensions)
  old.page_dimensions = [geometry]
  old.nodes[0].layout_bbox = null
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.boxes)
  old.nodes[0].layout_bbox = { ...box, bottom: 801 }
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.boxes)
  old.nodes[0].layout_bbox = { ...box, top: 30 }
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.layout)
  old.nodes[0].layout_bbox = box
  old.page_count = 2
  old.page_dimensions = [geometry, { ...geometry, page_number: 2 }]
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.count)
})

it.each([[600, 2, OVERLAY_WARNING.count], [610, 1, OVERLAY_WARNING.size]])(
  'refuses mismatch against the local upload (%i pt, %i pages)',
  async (width, count, warning) => {
    const old = mockUpload()
    const next = mockUpload(width, count)
    await openOverlay(result())
    expect(await screen.findByText(warning)).toBeVisible()
    expect(old.page.render).not.toHaveBeenCalled()
    expect(next.page.render).not.toHaveBeenCalled()
  },
)

it('renders only the visible version and shares highlight selection with the other panes', async () => {
  const old = mockUpload()
  const next = mockUpload()
  await openOverlay(result())
  const modified = await screen.findByRole('button', { name: /Sửa nội dung.*Khoản một/ })
  expect(modified).toHaveAttribute('aria-pressed', 'true')
  expect(old.page.render).toHaveBeenCalledTimes(1)
  expect(next.page.render).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Thu phóng'), { target: { value: '2' } })
  expect(await screen.findByRole('button', { name: /Sửa nội dung.*Khoản một/ }))
    .toHaveStyle({ left: '20px', width: '120px' })
  fireEvent.click(screen.getByRole('button', { name: 'Bản mới' }))
  const added = await screen.findByRole('button', { name: /Thêm.*Khoản hai/ })
  fireEvent.click(added)
  expect(added).toHaveAttribute('aria-pressed', 'true')
  expect(document.querySelectorAll('.overlay-page canvas')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
  expect(screen.getByRole('treeitem', { name: /Khoản hai/ })).toHaveAttribute('aria-selected', 'true')
  expect(old.destroy).toHaveBeenCalled()
  expect(next.destroy).toHaveBeenCalled()
})

it('labels the overlay only on the OCR page of the selected version', async () => {
  const data = twoPageResult()
  data.ocr = { processing_status: 'COMPLETE', old_pages: [], new_pages: [2], review_required: true }
  mockUpload(600, 2, [pdfPage(), pdfPage()])
  mockUpload(600, 2, [pdfPage(), pdfPage()])
  await openOverlay(data)

  const controls = document.querySelector('.overlay-controls')
  const label = 'OCR thử nghiệm (Experimental)'
  expect(controls).not.toHaveTextContent(label)
  fireEvent.click(screen.getByRole('button', { name: 'Bản mới' }))
  expect(controls).not.toHaveTextContent(label)
  fireEvent.click(screen.getByRole('button', { name: 'Trang sau' }))
  expect(controls).toHaveTextContent(label)
  fireEvent.click(screen.getByRole('button', { name: 'Bản cũ' }))
  expect(controls).not.toHaveTextContent(label)
})

it.each([true, false])('labels digital overlay pages with marks derived from OCR on the other side (%s)', async (withOcr) => {
  const data = result()
  if (withOcr) data.new_document.ocr_pages = [1]
  mockUpload()
  mockUpload()
  await openOverlay(data)

  expect(await screen.findByRole('button', { name: /Sửa nội dung.*Khoản một/ })).toBeVisible()
  expect(screen.getByRole('button', { name: 'Bản cũ' })).toHaveAttribute('aria-pressed', 'true')
  const controls = document.querySelector('.overlay-controls')
  const label = 'OCR thử nghiệm (Experimental)'
  if (withOcr) expect(controls).toHaveTextContent(label)
  else expect(controls).not.toHaveTextContent(label)
})

function twoPageResult() {
  const data = result()
  for (const document of [data.old_document, data.new_document]) {
    document.page_count = 2
    document.page_dimensions = [geometry, { ...geometry, page_number: 2 }]
    for (const page of [1, 2]) {
      const anchor = {
        ...document.nodes[0], node_id: 'anchor-' + page, own_text: 'Đoạn giữ nguyên ' + page,
        layout_bbox: { ...box, page, top: 100, bottom: 120 },
        source_segments: [{ ...document.nodes[0].source_segments[0], page }],
      }
      document.nodes.push(anchor)
    }
  }
  for (const page of [1, 2]) {
    const id = 'anchor-' + page
    data.alignments.push({ ...data.alignments[0], old_node_id: id, new_node_id: id, category: 'UNCHANGED' })
  }
  return data
}

it('refuses equal-sized pages when stationary evidence contradicts the page pairing', () => {
  const data = twoPageResult()
  expect(makeOverlayPlan(data, files)).toHaveProperty('pages')
  const anchor = data.new_document.nodes.find((node) => node.node_id === 'anchor-2')!
  anchor.layout_bbox = { ...anchor.layout_bbox!, page: 1 }
  anchor.source_segments[0].page = 1
  expect(makeOverlayPlan(data, files)).toBe(OVERLAY_WARNING.layout)
})

it('checks later page dimensions up front and renders them only on navigation', async () => {
  const pages = [pdfPage(), pdfPage()]
  const old = mockUpload(600, 2, pages)
  mockUpload(600, 2, [pdfPage(), pdfPage()])
  await openOverlay(twoPageResult())
  await screen.findByRole('button', { name: /Sửa nội dung.*Khoản một/ })
  expect(old.getPage).toHaveBeenCalledWith(2)
  expect(pages[1].render).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Trang sau' }))
  expect(await screen.findByText('2 / 2')).toBeVisible()
  const canvas = await screen.findByLabelText('PDF · Trang 2')
  await vi.waitFor(() => expect(canvas).toBeVisible())
  expect(pages[1].render).toHaveBeenCalledTimes(1)
  expect(document.querySelectorAll('.overlay-page canvas')).toHaveLength(1)
})
