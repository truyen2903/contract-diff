import { reasonLabel } from './semanticStage'
import { OCR_LABEL, OCR_RELIABILITY_WARNING } from './ocr'
import { initialReviewDraft, ocrDetailMatches, ocrDraftMatches, OCR_SOURCE_LABELS, reviewLines, type OcrDocument } from './ocrWorkspace'
import type { OcrDisposition } from './types'

export const OCR_REVIEW_LABELS: Record<OcrDisposition, string> = {
  UNREVIEWED: 'Chưa đối chiếu',
  CHECKED_AGAINST_IMAGE: 'Đã đối chiếu ảnh gốc',
  CONFIRMED_BLANK: 'Đã xác nhận trang trống',
  EXCLUDED: 'Đã loại trừ',
}

export function buildOcrExport(document: OcrDocument) {
  const { session, unavailable, pageDetails, reviewDrafts } = document
  if (!session?.selection) return ''
  const selection = session.selection
  const pages = session.pages.map((state) => {
    const cached = pageDetails[state.page]
    const draft = reviewDrafts[state.page]
    const current = cached && ocrDetailMatches(cached, state)
    const display = cached && (current || draft || unavailable) ? cached : undefined
    const excluded = state.review_status === 'EXCLUDED'
    const text = draft?.text ?? (!excluded && display ? initialReviewDraft(display).text : '')
    const lines = display && text.length ? reviewLines(display, draft) : []
    const warnings = [...new Set([
      ...state.warning_codes, ...state.last_preview_attempt.warning_codes, ...state.last_recognition_attempt.warning_codes,
      ...(display?.recognition?.warnings.map(({ code }) => code) ?? []), ...(display?.review?.warning_codes ?? []),
    ])]
    const failed = [...new Set([...state.failed_attempt_warning_codes, ...(display?.review?.failed_attempt_warning_codes ?? [])])]
    return { state, draft, display, current, text, lines, warnings, failed, excluded }
  })
  const list = (predicate: (entry: typeof pages[number]) => boolean) =>
    pages.filter(predicate).map(({ state }) => state.page).join(', ') || 'Không'
  const editCount = pages.reduce((count, { lines }) =>
    count + lines.filter((line) => line.text.length && line.kinds.includes('USER_EDITED')).length, 0)
  const header = [
    `[CẢNH BÁO: ${OCR_LABEL}]`,
    OCR_RELIABILITY_WARNING,
    `Tệp nguồn: ${session.filename.replace(/[\r\n]/g, ' ')}`,
    ...('language' in selection ? [
      `Ngôn ngữ yêu cầu: ${selection.language}`,
      `Chế độ: ${selection.policy === 'FORCE_OCR' ? 'Ép chạy OCR' : 'Trích xuất trực tiếp hoặc OCR'}`,
    ] : []),
    `Phạm vi trang PDF: ${selection.first_page}–${selection.last_page} / ${session.page_count}`,
    `Trang loại trừ: ${list(({ excluded }) => excluded)}`,
    `Trang thiếu văn bản/kết quả: ${list(({ state, display, excluded }) =>
      !excluded && state.review_status !== 'CONFIRMED_BLANK' && !display?.recognition?.text.trim() && !display?.review?.text.trim())}`,
    `Trang lỗi hoặc đã hủy: ${list(({ state }) => state.recognition_status === 'FAILED' || state.recognition_status === 'CANCELLED'
      || ['FAILED', 'CANCELLED'].includes(state.last_preview_attempt.status) || ['FAILED', 'CANCELLED'].includes(state.last_recognition_attempt.status))}`,
    `Trang nhận dạng chưa hoàn tất: ${list(({ state }) => state.recognition_status === 'PARTIAL')}`,
    `Số dòng đã sửa trong bản xuất: ${editCount}`,
    ...(unavailable ? [`Phiên máy chủ không còn khả dụng. Trang có dữ liệu lưu trong bộ nhớ: ${list(({ display, draft }) => Boolean(display || draft))}`] : []),
  ]
  const blocks = pages.map(({ state, draft, display, current, text, lines, warnings, failed, excluded }) => {
    const source = display?.recognition?.source
    const editedOrMixed = lines.some((line) => line.kinds.includes('USER_EDITED')) || new Set(lines.flatMap((line) => line.kinds)).size > 1
    const legend = editedOrMixed ? lines.flatMap((line, index) =>
      line.kinds.length && line.text.length ? [`Dòng ${index + 1}: ${line.kinds.map((kind) => OCR_SOURCE_LABELS[kind]).join(' / ')}`] : []) : []
    const status = draft
      ? ocrDraftMatches(draft, state) ? 'Bản nháp chưa lưu' : 'Bản nháp từ phiên bản cũ'
      : OCR_REVIEW_LABELS[state.review_status]
    return [
      `--- Trang ${state.page} ---`,
      `Trạng thái: ${status}`,
      `Nguồn nhận dạng: ${source ? OCR_SOURCE_LABELS[source] : 'Chưa có'}`,
      ...(display?.recognition?.effective_language ? [`Ngôn ngữ OCR thực tế: ${display.recognition.effective_language}`] : []),
      ...(draft?.excludedLineIds.length || display?.review?.excluded_line_ids.length
        ? [`Số dòng gốc đã loại trừ: ${(draft?.excludedLineIds ?? display?.review?.excluded_line_ids ?? []).length}`] : []),
      ...(!current && display ? ['Dữ liệu đã lưu trong bộ nhớ từ lần xem trước.'] : []),
      ...(state.recognition_status === 'PARTIAL' ? ['Nhận dạng OCR chưa hoàn tất.'] : []),
      ...(warnings.length ? [`Cảnh báo: ${warnings.map(reasonLabel).join(', ')}`] : []),
      ...(failed.length ? [`Cảnh báo từ lần thử lỗi: ${failed.map(reasonLabel).join(', ')}`] : []),
      ...legend,
      ...(text.length ? ['', text] : excluded || state.review_status === 'CONFIRMED_BLANK' && !draft
        ? [] : ['Chưa có văn bản để xuất cho trang này.']),
    ].join('\n')
  })
  return [...header, '', blocks.join('\n\n'), ''].join('\n')
}

export function downloadOcrExport(text: string, filename: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  const stem = [...filename.replace(/\.pdf$/iu, '')].filter((character) => {
    const code = character.codePointAt(0)!
    return code >= 32 && (code < 127 || code > 159) && !'\\/:*?"<>|'.includes(character)
  }).join('').trim().replace(/^\.+/u, '').trim()
  link.download = stem ? `${stem}-ocr.txt` : 'ocr.txt'
  try {
    document.body.append(link)
    link.click()
  } finally {
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 0)
  }
}
