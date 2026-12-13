import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'

const pdfModule = vi.hoisted(() => vi.fn())
vi.mock('pdfjs-dist/legacy/build/pdf.mjs', () => {
  pdfModule()
  throw new Error('OCR intake must not load pdf.js')
})

vi.mock('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url', () => {
  pdfModule()
  throw new Error('OCR intake must not load the pdf.js worker')
})

const root = '/api/v1/ocr/sessions'
const id = 'ocr_test_session_01'
const path = `${root}/${id}`
const token = 'a'.repeat(43)

function attempt(status = 'PENDING', error_code: string | null = null) {
  return { status, error_code, warning_codes: [] }
}

function page(page: number) {
  return {
    page, preview_ready: false, preview_attempts: 0, recognition_attempts: 0,
    last_preview_attempt: attempt(), last_recognition_attempt: attempt(),
    recognition_status: null as string | null, recognition_revision: null as string | null,
    review_revision: null, review_status: 'UNREVIEWED', warning_codes: [], failed_attempt_warning_codes: [],
  }
}

function error(error_code: string, status: number, headers?: HeadersInit) {
  return Response.json({ error_code, detail: 'Fixture' }, { status, headers })
}

function deferred() {
  let resolve!: (response: Response) => void
  const promise = new Promise<Response>((done) => { resolve = done })
  return { promise, resolve }
}

function transport({
  count = 3, deletion, probeCode = 'OCR_SESSION_NOT_FOUND',
  recognize, preview, cancel,
}: {
  deletion?: Response
  count?: number
  probeCode?: string
  recognize?: (state: ReturnType<typeof page>, init: RequestInit) => Response | Promise<Response>
  preview?: (state: ReturnType<typeof page>, init: RequestInit) => Response | Promise<Response>
  cancel?: (operation: string) => Response | Promise<Response>
} = {}) {
  function createSession(sessionId: string, kind: string, filename: string) {
    return {
      session_id: sessionId, kind, filename, page_count: count, revision: 'rev-1',
      selection: null as { first_page: number; last_page: number } | null,
      expires_at: '2027-01-01T00:00:00Z', active: null, pages: [] as ReturnType<typeof page>[],
    }
  }
  const sessions = new Map<string, ReturnType<typeof createSession>>()
  const fetch = vi.fn(async (url: string, init: RequestInit) => {
    const method = init.method ?? 'GET'
    if (url === root && method === 'POST') {
      const form = init.body as FormData
      const file = form.get('file') as File
      const key = file.name === 'other.pdf' ? 'ocr_test_session_02' : id
      const session = createSession(key, String(form.get('kind')), file.name)
      sessions.set(key, session)
      return Response.json({ session_token: key === id ? token : 'b'.repeat(43), session }, { status: 201 })
    }
    const target = url.slice(root.length + 1).split('/')[0]
    const session = sessions.get(target)
    if (method === 'GET' && url === `${root}/${target}` && !session) return error(probeCode, 404)
    if (!session) throw new Error(`Missing mock session for ${method} ${url}`)
    const path = `${root}/${target}`
    expect(new Headers(init.headers).get('Authorization')).toBe(`Bearer ${target === id ? token : 'b'.repeat(43)}`)
    if (url === path && method === 'DELETE') {
      sessions.delete(target)
      if (deletion) return deletion
      return new Response(null, { status: 204 })
    }
    if (url === path && method === 'GET') return Response.json(session)
    if (url === `${path}/selection` && method === 'PUT') {
      const selection = JSON.parse(String(init.body))
      session.selection = selection
      session.pages = session.kind === 'SCAN'
        ? Array.from({ length: selection.last_page - selection.first_page + 1 }, (_, i) => page(selection.first_page + i))
        : []
      return Response.json(session)
    }
    if (url.startsWith(`${path}/operations/`) && url.endsWith('/cancel') && method === 'POST') {
      return cancel?.(url.split('/').at(-2)!) ?? Response.json({ status: 'CANCEL_REQUESTED' })
    }
    const match = new RegExp(`^${path}/pages/(\\d+)/(preview|recognize)$`).exec(url)
    const state = session.pages.find((entry) => entry.page === Number(match?.[1]))
    if (state && method === 'POST') {
      if (match?.[2] === 'preview') {
        if (preview) return preview(state, init)
        state.preview_ready = true
        state.preview_attempts++
        state.last_preview_attempt = attempt('COMPLETE')
        return Response.json({
          page: state.page, width_px: 10, height_px: 10, width_pt: 10, height_pt: 10,
          displayed_pt_to_px: [1, 0, 0, 1, 0, 0],
        })
      }
      if (recognize) return recognize(state, init)
      return recognition(state, 'COMPLETE')
    }
    throw new Error(`Unexpected request: ${method} ${url}`)
  })
  vi.stubGlobal('fetch', fetch)
  return { fetch }
}

function recognition(state: ReturnType<typeof page>, status: 'COMPLETE' | 'PARTIAL') {
  state.last_recognition_attempt = attempt(status)
  state.recognition_status = status
  state.recognition_attempts++
  state.recognition_revision = 'rec-1'
  return Response.json({
    page: state.page, recognition_revision: 'rec-1', status, text: 'Test', source: 'OCR',
    requested_language: 'vie+eng', effective_language: 'vie+eng', lines: [], tables: [], warnings: [],
    blank_suggested: false, wall_ms: 10,
  })
}

async function openOcr() {
  render(<App />)
  const tab = await screen.findByRole('tab', { name: 'PDF Scan / OCR' })
  const digital = screen.getByRole('tab', { name: /PDF kỹ thuật số/ })
  const textTab = screen.getByRole('tab', { name: 'Văn bản' })
  textTab.focus()
  fireEvent.keyDown(textTab, { key: 'ArrowRight' })
  expect(digital).toHaveFocus()
  fireEvent.keyDown(digital, { key: 'ArrowRight' })
  expect(tab).toHaveFocus()
  expect(tab).toHaveAttribute('aria-selected', 'true')
}

function dropPdf(card: HTMLElement = document.body, name = 'scan.pdf') {
  fireEvent.drop(within(card).getByText('Kéo thả hoặc chọn tệp PDF'), {
    dataTransfer: { files: [new File(['not parsed by frontend'], name, { type: 'application/pdf' })] },
  })
}

function body(init: RequestInit) {
  return JSON.parse(String(init.body))
}

describe('first-class OCR intake', () => {
  beforeEach(() => vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1'))
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    vi.clearAllMocks()
  })

  it('keeps default builds off and hides the tab for a disabled server after a bodyless probe', async () => {
    const { fetch } = transport({ probeCode: 'OCR_DISABLED' })
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '0')
    const app = render(<App />)
    expect(fetch).not.toHaveBeenCalled()
    app.unmount()
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    render(<App />)
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    const [url, init] = fetch.mock.calls[0]
    expect(url).toMatch(/^\/api\/v1\/ocr\/sessions\/[A-Za-z0-9_-]{16,64}$/)
    expect(init.method).toBe('GET')
    expect(init.body).toBeUndefined()
    expect(screen.queryByRole('tab', { name: 'PDF Scan / OCR' })).not.toBeInTheDocument()
  })

  it('counts once at intake, sends the selected settings and deletes the session on pagehide', async () => {
    const { fetch } = transport({ count: 27 })
    await openOcr()
    dropPdf()
    expect(await screen.findByText(/^27 trang ·/)).toBeVisible()
    const uploads = fetch.mock.calls.filter(([url, init]) => url === root && init.method === 'POST')
    expect(uploads).toHaveLength(1)
    const data = uploads[0][1].body as FormData
    expect([...data.keys()]).toEqual(['file', 'kind'])
    expect(data.get('kind')).toBe('SCAN')

    await userEvent.type(screen.getByLabelText(/^Khoảng trang — /), '3-4')
    await userEvent.selectOptions(screen.getByLabelText('Ngôn ngữ nhận dạng (OCR)'), 'eng')
    const force = screen.getByRole('checkbox', { name: /Ép chạy OCR/ })
    expect(force).toBeChecked()
    await userEvent.click(force)
    await userEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    await screen.findByText('Đã nhận dạng văn bản OCR (2/2 trang)')
    expect(fetch.mock.calls.find(([url]) => url === `${path}/selection`)?.[1].body).toBe(
      JSON.stringify({ first_page: 3, last_page: 4, language: 'eng', policy: 'AUTO_MIXED' }),
    )
    expect(fetch.mock.calls.filter(([url]) => /\/pages\/\d+\/(preview|recognize)$/.test(url)).map(([url]) => url.slice(path.length)))
      .toEqual(['/pages/3/preview', '/pages/3/recognize', '/pages/4/preview', '/pages/4/recognize'])
    expect(pdfModule).not.toHaveBeenCalled()
    fireEvent(window, new Event('pagehide'))
    const deletion = fetch.mock.calls.find(([url, init]) => url === path && init.method === 'DELETE')?.[1]
    expect(deletion?.keepalive).toBe(true)
    expect(new Headers(deletion?.headers).get('Authorization')).toBe(`Bearer ${token}`)
  })

  it.each([
    ['OCR_SESSION_EXPIRED', 410, false],
    ['OCR_SESSION_NOT_FOUND', 404, true],
  ] as const)('clears a removed session on the first action (%s)', async (code, status, replace) => {
    const { fetch } = transport({ deletion: error(code, status) })
    await openOcr()
    dropPdf()
    await screen.findByText(/^3 trang ·/)
    if (replace) {
      fireEvent.drop(screen.getByText('scan.pdf').closest('label')!, {
        dataTransfer: { files: [new File(['replacement'], 'other.pdf', { type: 'application/pdf' })] },
      })
      await screen.findByText('other.pdf')
      expect(fetch.mock.calls.filter(([url]) => url === root)).toHaveLength(2)
    } else {
      fireEvent.click(screen.getByRole('button', { name: 'Xóa phiên & chọn lại tệp' }))
      await waitFor(() => expect(screen.queryByText('scan.pdf')).toBeNull())
      expect(screen.queryByRole('alert')).toBeNull()
    }
  })

  it('reports the physical page for an unadmitted stage timeout', async () => {
    transport({ preview: () => error('PROCESSING_TIMEOUT', 504) })
    await openOcr()
    dropPdf()
    await screen.findByText(/^3 trang ·/)
    fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Trang 1 vượt quá thời gian xử lý')
  })

  it('runs a configured side while the other side has an unset range', async () => {
    transport({ count: 25 })
    await openOcr()
    fireEvent.click(screen.getByRole('radio', { name: 'So sánh 2 tài liệu (Scan / Hỗn hợp)' }))
    const old = within(screen.getByRole('region', { name: 'Phiên bản cũ' }))
    const next = screen.getByRole('region', { name: 'Phiên bản mới' })
    dropPdf(screen.getByRole('region', { name: 'Phiên bản cũ' }))
    await old.findByText(/^25 trang ·/)
    dropPdf(next, 'other.pdf')
    await within(next).findByText(/^25 trang ·/)
    fireEvent.change(within(next).getByLabelText(/Khoảng trang/), { target: { value: '4-5' } })
    fireEvent.click(within(next).getByRole('button', { name: 'Chạy OCR bản mới' }))
    await within(next).findByText('Đã nhận dạng văn bản OCR (2/2 trang)')
  })

  it('accepts a single physical page in the intake range', async () => {
    const { fetch } = transport({ count: 25 })
    await openOcr()
    dropPdf()
    await screen.findByText(/^25 trang ·/)
    fireEvent.change(screen.getByLabelText(/Khoảng trang/), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    await screen.findByText('Đã nhận dạng văn bản OCR (1/1 trang)')
    expect(body(fetch.mock.calls.find(([url]) => url.endsWith('/selection'))![1]))
      .toMatchObject({ first_page: 3, last_page: 3 })
  })

  it('labels the OCR tab and both physical range fields by their accessible names', async () => {
    transport({ count: 25 })
    await openOcr()
    expect(screen.getByRole('tab', { name: 'PDF Scan / OCR' })).toBeVisible()
    fireEvent.click(screen.getByRole('radio', { name: 'So sánh 2 tài liệu (Scan / Hỗn hợp)' }))
    for (const [label, name] of [['Phiên bản cũ', 'scan.pdf'], ['Phiên bản mới', 'other.pdf']]) {
      const card = screen.getByRole('region', { name: label })
      dropPdf(card, name)
      expect(await within(card).findByRole('textbox', { name: `Khoảng trang — ${label}` })).toBeVisible()
    }
  })

  it('backs off once with the same operation ID and separates a failed retry from a retained partial', async () => {
    let calls = 0
    const { fetch } = transport({
      count: 1,
      recognize: (state) => {
        calls++
        if (calls === 1) return error('SERVER_BUSY', 503, { 'Retry-After': '2' })
        if (calls === 2) return recognition(state, 'PARTIAL')
        state.recognition_attempts++
        state.last_recognition_attempt = attempt('FAILED', 'PROCESSING_FAILED')
        return error('PROCESSING_FAILED', 500)
      },
    })
    await openOcr()
    dropPdf()
    await screen.findByText(/^1 trang ·/)
    vi.useFakeTimers()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' })) })
    expect(calls).toBe(1)
    expect(screen.getByText(/Máy chủ đang bận/)).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(1999) })
    expect(calls).toBe(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(calls).toBe(2)
    const requests = fetch.mock.calls.filter(([url]) => url.endsWith('/recognize'))
    expect(body(requests[0][1]).operation_id).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/)
    expect(body(requests[0][1])).toEqual(body(requests[1][1]))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Thử lại trang 1' })) })
    const row = screen.getByRole('listitem')
    expect(within(row).getByText(/Lần gần nhất.*Lỗi/)).toBeVisible()
    expect(within(row).getByText(/Kết quả đã lưu.*Chưa hoàn tất/)).toBeVisible()
    expect(calls).toBe(3)
  })

  it('aborts the active delivery, cancels its exact ID, reconciles and resumes only pending pages', async () => {
    const inFlight = deferred()
    const { fetch } = transport({
      count: 3,
      recognize: (state, init) => {
        if (state.page !== 2) return recognition(state, 'COMPLETE')
        state.last_recognition_attempt = attempt('RUNNING')
        init.signal?.addEventListener('abort', () => {
          state.last_recognition_attempt = attempt('CANCELLED', 'OCR_OPERATION_CANCELLED')
          state.recognition_attempts++
          state.recognition_status = 'CANCELLED'
          inFlight.resolve(error('OCR_OPERATION_CANCELLED', 409))
        }, { once: true })
        return inFlight.promise
      },
    })
    await openOcr()
    dropPdf()
    await screen.findByText(/^3 trang ·/)
    await userEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.endsWith('/2/recognize'))).toBe(true))
    await userEvent.click(screen.getByRole('button', { name: 'Hủy nhận dạng' }))
    await screen.findByText('Đã dừng nhận dạng OCR. Đã lưu 1/3 trang hoàn tất.')
    const dispatch = fetch.mock.calls.find(([url]) => url.endsWith('/2/recognize'))![1]
    expect(dispatch.signal?.aborted).toBe(true)
    expect(fetch.mock.calls.some(([url, init]) =>
      url === `${path}/operations/${body(dispatch).operation_id}/cancel` && !init.body)).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Tiếp tục các trang còn lại' }))
    await screen.findByText('Đã nhận dạng văn bản OCR (2/3 trang)')
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/recognize')).map(([url]) => url.split('/').at(-2)))
      .toEqual(['1', '2', '3'])
  })
  it('preflights the combined scan scope and keeps both independent session capabilities', async () => {
    const { fetch } = transport({ count: 11 })
    await openOcr()
    await userEvent.click(screen.getByRole('radio', { name: 'So sánh 2 tài liệu (Scan / Hỗn hợp)' }))
    const old = screen.getByRole('region', { name: 'Phiên bản cũ' })
    const next = screen.getByRole('region', { name: 'Phiên bản mới' })
    dropPdf(old)
    await within(old).findByText(/^11 trang ·/)
    dropPdf(next, 'other.pdf')
    await within(next).findByText(/^11 trang ·/)
    await userEvent.click(within(old).getByRole('button', { name: 'Chạy OCR bản cũ' }))
    expect(await within(old).findByRole('alert')).toHaveTextContent('22 trang, vượt giới hạn 20 trang')
    expect(fetch.mock.calls.some(([url]) => url.endsWith('/selection'))).toBe(false)

    await userEvent.click(within(next).getByRole('button', { name: 'Xóa phiên & chọn lại tệp' }))
    await userEvent.selectOptions(within(next).getByLabelText('Loại PDF — Phiên bản mới'), 'DIGITAL')
    dropPdf(next, 'other.pdf')
    await within(next).findByText(/^11 trang ·/)
    await userEvent.selectOptions(within(next).getByLabelText('Phạm vi trang — Phiên bản mới'), 'range')
    await userEvent.type(within(next).getByLabelText(/^Khoảng trang — /), '4-5')
    await userEvent.click(within(next).getByRole('button', { name: 'Lưu phạm vi so sánh' }))
    const digital = fetch.mock.calls.find(([url]) => url.endsWith('_02/selection'))
    expect(body(digital![1])).toEqual({ first_page: 4, last_page: 5 })

    await userEvent.click(within(old).getByRole('button', { name: 'Chạy OCR bản cũ' }))
    await within(old).findByText('Đã nhận dạng văn bản OCR (11/11 trang)')
    expect(fetch.mock.calls.some(([url]) => url.includes('_02/pages/'))).toBe(false)

    const before = fetch.mock.calls.length
    fireEvent(window, new Event('pagehide'))
    expect(fetch.mock.calls.slice(before).map(([url, init]) => [url, init.method, init.keepalive])).toEqual([
      [path, 'DELETE', true], [`${root}/ocr_test_session_02`, 'DELETE', true],
    ])
    fireEvent(window, new PageTransitionEvent('pageshow', { persisted: true }))
    expect(await within(old).findByRole('alert')).toHaveTextContent('Phiên OCR không còn trên máy chủ')
    expect(await within(next).findByRole('alert')).toHaveTextContent('Phiên OCR không còn trên máy chủ')
  })

  it('reconciles a committed recognition after transport loss without replaying it', async () => {
    const { fetch } = transport({
      count: 2,
      recognize: (state) => {
        const committed = recognition(state, 'COMPLETE')
        if (state.page === 1) return Promise.reject(new TypeError('Lost response'))
        return committed
      },
    })
    await openOcr()
    dropPdf()
    await screen.findByText(/^2 trang ·/)
    await userEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    await screen.findByText('Đã nhận dạng văn bản OCR (2/2 trang)')
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/recognize')).map(([url]) => url.split('/').at(-2)))
      .toEqual(['1', '2'])
  })

  it('stops during backoff and never sends the stopped ID again', async () => {
    const { fetch } = transport({
      count: 1,
      preview: () => error('SERVER_BUSY', 503, { 'Retry-After': '5' }),
    })
    await openOcr()
    dropPdf()
    await screen.findByText(/^1 trang ·/)
    vi.useFakeTimers()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' })) })
    const request = fetch.mock.calls.find(([url]) => url.endsWith('/preview'))!
    expect(screen.getByText(/Đang chờ để thử lại một lần/)).toBeVisible()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Hủy nhận dạng' })) })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/preview'))).toHaveLength(1)
    expect(fetch.mock.calls.some(([url]) => url.endsWith(`/${body(request[1]).operation_id}/cancel`))).toBe(true)
    expect(screen.getByRole('button', { name: 'Tiếp tục các trang còn lại' })).toBeEnabled()
  })

  it('pauses after three consecutive independent failures and never auto-retries processing failures', async () => {
    const { fetch } = transport({
      count: 5,
      recognize: (state) => {
        state.recognition_attempts++
        state.recognition_status = 'FAILED'
        state.last_recognition_attempt = attempt('FAILED', 'PROCESSING_TIMEOUT')
        return error('PROCESSING_TIMEOUT', 504)
      },
    })
    await openOcr()
    dropPdf()
    await screen.findByText(/^5 trang ·/)
    await userEvent.click(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' }))
    await screen.findByText('Đã dừng nhận dạng OCR. Đã lưu 0/5 trang hoàn tất.')
    expect(fetch.mock.calls.filter(([url]) => url.endsWith('/recognize')).map(([url]) => url.split('/').at(-2)))
      .toEqual(['1', '2', '3'])
    expect(screen.getByRole('button', { name: 'Tiếp tục các trang còn lại' })).toBeEnabled()
  })

})
