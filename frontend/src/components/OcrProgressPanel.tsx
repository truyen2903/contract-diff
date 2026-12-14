import type { RefObject } from 'react'
import { ApiError, formatOcrError } from '../api'
import { isOcrPagePending, isOcrPageRetryable, ocrPageUsable, type ActiveWork, type OcrDocument } from '../ocrWorkspace'
import type { OcrAttemptStatus } from '../types'
import { Button } from './ui'

function duration(ms: number) {
  const seconds = Math.ceil(ms / 1000)
  return seconds < 60 ? `${seconds} giây` : `${Math.floor(seconds / 60)} phút ${seconds % 60} giây`
}

const STATUS: Record<OcrAttemptStatus, string> = {
  PENDING: 'Chờ',
  RUNNING: 'Đang chạy',
  COMPLETE: 'Hoàn tất',
  PARTIAL: 'Chưa hoàn tất',
  FAILED: 'Lỗi',
  CANCELLED: 'Đã hủy',
}

export function OcrProgressPanel({ document, label, work, busy, headingRef, onStop, onRun }: {
  document: OcrDocument
  label: string
  work: ActiveWork | null
  busy: boolean
  headingRef: RefObject<HTMLHeadingElement | null>
  onStop: () => void
  onRun: (page?: number | null) => void
}) {
  const pages = document.session?.pages ?? []
  const done = pages.filter(ocrPageUsable).length
  const partial = pages.filter((page) => page.recognition_status === 'PARTIAL').length
  const failed = pages.filter((page) => !ocrPageUsable(page)
    && (page.last_recognition_attempt.status === 'FAILED' || page.last_preview_attempt.status === 'FAILED'))
  const cancelled = pages.filter((page) => !ocrPageUsable(page)
    && (page.last_recognition_attempt.status === 'CANCELLED' || page.last_preview_attempt.status === 'CANCELLED')).length
  const running = work?.kind === 'run'
  const canRun = !busy && !document.unavailable && !document.needsSync
  const hasPending = pages.some(isOcrPagePending)
  const hasRetryable = pages.some(isOcrPageRetryable)

  return (
    <div className="grid gap-3">
      <h4 ref={headingRef} tabIndex={-1}>Tiến độ OCR</h4>
      <div role="status" aria-atomic="true">
        {running ? (
          <p>{work.stopping ? 'Đang dừng nhận dạng OCR…' : pages.length
            ? `Đang nhận dạng văn bản OCR (${done}/${pages.length} trang)`
            : 'Đang chuẩn bị phạm vi nhận dạng OCR…'}</p>
        ) : document.paused && pages.length
          ? <p>Đã dừng nhận dạng OCR. Đã lưu {done}/{pages.length} trang hoàn tất.</p>
          : <p>Đã nhận dạng văn bản OCR ({done}/{pages.length} trang)</p>}
        {running && work.operation && !work.stopping &&
          <p>Đang xử lý {label} — Trang {work.operation.page}…</p>}
      </div>
      {running && work.timing && work.timing.remainingMs !== null && work.timing.remainingMs > 0 && work.timing.elapsedMs >= 1000 && !work.stopping &&
        <p>Đã chạy {duration(work.timing.elapsedMs)} · Còn lại ước tính ~{duration(work.timing.remainingMs)}</p>}
      {pages.length > 0 && <progress className="w-full" value={done} max={pages.length} aria-label={`Tiến độ OCR — ${label}`} />}
      {failed.length > 0 && <p>Không nhận dạng được {failed.length} trang ({failed.map(({ page }) => page).join(', ')}).</p>}
      {partial > 0 && <p>{partial} trang có kết quả chưa hoàn tất.</p>}
      {cancelled > 0 && <p>{cancelled} trang đã hủy.</p>}
      {running && <Button type="button" variant="secondary" className="justify-self-start" disabled={work.stopping} onClick={onStop}>
        Hủy nhận dạng
      </Button>}
      {!running && <div className="ocr-actions flex flex-wrap items-center gap-2">
        {hasPending && <Button type="button" disabled={!canRun} onClick={() => onRun(null)}>Tiếp tục các trang còn lại</Button>}
        {hasRetryable && <Button type="button" disabled={!canRun} variant="secondary"
          onClick={() => onRun()}>Thử lại trang lỗi</Button>}
      </div>}
      {pages.length > 0 && (
        <ul className="ocr-page-list m-0 grid list-none gap-2 p-0" aria-label={`Trạng thái từng trang — ${label}`}>
          {pages.map((page) => {
            const previewStage = !page.preview_ready
            const attempt = previewStage ? page.last_preview_attempt : page.last_recognition_attempt
            const status = work?.operation?.page === page.page && !work.stopping && !work.backingOff
              ? 'RUNNING' : attempt.status
            const reason = attempt.error_code && status === 'FAILED'
              ? formatOcrError(new ApiError('', 0, attempt.error_code), { page: page.page }) : null
            return (
              <li key={page.page} className="flex flex-wrap items-center gap-2 p-2">
                <strong>Trang {page.page}</strong>
                <span>Lần gần nhất{previewStage ? ' (tạo ảnh)' : ''} · {STATUS[status]}</span>
                {page.recognition_status && ocrPageUsable(page) &&
                  <span>Kết quả đã lưu · {STATUS[page.recognition_status]}</span>}
                {reason && <span>{reason}</span>}
                {isOcrPageRetryable(page) && <Button type="button" variant="secondary" className="ms-auto" disabled={!canRun}
                  onClick={() => onRun(page.page)}>Thử lại trang {page.page}</Button>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
