import { OCR_LABEL, OCR_RELIABILITY_WARNING } from './ocr'
import type {
  OcrCancelResult, OcrComparisonResult, OcrDocumentKind, OcrPageDetail, OcrPageRange, OcrPageStage, OcrPreview,
  OcrRecognition, OcrReviewResult, OcrReviewWrite, OcrSelection, OcrSession, OcrSessionCreated,
  OcrSessionRef, StructuredResult,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
const SUPPORTED_SCHEMA_VERSIONS = new Set(['b3-v1', 'b3-v2'])

export type ErrorSide = 'old' | 'new'

export interface UserFacingError {
  message: string
  codeDetail?: string
  side?: ErrorSide
}

const KNOWN_ERROR_MESSAGES: Record<string, string> = {
  INVALID_OR_ENCRYPTED_PDF: 'Tệp PDF không hợp lệ, bị hỏng hoặc đang được đặt mật khẩu.',
  PAYLOAD_TOO_LARGE: 'Dung lượng tệp tải lên vượt quá giới hạn 15 MiB.',
  PDF_TOO_MANY_PAGES: 'Tệp PDF vượt quá giới hạn 100 trang.',
  OCR_PAGE_LIMIT_EXCEEDED: `Tài liệu có quá nhiều trang scan cần ${OCR_LABEL} (tối đa 20 trang mỗi lần so sánh). ${OCR_RELIABILITY_WARNING}`,
  PDF_RESOURCE_LIMIT_EXCEEDED: 'Tệp PDF quá phức tạp hoặc vượt quá giới hạn bộ nhớ xử lý.',
  TEXT_TOO_LONG: 'Nội dung văn bản vượt quá giới hạn 500.000 ký tự.',
  INVALID_TEXT_COMBINING_RUN: 'Văn bản chứa chuỗi dấu tổ hợp liên tiếp không hợp lệ.',
  ALIGNMENT_BUDGET_EXCEEDED: 'Tài liệu quá lớn hoặc phức tạp, vượt giới hạn phân tích cấu trúc.',
  STRUCTURE_TOO_LARGE: 'Tài liệu có quá nhiều mục cấu trúc, vượt giới hạn xử lý.',
  RESULT_TOO_LARGE: 'Kết quả đối chiếu vượt quá giới hạn dung lượng cho phép.',
  SERVER_BUSY: 'Máy chủ đang bận xử lý yêu cầu khác. Vui lòng thử lại sau ít giây.',
  PROCESSING_TIMEOUT: 'Quá thời gian xử lý cho phép. Vui lòng thử với tài liệu ngắn hơn.',
  PROCESSING_FAILED: 'Không thể xử lý tài liệu do lỗi hệ thống. Vui lòng thử lại.',
  INVALID_RESPONSE: 'Phản hồi từ máy chủ không đúng định dạng dự kiến.',
}

function extractFilenamePrefix(detail: string): string | null {
  const match = /^([^/:\\]{1,128}\.[A-Za-z0-9]{1,8}):\s+/u.exec(detail.trim())
  return match ? match[1] : null
}

export interface PickedUploadFiles {
  old?: string | null
  new?: string | null
}

function isErrorSide(value: unknown): value is ErrorSide {
  return value === 'old' || value === 'new'
}

export function formatApiError(caught: unknown, pickedFiles?: PickedUploadFiles): UserFacingError {
  if (!(caught instanceof ApiError)) {
    return { message: 'Không thể kết nối máy chủ. Kiểm tra API rồi thử lại.' }
  }
  if (isErrorSide(caught.side)) {
    const side = caught.side
    const sideLabel = side === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới'
    const pickedName = pickedFiles
      ? (pickedFiles[side]?.trim() || null)
      : extractFilenamePrefix(caught.message)
    const sidePrefix = pickedName ? `${sideLabel} (${pickedName}): ` : `${sideLabel}: `
    const known = KNOWN_ERROR_MESSAGES[caught.code]
    if (known) {
      return { message: `${sidePrefix}${known}`, side }
    }
    if (caught.code === 'REQUEST_FAILED') {
      if (caught.status === 413) {
        return { message: `${sidePrefix}Dung lượng yêu cầu vượt quá giới hạn 15 MiB.`, side }
      }
      if (caught.status === 422) {
        return { message: `${sidePrefix}Dữ liệu gửi lên không hợp lệ. Vui lòng kiểm tra lại tệp đã chọn.`, side }
      }
      return { message: `${sidePrefix}Không thể xử lý yêu cầu lúc này. Vui lòng thử lại sau.`, side }
    }
    return {
      message: `${sidePrefix}Không thể xử lý yêu cầu do lỗi chưa xác định. Vui lòng thử lại sau.`,
      codeDetail: caught.code,
      side,
    }
  }
  const filePrefix = extractFilenamePrefix(caught.message)
  const prefix = filePrefix ? `${filePrefix}: ` : ''
  const known = KNOWN_ERROR_MESSAGES[caught.code]
  if (known) {
    return { message: `${prefix}${known}` }
  }
  if (caught.code === 'REQUEST_FAILED') {
    if (caught.status === 413) {
      return { message: `${prefix}Dung lượng yêu cầu vượt quá giới hạn 15 MiB.` }
    }
    if (caught.status === 422) {
      return { message: 'Dữ liệu gửi lên không hợp lệ. Vui lòng kiểm tra lại nội dung hai phiên bản.' }
    }
    return { message: 'Không thể xử lý yêu cầu lúc này. Vui lòng thử lại sau.' }
  }
  return {
    message: `${prefix}Không thể xử lý yêu cầu do lỗi chưa xác định. Vui lòng thử lại sau.`,
    codeDetail: caught.code,
  }
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly side?: ErrorSide

  constructor(message: string, status: number, code = 'REQUEST_FAILED', side?: ErrorSide) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    if (isErrorSide(side)) this.side = side
  }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function isValidTableDiffEntry(value: unknown): boolean {
  if (!isPlainObject(value)) return false
  if (typeof value.table_index !== 'number' || !Number.isInteger(value.table_index) || value.table_index < 0) return false
  if (value.new_table_index !== undefined && value.new_table_index !== null
    && (typeof value.new_table_index !== 'number' || !Number.isInteger(value.new_table_index) || value.new_table_index < 0)) {
    return false
  }
  if (value.new_node_id !== undefined && value.new_node_id !== null && !isNonEmptyString(value.new_node_id)) {
    return false
  }
  if (value.warnings !== undefined && !isStringArray(value.warnings)) return false
  return true
}

function isValidMovedTextEntry(value: unknown): boolean {
  if (!isPlainObject(value)) return false
  if (!isNonEmptyString(value.from_node_id) || !isNonEmptyString(value.to_node_id)) return false
  if (typeof value.similarity !== 'number' || !Number.isFinite(value.similarity) || value.similarity < 0 || value.similarity > 1) {
    return false
  }
  const spans = [value.from_start, value.from_end, value.to_start, value.to_end]
  const present = spans.map((item) => item !== undefined && item !== null)
  if (present.some(Boolean)) {
    if (!present.every(Boolean)) return false
    if (!spans.every((item) => typeof item === 'number' && Number.isInteger(item) && item >= 0)) return false
    if ((value.from_start as number) >= (value.from_end as number)) return false
    if ((value.to_start as number) >= (value.to_end as number)) return false
  }
  return true
}

function isValidAlignmentRowExtras(row: Record<string, unknown>): boolean {
  if (row.warnings !== undefined && !isStringArray(row.warnings)) return false
  if (row.review_reasons !== undefined && !isStringArray(row.review_reasons)) return false
  if (row.table_diffs !== undefined && (!Array.isArray(row.table_diffs) || !row.table_diffs.every(isValidTableDiffEntry))) {
    return false
  }
  if (row.moved_text !== undefined && (!Array.isArray(row.moved_text) || !row.moved_text.every(isValidMovedTextEntry))) {
    return false
  }
  return true
}

function isStructuredResult(value: unknown): value is StructuredResult {
  if (!isPlainObject(value)) return false
  const result = value as Partial<StructuredResult>
  if (result.warnings !== undefined && !isStringArray(result.warnings)) return false
  if (result.scope_notice !== undefined && result.scope_notice !== null && typeof result.scope_notice !== 'string') {
    return false
  }
  if (result.ocr !== undefined && result.ocr !== null && !isPlainObject(result.ocr)) {
    return false
  }
  const rows = result.alignments
  if (!Array.isArray(rows) || rows.some((row) => !isPlainObject(row) || !isValidAlignmentRowExtras(row))) return false
  const stage = result.semantic_stage
  if (stage !== undefined) {
    if (!isPlainObject(stage)) return false
    if (stage.status === 'COMPLETE') {
      if (stage.error !== null) return false
    } else if (stage.status === 'INCOMPLETE_BUDGET') {
      if (!stage.error || !['ALIGNMENT_BUDGET_EXCEEDED', 'RESULT_TOO_LARGE'].includes(stage.error.error_code)
        || typeof stage.error.detail !== 'string' || !stage.error.detail.trim()) return false
      if (rows.some((row) => row.review_priority !== 'UNASSESSED'
        || !row.needs_review || !Array.isArray(row.warnings) || !row.warnings.includes('SEMANTIC_ANALYSIS_INCOMPLETE')
        || !Array.isArray(row.review_reasons) || !row.review_reasons.includes('SEMANTIC_ANALYSIS_INCOMPLETE')
        || ![row.old_entities, row.new_entities, row.entity_deltas, row.semantic_signals].every((values) => Array.isArray(values) && values.length === 0))) return false
    } else return false
  }
  if (stage?.status !== 'INCOMPLETE_BUDGET' && rows.some((row) => row.review_priority === 'UNASSESSED')) return false
  return isPlainObject(result.old_document)
    && Array.isArray(result.old_document.nodes)
    && isPlainObject(result.new_document)
    && Array.isArray(result.new_document.nodes)
    && typeof result.needs_review === 'boolean'
    && typeof result.b3_schema_version === 'string'
    && SUPPORTED_SCHEMA_VERSIONS.has(result.b3_schema_version)
}

function normalizeStructuredResult(result: StructuredResult): StructuredResult {
  return {
    ...result,
    warnings: Array.isArray(result.warnings) ? result.warnings : [],
    relations: Array.isArray(result.relations) ? result.relations : [],
    routing_metadata: result.routing_metadata ?? null,
    alignments: result.alignments.map((row) => ({
      ...row,
      change_types: Array.isArray(row.change_types) ? row.change_types : [],
      label_change: row.label_change ?? null,
      relation_ids: Array.isArray(row.relation_ids) ? row.relation_ids : [],
      table_diffs: Array.isArray(row.table_diffs)
        ? row.table_diffs.map((td) => ({
            ...td,
            new_node_id: td.new_node_id ?? null,
          }))
        : [],
      moved_text: Array.isArray(row.moved_text) ? row.moved_text : [],
    })),
  }
}

async function parseResponse(response: Response): Promise<StructuredResult> {
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const body = isPlainObject(data)
      ? (data as { error_code?: unknown; detail?: unknown; side?: unknown })
      : null
    const detail = Array.isArray(body?.detail)
      ? body.detail.map((item) => (isPlainObject(item) && typeof item.msg === 'string' ? item.msg : 'Dữ liệu không hợp lệ')).join(', ')
      : typeof body?.detail === 'string' && body.detail.trim()
        ? body.detail
        : 'Không thể xử lý yêu cầu.'
    const code = typeof body?.error_code === 'string' && body.error_code.trim() ? body.error_code : 'REQUEST_FAILED'
    const side = isErrorSide(body?.side) ? body.side : undefined
    throw new ApiError(String(detail), response.status, code, side)
  }
  if (!isStructuredResult(data)) throw new ApiError('Phản hồi structured không hợp lệ.', 502, 'INVALID_RESPONSE')
  return normalizeStructuredResult(data)
}

export async function compareText(oldText: string, newText: string, signal?: AbortSignal): Promise<StructuredResult> {
  const response = await fetch(`${API_BASE}/api/v1/comparisons/structured/text`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ old_text: oldText, new_text: newText }),
    signal,
  })
  return parseResponse(response)
}

export async function comparePdf(oldFile: File, newFile: File, signal?: AbortSignal): Promise<StructuredResult> {
  const body = new FormData()
  body.append('old_file', oldFile, oldFile.name)
  body.append('new_file', newFile, newFile.name)
  const response = await fetch(`${API_BASE}/api/v1/comparisons/structured/pdf`, { method: 'POST', body, signal })
  return parseResponse(response)
}

const OCR_SESSIONS = '/api/v1/ocr/sessions'
const OCR_BUSY_DELAY_MS = 5000
const OCR_PREVIEW_MAX_BYTES = 1024 * 1024
const OCR_PREVIEW_MAX_PIXELS = 2_000_000
const PNG_IHDR_PREFIX = [137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82]
const SESSION_ID = /^[A-Za-z0-9_-]{16,64}$/
const SESSION_TOKEN = /^[A-Za-z0-9_-]{43}$/

export interface OcrCapability {
  sessionId: string
  token: string
}

export class OcrApiError extends ApiError {
  readonly retryAfterMs: number
  readonly missingLanguages: string[]
  readonly missingPages: number[]

  constructor(response: Response, data: unknown) {
    const envelope = isPlainObject(data) ? data : {}
    super('Không thể xử lý yêu cầu OCR.', response.status,
      typeof envelope.error_code === 'string' ? envelope.error_code : 'REQUEST_FAILED',
      isErrorSide(envelope.side) ? envelope.side : undefined)
    const retryAfter = response.headers.get('Retry-After')?.trim()
    const isSeconds = retryAfter !== undefined && /^\d+$/.test(retryAfter)
    const delay = isSeconds ? Number(retryAfter) * 1000 : Date.parse(retryAfter ?? '') - Date.now()
    this.retryAfterMs = isSeconds || delay > 0 ? Math.min(delay, 60_000) : OCR_BUSY_DELAY_MS
    this.missingLanguages = Array.isArray(envelope.missing_languages)
      ? envelope.missing_languages.filter((pack) => pack === 'vie' || pack === 'eng') : []
    this.missingPages = Array.isArray(envelope.missing_pages) && envelope.missing_pages.length <= 20
      ? envelope.missing_pages.filter((page): page is number =>
          typeof page === 'number' && Number.isInteger(page) && page >= 1 && page <= 100)
      : []
  }
}

export function isOcrServerBusy(error: unknown): error is OcrApiError {
  return error instanceof OcrApiError && error.status === 503 && error.code === 'SERVER_BUSY'
}

export function isOcrDisabled(error: unknown) {
  return error instanceof ApiError && error.status === 404 && error.code === 'OCR_DISABLED'
}

const OCR_ERRORS: Record<string, string> = {
  OCR_DISABLED: 'OCR thử nghiệm chưa được bật. Hãy dùng chế độ Văn bản hoặc PDF kỹ thuật số.',
  OCR_CONTAINMENT_UNAVAILABLE: 'Môi trường xử lý OCR cục bộ chưa đáp ứng yêu cầu lưu tệp tạm. Hãy kiểm tra cấu hình máy chủ cục bộ.',
  OCR_ENGINE_UNAVAILABLE: 'Công cụ OCR (Tesseract) chưa sẵn sàng. Hãy kiểm tra cài đặt cục bộ rồi thử lại.',
  OCR_ORIGIN_NOT_ALLOWED: 'Máy chủ từ chối địa chỉ mở ứng dụng. Hãy kiểm tra cấu hình máy chủ cục bộ.',
  OCR_SESSION_NOT_FOUND: 'Phiên OCR không còn trên máy chủ. Hãy chọn lại tệp để bắt đầu phiên mới.',
  OCR_SESSION_EXPIRED: 'Phiên tệp tạm trên máy chủ đã hết hạn. Hãy chọn lại tệp để bắt đầu phiên mới.',
  OCR_SELECTION_LOCKED: 'Phạm vi và cài đặt đã khóa khi nhận dạng bắt đầu. Hãy tạo phiên mới để đổi cài đặt.',
  OCR_PAGE_BUSY: 'Trang đang được xử lý. Hãy cập nhật trạng thái trước khi tiếp tục.',
  OCR_SESSION_BUSY: 'Phiên đang được xử lý. Hãy cập nhật trạng thái trước khi tiếp tục.',
  OCR_ATTEMPT_LIMIT: 'Trang đã hết số lần thử trong phiên này.',
  OCR_OPERATION_CANCELLED: 'Đã hủy thao tác nhận dạng.',
  OCR_SESSION_QUOTA: 'Đã đạt giới hạn phiên OCR. Hãy đóng phiên khác hoặc chờ phiên hết hạn.',
  OCR_STORAGE_QUOTA: 'Đã đạt giới hạn dữ liệu tạm. Hãy đóng phiên khác hoặc chờ phiên hết hạn.',
  OCR_OPERATION_QUOTA: 'Đã đạt giới hạn thao tác OCR. Hãy chờ rồi thử lại.',
  OCR_SELECTION_REQUIRED: 'Hãy chọn phạm vi trang trước khi nhận dạng.',
  OCR_ATTEMPT_SUPERSEDED: 'Lần nhận dạng này đã bị thay bằng lần mới hơn. Hãy cập nhật trạng thái.',
  OCR_INVALID_PAGE_RANGE: 'Phạm vi trang không hợp lệ. Kiểm tra lại số trang đã chọn.',
  OCR_INVALID_REQUEST: 'Yêu cầu OCR không hợp lệ. Hãy làm mới trang và thử lại.',
  OCR_PAGE_LIMIT_EXCEEDED: 'Vượt quá số trang OCR cho phép trong một lần. Hãy chọn ít trang hơn.',
  OCR_PAGE_ALREADY_COMPLETE: 'Trang này đã nhận dạng xong.',
  OCR_PAGE_ALREADY_CONFIRMED: 'Trang này đã được xác nhận.',
  OCR_UNRECOGNIZED_INK: 'Không đọc được chữ trên trang. Có thể thử lại riêng trang này.',
  OCR_STALE_REVISION: 'Phiên bản đã thay đổi. Bản nháp vẫn được giữ. Hãy kiểm tra dữ liệu mới trước khi lưu lại.',
  OCR_CONFIRMATION_REQUIRED: 'Hãy đối chiếu ảnh hoặc loại trừ các trang còn thiếu trong phạm vi so sánh.',
  OCR_NO_COMPARABLE_TEXT: 'Mỗi phiên bản cần có văn bản để so sánh.',
  OCR_PREVIEW_NOT_READY: 'Ảnh gốc chưa sẵn sàng. Hãy chạy hoặc thử lại OCR cho trang này.',
  OCR_PREVIEW_REQUIRED: 'Hãy mở ảnh gốc trước khi xác nhận trang.',
  OCR_ARTIFACT_TOO_LARGE: 'Dữ liệu trang vượt giới hạn kích thước. Hãy rút gọn phần hiệu đính hoặc chọn lại phạm vi.',
  INVALID_TEXT_COMBINING_RUN: 'Văn bản có quá nhiều dấu kết hợp trên một ký tự. Hãy kiểm tra nội dung đã nhập.',
  SERVER_BUSY: 'Máy chủ đang bận. Vui lòng thử lại sau ít giây.',
}

export function formatOcrError(error: unknown, context?: { page?: number; language?: string }): string {
  if (!(error instanceof ApiError)) {
    return 'Không thể kết nối máy chủ cục bộ. Kiểm tra API đang chạy rồi nhấn “Thử lại”.'
  }
  if (error.code === 'OCR_LANGUAGE_UNAVAILABLE') {
    const packs = error instanceof OcrApiError ? error.missingLanguages.join(', ') : ''
    return `Thiếu gói ngôn ngữ ${packs || context?.language || 'đã chọn'} trên máy chủ.`
  }
  if (error.code === 'PROCESSING_TIMEOUT' && context?.page) {
    return `Trang ${context.page} vượt quá thời gian xử lý. Có thể thử lại riêng trang này.`
  }
  return OCR_ERRORS[error.code] ?? KNOWN_ERROR_MESSAGES[error.code]
    ?? 'Không thể xử lý yêu cầu OCR. Kiểm tra tệp và cài đặt rồi thử lại.'
}

async function fetchOcr(url: string, init: RequestInit, capability?: OcrCapability) {
  const headers = new Headers(init.headers)
  if (capability) headers.set('Authorization', `Bearer ${capability.token}`)
  // OCR capabilities must stay on the UI origin, including in a Vite proxy deployment.
  const response = await fetch(url, {
    ...init, headers, mode: 'same-origin', credentials: 'omit', cache: 'no-store', redirect: 'error',
  })
  if (!response.ok) throw new OcrApiError(response, await response.json().catch(() => null))
  return response
}

async function readOcrPreview(response: Response, signal: AbortSignal): Promise<Blob> {
  const invalidImage = () => new ApiError('Ảnh gốc không hợp lệ.', 502, 'INVALID_RESPONSE')
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== 'image/png'
    || Number(response.headers.get('Content-Length')) > OCR_PREVIEW_MAX_BYTES) {
    void response.body?.cancel().catch(() => undefined)
    throw invalidImage()
  }
  if (!response.body) throw invalidImage()
  const reader = response.body.getReader()
  const bytes = new Uint8Array(OCR_PREVIEW_MAX_BYTES)
  let length = 0
  try {
    for (;;) {
      signal.throwIfAborted()
      const { done, value } = await reader.read()
      if (done) break
      if (value.byteLength > bytes.length - length) throw invalidImage()
      bytes.set(value, length)
      length += value.byteLength
    }
  } catch (error) {
    void reader.cancel().catch(() => undefined)
    throw error
  } finally {
    reader.releaseLock()
  }
  if (length < 33 || !PNG_IHDR_PREFIX.every((byte, index) => bytes[index] === byte)) throw invalidImage()
  const header = new DataView(bytes.buffer)
  const width = header.getUint32(16)
  const height = header.getUint32(20)
  if (!width || !height || width * height > OCR_PREVIEW_MAX_PIXELS) throw invalidImage()
  return new Blob([bytes.subarray(0, length)], { type: 'image/png' })
}

async function previewDataUrl(png: Blob, signal: AbortSignal): Promise<string> {
  signal.throwIfAborted()
  const reader = new FileReader()
  const abort = () => reader.abort()
  signal.addEventListener('abort', abort, { once: true })
  try {
    return await new Promise<string>((resolve, reject) => {
      reader.onloadend = () => {
        if (signal.aborted) reject(signal.reason)
        else if (typeof reader.result === 'string') resolve(reader.result)
        else reject(new ApiError('Ảnh gốc không hợp lệ.', 502, 'INVALID_RESPONSE'))
      }
      reader.readAsDataURL(png)
    })
  } finally {
    signal.removeEventListener('abort', abort)
  }
}

async function requestOcr<T>(url: string, init: RequestInit, capability?: OcrCapability): Promise<T> {
  const response = await fetchOcr(url, init, capability)
  if (response.status === 204) return undefined as T
  const data: unknown = await response.json().catch(() => null)
  if (!isPlainObject(data)) throw new ApiError('Phản hồi OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
  return data as T
}

function ocrSessionPath({ sessionId }: OcrCapability) {
  if (!SESSION_ID.test(sessionId)) throw new ApiError('Phiên OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
  return `${OCR_SESSIONS}/${sessionId}`
}

function checkedOcrSession(session: OcrSession, id: string, kind?: OcrDocumentKind): OcrSession {
  if (!session || session.session_id !== id || !SESSION_ID.test(id)
    || !Number.isInteger(session.page_count) || session.page_count < 1 || session.page_count > 100
    || !Array.isArray(session.pages) || (session.kind !== 'SCAN' && session.kind !== 'DIGITAL')
    || (kind && session.kind !== kind)) {
    throw new ApiError('Phản hồi phiên OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
  }
  return session
}

function ocrJson(method: 'POST' | 'PUT', payload: unknown, signal?: AbortSignal): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload), signal }
}

function validReviewPayload(review: unknown) {
  return isPlainObject(review) && isNonEmptyString(review.review_revision) && typeof review.text === 'string'
    && isStringArray(review.excluded_line_ids) && Array.isArray(review.provenance_runs) && Array.isArray(review.critical_spans)
    && isStringArray(review.warning_codes) && isStringArray(review.failed_attempt_warning_codes)
}

function isPageRange(value: unknown): value is OcrPageRange {
  return isPlainObject(value)
    && typeof value.first_page === 'number' && Number.isInteger(value.first_page) && value.first_page >= 1
    && typeof value.last_page === 'number' && Number.isInteger(value.last_page)
    && value.last_page >= value.first_page && value.last_page <= 100
}

function isOcrSpan(span: unknown, allowEmpty = false) {
  return Array.isArray(span) && span.length === 2 && span.every(Number.isSafeInteger)
    && span[0] >= 0 && (allowEmpty ? span[1] >= span[0] : span[1] > span[0])
}

function isOcrRun(value: unknown) {
  return isPlainObject(value) && (value.kind === 'OCR' || value.kind === 'PDF_TEXT' || value.kind === 'USER_EDITED')
    && isOcrSpan(value.span)
    && (value.recognition_span == null || isOcrSpan(value.recognition_span))
}

function isNullableNonNegativeInteger(value: unknown) {
  return value === null || (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0)
}

function validComparedTable(table: unknown) {
  return isPlainObject(table) && isNonEmptyString(table.table_id)
    && (table.assessment === 'STRUCTURED' || table.assessment === 'UNASSESSED')
    && isNullableNonNegativeInteger(table.row_count) && isNullableNonNegativeInteger(table.column_count)
    && isStringArray(table.warning_codes)
    && Array.isArray(table.transcript_spans) && table.transcript_spans.every((span) => isOcrSpan(span))
    && (table.node_id === null || typeof table.node_id === 'string') && isNullableNonNegativeInteger(table.table_index)
}

function validComparedEdit(edit: unknown) {
  return isPlainObject(edit) && typeof edit.before === 'string' && typeof edit.after === 'string'
    && (edit.transcript_span === null || isOcrSpan(edit.transcript_span, true))
    && (edit.recognition_span === null || isOcrSpan(edit.recognition_span, true))
}

function validComparedCriticalSpan(value: unknown) {
  return isPlainObject(value) && isOcrSpan(value.span)
    && ['money', 'date', 'number', 'percent', 'negation'].some((kind) => kind === value.kind)
}

function validComparedScope(scope: unknown, ref: OcrSessionRef) {
  if (!isPlainObject(scope) || !isPageRange(scope.selection) || !isPageRange(scope.range)) return false
  const { range, selection, physical_page_count: count, pages, kind } = scope
  const requested = ref.range ?? selection
  const scanSettings = selection as Partial<{ language: string; policy: string }>
  return (kind === 'DIGITAL' || (kind === 'SCAN'
      && ['vie', 'eng', 'vie+eng'].includes(scanSettings.language ?? '')
      && ['AUTO_MIXED', 'FORCE_OCR'].includes(scanSettings.policy ?? '')))
    && scope.revision === ref.revision
    && typeof count === 'number' && Number.isInteger(count) && count <= 100 && count >= selection.last_page
    && range.first_page >= selection.first_page && range.last_page <= selection.last_page
    && range.first_page === requested.first_page && range.last_page === requested.last_page
    && typeof scope.edits_truncated === 'boolean' && isStringArray(scope.warning_codes)
    && Array.isArray(pages) && pages.length === range.last_page - range.first_page + 1
    && pages.every((page, index) => isPlainObject(page)
      && page.page === range.first_page + index
      && (kind === 'DIGITAL' ? page.review_status === null
        : (page.review_status === 'CHECKED_AGAINST_IMAGE' || page.review_status === 'CONFIRMED_BLANK' || page.review_status === 'EXCLUDED'))
      && typeof page.edited_line_count === 'number' && Number.isSafeInteger(page.edited_line_count) && page.edited_line_count >= 0
      && isStringArray(page.warning_codes) && isStringArray(page.failed_attempt_warning_codes)
      && Array.isArray(page.provenance_runs) && page.provenance_runs.every(isOcrRun)
      && Array.isArray(page.tables) && page.tables.every(validComparedTable)
      && Array.isArray(page.edits) && page.edits.every(validComparedEdit)
      && Array.isArray(page.critical_spans) && page.critical_spans.every(validComparedCriticalSpan))
}

export const ocrApi = {
  async probe(signal: AbortSignal): Promise<{ enabled: boolean; notice?: string }> {
    if (import.meta.env.VITE_OCR_FIRST_CLASS_ENABLED !== '1' || signal.aborted) return { enabled: false }
    // SPEC v2 has no discovery route. A well-formed nonexistent ID with a dummy
    // Bearer checks that the enabled router reaches its uniform lookup error.
    const capability = { sessionId: crypto.randomUUID(), token: '0'.repeat(43) }
    try {
      await this.session(capability, signal)
    } catch (error) {
      if (error instanceof ApiError && error.status === 404 && error.code === 'OCR_SESSION_NOT_FOUND') {
        return { enabled: true }
      }
      if (error instanceof ApiError && ['OCR_CONTAINMENT_UNAVAILABLE', 'OCR_ENGINE_UNAVAILABLE'].includes(error.code)) {
        return { enabled: false, notice: formatOcrError(error) }
      }
    }
    return { enabled: false }
  },

  async create(file: File, kind: OcrDocumentKind, signal?: AbortSignal): Promise<OcrSessionCreated> {
    const body = new FormData()
    body.append('file', file, file.name)
    body.append('kind', kind)
    const created = await requestOcr<OcrSessionCreated>(OCR_SESSIONS, { method: 'POST', body, signal })
    if (typeof created.session_token !== 'string' || !SESSION_TOKEN.test(created.session_token)) {
      throw new ApiError('Phản hồi phiên OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    checkedOcrSession(created.session, created.session?.session_id, kind)
    return created
  },

  async session(capability: OcrCapability, signal?: AbortSignal) {
    const session = await requestOcr<OcrSession>(ocrSessionPath(capability), { method: 'GET', signal }, capability)
    return checkedOcrSession(session, capability.sessionId)
  },

  async selection(capability: OcrCapability, selection: OcrSelection, signal?: AbortSignal) {
    const session = await requestOcr<OcrSession>(
      `${ocrSessionPath(capability)}/selection`, ocrJson('PUT', selection, signal), capability,
    )
    return checkedOcrSession(session, capability.sessionId)
  },

  stage<S extends OcrPageStage>(
    capability: OcrCapability, page: number, stage: S, operationId: string, signal: AbortSignal,
  ) {
    return requestOcr<S extends 'PREVIEW' ? OcrPreview : OcrRecognition>(
      `${ocrSessionPath(capability)}/pages/${page}/${stage === 'PREVIEW' ? 'preview' : 'recognize'}`,
      ocrJson('POST', { operation_id: operationId }, signal), capability,
    )
  },

  async page(capability: OcrCapability, page: number, signal?: AbortSignal) {
    const detail = await requestOcr<OcrPageDetail>(`${ocrSessionPath(capability)}/pages/${page}`, { method: 'GET', signal }, capability)
    const recognition = detail.recognition
    if (!isPlainObject(detail.state) || (detail.preview !== null && !isPlainObject(detail.preview))
      || (recognition !== null && (!isPlainObject(recognition) || typeof recognition.text !== 'string'
        || !Array.isArray(recognition.lines) || !Array.isArray(recognition.tables) || !Array.isArray(recognition.warnings)))
      || (detail.review !== null && !validReviewPayload(detail.review))) {
      throw new ApiError('Phản hồi trang OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    return detail
  },

  async imageDataUrl(capability: OcrCapability, page: number, signal: AbortSignal) {
    const response = await fetchOcr(`${ocrSessionPath(capability)}/pages/${page}/image`, { method: 'GET', signal }, capability)
    // The UI CSP permits data: for images. Encode only the validated PNG body.
    return previewDataUrl(await readOcrPreview(response, signal), signal)
  },

  async review(capability: OcrCapability, page: number, write: OcrReviewWrite, signal: AbortSignal) {
    const result = await requestOcr<OcrReviewResult>(`${ocrSessionPath(capability)}/pages/${page}/review`,
      ocrJson('PUT', write, signal), capability)
    if (!isNonEmptyString(result.revision) || !validReviewPayload(result.review)) {
      throw new ApiError('Phản hồi hiệu đính OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    return result
  },

  async compare(old: OcrSessionRef, next: OcrSessionRef, oldCapability: OcrCapability,
    newCapability: OcrCapability, operationId: string, signal: AbortSignal) {
    if (old.session_id !== oldCapability.sessionId || next.session_id !== newCapability.sessionId
      || !SESSION_ID.test(old.session_id) || !SESSION_ID.test(next.session_id)) {
      throw new ApiError('Phiên OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    const init = ocrJson('POST', { operation_id: operationId, old, new: next }, signal)
    const headers = new Headers(init.headers)
    headers.set('X-OCR-Old-Token', oldCapability.token)
    headers.set('X-OCR-New-Token', newCapability.token)
    const result = await requestOcr<OcrComparisonResult>('/api/v1/comparisons/structured/ocr', { ...init, headers })
    const scope = result.scan_ocr
    if (!isStructuredResult(result) || !isPlainObject(scope) || scope.review_required !== true
      || scope.transcript_coverage !== 'ALL_INCLUDED_PAGES_REVIEWED'
      || !['COMPLETE', 'PARTIAL', 'INCOMPLETE'].includes(scope.processing_status)
      || !validComparedScope(scope.old, old) || !validComparedScope(scope.new, next)
      || (scope.old.kind !== 'SCAN' && scope.new.kind !== 'SCAN')
      || !isNonEmptyString(result.scope_notice)
      || Object.hasOwn(result, 'ocr')
      || [result.old_document, result.new_document].some((doc) =>
        ['ocr_pages', 'ocr_lines', 'ocr_evidence'].some((key) => Object.hasOwn(doc, key))
        || doc.nodes.some((node) => !isPlainObject(node) || typeof node.own_text !== 'string'))) {
      throw new ApiError('Phản hồi so sánh OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    for (const side of ['old', 'new'] as const) {
      const doc = side === 'old' ? result.old_document : result.new_document
      if (!doc.nodes.some((node) => node.own_text.trim())) {
        throw new ApiError('Thiếu văn bản để so sánh.', 502, 'OCR_NO_COMPARABLE_TEXT', side)
      }
    }
    return { ...normalizeStructuredResult(result), scan_ocr: scope }
  },

  async cancel(capability: OcrCapability, operationId: string, signal: AbortSignal) {
    const result = await requestOcr<OcrCancelResult>(`${ocrSessionPath(capability)}/operations/${operationId}/cancel`,
      { method: 'POST', signal }, capability)
    if (result?.status !== 'CANCEL_REQUESTED' && result?.status !== 'TERMINAL') {
      throw new ApiError('Phản hồi hủy OCR không hợp lệ.', 502, 'INVALID_RESPONSE')
    }
    return result
  },

  delete(capability: OcrCapability, keepalive = false) {
    return requestOcr<void>(ocrSessionPath(capability), { method: 'DELETE', keepalive }, capability)
  },
}
