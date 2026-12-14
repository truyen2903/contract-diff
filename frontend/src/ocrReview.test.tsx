import { OcrPageCanvas } from './components/OcrPageCanvas'
import { downloadOcrExport } from './ocrExport'
import { ocrDetailMatches } from './ocrWorkspace'
import { scanEvidenceFixture, scanPageDetail } from './test/scanEvidence'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { makeResult } from './test/fixtures'
import { expectCspAllowedPageImage, pagePngBytes } from './test/ocrImage'
import type { OcrPageState, OcrPreview, OcrReview } from './types'

const root = '/api/v1/ocr/sessions'
const oldID = 'p7_mock_session_old'
const newID = 'p7_mock_session_new'
const path = `${root}/${oldID}`
const token = 'a'.repeat(43)
const terminal = { status: 'COMPLETE' as const, error_code: null, warning_codes: [] }
const preview = {
  page: 1, width_px: 200, height_px: 100, width_pt: 100, height_pt: 50,
  displayed_pt_to_px: [2, 0, 0, 2, 0, 0],
}
const recognition = {
  page: 1, recognition_revision: 'r1', status: 'COMPLETE', source: 'PDF_TEXT',
  requested_language: 'vie+eng', effective_language: null, text: 'A😀B\nÔ\t10',
  lines: [
    { line_id: 'line-1', span: [0, 3], source: 'PDF_TEXT', box: [5, 5, 90, 18], words: [] },
    { line_id: 'line-2', span: [4, 8], source: 'PDF_TEXT', box: null, words: [] },
  ],
  tables: [{ table_id: 'grid', line_ids: ['line-2'], box: [5, 20, 90, 45], assessment: 'CANDIDATE', rows: [] }],
  warnings: [{ code: 'OCR_CRITICAL_TOKEN_UNVERIFIED', detail: 'Kiểm tra số liệu', line_id: 'line-2' }],
  blank_suggested: false, wall_ms: 10,
}

function transport({ stale = false, failSave = false, loseSave = false, expireOnSave = false, source = 'PDF_TEXT',
  schedule = false, savedEdit = false } = {}) {
  const page: OcrPageState = {
    page: 1, preview_ready: true, preview_attempts: 1, recognition_attempts: 1, recognition_status: 'COMPLETE',
    last_preview_attempt: terminal, last_recognition_attempt: terminal, recognition_revision: 'r1',
    review_revision: null, review_status: 'UNREVIEWED', warning_codes: [],
    failed_attempt_warning_codes: ['OCR_FAILED'],
  }
  const old = { session_id: oldID, kind: 'SCAN', filename: 'gốc.pdf', page_count: schedule ? 2 : 1, revision: 's1',
    selection: schedule ? null : { first_page: 1, last_page: 1, language: 'vie+eng', policy: 'AUTO_MIXED' }, active: null,
    expires_at: '2030-01-01T00:00:00Z', pages: schedule ? [] : [page] }
  const newer = { ...old, session_id: newID, filename: 'new.pdf', kind: 'DIGITAL', pages: [], revision: 'n1', selection: null }
  const recognized = { ...recognition, source, lines: recognition.lines.map((line) => ({ ...line, source })) }
  let review: OcrReview | null = savedEdit ? {
    recognition_revision: 'r1', review_revision: 'v1', disposition: 'CHECKED_AGAINST_IMAGE',
    text: 'Thay đổi\nÔ\t10', excluded_line_ids: [],
    provenance_runs: [{ span: [0, 8], kind: 'USER_EDITED' }, { span: [9, 13], kind: 'PDF_TEXT', recognition_span: [4, 8] }],
    critical_spans: [], warning_codes: ['OCR_USER_EDITED'], failed_attempt_warning_codes: ['OCR_FAILED'],
  } : null
  if (review) {
    page.review_revision = review.review_revision
    page.review_status = review.disposition
    page.warning_codes = review.warning_codes
    page.failed_attempt_warning_codes = review.failed_attempt_warning_codes
  }
  let expired = false
  const fetch = vi.fn(async (url: string, init: RequestInit) => {
    if (init.method === 'DELETE') return new Response(null, { status: 204 })
    if (url === root) {
      const digital = (init.body as FormData).get('kind') === 'DIGITAL'
      return Response.json({ session: digital ? newer : old, session_token: digital ? 'b'.repeat(43) : token }, { status: 201 })
    }
    if (expired && url.startsWith(path)) {
      return Response.json({ error_code: 'OCR_SESSION_EXPIRED', detail: 'fixture' }, { status: 410 })
    }
    if (url === path) return Response.json(old)
    if (url === `${root}/${newID}`) return Response.json(newer)
    if (schedule && url === `${path}/selection`) {
      old.selection = JSON.parse(String(init.body))
      const pending = { status: 'PENDING' as const, error_code: null, warning_codes: [] }
      old.pages = [1, 2].map((number) => ({ ...page, page: number, preview_ready: false, preview_attempts: 0,
        recognition_attempts: 0, recognition_revision: null, recognition_status: null,
        last_preview_attempt: pending, last_recognition_attempt: pending }))
      return Response.json(old)
    }
    const stage = /\/pages\/(\d+)\/(preview|recognize)$/.exec(url)
    if (schedule && stage) {
      const current = old.pages.find((entry) => entry.page === Number(stage[1]))!
      if (stage[2] === 'preview') {
        Object.assign(current, { preview_ready: true, preview_attempts: 1, last_preview_attempt: terminal })
        return Response.json({ ...preview, page: current.page })
      }
      Object.assign(current, { recognition_attempts: 1, recognition_status: 'COMPLETE',
        recognition_revision: `r${current.page}`, last_recognition_attempt: terminal })
      return Response.json({ ...recognized, page: current.page, recognition_revision: current.recognition_revision,
        text: current.page === 1 ? recognized.text : 'Trang thứ hai',
        lines: current.page === 1 ? recognized.lines : [{ ...recognized.lines[0], span: [0, 13] }],
      })
    }
    if (url === `${path}/pages/1`) return Response.json({ state: page, preview: stale
      ? { ...preview, displayed_pt_to_px: [0, 2, -2, 0, 200, 0] } : preview, recognition: recognized, review })
    if (url === `${path}/pages/1/image`) {
      expect(new Headers(init.headers).get('Authorization')).toBe(`Bearer ${token}`)
      expect(init).toMatchObject({ method: 'GET', mode: 'same-origin', credentials: 'omit', cache: 'no-store', redirect: 'error' })
      return new Response(pagePngBytes(), { headers: { 'Content-Type': 'image/png' } })
    }
    if (url === `${path}/pages/1/review`) {
      if (failSave) return Response.json({ error_code: 'OCR_STALE_REVISION', detail: 'fixture' }, { status: 409 })
      if (expireOnSave) {
        expired = true
        return Response.json({ error_code: 'OCR_SESSION_EXPIRED', detail: 'fixture' }, { status: 410 })
      }
      const write = JSON.parse(String(init.body))
      page.review_revision = savedEdit ? 'v2' : 'v1'
      page.review_status = write.disposition
      old.revision = 's2'
      review = {
        ...write, review_revision: page.review_revision, provenance_runs: recognition.lines.map((line, index) =>
          index === 0 && write.text !== recognized.text ? { span: line.span, kind: 'USER_EDITED' }
            : { span: line.span, kind: source, recognition_span: line.span }),
        critical_spans: [], warning_codes: [], failed_attempt_warning_codes: [],
      }
      if (loseSave) throw new TypeError('Fixture dropped the response after commit')
      return Response.json({ review, revision: 's2' })
    }
    if (url === '/api/v1/comparisons/structured/ocr') {
      const range = { first_page: 1, last_page: 1 }
      const pageResult = {
        page: 1, review_status: null, recognition_status: null,
        recognition_revision: null, review_revision: null, recognition_source: null,
        provenance_runs: [{ span: [0, 14], kind: 'PDF_TEXT' }], critical_spans: [],
        warning_codes: [], failed_attempt_warning_codes: [], excluded_line_ids: [],
        edited_line_count: 0, edits: [], tables: [],
      }
      const base = makeResult()
      return Response.json({
        ...base,
        old_document: { ...base.old_document, page_count: 1, warnings: ['OCR_CONTENT_UNVERIFIED'], nodes: [{
          ...base.old_document.nodes[0], own_text: recognized.text,
          source_segments: [{
            page: 1, own_start: 0, own_end: 8, raw_start: 0, raw_end: 8, clean_start: 0, clean_end: 8, raw_exact: true,
          }],
        }] },
        new_document: { ...base.new_document, page_count: 1, source_type: 'PDF_DIGITAL' },
        warnings: ['OCR_CONTENT_UNVERIFIED'],
        scope_notice: 'Kết quả chỉ phản ánh các trang được đưa vào so sánh.',
        scan_ocr: { review_required: true, processing_status: 'COMPLETE', transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED',
          old: { kind: 'SCAN', physical_page_count: 1, revision: old.revision, selection: old.selection, range,
            pages: [{ ...pageResult, review_status: page.review_status, recognition_status: page.recognition_status,
              recognition_revision: page.recognition_revision, review_revision: page.review_revision,
              recognition_source: source, provenance_runs: review?.provenance_runs ?? [] }],
            warning_codes: [], edits_truncated: false },
          new: { kind: 'DIGITAL', physical_page_count: 1, revision: newer.revision, selection: range, range,
            pages: [pageResult], warning_codes: [], edits_truncated: false },
        },
      })
    }
    return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'fixture' }, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function drop(name: string, index = 0) {
  fireEvent.drop(screen.getAllByText('Kéo thả hoặc chọn tệp PDF')[index], {
    dataTransfer: { files: [new File(['fixture'], name, { type: 'application/pdf' })] },
  })
}

async function openReview() {
  render(<App />)
  fireEvent.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
  drop('gốc.pdf')
  fireEvent.click(await screen.findByRole('button', { name: /Xem và hiệu đính/ }))
  await screen.findByRole('textbox', { name: 'Dòng 1' })
  await screen.findByRole('img', { name: 'Ảnh gốc trang 1' })
}

function loadImage(width = 200, height = 100) {
  const image = screen.getByRole('img', { name: 'Ảnh gốc trang 1' })
  Object.defineProperties(image, { naturalWidth: { value: width }, naturalHeight: { value: height } })
  fireEvent.load(image)
}

beforeEach(() => {
  vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-review')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

it('projects displayed landscape coordinates once and refuses a wrapped row crop', async () => {
  const fetch = transport()
  await openReview()
  const image = screen.getByRole('img', { name: 'Ảnh gốc trang 1' })
  const src = expectCspAllowedPageImage(image)
  loadImage()
  const region = screen.getByRole('button', { name: 'Vị trí dòng 1 trên ảnh' })
  expect(region).toHaveStyle({ left: '5%', top: '10%', width: '85%', height: '26%' })
  fireEvent.click(region)
  expect(screen.getByRole('textbox', { name: 'Dòng 1' })).toHaveFocus()
  expect(screen.getByRole('img', { name: 'Vùng ảnh gốc dòng 1' }).style.backgroundImage).toContain(src)
  expect(screen.queryByRole('button', { name: 'Vị trí dòng 2 trên ảnh' })).not.toBeInTheDocument()
  fireEvent.keyDown(screen.getByRole('textbox', { name: 'Dòng 1' }), { key: 'ArrowDown', altKey: true })
  expect(screen.getByRole('textbox', { name: 'Dòng 2' })).toHaveFocus()
  fireEvent.focus(screen.getByRole('textbox', { name: 'Dòng 2' }))
  expect(screen.getByText(/không có vùng ảnh một dòng/i)).toBeVisible()
  expect(screen.getByText(/Cảnh báo từ lần thử lỗi: .*thất bại trên một số trang scan/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Đóng hiệu đính' }))
  expect(image).not.toBeInTheDocument()
  expect(fetch.mock.calls.find(([url]) => url === `${path}/pages/1/image`)?.[1].signal?.aborted).toBe(true)
  expect(URL.createObjectURL).not.toHaveBeenCalled()
})

it('keeps the image but refuses stale transforms', async () => {
  transport({ stale: true })
  await openReview()
  await screen.findByRole('img', { name: 'Ảnh gốc trang 1' })
  loadImage()
  expect(screen.getByRole('img', { name: 'Ảnh gốc trang 1' })).toBeVisible()
  expect(screen.getByText(/tọa độ.*không khớp/i)).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Vị trí dòng 1 trên ảnh' })).not.toBeInTheDocument()
})

it('refuses projection when the PNG intrinsic size disagrees with its preview', async () => {
  transport()
  await openReview()
  loadImage(100, 200)
  expect(screen.getByText(/tọa độ.*không khớp/i)).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Vị trí dòng 1 trên ảnh' })).not.toBeInTheDocument()
})

it('protects IME and surrogate pairs, splits with code-point offsets, and recovers a stale draft across mode switches', async () => {
  const fetch = transport({ failSave: true })
  await openReview()
  loadImage()
  const line = screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Dòng 1' })
  expect(line).toHaveValue('A😀B')
  line.setSelectionRange(3, 3)
  fireEvent.compositionStart(line)
  fireEvent.keyDown(line, { key: 'Enter', shiftKey: true })
  expect(line).toHaveValue('A😀B')
  fireEvent.compositionEnd(line)
  line.setSelectionRange(2, 2)
  fireEvent.keyDown(line, { key: 'Enter', shiftKey: true })
  expect(line).toHaveValue('A😀B')
  line.setSelectionRange(3, 3)
  fireEvent.keyDown(line, { key: 'Enter', shiftKey: true })
  expect(line).toHaveValue('A😀')
  expect(screen.getByRole('textbox', { name: 'Dòng 2' })).toHaveValue('B')
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }))
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.endsWith('/review'))).toBe(true))
  const init = fetch.mock.calls.find(([url]) => url.endsWith('/review'))![1]
  expect(JSON.parse(String(init.body))).toEqual({
    recognition_revision: 'r1', expected_review_revision: null, disposition: 'CHECKED_AGAINST_IMAGE',
    excluded_line_ids: [], text: 'A😀\nB\nÔ\t10',
  })
  await screen.findByText(/phiên bản.*đã thay đổi/i)
  fireEvent.click(screen.getByRole('tab', { name: 'Văn bản' }))
  fireEvent.click(screen.getByRole('tab', { name: 'PDF Scan / OCR' }))
  expect(await screen.findByRole('textbox', { name: 'Dòng 2' })).toHaveValue('B')
})

it('copies the warning-bearing UTF-8 view and hands off only committed references with separate capability headers', async () => {
  const fetch = transport()
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  await openReview()
  loadImage()
  fireEvent.click(screen.getByRole('button', { name: 'Sao chép văn bản' }))
  await waitFor(() => expect(writeText).toHaveBeenCalled())
  expect(writeText.mock.calls[0][0]).toMatch(/^\[CẢNH BÁO: OCR thử nghiệm \(Experimental\)\]/u)
  expect(writeText.mock.calls[0][0]).toContain('A😀B\nÔ\t10')
  const clickDownload = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
  fireEvent.click(screen.getByRole('button', { name: 'Tải văn bản (.txt)' }))
  expect(clickDownload).toHaveBeenCalledOnce()
  const download = vi.mocked(URL.createObjectURL).mock.calls.at(-1)?.[0] as Blob
  expect(download.type).toBe('text/plain;charset=utf-8')
  expect(new TextDecoder('utf-8', { fatal: true }).decode(await download.arrayBuffer())).toBe(writeText.mock.calls[0][0])
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }))
  await screen.findByText('Đã lưu bản đối chiếu.')
  fireEvent.click(screen.getByRole('button', { name: /Đưa sang so sánh/ }))
  fireEvent.change(screen.getByLabelText('Loại PDF — Phiên bản mới'), { target: { value: 'DIGITAL' } })
  drop('new.pdf')
  const compare = await screen.findByRole('button', { name: /So sánh hai phiên bản →/ })
  await waitFor(() => expect(compare).toBeEnabled())
  fireEvent.change(screen.getByRole('textbox', { name: 'Dòng 1' }), { target: { value: 'Chưa lưu' } })
  expect(compare).toBeDisabled()
  fireEvent.change(screen.getByRole('textbox', { name: 'Dòng 1' }), { target: { value: 'A😀B' } })
  fireEvent.change(screen.getByLabelText('Khoảng gửi đi — Phiên bản cũ'), { target: { value: '1-1' } })
  fireEvent.click(compare)
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  fireEvent.click(screen.getByRole('button', { name: 'Song song' }))
  fireEvent.click(screen.getByRole('button', { name: 'Chi tiết' }))
  fireEvent.click(screen.getByRole('button', { name: /Xem ngữ cảnh ảnh gốc/ }))
  const image = await screen.findByRole('img', { name: 'Ảnh gốc · Bản cũ · Trang 1' })
  Object.defineProperties(image, { naturalWidth: { value: 200 }, naturalHeight: { value: 100 } })
  fireEvent.load(image)
  expect(screen.getByRole('img', { name: 'Vùng dòng gốc · Bản cũ · Trang 1' })).toBeVisible()
  fireEvent.keyDown(screen.getByRole('button', { name: /Ẩn ngữ cảnh ảnh gốc/ }), { key: 'Escape' })
  expect(screen.getByRole('button', { name: 'Chi tiết' })).toHaveFocus()
  expect(screen.queryByRole('img', { name: 'Vùng dòng gốc · Bản cũ · Trang 1' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Quay lại không gian OCR' }))
  expect(await screen.findByRole('textbox', { name: 'Dòng 1' })).toHaveValue('A😀B')
  expect(fetch.mock.calls.filter(([url]) => url === path + '/pages/1')).toHaveLength(1)
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url === '/api/v1/comparisons/structured/ocr')).toBe(true))
  const init = fetch.mock.calls.find(([url]) => url === '/api/v1/comparisons/structured/ocr')![1]
  const headers = new Headers(init.headers)
  expect(headers.get('X-OCR-Old-Token')).toBe(token)
  expect(headers.get('X-OCR-New-Token')).toBe('b'.repeat(43))
  expect(headers.has('Authorization')).toBe(false)
  expect(JSON.parse(String(init.body))).toEqual({
    operation_id: expect.stringMatching(/^[a-f0-9-]{36}$/),
    old: { session_id: oldID, revision: 's2', range: { first_page: 1, last_page: 1 } },
    new: { session_id: newID, revision: 'n1' },
  })
  expect(fetch.mock.calls.filter(([url]) => url === root)).toHaveLength(2)
  expect(fetch.mock.calls.filter(([url]) => /\/(preview|recognize)$/.test(url))).toHaveLength(0)
})

it('reconciles a committed review whose PUT response was lost without writing again', async () => {
  const fetch = transport({ loseSave: true, source: 'OCR' })
  await openReview()
  loadImage()
  expect(screen.getAllByText('OCR thử nghiệm').length).toBeGreaterThan(0)
  fireEvent.change(screen.getByRole('textbox', { name: 'Dòng 1' }), { target: { value: 'A😀C' } })
  expect(screen.getByText('Đã chỉnh sửa thủ công')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }))
  await screen.findByText('Đã lưu bản đối chiếu.')
  expect(screen.queryByText(/Bản nháp chưa lưu/)).not.toBeInTheDocument()
  expect(fetch.mock.calls.filter(([url]) => url.endsWith('/review'))).toHaveLength(1)
  expect(fetch.mock.calls.filter(([url]) => /\/(preview|recognize)$/.test(url))).toHaveLength(0)
})

it('retains editable local text and exports the draft with a cached-page notice after expiry', async () => {
  const fetch = transport({ expireOnSave: true })
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  await openReview()
  loadImage()
  fireEvent.change(screen.getByRole('textbox', { name: 'Dòng 1' }), { target: { value: 'Bản nháp 😀' } })
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }))
  await screen.findByText(/phiên tệp tạm trên máy chủ không còn khả dụng/i)
  expect(screen.getByRole('textbox', { name: 'Dòng 1' })).toHaveValue('Bản nháp 😀')
  expect(screen.getByRole('button', { name: /Đưa sang so sánh/ })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Sao chép văn bản' }))
  await waitFor(() => expect(writeText).toHaveBeenCalled())
  const payload = writeText.mock.calls[0][0]
  expect(payload).toContain('Trang có dữ liệu lưu trong bộ nhớ: 1')
  expect(payload).toContain('Bản nháp 😀\nÔ\t10')
  expect(payload).toContain('Dòng 1: Đã chỉnh sửa thủ công')
  expect(payload).toContain('thất bại trên một số trang scan')
  expect(fetch.mock.calls.filter(([url]) => url.endsWith('/review'))).toHaveLength(1)
})

it('exports every retained scheduler transcript without opening each page', async () => {
  const fetch = transport({ schedule: true })
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  render(<App />)
  fireEvent.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
  drop('gốc.pdf')
  fireEvent.click(await screen.findByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
  await screen.findByText('Đã nhận dạng văn bản OCR (2/2 trang)')
  fireEvent.click(await screen.findByRole('button', { name: /Xem và hiệu đính/ }))
  await screen.findByRole('textbox', { name: 'Dòng 1' })
  fireEvent.click(screen.getByRole('button', { name: 'Sao chép văn bản' }))
  await waitFor(() => expect(writeText).toHaveBeenCalled())
  expect(writeText.mock.calls[0][0]).toContain('--- Trang 2 ---')
  expect(writeText.mock.calls[0][0]).toContain('Trang thứ hai')
  expect(fetch.mock.calls.some(([url]) => url === `${path}/pages/2`)).toBe(false)
})

it('loads fresh image data after a preview refresh following a fetch failure', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ error_code: 'SERVER_BUSY' }, { status: 503 }))
    .mockImplementation(async () => new Response(pagePngBytes(), { headers: { 'Content-Type': 'image/png' } }))
  vi.stubGlobal('fetch', fetch)
  const props = {
    page: 1, preview: { ...preview, displayed_pt_to_px: [2, 0, 0, 2, 0, 0] } as OcrPreview,
    capability: { sessionId: oldID, token }, lines: [], active: null,
    onSelect: vi.fn(), onImageReady: vi.fn(), onError: vi.fn(),
  }
  const { rerender } = render(<OcrPageCanvas {...props} />)
  await screen.findByRole('alert')
  rerender(<OcrPageCanvas {...props} preview={{ ...props.preview }} />)
  await screen.findByRole('img', { name: 'Ảnh gốc trang 1' })
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('alert')).toBeNull()
})

it('recognizes cached page detail from before a failed recognition retry as stale', () => {
  const detail = scanPageDetail(scanEvidenceFixture())
  expect(ocrDetailMatches(detail, { ...detail.state, recognition_attempts: 2 })).toBe(false)
})

it.each([
  ['.pdf', 'ocr.txt'],
  ['..a:b*c?d"e<f>g|h/i\\j\u0001.pdf', 'abcdefghij-ocr.txt'],
])('sanitizes the OCR export filename %s', (filename, expected) => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe(expected)
  })
  vi.useFakeTimers()
  try {
    downloadOcrExport('content', filename)
    expect(click).toHaveBeenCalledOnce()
  } finally {
    vi.runOnlyPendingTimers()
    vi.useRealTimers()
  }
})

it('replaces review warnings in the banner and export after restoring the original OCR', async () => {
  transport({ savedEdit: true })
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  await openReview()
  loadImage()
  const warning = /Có văn bản đã chỉnh sửa thủ công/
  expect(screen.getByText(warning)).toBeVisible()
  expect(screen.getByText(/Cảnh báo từ lần thử lỗi/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Hoàn tác về OCR gốc' }))
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }))
  await screen.findByText('Đã lưu bản đối chiếu.')
  expect(screen.queryByText(warning)).toBeNull()
  expect(screen.queryByText(/Cảnh báo từ lần thử lỗi/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Sao chép văn bản' }))
  await waitFor(() => expect(writeText).toHaveBeenCalledOnce())
  expect(writeText.mock.calls[0][0]).not.toMatch(warning)
  expect(writeText.mock.calls[0][0]).not.toContain('Cảnh báo từ lần thử lỗi')
})
