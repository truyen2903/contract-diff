import { useEffect, useId, useRef, useState } from 'react'
import { CircleHelp } from 'lucide-react'

export function HelpButton({ ocrReview = false }: { ocrReview?: boolean }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const wrapRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const label = ocrReview ? 'Phím tắt hiệu đính OCR' : 'Phím tắt'

  useEffect(() => {
    if (!open) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && !event.isComposing && event.keyCode !== 229) {
        if (wrapRef.current?.contains(document.activeElement)) buttonRef.current?.focus()
        setOpen(false)
      }
    }
    function onPointerDown(event: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('mousedown', onPointerDown)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('mousedown', onPointerDown)
    }
  }, [open])

  return (
    <div ref={wrapRef} className="popover-anchor">
      <button
        type="button"
        ref={buttonRef}
        className="icon-btn"
        aria-label={label}
        title={label}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((prev) => !prev)}
      >
        <CircleHelp size={18} aria-hidden="true" />
      </button>
      {open && (
        <div id={panelId} className="popover-card" role={ocrReview ? 'region' : 'dialog'} aria-label={label}>
          <h3>{label}</h3>
          {ocrReview ? <ul className="shortcut-list">
            <li className="shortcut-row"><span>Chuyển dòng</span><kbd>Alt + ↑ / ↓</kbd></li>
            <li className="shortcut-row"><span>Chuyển điểm cần xem</span><kbd>Alt + N / P</kbd></li>
            <li className="shortcut-row"><span>Tách dòng tại con trỏ</span><kbd>Shift + Enter</kbd></li>
            <li className="shortcut-row"><span>Đưa tiêu điểm về dòng</span><kbd>Esc</kbd></li>
          </ul> : <ul className="shortcut-list">
            <li className="shortcut-row">
              <span>Thay đổi tiếp theo</span>
              <span className="kbd-group"><kbd>j</kbd><kbd>n</kbd></span>
            </li>
            <li className="shortcut-row">
              <span>Thay đổi trước đó</span>
              <span className="kbd-group"><kbd>k</kbd><kbd>p</kbd></span>
            </li>
            <li className="shortcut-row">
              <span>Đổi chế độ hiển thị</span>
              <span className="kbd-group"><kbd>←</kbd><kbd>→</kbd></span>
            </li>
            <li className="shortcut-row">
              <span>Đóng bảng phụ</span>
              <span className="kbd-group"><kbd>Esc</kbd></span>
            </li>
          </ul>}
        </div>
      )}
    </div>
  )
}
