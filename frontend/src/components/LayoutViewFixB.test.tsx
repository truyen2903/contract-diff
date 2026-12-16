import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { LayoutMark, LayoutPlan } from '../layoutMarks'
import type { OverlayFiles } from '../overlay'
import { makeResult } from '../test/fixtures'
import type { CompactNode, OcrPage, StructuredResult } from '../types'
import LayoutView from './LayoutView'

const pdfJs = vi.hoisted(() => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }))
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => pdfJs)

const plan = vi.hoisted(() => ({ marks: [] as LayoutMark[] }))
vi.mock('../layoutMarks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../layoutMarks')>()
  return {
    ...actual,
    locateChanges: (): LayoutPlan => ({ marks: plan.marks, unlocated: 0 }),
    fragmentRect: (_item: unknown, start: number, end: number) => [10 + start, 40, 10 + end, 20],
  }
})

const files: OverlayFiles = {
  old: new File(['old'], 'old.pdf', { type: 'application/pdf' }),
  new: new File(['new'], 'new.pdf', { type: 'application/pdf' }),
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
      items: [{ str: 'Giá 10.000.000 đồng, Vật tư', transform: [1, 0, 0, 1, 10, 20], width: 200, height: 20, fontName: 'f1' }],
      styles: { f1: { fontFamily: 'sans-serif' } },
    })),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
    cleanup: vi.fn(),
  }
}

function clause(id: string, label: string, text: string): CompactNode {
  return {
    node_id: id, node_type: 'CLAUSE', parent_id: null, own_text: text, section_context: null,
    number_label: label, title: null, warnings: [], body_offset: 0, raw_offsets_exact: true,
    source_segments: [{ page: 1, own_start: 0, own_end: text.length, clean_start: 0, clean_end: text.length, raw_start: 0, raw_end: text.length, raw_exact: true }],
  }
}

const ocrPage: OcrPage = {
  page_number: 1,
  status: 'low_confidence',
  engine: 'tesseract',
  mean_confidence: 0.8,
  width: 600,
  height: 800,
  lines: [{ id: 'p1-l1', text: 'Giá 10.000.000 đồng, Vật tư', bbox: [10, 20, 300, 40], confidence: 0.7, needs_review: true, corrected: false }],
}

function makeOcrResult(overrides: Partial<StructuredResult> = {}): StructuredResult {
  const base = makeResult()
  const dims = [{ page_number: 1, width: 600, height: 800, rotation: 0 }, { page_number: 2, width: 600, height: 800, rotation: 0 }]
  const oldText = 'Giá 20.000.000 đồng, vật tư'
  const newText = 'Giá 10.000.000 đồng, Vật tư'
  return {
    ...base,
    old_document: { ...base.old_document, source_type: 'PDF_DIGITAL', page_count: 2, page_dimensions: dims, nodes: [clause('o1', '1', oldText)] },
    new_document: {
      ...base.new_document, source_type: 'PDF_DIGITAL', page_count: 2, page_dimensions: dims,
      nodes: [clause('n1', '1', newText), clause('n2', '2', 'Đoạn chỉ có ở bản mới')], ocr_pages: [ocrPage],
    },
    alignments: [
      {
        ...base.alignments[0], old_node_id: 'o1', new_node_id: 'n1', review_priority: 'CRITICAL', needs_review: true,
        review_reasons: ['MONEY_CHANGE_MATERIAL', 'UNEXPLAINED_NUMBER_CHANGE', 'AMBIGUOUS_ENTITY', 'TEXT_EDIT'],
        word_changes: [
          { type: 'replace', old_span: { start: 4, end: 14 }, new_span: { start: 4, end: 14 } },
          { type: 'replace', old_span: { start: 21, end: 24 }, new_span: { start: 21, end: 24 } },
        ],
      },
      {
        ...base.alignments[0], old_node_id: null, new_node_id: 'n2', category: 'UNCOMPARED', word_changes: [],
        needs_review: true, review_reasons: ['OCR_PAGE_UNCOMPARED'], warnings: ['OCR_PAGE_UNCOMPARED'],
        uncompared: { failed_side: 'old', pages: [2] },
      },
    ],
    ocr_review: [
      { row: 0, change: 0, reason: 'ocr_source' },
      { row: 0, change: 1, reason: 'ocr_variant' },
    ],
    ...overrides,
  }
}

const moneyMark: LayoutMark = {
  kind: 'replace', rowIndex: 0, label: 'Đổi: 10.000.000', text: '10.000.000', otherText: '20.000.000',
  changeId: 'r0:w0', changeIds: ['r0:w0'], fragments: [{ pageNumber: 1, item: 0, start: 4, end: 14 }],
}
const accentMark: LayoutMark = {
  kind: 'replace', rowIndex: 0, label: 'Đổi: Vật', text: 'Vật', otherText: 'vật',
  changeId: 'r0:w1', changeIds: ['r0:w1'], fragments: [{ pageNumber: 1, item: 0, start: 21, end: 24 }],
}
const uncomparedMark: LayoutMark = {
  kind: 'uncompared', rowIndex: 1, label: 'Chưa so sánh được: Đoạn chỉ có', text: 'Đoạn chỉ có ở bản mới', otherText: null,
  changeId: 'r1:uncompared', changeIds: ['r1:uncompared'], fragments: [{ pageNumber: 1, item: 0, start: 0, end: 4 }],
}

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
  observers.length = 0
  plan.marks = [moneyMark, accentMark, uncomparedMark]
  vi.stubGlobal('IntersectionObserver', class {
    targets = new Set<Element>()
    constructor(callback: IntersectionObserverCallback) {
      observers.push({ targets: this.targets, callback })
    }
    observe(target: Element) { this.targets.add(target) }
    disconnect() { this.targets.clear() }
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  pdfJs.getDocument.mockImplementation(() => {
    const pages = [pdfPage(), pdfPage()]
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

function detail() {
  return screen.getByRole('region', { name: /Chi tiết/ })
}

it('2b: shows the OCR misreading reason only for the selected change, never for the money change', async () => {
  const { container } = render(<LayoutView result={makeOcrResult()} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 3 vị trí trên trang.')
  await showPage(container, 1)

  // Money change selected: discreet "Nguồn: OCR", no "Cần đối chiếu bản gốc", no misreading reason
  fireEvent.click(await screen.findByRole('button', { name: 'Đổi: 10.000.000' }))
  expect(within(detail()).getByText('Nguồn: OCR')).toBeInTheDocument()
  expect(within(detail()).queryByText(/Có thể chỉ do OCR đọc nhầm/)).toBeNull()
  expect(within(detail()).queryByText('Cần đối chiếu bản gốc', { selector: 'strong' })).toBeNull()
  // OCR block exists but stays collapsed for a change that does not need OCR verification
  expect(container.querySelector('.detail-ocr-box')).not.toHaveAttribute('open')

  // Accent-only change selected: reason shown first, OCR block open
  fireEvent.click(await screen.findByRole('button', { name: 'Đổi: Vật' }))
  const reasons = within(detail()).getByText('Cần đối chiếu bản gốc', { selector: 'strong' }).parentElement!
  expect(within(reasons).getAllByRole('listitem')[0]).toHaveTextContent(/Có thể chỉ do OCR đọc nhầm/)
  expect(container.querySelector('.detail-ocr-box')).toHaveAttribute('open')
})

it('detail panel: clause title sits in the header bar, at most 3 reasons with "Xem thêm"', async () => {
  const { container } = render(<LayoutView result={makeOcrResult()} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 3 vị trí trên trang.')
  await showPage(container, 1)
  fireEvent.click(await screen.findByRole('button', { name: 'Đổi: Vật' }))

  const header = container.querySelector('.layout-detail-header')!
  expect(within(header as HTMLElement).getByText('Khoản 1')).toBeInTheDocument()
  expect(container.querySelector('.layout-detail-body .detail-clause-ref')).toBeNull()

  const box = container.querySelector('.detail-review-box') as HTMLElement
  expect(within(box).getAllByRole('listitem')).toHaveLength(3)
  fireEvent.click(within(box).getByRole('button', { name: 'Xem thêm (2)' }))
  expect(within(box).getAllByRole('listitem')).toHaveLength(5)
})

it('§5: "Xác nhận đúng" confirms a line without editing; "Lưu sửa" appears only after editing', async () => {
  const onRecompare = vi.fn(async () => true)
  const { container } = render(
    <LayoutView result={makeOcrResult()} files={files} selected={0} onSelect={vi.fn()} onRecompare={onRecompare} />,
  )
  await screen.findByText('Đã đánh dấu 3 vị trí trên trang.')
  await showPage(container, 1)
  fireEvent.click(await screen.findByRole('button', { name: 'Đổi: Vật' }))

  expect(screen.queryByRole('button', { name: 'Lưu sửa' })).toBeNull()
  const textarea = screen.getByLabelText('Sửa chữ nhận dạng') as HTMLTextAreaElement
  fireEvent.change(textarea, { target: { value: 'Giá 10.000.000 đồng, vật tư' } })
  expect(screen.getByRole('button', { name: 'Lưu sửa' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Xác nhận đúng/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Bỏ thay đổi' }))
  expect(screen.queryByRole('button', { name: 'Lưu sửa' })).toBeNull()

  fireEvent.click(screen.getByRole('button', { name: /Xác nhận đúng/ }))
  expect(within(container.querySelector('.detail-ocr-box') as HTMLElement).getByText('Đã xác nhận')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Xác nhận đúng/ })).toBeNull()
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Cập nhật so sánh (1 sửa)' }))
  })
  expect(onRecompare).toHaveBeenCalledWith({ old: {}, new: { 'p1-l1': 'Giá 10.000.000 đồng, Vật tư' } })
})

it('3a: an uncompared mark is labelled with side/page, never as Thêm/Xoá, and the legend explains it', async () => {
  const { container } = render(<LayoutView result={makeOcrResult()} files={files} selected={1} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 3 vị trí trên trang.')
  await showPage(container, 1)
  fireEvent.click(await screen.findByRole('button', { name: /^Chưa so sánh được: Đoạn/ }))
  expect(within(detail()).getByText('Chưa so sánh được (trang OCR lỗi, bản cũ trang 2)')).toHaveClass('detail-kind-badge')
  expect(within(detail()).queryByText('Đã thêm')).toBeNull()
  expect(within(detail()).queryByText('Văn bản được thêm')).toBeNull()
  const legend = screen.getByLabelText('Chú giải thay đổi')
  expect(within(legend).getByText(/Chưa so sánh được/)).toBeInTheDocument()
  expect(within(legend).getByText(/Cần đối chiếu bản gốc/)).toBeInTheDocument()
})

it('OCR_UNAVAILABLE: one blocking chip per side in "Trang cần xử lý", no "quá 0 giây"', async () => {
  const base = makeOcrResult()
  const failed = (page: number): OcrPage => ({
    page_number: page, status: 'timeout', engine: 'tesseract', mean_confidence: null, width: 600, height: 800, lines: [],
    message: 'Hết thời gian nhận dạng chữ cho cả tệp (quá 0 giây)',
  })
  const result = makeOcrResult({
    warnings: ['OCR_UNAVAILABLE:old', 'OCR_FAILED_PAGES:old=1,2'],
    old_document: { ...base.old_document, warnings: ['OCR_UNAVAILABLE:old', 'OCR_FAILED_PAGES:old=1,2'], ocr_pages: [failed(1), failed(2)] },
  })
  render(<LayoutView result={result} files={files} selected={0} onSelect={vi.fn()} />)
  await screen.findByText('Đã đánh dấu 3 vị trí trên trang.')
  const strip = screen.getByRole('region', { name: 'Trang cần xử lý' })
  expect(within(strip).getByRole('button', { name: 'Bản cũ · Chưa nhận dạng được chữ' })).toHaveClass('is-failed')
  expect(within(strip).queryByRole('button', { name: /Bản cũ · Trang/ })).toBeNull()

  fireEvent.click(screen.getByRole('button', { name: 'Bản cũ' }))
  await screen.findAllByText('Hết thời gian nhận dạng chữ cho cả tệp (quá giới hạn thời gian)')
  expect(screen.queryByText(/quá 0 giây/)).toBeNull()
})
