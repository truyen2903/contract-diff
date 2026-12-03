import { useMemo, useState, type ReactNode } from 'react'
import { BarChart3, BookOpen, Download, FileDiff, HelpCircle, LayoutDashboard, Menu, Plus, RefreshCw, ShieldCheck, X } from 'lucide-react'
import { ComparisonForm } from './components/ComparisonForm'
import { AnalysisPanel } from './components/AnalysisPanel'
import { DiffPane } from './components/DiffPane'
import { StructuralTree } from './components/StructuralTree'
import { OverlayView } from './components/OverlayView'
import { Alert, Badge, Button, Card, EmptyState } from './components/ui'
import { downloadHtmlReport } from './report'
import { rowHasVisibleChange } from './evidence'
import { documentPageWarnings, documentWarnings, hasResultWarningsOrReview, incompleteSemanticMessage, isSemanticIncomplete, reasonLabel } from './semanticStage'
import type { StructuredResult } from './types'

type View = 'overview' | 'new' | 'results'

export default function App() {
  const [view, setView] = useState<View>('overview')
  const [result, setResult] = useState<StructuredResult | null>(null)
  const [mobileMenu, setMobileMenu] = useState(false)
  function showView(next: View) { setView(next); setMobileMenu(false) }
  function onComplete(next: StructuredResult) { setResult(next); setView('results'); window.scrollTo({ top: 0, behavior: 'smooth' }) }
  return <div className="app-shell"><header className="topbar"><button className="mobile-menu" aria-label="Mở menu" onClick={() => setMobileMenu((open) => !open)}>{mobileMenu ? <X size={19} /> : <Menu size={19} />}</button><button className="brand" onClick={() => showView('overview')}><span className="brand-mark"><FileDiff size={18} /></span><span>Contract<span className="brand-accent">Diff</span></span></button><nav className="topnav" aria-label="Điều hướng chính"><button onClick={() => showView('overview')} className={view === 'overview' ? 'active' : ''}>Tổng quan</button><button onClick={() => showView('new')} className={view === 'new' ? 'active' : ''}>So sánh mới</button><button onClick={() => result && showView('results')} disabled={!result} className={view === 'results' ? 'active' : ''}>Kết quả</button></nav><div className="top-actions"><span className="research-pill"><ShieldCheck size={14} /> Môi trường nghiên cứu</span><button className="icon-button" aria-label="Trợ giúp"><HelpCircle size={19} /></button></div></header>{mobileMenu && <nav className="mobile-nav" aria-label="Điều hướng mobile"><button onClick={() => showView('overview')}>Tổng quan</button><button onClick={() => showView('new')}>So sánh mới</button><button onClick={() => result && showView('results')} disabled={!result}>Kết quả</button></nav>}<div className="body-layout"><aside className="sidebar"><div className="sidebar-label">Không gian làm việc</div><button className={view === 'overview' ? 'selected' : ''} onClick={() => showView('overview')}><LayoutDashboard size={17} /> Tổng quan</button><button className={view === 'new' ? 'selected' : ''} onClick={() => showView('new')}><Plus size={17} /> So sánh mới</button><button className={view === 'results' ? 'selected' : ''} onClick={() => result && showView('results')} disabled={!result}><BarChart3 size={17} /> Kết quả phân tích</button><div className="sidebar-rule" /><div className="sidebar-label">Tài liệu</div><button onClick={() => showView('overview')}><BookOpen size={17} /> Hướng dẫn nhanh</button><div className="sidebar-footer"><ShieldCheck size={16} /><span>Dữ liệu xử lý tạm thời<br />trên máy chủ trong phiên này.</span></div></aside><main className="main-content">{view === 'overview' && <Overview onNew={() => showView('new')} />} {view === 'new' && <NewComparison onComplete={onComplete} />} {view === 'results' && result && <Results result={result} onNew={() => showView('new')} onHome={() => showView('overview')} />}</main></div></div>
}

function Overview({ onNew }: { onNew: () => void }) {
  return <div className="page-wrap overview-page"><div className="hero"><div className="hero-copy"><div className="eyebrow">ContractDiff · Legal document intelligence</div><h1>Nhìn thấy điều khoản<br /><em>thực sự thay đổi.</em></h1><p>So sánh hai phiên bản hợp đồng tiếng Việt với cấu trúc điều khoản, nguồn tham chiếu và tín hiệu semantic được trình bày rõ ràng cho người kiểm tra.</p><Button onClick={onNew}>Tạo lần so sánh mới <Plus size={17} /></Button></div><div className="hero-art" aria-hidden="true"><div className="art-sheet sheet-back"><span /><span /><span /><span /></div><div className="art-sheet sheet-front"><div className="art-heading"><span /><i /></div><div className="art-line" /><div className="art-line short" /><div className="art-change"><b /><span /></div><div className="art-line" /><div className="art-line medium" /></div><div className="art-badge"><FileDiff size={16} /><span>Semantic<br /><strong>review</strong></span></div></div></div><div className="section-intro"><div><p className="eyebrow">Quy trình</p><h2>Một quy trình rõ ràng từ văn bản đến review</h2></div><p className="muted section-note">B1 parsing · B2 alignment · B3 semantic analysis</p></div><div className="feature-grid"><Feature number="01" title="Đọc theo cấu trúc" text="Điều và khoản được căn chỉnh theo cây tài liệu, kể cả khi có thêm, xóa, di chuyển hoặc đánh số lại." icon={<LayoutDashboard size={19} />} /><Feature number="02" title="Theo dõi giá trị" text="Tiền, thời hạn, tỷ lệ, tình thái và dẫn chiếu nội bộ được đặt cạnh thay đổi văn bản tương ứng." icon={<BarChart3 size={19} />} /><Feature number="03" title="Review có căn cứ" text="Mỗi cảnh báo giữ lại review priority, lý do, nguồn trang và mức độ mơ hồ từ backend." icon={<ShieldCheck size={19} />} /></div><div className="notice-strip"><ShieldCheck size={18} /><div><strong>Research prototype</strong><span>ContractDiff chưa phải công cụ tư vấn pháp lý và chưa được phê duyệt cho hợp đồng mật trong môi trường production.</span></div></div></div>
}

function Feature({ number, title, text, icon }: { number: string; title: string; text: string; icon: ReactNode }) { return <Card className="feature-card"><div className="feature-top"><span className="feature-number">{number}</span><span className="feature-icon">{icon}</span></div><h3>{title}</h3><p>{text}</p></Card> }

function NewComparison({ onComplete }: { onComplete: (result: StructuredResult) => void }) { return <div className="page-wrap form-page"><div className="page-heading"><div><p className="eyebrow">New comparison</p><h1>So sánh hợp đồng</h1><p className="muted">Chọn văn bản hoặc hai file PDF kỹ thuật số để bắt đầu.</p></div><Badge tone="neutral">B1 · B2 · B3</Badge></div><ComparisonForm onComplete={onComplete} /><div className="form-help"><BookOpen size={17} /><span><strong>Gợi ý</strong> Bắt đầu với văn bản nếu bạn muốn kiểm tra nhanh một thay đổi cụ thể. PDF giữ lại tham chiếu trang và cảnh báo layout.</span></div></div> }

function Results({ result, onNew, onHome }: { result: StructuredResult; onNew: () => void; onHome: () => void }) {
  const [selected, setSelected] = useState(0)
  const [mobileSide, setMobileSide] = useState<'old' | 'new'>('old')
  const [viewMode, setViewMode] = useState<'split' | 'overlay'>('split')
  const row = result.alignments[selected] ?? result.alignments[0]
  const counts = useMemo(() => summarize(result), [result])
  const topWarnings = useMemo(
    () => [...new Set(result.warnings ?? [])].filter((code) => !(isSemanticIncomplete(result) && code === 'SEMANTIC_ANALYSIS_INCOMPLETE')),
    [result],
  )
  const docWarnings = useMemo(() => documentWarnings(result), [result])
  const pageWarnings = useMemo(() => documentPageWarnings(result), [result])
  const hasAlerts = hasResultWarningsOrReview(result)
  if (!row && !hasAlerts) return <div className="page-wrap"><EmptyState title="Chưa có kết quả" action={<Button onClick={onNew}>So sánh tài liệu</Button>}>Không có bản ghi alignment để hiển thị.</EmptyState></div>
  return <div className="results-page"><div className="results-toolbar"><div><button className="back-link" onClick={onHome}>← Tổng quan</button><h1>Kết quả phân tích</h1><p className="muted">{result.old_document.source_type === 'PDF_DIGITAL' || result.new_document.source_type === 'PDF_DIGITAL' ? 'PDF kỹ thuật số' : 'Văn bản'} · {result.alignments.length} nút cấu trúc</p></div><div className="toolbar-actions"><Button variant="secondary" onClick={() => downloadHtmlReport(result)}><Download size={16} /> Xuất báo cáo</Button><Button onClick={onNew}><RefreshCw size={16} /> So sánh khác</Button></div></div><SummaryBar result={result} counts={counts} pageWarningCount={pageWarnings.length} docWarningCount={docWarnings.reduce((total, entry) => total + entry.warnings.length, 0)} />{isSemanticIncomplete(result) && <Alert>{incompleteSemanticMessage}</Alert>}{topWarnings.length > 0 && <Alert>Cảnh báo xử lý: {topWarnings.map(reasonLabel).join(' · ')}</Alert>}{docWarnings.length > 0 && <Alert>Cảnh báo tài liệu: {docWarnings.map((entry) => `${entry.side === 'old' ? 'Cũ' : 'Mới'} (${entry.warnings.map(reasonLabel).join(', ')})`).join(' · ')}</Alert>}{pageWarnings.length > 0 && <Alert>Cảnh báo trang tài liệu: {pageWarnings.map((entry) => `${entry.side === 'old' ? 'Cũ' : 'Mới'} trang ${entry.page} (${entry.warnings.map(reasonLabel).join(', ')})`).join(' · ')}</Alert>}{row && <div className="view-switch" role="tablist" aria-label="Chế độ xem"><button role="tab" aria-selected={viewMode === 'split'} className={viewMode === 'split' ? 'active' : ''} onClick={() => setViewMode('split')}>Hai cột</button><button role="tab" aria-selected={viewMode === 'overlay'} className={viewMode === 'overlay' ? 'active' : ''} onClick={() => setViewMode('overlay')}>Hiển thị đè</button></div>}{row && viewMode === 'overlay' ? <OverlayView result={result} /> : row ? <div className="review-grid"><StructuralTree result={result} selected={selected} onSelect={setSelected} /><section className="workspace-card"><div className="mobile-side-tabs"><button className={mobileSide === 'old' ? 'active' : ''} onClick={() => setMobileSide('old')}>Cũ</button><button className={mobileSide === 'new' ? 'active' : ''} onClick={() => setMobileSide('new')}>Mới</button></div><div className="comparison-panes"><DiffPane result={result} row={row} side="old" mobileActive={mobileSide === 'old'} /><div className="pane-divider" aria-hidden="true" /><DiffPane result={result} row={row} side="new" mobileActive={mobileSide === 'new'} /></div><AnalysisPanel result={result} row={row} /></section></div> : <EmptyState title="Không có bản ghi alignment" action={<Button onClick={onNew}>So sánh tài liệu khác</Button>}>Không có nút cấu trúc nào để đối chiếu trực tiếp. Vui lòng kiểm tra các cảnh báo ở trên hoặc xuất báo cáo HTML để lưu bằng chứng review.</EmptyState>}</div>
}

function SummaryBar({ result, counts, pageWarningCount, docWarningCount }: { result: StructuredResult; counts: Record<string, number>; pageWarningCount: number; docWarningCount: number }) {
  const needsReview = hasResultWarningsOrReview(result)
  const statusDetail = result.warnings.length
    ? `${result.warnings.length} cảnh báo từ pipeline`
    : pageWarningCount
      ? `${pageWarningCount} cảnh báo ở mức trang tài liệu`
      : docWarningCount
        ? `${docWarningCount} cảnh báo ở mức tài liệu`
        : isSemanticIncomplete(result)
          ? 'Phân tích tín hiệu chưa hoàn tất do giới hạn xử lý'
          : needsReview
            ? 'Có cảnh báo ở mức tài liệu cần xem lại'
            : 'Các phiên bản đã được xử lý đầy đủ'
  return <div className="summary-bar"><div className="summary-main"><span className="summary-icon"><FileDiff size={18} /></span><div><strong>{needsReview ? 'Có nội dung cần xem lại' : 'Không có cảnh báo review'}</strong><span>{statusDetail}</span></div></div><div className="summary-stats"><SummaryStat label="Thay đổi" value={counts.changed} /><SummaryStat label={isSemanticIncomplete(result) ? 'Semantic chưa đánh giá' : 'Semantic'} value={isSemanticIncomplete(result) ? '—' : counts.semantic} /><SummaryStat label="Cần review" value={counts.review} tone={counts.review ? 'critical' : undefined} /></div></div>
}
function SummaryStat({ label, value, tone }: { label: string; value: number | string; tone?: string }) { return <div className="summary-stat"><span>{label}</span><strong className={tone}>{value}</strong></div> }
function summarize(result: StructuredResult) { return result.alignments.reduce((summary, row) => { if (rowHasVisibleChange(row)) summary.changed += 1; summary.semantic += row.entity_deltas.length; if (row.needs_review) summary.review += 1; return summary }, { changed: 0, semantic: 0, review: 0 }) }
