import { describe, expect, it } from 'vitest'
import { formatEntityValue } from './entityFormat'
import type { Entity } from './types'

function entity(partial: Partial<Entity>): Entity {
  return {
    entity_id: 'e1', signal_type: 'PERCENTAGE', raw_text: '5%', char_start: 0, char_end: 2,
    is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [], ...partial,
  }
}

describe('formatEntityValue', () => {
  it('never shows the machine placeholder NONE for a percentage without period', () => {
    const value = formatEntityValue(entity({ percentage_rate: '5', percentage_period: 'NONE', normalized_value: '5 NONE' }))
    expect(value).toBe('5%')
    expect(value).not.toContain('NONE')
  })

  it('appends a Vietnamese period to periodic percentages', () => {
    expect(formatEntityValue(entity({ percentage_rate: '0.05', percentage_period: 'DAY', normalized_value: '0.05 DAY' }))).toBe('0,05%/ngày')
    expect(formatEntityValue(entity({ percentage_rate: '1.5', percentage_period: 'MONTH' }))).toBe('1,5%/tháng')
  })

  it('renders durations in Vietnamese instead of enum codes', () => {
    expect(formatEntityValue(entity({ signal_type: 'DURATION', raw_text: '30 ngày', duration_value: '30', duration_unit: 'DAY', calendar_type: 'UNSPECIFIED' }))).toBe('30 ngày')
    expect(formatEntityValue(entity({ signal_type: 'DURATION', raw_text: '15 ngày làm việc', duration_value: '15', duration_unit: 'DAY', calendar_type: 'WORKING' }))).toBe('15 ngày làm việc')
    expect(formatEntityValue(entity({ signal_type: 'DURATION', raw_text: '2 tháng', duration_value: '2', duration_unit: 'MONTH', calendar_type: 'CALENDAR' }))).toBe('2 tháng (theo lịch)')
  })

  it('groups money digits the Vietnamese way', () => {
    expect(formatEntityValue(entity({ signal_type: 'MONEY', raw_text: '12.000.000 đồng', money_amount: '12000000', money_currency: 'VND' }))).toBe('12.000.000 VND')
    expect(formatEntityValue(entity({ signal_type: 'MONEY', raw_text: '1.250,5 USD', money_amount: '1250.5', money_currency: 'USD' }))).toBe('1.250,5 USD')
  })

  it('falls back to the source text and handles a missing side', () => {
    expect(formatEntityValue(null)).toBe('—')
    expect(formatEntityValue(entity({ signal_type: 'MODALITY', raw_text: 'phải', normalized_value: null }))).toBe('phải')
  })
})
