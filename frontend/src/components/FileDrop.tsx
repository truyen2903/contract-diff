import { useState, type RefObject } from 'react'
import { FileUp, X } from 'lucide-react'
import type { ErrorSide } from '../api'

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}

export function FileDrop({
  side,
  inputId,
  authoritativePages,
  displayName,
  intakeCopy,
  clearLabel,
  resetOnChoose,
  label,
  invalid,
  disabled,
  errorId,
  file,
  inputRef,
  onChange,
  onClear,
}: {
  side: ErrorSide
  inputId?: string
  authoritativePages?: number
  displayName?: string
  intakeCopy?: string
  clearLabel?: string
  resetOnChoose?: boolean
  label: string
  invalid: boolean
  disabled: boolean
  errorId: string
  file: File | null
  inputRef: RefObject<HTMLInputElement | null>
  onChange: (file: File | null) => void
  onClear: () => void
}) {
  const [dragging, setDragging] = useState(false)
  const classes = [
    'file-drop',
    invalid ? 'file-drop-error' : '',
    file && !invalid ? 'file-drop-has-file' : '',
    dragging ? 'file-drop-dragging' : '',
  ].filter(Boolean).join(' ')

  return (
    <div className={classes} data-side={side} data-invalid={invalid ? 'true' : undefined}>
      <input
        ref={inputRef}
        id={inputId ?? label}
        type="file"
        accept="application/pdf,.pdf"
        disabled={disabled}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? errorId : undefined}
        onChange={(event) => {
          onChange(event.target.files?.[0] ?? null)
          if (resetOnChoose) event.target.value = ''
        }}
      />
      <label
        htmlFor={inputId ?? label}
        className="file-drop-inner"
        onDragEnter={() => setDragging(true)}
        onDragLeave={() => setDragging(false)}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          if (!disabled) onChange(event.dataTransfer.files[0] ?? null)
        }}
      >
        <FileUp size={24} aria-hidden="true" />
        <strong>{label}</strong>
        {file ? (
          <>
            <span className="file-name">{displayName ?? file.name}</span>
            <span className="file-meta">{authoritativePages !== undefined ? `${authoritativePages} trang · ` : ''}{formatBytes(file.size)}</span>
          </>
        ) : (
          <span>{intakeCopy ?? 'Kéo thả hoặc chọn PDF'}</span>
        )}
      </label>
      {file && (
        <button
          type="button"
          className="clear-file"
          aria-label={clearLabel ?? `Xóa ${label}`}
          disabled={disabled}
          onClick={onClear}
        >
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
