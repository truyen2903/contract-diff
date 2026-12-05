import { AlertTriangle, ChevronDown } from 'lucide-react'
import { Disclosure } from './Disclosure'

export function WarningMenuTrigger({
  count,
  open,
  controlsId,
  onToggle,
}: {
  count: number
  open: boolean
  controlsId: string
  onToggle: () => void
}) {
  if (count <= 0) return null
  return (
    <button
      type="button"
      className="warning-trigger"
      aria-expanded={open}
      aria-controls={controlsId}
      onClick={onToggle}
    >
      <AlertTriangle size={15} aria-hidden="true" />
      <span>{count} cảnh báo</span>
      <ChevronDown size={14} className={`disclosure-chevron${open ? ' open' : ''}`} aria-hidden="true" />
    </button>
  )
}

export function WarningMenuPanel({
  id,
  open,
  warnings,
}: {
  id: string
  open: boolean
  warnings: string[]
}) {
  if (warnings.length === 0) return null
  return (
    <Disclosure id={id} open={open}>
      <ul className="warning-list" role="status" aria-label="Danh sách cảnh báo">
        {warnings.map((msg) => (
          <li key={msg}>
            <AlertTriangle size={15} aria-hidden="true" />
            <span>{msg}</span>
          </li>
        ))}
      </ul>
    </Disclosure>
  )
}
