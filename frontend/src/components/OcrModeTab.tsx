import { useCallback, useEffect, useRef, useState, type SetStateAction } from 'react'
import type { ImageEncoder } from '../imagePdf'
import { OCR_LABEL, OCR_RELIABILITY_WARNING } from '../ocr'
import { compareBlock, compareScope, ocrDocumentLabel, type OcrSlot, type OcrWorkspaceView } from '../ocrWorkspace'
import type { OcrComparisonResult } from '../types'
import { OcrDocumentCard } from './OcrDocumentCard'
import type { StagedImageItem } from './OcrImageOrderList'
import { OcrReviewWorkspace } from './OcrReviewWorkspace'
import { Alert, Button } from './ui'

export function OcrModeTab({ state, controller, onComplete, encodeImage }: OcrWorkspaceView & {
  onComplete: (result: OcrComparisonResult) => void
  encodeImage?: ImageEncoder
}) {
  const { documents, paired, work, review } = state
  const [stagedBySlot, setStagedBySlot] = useState<Record<OcrSlot, StagedImageItem[]>>({ old: [], new: [] })
  const panel = useRef<HTMLElement>(null)
  const entryPoints = useRef<Partial<Record<OcrSlot, HTMLButtonElement>>>({})
  const handoffHeading = useRef<HTMLHeadingElement>(null)
  const reason = paired ? compareBlock(documents) : null

  const setOldStaged = useCallback((update: SetStateAction<StagedImageItem[]>) => {
    setStagedBySlot((previous) => ({
      ...previous,
      old: typeof update === 'function' ? update(previous.old) : update,
    }))
  }, [])

  const setNewStaged = useCallback((update: SetStateAction<StagedImageItem[]>) => {
    setStagedBySlot((previous) => ({
      ...previous,
      new: typeof update === 'function' ? update(previous.new) : update,
    }))
  }, [])
  useEffect(() => {
    if (state.handoff && paired) handoffHeading.current?.focus()
    else if (document.activeElement === document.body) panel.current?.focus()
  }, [state.handoff, paired])
  return (
    <section ref={panel} id="ocr-panel" role="tabpanel" aria-labelledby="ocr-tab" tabIndex={0} className="ocr-panel grid gap-4">
      <header className="grid gap-3">
        <h2>PDF Scan / OCR</h2>
        <p><strong>{OCR_LABEL}.</strong> {OCR_RELIABILITY_WARNING}</p>
      </header>
      <fieldset className="flex min-w-0 flex-wrap items-start gap-3 p-3" disabled={Boolean(work)}>
        <legend>Không gian OCR</legend>
        <label className="ocr-choice flex items-center gap-2"><input type="radio" name="ocr-workflow" checked={!paired}
          disabled={documents.old.kind === 'DIGITAL'} onChange={() => controller.setPaired(false)} />
          OCR 1 tài liệu độc lập
        </label>
        <label className="ocr-choice flex items-center gap-2"><input type="radio" name="ocr-workflow" checked={paired} onChange={() => controller.setPaired(true)} />
          So sánh 2 tài liệu (Scan / Hỗn hợp)
        </label>
      </fieldset>
      <div className={paired ? 'file-input-grid' : 'grid'}>
        {(paired ? ['old', 'new'] as const : ['old'] as const).map((slot) => (
          <div className="ocr-intake-entry" key={slot}>
            <OcrDocumentCard slot={slot} paired={paired}
              label={ocrDocumentLabel(slot, paired)} document={documents[slot]} work={work} controller={controller}
              reviewOpen={review?.slot === slot} encodeImage={encodeImage}
              stagedImages={stagedBySlot[slot]}
              onStagedImagesChange={slot === 'old' ? setOldStaged : setNewStaged} />
            {documents[slot].kind === 'SCAN' && Boolean(documents[slot].session?.pages.length) &&
              <button type="button" className="button button-secondary" disabled={Boolean(work)}
                ref={(element) => { if (element) entryPoints.current[slot] = element; else delete entryPoints.current[slot] }}
                onClick={() => controller.openReview(slot)}>
                Xem và hiệu đính{paired ? ` — ${ocrDocumentLabel(slot, true)}` : ''}
              </button>}
          </div>
        ))}
      </div>
      {review && <OcrReviewWorkspace key={review.slot} {...review} document={documents[review.slot]}
        busy={Boolean(work)} paired={paired} controller={controller} onClose={() => {
          controller.closeReview()
          entryPoints.current[review.slot]?.focus()
        }} />}
      {paired && <section className="ocr-review-workspace" aria-label="Phạm vi gửi sang AEDD">
        <h3 ref={handoffHeading} tabIndex={-1}>Phạm vi gửi sang AEDD</h3>
        <p>Hãy chọn các trang tương ứng của hai phiên bản.</p>
        {(['old', 'new'] as const).map((slot) => {
          const document = documents[slot]
          const range = compareScope(document)
          const selection = document.session?.selection ?? (document.kind === 'DIGITAL' && document.session
            ? { first_page: 1, last_page: document.session.page_count } : null)
          const label = ocrDocumentLabel(slot, true)
          return <div key={slot} className="ocr-review-toolbar">
            <strong>{label}</strong>
            <span>{selection ? `Đã chọn trang ${selection.first_page}–${selection.last_page}` : 'Chưa lưu phạm vi'}</span>
            <label>Khoảng gửi đi — {label} <input type="text" value={document.compareRange} maxLength={20}
              placeholder="Ví dụ: 1-5" disabled={Boolean(work) || !selection}
              onChange={(event) => controller.setCompareRange(slot, event.target.value)} /></label>
            {range && <span>So sánh trang {range.first_page}–{range.last_page}</span>}
          </div>
        })}
        {reason && <p>{reason}</p>}
        <Button type="button" disabled={Boolean(reason || work)} onClick={async () => {
          const result = await controller.compare()
          if (result) onComplete(result)
        }}>So sánh hai phiên bản →</Button>
        {work?.kind === 'compare' && <>
          <p role="status">{work.stopping ? 'Đang hủy và cập nhật trạng thái hai phiên…' : work.backingOff
            ? 'Máy chủ đang bận. Đang chờ để gửi lại yêu cầu so sánh…'
            : 'Đang gửi dữ liệu đã hiệu đính để AEDD phân tích cấu trúc và đối chiếu…'}</p>
          <Button type="button" variant="secondary" disabled={work.stopping}
            onClick={() => void controller.stopCompare()}>Hủy so sánh</Button>
        </>}
        {state.compareNotice && (state.compareNotice.error
          ? <Alert tone="danger">{state.compareNotice.text}</Alert> : <p role="status">{state.compareNotice.text}</p>)}
      </section>}
      <p className="ocr-privacy">Tệp chỉ xử lý cục bộ. Dữ liệu tạm trên máy chủ tự động xóa khi đóng phiên hoặc sau 5 phút
        không hoạt động (15 phút sau khi đã xác nhận một trang). Phiên kéo dài tối đa 30 phút.</p>
    </section>
  )
}
