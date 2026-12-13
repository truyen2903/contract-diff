import { SOURCE_SIDE_LABELS, type ResultSide, type SourcePageEvidence } from '../ocr'
import { OCR_SOURCE_LABELS } from '../ocrWorkspace'
import { reasonLabel } from '../semanticStage'
import { OcrProvenancePill } from './OcrProvenancePill'
import './SourceProvenance.css'

export function SourceProvenance({ side, pages, compact = false }: {
  side: ResultSide
  pages: SourcePageEvidence[] | undefined
  compact?: boolean
}) {
  if (!pages) return null
  const sideLabel = SOURCE_SIDE_LABELS[side]
  const summary = pages.length ? pages.map(({ page, excerpts, fallback }) => {
    const kinds = [...new Set(excerpts.map(({ kind }) => kind))]
    return (
      <span key={page}>
        {' · '}Trang {page}
        {kinds.map((kind) => <span key={kind}>{' · '}<OcrProvenancePill source={kind} /></span>)}
        {(fallback || !kinds.length) && <span>{' · '}<span>Tham chiếu theo trang</span></span>}
      </span>
    )
  }) : ' · Chưa xác định vị trí nguồn'

  const label = <span className={compact ? 'tree-subtitle' : undefined} data-provenance-side={side}>{sideLabel}{summary}</span>
  if (compact) return label
  const details = pages.filter(({ excerpts, warnings, failedWarnings }) => excerpts.length || warnings.length || failedWarnings.length)
  return (
    <div className="source-provenance">
      {label}
      {details.length > 0 && (
        <details>
          <summary aria-label={`Bằng chứng nguồn · ${sideLabel}`}>Bằng chứng nguồn</summary>
          {details.map(({ page, excerpts, warnings, failedWarnings }) => (
            <div key={page}>
              <strong>Trang {page}</strong>
              {excerpts.length > 0 && (
                <ul aria-label="Đoạn văn bản xác định được vị trí trong bản so sánh">
                  {excerpts.map(({ kind, text }, index) => (
                    <li key={index}>{OCR_SOURCE_LABELS[kind]}{' · '}<q style={{ whiteSpace: 'pre-wrap' }}>{text}</q></li>
                  ))}
                </ul>
              )}
              {warnings.length > 0 && (
                <ul aria-label="Cảnh báo theo trang">
                  {warnings.map((warning) => <li key={warning}>{reasonLabel(warning)}</li>)}
                </ul>
              )}
              {failedWarnings.length > 0 && (
                <ul aria-label="Cảnh báo từ lần thử không thành công">
                  {failedWarnings.map((warning) => <li key={warning}>Lần thử không thành công · {reasonLabel(warning)}</li>)}
                </ul>
              )}
            </div>
          ))}
        </details>
      )}
    </div>
  )
}
