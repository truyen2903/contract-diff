import { makeResult } from './fixtures'
import type { Entity, OcrComparisonResult, OcrPageDetail, OcrSideScope } from '../types'

export function scanEvidenceFixture(): OcrComparisonResult {
  const result = makeResult()
  const id = result.old_document.nodes[0].node_id
  const oldText = '😀 10\nKhông'
  const oldRange = { first_page: 4, last_page: 5 }
  const newRange = { first_page: 2, last_page: 2 }
  const scanPage: OcrSideScope['pages'][number] = {
    page: 4, recognition_status: 'PARTIAL', review_status: 'CHECKED_AGAINST_IMAGE',
    recognition_revision: 'r4', review_revision: 'v4', recognition_source: 'OCR',
    provenance_runs: [
      { kind: 'USER_EDITED', span: [0, 4] },
      { kind: 'OCR', span: [5, 10], recognition_span: [5, 10] },
    ],
    critical_spans: [{ kind: 'number', span: [2, 4] }, { kind: 'negation', span: [5, 10] }],
    warning_codes: ['OCR_USER_EDITED', 'OCR_CRITICAL_TOKEN_UNVERIFIED'],
    failed_attempt_warning_codes: ['OCR_PAGE_TIMEOUT_DEGRADED'], excluded_line_ids: [],
    edited_line_count: 1, edits: [{ recognition_span: [0, 4], transcript_span: [0, 4], before: '😀 1O', after: '😀 10' }],
    tables: [],
  }
  const document = (side: 'old' | 'new', page: number, text: string) => ({
    ...result.old_document, side, page_count: 8, nodes: [{
      ...result.old_document.nodes[0], own_text: text, source_segments: [{
        page, own_start: 0, own_end: 10, raw_exact: true,
        raw_start: 0, raw_end: 10, clean_start: 0, clean_end: 10,
      }],
    }],
  })
  const entity: Entity = {
    entity_id: 'e1', signal_type: 'MODALITY', raw_text: 'Không', char_start: 5, char_end: 10,
    is_ambiguous: false, evidence_scope: 'EXPLICIT', source_evidence: [{
      page: 4, clean_start: 5, clean_end: 10, raw_start: 5, raw_end: 10, raw_exact: true, source_node_id: id,
    }],
  }
  return {
    ...result, needs_review: false, scope_notice: 'Chỉ so sánh các trang đã chọn.',
    old_document: document('old', 4, oldText), new_document: document('new', 2, oldText),
    alignments: [{
      ...result.alignments[0], category: 'UNCHANGED', review_priority: 'LOW', needs_review: false,
      word_changes: [], review_reasons: [], old_entities: [entity], entity_deltas: [],
    }],
    scan_ocr: {
      review_required: true, processing_status: 'PARTIAL', transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED',
      old: {
        kind: 'SCAN', physical_page_count: 8, revision: 'scope-old', range: oldRange,
        selection: { first_page: 3, last_page: 6, policy: 'FORCE_OCR', language: 'vie+eng' },
        warning_codes: ['OCR_SCOPE_PARTIAL'], edits_truncated: false, pages: [scanPage, {
          ...scanPage, page: 5, review_status: 'EXCLUDED', recognition_revision: null, review_revision: 'v5',
          recognition_status: null, recognition_source: null, provenance_runs: [], critical_spans: [],
          warning_codes: ['OCR_PAGES_EXCLUDED'], failed_attempt_warning_codes: [], edits: [], edited_line_count: 0,
        }],
      },
      new: {
        kind: 'DIGITAL', physical_page_count: 8, revision: 'scope-new', range: newRange, selection: newRange,
        warning_codes: [], edits_truncated: false, pages: [{
          ...scanPage, page: 2, review_status: null, recognition_revision: null, review_revision: null,
          recognition_status: null, recognition_source: null, critical_spans: [],
          provenance_runs: [{ kind: 'PDF_TEXT', span: [0, 10] }], warning_codes: [],
          failed_attempt_warning_codes: [], edits: [], edited_line_count: 0,
        }],
      },
    },
  }
}

export function scanPageDetail(result: OcrComparisonResult): OcrPageDetail {
  const page = result.scan_ocr.old.pages[0]
  const attempt = { status: 'COMPLETE' as const, error_code: null, warning_codes: [] }
  return {
    state: {
      page: page.page, preview_ready: true, preview_attempts: 1, recognition_attempts: 1,
      last_preview_attempt: attempt, last_recognition_attempt: attempt, recognition_status: page.recognition_status,
      recognition_revision: page.recognition_revision, review_revision: page.review_revision,
      review_status: 'CHECKED_AGAINST_IMAGE', warning_codes: [], failed_attempt_warning_codes: [],
    },
    preview: { page: 4, width_px: 200, height_px: 100, width_pt: 100, height_pt: 50, displayed_pt_to_px: [2, 0, 0, 2, 0, 0] },
    recognition: {
      page: 4, recognition_revision: 'r4', status: 'PARTIAL', requested_language: 'vie+eng', effective_language: 'vie',
      source: 'OCR', text: '😀 1O\nKhông', tables: [], warnings: [], blank_suggested: false, wall_ms: 1,
      lines: [
        { line_id: 'line-1', span: [0, 4], source: 'OCR', box: [10, 5, 60, 10], words: [] },
        { line_id: 'line-2', span: [5, 10], source: 'OCR', box: [10, 20, 60, 25], words: [] },
      ],
    },
    review: {
      recognition_revision: 'r4', review_revision: 'v4', disposition: 'CHECKED_AGAINST_IMAGE',
      text: '😀 10\nKhông', excluded_line_ids: [], provenance_runs: page.provenance_runs,
      critical_spans: page.critical_spans, warning_codes: [], failed_attempt_warning_codes: [],
    },
  }
}
