import { reasonLabel } from '../semanticStage'
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { OCR_LABEL, OCR_RELIABILITY_WARNING } from '../ocr'
import { buildOcrExport, downloadOcrExport, OCR_REVIEW_LABELS } from '../ocrExport'
import {
  initialReviewDraft, isOcrPageRetryable, ocrDetailMatches, ocrDraftMatches, ocrDocumentLabel,
  recognitionLines, reviewBaseline, reviewLines, type OcrDocument,
  type OcrReviewDraft, type OcrSlot, type OcrWorkspaceController,
} from '../ocrWorkspace'
import type { OcrDisposition, OcrPageDetail, OcrPageState } from '../types'
import { HelpButton } from './HelpButton'
import { OcrLineEditor } from './OcrLineEditor'
import { OcrPageCanvas } from './OcrPageCanvas'
import { OcrProvenancePill } from './OcrProvenancePill'
import { Alert, Button } from './ui'
import './OcrReviewWorkspace.css'

export function OcrReviewWorkspace({ slot, page, document, controller, busy, paired, onClose }: {
  slot: OcrSlot
  page: number
  document: OcrDocument
  controller: OcrWorkspaceController
  busy: boolean
  paired: boolean
  onClose: () => void
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  const id = useId()
  const [reload, setReload] = useState(0)
  const [feedback, setFeedback] = useState('')
  const pageState = document.session?.pages.find((entry) => entry.page === page)
  const cached = document.pageDetails[page]
  const current = Boolean(cached && pageState && ocrDetailMatches(cached, pageState))

  useEffect(() => { heading.current?.focus() }, [slot])

  useEffect(() => {
    if (current || busy || !pageState || document.unavailable || document.needsSync) return
    const request = new AbortController()
    void controller.loadReview(slot, page, request.signal)
    return () => request.abort()
  }, [busy, controller, current, document.needsSync, document.unavailable, page, pageState, reload, slot])

  const selection = document.session?.selection
  const pages = document.session?.pages ?? []

  async function copy() {
    try {
      await navigator.clipboard.writeText(buildOcrExport(document))
      setFeedback('Đã sao chép văn bản và cảnh báo OCR.')
    } catch {
      setFeedback('Không thể sao chép. Bạn có thể tải tệp văn bản.')
    }
  }

  return <section className="ocr-review-workspace" aria-labelledby={id}>
    <header className="ocr-review-toolbar">
      <h3 ref={heading} id={id} tabIndex={-1}>Hiệu đính OCR · {ocrDocumentLabel(slot, paired)}</h3>
      <HelpButton ocrReview />
      <Button type="button" variant="secondary" onClick={onClose}>Đóng hiệu đính</Button>
    </header>
    <p><strong>{OCR_LABEL}.</strong> {OCR_RELIABILITY_WARNING}</p>
    {document.error && <Alert tone="danger">{document.error}</Alert>}
    {document.unavailable && <Alert tone="warning">Phiên tệp tạm trên máy chủ không còn khả dụng. Bạn có thể tải văn bản đã mở hoặc chọn lại tệp để bắt đầu phiên mới.</Alert>}
    <div className="ocr-review-toolbar">
      <label>Trang đang xem <select value={pageState ? page : ''} disabled={busy}
        onChange={(event) => controller.openReview(slot, Number(event.target.value))}>
        {!pageState && <option value="">Chọn trang</option>}
        {pages.map((entry) => <option key={entry.page} value={entry.page}>Trang {entry.page} · {OCR_REVIEW_LABELS[entry.review_status]}</option>)}
      </select></label>
      {pageState && <span>({pages.indexOf(pageState) + 1}/{pages.length} trang đã chọn)</span>}
      <Button type="button" variant="secondary" disabled={!selection} onClick={() => void copy()}>Sao chép văn bản</Button>
      <Button type="button" variant="secondary" disabled={!selection} onClick={() =>
        downloadOcrExport(buildOcrExport(document), document.session!.filename)}>Tải văn bản (.txt)</Button>
      {!paired && <Button type="button" variant="secondary" disabled={busy || document.unavailable || document.needsSync
        || !pages.some((entry) => entry.review_status === 'CHECKED_AGAINST_IMAGE')}
        onClick={controller.startHandoff}>Đưa sang so sánh với tài liệu khác →</Button>}
    </div>
    <p role="status" className="ocr-edit-message">{feedback}</p>
    {!pageState && <p>Trang này nằm ngoài phạm vi hiện tại. Hãy chọn một trang trong danh sách.</p>}
    {pageState && !current && !document.unavailable && (document.error || document.needsSync
      ? <Button type="button" variant="secondary" disabled={busy || document.unavailable}
        onClick={() => document.needsSync ? void controller.sync(slot) : setReload(reload + 1)}>Cập nhật dữ liệu trang</Button>
      : <p role="status">Đang tải dữ liệu trang…</p>)}
    {cached && pageState && <OcrReviewPage key={`${slot}:${document.session?.session_id}:${page}`} {...{
      slot, page, document, controller, busy, pageState, current, detail: cached,
    }} />}
  </section>
}

function OcrReviewPage({ slot, page, document, controller, busy, pageState, current, detail }: {
  slot: OcrSlot
  page: number
  document: OcrDocument
  controller: OcrWorkspaceController
  busy: boolean
  pageState: OcrPageState
  current: boolean
  detail: OcrPageDetail
}) {
  const [active, setActive] = useState<number | null>(null)
  const [imageReady, setImageReady] = useState(false)
  const [feedback, setFeedback] = useState('')
  const editorRefs = useRef(new Map<number, HTMLTextAreaElement>())
  const focusEditor = useRef<number | null>(null)
  const [undo, setUndo] = useState<OcrReviewDraft | undefined>()
  const draft = document.reviewDrafts[page]
  const editing = draft ?? initialReviewDraft(detail)
  const lines = useMemo(() => reviewLines(detail, draft), [detail, draft])
  const original = useMemo(() => recognitionLines(detail.recognition), [detail.recognition])
  const stale = Boolean(draft && !ocrDraftMatches(draft, pageState))
  const excluded = pageState.review_status === 'EXCLUDED'
  const disabled = busy || excluded || stale || (!current || !detail.recognition) && !document.unavailable
  const canSave = !busy && current && document.capability && !document.needsSync && !document.session?.active
  const canConfirm = canSave && !excluded && !stale && imageReady && Boolean(detail.recognition)
  const retryable = isOcrPageRetryable(pageState)
  const canReset = !excluded && pageState.review_status !== 'UNREVIEWED'
    && isOcrPageRetryable({ ...pageState, review_status: 'UNREVIEWED' })
  const projected = !current || excluded || stale ? [] : lines.map((line, index) => ({ index, box: line.sourceLine?.box ?? null }))
  const warningCodes = [...new Set([
    ...pageState.warning_codes, ...pageState.last_preview_attempt.warning_codes, ...pageState.last_recognition_attempt.warning_codes,
    ...(detail.recognition?.warnings.map(({ code }) => code) ?? []), ...(detail.review?.warning_codes ?? []),
  ])]
  const failedWarnings = [...new Set([...pageState.failed_attempt_warning_codes, ...(detail.review?.failed_attempt_warning_codes ?? [])])]
  const onImageError = useCallback((error: unknown) => controller.reviewImageError(slot, error), [controller, slot])

  useLayoutEffect(() => {
    if (focusEditor.current !== null) {
      editorRefs.current.get(focusEditor.current)?.focus()
      focusEditor.current = null
    }
  })

  function change(text: string, excludedLineIds = editing.excludedLineIds, structural = true) {
    setFeedback('')
    setUndo(structural ? editing : undefined)
    controller.setReviewDraft(slot, page, { ...editing, text, excludedLineIds })
  }

  function replace(start: number, remove: number, insert: string[]) {
    const text = editing.text.split('\n')
    text.splice(start, remove, ...insert)
    change(text.join('\n'), editing.excludedLineIds, remove !== 1 || insert.length !== 1)
  }

  function exclude(index: number, lineId: string) {
    const text = editing.text.split('\n')
    text.splice(index, 1)
    const excludedIds = new Set([...editing.excludedLineIds, lineId])
    change(text.join('\n'), original.filter((line) => excludedIds.has(line.line_id)).map((line) => line.line_id))
  }

  function restore(line: typeof original[number]) {
    if (!editing.text) {
      change(line.text, editing.excludedLineIds.filter((id) => id !== line.line_id))
      return
    }
    const text = editing.text.split('\n')
    const next = lines.findIndex(({ sourceLine }) => sourceLine && sourceLine.span[0] > line.span[0])
    text.splice(next < 0 ? text.length : next, 0, line.text)
    change(text.join('\n'), editing.excludedLineIds.filter((id) => id !== line.line_id))
  }

  async function save(disposition: OcrDisposition) {
    setFeedback('')
    if (await controller.saveReview(slot, page, disposition)) {
      setUndo(undefined)
      setFeedback(disposition === 'CHECKED_AGAINST_IMAGE' ? 'Đã lưu bản đối chiếu.' : OCR_REVIEW_LABELS[disposition] + '.')
    }
  }

  return <>
    <p><strong>{OCR_REVIEW_LABELS[pageState.review_status]}.</strong>{draft && ' Bản nháp chưa lưu.'}
      {detail.recognition?.source && <> <OcrProvenancePill source={detail.recognition.source} /></>}
      {detail.recognition?.effective_language && <> · Ngôn ngữ OCR thực tế: {detail.recognition.effective_language}</>}
    </p>
    {detail.recognition?.status === 'PARTIAL' && <Alert tone="warning">Nhận dạng OCR chưa hoàn tất. Hãy kiểm tra các phần còn thiếu trên ảnh gốc.</Alert>}
    {(detail.recognition?.status === 'FAILED' || detail.recognition?.status === 'CANCELLED') && <Alert tone="warning">
      Chưa có văn bản nhận dạng. Bạn có thể nhập văn bản thủ công dựa trên ảnh gốc.
    </Alert>}
    {detail.recognition?.blank_suggested && !excluded && <p>OCR gợi ý trang trống. Hãy kiểm tra ảnh trước khi xác nhận.</p>}
    {(warningCodes.length > 0 || failedWarnings.length > 0) && <div className="ocr-review-warnings">
      {warningCodes.length > 0 && <p>Cảnh báo trang: {warningCodes.map(reasonLabel).join(', ')}</p>}
      {failedWarnings.length > 0 && <p>Cảnh báo từ lần thử lỗi: {failedWarnings.map(reasonLabel).join(', ')}</p>}
      {Boolean(detail.recognition?.warnings.length) && <details><summary>Chi tiết cảnh báo nhận dạng</summary>
        <ul>{detail.recognition?.warnings.map((warning, index) => <li key={index}>{warning.detail}</li>)}</ul>
      </details>}
    </div>}
    {!!detail.recognition?.tables.length && <p>Vùng bảng: {detail.recognition.tables.length}. Kiểm tra các hàng và dấu phân cách trên ảnh gốc.</p>}
    {stale && <div>
      <Alert tone="warning">Bản nháp dựa trên phiên bản cũ. Kiểm tra văn bản và ảnh gốc trước khi lưu lại.</Alert>
      <div className="ocr-review-toolbar">
        <Button type="button" variant="secondary" disabled={busy || !current || excluded} onClick={() => {
          const base = initialReviewDraft(detail)
          setUndo(undefined)
          controller.setReviewDraft(slot, page, {
            ...base, text: editing.text,
            excludedLineIds: editing.recognitionRevision === base.recognitionRevision ? editing.excludedLineIds : [],
          })
          setFeedback('Đã giữ văn bản nháp trên phiên bản hiện tại. Hãy đối chiếu ảnh gốc trước khi lưu.')
        }}>Giữ văn bản nháp trên phiên bản hiện tại</Button>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => {
          if (window.confirm('Bỏ bản nháp và mở dữ liệu hiện tại?')) controller.setReviewDraft(slot, page, null)
        }}>Bỏ bản nháp</Button>
      </div>
    </div>}
    <div className="ocr-review-split">
      <OcrPageCanvas key={`${Boolean(document.capability && current)}:${detail.preview ? detail.state.preview_attempts : 'no-preview'}`}
        page={page} preview={detail.preview} capability={current ? document.capability : null}
        lines={projected} active={active} onImageReady={setImageReady} onError={onImageError}
        onSelect={(index) => {
          const editor = editorRefs.current.get(index)
          if (editor) editor.focus()
          else focusEditor.current = index
          setActive(index)
        }} />
      {(!excluded || draft) && <OcrLineEditor {...{
        lines, recognition: detail.recognition, disabled, active, setActive, editorRefs, replace, exclude, restore,
        excluded: original.filter((line) => editing.excludedLineIds.includes(line.line_id)),
        undoEdit: undo && (() => { controller.setReviewDraft(slot, page, undo); setUndo(undefined) }),
      }} />}
    </div>
    <div className="ocr-review-toolbar">
      {!excluded && <>
        <Button type="button" disabled={!canConfirm || !editing.text.trim()}
          onClick={() => void save('CHECKED_AGAINST_IMAGE')}>Xác nhận đã đối chiếu ảnh gốc</Button>
        <Button type="button" variant="secondary" disabled={!canConfirm}
          onClick={() => {
            if (!editing.text.trim() || draft || window.confirm('Xác nhận trang trống sẽ thay thế văn bản đã lưu. Bạn có muốn tiếp tục?')) {
              void save('CONFIRMED_BLANK')
            }
          }}>Xác nhận trang trống</Button>
        <Button type="button" variant="secondary" disabled={disabled} onClick={() => {
          if (!draft || window.confirm('Khôi phục văn bản gốc cho bản nháp?')) change(reviewBaseline(detail, editing.excludedLineIds))
        }}>Hoàn tác về OCR gốc</Button>
      </>}
      <Button type="button" variant="secondary" disabled={!canSave}
        onClick={() => void save(excluded ? 'UNREVIEWED' : 'EXCLUDED')}>
        {excluded ? 'Khôi phục' : 'Loại trừ'} trang {page}
      </Button>
      {canReset && <Button type="button" variant="secondary" disabled={!canSave} onClick={() => void save('UNREVIEWED')}>Trả về chưa đối chiếu để chạy lại OCR</Button>}
      {retryable && <Button type="button" variant="secondary" disabled={!canSave}
        onClick={() => void controller.run(slot, 'retry', page)}>Chạy lại OCR trang {page}</Button>}
    </div>
    <p role="status" className="ocr-edit-message">{feedback}</p>
  </>
}
