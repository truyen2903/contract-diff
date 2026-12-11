import { OCR_LABEL, OCR_RELIABILITY_WARNING } from '../ocr'
import { Badge } from './ui'

export function OcrBadge() {
  return <Badge tone="warning" className="ocr-badge" title={OCR_RELIABILITY_WARNING}>{OCR_LABEL}</Badge>
}
