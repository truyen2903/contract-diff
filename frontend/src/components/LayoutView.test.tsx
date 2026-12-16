import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { LayoutPlan, SideChange } from '../layoutMarks'
import type { OverlayFiles } from '../overlay'
import { makeResult } from '../test/fixtures'
import type { OcrPage } from '../types'
import LayoutView from './LayoutView'

const pdfJs = vi.hoisted(() => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }))
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => pdfJs)

// Tests use canned marks by default; `markMode.real` runs the real change locator instead,
// and `markMode.plans` gives each side its own canned plan.
const markMode = vi.hoisted(() => ({
  real: false,
  plans: null as null | Record<'old' | 'new', import('../layoutMarks').LayoutPlan>,
}))

vi.mock('../layoutMarks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../layoutMarks')>()
  return {
    ...actual,
    collectSideChanges: (result: Parameters<typeof actual.collectSideChanges>[0], side: 'old' | 'new'): SideChange[] => (
      markMode.real ? actual.collectSideChanges(result, side) : [{
        nodeId: side, start: 0, end: 8, rowIndex: 0, kind: 'replace', otherText: null, changeId: 'r0:w0',
      }]),
    locateChanges: (...args: Parameters<typeof actual.locateChanges>): LayoutPlan => {
      if (markMode.real) return actual.locateChanges(...args)
      const change = args[2][0]
      if (markMode.plans) return markMode.plans[change.nodeId as 'old' | 'new']
      return cannedPlan(change)
    },
    fragmentRect: (...args: Parameters<typeof actual.fragmentRect>) => {
      if (markMode.real) return actual.fragmentRect(...args)
      const [, start, end] = args
      return [10, 40, start === end ? 10 : 70, 20]
    },
  }
})

function cannedPlan(change: SideChange): LayoutPlan {
  return change.nodeId === 'old' ? {
    marks: [
      {
        kind: 'replace', rowIndex: 0, label: 'Đổi: kỳ hạn', text: 'kỳ hạn', otherText: 'thời hạn',
        changeId: 'r0:w0', changeIds: ['r0:w0'],
        fragments: [{ pageNumber: 1, item: 0, start: 0, end: 6 }],
      },
      {
        kind: 'gone-insert', rowIndex: 2, label: 'Thêm: thanh toán', text: '', otherText: 'thanh toán',
        changeId: 'r2:w0', changeIds: ['r2:w0'],
        fragments: [{ pageNumber: 1, item: 0, start: 8, end: 8 }],
      },
    ],
    unlocated: 0,
  } : {
    marks: [
      {
        kind: 'replace', rowIndex: 0, label: 'Đổi: thời hạn', text: 'thời hạn', otherText: 'kỳ hạn',
        changeId: 'r0:w0', changeIds: ['r0:w0'],
        fragments: [{ pageNumber: 1, item: 0, start: 0, end: 8 }],
      },
      {
        kind: 'gone-delete', rowIndex: 2, label: 'Xoá: thanh toán', text: '', otherText: 'thanh toán',
        changeId: 'r2:w0', changeIds: ['r2:w0'],
        fragments: [{ pageNumber: 2, item: 0, start: 8, end: 8 }],
      },
    ],
    unlocated: 1,
  }
}

const files: OverlayFiles = {
  old: new File(['old'], 'old.pdf', { type: 'application/pdf' }),
  new: new File(['new'], 'new.pdf', { type: 'application/pdf' }),
}
const base = makeResult()
const dimensions = { page_number: 1, width: 600, height: 800, rotation: 0 }
const result = {
  ...base,
  old_document: { ...base.old_document, source_type: 'PDF_DIGITAL' as const, page_count: 1, page_dimensions: [dimensions] },
  new_document: {
    ...base.new_document, source_type: 'PDF_DIGITAL' as const, page_count: 2,
    page_dimensions: [dimensions, { ...dimensions, page_number: 2 }],
  },
}

function pdfPage() {
  return {
    view: [0, 0, 600, 800],
    getViewport: ({ scale }: { scale: number }) => ({
      width: 600 * scale,
      height: 800 * scale,
      convertToViewportPoint: (x: number, y: number) => [x * scale, y * scale],
    }),
    getTextContent: vi.fn(async () => ({
      items: [{ type: 'beginMarkedContent' }, {
        str: 'thời hạn thanh toán', transform: [1, 0, 0, 1, 10, 20], width: 60, height: 20, fontName: 'f1',
      }],
      styles: { f1: { fontFamily: 'sans-serif' } },
    })),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
    cleanup: vi.fn(),
  }
}

let newPages: ReturnType<typeof pdfPage>[]
let oldPages: ReturnType<typeof pdfPage>[]
const observers: { targets: Set<Element>; callback: IntersectionObserverCallback }[] = []

async function showPage(container: HTMLElement, page: number) {
  const target = container.querySelector(`[data-page-number="${page}"]`)!
  await vi.waitFor(() => {
    expect(observers.some(({ targets }) => targets.has(target))).toBe(true)
  })
  const observer = observers.find(({ targets }) => targets.has(target))!
  act(() => observer.callback([{ target, isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver))
}

beforeEach(() => {
  vi.clearAllMocks()
  markMode.real = false
  markMode.plans = null
  observers.length = 0
  newPages = [pdfPage(), pdfPage()]
  oldPages = [pdfPage()]
  vi.stubGlobal('IntersectionObserver', class {
    targets = new Set<Element>()
    constructor(callback: IntersectionObserverCallback) {
      observers.push({ targets: this.targets, callback })
    }
    observe(target: Element) { this.targets.add(target) }
    disconnect() { this.targets.clear() }
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  pdfJs.getDocument.mockImplementation(({ data }: { data: ArrayBuffer }) => {
    const pages = new TextDecoder().decode(data) === 'new' ? newPages : oldPages
    return {
      promise: Promise.resolve({ numPages: pages.length, getPage: async (index: number) => pages[index - 1] }),
      destroy: vi.fn(async () => {}),
    }
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('shows the PDF-only alert for text comparisons', () => {
  render(<LayoutView result={base} files={null} selected={0} onSelect={vi.fn()} />)
  expect(screen.getByRole('status')).toHaveTextContent('Chế độ Bản gốc chỉ dùng cho hai tệp PDF.')
  expect(pdfJs.getDocument).not.toHaveBeenCalled()
})

it('draws non-obstructing marks, margin change bars, detail card, and unlocated note pointing to Song song', async () => {
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  expect(screen.getByRole('button', { name: 'Bản mới' })).toHaveAttribute('aria-pressed', 'true')
  expect(await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')).toBeVisible()
  expect(screen.getByText(/1 thay đổi không định vị được trên trang; xem ở chế độ Song song/)).toBeVisible()
  expect(screen.getByLabelText('Vị trí thay đổi')).toHaveTextContent('1/2')
  expect(screen.getByLabelText('Trang hiện tại')).toHaveTextContent('Trang 1/2')
  expect(newPages[1].getTextContent).toHaveBeenCalledTimes(1)
  await showPage(container, 1)

  const mark = await screen.findByRole('button', { name: 'Đổi: thời hạn' })
  expect(mark).toHaveClass('layout-mark', 'is-replace')
  expect(mark).toHaveAttribute('aria-pressed', 'true')
  expect(mark).toHaveAttribute('title', expect.stringContaining('kỳ hạn'))
  expect(mark).toHaveStyle({ left: '10px', top: '20px', width: '60px', height: '20px' })
  // Word-style clickable margin change bar exists for the line
  expect(screen.getByRole('button', { name: /Thanh đánh dấu lề: Đổi: thời hạn/ })).toBeInTheDocument()
  // Detail card renders as accessible region highlighting only the differing tokens (kỳ -> thời)
  const detailRegion = screen.getByRole('region', { name: 'Chi tiết thay đổi' })
  expect(detailRegion.querySelector('del')?.textContent).toBe('kỳ')
  expect(detailRegion.querySelector('ins')?.textContent).toBe('thời')
  expect(detailRegion).toHaveTextContent('hạn')
  expect(newPages[1].render).not.toHaveBeenCalled()
})

it('selects a caret’s row and shows the deleted text inside the detail card without layout-detail bar', async () => {
  const onSelect = vi.fn()
  const { container, rerender } = render(<LayoutView result={result} files={files} selected={0} onSelect={onSelect} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  await showPage(container, 2)
  const caret = await screen.findByRole('button', { name: 'Xoá: thanh toán' })
  expect(caret).toHaveClass('layout-mark', 'is-gone-delete', 'layout-caret')
  expect(caret).toHaveTextContent('▾')
  fireEvent.click(caret)
  expect(onSelect).toHaveBeenCalledWith(2)
  rerender(<LayoutView result={result} files={files} selected={2} onSelect={onSelect} />)
  expect(caret).toHaveAttribute('aria-pressed', 'true')
  expect(container.querySelector('.layout-detail')).toBeNull()
  const detailRegion = screen.getByRole('region', { name: 'Chi tiết thay đổi' })
  expect(within(detailRegion).getByText('Văn bản đã xoá')).toBeVisible()
  expect(within(detailRegion).getByText('thanh toán')).toBeVisible()
})

it('keeps both PDFs in memory on side switch and cross-jumps to the SAME change via Đối chiếu / x', async () => {
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  expect(container.querySelectorAll('[data-page-number]')).toHaveLength(2)

  // Step to second mark (r2:w0 caret on page 2) via Next button
  fireEvent.click(screen.getByRole('button', { name: 'Thay đổi sau' }))
  expect(screen.getByLabelText('Vị trí thay đổi')).toHaveTextContent('2/2')

  // Press 'x' (or click "Đối chiếu bản cũ") -> switches to old side & matches r2:w0 (index 2/2 on old side)
  fireEvent.keyDown(window, { key: 'x' })
  expect(screen.getByRole('button', { name: 'Bản cũ' })).toHaveAttribute('aria-pressed', 'true')
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  expect(container.querySelectorAll('[data-page-number]')).toHaveLength(1)
  expect(screen.getByLabelText('Vị trí thay đổi')).toHaveTextContent('2/2')

  await showPage(container, 1)
  const caret = await screen.findByRole('button', { name: 'Thêm: thanh toán' })
  expect(caret).toHaveClass('is-gone-insert', 'is-current')
  expect(caret).toHaveTextContent('▴')

  // Switching back to Bản mới reuses cached PDF without calling getDocument again!
  fireEvent.click(screen.getByRole('button', { name: 'Bản mới' }))
  expect(container.querySelectorAll('[data-page-number]')).toHaveLength(2)
  const requestedFiles = pdfJs.getDocument.mock.calls.map(([{ data }]) => new TextDecoder().decode(data))
  expect(requestedFiles).toEqual(['new', 'old'])
  expect(newPages[0].getTextContent).toHaveBeenCalledTimes(1)
})

it('scrolls to the selected row even before its page is rendered', async () => {
  const onSelect = vi.fn()
  const { container, rerender } = render(<LayoutView result={result} files={files} selected={0} onSelect={onSelect} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  const scroller = screen.getByRole('region', { name: 'Trang PDF' })
  const scrollTo = vi.fn()
  Object.defineProperty(scroller, 'scrollTo', { value: scrollTo })
  Object.defineProperty(container.querySelector('[data-page-number="2"]'), 'offsetTop', { value: 824 })

  rerender(<LayoutView result={result} files={files} selected={2} selectionSeq={1} onSelect={onSelect} />)
  expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 844 }))
  expect(newPages[1].render).not.toHaveBeenCalled()
  await showPage(container, 2)
  expect(await screen.findByRole('button', { name: 'Xoá: thanh toán' })).toHaveAttribute('aria-pressed', 'true')
})

it('keeps sized placeholders without IntersectionObserver', async () => {
  vi.stubGlobal('IntersectionObserver', undefined)
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  expect(container.querySelector('[data-page-number="2"] .layout-page')).toHaveStyle({ width: '600px', height: '800px' })
  expect(container.querySelector('canvas')).toBeNull()
})

it('renders OCR page statuses, attention bar jump, needs_review toggle, editing, and triggers onRecompare', async () => {
  const ocrOkPage: OcrPage = {
    page_number: 1,
    status: 'low_confidence',
    engine: 'paddleocr',
    mean_confidence: 0.79,
    width: 600,
    height: 800,
    lines: [
      {
        id: 'p1-l1',
        text: 'Giá trị dịch vụ là l5.000.000 đồng.',
        bbox: [40, 120, 320, 140],
        confidence: 0.62,
        needs_review: true,
        corrected: false,
      },
    ],
  }
  const ocrFailedPage: OcrPage = {
    page_number: 2,
    status: 'timeout',
    engine: 'paddleocr',
    mean_confidence: null,
    width: 600,
    height: 800,
    lines: [],
    message: 'Vượt thời gian 30s cho trang mật độ cao.',
  }
  const oldOcrPage: OcrPage = {
    page_number: 1,
    status: 'ok',
    engine: 'paddleocr',
    mean_confidence: 0.95,
    width: 600,
    height: 800,
    lines: [
      {
        id: 'old-p1-l1',
        text: 'Giá trị dịch vụ là 10.000.000 đồng.',
        bbox: [40, 120, 320, 140],
        confidence: 0.95,
        needs_review: false,
        corrected: true,
        ocr_text: 'Giá trị dịch vụ là l0.000.000 đồng.',
      },
    ],
  }

  const ocrResult = {
    ...result,
    old_document: { ...result.old_document, ocr_pages: [oldOcrPage] },
    new_document: { ...result.new_document, ocr_pages: [ocrOkPage, ocrFailedPage] },
  }
  const onRecompare = vi.fn(async () => true)
  const { container } = render(
    <LayoutView
      result={ocrResult}
      files={files}
      selected={0}
      onSelect={vi.fn()}
      onRecompare={onRecompare}
    />,
  )

  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')

  // Page status headers and failed/timeout striped overlay
  expect(screen.getByText(/OCR · 1 dòng cần đối chiếu/)).toBeVisible()
  expect(screen.getByText('Chưa xử lý được trang này (OCR quá thời gian)')).toBeVisible()
  expect(screen.getByText('Vượt thời gian 30s cho trang mật độ cao.')).toBeVisible()

  // Attention summary bar lists failed/timeout page and review page
  const attention = screen.getByRole('region', { name: 'Trang cần xử lý' })
  expect(within(attention).getByRole('button', { name: /Bản mới · Trang 2 \(Quá thời gian\)/ })).toBeVisible()
  const reviewJumpBtn = within(attention).getByRole('button', { name: /Bản mới · Trang 1 \(1 dòng cần đối chiếu\)/ })
  expect(reviewJumpBtn).toBeVisible()

  // Show page 1 and verify amber dotted needs_review line & toggle
  await showPage(container, 1)
  const ocrLineBtn = await screen.findByRole('button', { name: /Dòng OCR cần đối chiếu \(62%\)/ })
  expect(ocrLineBtn).toHaveClass('layout-ocr-line')

  const toggle = screen.getByLabelText('Hiện dòng cần đối chiếu')
  expect(toggle).toBeChecked()
  fireEvent.click(toggle)
  expect(screen.queryByRole('button', { name: /Dòng OCR cần đối chiếu/ })).toBeNull()
  fireEvent.click(toggle)
  expect(screen.getByRole('button', { name: /Dòng OCR cần đối chiếu/ })).toBeVisible()

  // Clicking attention chip or OCR line opens OCR edit controls in detail card
  fireEvent.click(reviewJumpBtn)
  expect(screen.getByRole('heading', { name: 'Chi tiết dòng OCR' })).toBeVisible()
  expect(container.querySelector('.detail-ocr-box')).toHaveAttribute('open')
  expect(container.querySelector('.detail-diff-box')).toBeNull()
  const textarea = screen.getByLabelText('Sửa chữ nhận dạng') as HTMLTextAreaElement
  expect(textarea.value).toBe('Giá trị dịch vụ là l5.000.000 đồng.')

  // The old version has the same change on an OCR line, so the crop shows both versions
  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh hai bản' }))
  expect(screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Đóng vùng ảnh gốc' }))
  expect(screen.queryByRole('dialog', { name: 'Vùng ảnh gốc OCR' })).toBeNull()

  // Edit OCR text, save, see "Chữ OCR đã sửa" pill and "Cập nhật so sánh (1 sửa)" button
  fireEvent.change(textarea, { target: { value: 'Giá trị dịch vụ là 15.000.000 đồng.' } })
  fireEvent.click(screen.getByRole('button', { name: 'Lưu sửa' }))
  expect(screen.getAllByText('Chữ OCR đã sửa').length).toBeGreaterThan(0)

  const recompareBtn = screen.getByRole('button', { name: 'Cập nhật so sánh (1 sửa)' })
  await act(async () => {
    fireEvent.click(recompareBtn)
  })
  expect(onRecompare).toHaveBeenCalledWith({
    old: {},
    new: { 'p1-l1': 'Giá trị dịch vụ là 15.000.000 đồng.' },
  })
})

function ocrLinePage(id: string, text: string, confidence: number): OcrPage {
  return {
    page_number: 1, status: 'ok', engine: 'paddleocr', mean_confidence: confidence, width: 600, height: 800,
    lines: [{ id, text, bbox: [40, 120, 320, 140], confidence, needs_review: true, corrected: false }],
  }
}

function stubCropCanvas() {
  const context = new Proxy({ measureText: () => ({ width: 10 }) } as Record<string | symbol, unknown>, {
    get: (target, key) => (key in target ? target[key] : (target[key] = vi.fn())),
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(context as unknown as CanvasRenderingContext2D)
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/png;base64,AAAA')
}

it('shows the same region of both scans side by side when the change has an OCR counterpart', async () => {
  stubCropCanvas()
  const pairResult = {
    ...result,
    old_document: { ...result.old_document, ocr_pages: [ocrLinePage('old-p1-l1', 'Kỳ hạn 10 ngày', 0.91)] },
    new_document: { ...result.new_document, ocr_pages: [ocrLinePage('new-p1-l1', 'Kỳ hạn 1O ngày', 0.58)] },
  }
  render(<LayoutView result={pairResult} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')

  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh hai bản' }))
  const dialog = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  const oldPane = within(dialog).getByRole('group', { name: 'Bản cũ · Trang 1' })
  const newPane = within(dialog).getByRole('group', { name: 'Bản mới · Trang 1' })
  // Old on the left, new on the right
  expect(oldPane.compareDocumentPosition(newPane) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(await within(oldPane).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR bản cũ trang 1' })).toBeVisible()
  expect(await within(newPane).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR bản mới trang 1' })).toBeVisible()
  expect(oldPane).toHaveTextContent('Kỳ hạn 10 ngày')
  expect(oldPane).toHaveTextContent('độ tin cậy 91%')
  expect(newPane).toHaveTextContent('Kỳ hạn 1O ngày')
  expect(newPane).toHaveTextContent('độ tin cậy 58%')
  expect(within(dialog).queryByText('Không xác định được vùng tương ứng ở bản kia.')).toBeNull()

  // The old PDF was opened only for the crop; both crops use the same scale and a bounded transform
  const requestedFiles = pdfJs.getDocument.mock.calls.map(([{ data }]) => new TextDecoder().decode(data))
  expect(requestedFiles).toEqual(['new', 'old'])
  for (const page of [oldPages[0], newPages[0]]) {
    expect(page.render).toHaveBeenCalledWith(expect.objectContaining({
      viewport: expect.objectContaining({ width: 1500, height: 2000 }),
      transform: [1, 0, 0, 1, -30, -1600],
    }))
  }

  fireEvent.keyDown(window, { key: 'Escape' })
  expect(screen.queryByRole('dialog', { name: 'Vùng ảnh gốc OCR' })).toBeNull()
})

it('keeps a single crop and says so when the other version has no corresponding region', async () => {
  stubCropCanvas()
  const singleResult = {
    ...result,
    new_document: { ...result.new_document, ocr_pages: [ocrLinePage('new-p1-l1', 'Kỳ hạn 1O ngày', 0.58)] },
  }
  render(<LayoutView result={singleResult} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 2 vị trí trên trang.')
  expect(screen.queryByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeNull()

  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh gốc' }))
  const dialog = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  expect(within(dialog).getByRole('heading', { name: 'Vùng ảnh gốc · Bản mới · Trang 1' })).toBeVisible()
  expect(await within(dialog).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR trang 1' })).toBeVisible()
  expect(within(dialog).getAllByRole('img')).toHaveLength(1)
  expect(within(dialog).queryByRole('group')).toBeNull()
  expect(within(dialog).getByText('Không xác định được vùng tương ứng ở bản kia.')).toBeVisible()
  expect(pdfJs.getDocument).toHaveBeenCalledTimes(1)
  fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng vùng ảnh gốc' }))
  expect(screen.queryByRole('dialog', { name: 'Vùng ảnh gốc OCR' })).toBeNull()
})

function ocrLine(id: string, text: string, top: number): OcrPage['lines'][number] {
  return { id, text, bbox: [40, top, 320, top + 20], confidence: 0.9, needs_review: true, corrected: false }
}

/** Old "Giá trị 10 / Thuế 5%" and new "Giá trị 20 / Tiền 6%", one OCR line each. */
function twoLineResult(oldLines = [ocrLine('old-amount', 'Giá trị 10', 120), ocrLine('old-tax', 'Thuế 5%', 180)]) {
  const page = (lines: OcrPage['lines']): OcrPage => ({ ...ocrLinePage('unused', '', 0.9), lines })
  return {
    ...result,
    old_document: {
      ...result.old_document,
      nodes: [{ ...result.old_document.nodes[0], own_text: 'Giá trị 10\nThuế 5%' }],
      ocr_pages: [page(oldLines)],
    },
    new_document: {
      ...result.new_document,
      nodes: [{ ...result.new_document.nodes[0], own_text: 'Giá trị 20\nTiền 6%' }],
      ocr_pages: [page([ocrLine('new-amount', 'Giá trị 20', 120), ocrLine('new-tax', 'Tiền 6%', 180)])],
    },
  }
}

it('shows only the viewed side for either line of a change that spans two OCR lines', async () => {
  markMode.real = true
  stubCropCanvas()
  // One replace from "10\nThuế 5" to "20\nTiền 6": both sides cover two OCR lines, but the
  // versions may wrap differently, so lines are not paired one to one.
  const twoLine = {
    ...twoLineResult(),
    alignments: [{
      ...result.alignments[0],
      word_changes: [{ type: 'replace' as const, old_span: { start: 8, end: 18 }, new_span: { start: 8, end: 18 } }],
    }],
  }
  const { container } = render(<LayoutView result={twoLine} files={files} selected={0} onSelect={vi.fn()} />)
  await showPage(container, 1)
  const lines = await screen.findAllByRole('button', { name: /Dòng OCR cần đối chiếu/ })
  expect(lines).toHaveLength(2)

  for (const [index, newText] of [[1, 'Tiền 6%'], [0, 'Giá trị 20']] as const) {
    fireEvent.click(lines[index])
    expect(screen.queryByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh gốc' }))
    const dialog = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
    expect(await within(dialog).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR trang 1' })).toBeVisible()
    expect(within(dialog).getAllByRole('img')).toHaveLength(1)
    expect(dialog).toHaveTextContent(newText)
    expect(dialog).not.toHaveTextContent('Thuế 5%')
    expect(dialog).not.toHaveTextContent('Giá trị 10')
    expect(within(dialog).getByText('Không xác định được vùng tương ứng ở bản kia.')).toBeVisible()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng vùng ảnh gốc' }))
  }
})

it('shows only the viewed side when a one-line change spans two OCR lines on the other version', async () => {
  stubCropCanvas()
  const mark = (items: number[]) => ({
    kind: 'replace' as const, rowIndex: 0, label: 'Đổi', text: 'x', otherText: null,
    changeId: 'r0:w0', changeIds: ['r0:w0'], fragments: items.map((item) => ({ pageNumber: 1, item, start: 0, end: 2 })),
  })
  markMode.plans = {
    old: { marks: [mark([0, 1])], unlocated: 0 },
    new: { marks: [mark([1])], unlocated: 0 },
  }
  const { container } = render(<LayoutView result={twoLineResult()} files={files} selected={0} onSelect={vi.fn()} />)
  await showPage(container, 1)
  const lines = await screen.findAllByRole('button', { name: /Dòng OCR cần đối chiếu/ })
  fireEvent.click(lines[1])
  expect(screen.queryByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Mở vùng ảnh gốc' })).toBeVisible()
})

it('never pairs a crop from another change of the same clause', async () => {
  stubCropCanvas()
  const mark = (id: string, item: number, text: string) => ({
    kind: 'replace' as const, rowIndex: 0, label: `Đổi: ${text}`, text, otherText: null,
    changeId: id, changeIds: [id], fragments: [{ pageNumber: 1, item, start: 0, end: text.length }],
  })
  // r0:w1 sits on the second new line but could not be placed on the old version;
  // only r0:w0 (first line) has a region there.
  markMode.plans = {
    old: { marks: [mark('r0:w0', 0, 'Giá trị 10')], unlocated: 1 },
    new: { marks: [mark('r0:w0', 0, 'Giá trị 20'), mark('r0:w1', 1, 'Tiền 6%')], unlocated: 0 },
  }
  const { container } = render(<LayoutView result={twoLineResult()} files={files} selected={0} onSelect={vi.fn()} />)
  await showPage(container, 1)
  const lines = await screen.findAllByRole('button', { name: /Dòng OCR cần đối chiếu/ })
  expect(lines).toHaveLength(2)

  fireEvent.click(lines[1])
  expect(screen.queryByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh gốc' }))
  const dialog = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  expect(await within(dialog).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR trang 1' })).toBeVisible()
  expect(within(dialog).getAllByRole('img')).toHaveLength(1)
  expect(dialog).not.toHaveTextContent('Giá trị 10')
  expect(within(dialog).getByText('Không xác định được vùng tương ứng ở bản kia.')).toBeVisible()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng vùng ảnh gốc' }))

  // The first line's own change still pairs with its old line.
  fireEvent.click(lines[0])
  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh hai bản' }))
  const pair = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  const oldPane = within(pair).getByRole('group', { name: 'Bản cũ · Trang 1' })
  await within(oldPane).findByRole('img')
  expect(oldPane).toHaveTextContent('Giá trị 10')
})

it.each([
  { selected: 0, oldItem: 1 },
  { selected: 1, oldItem: 1 },
  { selected: 2, oldItem: 1 },
  { selected: 1, oldItem: null },
])('shows only the clicked OCR line for conflicting or unverified counterparts (selected: $selected, old item: $oldItem)', async ({ selected, oldItem }) => {
  stubCropCanvas()
  const mark = (rowIndex: number, item: number) => ({
    kind: 'replace' as const, rowIndex, label: `Đổi ${rowIndex}`, text: 'x', otherText: null,
    changeId: `r${rowIndex}:w0`, fragments: [{ pageNumber: 1, item, start: 0, end: 2 }],
  })
  const oldMarks = [mark(0, 0), mark(1, 0), mark(3, 0)]
  if (oldItem !== null) oldMarks.push(mark(2, oldItem))
  markMode.plans = {
    old: { marks: oldMarks, unlocated: oldItem === null ? 1 : 0 },
    new: { marks: [mark(0, 0), mark(1, 1), mark(2, 1), mark(3, 0)], unlocated: 0 },
  }
  const onSelect = vi.fn()
  const { container } = render(<LayoutView result={twoLineResult()} files={files} selected={selected} onSelect={onSelect} />)
  await showPage(container, 1)

  const selectedMark = await screen.findByRole('button', { name: `Đổi ${selected}` })
  expect(selectedMark).toHaveAttribute('aria-pressed', 'true')
  fireEvent.click(selectedMark)
  expect(screen.getByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeEnabled()

  fireEvent.click(await screen.findByRole('button', { name: 'Dòng OCR cần đối chiếu (90%): Tiền 6%' }))
  expect(onSelect).not.toHaveBeenCalled()
  const openCrop = screen.getByRole('button', { name: /Mở vùng ảnh/ })
  expect(openCrop).toHaveAccessibleName('Mở vùng ảnh gốc')
  fireEvent.click(openCrop)
  const dialog = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  expect(await within(dialog).findByRole('img', { name: 'Vùng ảnh gốc dòng OCR trang 1' })).toBeVisible()
  expect(within(dialog).getAllByRole('img')).toHaveLength(1)
  expect(dialog).toHaveTextContent('Tiền 6%')
  expect(within(dialog).getByText('Không xác định được vùng tương ứng ở bản kia.')).toBeVisible()
  expect(pdfJs.getDocument).toHaveBeenCalledTimes(1)
  fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng vùng ảnh gốc' }))

  fireEvent.click(screen.getByRole('button', { name: 'Dòng OCR cần đối chiếu (90%): Giá trị 20' }))
  fireEvent.click(screen.getByRole('button', { name: 'Mở vùng ảnh hai bản' }))
  const pair = screen.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' })
  const oldPane = within(pair).getByRole('group', { name: 'Bản cũ · Trang 1' })
  const newPane = within(pair).getByRole('group', { name: 'Bản mới · Trang 1' })
  expect(await within(oldPane).findByRole('img')).toBeVisible()
  expect(await within(newPane).findByRole('img')).toBeVisible()
  expect(oldPane).toHaveTextContent('Giá trị 10')
  expect(newPane).toHaveTextContent('Giá trị 20')
})

it('shows only the viewed side when a multi-line change covers a different number of lines there', async () => {
  stubCropCanvas()
  const fragments = (items: number[]) => items.map((item) => ({ pageNumber: 1, item, start: 0, end: 2 }))
  const mark = (items: number[]) => ({
    kind: 'replace' as const, rowIndex: 0, label: 'Đổi', text: 'x', otherText: null,
    changeId: 'r0:w0', changeIds: ['r0:w0'], fragments: fragments(items),
  })
  markMode.plans = {
    old: { marks: [mark([0, 1, 2])], unlocated: 0 },
    new: { marks: [mark([0, 1])], unlocated: 0 },
  }
  const threeOld = twoLineResult([
    ocrLine('old-amount', 'Giá trị 10', 120), ocrLine('old-tax', 'Thuế 5%', 180), ocrLine('old-note', 'Ghi chú', 240),
  ])
  const { container } = render(<LayoutView result={threeOld} files={files} selected={0} onSelect={vi.fn()} />)
  await showPage(container, 1)
  const lines = await screen.findAllByRole('button', { name: /Dòng OCR cần đối chiếu/ })
  fireEvent.click(lines[1])
  expect(screen.queryByRole('button', { name: 'Mở vùng ảnh hai bản' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Mở vùng ảnh gốc' })).toBeVisible()
})
