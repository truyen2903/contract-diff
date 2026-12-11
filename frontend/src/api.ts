import { OCR_LABEL, OCR_RELIABILITY_WARNING } from './ocr'
import type { StructuredResult } from './types'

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
