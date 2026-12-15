import { FileDiff, House, Plus } from 'lucide-react'
import { HelpButton } from './HelpButton'

interface TopBarProps {
  view: 'home' | 'new' | 'results'
  hasResult: boolean
  changedCount: number
  onHome?: () => void
  onNew: () => void
  onResults: () => void
}

export function TopBar({ view, hasResult, changedCount, onHome, onNew, onResults }: TopBarProps) {
  return (
    <header className="topbar">
      <button type="button" className="brand" onClick={onHome ?? onNew}>
        <span className="brand-mark" aria-hidden="true"><FileDiff size={16} /></span>
        <span>ContractDiff</span>
      </button>
      <nav className="topnav" aria-label="Điều hướng chính">
        {onHome && (
          <button
            type="button"
            onClick={onHome}
            className={`topnav-btn${view === 'home' ? ' active' : ''}`}
          >
            <House size={16} aria-hidden="true" />
            Trang chủ
          </button>
        )}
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
