import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { reconcileCorrections } from './ocr'
import { reasonLabel } from './semanticStage'
import { makeResult } from './test/fixtures'
import type { OcrPage, StructuredResult } from './types'

const pdfJs = vi.hoisted(() => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }))
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => pdfJs)

function makePdfPage(str = '') {
  return {
    view: [0, 0, 595, 842],
    getViewport: ({ scale }: { scale: number }) => ({
      width: 595 * scale,
      height: 842 * scale,
      convertToViewportPoint: (x: number, y: number) => [x * scale, y * scale],
    }),
    getTextContent: vi.fn(async () => ({
      items: str ? [{ str, transform: [12, 0, 0, 12, 50, 700], width: 200, height: 12, fontName: 'f1' }] : [],
      styles: { f1: { fontFamily: 'sans-serif' } },
    })),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
    cleanup: vi.fn(),
  }
}

function makeOcrComparisonResult(options?: { corrected?: boolean }): StructuredResult {
  const base = makeResult()
  const corrected = options?.corrected ?? false
  const newText = corrected ? 'Giá trị dịch vụ là 15.000.000 đồng.' : 'Giá trị dịch vụ là l5.000.000 đồng.'
  const newOcrPage: OcrPage = {
    page_number: 1,
    status: corrected ? 'ok' : 'low_confidence',
    engine: 'paddleocr',
    mean_confidence: corrected ? 0.96 : 0.72,
    width: 595,
    height: 842,
    lines: [
      {
        id: 'p1-l1',
        text: newText,
        bbox: [50, 120, 320, 134],
        confidence: corrected ? 1 : 0.61,
        needs_review: !corrected,
        corrected,
        ocr_text: corrected ? 'Giá trị dịch vụ là l5.000.000 đồng.' : undefined,
      },
    ],
  }
  const failedPage: OcrPage = {
    page_number: 2,
    status: 'failed',
    engine: 'paddleocr',
    mean_confidence: null,
    width: 595,
    height: 842,
    lines: [],
    message: 'Ảnh scan bị mờ.',
  }
  return {
    ...base,
    warnings: ['OCR_PAGES:old=1;new=1,2', 'OCR_FAILED_PAGES:new=2', 'OCR_LOW_CONFIDENCE:new=1'],
    old_document: {
      ...base.old_document,
      source_type: 'PDF_DIGITAL',
      page_count: 1,
      page_dimensions: [{ page_number: 1, width: 595, height: 842, rotation: 0 }],
      nodes: [{
        ...base.old_document.nodes[0],
        node_id: 'n1',
        own_text: 'Giá trị dịch vụ là 10.000.000 đồng.',
        source_segments: [{ page: 1, own_start: 0, own_end: 35, clean_start: 0, clean_end: 35, raw_start: 0, raw_end: 35, raw_exact: true }],
      }],
    },
    new_document: {
      ...base.new_document,
      source_type: 'PDF_DIGITAL',
      page_count: 2,
      page_dimensions: [
        { page_number: 1, width: 595, height: 842, rotation: 0 },
        { page_number: 2, width: 595, height: 842, rotation: 0 },
      ],
      ocr_pages: [newOcrPage, failedPage],
      nodes: [{
        ...base.new_document.nodes[0],
        node_id: 'n1',
        own_text: newText,
        source_segments: [{ page: 1, own_start: 0, own_end: newText.length, clean_start: 0, clean_end: newText.length, raw_start: 0, raw_end: newText.length, raw_exact: true }],
      }],
    },
    alignments: [{
      ...base.alignments[0],
      old_node_id: 'n1',
      new_node_id: 'n1',
      category: 'MODIFIED',
      word_changes: [{ type: 'replace', old_span: { start: 19, end: 29 }, new_span: { start: 19, end: 29 } }],
    }],
    ocr_review: corrected ? [] : [{ row: 0, change: 0, reason: 'ocr_low_confidence' }],
  }
}

function submitPdfComparison() {
  render(<App />)
  fireEvent.click(screen.getByRole('tab', { name: 'PDF (kể cả bản scan)' }))
  fireEvent.change(screen.getByLabelText(/Phiên bản cũ/), {
    target: { files: [new File(['old'], 'old.pdf', { type: 'application/pdf' })] },
  })
  fireEvent.change(screen.getByLabelText(/Phiên bản mới/), {
    target: { files: [new File(['new'], 'new.pdf', { type: 'application/pdf' })] },
  })
  fireEvent.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.stubGlobal('IntersectionObserver', class {
    observe() {}
    disconnect() {}
  })
  pdfJs.getDocument.mockImplementation(({ data }: { data: ArrayBuffer }) => {
    const label = new TextDecoder().decode(data)
    const pages = label === 'new' ? [makePdfPage(''), makePdfPage('')] : [makePdfPage('Giá trị dịch vụ là 10.000.000 đồng.')]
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

describe('OCR warning labels, two-tab restriction, Song song OCR UI, and cumulative re-compare', () => {
  it('translates OCR_PAGES, OCR_FAILED_PAGES, and OCR_LOW_CONFIDENCE warnings to Vietnamese', () => {
    expect(reasonLabel('OCR_PAGES:old=1,2;new=3')).toBe('Chữ được nhận dạng bằng OCR: bản cũ trang 1, 2; bản mới trang 3.')
    expect(reasonLabel('OCR_FAILED_PAGES:new=2')).toBe('Không nhận dạng được chữ: bản mới trang 2.')
    expect(reasonLabel('OCR_LOW_CONFIDENCE:old=4')).toBe('Chữ OCR độ tin cậy thấp, cần đối chiếu bản gốc: bản cũ trang 4.')
    // Combined top-level form from CONTRACT §2 (both sides in one code)
    expect(reasonLabel('OCR_FAILED_PAGES:old=1;new=2,3')).toBe('Không nhận dạng được chữ: bản cũ trang 1; bản mới trang 2, 3.')
    expect(reasonLabel('OCR_LOW_CONFIDENCE:old=1,2;new=1')).toBe('Chữ OCR độ tin cậy thấp, cần đối chiếu bản gốc: bản cũ trang 1, 2; bản mới trang 1.')
  })

  it('retains unacknowledged edits by side and only accepts matching normalized text', () => {
    const result = makeOcrComparisonResult({ corrected: true })
    const text = 'Giá trị dịch vụ là 15.000.000 đồng.'
    const edit = text.normalize('NFD').replace(' ', '  ')
    const sent = { old: { 'p1-l1': text }, new: { 'p1-l1': edit, 'p2-l1': 'không' } }
    expect(reconcileCorrections(sent, result)).toEqual({
      applied: { old: {}, new: { 'p1-l1': edit } },
      pending: { old: sent.old, new: { 'p2-l1': 'không' } },
    })
    sent.new['p1-l1'] = text.replace('15', '-15')
    expect(reconcileCorrections(sent, result).pending).toEqual(sent)
    expect(reconcileCorrections(sent, makeOcrComparisonResult()).pending).toEqual(sent)
  })

  it.each([false, true])('preserves tab and edits across OCR re-compare, timeout before success: %s', async (timeout) => {
    const initialPayload = makeOcrComparisonResult({ corrected: false })
    const updatedPayload = makeOcrComparisonResult({ corrected: true })
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(initialPayload), { status: 200 }))
    if (timeout) {
      const missing = makeOcrComparisonResult()
      missing.alignments = []
      missing.old_document.nodes = []
      missing.new_document.nodes = []
      missing.new_document.ocr_pages![0].status = 'timeout'
      missing.new_document.ocr_pages![0].lines = []
      fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(missing), { status: 200 }))
    }
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(updatedPayload), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    submitPdfComparison()

    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    await act(() => vi.dynamicImportSettled())

    // Only 2 tabs exist and Bản gốc is active by default for PDF
    const modeGroup = screen.getByRole('group', { name: 'Chế độ hiển thị' })
    const tabs = within(modeGroup).getAllByRole('button')
    expect(tabs.map((b) => b.textContent)).toEqual(['Bản gốc', 'Song song'])
    expect(within(modeGroup).getByRole('button', { name: 'Bản gốc' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: 'Gộp' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Toàn văn' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Overlay' })).toBeNull()

    // Warning menu displays translated OCR warnings
    fireEvent.click(screen.getByRole('button', { name: /cảnh báo/ }))
    const warnList = screen.getByRole('status', { name: 'Danh sách cảnh báo' })
    expect(warnList).toHaveTextContent('Chữ được nhận dạng bằng OCR: bản cũ trang 1; bản mới trang 1, 2.')
    expect(warnList).toHaveTextContent('Không nhận dạng được chữ: bản mới trang 2.')
    expect(warnList).toHaveTextContent('Chữ OCR độ tin cậy thấp, cần đối chiếu bản gốc: bản mới trang 1.')
    // Blocking warning (OCR failed) comes first
    expect(within(warnList).getAllByRole('listitem')[0]).toHaveTextContent('Không nhận dạng được chữ')

    // Switch to Song song: OCR summary banner + "Mở trong Bản gốc" + per-change OCR count pill
    fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
    const sbsBanner = screen.getByRole('region', { name: 'Tóm tắt OCR' })
    expect(sbsBanner).toHaveTextContent(/2 trang/)
    expect(sbsBanner).toHaveTextContent(/1 trang chưa xử lý được/)
    expect(sbsBanner).toHaveTextContent(/1 dòng cần đối chiếu/)
    expect(screen.getAllByText('1 thay đổi cần đối chiếu OCR').length).toBeGreaterThan(0)

    expect(document.querySelectorAll('mark[data-ocr-verify]')).toHaveLength(2)

    // Click "Mở trong Bản gốc" returns to Bản gốc
    fireEvent.click(within(sbsBanner).getByRole('button', { name: 'Mở trong Bản gốc' }))
    expect(within(modeGroup).getByRole('button', { name: 'Bản gốc' })).toHaveAttribute('aria-pressed', 'true')

    // Wait for Bản gốc OCR mark to load (located via buildOcrPageTextItems!)
    await screen.findByText('Đã đánh dấu 1 vị trí trên trang.')
    const textarea = screen.getByLabelText('Sửa chữ nhận dạng') as HTMLTextAreaElement
    expect(textarea.value).toBe('Giá trị dịch vụ là l5.000.000 đồng.')

    fireEvent.change(textarea, { target: { value: 'Giá trị dịch vụ là 15.000.000 đồng.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Lưu sửa' }))
    fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
    expect(screen.getByRole('region', { name: 'Tóm tắt OCR' })).toHaveTextContent('1 dòng đã lưu sửa')
    fireEvent.click(screen.getByRole('button', { name: 'Mở trong Bản gốc' }))
    expect(await screen.findByLabelText('Sửa chữ nhận dạng')).toHaveValue('Giá trị dịch vụ là 15.000.000 đồng.')
    const recompareBtn = screen.getByRole('button', { name: 'Cập nhật so sánh (1 sửa)' })

    await act(async () => {
      fireEvent.click(recompareBtn)
    })

    // Second fetch sent ocr_corrections FormData field with our correction
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const [, secondReq] = fetchMock.mock.calls[1]
    expect(secondReq.body).toBeInstanceOf(FormData)
    expect((secondReq.body as FormData).get('ocr_corrections')).toBe(JSON.stringify({
      old: {},
      new: { 'p1-l1': 'Giá trị dịch vụ là 15.000.000 đồng.' },
    }))

    if (timeout) {
      expect(await screen.findByText(/Kết quả chưa áp dụng hết/)).toBeVisible()
      fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Thử lại cập nhật OCR (1 dòng)' }))
      })
      expect(fetchMock).toHaveBeenCalledTimes(3)
      expect(fetchMock.mock.calls[2][1].body.get('ocr_corrections')).toBe(secondReq.body.get('ocr_corrections'))
      expect(screen.queryByText(/Kết quả chưa áp dụng hết/)).toBeNull()
      fireEvent.click(screen.getByRole('button', { name: 'Bản gốc' }))
    }

    // Tab stays on Bản gốc and corrected line displays "Chữ OCR đã sửa"
    expect(within(modeGroup).getByRole('button', { name: 'Bản gốc' })).toHaveAttribute('aria-pressed', 'true')
    expect(await screen.findAllByText('Chữ OCR đã sửa')).not.toHaveLength(0)
  })

  it('locks saved corrections during re-compare and lets a new draft be saved after it', async () => {
    const initialPayload = makeOcrComparisonResult()
    const updatedPayload = makeOcrComparisonResult({ corrected: true })
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(initialPayload), { status: 200 }))
    let finishComparison!: (response: Response) => void
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => {
      finishComparison = resolve
    }))
    vi.stubGlobal('fetch', fetchMock)

    submitPdfComparison()
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
    await act(() => vi.dynamicImportSettled())
    const textarea = await screen.findByLabelText('Sửa chữ nhận dạng')
    const firstCorrection = 'Giá trị dịch vụ là 15.000.000 đồng.'
    fireEvent.change(textarea, { target: { value: firstCorrection } })
    fireEvent.click(screen.getByRole('button', { name: 'Lưu sửa' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cập nhật so sánh (1 sửa)' }))

    expect(screen.getByRole('button', { name: 'Hoàn tác' })).toBeDisabled()
    const nextDraft = 'Giá trị dịch vụ là -15.000.000 đồng.'
    fireEvent.change(textarea, { target: { value: nextDraft } })
    expect(screen.getByRole('button', { name: 'Lưu sửa' })).toBeDisabled()

    await act(async () => finishComparison(new Response(JSON.stringify(updatedPayload), { status: 200 })))
    expect(screen.getByLabelText('Sửa chữ nhận dạng')).toHaveValue(nextDraft)
    const save = screen.getByRole('button', { name: 'Lưu sửa' })
    expect(save).toBeEnabled()
    fireEvent.click(save)
    expect(screen.getByRole('button', { name: 'Cập nhật so sánh (1 sửa)' })).toBeEnabled()
  })
})
