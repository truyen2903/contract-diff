import type { StructuredResult } from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
const SUPPORTED_SCHEMA_VERSIONS = new Set(['b3-v1', 'b3-v2'])

export class ApiError extends Error {
  readonly code: string
  readonly status: number

  constructor(message: string, status: number, code = 'REQUEST_FAILED') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function isStructuredResult(value: unknown): value is StructuredResult {
  if (!value || typeof value !== 'object') return false
  const result = value as Partial<StructuredResult>
  const rows = result.alignments
  if (!Array.isArray(rows) || rows.some((row) => !row || typeof row !== 'object')) return false
  const stage = result.semantic_stage
  if (stage !== undefined) {
    if (!stage || typeof stage !== 'object') return false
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
  return Boolean(result.old_document && result.new_document)
    && typeof result.needs_review === 'boolean'
    && typeof result.b3_schema_version === 'string'
    && SUPPORTED_SCHEMA_VERSIONS.has(result.b3_schema_version)
}

function normalizeStructuredResult(result: StructuredResult): StructuredResult {
  return {
    ...result,
    relations: Array.isArray(result.relations) ? result.relations : [],
    routing_metadata: result.routing_metadata ?? null,
    alignments: result.alignments.map((row) => ({
      ...row,
      change_types: Array.isArray(row.change_types) ? row.change_types : [],
      label_change: row.label_change ?? null,
      relation_ids: Array.isArray(row.relation_ids) ? row.relation_ids : [],
      table_diffs: Array.isArray(row.table_diffs) ? row.table_diffs : [],
    })),
  }
}

async function parseResponse(response: Response): Promise<StructuredResult> {
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const body = data as { error_code?: string; detail?: string | { msg?: string }[] } | null
    const detail = Array.isArray(body?.detail)
      ? body.detail.map((item) => item.msg ?? 'Dữ liệu không hợp lệ').join(', ')
      : body?.detail ?? 'Không thể xử lý yêu cầu.'
    throw new ApiError(String(detail), response.status, body?.error_code ?? 'REQUEST_FAILED')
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
