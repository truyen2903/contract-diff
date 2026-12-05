import { FileDiff, Plus } from 'lucide-react'
import { HelpButton } from './HelpButton'

interface TopBarProps {
  view: 'new' | 'results'
  hasResult: boolean
  changedCount: number
  onNew: () => void
  onResults: () => void
}

export function TopBar({ view, hasResult, changedCount, onNew, onResults }: TopBarProps) {
  return (
    <header className="topbar">
      <button type="button" className="brand" onClick={onNew}>
        <span className="brand-mark" aria-hidden="true"><FileDiff size={16} /></span>
        <span>ContractDiff</span>
      </button>
      <nav className="topnav" aria-label="Điều hướng chính">
        <button
          type="button"
          onClick={onNew}
          className={`topnav-btn${view === 'new' ? ' active' : ''}`}
        >
          <Plus size={16} aria-hidden="true" />
          Tạo lần so sánh mới
        </button>
        <button
          type="button"
          onClick={onResults}
          disabled={!hasResult}
          className={`topnav-btn${view === 'results' ? ' active' : ''}`}
        >
          Kết quả
          {hasResult && <span className="topnav-count">{changedCount}</span>}
        </button>
      </nav>
      <div className="topbar-end">
        <HelpButton />
      </div>
    </header>
  )
}
