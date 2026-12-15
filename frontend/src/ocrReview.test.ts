import { describe, expect, it } from 'vitest'
import { ocrReviewForRow, ocrReviewReasonLabel } from './ocr'
import type { AlignmentRow, StructuredResult } from './types'

describe('ocr_review from the backend', () => {
  const replace = { type: 'replace', old_span: { start: 0, end: 1 }, new_span: { start: 0, end: 1 } }
  const rows = [
    { category: 'MODIFIED', word_changes: [replace] },
    { category: 'MODIFIED', word_changes: [replace] },
  ] as unknown as AlignmentRow[]
  const result = {
    alignments: rows,
    ocr_review: [{ row: 1, change: 0, reason: 'ocr_variant' }],
  } as unknown as StructuredResult

  it('returns only the items of the given row', () => {
    expect(ocrReviewForRow(rows[0], result)).toEqual([])
    expect(ocrReviewForRow(rows[1], result)).toHaveLength(1)
  })

  it('works when the response has no ocr_review', () => {
    expect(ocrReviewForRow(rows[1], { alignments: rows } as unknown as StructuredResult)).toEqual([])
  })

  it('labels both reasons in Vietnamese', () => {
    expect(ocrReviewReasonLabel('ocr_variant')).toMatch(/OCR/)
    expect(ocrReviewReasonLabel('ocr_low_confidence')).toMatch(/tin cậy thấp/)
  })
})
