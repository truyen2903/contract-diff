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
  intakeHint,
  clearLabel,
  resetOnChoose,
  accept,
  multiple,
  label,
  invalid,
  disabled,
  errorId,
  file,
  inputRef,
  onChange,
  onFiles,
  onClear,
}: {
  side: ErrorSide
  inputId?: string
  authoritativePages?: number
  displayName?: string
  intakeCopy?: string
  intakeHint?: string
  clearLabel?: string
  resetOnChoose?: boolean
  accept?: string
  multiple?: boolean
  label: string
  invalid: boolean
  disabled: boolean
  errorId: string
  file: File | null
  inputRef: RefObject<HTMLInputElement | null>
  onChange?: (file: File | null) => void
  onFiles?: (files: File[]) => void
  onClear: () => void
}) {
  const [dragging, setDragging] = useState(false)
  const classes = [
    'file-drop',
    invalid ? 'file-drop-error' : '',
    file && !invalid ? 'file-drop-has-file' : '',
    dragging ? 'file-drop-dragging' : '',
  ].filter(Boolean).join(' ')

  function emitFiles(list: FileList | null | undefined) {
    const files = list ? Array.from(list) : []
    if (onFiles) onFiles(files)
    else onChange?.(files[0] ?? null)
  }

  return (
    <div className={classes} data-side={side} data-invalid={invalid ? 'true' : undefined}>
      <input
        ref={inputRef}
        id={inputId ?? label}
        type="file"
        accept={accept ?? 'application/pdf,.pdf'}
        multiple={multiple}
        disabled={disabled}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? errorId : undefined}
        onChange={(event) => {
          emitFiles(event.target.files)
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
          if (!disabled) emitFiles(event.dataTransfer?.files)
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
          <>
            <span>{intakeCopy ?? 'Kéo thả hoặc chọn PDF'}</span>
            {intakeHint && <span className="file-meta">{intakeHint}</span>}
          </>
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
