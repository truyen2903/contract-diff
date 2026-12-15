import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { LayoutPlan, SideChange } from '../layoutMarks'
import type { OverlayFiles } from '../overlay'
import { makeResult } from '../test/fixtures'
import LayoutView from './LayoutView'

const pdfJs = vi.hoisted(() => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }))
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => pdfJs)

vi.mock('../layoutMarks', () => ({
  collectSideChanges: (_result: unknown, side: string): SideChange[] => [{
    nodeId: side, start: 0, end: 8, rowIndex: 0, kind: 'replace', otherText: null,
  }],
  locateChanges: (_nodes: unknown, _pages: unknown, [change]: SideChange[]): LayoutPlan => change.nodeId === 'old' ? {
    marks: [{
      kind: 'gone-insert', rowIndex: 2, label: 'Thêm: thanh toán', otherText: 'thanh toán',
      fragments: [{ pageNumber: 1, item: 0, start: 8, end: 8 }],
    }],
    unlocated: 0,
  } : {
    marks: [
      {
        kind: 'replace', rowIndex: 0, label: 'Đổi: thời hạn', otherText: 'kỳ hạn',
        fragments: [{ pageNumber: 1, item: 0, start: 0, end: 8 }],
      },
      {
        kind: 'gone-delete', rowIndex: 2, label: 'Xoá: thanh toán', otherText: 'thanh toán',
        fragments: [{ pageNumber: 2, item: 0, start: 8, end: 8 }],
      },
    ],
    unlocated: 1,
  },
  fragmentRect: (_item: unknown, start: number, end: number) => [10, 40, start === end ? 10 : 70, 20],
}))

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

const newPages = [pdfPage(), pdfPage()]
const oldPages = [pdfPage()]
const observers: { targets: Set<Element>; callback: IntersectionObserverCallback }[] = []

function showPage(container: HTMLElement, page: number) {
  const target = container.querySelector(`[data-page-number="${page}"]`)!
  const observer = observers.find(({ targets }) => targets.has(target))!
  act(() => observer.callback([{ target, isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver))
}

beforeEach(() => {
  vi.clearAllMocks()
  observers.length = 0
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

it('draws marks only on nearby pages and shows the count and unlocated note', async () => {
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  expect(screen.getByRole('button', { name: 'Bản mới' })).toHaveAttribute('aria-pressed', 'true')
  expect(await screen.findByText('2 thay đổi được đánh dấu.')).toBeVisible()
  expect(screen.getByText('1 thay đổi không định vị được trên trang; xem ở chế độ Toàn văn.')).toBeVisible()
  expect(newPages[1].getTextContent).toHaveBeenCalledTimes(1)
  showPage(container, 1)

  const mark = await screen.findByRole('button', { name: 'Đổi: thời hạn' })
  expect(mark).toHaveClass('layout-mark', 'is-replace')
  expect(mark).toHaveAttribute('aria-pressed', 'true')
  expect(mark).toHaveAttribute('title', expect.stringContaining('kỳ hạn'))
  expect(mark).toHaveStyle({ left: '10px', top: '20px', width: '60px', height: '20px' })
  expect(newPages[1].render).not.toHaveBeenCalled()
})

it('selects a caret’s row and shows the deleted text on click', async () => {
  const onSelect = vi.fn()
  const { container, rerender } = render(<LayoutView result={result} files={files} selected={0} onSelect={onSelect} />)
  await screen.findByText('2 thay đổi được đánh dấu.')
  showPage(container, 2)
  const caret = await screen.findByRole('button', { name: 'Xoá: thanh toán' })
  expect(caret).toHaveClass('layout-mark', 'is-gone-delete')
  expect(caret).toHaveTextContent('▾')
  fireEvent.click(caret)
  expect(onSelect).toHaveBeenCalledWith(2)
  rerender(<LayoutView result={result} files={files} selected={2} onSelect={onSelect} />)
  expect(caret).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByText('Văn bản đã xoá: thanh toán')).toBeVisible()
})

it('loads each side from its own file and reads each document’s text once', async () => {
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('2 thay đổi được đánh dấu.')
  expect(container.querySelectorAll('[data-page-number]')).toHaveLength(2)
  fireEvent.click(screen.getByRole('button', { name: 'Bản cũ' }))
  await screen.findByText('1 thay đổi được đánh dấu.')
  expect(container.querySelectorAll('[data-page-number]')).toHaveLength(1)
  showPage(container, 1)
  const caret = await screen.findByRole('button', { name: 'Thêm: thanh toán' })
  expect(caret).toHaveClass('is-gone-insert')
  expect(caret).toHaveTextContent('▴')
  fireEvent.click(screen.getByRole('button', { name: 'Bản mới' }))
  await screen.findByText('2 thay đổi được đánh dấu.')

  const requestedFiles = pdfJs.getDocument.mock.calls.map(([{ data }]) => new TextDecoder().decode(data))
  expect(requestedFiles.slice(0, 2)).toEqual(['new', 'old'])
  expect(newPages[0].getTextContent).toHaveBeenCalledTimes(1)
})

it('scrolls to the selected row even before its page is rendered', async () => {
  const onSelect = vi.fn()
  const { container, rerender } = render(<LayoutView result={result} files={files} selected={0} onSelect={onSelect} />)
  await screen.findByText('2 thay đổi được đánh dấu.')
  const scroller = screen.getByRole('region', { name: 'Trang PDF' })
  const scrollTo = vi.fn()
  Object.defineProperty(scroller, 'scrollTo', { value: scrollTo })
  Object.defineProperty(container.querySelector('[data-page-number="2"]'), 'offsetTop', { value: 824 })

  rerender(<LayoutView result={result} files={files} selected={2} onSelect={onSelect} />)
  expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ top: 844 }))
  expect(newPages[1].render).not.toHaveBeenCalled()
  showPage(container, 2)
  expect(await screen.findByRole('button', { name: 'Xoá: thanh toán' })).toHaveAttribute('aria-pressed', 'true')
})

it('keeps sized placeholders without IntersectionObserver', async () => {
  vi.stubGlobal('IntersectionObserver', undefined)
  const { container } = render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('2 thay đổi được đánh dấu.')
  expect(container.querySelector('[data-page-number="2"]')).toHaveStyle({ width: '600px', height: '800px' })
  expect(container.querySelector('canvas')).toBeNull()
})
