import { OCR_LABEL, OCR_RELIABILITY_WARNING } from '../ocr'
import { ocrDocumentLabel, type OcrWorkspaceView } from '../ocrWorkspace'
import { OcrDocumentCard } from './OcrDocumentCard'

export function OcrModeTab({ state, controller }: OcrWorkspaceView) {
  const { documents, paired, work } = state
  return (
    <section id="ocr-panel" role="tabpanel" aria-labelledby="ocr-tab" tabIndex={0} className="ocr-panel grid gap-4">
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
          <OcrDocumentCard key={slot} slot={slot} paired={paired}
            label={ocrDocumentLabel(slot, paired)} document={documents[slot]} work={work} controller={controller} />
        ))}
      </div>
      <p className="ocr-privacy">Tệp chỉ xử lý cục bộ. Dữ liệu tạm trên máy chủ tự động xóa khi đóng phiên hoặc sau 5 phút
        không hoạt động (15 phút sau khi đã xác nhận một trang). Phiên kéo dài tối đa 30 phút.</p>
    </section>
  )
}
