import { useEffect, useState, useSyncExternalStore } from 'react'
import { ApiError, formatOcrError, isOcrDisabled, isOcrServerBusy, ocrApi, OcrApiError, type OcrCapability } from './api'
import { codePointToUtf16Offsets } from './evidence'
import { SlotImageStaging, WorkspaceBuildCoordinator } from './ocrImageStaging'
import type {
  OcrComparisonResult, OcrCriticalKind, OcrDisposition, OcrDocumentKind, OcrLanguage, OcrPageDetail, OcrPageRange,
  OcrPageStage, OcrPageState, OcrPreview, OcrProvenance, OcrRecognition, OcrReview, OcrReviewWrite,
  OcrSelection, OcrSession, OcrSpan,
} from './types'

export const OCR_PAGE_LIMIT = 20
export { OCR_SOURCE_LABELS } from './ocr'
const PAGE_ATTEMPT_LIMIT = 3
const MAX_FILE_BYTES = 15 * 1024 * 1024
const MAX_SETTLE_MS = 32_000
const SESSION_GONE = new Set(['OCR_SESSION_EXPIRED', 'OCR_SESSION_NOT_FOUND'])
const INDEPENDENT_FAILURES = new Set([
  'OCR_RENDER_FAILED', 'PROCESSING_FAILED', 'PROCESSING_TIMEOUT', 'OCR_ARTIFACT_TOO_LARGE',
  'OCR_UNRECOGNIZED_INK', 'OCR_OPERATION_CANCELLED',
])

type Slot = 'old' | 'new'
type RunMode = 'start' | 'resume' | 'retry'
type WorkKind = 'upload' | 'close' | 'select' | 'run' | 'sync' | 'review' | 'compare'

export interface OcrReviewDraft {
  text: string
  excludedLineIds: string[]
  recognitionRevision: string | null
  reviewRevision: string | null
}

interface Draft {
  rangeMode: 'all' | 'range'
  range: string
  language: OcrLanguage
  forced: boolean
}

interface OcrDocument {
  kind: OcrDocumentKind
  file: File | null
  capability: OcrCapability | null
  session: OcrSession | null
  draft: Draft
  error: string | null
  paused: boolean
  unavailable: boolean
  needsSync: boolean
  undecidedOperation: string | null
  pageDetails: Partial<Record<number, OcrPageDetail>>
  reviewDrafts: Partial<Record<number, OcrReviewDraft>>
  compareRange: string
}

interface ActiveWork {
  slot: Slot
  kind: WorkKind
  operation: { id: string; page: number; stage: OcrPageStage } | null
  compareId?: string
  stopping: boolean
  backingOff: boolean
  timing: { elapsedMs: number; remainingMs: number | null } | null
}

interface WorkspaceState {
  enabled: boolean
  notice?: string
  paired: boolean
  documents: Record<Slot, OcrDocument>
  work: ActiveWork | null
  review: { slot: Slot; page: number } | null
  handoff: boolean
  compareNotice: { text: string; error: boolean } | null
}

function emptyDocument(kind: OcrDocumentKind = 'SCAN'): OcrDocument {
  return {
    kind, file: null, capability: null, session: null, error: null, paused: false, unavailable: false,
    needsSync: false, undecidedOperation: null, pageDetails: {}, reviewDrafts: {}, compareRange: '',
    draft: { rangeMode: 'all', range: '', language: 'vie+eng', forced: true },
  }
}

export function ocrDocumentLabel(slot: Slot, paired: boolean) {
  return paired ? (slot === 'old' ? 'Phiên bản cũ' : 'Phiên bản mới') : 'Tài liệu PDF cần OCR'
}

export function isOcrSelectionLocked(session: OcrSession | null) {
  return Boolean(session?.pages.some((page) => page.recognition_attempts > 0))
    || session?.active?.stage === 'RECOGNIZE'
}

async function deleteOcrSession(capability: OcrCapability) {
  try {
    await ocrApi.delete(capability)
  } catch (error) {
    if (!(error instanceof ApiError && SESSION_GONE.has(error.code))) throw error
  }
}

export function ocrPageUsable(page: OcrPageState) {
  return page.recognition_status === 'COMPLETE' || page.recognition_status === 'PARTIAL'
}

export function ocrDetailMatches(detail: OcrPageDetail, page: OcrPageState) {
  return detail.state.page === page.page && detail.state.preview_ready === page.preview_ready
    && detail.state.preview_attempts === page.preview_attempts
    && detail.state.recognition_attempts === page.recognition_attempts
    && detail.state.recognition_revision === page.recognition_revision && detail.state.review_revision === page.review_revision
    && detail.state.review_status === page.review_status
}

export function ocrDraftMatches(draft: OcrReviewDraft, page: OcrPageState) {
  return draft.recognitionRevision === page.recognition_revision && draft.reviewRevision === page.review_revision
}

export function recognitionLines(recognition: OcrRecognition | null) {
  if (!recognition) return []
  const offsets = codePointToUtf16Offsets(recognition.text)
  return recognition.lines.map((line) => ({ ...line, text: recognition.text.slice(offsets[line.span[0]], offsets[line.span[1]]) }))
}

export function reviewBaseline(detail: OcrPageDetail, excluded: readonly string[] = []) {
  return excluded.length
    ? recognitionLines(detail.recognition).filter((line) => !excluded.includes(line.line_id)).map((line) => line.text).join('\n')
    : detail.recognition?.text ?? ''
}

export function initialReviewDraft(detail: OcrPageDetail): OcrReviewDraft {
  const review = detail.review
  return {
    text: review?.disposition === 'CHECKED_AGAINST_IMAGE' ? review.text : review?.disposition === 'CONFIRMED_BLANK' ? '' : reviewBaseline(detail),
    excludedLineIds: review?.excluded_line_ids ?? [],
    recognitionRevision: detail.state.recognition_revision, reviewRevision: detail.state.review_revision,
  }
}

function uniquePositions(lines: readonly string[]) {
  const positions = new Map<string, number>()
  lines.forEach((line, index) => positions.set(line, positions.has(line) ? -1 : index))
  return positions
}

// Client estimates apply to drafts. Saved source claims come from the review runs.
export function reviewLines(detail: OcrPageDetail, draft?: OcrReviewDraft) {
  const { text, excludedLineIds } = draft ?? initialReviewDraft(detail)
  const original = recognitionLines(detail.recognition).filter((line) => !excludedLineIds.includes(line.line_id))
  const edited = text.split('\n')
  const compatible = (!draft || ocrDraftMatches(draft, detail.state)) && ocrPageUsable(detail.state)
  const saved = !draft && detail.review?.disposition === 'CHECKED_AGAINST_IMAGE' ? detail.review : null
  const baselineTexts = original.map((line) => line.text)
  const identity = text === reviewBaseline(detail, excludedLineIds)
  const originalPositions = uniquePositions(baselineTexts)
  const editedPositions = uniquePositions(edited)
  const positions = edited.map((line, index) => identity ? index
    : editedPositions.get(line) === index ? originalPositions.get(line) ?? -1 : -1)
  // Any inversion disqualifies both participating anchors.
  const ceiling: number[] = []
  for (let i = positions.length - 1, next = Infinity; i >= 0; i--) {
    ceiling[i] = next
    if (positions[i] >= 0) next = Math.min(next, positions[i])
  }
  const originalsBySpan = new Map(original.map((line) => [line.span.join(','), line]))
  const savedRuns = saved?.provenance_runs ?? []
  const savedCritical = saved?.critical_spans ?? []
  let cpStart = 0
  let runIndex = 0
  let criticalIndex = 0
  let previous = -1
  return edited.map((line, index) => {
    const cpEnd = cpStart + codePointToUtf16Offsets(line).length - 1
    const span: OcrSpan = [cpStart, cpEnd]
    cpStart = cpEnd + 1
    const position = positions[index]
    const anchor = compatible && position > previous && position < ceiling[index] ? original[position] : undefined
    previous = Math.max(previous, position)
    while (runIndex < savedRuns.length && savedRuns[runIndex].span[1] <= span[0]) runIndex++
    const runs = []
    for (let i = runIndex; i < savedRuns.length && savedRuns[i].span[0] < span[1]; i++) {
      if (savedRuns[i].span[1] > span[0]) runs.push(savedRuns[i])
    }
    const kinds = [...new Set<OcrProvenance>(saved ? runs.map((run) => run.kind) : anchor ? [anchor.source] : ['USER_EDITED'])]
    const run = runs.length === 1 ? runs[0] : undefined
    const linked = run?.recognition_span && run.kind !== 'USER_EDITED' && run.span.join(',') === span.join(',')
      ? originalsBySpan.get(run.recognition_span.join(',')) : undefined
    const sourceLine = saved ? linked?.text === line && linked?.source === run?.kind && compatible
      ? linked : undefined : anchor
    while (criticalIndex < savedCritical.length && savedCritical[criticalIndex].span[1] <= span[0]) criticalIndex++
    const critical: OcrCriticalKind[] = []
    for (let i = criticalIndex; i < savedCritical.length && savedCritical[i].span[0] < span[1]; i++) {
      critical.push(savedCritical[i].kind)
    }
    return { text: line, span, kinds, sourceLine, critical }
  })
}

function parsePageRange(value: string): OcrPageRange | null {
  const match = /^(\d+)(?:\s*-\s*(\d+))?$/.exec(value.trim())
  return match ? { first_page: Number(match[1]), last_page: Number(match[2] ?? match[1]) } : null
}

export function compareScope(document: OcrDocument): OcrPageRange | null {
  const { session, compareRange } = document
  if (!session || (session.kind === 'SCAN' && !session.selection)) return null
  const selection = session.selection ?? { first_page: 1, last_page: session.page_count }
  if (!compareRange.trim()) return selection
  const range = parsePageRange(compareRange)
  if (!range) return null
  const { first_page, last_page } = range
  return first_page >= selection.first_page && last_page <= selection.last_page && first_page <= last_page
    ? range : null
}

function inScope(page: number, range: OcrPageRange) {
  return page >= range.first_page && page <= range.last_page
}

function validReviewText(text: string) {
  let length = 0
  for (const character of text) {
    const cp = character.codePointAt(0)!
    if (++length > 20_000 || (cp < 32 && cp !== 9 && cp !== 10) || (cp >= 127 && cp <= 159)
      || (cp >= 0xD800 && cp <= 0xDFFF)) return false
  }
  return true
}

function reviewMatchesWrite(review: OcrReview | null, write: OcrReviewWrite): review is OcrReview {
  return Boolean(review?.review_revision && review.recognition_revision === write.recognition_revision
    && review.disposition === write.disposition && review.text === write.text
    && review.excluded_line_ids.join('\n') === write.excluded_line_ids.join('\n'))
}

function coherentDetail(detail: OcrPageDetail, page: OcrPageState) {
  return ocrDetailMatches(detail, page)
    && (detail.recognition?.recognition_revision ?? null) === page.recognition_revision
    && (detail.review?.review_revision ?? null) === page.review_revision
    && Boolean(detail.preview) === page.preview_ready && (!detail.preview || detail.preview.page === page.page)
    && (!detail.recognition || (detail.recognition.page === page.page && detail.recognition.status === page.recognition_status))
    && (!detail.review || (detail.review.recognition_revision === page.recognition_revision && detail.review.disposition === page.review_status))
}

export function compareBlock(documents: WorkspaceState['documents']) {
  if (!documents.old.session || !documents.new.session) return 'Chọn tệp PDF cho cả hai phiên bản.'
  if (documents.old.kind === 'DIGITAL' && documents.new.kind === 'DIGITAL') return 'Dùng chế độ PDF kỹ thuật số để so sánh hai bản kỹ thuật số.'
  let count = 0
  for (const slot of ['old', 'new'] as const) {
    const document = documents[slot]
    const label = ocrDocumentLabel(slot, true)
    const { session } = document
    if (!session || !document.capability || document.unavailable || document.needsSync || session.active) return `${label}: cần phiên đang hoạt động và đã đồng bộ.`
    const selection = resolveOcrSelection(document, label)
    if (!isOcrSelectionLocked(session) && ('error' in selection || !sameOcrSelection(session.selection, selection.selection))) {
      return `${label}: lưu phạm vi đã chọn trước khi so sánh.`
    }
    const range = compareScope(document)
    if (!range) return `${label}: chọn khoảng trang hợp lệ trong phạm vi đã lưu.`
    if (document.kind !== 'SCAN') continue
    count += range.last_page - range.first_page + 1
    const pages = session.pages.filter(({ page }) => inScope(page, range))
    if (pages.some(({ page }) => Boolean(document.reviewDrafts[page]))) return `${label}: còn bản nháp chưa lưu trong phạm vi so sánh.`
    const pending = pages.filter((page) => !page.review_revision || page.review_status === 'UNREVIEWED')
    if (pending.length || pages.length !== range.last_page - range.first_page + 1) {
      return `${label}: cần đối chiếu hoặc loại trừ các trang ${pending.map(({ page }) => page).join(', ') || 'còn thiếu'}.`
    }
    if (!pages.some((page) => page.review_status === 'CHECKED_AGAINST_IMAGE')) return `${label}: cần ít nhất một trang có văn bản đã đối chiếu.`
  }
  return count > OCR_PAGE_LIMIT ? `Tổng số trang cần OCR là ${count} trang, vượt giới hạn 20 trang mỗi lần.` : null
}

function nextStage(page: OcrPageState) {
  return page.preview_ready ? 'RECOGNIZE' : 'PREVIEW'
}

function stageAttempt(page: OcrPageState, stage: OcrPageStage) {
  return stage === 'PREVIEW' ? page.last_preview_attempt : page.last_recognition_attempt
}

function attemptCount(page: OcrPageState, stage: OcrPageStage) {
  return stage === 'PREVIEW' ? page.preview_attempts : page.recognition_attempts
}

export function isOcrPagePending(page: OcrPageState) {
  return page.review_status === 'UNREVIEWED' && page.recognition_status === null
    && attemptCount(page, nextStage(page)) < PAGE_ATTEMPT_LIMIT
    && stageAttempt(page, nextStage(page)).status === 'PENDING'
}

export function isOcrPageRetryable(page: OcrPageState) {
  const stage = nextStage(page)
  return page.review_status === 'UNREVIEWED' && page.recognition_status !== 'COMPLETE'
    && attemptCount(page, stage) < PAGE_ATTEMPT_LIMIT
    && ['FAILED', 'CANCELLED', 'PARTIAL'].includes(stageAttempt(page, stage).status)
}

export function resolveOcrSelection(document: OcrDocument, label: string):
  { selection: OcrSelection; count: number } | { error: string } {
  const { session, draft, kind } = document
  if (!session) return { error: `Chọn tệp PDF cho ${label.toLowerCase()}.` }
  const max = session.page_count
  const range = draft.rangeMode === 'range' ? parsePageRange(draft.range) : { first_page: 1, last_page: max }
  if (!range || range.first_page < 1 || range.last_page < range.first_page) {
    return { error: `Khoảng trang không hợp lệ ở ${label}. Nhập theo dạng 1-5.` }
  }
  const { first_page, last_page } = range
  if (last_page > max) return { error: `${label} chỉ có ${max} trang; không thể chọn trang ${last_page}.` }
  const count = last_page - first_page + 1
  if (kind === 'DIGITAL') return { selection: draft.rangeMode === 'all' ? null : range, count: 0 }
  return { selection: { ...range, language: draft.language, policy: draft.forced ? 'FORCE_OCR' : 'AUTO_MIXED' }, count }
}

export function sameOcrSelection(first: OcrSelection, second: OcrSelection) {
  return first === second || (first && second && first.first_page === second.first_page
    && first.last_page === second.last_page
    && ('language' in first ? first.language : undefined) === ('language' in second ? second.language : undefined)
    && ('policy' in first ? first.policy : undefined) === ('policy' in second ? second.policy : undefined))
}

function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    function abort() {
      clearTimeout(timer)
      reject(signal.reason)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, Math.min(ms, 2_147_483_647))
    signal.addEventListener('abort', abort, { once: true })
    if (signal.aborted) abort()
  })
}

class OcrWorkspace {
  private readonly buildCoordinator = new WorkspaceBuildCoordinator()
  readonly imageStaging: Record<Slot, SlotImageStaging> = {
    old: new SlotImageStaging({ coordinator: this.buildCoordinator, getActiveWork: () => this.state.work }),
    new: new SlotImageStaging({ coordinator: this.buildCoordinator, getActiveWork: () => this.state.work }),
  }
  private state: WorkspaceState = {
    enabled: false, paired: false, documents: { old: emptyDocument(), new: emptyDocument() }, work: null,
    review: null, handoff: false, compareNotice: null,
  }
  private listeners = new Set<() => void>()
  private controller: AbortController | null = null
  private reconciliation: AbortController | null = null

  getSnapshot = () => this.state

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  private update(change: Partial<WorkspaceState>) {
    this.state = { ...this.state, ...change }
    for (const listener of this.listeners) listener()
  }

  private patch(slot: Slot, change: Partial<OcrDocument>) {
    this.update({ documents: { ...this.state.documents, [slot]: { ...this.state.documents[slot], ...change } } })
  }

  private patchWork(change: Partial<ActiveWork>) {
    if (this.state.work) this.update({ work: { ...this.state.work, ...change } })
  }

  private begin(slot: Slot, kind: WorkKind) {
    const controller = new AbortController()
    this.controller = controller
    this.update({ work: { slot, kind, operation: null, stopping: false, backingOff: false, timing: null } })
    this.patch(slot, { error: null })
    return controller.signal
  }

  private finish(signal: AbortSignal) {
    if (this.controller?.signal !== signal) return
    this.controller = null
    this.update({ work: null })
  }

  private report(slot: Slot, error: unknown, page = this.state.work?.operation?.page) {
    if (isOcrDisabled(error)) {
      this.pagehide()
      this.update({ enabled: false, notice: formatOcrError(error) })
      return
    }
    const document = this.state.documents[slot]
    const unavailable = error instanceof ApiError && SESSION_GONE.has(error.code)
    this.patch(slot, {
      error: formatOcrError(error, { page, language: document.draft.language }),
      ...(unavailable && { unavailable: true, needsSync: false, capability: null }),
    })
  }

  async probe(signal: AbortSignal) {
    await Promise.resolve()
    const availability = await ocrApi.probe(signal)
    if (!signal.aborted) this.update(availability)
  }

  setPaired = (paired: boolean) => {
    if (!this.state.work && (paired || this.state.documents.old.kind === 'SCAN')) {
      this.update({ paired, ...(!paired && this.state.review?.slot === 'new' && { review: null }) })
    }
  }

  setKind = (slot: Slot, kind: OcrDocumentKind) => {
    const document = this.state.documents[slot]
    if (!this.state.work && !document.file) this.patch(slot, emptyDocument(kind))
  }

  setDraft = (slot: Slot, change: Partial<Draft>) => {
    const document = this.state.documents[slot]
    if (this.state.work || document.needsSync || isOcrSelectionLocked(document.session)) return
    this.patch(slot, { draft: { ...document.draft, ...change }, error: null })
  }

  upload = async (slot: Slot, file: File): Promise<boolean> => {
    if (this.state.work || !this.state.enabled) return false
    const { kind } = this.state.documents[slot]
    const label = ocrDocumentLabel(slot, this.state.paired)
    if (!/\.pdf$/iu.test(file.name) || file.size > MAX_FILE_BYTES) {
      this.patch(slot, { error: /\.pdf$/iu.test(file.name)
        ? `${label} vượt quá giới hạn 15 MiB.`
        : `${label}: Chế độ này chỉ hỗ trợ tệp .pdf.` })
      return false
    }
    const document = this.state.documents[slot]
    if ((Object.keys(document.reviewDrafts).length || document.session?.pages.some((page) => page.review_revision !== null))
      && !window.confirm('Thay tệp sẽ xóa bản nháp và dữ liệu đã hiệu đính của phiên này. Bạn có muốn tiếp tục?')) return false
    const signal = this.begin(slot, 'upload')
    try {
      if (document.capability) await deleteOcrSession(document.capability)
      signal.throwIfAborted()
      if (this.state.review?.slot === slot) this.update({ review: null })
      this.update({ compareNotice: null })
      this.patch(slot, { ...emptyDocument(kind), file })
      const { session, session_token } = await this.backoff(slot, signal, () => ocrApi.create(file, kind, signal))
      const capability = { sessionId: session.session_id, token: session_token }
      if (signal.aborted) {
        void ocrApi.delete(capability, true).catch(() => undefined)
        return false
      }
      this.patch(slot, {
        capability, session,
        draft: { ...this.state.documents[slot].draft, rangeMode: kind === 'SCAN' && session.page_count > OCR_PAGE_LIMIT ? 'range' : 'all' },
      })
      return true
    } catch (error) {
      if (!signal.aborted) this.report(slot, error)
      return false
    } finally {
      this.finish(signal)
    }
  }

  close = async (slot: Slot): Promise<boolean> => {
    if (this.state.work) return false
    const document = this.state.documents[slot]
    if ((Object.keys(document.reviewDrafts).length || document.session?.pages.some((page) => page.review_revision !== null))
      && !window.confirm('Bản nháp và dữ liệu đã hiệu đính của phiên này sẽ bị xóa. Bạn có muốn tiếp tục?')) return false
    const signal = this.begin(slot, 'close')
    try {
      if (document.capability) await deleteOcrSession(document.capability)
      signal.throwIfAborted()
      this.patch(slot, emptyDocument(document.kind))
      if (this.state.review?.slot === slot) this.update({ review: null })
      this.update({ compareNotice: null })
      return true
    } catch (error) {
      if (!signal.aborted) this.report(slot, error)
      return false
    } finally {
      this.finish(signal)
    }
  }

  openReview = (slot: Slot, page?: number) => {
    const pages = this.state.documents[slot].session?.pages ?? []
    const target = page ?? pages.find((entry) => entry.preview_ready)?.page ?? pages[0]?.page
    if (target !== undefined && pages.some((entry) => entry.page === target)) this.update({ review: { slot, page: target } })
  }

  closeReview = () => this.update({ review: null })

  reviewImageError = (slot: Slot, error: unknown) => {
    if (isOcrDisabled(error) || (error instanceof ApiError && SESSION_GONE.has(error.code))) this.report(slot, error)
  }

  loadReview = async (slot: Slot, page: number, signal: AbortSignal) => {
    const { capability, needsSync } = this.state.documents[slot]
    if (!capability || needsSync || this.state.work) return
    try {
      const detail = await ocrApi.page(capability, page, signal)
      if (!signal.aborted && this.state.documents[slot].capability === capability) {
        const document = this.state.documents[slot]
        const current = document.session?.pages.find((entry) => entry.page === page)
        if (!current || !coherentDetail(detail, current)) {
          this.patch(slot, { needsSync: true })
          throw new ApiError('', 409, 'OCR_STALE_REVISION')
        }
        this.patch(slot, { pageDetails: { ...document.pageDetails, [page]: detail }, error: null })
      }
    } catch (error) {
      if (!signal.aborted && this.state.documents[slot].capability === capability) this.report(slot, error, page)
    }
  }

  private acceptReview(slot: Slot, session: OcrSession, detail: OcrPageDetail) {
    const document = this.state.documents[slot]
    const page = detail.state.page
    const reviewDrafts = { ...document.reviewDrafts }
    delete reviewDrafts[page]
    this.patch(slot, {
      session, pageDetails: { ...document.pageDetails, [page]: detail }, reviewDrafts, needsSync: false,
    })
    this.update({ compareNotice: null })
  }

  setReviewDraft = (slot: Slot, page: number, draft: OcrReviewDraft | null) => {
    if (this.state.work) return
    const document = this.state.documents[slot]
    const reviewDrafts = { ...document.reviewDrafts }
    const detail = document.pageDetails[page]
    const base = detail && initialReviewDraft(detail)
    if (!draft || (detail && base && ocrDraftMatches(draft, detail.state) && draft.text === base.text
      && draft.excludedLineIds.join('\n') === base.excludedLineIds.join('\n'))) delete reviewDrafts[page]
    else if (detail) reviewDrafts[page] = draft
    this.patch(slot, { reviewDrafts })
  }

  saveReview = async (slot: Slot, page: number, disposition: OcrDisposition) => {
    const document = this.state.documents[slot]
    const { capability, session } = document
    const detail = document.pageDetails[page]
    const current = session?.pages.find((entry) => entry.page === page)
    if (this.state.work || document.needsSync || !capability || !session || !current || session.active
      || !detail || !ocrDetailMatches(detail, current)) return false
    const draft = document.reviewDrafts[page] ?? initialReviewDraft(detail)
    const checked = disposition === 'CHECKED_AGAINST_IMAGE'
    const positive = checked || disposition === 'CONFIRMED_BLANK'
    if ((positive && (!detail.preview || !detail.recognition || !ocrDraftMatches(draft, current)))
      || (checked && !draft.text.trim())) return false
    const write: OcrReviewWrite = {
      recognition_revision: current.recognition_revision, expected_review_revision: current.review_revision,
      disposition, text: checked ? draft.text.replace(/\r\n?/g, '\n').normalize('NFC') : '',
      excluded_line_ids: checked ? draft.excludedLineIds : [],
    }
    if (checked && !validReviewText(write.text)) {
      this.patch(slot, { error: 'Văn bản có ký tự điều khiển, ký tự Unicode lỗi hoặc vượt quá 20.000 ký tự.' })
      return false
    }
    if (!checked && document.reviewDrafts[page]
      && !window.confirm('Thao tác này sẽ bỏ bản nháp của trang sau khi lưu. Bạn có muốn tiếp tục?')) return false
    const signal = this.begin(slot, 'review')
    try {
      const { review, revision } = await ocrApi.review(capability, page, write, signal)
      signal.throwIfAborted()
      if (!revision || !reviewMatchesWrite(review, write)) {
        throw new ApiError('', 502, 'INVALID_RESPONSE')
      }
      const state = {
        ...current, review_revision: review.review_revision, review_status: review.disposition,
        warning_codes: review.warning_codes, failed_attempt_warning_codes: review.failed_attempt_warning_codes,
      }
      this.acceptReview(slot, { ...session, revision, pages: session.pages.map((entry) => entry.page === page ? state : entry) },
        { ...detail, review, state })
      return true
    } catch (error) {
      if (!signal.aborted) {
        // A lost response may have committed. Re-read before another write, keeping the local draft.
        if (!(error instanceof ApiError) || ['OCR_STALE_REVISION', 'INVALID_RESPONSE'].includes(error.code)) {
          this.patch(slot, { needsSync: true })
          try {
            const latest = await this.refresh(slot, capability, signal)
            const latestPage = latest.pages.find((entry) => entry.page === page)
            if (latestPage?.review_revision && latestPage.review_revision !== write.expected_review_revision
              && latestPage.recognition_revision === write.recognition_revision && (!(error instanceof ApiError) || error.code === 'INVALID_RESPONSE')) {
              const published = await ocrApi.page(capability, page, signal)
              signal.throwIfAborted()
              if (coherentDetail(published, latestPage) && reviewMatchesWrite(published.review, write)) {
                this.acceptReview(slot, latest, published)
                return true
              }
            }
            signal.throwIfAborted()
            this.patch(slot, { needsSync: false })
          } catch (refreshError) {
            if (!signal.aborted && refreshError instanceof ApiError && SESSION_GONE.has(refreshError.code)) {
              this.report(slot, refreshError, page)
              return false
            }
          }
        }
        if (!signal.aborted) this.report(slot, error, page)
      }
      return false
    } finally {
      this.finish(signal)
    }
  }

  startHandoff = () => {
    if (!this.state.work) this.update({ paired: true, handoff: true, compareNotice: null })
  }

  setCompareRange = (slot: Slot, compareRange: string) => {
    if (!this.state.work) {
      this.patch(slot, { compareRange })
      this.update({ compareNotice: null })
    }
  }

  compare = async (): Promise<OcrComparisonResult | undefined> => {
    const { documents, work, paired } = this.state
    if (!paired || work || compareBlock(documents)) return
    const { old, new: next } = documents
    const ref = (document: OcrDocument) => ({
      session_id: document.session!.session_id, revision: document.session!.revision,
      ...(document.compareRange.trim() && { range: compareScope(document)! }),
    })
    const id = crypto.randomUUID()
    const signal = this.begin('old', 'compare')
    this.patchWork({ compareId: id })
    this.update({ compareNotice: null })
    try {
      const result = await this.backoff('old', signal,
        () => ocrApi.compare(ref(old), ref(next), old.capability!, next.capability!, id, signal))
      signal.throwIfAborted()
      return result
    } catch (error) {
      if (signal.aborted) return
      if (isOcrDisabled(error)) {
        this.report('old', error)
        return
      }
      const side = error instanceof ApiError && error.side ? ocrDocumentLabel(error.side, true) + '. ' : ''
      const pages = error instanceof OcrApiError && error.missingPages.length
        ? ' Trang ' + error.missingPages.join(', ') + '.' : ''
      this.update({ compareNotice: {
        text: error instanceof ApiError && error.code === 'OCR_OPERATION_CANCELLED' ? 'Đã hủy so sánh.'
          : side + formatOcrError(error) + pages,
        error: !(error instanceof ApiError && error.code === 'OCR_OPERATION_CANCELLED'),
      } })
      const lost = !(error instanceof ApiError)
      if (lost || (error instanceof ApiError && (SESSION_GONE.has(error.code)
        || ['OCR_STALE_REVISION', 'OCR_SESSION_BUSY', 'OCR_CONFIRMATION_REQUIRED', 'OCR_OPERATION_CANCELLED'].includes(error.code)))) {
        await this.reconcileCompare(signal, lost ? id : null)
      }
    } finally {
      if (!signal.aborted) this.finish(signal)
    }
  }

  private async reconcileCompare(signal: AbortSignal, fence: string | null) {
    this.patch('old', { needsSync: true, undecidedOperation: fence })
    this.patch('new', { needsSync: true })
    const [old, next] = await Promise.all((['old', 'new'] as const).map(async (slot) => {
      const { capability } = this.state.documents[slot]
      if (!capability) return { settled: false }
      try {
        const status = await this.settle(slot, capability, signal)
        return { settled: true, status }
      } catch (error) {
        if (!signal.aborted) this.report(slot, error)
        return { settled: false }
      }
    }))
    return { settled: old.settled && next.settled, status: old.status }
  }

  stopCompare = async () => {
    const { work } = this.state
    const dispatch = this.controller
    if (work?.kind !== 'compare' || work.stopping || !work.compareId || !dispatch) return
    this.patchWork({ stopping: true, backingOff: false })
    dispatch.abort()
    this.patch('old', { error: null })
    const cancel = new AbortController()
    this.reconciliation = cancel
    try {
      const { settled, status } = await this.reconcileCompare(cancel.signal, work.compareId)
      if (!cancel.signal.aborted) this.update({ compareNotice: {
        text: !settled ? 'Đã dừng chờ kết quả. Hãy đồng bộ các phiên trước khi so sánh lại.'
          : status === 'TERMINAL' ? 'Đã dừng chờ kết quả. Yêu cầu so sánh đã kết thúc trên máy chủ.'
          : 'Đã hủy so sánh.',
        error: !settled,
      } })
    } finally {
      if (this.reconciliation === cancel) this.reconciliation = null
      this.finish(dispatch.signal)
    }
  }

  private async backoff<T>(slot: Slot, signal: AbortSignal, request: () => Promise<T>): Promise<T> {
    signal.throwIfAborted()
    try {
      return await request()
    } catch (error) {
      if (!isOcrServerBusy(error)) throw error
      signal.throwIfAborted()
      this.patchWork({ backingOff: true })
      this.patch(slot, { error: formatOcrError(error) })
      await pause(error.retryAfterMs, signal)
      this.patchWork({ backingOff: false })
      this.patch(slot, { error: null })
      signal.throwIfAborted()
      return request()
    }
  }

  private async refresh(slot: Slot, capability: OcrCapability, signal: AbortSignal, waitForIdle = false) {
    const statusSignal = waitForIdle
      ? AbortSignal.any([signal, AbortSignal.timeout(MAX_SETTLE_MS)]) : signal
    while (!statusSignal.aborted) {
      const session = await ocrApi.session(capability, statusSignal)
      statusSignal.throwIfAborted()
      this.patch(slot, { session })
      if (!waitForIdle || !session.active) return session
      await pause(500, statusSignal)
    }
    throw new ApiError('Phiên OCR đang xử lý.', 409, 'OCR_SESSION_BUSY')
  }

  private async settle(slot: Slot, capability: OcrCapability, signal: AbortSignal) {
    const { undecidedOperation } = this.state.documents[slot]
    const cancellation = undecidedOperation
      ? await ocrApi.cancel(capability, undecidedOperation, AbortSignal.any([signal, AbortSignal.timeout(MAX_SETTLE_MS)]))
      : null
    await this.refresh(slot, capability, signal, true)
    this.patch(slot, { needsSync: false, undecidedOperation: null })
    return cancellation?.status
  }

  sync = async (slot: Slot) => {
    const { capability } = this.state.documents[slot]
    if (this.state.work || !capability) return
    const signal = this.begin(slot, 'sync')
    try {
      await this.settle(slot, capability, signal)
    } catch (error) {
      if (!signal.aborted) this.report(slot, error)
    } finally {
      this.finish(signal)
    }
  }

  pagehide = () => {
    this.controller?.abort()
    this.reconciliation?.abort()
    this.controller = null
    this.reconciliation = null
    this.update({ work: null })
    for (const slot of ['old', 'new'] as const) {
      const document = this.state.documents[slot]
      if (!document.capability) continue
      void ocrApi.delete(document.capability, true).catch(() => undefined)
      this.patch(slot, { needsSync: true, paused: true, undecidedOperation: null })
    }
  }

  pageshow = async (event: PageTransitionEvent) => {
    if (!event.persisted) return
    for (const slot of ['old', 'new'] as const) {
      const { capability, needsSync } = this.state.documents[slot]
      if (!capability || !needsSync || this.state.work) continue
      const signal = this.begin(slot, 'sync')
      try {
        await this.settle(slot, capability, signal)
      } catch (error) {
        if (!signal.aborted) this.report(slot, error)
      } finally {
        this.finish(signal)
      }
      if (signal.aborted) break
    }
  }

  stop = async () => {
    const work = this.state.work
    const controller = this.controller
    if (work?.kind !== 'run' || work.stopping || !controller) return
    this.patchWork({ stopping: true, backingOff: false })
    controller.abort()
    const { capability } = this.state.documents[work.slot]
    const cancel = new AbortController()
    this.reconciliation = cancel
    this.patch(work.slot, { paused: true, needsSync: true, undecidedOperation: work.operation?.id ?? null, error: null })
    try {
      if (capability) await this.settle(work.slot, capability, cancel.signal)
    } catch (error) {
      if (!cancel.signal.aborted) this.report(work.slot, error, work.operation?.page)
    } finally {
      if (this.reconciliation === cancel) this.reconciliation = null
      this.finish(controller.signal)
    }
  }

  private validateSelection(slot: Slot): { selection: OcrSelection; count: number } | { error: string } {
    const { documents, paired } = this.state
    const selection = resolveOcrSelection(documents[slot], ocrDocumentLabel(slot, paired))
    if ('error' in selection) return selection
    const otherSlot = slot === 'old' ? 'new' : 'old'
    const other = documents[otherSlot]
    let total = selection.count
    const rangeUnset = !other.session?.selection && other.draft.rangeMode === 'range' && !other.draft.range.trim()
    if (paired && other.session && !other.unavailable && !rangeUnset) {
      const otherSelection = resolveOcrSelection(other, ocrDocumentLabel(otherSlot, true))
      if ('error' in otherSelection) return otherSelection
      const projection = other.compareRange.trim() && other.kind === 'SCAN' && compareScope(other)
      const included = projection ? other.session.pages.filter(({ page }) => inScope(page, projection)) : []
      const confirmedProjection = projection && included.length === projection.last_page - projection.first_page + 1
        && included.every((page) => page.review_revision && page.review_status !== 'UNREVIEWED' && !other.reviewDrafts[page.page])
        && included.some((page) => page.review_status === 'CHECKED_AGAINST_IMAGE')
      total += confirmedProjection ? included.length : otherSelection.count
    }
    if (total > OCR_PAGE_LIMIT) {
      return { error: `Tổng số trang cần OCR là ${total} trang, vượt giới hạn 20 trang mỗi lần.` }
    }
    return selection
  }

  private async saveSelection(slot: Slot, capability: OcrCapability, selection: OcrSelection, signal: AbortSignal) {
    const document = this.state.documents[slot]
    if (!document.session || sameOcrSelection(document.session.selection, selection)) return
    this.patch(slot, { needsSync: true })
    try {
      const session = await this.backoff(slot, signal, () => ocrApi.selection(capability, selection, signal))
      signal.throwIfAborted()
      this.patch(slot, { session, needsSync: false })
    } catch (error) {
      // A transport loss may still have committed a selection. GET before dispatch or another write.
      if (!signal.aborted && error instanceof ApiError && error.code !== 'INVALID_RESPONSE') {
        this.patch(slot, { needsSync: false })
      }
      throw error
    }
  }

  private async runStage(slot: Slot, capability: OcrCapability, page: OcrPageState, stage: OcrPageStage, signal: AbortSignal) {
    const id = crypto.randomUUID()
    this.patchWork({ operation: { id, page: page.page, stage } })
    let failure: unknown
    let payload: OcrPreview | OcrRecognition | undefined
    try {
      payload = await this.backoff(slot, signal, () => ocrApi.stage(capability, page.page, stage, id, signal))
    } catch (error) {
      failure = error
    }
    signal.throwIfAborted()
    if (failure instanceof ApiError && (isOcrDisabled(failure) || isOcrServerBusy(failure) || SESSION_GONE.has(failure.code))) {
      throw failure
    }

    this.patch(slot, { needsSync: true, undecidedOperation: id })
    const session = await this.refresh(slot, capability, signal, true)
    const current = session.pages.find((entry) => entry.page === page.page)
    if (!current) throw new ApiError('Trang OCR không còn trong phạm vi.', 409, 'OCR_SELECTION_LOCKED')
    const admitted = attemptCount(current, stage) > attemptCount(page, stage)
    const outcome = stageAttempt(current, stage)
    const uncertain = failure && (!(failure instanceof ApiError) || failure.code === 'INVALID_RESPONSE')
    if (uncertain && !admitted && !(stage === 'PREVIEW' && current.preview_ready)) {
      // Fence a request whose delivery is unknown before allowing any fresh ID.
      await this.settle(slot, capability, signal)
      throw failure
    }
    this.patch(slot, { needsSync: false, undecidedOperation: null })
    if (!failure || (uncertain && (outcome.status === 'COMPLETE' || outcome.status === 'PARTIAL'))) {
      // Retain the delivered artifacts only after the session confirms what committed.
      const { pageDetails } = this.state.documents[slot]
      const cached = pageDetails[page.page]
      const detail: OcrPageDetail = {
        state: current,
        preview: payload && 'displayed_pt_to_px' in payload ? payload
          : cached?.state.preview_attempts === current.preview_attempts ? cached.preview : null,
        recognition: payload && 'recognition_revision' in payload ? payload : cached?.recognition ?? null,
        review: cached?.review?.review_revision === current.review_revision ? cached?.review ?? null : null,
      }
      if (coherentDetail(detail, current)) this.patch(slot, { pageDetails: { ...pageDetails, [page.page]: detail } })
      this.patchWork({ operation: null })
      return { current, failed: false }
    }
    if (admitted && INDEPENDENT_FAILURES.has(outcome.error_code ?? (failure instanceof ApiError ? failure.code : ''))) {
      const { pageDetails } = this.state.documents[slot]
      const cached = pageDetails[page.page]
      // Keep the retained transcript exportable when only the recognition attempt changed.
      if (cached && ocrDetailMatches(cached, { ...current, recognition_attempts: page.recognition_attempts })) {
        const detail = { ...cached, state: current }
        if (coherentDetail(detail, current)) this.patch(slot, { pageDetails: { ...pageDetails, [page.page]: detail } })
      }
      this.patchWork({ operation: null })
      return { current, failed: true }
    }
    throw failure
  }

  run = async (slot: Slot, mode: RunMode, retryPage?: number) => {
    const document = this.state.documents[slot]
    const { capability } = document
    if (this.state.work || !capability || document.needsSync || document.unavailable) return
    const settings = this.validateSelection(slot)
    if ('error' in settings) {
      this.patch(slot, { error: settings.error })
      return
    }
    const scan = document.kind === 'SCAN'
    const signal = this.begin(slot, scan ? 'run' : 'select')
    try {
      await this.saveSelection(slot, capability, settings.selection, signal)
      if (!scan) return
      const pages = this.state.documents[slot].session!.pages.filter((page) => mode === 'retry'
        ? (retryPage === undefined || page.page === retryPage) && isOcrPageRetryable(page)
        : isOcrPagePending(page))
      this.patch(slot, { paused: false })
      const startedAt = performance.now()
      let finished = 0
      let failures = 0
      for (const page of pages) {
        signal.throwIfAborted()
        const preview = page.preview_ready ? { current: page, failed: false }
          : await this.runStage(slot, capability, page, 'PREVIEW', signal)
        const failed = preview.failed || (await this.runStage(slot, capability, preview.current, 'RECOGNIZE', signal)).failed
        failures = failed ? failures + 1 : 0
        finished++
        const elapsedMs = performance.now() - startedAt
        this.patchWork({ timing: {
          elapsedMs, remainingMs: finished >= 2 ? elapsedMs / finished * (pages.length - finished) : null,
        } })
        if (failures >= 3) {
          this.patch(slot, { paused: true })
          break
        }
      }
    } catch (error) {
      if (!signal.aborted) {
        if (scan) this.patch(slot, { paused: true })
        this.report(slot, error)
      }
    } finally {
      if (!signal.aborted) this.finish(signal)
    }
  }
}

export type OcrWorkspaceController = Pick<OcrWorkspace,
  'setPaired' | 'setKind' | 'setDraft' | 'upload' | 'close' | 'run' | 'stop' | 'sync'
  | 'openReview' | 'closeReview' | 'loadReview' | 'reviewImageError' | 'setReviewDraft' | 'saveReview'
  | 'startHandoff' | 'setCompareRange' | 'compare' | 'stopCompare'>

export function useOcrWorkspace() {
  const [controller] = useState(() => new OcrWorkspace())
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  useEffect(() => {
    controller.imageStaging.old.activate()
    controller.imageStaging.new.activate()
    const probe = new AbortController()
    void controller.probe(probe.signal)
    window.addEventListener('pagehide', controller.pagehide)
    window.addEventListener('pageshow', controller.pageshow)
    return () => {
      probe.abort()
      window.removeEventListener('pagehide', controller.pagehide)
      window.removeEventListener('pageshow', controller.pageshow)
      controller.pagehide()
      controller.imageStaging.old.dispose()
      controller.imageStaging.new.dispose()
    }
  }, [controller])
  const shouldWarn = ['run', 'upload', 'select', 'review', 'compare'].some((kind) => kind === state.work?.kind)
    || Object.values(state.documents).some((document) => Object.keys(document.reviewDrafts).length > 0)
  useEffect(() => {
    if (!shouldWarn) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [shouldWarn])
  return { state, controller, imageStaging: controller.imageStaging }
}

export type OcrWorkspaceView = ReturnType<typeof useOcrWorkspace>
export type { ActiveWork, OcrDocument, Slot as OcrSlot }
