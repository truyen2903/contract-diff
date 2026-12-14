import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from './App'
import { ocrApi } from './api'
import { ResultSummary } from './components/ResultSummary'
import { OCR_RELIABILITY_WARNING } from './ocr'
import { indexOcrSources, reasonLabel, scanWarningOrder, shouldShowRowReview } from './semanticStage'
import { makeResult } from './test/fixtures'
import type { OcrComparisonResult, OcrDocumentKind, OcrPageState, OcrSession } from './types'

const sessions = '/api/v1/ocr/sessions'
const compare = '/api/v1/comparisons/structured/ocr'
const sides = ['old', 'new'] as const
const ids = { old: 'p8a_mock_session_old', new: 'p8a_mock_session_new' }
const tokens = { old: 'a'.repeat(43), new: 'b'.repeat(43) }
const complete = { status: 'COMPLETE' as const, error_code: null, warning_codes: [] }

function fixture(oldKind: OcrDocumentKind, newKind: OcrDocumentKind) {
  const base = makeResult()
  function side(name: 'old' | 'new', kind: OcrDocumentKind, start: number) {
    const range = { first_page: start, last_page: start + 1 }
    const selection = kind === 'SCAN'
      ? { ...range, policy: 'AUTO_MIXED' as const, language: 'vie+eng' as const }
      : { first_page: 1, last_page: 6 }
    const pages: OcrPageState[] = [start, start + 1].map((page) => ({
      page, preview_ready: true, preview_attempts: 1, recognition_attempts: 1,
      last_preview_attempt: complete, last_recognition_attempt: complete, recognition_status: 'COMPLETE',
      recognition_revision: 'r1', review_revision: 'v1',
      review_status: page === start ? 'CHECKED_AGAINST_IMAGE' : 'EXCLUDED',
      warning_codes: [], failed_attempt_warning_codes: [],
    }))
    const session: OcrSession = {
      session_id: ids[name], filename: name + '.pdf', kind, page_count: 6, revision: name + '-revision', active: null,
      expires_at: '2030-01-01T00:00:00Z', pages: kind === 'SCAN' ? pages : [],
      selection: kind === 'SCAN' ? selection : null,
    }
    const scope: OcrComparisonResult['scan_ocr']['old'] = {
      kind, physical_page_count: session.page_count, revision: session.revision, selection, range,
      warning_codes: [], edits_truncated: false,
      pages: [start, start + 1].map((page, index) => ({
        page, review_status: session.pages[index]?.review_status ?? null,
        recognition_status: session.pages[index]?.recognition_status ?? null,
        recognition_revision: session.pages[index]?.recognition_revision ?? null,
        review_revision: session.pages[index]?.review_revision ?? null,
        recognition_source: kind === 'SCAN' ? 'PDF_TEXT' : null,
        provenance_runs: index === 0 ? [{ span: [0, 14], kind: 'PDF_TEXT',
          ...(kind === 'SCAN' && { recognition_span: [0, 14] as [number, number] }) }] : [],
        critical_spans: [], warning_codes: [],
        failed_attempt_warning_codes: kind === 'SCAN' && index === 1 ? ['OCR_PAGE_TIMEOUT_DEGRADED'] : [],
        excluded_line_ids: [], edited_line_count: 0, edits: [], tables: [],
      })),
    }
    const doc = {
      ...base[name === 'old' ? 'old_document' : 'new_document'],
      source_type: kind === 'SCAN' ? 'PLAIN_TEXT' as const : 'PDF_DIGITAL' as const,
      page_count: 6, warnings: kind === 'SCAN' ? ['OCR_CONTENT_UNVERIFIED'] : [],
      nodes: base.old_document.nodes.map((node) => ({ ...node,
        source_segments: node.source_segments.map((segment) => ({ ...segment, page: start })) })),
    }
    return { session, scope, doc }
  }
  const old = side('old', oldKind, 4)
  const newer = side('new', newKind, 2)
  const payload: OcrComparisonResult = {
    ...base, scope_notice: 'Kết quả chỉ phản ánh các trang được đưa vào so sánh.',
    alignments: base.alignments.map((row) => ({ ...row, category: 'UNCHANGED', needs_review: false,
      word_changes: [], review_reasons: [], warnings: [] })),
    warnings: ['OCR_CONTENT_UNVERIFIED'],
    scan_ocr: { review_required: true, processing_status: 'PARTIAL', transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED',
      old: old.scope, new: newer.scope },
    old_document: old.doc, new_document: newer.doc,
  }
  return { old: old.session, newer: newer.session, payload }
}

function transport(oldKind: OcrDocumentKind, newKind: OcrDocumentKind, outcome = 'success') {
  const { old, newer, payload } = fixture(oldKind, newKind)
  let requests = 0
  const fetch = vi.fn(async (url: string, init: RequestInit): Promise<Response> => {
    if (init.method === 'DELETE') return new Response(null, { status: 204 })
    if (url === sessions) {
      const file = (init.body as FormData).get('file') as File
      const isOld = file.name === old.filename
      return Response.json({ session: isOld ? old : newer, session_token: isOld ? tokens.old : tokens.new }, { status: 201 })
    }
    if (url === compare) {
      requests++
      if (outcome === 'missing') return Response.json(makeResult())
      if (outcome === 'malformed') return Response.json({ ...payload, scan_ocr: { ...payload.scan_ocr, old: { pages: [] } } })
      if (outcome === 'empty') return Response.json({ error_code: 'OCR_NO_COMPARABLE_TEXT', side: 'new' }, { status: 409 })
      if (outcome === 'empty-success') return Response.json({ ...payload, new_document: { ...payload.new_document, nodes: [] } })
      if (outcome === 'busy' && requests === 1) {
        return Response.json({ error_code: 'SERVER_BUSY' }, { status: 503, headers: { 'Retry-After': '0' } })
      }
      if (outcome === 'lost' && requests === 1) {
        old.active = { operation_id: JSON.parse(String(init.body)).operation_id, stage: 'COMPARE', page: null }
        throw new TypeError('Dropped response')
      }
      if (outcome === 'stale' && requests === 1) {
        old.revision = payload.scan_ocr.old.revision = 'updated-revision'
        return Response.json({ error_code: 'OCR_STALE_REVISION', side: 'old' }, { status: 409 })
      }
      if (outcome === 'unresolved') {
        payload.scan_ocr.new.pages[0].tables = [{
          table_id: 'missing-grid', assessment: 'UNASSESSED', row_count: null, column_count: null,
          warning_codes: ['TABLE_REQUIRES_MANUAL_REVIEW'], transcript_spans: [], node_id: null, table_index: null,
        }]
      }
      if (outcome === 'cancel' || outcome === 'terminal') {
        const { operation_id } = JSON.parse(String(init.body))
        old.active = newer.active = { operation_id, stage: 'COMPARE', page: null }
        return new Promise((resolve) => init.signal?.addEventListener('abort', () => resolve(Response.json(payload)), { once: true }))
      }
      return Response.json(payload)
    }
    if (url.startsWith(sessions + '/' + ids.old + '/operations/')) {
      old.active = newer.active = null
      return Response.json({ status: outcome === 'terminal' ? 'TERMINAL' : 'CANCEL_REQUESTED' })
    }
    if (url === sessions + '/' + ids.old) return Response.json(old)
    if (url === sessions + '/' + ids.new) return Response.json(newer)
    return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND' }, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

async function openPair(oldKind: OcrDocumentKind, newKind: OcrDocumentKind) {
  render(<App />)
  fireEvent.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
  fireEvent.click(screen.getByRole('radio', { name: /So sánh 2 tài liệu/ }))
  for (const [index, side] of sides.entries()) {
    const label = side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'
    if ((index === 0 ? oldKind : newKind) === 'DIGITAL') {
      fireEvent.change(screen.getByLabelText('Loại PDF — ' + label), { target: { value: 'DIGITAL' } })
    }
    fireEvent.drop(screen.getAllByText('Kéo thả hoặc chọn tệp PDF').at(index === 0 ? 0 : -1)!, {
      dataTransfer: { files: [new File(['fixture'], side + '.pdf', { type: 'application/pdf' })] },
    })
    const range = screen.getByLabelText('Khoảng gửi đi — ' + label)
    await waitFor(() => expect(range).toBeEnabled())
    fireEvent.change(range, { target: { value: side === 'old' ? '4-5' : '2-3' } })
  }
  const button = screen.getByRole('button', { name: 'So sánh hai phiên bản →' })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

beforeEach(() => {
  vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllEnvs(); vi.unstubAllGlobals() })

it.each([['SCAN', 'DIGITAL'], ['DIGITAL', 'SCAN'], ['SCAN', 'SCAN']] as const)(
  'opens AEDD for %s → %s and restores the reviewed scope', async (oldKind, newKind) => {
    const fetch = transport(oldKind, newKind)
    fireEvent.click(await openPair(oldKind, newKind))
    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toHaveFocus()
    const request = fetch.mock.calls.find(([url]) => url === compare)![1]
    expect(request).toMatchObject({ mode: 'same-origin', credentials: 'omit', cache: 'no-store', redirect: 'error' })
    expect(new Headers(request.headers).get('X-OCR-Old-Token')).toBe(tokens.old)
    expect(new Headers(request.headers).get('X-OCR-New-Token')).toBe(tokens.new)
    expect(new Headers(request.headers).has('Authorization')).toBe(false)
    expect(JSON.parse(String(request.body))).toEqual({
      operation_id: expect.stringMatching(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/),
      old: { session_id: ids.old, revision: 'old-revision', range: { first_page: 4, last_page: 5 } },
      new: { session_id: ids.new, revision: 'new-revision', range: { first_page: 2, last_page: 3 } },
    })
    const summary = screen.getByRole('region', { name: 'Tổng hợp trạng thái kết quả' })
    expect(within(summary).getByText(OCR_RELIABILITY_WARNING, { exact: false })).toBeVisible()
    expect(within(summary).getByText('Nhận dạng OCR chưa hoàn tất')).toBeVisible()
    expect(within(summary).getByText(/Trang 4–5/)).toBeVisible()
    expect(within(summary).getByText(/Trang 2–3/)).toBeVisible()
    fireEvent.click(within(summary).getByRole('button', { name: /cảnh báo/ }))
    expect(within(summary).getByText(/vượt quá giới hạn thời gian.*trang [35]/i)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Overlay' }))
    expect(await screen.findByText(/Không thể chồng lớp hình học cho kết quả OCR này/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Quay lại không gian OCR' }))
    expect(screen.getByLabelText('Khoảng gửi đi — Phiên bản cũ')).toHaveValue('4-5')
    expect(screen.getByRole('button', { name: 'So sánh hai phiên bản →' })).toBeEnabled()
    expect(fetch.mock.calls.filter(([url]) => url === sessions)).toHaveLength(2)
    expect(fetch.mock.calls.some(([url]) => /\/(recognize|preview)$/.test(url))).toBe(false)
  },
)

it('marks OCR from overlapping runs and keeps page caution distinct from PDF_TEXT provenance', () => {
  const { payload } = fixture('SCAN', 'DIGITAL')
  const row = payload.alignments[0]
  row.warnings = ['OCR_LOW_QUALITY_PAGE']
  expect(indexOcrSources(payload).rowUsesOcr(row)).toBe(false)
  expect(shouldShowRowReview(row, payload)).toBe(true)
  payload.scan_ocr.old.pages[0].provenance_runs.push({ kind: 'OCR', span: [14, 20] })
  expect(indexOcrSources(payload).rowUsesOcr(row)).toBe(false)
  payload.scan_ocr.old.pages[0].provenance_runs[1].span = [13, 20]
  expect(indexOcrSources(payload).rowUsesOcr(row)).toBe(true)
})

it('keeps a nodeless table region in all text modes of the comparison result', async () => {
  transport('DIGITAL', 'SCAN', 'unresolved')
  fireEvent.click(await openPair('DIGITAL', 'SCAN'))
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  for (const mode of ['Toàn văn', 'Song song', 'Gộp']) {
    fireEvent.click(screen.getByRole('button', { name: mode }))
    expect(screen.getByRole('region', { name: 'Vùng bảng cần kiểm tra thủ công' })).toHaveTextContent(/Bản mới.*Trang 2/u)
  }
})

it.each([
  ['missing', /không đúng định dạng/], ['malformed', /không đúng định dạng/],
  ['empty', /Mỗi phiên bản cần có văn bản/], ['empty-success', /Mỗi phiên bản cần có văn bản/],
] as const)('keeps %s out of AEDD results', async (outcome, message) => {
  transport('SCAN', 'DIGITAL', outcome)
  const button = await openPair('SCAN', 'DIGITAL')
  fireEvent.click(button)
  expect(await screen.findByText(message)).toBeVisible()
  await waitFor(() => expect(button).toBeEnabled())
  expect(screen.queryByRole('heading', { name: 'Kết quả phân tích' })).toBeNull()
})

it('cancels against old DIGITAL with the dispatched UUID and reconciles both sessions', async () => {
  const fetch = transport('DIGITAL', 'SCAN', 'cancel')
  const button = await openPair('DIGITAL', 'SCAN')
  fireEvent.click(button)
  const dispatched = fetch.mock.calls.find(([url]) => url === compare)![1]
  const { operation_id } = JSON.parse(String(dispatched.body))
  fireEvent.click(screen.getByRole('button', { name: 'Hủy so sánh' }))
  await screen.findByText('Đã hủy so sánh.')
  expect(dispatched.signal?.aborted).toBe(true)
  const cancel = fetch.mock.calls.find(([url]) => url.includes('/operations/'))!
  expect(cancel[0]).toBe(sessions + '/' + ids.old + '/operations/' + operation_id + '/cancel')
  expect(new Headers(cancel[1].headers).get('Authorization')).toBe('Bearer ' + tokens.old)
  for (const side of sides) {
    expect(fetch.mock.calls.some(([url, init]) => url === sessions + '/' + ids[side] && init.method === 'GET')).toBe(true)
  }
  expect(button).toBeEnabled()
  expect(screen.queryByRole('heading', { name: 'Kết quả phân tích' })).toBeNull()
})

it('discards a success racing with Stop and distinguishes an already terminal operation', async () => {
  transport('DIGITAL', 'SCAN', 'terminal')
  const button = await openPair('DIGITAL', 'SCAN')
  fireEvent.click(button)
  fireEvent.click(screen.getByRole('button', { name: 'Hủy so sánh' }))
  await screen.findByText('Đã dừng chờ kết quả. Yêu cầu so sánh đã kết thúc trên máy chủ.')
  expect(button).toBeEnabled()
  expect(screen.queryByRole('heading', { name: 'Kết quả phân tích' })).toBeNull()
})

it('retries server busy once with the same compare ID', async () => {
  const fetch = transport('SCAN', 'SCAN', 'busy')
  fireEvent.click(await openPair('SCAN', 'SCAN'))
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  const bodies = fetch.mock.calls.filter(([url]) => url === compare).map(([, init]) => init.body)
  expect(bodies).toHaveLength(2)
  expect(bodies[0]).toBe(bodies[1])
})

it.each(['lost', 'stale'])('reconciles a %s response before a fresh compare', async (outcome) => {
  const fetch = transport('SCAN', 'DIGITAL', outcome)
  const button = await openPair('SCAN', 'DIGITAL')
  fireEvent.click(button)
  if (outcome === 'lost') {
    const requested = fetch.mock.calls.find(([url]) => url === compare)![1]
    const { operation_id } = JSON.parse(String(requested.body))
    await waitFor(() => expect(fetch).toHaveBeenCalledWith(
      `${sessions}/${ids.old}/operations/${operation_id}/cancel`, expect.objectContaining({ method: 'POST' })))
  }
  await waitFor(() => expect(button).toBeEnabled())
  for (const side of sides) {
    expect(fetch.mock.calls.some(([url, init]) => url === sessions + '/' + ids[side] && init.method === 'GET')).toBe(true)
  }
  const bodies = () => fetch.mock.calls.filter(([url]) => url === compare).map(([, init]) => JSON.parse(String(init.body)))
  expect(bodies()).toHaveLength(1)
  fireEvent.click(button)
  await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  expect(bodies()[1].operation_id).not.toBe(bodies()[0].operation_id)
  if (outcome === 'stale') expect(bodies()[1].old.revision).toBe('updated-revision')
})

it('limits document page warnings to the compared physical scope', () => {
  const { payload } = fixture('SCAN', 'DIGITAL')
  payload.old_document.page_warnings = [
    { page_number: 3, warnings: ['OUTSIDE_SCOPE'] },
    { page_number: 4, warnings: ['INSIDE_SCOPE'] },
  ]
  render(<ResultSummary result={payload} counts={{ changed: 0, semantic: 0, review: 0 }} />)
  fireEvent.click(screen.getByRole('button', { name: /cảnh báo/ }))
  const warnings = within(screen.getByRole('list', { name: 'Danh sách cảnh báo' }))
  expect(warnings.getByText(/INSIDE_SCOPE.*Cũ trang 4/)).toBeVisible()
  expect(warnings.queryByText(/OUTSIDE_SCOPE/)).toBeNull()
})

it.each([
  ['OCR_TABLE_PAGE_BOUNDARY', 'ranh giới trang'],
  ['OCR_ORIENTATION_UNAVAILABLE', 'hướng của trang scan'],
])('localizes %s', (code, expected) => {
  expect(reasonLabel(code)).toContain(expected)
})

it.each(['OCR_ENGINE_UNAVAILABLE', 'VERIFICATION_TIMEOUT_DEGRADED', 'VERIFICATION_PASS_DEGRADED'])('prioritizes %s as a failure', (code) => {
  expect(scanWarningOrder(code)).toBe(0)
})

it('accepts omitted and null recognition spans in OCR compare provenance', async () => {
  const { payload } = fixture('SCAN', 'DIGITAL')
  const { old, new: next } = payload.scan_ocr
  old.pages[0].provenance_runs = [{ span: [0, 14], kind: 'USER_EDITED', recognition_span: null }]
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(payload)))
  await expect(ocrApi.compare(
    { session_id: ids.old, revision: old.revision, range: old.range },
    { session_id: ids.new, revision: next.revision, range: next.range },
    { sessionId: ids.old, token: tokens.old }, { sessionId: ids.new, token: tokens.new }, crypto.randomUUID(), new AbortController().signal,
  )).resolves.toHaveProperty('scan_ocr', payload.scan_ocr)
})

it.each([
  { tables: [{}] }, { edits: {} }, { critical_spans: {} },
  { edits: [null] }, { critical_spans: [null] },
])('rejects malformed nested OCR compare metadata (%j)', async (invalid) => {
  const { payload } = fixture('SCAN', 'DIGITAL')
  Object.assign(payload.scan_ocr.old.pages[0], invalid)
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(payload)))
  const { old, new: next } = payload.scan_ocr
  await expect(ocrApi.compare(
    { session_id: ids.old, revision: old.revision, range: old.range },
    { session_id: ids.new, revision: next.revision, range: next.range },
    { sessionId: ids.old, token: tokens.old }, { sessionId: ids.new, token: tokens.new }, crypto.randomUUID(), new AbortController().signal,
  )).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
})
