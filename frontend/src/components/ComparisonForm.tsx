import { useEffect, useId, useRef, useState } from 'react'
import { ArrowLeftRight, ArrowRight, FileText, FileUp, LoaderCircle, RotateCcw, ScanLine } from 'lucide-react'
import { comparePdf, compareText, formatApiError, type ErrorSide, type UserFacingError } from '../api'
import type { OverlayFiles } from '../overlay'
import type { StructuredResult } from '../types'
import type { OcrWorkspaceView } from '../ocrWorkspace'
import { FileDrop } from './FileDrop'
import { OcrModeTab } from './OcrModeTab'
import { SegmentedControl, type SegmentedOption } from './SegmentedControl'
import { Alert, Button, Card } from './ui'

const MAX_FILE_BYTES = 15 * 1024 * 1024
const MAX_TEXT_CHARS = 500_000

interface ComparisonFormProps {
  ocr?: OcrWorkspaceView
  restoreOcrMode?: boolean
  onOcrModeChange?: (active: boolean) => void
  onComplete: (result: StructuredResult, files: OverlayFiles | null) => void
}

type Mode = 'text' | 'pdf' | 'ocr'

const MODE_OPTIONS: readonly SegmentedOption<Mode>[] = [
  {
    value: 'text',
    id: 'text-tab',
    controlsId: 'comparison-panel',
    label: (
      <>
        <FileText size={16} aria-hidden="true" /> Văn bản
      </>
    ),
  },
  {
    value: 'pdf',
    id: 'pdf-tab',
    controlsId: 'comparison-panel',
    label: (
      <>
        <FileUp size={16} aria-hidden="true" /> PDF kỹ thuật số
      </>
    ),
  },
]

const OCR_OPTIONS: readonly SegmentedOption<Mode>[] = [
  ...MODE_OPTIONS,
  {
    value: 'ocr', id: 'ocr-tab', controlsId: 'ocr-panel',
    label: <><ScanLine size={16} aria-hidden="true" /> PDF Scan / OCR</>,
  },
]

export function ComparisonForm({ onComplete, ocr, restoreOcrMode, onOcrModeChange }: ComparisonFormProps) {
  const [chosenMode, setMode] = useState<Mode>(restoreOcrMode ? 'ocr' : 'text')
  const ocrEnabled = ocr?.state.enabled === true
  const mode = chosenMode === 'ocr' && !ocrEnabled ? 'text' : chosenMode
  const [oldText, setOldText] = useState('')
  const [newText, setNewText] = useState('')
  const [oldFile, setOldFile] = useState<File | null>(null)
  const [newFile, setNewFile] = useState<File | null>(null)
  const [error, setError] = useState<UserFacingError | null>(null)
  const [loading, setLoading] = useState(false)
  const oldInput = useRef<HTMLInputElement>(null)
  const newInput = useRef<HTMLInputElement>(null)
  const errorId = useId()
  const modeControl = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (chosenMode === 'ocr' && !ocrEnabled && document.activeElement === document.body) {
      modeControl.current?.querySelector<HTMLButtonElement>('#text-tab')?.focus()
    }
  }, [chosenMode, ocrEnabled])

  const validateFile = (file: File | null, label: string): string => {
    if (!file) return `Chọn ${label.toLowerCase()}.`
    if (!/\.pdf$/iu.test(file.name)) return `${label}: Chế độ PDF chỉ hỗ trợ tệp .pdf.`
    if (file.size > MAX_FILE_BYTES) return `${label} vượt quá giới hạn 15 MiB.`
    return ''
  }

  function updateFile(side: ErrorSide, next: File | null) {
    if (side === 'old') setOldFile(next)
    else setNewFile(next)
    if (error?.side === side) setError(null)
  }

  function swapSides() {
    setError(null)
    if (mode === 'text') {
      setOldText(newText)
      setNewText(oldText)
    } else {
      setOldFile(newFile)
      setNewFile(oldFile)
      if (oldInput.current) oldInput.current.value = ''
      if (newInput.current) newInput.current.value = ''
    }
  }

  function clearAll() {
    setError(null)
    if (mode === 'text') {
      setOldText('')
      setNewText('')
    } else {
      setOldFile(null)
      setNewFile(null)
      if (oldInput.current) oldInput.current.value = ''
      if (newInput.current) newInput.current.value = ''
    }
  }

  const hasInput = mode === 'text' ? Boolean(oldText || newText) : Boolean(oldFile || newFile)

  async function submit() {
    setError(null)
    if (mode === 'text') {
      if (!oldText.trim() || !newText.trim()) {
        setError({ message: 'Nhập đủ nội dung phiên bản cũ và phiên bản mới.' })
        return
      }
      if (oldText.length > MAX_TEXT_CHARS || newText.length > MAX_TEXT_CHARS) {
        setError({ message: 'Nội dung văn bản không được vượt quá 500.000 ký tự mỗi phiên bản.' })
        return
      }
    } else {
      const fileError = validateFile(oldFile, 'Phiên bản cũ') || validateFile(newFile, 'Phiên bản mới')
      if (fileError) {
        setError({ message: fileError })
        return
      }
    }
    const files = mode === 'pdf' && oldFile && newFile ? { old: oldFile, new: newFile } : null
    setLoading(true)
    try {
      const result = files ? await comparePdf(files.old, files.new) : await compareText(oldText, newText)
      onComplete(result, files)
    } catch (caught) {
      setError(formatApiError(caught, mode === 'pdf' ? { old: oldFile?.name ?? null, new: newFile?.name ?? null } : undefined))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Card className="comparison-form">
      <div className="form-controls-bar">
        <fieldset className="contents" disabled={ocr?.state.work?.kind === 'compare'}>
          <SegmentedControl
            options={ocrEnabled ? OCR_OPTIONS : MODE_OPTIONS}
            rovingFocus={ocrEnabled}
            containerRef={modeControl}
            value={mode}
            onChange={(next) => {
              if (loading && next === 'ocr') return
              setMode(next)
              onOcrModeChange?.(next === 'ocr')
              setError(null)
            }}
            ariaLabel="Loại tài liệu"
            variant="tablist"
            className={ocrEnabled ? 'ocr-mode-options' : undefined}
          />
        </fieldset>
        {mode !== 'ocr' && hasInput && (
          <div className="form-quick-actions">
            <Button type="button" variant="ghost" onClick={swapSides} disabled={loading}>
              <ArrowLeftRight size={16} aria-hidden="true" /> Đổi chiều
            </Button>
            <Button type="button" variant="ghost" onClick={clearAll} disabled={loading}>
              <RotateCcw size={16} aria-hidden="true" /> Xóa hết
            </Button>
          </div>
        )}
      </div>

      {ocr?.state.notice && <Alert tone="warning">{ocr.state.notice}</Alert>}
      {mode !== 'ocr' && error && (
        <Alert id={errorId} tone="danger">
          {error.codeDetail ? (
            <>
              <span className="error-main-text">{error.message}</span>
              <small className="error-code-detail">Mã lỗi: {error.codeDetail}</small>
            </>
          ) : error.message}
        </Alert>
      )}

      {mode === 'ocr' && <div id="comparison-panel" hidden />}
      {ocrEnabled && mode !== 'ocr' && <div id="ocr-panel" hidden />}
      {mode === 'ocr' && ocr ? <OcrModeTab {...ocr} onComplete={(result) => onComplete(result, null)} /> : <div
        id="comparison-panel"
        role="tabpanel"
        aria-labelledby={mode === 'text' ? 'text-tab' : 'pdf-tab'}
        tabIndex={0}
      >
        {mode === 'text' ? (
          <div className="text-input-grid">
            <label>
              <span className="input-label-row">
                <span>Phiên bản cũ</span>
                {oldText.length > 0 && <small>{oldText.length.toLocaleString('vi-VN')} / 500.000</small>}
              </span>
              <textarea
                autoComplete="off"
                spellCheck={false}
                data-gramm="false"
                disabled={loading}
                value={oldText}
                onChange={(event) => setOldText(event.target.value)}
                placeholder="Dán nội dung hợp đồng cũ…"
                maxLength={MAX_TEXT_CHARS}
              />
            </label>
            <label>
              <span className="input-label-row">
                <span>Phiên bản mới</span>
                {newText.length > 0 && <small>{newText.length.toLocaleString('vi-VN')} / 500.000</small>}
              </span>
              <textarea
                autoComplete="off"
                spellCheck={false}
                data-gramm="false"
                disabled={loading}
                value={newText}
                onChange={(event) => setNewText(event.target.value)}
                placeholder="Dán nội dung hợp đồng mới…"
                maxLength={MAX_TEXT_CHARS}
              />
            </label>
          </div>
        ) : (
          <div className="file-input-grid">
            <FileDrop
              side="old"
              label="Phiên bản cũ"
              invalid={error?.side === 'old'}
              disabled={loading}
              errorId={errorId}
              file={oldFile}
              inputRef={oldInput}
              onChange={(next) => updateFile('old', next)}
              onClear={() => {
                updateFile('old', null)
                if (oldInput.current) oldInput.current.value = ''
              }}
            />
            <FileDrop
              side="new"
              label="Phiên bản mới"
              invalid={error?.side === 'new'}
              disabled={loading}
              errorId={errorId}
              file={newFile}
              inputRef={newInput}
              onChange={(next) => updateFile('new', next)}
              onClear={() => {
                updateFile('new', null)
                if (newInput.current) newInput.current.value = ''
              }}
            />
          </div>
        )}
      </div>}

      {mode !== 'ocr' && <div className="form-footer">
        <Button type="button" onClick={submit} disabled={loading}>
          {loading ? (
            <>
              <LoaderCircle size={17} className="spin" aria-hidden="true" /> Đang xử lý…
            </>
          ) : (
            <>
              Phân tích phiên bản <ArrowRight size={17} aria-hidden="true" />
            </>
          )}
        </Button>
      </div>}
    </Card>
  )
}
