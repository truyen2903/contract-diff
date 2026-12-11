import { useEffect, useId, useRef, useState } from 'react'
import { CircleHelp } from 'lucide-react'

export function HelpButton() {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const wrapRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false)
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
        className="icon-btn"
        aria-label="Phím tắt"
        title="Phím tắt"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((prev) => !prev)}
      >
        <CircleHelp size={18} aria-hidden="true" />
      </button>
      {open && (
        <div id={panelId} className="popover-card" role="dialog" aria-label="Phím tắt">
          <h3>Phím tắt</h3>
          <ul className="shortcut-list">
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
          </ul>
        </div>
      )}
    </div>
  )
}
