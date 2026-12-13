export type NodeType = 'PREAMBLE' | 'PARAGRAPH' | 'ARTICLE' | 'CLAUSE' | 'SIGNATURE' | 'TABLE'
export type ChangeCategory = 'ADDED' | 'DELETED' | 'UNCHANGED' | 'MODIFIED' | 'MOVED' | 'MOVED_AND_MODIFIED' | 'RENUMBERED'
export type ChangeType =
  | 'ADDED'
  | 'DELETED'
  | 'CONTENT_MODIFIED'
  | 'RENUMBERED'
  | 'LABEL_CHANGED'
  | 'MOVED'
  | 'PARENT_CHANGED'
  | 'FORMAT_CHANGED'
  | 'SPLIT'
  | 'MERGED'
  | 'RESTRUCTURED'
export type ReviewPriority = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' | 'UNASSESSED'

export type SemanticStage =
  | { status: 'COMPLETE'; error: null }
  | { status: 'INCOMPLETE_BUDGET'; error: { error_code: 'ALIGNMENT_BUDGET_EXCEEDED' | 'RESULT_TOO_LARGE'; detail: string } }

export interface SourceSegment {
  page: number
  own_start: number
  own_end: number
  clean_start: number
  clean_end: number
  raw_start: number
  raw_end: number
  raw_exact: boolean
}

export interface Span { start: number; end: number }

export interface LayoutBox {
  page: number
  x0: number
  top: number
  x1: number
  bottom: number
}

export interface PageDimensions {
  page_number: number
  width: number
  height: number
  rotation: number
  x0?: number
  top?: number
}

export interface TableGridCell {
  col_index: number
  span: Span
  continuation_spans?: Span[]
}

export interface TableGridRow {
  row_index: number
  span: Span
  cells: TableGridCell[]
}

export interface TableGrid {
  delimiter: 'PIPE' | 'TAB' | 'PDF_GEOMETRY'
  span: Span
  col_count: number
  rows: TableGridRow[]
}

export interface CompactNode {
  node_id: string
  node_type: NodeType
  parent_id: string | null
  own_text: string
  section_context: string | null
  number_label: string | null
  title: string | null
  warnings: string[]
  body_offset: number
  raw_offsets_exact: boolean
  source_segments: SourceSegment[]
  number_span?: Span | null
  label_span?: Span | null
  heading_span?: Span | null
  body_span?: Span | null
  layout_bbox?: LayoutBox | null
  layout_boxes?: LayoutBox[]
  table_grids?: TableGrid[]
}

export interface OCRWordOut {
  text: string
  x0: number
  top: number
  x1: number
  bottom: number
  conf?: number | null
  source: 'PDF_TEXT' | 'OCR'
  critical?: 'money' | 'number' | 'date' | 'percent' | 'negation' | null
}

export interface OCRLineOut {
  page: number
  line_index: number
  text: string
  x0: number
  top: number
  x1: number
  bottom: number
  source: 'PDF_TEXT' | 'OCR'
  conf?: number | null
  min_conf?: number | null
  words?: OCRWordOut[]
}

export interface OCREvidence {
  page: number
  x0: number
  top: number
  x1: number
  bottom: number
  text?: string | null
  critical?: 'money' | 'number' | 'date' | 'percent' | 'negation' | 'table_cell' | null
  conf?: number | null
  warning: string
  line_index?: number | null
  raw_start?: number | null
  raw_end?: number | null
  node_id?: string | null
}

export interface OCRSummary {
  processing_status: 'COMPLETE' | 'INCOMPLETE' | 'FAILED'
  old_pages: number[]
  new_pages: number[]
  old_low_quality_pages?: number[]
  new_low_quality_pages?: number[]
  review_required: true
}

export interface CompactDocument {
  side: 'old' | 'new'
  source_type: 'PLAIN_TEXT' | 'PDF_DIGITAL'
  page_count: number
  page_dimensions?: PageDimensions[]
  page_warnings: { page_number: number; warnings: string[] }[]
  warnings: string[]
  needs_review: boolean
  nodes: CompactNode[]
  ocr_pages?: number[]
  ocr_lines?: OCRLineOut[]
  ocr_evidence?: OCREvidence[]
}

export interface WordChange {
  type: 'insert' | 'delete' | 'replace'
  old_span: Span | null
  new_span: Span | null
  old_anchor?: number | null
  new_anchor?: number | null
}

export interface LabelChange {
  old_label: string | null
  new_label: string | null
  old_canonical: string | null
  new_canonical: string | null
  old_span: Span | null
  new_span: Span | null
  kind: 'RENUMBERED' | 'ADDED' | 'DELETED'
}

export interface EntityEvidence {
  page: number
  clean_start: number
  clean_end: number
  raw_start: number
  raw_end: number
  raw_exact: boolean
  source_node_id: string | null
}

export interface Entity {
  entity_id: string
  signal_type: 'MONEY' | 'DATE' | 'DURATION' | 'PERCENTAGE' | 'MODALITY' | 'CROSS_REF'
  raw_text: string
  char_start: number
  char_end: number
  normalized_value?: string | null
  money_amount?: string | null
  money_currency?: string | null
  duration_value?: string | null
  duration_unit?: string | null
  calendar_type?: 'CALENDAR' | 'WORKING' | 'UNSPECIFIED' | null
  date_iso?: string | null
  percentage_rate?: string | null
  percentage_period?: string | null
  modality_group?: string | null
  cross_ref_target?: string | null
  is_ambiguous: boolean
  ambiguity_reason?: string | null
  evidence_scope: 'EXPLICIT' | 'INHERITED' | 'UNRESOLVED'
  source_evidence: EntityEvidence[]
}

export interface EntityDelta {
  signal_type: 'MONEY_CHANGE' | 'DATE_DURATION_CHANGE' | 'PERCENTAGE_CHANGE' | 'MODALITY_SIGNAL_CHANGE' | 'CROSS_REF_CHANGE' | 'TEXT_EDIT' | 'FORMATTING_ONLY' | 'INTERNAL_CROSS_REFERENCE_RISK'
  old_entity: Entity | null
  new_entity: Entity | null
  is_value_changed: boolean
  summary: string
  pairing_status: 'PAIRED' | 'ADDED' | 'DELETED' | 'AMBIGUOUS' | 'ORDER_CHANGED'
}

export interface Candidate { candidate_side: 'old' | 'new'; node_id: string; score: number }

export interface RelationMember {
  side: 'old' | 'new'
  node_id: string
  role: 'PRIMARY' | 'SOURCE' | 'TARGET' | 'PART' | 'PARAGRAPH_UNIT'
  span?: Span | null
  label_change?: LabelChange | null
}

export interface EvidenceRef {
  side: 'old' | 'new'
  node_id: string
  span?: Span | null
  kind: string
  paired_with_index?: number | null
}

export interface NodeRelation {
  relation_id: string
  relation_type: 'ONE_TO_MANY_SPLIT' | 'MANY_TO_ONE_MERGE' | 'MANY_TO_MANY_RESTRUCTURE' | 'CROSS_TYPE_MATCH' | 'PARAGRAPH_MOVE' | 'TABLE_ROW_MOVE'
  members: RelationMember[]
  evidence: EvidenceRef[]
  confidence: number
  warnings: string[]
  needs_review: boolean
  review_priority: ReviewPriority
  review_reasons: string[]
  evidence_basis?: string | null
}

export interface RoutingDecision {
  scope: string
  route_class: 'EXACT_FAST_PATH' | 'CERTIFIED_SHORTCUT' | 'FULL_STRUCTURED' | 'HEURISTIC_ROUTE' | 'BUDGET_LIMITED'
  stage1_strategy: 'EXACT_MATCH' | 'TABLE_DIFF' | 'STRUCTURED_DIFF' | 'TEXT_DIFF'
  stage2_actions: string[]
  reason: string
  old_node_ids: string[]
  new_node_ids: string[]
}

export interface RoutingMetadata {
  processing_status: 'COMPLETE' | 'PARTIAL'
  decisions: RoutingDecision[]
  limitations: string[]
}

export type TableStatus = 'COMPLETE' | 'INCOMPLETE_BUDGET' | 'REFUSED_IRREGULAR'

export interface TableColumnMapping {
  old_col: number | null
  new_col: number | null
  old_header: string | null
  new_header: string | null
  status: 'MATCHED' | 'MOVED' | 'ADDED' | 'DELETED'
}

export interface TableCellDiff {
  col_index_old: number | null
  col_index_new: number | null
  column_header: string | null
  old_span: Span | null
  new_span: Span | null
  old_continuation_spans?: Span[]
  new_continuation_spans?: Span[]
  word_changes: WordChange[]
  entity_deltas: EntityDelta[]
  review_priority: ReviewPriority
  warnings: string[]
  needs_review: boolean
}

export interface TableRowDiff {
  row_key: string | null
  old_row_index: number | null
  new_row_index: number | null
  old_row_span: Span | null
  new_row_span: Span | null
  status: 'UNCHANGED' | 'MODIFIED' | 'MOVED' | 'MOVED_AND_MODIFIED' | 'ADDED' | 'DELETED'
  review_priority: ReviewPriority
  cell_diffs: TableCellDiff[]
  warnings: string[]
  needs_review: boolean
}

export interface TableDiffResult {
  table_index: number
  new_table_index?: number | null
  new_node_id?: string | null
  table_status: TableStatus
  has_header: boolean
  key_columns: number[]
  columns: TableColumnMapping[]
  rows: TableRowDiff[]
  review_priority: ReviewPriority
  warnings: string[]
  needs_review: boolean
}

export interface MovedTextLink {
  from_node_id: string
  to_node_id: string
  similarity: number
  from_start?: number | null
  from_end?: number | null
  to_start?: number | null
  to_end?: number | null
}

export interface AlignmentRow {
  old_node_id: string | null
  new_node_id: string | null
  node_type: NodeType
  category: ChangeCategory
  alignment_stage: string
  parent_status: 'SAME' | 'CHANGED' | 'UNKNOWN' | null
  parent_changed: boolean | null
  similarity_score: number
  alignment_confidence: number
  second_best_gap: number
  alternative_candidates: Candidate[]
  warnings: string[]
  needs_review: boolean
  word_changes: WordChange[]
  old_entities: Entity[]
  new_entities: Entity[]
  entity_deltas: EntityDelta[]
  semantic_signals: EntityDelta['signal_type'][]
  review_priority: ReviewPriority
  review_reasons: string[]
  change_types?: ChangeType[]
  label_change?: LabelChange | null
  relation_ids?: string[]
  table_diffs?: TableDiffResult[]
  moved_text?: MovedTextLink[]
  cross_type_match?: boolean
  new_node_type?: NodeType | null
  evidence_basis?: string | null
}

export interface StructuredResult {
  old_document: CompactDocument
  new_document: CompactDocument
  alignments: AlignmentRow[]
  config: Record<string, unknown>
  warnings: string[]
  needs_review: boolean
  b3_schema_version: string
  entity_rules_version: string
  priority_rules_version: string
  semantic_stage?: SemanticStage
  relations?: NodeRelation[]
  routing_metadata?: RoutingMetadata | null
  ocr?: OCRSummary | null
  scope_notice?: string | null
  scan_ocr?: OcrScanResult
}

export type OcrDocumentKind = 'SCAN' | 'DIGITAL'
export type OcrLanguage = 'vie' | 'eng' | 'vie+eng'
export type OcrPolicy = 'FORCE_OCR' | 'AUTO_MIXED'

export interface OcrPageRange {
  first_page: number
  last_page: number
}

export interface OcrScanSelection extends OcrPageRange {
  language: OcrLanguage
  policy: OcrPolicy
}

export type OcrSelection = OcrScanSelection | OcrPageRange | null
export type OcrPageStage = 'PREVIEW' | 'RECOGNIZE'
export type OcrTerminalStatus = 'COMPLETE' | 'PARTIAL' | 'FAILED' | 'CANCELLED'
export type OcrAttemptStatus = 'PENDING' | 'RUNNING' | OcrTerminalStatus
export type OcrDisposition = 'UNREVIEWED' | 'CHECKED_AGAINST_IMAGE' | 'CONFIRMED_BLANK' | 'EXCLUDED'

export interface OcrOperation {
  operation_id: string
  stage: OcrPageStage | 'COMPARE'
  page: number | null
}

export interface OcrAttempt {
  status: OcrAttemptStatus
  error_code: string | null
  warning_codes: string[]
}

export interface OcrPageState {
  page: number
  preview_ready: boolean
  preview_attempts: number
  recognition_attempts: number
  last_preview_attempt: OcrAttempt
  last_recognition_attempt: OcrAttempt
  recognition_status: OcrTerminalStatus | null
  recognition_revision: string | null
  review_revision: string | null
  review_status: OcrDisposition
  warning_codes: string[]
  failed_attempt_warning_codes: string[]
}

export interface OcrSession {
  session_id: string
  kind: OcrDocumentKind
  filename: string
  page_count: number
  revision: string
  selection: OcrSelection
  expires_at: string
  active: OcrOperation | null
  pages: OcrPageState[]
}

export interface OcrSessionCreated {
  session_token: string
  session: OcrSession
}

export interface OcrPreview {
  page: number
  width_px: number
  height_px: number
  width_pt: number
  height_pt: number
  displayed_pt_to_px: [number, number, number, number, number, number]
}

export type OcrSpan = [number, number]
export type OcrBox = [number, number, number, number]
export type OcrSource = 'PDF_TEXT' | 'OCR'
export type OcrProvenance = OcrSource | 'USER_EDITED'
export type OcrCriticalKind = 'money' | 'date' | 'number' | 'percent' | 'negation'

export interface OcrRecognition {
  page: number
  recognition_revision: string
  status: OcrTerminalStatus
  requested_language: OcrLanguage
  effective_language: OcrLanguage | null
  source: OcrSource | null
  text: string
  lines: {
    line_id: string
    span: OcrSpan
    source: OcrSource
    box: OcrBox | null
    words: {
      word_id: string
      span: OcrSpan
      box: OcrBox | null
      confidence: number | null
      critical: OcrCriticalKind | null
      readings: string[]
    }[]
  }[]
  tables: {
    table_id: string
    box: OcrBox | null
    line_ids: string[]
    rows: { spans: OcrSpan[]; box: OcrBox | null }[][]
    assessment: 'CANDIDATE' | 'UNRESOLVED'
  }[]
  warnings: { code: string; detail: string; line_id?: string; word_id?: string; span?: OcrSpan; box?: OcrBox }[]
  blank_suggested: boolean
  wall_ms: number
}

export interface OcrCancelResult {
  status: 'CANCEL_REQUESTED' | 'TERMINAL'
}

export interface OcrProvenanceRun {
  span: OcrSpan
  kind: OcrProvenance
  recognition_span?: OcrSpan | null
}

export interface OcrCriticalSpan { span: OcrSpan; kind: OcrCriticalKind }

interface OcrReviewContent {
  recognition_revision: string | null
  disposition: OcrDisposition
  text: string
  excluded_line_ids: string[]
}

export interface OcrReviewWrite extends OcrReviewContent {
  expected_review_revision: string | null
}

export interface OcrReview extends OcrReviewContent {
  review_revision: string
  provenance_runs: OcrProvenanceRun[]
  critical_spans: OcrCriticalSpan[]
  warning_codes: string[]
  failed_attempt_warning_codes: string[]
}

export interface OcrPageDetail {
  state: OcrPageState
  preview: OcrPreview | null
  recognition: OcrRecognition | null
  review: OcrReview | null
}

export interface OcrReviewResult { review: OcrReview; revision: string }

export interface OcrSessionRef {
  session_id: string
  revision: string
  range?: OcrPageRange
}

interface OcrComparedPage {
  page: number
  review_status: OcrDisposition | null
  recognition_status: OcrTerminalStatus | null
  recognition_revision: string | null
  review_revision: string | null
  recognition_source: OcrSource | null
  provenance_runs: OcrProvenanceRun[]
  critical_spans: OcrCriticalSpan[]
  warning_codes: string[]
  failed_attempt_warning_codes: string[]
  excluded_line_ids: string[]
  edited_line_count: number
  edits: { recognition_span: OcrSpan | null; transcript_span: OcrSpan | null; before: string; after: string }[]
  tables: {
    table_id: string
    assessment: 'STRUCTURED' | 'UNASSESSED'
    row_count: number | null
    column_count: number | null
    warning_codes: string[]
    transcript_spans: OcrSpan[]
    node_id: string | null
    table_index: number | null
  }[]
}

export interface OcrSideScope {
  kind: OcrDocumentKind
  physical_page_count: number
  revision: string
  selection: OcrPageRange | OcrScanSelection
  range: OcrPageRange
  pages: OcrComparedPage[]
  warning_codes: string[]
  edits_truncated: boolean
}

export interface OcrScanResult {
  review_required: true
  processing_status: 'COMPLETE' | 'PARTIAL' | 'INCOMPLETE'
  transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED'
  old: OcrSideScope
  new: OcrSideScope
}

export interface OcrComparisonResult extends StructuredResult {
  scan_ocr: OcrScanResult
}
