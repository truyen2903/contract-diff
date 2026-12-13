import { useEffect, useState, useSyncExternalStore } from 'react'
import { ApiError, formatOcrError, isOcrDisabled, isOcrServerBusy, ocrApi, type OcrCapability } from './api'
import type { OcrDocumentKind, OcrLanguage, OcrPageStage, OcrPageState, OcrSelection, OcrSession } from './types'

export const OCR_PAGE_LIMIT = 20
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
type WorkKind = 'upload' | 'close' | 'select' | 'run' | 'sync'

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
}

interface ActiveWork {
  slot: Slot
  kind: WorkKind
  operation: { id: string; page: number; stage: OcrPageStage } | null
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
}

function emptyDocument(kind: OcrDocumentKind = 'SCAN'): OcrDocument {
  return {
    kind, file: null, capability: null, session: null, error: null, paused: false, unavailable: false,
    needsSync: false, undecidedOperation: null,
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

export function ocrPageUsable(page: OcrPageState) {
  return page.recognition_status === 'COMPLETE' || page.recognition_status === 'PARTIAL'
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
  const match = draft.rangeMode === 'range' && /^(\d+)\s*-\s*(\d+)$/.exec(draft.range.trim())
  const first_page = match ? Number(match[1]) : 1
  const last_page = match ? Number(match[2]) : max
  if ((draft.rangeMode === 'range' && !match) || first_page < 1 || last_page < first_page) {
    return { error: `Khoảng trang không hợp lệ ở ${label}. Nhập theo dạng 1-5.` }
  }
  if (last_page > max) return { error: `${label} chỉ có ${max} trang; không thể chọn trang ${last_page}.` }
  const range = { first_page, last_page }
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
  private state: WorkspaceState = {
    enabled: false, paired: false, documents: { old: emptyDocument(), new: emptyDocument() }, work: null,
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
    if (!this.state.work && (paired || this.state.documents.old.kind === 'SCAN')) this.update({ paired })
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

  upload = async (slot: Slot, file: File) => {
    if (this.state.work || !this.state.enabled) return
    const { kind } = this.state.documents[slot]
    const label = ocrDocumentLabel(slot, this.state.paired)
    if (!/\.pdf$/iu.test(file.name) || file.size > MAX_FILE_BYTES) {
      this.patch(slot, { error: /\.pdf$/iu.test(file.name)
        ? `${label} vượt quá giới hạn 15 MiB.`
        : `${label}: Chế độ này chỉ hỗ trợ tệp .pdf.` })
      return
    }
    const document = this.state.documents[slot]
    if (document.session?.pages.some((page) => page.review_revision !== null)
      && !window.confirm('Thay tệp sẽ xóa phiên đã hiệu đính. Bạn có muốn tiếp tục?')) return
    const signal = this.begin(slot, 'upload')
    try {
      if (document.capability) await ocrApi.delete(document.capability)
      signal.throwIfAborted()
      this.patch(slot, { ...emptyDocument(kind), file })
      const { session, session_token } = await this.backoff(slot, signal, () => ocrApi.create(file, kind, signal))
      const capability = { sessionId: session.session_id, token: session_token }
      if (signal.aborted) {
        void ocrApi.delete(capability, true).catch(() => undefined)
        return
      }
      this.patch(slot, {
        capability, session,
        draft: { ...this.state.documents[slot].draft, rangeMode: kind === 'SCAN' && session.page_count > OCR_PAGE_LIMIT ? 'range' : 'all' },
      })
    } catch (error) {
      if (!signal.aborted) this.report(slot, error)
    } finally {
      this.finish(signal)
    }
  }

  close = async (slot: Slot) => {
    if (this.state.work) return
    const document = this.state.documents[slot]
    if (document.session?.pages.some((page) => page.review_revision !== null)
      && !window.confirm('Phiên đã hiệu đính sẽ bị xóa. Bạn có muốn tiếp tục?')) return
    const signal = this.begin(slot, 'close')
    try {
      if (document.capability) await ocrApi.delete(document.capability)
      signal.throwIfAborted()
      this.patch(slot, emptyDocument(document.kind))
    } catch (error) {
      if (!signal.aborted) this.report(slot, error)
    } finally {
      this.finish(signal)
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
    if (undecidedOperation) {
      await ocrApi.cancel(capability, undecidedOperation, AbortSignal.any([signal, AbortSignal.timeout(MAX_SETTLE_MS)]))
    }
    const session = await this.refresh(slot, capability, signal, true)
    this.patch(slot, { needsSync: false, undecidedOperation: null })
    return session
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
    if (paired && other.session && !other.unavailable) {
      const otherSelection = resolveOcrSelection(other, ocrDocumentLabel(otherSlot, true))
      if ('error' in otherSelection) return otherSelection
      total += otherSelection.count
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
    try {
      await this.backoff(slot, signal, () => ocrApi.stage(capability, page.page, stage, id, signal))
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
    this.patchWork({ operation: null })
    if (!failure || (uncertain && (outcome.status === 'COMPLETE' || outcome.status === 'PARTIAL'))) {
      return { current, failed: false }
    }
    if (admitted && INDEPENDENT_FAILURES.has(outcome.error_code ?? (failure instanceof ApiError ? failure.code : ''))) {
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
  'setPaired' | 'setKind' | 'setDraft' | 'upload' | 'close' | 'run' | 'stop' | 'sync'>

export function useOcrWorkspace() {
  const [controller] = useState(() => new OcrWorkspace())
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  useEffect(() => {
    const probe = new AbortController()
    void controller.probe(probe.signal)
    window.addEventListener('pagehide', controller.pagehide)
    window.addEventListener('pageshow', controller.pageshow)
    return () => {
      probe.abort()
      window.removeEventListener('pagehide', controller.pagehide)
      window.removeEventListener('pageshow', controller.pageshow)
      controller.pagehide()
    }
  }, [controller])
  const hasActiveWork = state.work?.kind === 'run' || state.work?.kind === 'upload' || state.work?.kind === 'select'
  useEffect(() => {
    if (!hasActiveWork) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [hasActiveWork])
  return { state, controller }
}

export type OcrWorkspaceView = ReturnType<typeof useOcrWorkspace>
export type { ActiveWork, OcrDocument, Slot as OcrSlot }
