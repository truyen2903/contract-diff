import { useCallback, useEffect, useId, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import {
  encodeImage as defaultEncodeImage,
  imagesToPdfFile,
  MAX_IMAGE_COUNT,
  validateImageDimensions,
  validateIntakeSelection,
  type ImageEncoder,
} from '../imagePdf'
import {
  isOcrSelectionLocked, OCR_PAGE_LIMIT, resolveOcrSelection, sameOcrSelection, type ActiveWork, type OcrDocument,
  type OcrSlot, type OcrWorkspaceController,
} from '../ocrWorkspace'
import type { OcrDocumentKind, OcrLanguage } from '../types'
import { FileDrop } from './FileDrop'
import { OcrImageOrderList, type StagedImageItem } from './OcrImageOrderList'
import { OcrProgressPanel } from './OcrProgressPanel'
import { Alert, Button } from './ui'

const SCAN_ACCEPT = 'application/pdf,.pdf,image/jpeg,image/png,.jpg,.jpeg,.png'
let stagedImageSeq = 1

function nextStagedImageId(): string {
  return `img-${stagedImageSeq++}`
}

export function OcrDocumentCard({
  slot, label, document, paired, controller, work, reviewOpen, encodeImage,
  stagedImages: controlledStagedImages,
  onStagedImagesChange,
}: {
  slot: OcrSlot
  label: string
  document: OcrDocument
  paired: boolean
  controller: OcrWorkspaceController
  work: ActiveWork | null
  reviewOpen?: boolean
  encodeImage?: ImageEncoder
  stagedImages?: StagedImageItem[]
  onStagedImagesChange?: Dispatch<SetStateAction<StagedImageItem[]>>
}) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const progressHeading = useRef<HTMLHeadingElement>(null)
  const [localStagedImages, setLocalStagedImages] = useState<StagedImageItem[]>([])
  const stagedImages = controlledStagedImages ?? localStagedImages
  const setStagedImages = onStagedImagesChange ?? setLocalStagedImages
  const [imageError, setImageError] = useState<string | null>(null)
  const [suppressDocError, setSuppressDocError] = useState(false)
  const [building, setBuilding] = useState(false)
  const mounted = useRef(true)
  const intakeSeq = useRef(0)
  const buildAbort = useRef<AbortController | null>(null)
  const workRef = useRef<ActiveWork | null>(work)
  const stagedImagesRef = useRef<StagedImageItem[]>(stagedImages)

  const { draft, session, kind, error, file, unavailable, needsSync } = document
  const scan = kind === 'SCAN'
  const locked = isOcrSelectionLocked(session)
  const selection = session && resolveOcrSelection(document, label)
  const selectionDirty = !locked && Boolean(session && selection
    && ('error' in selection || !sameOcrSelection(session.selection, selection.selection)))
  const ownWork = work?.slot === slot ? work : null
  const cardBusy = Boolean(work) || building
  const displayError = imageError ?? (suppressDocError ? null : error)

  useEffect(() => {
    workRef.current = work
  }, [work])

  useEffect(() => {
    stagedImagesRef.current = stagedImages
  }, [stagedImages])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      buildAbort.current?.abort()
    }
  }, [])

  // Move focus only when a focused action disappears on the start/stop transition.
  const focusOnFinish = useRef(false)
  useEffect(() => {
    if (work || !focusOnFinish.current) return
    if (window.document.activeElement === window.document.body) {
      const target = session?.pages.length ? progressHeading.current : heading.current
      target?.focus()
    }
    focusOnFinish.current = false
  }, [session, work])

  function start() {
    focusOnFinish.current = true
    void controller.run(slot, 'start')
  }

  function close() {
    focusOnFinish.current = true
    intakeSeq.current++
    setStagedImages([])
    setImageError(null)
    setSuppressDocError(false)
    void controller.close(slot)
  }

  async function handleFiles(files: File[]) {
    if (cardBusy || files.length === 0) return
    if (!scan) {
      setImageError(null)
      setSuppressDocError(false)
      void controller.upload(slot, files[0])
      return
    }
    const result = validateIntakeSelection(files, stagedImagesRef.current.length)
    if (result.kind === 'empty') return
    if (result.kind === 'error') {
      setImageError(result.message)
      return
    }
    if (result.kind === 'pdf') {
      setImageError(null)
      setSuppressDocError(false)
      void controller.upload(slot, result.file)
      return
    }

    const seq = ++intakeSeq.current
    try {
      for (const picked of result.files) {
        await validateImageDimensions(picked)
        if (!mounted.current || intakeSeq.current !== seq) return
      }
    } catch (caught) {
      if (mounted.current && intakeSeq.current === seq) {
        setImageError(
          caught instanceof Error && caught.message
            ? caught.message
            : 'Không thể đọc kích thước ảnh. Tệp có thể bị hỏng hoặc không đúng định dạng JPG/PNG.',
        )
      }
      return
    }

    if (!mounted.current || intakeSeq.current !== seq) return
    if (stagedImagesRef.current.length + result.files.length > MAX_IMAGE_COUNT) {
      setImageError(`Tối đa ${MAX_IMAGE_COUNT} ảnh cho mỗi tài liệu.`)
      return
    }
    setImageError(null)
    setSuppressDocError(true)
    setStagedImages((previous) => [
      ...previous,
      ...result.files.map((picked) => ({ id: nextStagedImageId(), file: picked })),
    ])
  }

  function moveImage(from: number, to: number) {
    setImageError(null)
    setStagedImages((previous) => {
      if (from < 0 || to < 0 || from >= previous.length || to >= previous.length || from === to) return previous
      const next = [...previous]
      const [moved] = next.splice(from, 1)
      next.splice(to, 0, moved)
      return next
    })
  }

  function removeImage(index: number) {
    setImageError(null)
    setStagedImages((previous) => previous.filter((_, current) => current !== index))
  }

  function clearImages() {
    intakeSeq.current++
    setStagedImages([])
    setImageError(null)
    setSuppressDocError(false)
    heading.current?.focus()
  }

  const focusHeading = useCallback(() => {
    heading.current?.focus()
  }, [])

  async function buildAndUploadImages() {
    if (cardBusy || stagedImages.length === 0) return
    intakeSeq.current++
    setSuppressDocError(false)
    setImageError(null)
    setBuilding(true)
    const abort = new AbortController()
    buildAbort.current = abort
    let pdfFile: File
    try {
      pdfFile = await imagesToPdfFile(
        stagedImages.map((item) => item.file),
        { encodeImage: encodeImage ?? defaultEncodeImage, signal: abort.signal },
      )
    } catch (caught) {
      if (mounted.current && !abort.signal.aborted) {
        setImageError(
          caught instanceof Error && caught.message
            ? caught.message
            : 'Không thể tạo tệp PDF từ danh sách ảnh đã chọn.',
        )
        setBuilding(false)
      }
      return
    } finally {
      if (buildAbort.current === abort) buildAbort.current = null
    }
    if (!mounted.current || abort.signal.aborted) return
    const getActiveWork = (): ActiveWork | null => workRef.current
    if (getActiveWork()) {
      setBuilding(false)
      setImageError('Tài liệu khác đang được xử lý. Hãy đợi hoàn tất rồi thử lại.')
      return
    }
    setBuilding(false)
    let uploaded = false
    try {
      uploaded = await controller.upload(slot, pdfFile)
    } catch (caught) {
      if (mounted.current) {
        setImageError(
          caught instanceof Error && caught.message
            ? caught.message
            : 'Không thể tải lên tệp PDF đã tạo từ ảnh.',
        )
      }
      return
    }
    if (uploaded) {
      setStagedImages([])
      if (mounted.current) setImageError(null)
    } else if (mounted.current) {
      const activeWork = getActiveWork()
      if (activeWork && activeWork.slot !== slot) {
        setImageError('Tài liệu khác đang được xử lý. Hãy đợi hoàn tất rồi thử lại.')
      }
    }
  }

  return (
    <section className="ocr-document grid min-w-0 content-start gap-3 p-4" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} ref={heading} tabIndex={-1}>{label}</h3>
      {paired && (
        <label className="ocr-field grid min-w-0 gap-1">
          <span>Loại PDF — {label}</span>
          <select value={kind} disabled={cardBusy || Boolean(file) || stagedImages.length > 0} onChange={(event) =>
            controller.setKind(slot, event.target.value as OcrDocumentKind)}>
            <option value="SCAN">Chạy OCR</option>
            <option value="DIGITAL">PDF kỹ thuật số (không OCR)</option>
          </select>
        </label>
      )}
      <FileDrop side={slot} label={label} inputId={`${id}-file`} inputRef={input} file={file}
        disabled={cardBusy} invalid={!session && Boolean(displayError)} errorId={`${id}-error`}
        accept={scan ? SCAN_ACCEPT : 'application/pdf,.pdf'} multiple={scan}
        intakeCopy="Kéo thả hoặc chọn tệp PDF"
        intakeHint={scan ? 'Hoặc chọn nhiều ảnh JPG, PNG (tối đa 100 ảnh, mỗi ảnh ≤ 15 MiB)' : undefined}
        clearLabel="Xóa phiên & chọn lại tệp" resetOnChoose
        authoritativePages={session?.page_count} displayName={session?.filename}
        onFiles={(files) => { void handleFiles(files) }} onClear={close} />
      {ownWork?.kind === 'upload' && <p role="status">Đang tải tệp PDF và kiểm tra kích thước trang…</p>}
      {displayError && !reviewOpen && (ownWork?.backingOff && !imageError
        ? <p role="status">{displayError} Đang chờ để thử lại một lần.</p>
        : <Alert id={`${id}-error`} tone="danger">{displayError}</Alert>)}
      {scan && stagedImages.length > 0 && (
        <OcrImageOrderList
          items={stagedImages}
          busy={cardBusy}
          building={building}
          onMove={moveImage}
          onRemove={removeImage}
          onBuild={() => void buildAndUploadImages()}
          onClearAll={clearImages}
          onEmptyFocus={focusHeading}
        />
      )}
      {!session && file && !cardBusy && !unavailable && stagedImages.length === 0 && <Button className="justify-self-start" type="button" variant="secondary"
        onClick={() => void controller.upload(slot, file)}>Thử lại tải tệp</Button>}
      {session && (
        <>
          <fieldset className="flex min-w-0 flex-wrap items-start gap-3 p-3" disabled={cardBusy || locked || unavailable || needsSync}>
            <legend>{scan ? 'Trang cần OCR' : 'Trang dùng để so sánh'}</legend>
            <label className="ocr-field grid min-w-0 gap-1">
              <span>Phạm vi trang — {label}</span>
              <select value={draft.rangeMode} onChange={(event) =>
                controller.setDraft(slot, { rangeMode: event.target.value === 'all' ? 'all' : 'range' })}>
                <option value="all">Tất cả ({session.page_count} trang)</option>
                <option value="range">Chọn khoảng trang</option>
              </select>
            </label>
            {draft.rangeMode === 'range' && <div className="ocr-field grid min-w-0 gap-1">
              <label htmlFor={`${id}-range`}>Khoảng trang — {label}</label>
              <input id={`${id}-range`} type="text" value={draft.range} placeholder="Ví dụ: 1-5" maxLength={20}
                onChange={(event) => controller.setDraft(slot, { range: event.target.value })} />
            </div>}
            {scan && <>
              <label className="ocr-field grid min-w-0 gap-1">
                <span>Ngôn ngữ nhận dạng (OCR)</span>
                <select value={draft.language} onChange={(event) =>
                  controller.setDraft(slot, { language: event.target.value as OcrLanguage })}>
                  <option value="vie+eng">Tiếng Việt + Tiếng Anh (vie+eng)</option>
                  <option value="vie">Chỉ Tiếng Việt (vie)</option>
                  <option value="eng">Chỉ Tiếng Anh (eng)</option>
                </select>
              </label>
              <label className="ocr-choice flex basis-full items-center gap-2">
                <input className="shrink-0" type="checkbox" checked={draft.forced} onChange={(event) =>
                  controller.setDraft(slot, { forced: event.target.checked })} />
                Ép chạy OCR mọi trang đã chọn (khuyến nghị cho bản scan có lớp chữ cũ bị lỗi)
              </label>
              {!draft.forced && <p className="basis-full">Giữ lớp chữ PDF có sẵn nếu đọc được, chỉ OCR trang ảnh.</p>}
            </>}
          </fieldset>
          {scan && (selection && 'count' in selection
            ? <p>Đã chọn {selection.count} trang OCR (tối đa {OCR_PAGE_LIMIT} trang).</p>
            : <p>Chọn khoảng từ 1 đến {OCR_PAGE_LIMIT} trang để nhận dạng OCR.</p>)}
          {!paired && scan && selection && 'count' in selection && selection.count > 10 && (
            <p>Hai bản scan dùng chung giới hạn 20 trang khi so sánh. Bạn có thể chọn phạm vi so sánh ngắn hơn từ các trang đã đối chiếu.</p>
          )}
          {locked && <p>Cài đặt đã khóa khi nhận dạng bắt đầu.</p>}
          {!unavailable && needsSync && !cardBusy && <Button className="justify-self-start" type="button" variant="secondary"
            onClick={() => void controller.sync(slot)}>Cập nhật trạng thái OCR</Button>}
          {!unavailable && !needsSync && (!scan || (selectionDirty && ownWork?.kind !== 'run')) && (
            <Button className="justify-self-start" type="button" disabled={cardBusy} onClick={start}>
              {!scan ? 'Lưu phạm vi so sánh' : paired ? (slot === 'old' ? 'Chạy OCR bản cũ' : 'Chạy OCR bản mới') : 'Bắt đầu nhận dạng OCR'}
            </Button>
          )}
          {scan && (session.pages.length > 0 || ownWork?.kind === 'run') && (
            <OcrProgressPanel document={document} work={ownWork} busy={cardBusy || selectionDirty} label={label}
              headingRef={progressHeading} onStop={() => { focusOnFinish.current = true; void controller.stop() }}
              onRun={(page) => {
                focusOnFinish.current = true
                void controller.run(slot, page === null ? 'resume' : 'retry', page ?? undefined)
              }} />
          )}
        </>
      )}
    </section>
  )
}
