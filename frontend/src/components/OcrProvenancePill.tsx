import { OCR_SOURCE_LABELS } from '../ocrWorkspace'
import type { OcrProvenance } from '../types'
import { Badge } from './ui'

export function OcrProvenancePill({ source }: { source: OcrProvenance }) {
  return <Badge tone={source === 'OCR' ? 'warning' : 'neutral'}>{OCR_SOURCE_LABELS[source]}</Badge>
}
