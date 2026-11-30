import type { Entity } from './types'

// The backend's normalized_value is a comparison key ("5 NONE", "30 DAY UNSPECIFIED"), not display text.
const UNIT: Record<string, string> = { HOUR: 'giờ', DAY: 'ngày', WEEK: 'tuần', MONTH: 'tháng', YEAR: 'năm' }
const PERIOD: Record<string, string> = { DAY: '/ngày', MONTH: '/tháng', YEAR: '/năm' }
const CALENDAR: Record<string, string> = { WORKING: ' làm việc', CALENDAR: ' (theo lịch)' }

/** Decimal string from the API ("1250.5") → Vietnamese notation ("1.250,5"). */
function vnNumber(value: string): string {
  const [whole, fraction] = value.split('.')
  const sign = whole.startsWith('-') ? '-' : ''
  const digits = whole.replace('-', '').replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return sign + digits + (fraction ? ',' + fraction : '')
}

export function formatEntityValue(entity: Entity | null): string {
  if (!entity) return '—'
  if (entity.signal_type === 'MONEY' && entity.money_amount && entity.money_currency) {
    return `${vnNumber(entity.money_amount)} ${entity.money_currency}`
  }
  if (entity.signal_type === 'PERCENTAGE' && entity.percentage_rate) {
    return `${vnNumber(entity.percentage_rate)}%${PERIOD[entity.percentage_period ?? ''] ?? ''}`
  }
  if (entity.signal_type === 'DURATION' && entity.duration_value) {
    const unit = UNIT[entity.duration_unit ?? ''] ?? ''
    return `${vnNumber(entity.duration_value)} ${unit}${CALENDAR[entity.calendar_type ?? ''] ?? ''}`.trim()
  }
  if (entity.signal_type === 'DATE' && entity.date_iso) return entity.date_iso
  return entity.raw_text || entity.normalized_value || '—'
}
