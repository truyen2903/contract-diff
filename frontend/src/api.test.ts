import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, OcrApiError, comparePdf, compareText, ocrApi } from './api'
import { makeResult } from './test/fixtures'
import { pagePngBytes } from './test/ocrImage'

afterEach(() => vi.restoreAllMocks())

describe('structured API client', () => {
  it('posts text and returns the real structured result', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(makeResult()), { status: 200, headers: { 'Content-Type': 'application/json' } })))
    const result = await compareText('cũ', 'mới')
    expect(result.b3_schema_version).toBe('b3-v1')
    expect(fetch).toHaveBeenCalledWith('/api/v1/comparisons/structured/text', expect.objectContaining({ method: 'POST' }))
  })

  it('maps structured and validation errors without exposing raw payloads', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error_code: 'TEXT_TOO_LONG', detail: 'Văn bản quá dài' }), { status: 422 })))
    await expect(compareText('x', 'y')).rejects.toMatchObject({ code: 'TEXT_TOO_LONG', status: 422, message: 'Văn bản quá dài' })
  })

  it('uses multipart form data for PDF comparisons', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(makeResult()), { status: 200 })))
    const oldFile = new File(['%PDF-old'], 'old.pdf', { type: 'application/pdf' })
    const newFile = new File(['%PDF-new'], 'new.pdf', { type: 'application/pdf' })
    await comparePdf(oldFile, newFile)
    const [, request] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(request.body).toBeInstanceOf(FormData)
    expect(request.headers).toBeUndefined()
  })

  it('rejects malformed success responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 200 })))
    await expect(compareText('x', 'y')).rejects.toBeInstanceOf(ApiError)
  })

  it.each([{}, [null]])('rejects malformed alignment containers without leaking a TypeError: %j', async (alignments) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...makeResult(), alignments }), { status: 200 })))
    await expect(compareText('x', 'y')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })
})

describe('OCR page image limits', () => {
  const capability = { sessionId: 'p7_mock_session_old', token: 'a'.repeat(43) }
  const pngHeaders = { 'Content-Type': 'image/png' }

  afterEach(() => vi.unstubAllGlobals())

  it('cancels the body once streamed PNG bytes exceed 1 MiB', async () => {
    const cancel = vi.fn()
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new Uint8Array(1024 * 1024))
        controller.enqueue(new Uint8Array(1))
      },
      cancel,
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: pngHeaders })))
    await expect(ocrApi.imageDataUrl(capability, 1, new AbortController().signal))
      .rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    expect(cancel).toHaveBeenCalledOnce()
  })

  it('rejects an oversized raster before creating a data URL', async () => {
    const bytes = pagePngBytes()
    new DataView(bytes.buffer).setUint32(16, 20_001)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(bytes, { headers: pngHeaders })))
    const encode = vi.spyOn(FileReader.prototype, 'readAsDataURL')
    await expect(ocrApi.imageDataUrl(capability, 1, new AbortController().signal))
      .rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    expect(encode).not.toHaveBeenCalled()
  })
})

it.each([
  ['Wed, 01 Jan 2020 00:00:00 GMT', 5000],
  ['9999999999', 60000],
  ['0', 0],
] as const)('bounds Retry-After %s', (value, delay) => {
  const response = new Response(null, { status: 503, headers: { 'Retry-After': value } })
  expect(new OcrApiError(response, { error_code: 'SERVER_BUSY' }).retryAfterMs).toBe(delay)
})

it.each([Response.json({ status: 'BAD' }), new Response(null, { status: 204 })])('rejects malformed OCR cancel success', async (response) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response))
  await expect(ocrApi.cancel({ sessionId: 'mock_session_00001', token: 'a'.repeat(43) },
    crypto.randomUUID(), new AbortController().signal)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
})
