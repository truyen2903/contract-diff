import { useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import { codePointToUtf16Offsets, utf16ToCodePointOffset } from '../evidence'
import { reviewLines } from '../ocrWorkspace'
import type { OcrCriticalKind, OcrProvenance, OcrRecognition } from '../types'
import { OcrProvenancePill } from './OcrProvenancePill'
import { Button } from './ui'

type Line = ReturnType<typeof reviewLines>[number]
type RecognitionLine = NonNullable<Line['sourceLine']>
type Filter = 'all' | 'critical' | 'low' | 'edited' | 'pdf'

const CRITICAL_LABELS: Record<OcrCriticalKind, string> = {
  money: 'Tiền tệ', date: 'Ngày tháng', number: 'Số liệu', percent: 'Phần trăm', negation: 'Phủ định',
}

function ocrLineFlags(line: Line, recognition: OcrRecognition | null) {
  const warnings = recognition?.warnings.filter((warning) => warning.line_id === line.sourceLine?.line_id && warning.line_id) ?? []
  const words = line.sourceLine?.words ?? []
  const critical = [...new Set([...line.critical, ...words.flatMap((word) => word.critical ? [word.critical] : [])])]
  const low = words.some(({ confidence }) => confidence !== null && confidence < 60)
    || warnings.some(({ code }) => code === 'LOW_CONFIDENCE' || code === 'OCR_LOW_QUALITY_PAGE')
  const readings = [...new Set(words.flatMap((word) => word.readings))]
  const table = recognition?.tables.find(({ line_ids }) => line.sourceLine && line_ids.includes(line.sourceLine.line_id))
  return { warnings, critical, low, readings, table, flagged: Boolean(warnings.length || critical.length || low || readings.length || table) }
}

export function OcrLineEditor({ lines, recognition, disabled, active, setActive, editorRefs, replace, exclude,
  restore, excluded, undoEdit }: {
  lines: Line[]
  recognition: OcrRecognition | null
  disabled: boolean
  active: number | null
  setActive: (index: number) => void
  editorRefs: RefObject<Map<number, HTMLTextAreaElement>>
  replace: (start: number, remove: number, insert: string[]) => void
  exclude: (index: number, lineId: string) => void
  restore: (line: RecognitionLine) => void
  excluded: RecognitionLine[]
  undoEdit: (() => void) | undefined
}) {
  const [filter, setFilter] = useState<Filter>('all')
  const [message, setMessage] = useState('')
  const rows = useRef(new Map<number, HTMLDivElement>())
  const composing = useRef(false)
  const pendingFocus = useRef<number | null>(null)
  const flags = lines.map((line) => ocrLineFlags(line, recognition))
  const filters: Record<Filter, { label: string; show: (index: number) => boolean }> = {
    all: { label: 'Tất cả', show: () => true },
    critical: { label: 'Trọng yếu', show: (i) => flags[i].critical.length > 0 },
    low: { label: 'Tin cậy thấp', show: (i) => flags[i].low },
    edited: { label: 'Đã sửa', show: (i) => Boolean(lines[i].text) && lines[i].kinds.includes('USER_EDITED') },
    pdf: { label: 'Trích xuất trực tiếp', show: (i) => lines[i].kinds.includes('PDF_TEXT') },
  }

  useLayoutEffect(() => {
    if (pendingFocus.current === null) return
    const index = pendingFocus.current
    pendingFocus.current = null
    const editor = editorRefs.current.get(index)
    editor?.focus()
    editor?.setSelectionRange(0, 0)
  })

  function move(index: number, direction: number, flagged: boolean) {
    for (let target = index + direction; target >= 0 && target < lines.length; target += direction) {
      if (flagged ? flags[target].flagged : filters[filter].show(target)) {
        if (flagged && !filters[filter].show(target)) setFilter('all')
        const editor = editorRefs.current.get(target)
        if (editor) editor.focus()
        else pendingFocus.current = target
        setActive(target)
        return
      }
    }
    setMessage(flagged ? 'Không còn điểm cần xem theo hướng này.' : 'Đã đến đầu hoặc cuối danh sách dòng.')
  }

  function split(index: number) {
    const editor = editorRefs.current.get(index)
    if (!editor) return
    const offsets = codePointToUtf16Offsets(editor.value)
    const start = utf16ToCodePointOffset(offsets, editor.selectionStart)
    const end = utf16ToCodePointOffset(offsets, editor.selectionEnd)
    if (start === null || end === null) {
      setMessage('Đặt con trỏ ở ranh giới ký tự trước khi tách dòng.')
      return
    }
    if (start !== end) {
      setMessage('Bỏ chọn đoạn văn bản và đặt con trỏ tại vị trí muốn tách.')
      return
    }
    setMessage('')
    pendingFocus.current = index + 1
    setActive(index + 1)
    replace(index, 1, [editor.value.slice(0, offsets[start]), editor.value.slice(offsets[start])])
  }

  function keyDown(event: KeyboardEvent<HTMLElement>, index: number) {
    if (event.defaultPrevented || composing.current || event.nativeEvent.isComposing || event.keyCode === 229) return
    const { key, altKey, ctrlKey, metaKey, shiftKey } = event
    if (ctrlKey || metaKey) return
    const editor = event.target instanceof HTMLTextAreaElement
    if (editor && key === 'Escape' && !altKey && !shiftKey) {
      event.preventDefault()
      event.stopPropagation()
      rows.current.get(index)?.focus()
    } else if (altKey && !shiftKey && ['arrowup', 'arrowdown', 'n', 'p'].includes(key.toLowerCase())) {
      event.preventDefault()
      move(index, key === 'ArrowUp' || key.toLowerCase() === 'p' ? -1 : 1, key.length === 1)
    } else if (editor && !disabled && shiftKey && !altKey && key === 'Enter') {
      event.preventDefault()
      split(index)
    } else if (editor && !disabled && !altKey && !shiftKey && key === 'Enter') {
      event.preventDefault()
    }
  }

  function edit(index: number, start: number, count: number, insert: string[]) {
    pendingFocus.current = index
    setActive(index)
    replace(start, count, insert)
  }

  function pills(kinds: OcrProvenance[]) {
    return kinds.map((kind) => <OcrProvenancePill key={kind} source={kind} />)
  }

  return <section className="ocr-editor" aria-label="Văn bản OCR" onCompositionStart={() => { composing.current = true }}
    onCompositionEnd={() => { composing.current = false }}>
    <h4>Văn bản OCR</h4>
    <div className="ocr-review-toolbar">
      <label>Lọc dòng <select value={filter} onChange={(event) => setFilter(event.target.value as Filter)}>
        {Object.entries(filters).map(([key, { label, show }]) =>
          <option key={key} value={key}>{label} ({lines.filter((_, i) => show(i)).length})</option>)}
      </select></label>
      <Button type="button" variant="secondary" onClick={() => move(active ?? lines.length, -1, true)}>Điểm cần xem trước</Button>
      <Button type="button" variant="secondary" onClick={() => move(active ?? -1, 1, true)}>Điểm cần xem tiếp</Button>
      {undoEdit && <Button type="button" variant="secondary" disabled={disabled} onClick={undoEdit}>Hoàn tác thao tác dòng</Button>}
    </div>
    <p role="status" className="ocr-edit-message">{message}</p>
    {lines.length === 1 && lines[0].text === '' && <Button type="button" variant="secondary" disabled={disabled}
      onClick={() => { setFilter('all'); setActive(0); pendingFocus.current = 0; editorRefs.current.get(0)?.focus() }}>+ Thêm dòng thủ công</Button>}
    <ol className="ocr-editor-lines">
      {lines.map((line, index) => {
        if (!filters[filter].show(index) && index !== active) return null
        const { critical, low, readings, table } = flags[index]
        return <li key={index}>
          <div ref={(element) => { if (element) rows.current.set(index, element); else rows.current.delete(index) }}
            className="ocr-editor-line" data-active={active === index} aria-current={active === index || undefined} tabIndex={-1}
            onKeyDown={(event) => keyDown(event, index)} onFocus={() => setActive(index)}>
            <label className="ocr-line-label">
              <span>Dòng {index + 1}</span>
              <textarea ref={(element) => { if (element) editorRefs.current.set(index, element); else editorRefs.current.delete(index) }}
                rows={Math.max(2, Math.min(8, Math.ceil(line.text.length / 55)))} readOnly={disabled}
                aria-label={`Dòng ${index + 1}`} aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown Alt+N Alt+P Shift+Enter Escape"
                value={line.text}
                onChange={(event) => {
                  const next = event.target.value.split('\n')
                  replace(index, 1, next)
                }} />
            </label>
            <div className="ocr-line-meta">
              {line.text.length > 0 && pills(line.kinds)}
              {critical.map((kind) => <strong key={kind}>{CRITICAL_LABELS[kind]}</strong>)}
              {low && <strong>Tin cậy thấp</strong>}
              {table && <span>Vùng bảng{table.assessment === 'UNRESOLVED' ? ' · Cần kiểm tra bố cục' : ''}</span>}
            </div>
            {active === index && readings.length > 0 && <details><summary>Cách đọc khác</summary>
              <ul>{readings.map((reading) => <li key={reading}>{reading}</li>)}</ul>
            </details>}
            {active === index && !disabled && <div className="ocr-line-actions">
              <Button type="button" variant="secondary" onClick={() => split(index)}>Tách dòng tại con trỏ</Button>
              <Button type="button" variant="secondary" disabled={index + 1 >= lines.length}
                onClick={() => edit(index, index, 2, [`${line.text} ${lines[index + 1].text}`])}>Gộp với dòng dưới</Button>
              <Button type="button" variant="secondary" onClick={() => edit(index + 1, index + 1, 0, [''])}>Thêm dòng bên dưới</Button>
              {line.sourceLine && <Button type="button" variant="secondary" onClick={() => {
                const target = Math.max(0, Math.min(index, lines.length - 2))
                pendingFocus.current = target
                setActive(target)
                exclude(index, line.sourceLine!.line_id)
              }}>Loại trừ dòng này</Button>}
            </div>}
          </div>
        </li>
      })}
    </ol>
    {excluded.length > 0 && <details>
      <summary>Dòng gốc đã loại trừ ({excluded.length})</summary>
      <ul>{excluded.map((line) => <li key={line.line_id}>
        <span>{line.text}</span> <Button type="button" variant="secondary" disabled={disabled}
          onClick={() => restore(line)}>Khôi phục dòng</Button>
      </li>)}</ul>
    </details>}
  </section>
}
