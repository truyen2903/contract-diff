import { rowHasVisibleChange } from './evidence'
import type { AlignmentRow, ChangeCategory, ChangeType, CompactNode, EntityDelta, NodeRelation, NodeType, ReviewPriority, StructuredResult, TableDiffResult } from './types'

export const tableParseBudgetWarning = /^TABLE_PARSE_BUDGET_EXCEEDED:([1-9][0-9]*)$/
const digitalImagePagesWarning = /^DIGITAL_IMAGE_PAGES:(?:old=(\d+(?:,\d+)*)(?:;new=(\d+(?:,\d+)*))?|new=(\d+(?:,\d+)*))$/
const ocrSidePagesWarning = /^(OCR_PAGES|OCR_FAILED_PAGES|OCR_LOW_CONFIDENCE):(?:old=(\d+(?:,\d+)*)(?:;new=(\d+(?:,\d+)*))?|new=(\d+(?:,\d+)*))$/

export const incompleteSemanticMessage = 'Phân tích tín hiệu chưa hoàn tất do giới hạn xử lý. Kết quả thay đổi văn bản vẫn đầy đủ.'

export function isSemanticIncomplete(result: StructuredResult): boolean {
  return result.semantic_stage?.status === 'INCOMPLETE_BUDGET'
}

export function priorityLabel(priority: ReviewPriority): string {
  switch (priority) {
    case 'CRITICAL': return 'Nghiêm trọng'
    case 'HIGH': return 'Cao'
    case 'MEDIUM': return 'Trung bình'
    case 'LOW': return 'Thấp'
    case 'UNASSESSED': return 'Chưa đánh giá'
  }
}

export function nodeTypeLabel(nodeType: NodeType): string {
  switch (nodeType) {
    case 'PREAMBLE': return 'Phần mở đầu'
    case 'PARAGRAPH': return 'Đoạn văn'
    case 'ARTICLE': return 'Điều'
    case 'CLAUSE': return 'Khoản'
    case 'SIGNATURE': return 'Phần chữ ký'
    case 'TABLE': return 'Bảng'
  }
}

export function categoryLabel(category: ChangeCategory): string {
  switch (category) {
    case 'ADDED': return 'Đã thêm'
    case 'DELETED': return 'Đã xóa'
    case 'MODIFIED': return 'Đã sửa'
    case 'UNCHANGED': return 'Không đổi'
    case 'MOVED': return 'Đã chuyển'
    case 'MOVED_AND_MODIFIED': return 'Đã chuyển và sửa'
    case 'RENUMBERED': return 'Đánh số lại'
    case 'UNCOMPARED': return UNCOMPARED_LABEL
  }
}

export const UNCOMPARED_LABEL = 'Chưa so sánh được'

function sideName(side: 'old' | 'new'): string {
  return side === 'old' ? 'bản cũ' : 'bản mới'
}

/** "Chưa so sánh được (trang OCR lỗi, bản mới trang 2)" — CONTRACT §3. */
export function uncomparedRowLabel(row: Pick<AlignmentRow, 'category' | 'uncompared'>): string {
  const info = row.uncompared
  if (!info) return UNCOMPARED_LABEL
  const pages = [...new Set(info.pages)].sort((a, b) => a - b)
  const where = pages.length > 0
    ? `${sideName(info.failed_side)} trang ${pages.join(', ')}`
    : sideName(info.failed_side)
  return `${UNCOMPARED_LABEL} (trang OCR lỗi, ${where})`
}

/** Row label used everywhere a category is shown for one row (tree, report, detail). */
export function rowCategoryLabel(row: Pick<AlignmentRow, 'category' | 'uncompared'>): string {
  return row.category === 'UNCOMPARED' ? uncomparedRowLabel(row) : categoryLabel(row.category)
}

export function isUncomparedRow(row: Pick<AlignmentRow, 'category'>): boolean {
  return row.category === 'UNCOMPARED'
}

const ocrUnavailableWarning = /^OCR_UNAVAILABLE:(old|new)$/

/** Sides for which OCR could not run at all (document or top-level `OCR_UNAVAILABLE:X`). */
export function ocrUnavailableSides(result: Pick<StructuredResult, 'warnings' | 'old_document' | 'new_document'>): ('old' | 'new')[] {
  const sides = new Set<'old' | 'new'>()
  for (const code of [
    ...(result.warnings ?? []),
    ...(result.old_document.warnings ?? []),
    ...(result.new_document.warnings ?? []),
  ]) {
    const match = ocrUnavailableWarning.exec(code)
    if (match) sides.add(match[1] as 'old' | 'new')
  }
  return (['old', 'new'] as const).filter((side) => sides.has(side))
}

export function ocrUnavailableMessage(side: 'old' | 'new'): string {
  return `Chưa nhận dạng được chữ cho ${sideName(side)}. Kết quả chưa so sánh phần này.`
}

/** Backend OCR messages must never say "quá 0 giây" (CONTRACT §1); older runs did. */
export function sanitizeOcrMessage(message: string | null | undefined): string | undefined {
  if (!message) return undefined
  return message.replace(/quá\s+0(?:[.,]0+)?\s*giây/giu, 'quá giới hạn thời gian')
}

export function categorySymbol(category: ChangeCategory): string {
  switch (category) {
    case 'ADDED': return '+'
    case 'DELETED': return '−'
    case 'MODIFIED': return '~'
    case 'UNCHANGED': return '='
    case 'MOVED': return '↪'
    case 'MOVED_AND_MODIFIED': return '↪~'
    case 'RENUMBERED': return '#'
    case 'UNCOMPARED': return '?'
  }
}

export function changeTypeLabel(changeType: ChangeType): string {
  switch (changeType) {
    case 'ADDED': return 'Đã thêm'
    case 'DELETED': return 'Đã xóa'
    case 'CONTENT_MODIFIED': return 'Sửa nội dung'
    case 'RENUMBERED': return 'Đánh số lại'
    case 'LABEL_CHANGED': return 'Đổi nhãn'
    case 'MOVED': return 'Đã chuyển'
    case 'PARENT_CHANGED': return 'Đổi điều cha'
    case 'FORMAT_CHANGED': return 'Thay đổi định dạng'
    case 'SPLIT': return 'Tách điều khoản'
    case 'MERGED': return 'Gộp điều khoản'
    case 'RESTRUCTURED': return 'Tái cấu trúc'
  }
}

export function signalLabel(signal: EntityDelta['signal_type'] | string): string {
  switch (signal) {
    case 'MONEY_CHANGE': return 'Thay đổi số tiền'
    case 'DATE_DURATION_CHANGE': return 'Thay đổi ngày / thời hạn'
    case 'PERCENTAGE_CHANGE': return 'Thay đổi tỷ lệ %'
    case 'MODALITY_SIGNAL_CHANGE': return 'Thay đổi nghĩa vụ / quyền hạn'
    case 'CROSS_REF_CHANGE': return 'Thay đổi dẫn chiếu'
    case 'TEXT_EDIT': return 'Chỉnh sửa câu chữ'
    case 'FORMATTING_ONLY': return 'Chỉ đổi định dạng'
    case 'INTERNAL_CROSS_REFERENCE_RISK': return 'Rủi ro dẫn chiếu nội bộ'
    default: return signal
  }
}

const DELTA_SUMMARY_STATUS: Record<string, string> = {
  CHANGED: 'Thay đổi',
  ADDED: 'Thêm mới',
  DELETED: 'Đã xóa',
  FORMATTING_ONLY: 'Chỉ đổi định dạng',
  AMBIGUOUS: 'Cần đối chiếu',
  ORDER_CHANGED: 'Đổi thứ tự',
}

export function formatDeltaSummary(summary: string): string {
  if (!summary) return ''
  const match = /^(CHANGED|ADDED|DELETED|FORMATTING_ONLY|AMBIGUOUS|ORDER_CHANGED):\s*(.*)$/su.exec(summary)
  if (!match) return summary
  const statusText = DELTA_SUMMARY_STATUS[match[1]] ?? match[1]
  const body = match[2]
    .replace(/<deleted>/g, '—')
    .replace(/<added>/g, '—')
    .replace(/\s*->\s*/g, ' → ')
  return `${statusText}: ${body}`
}

export function ambiguityLabel(reason: string | null | undefined): string {
  switch (reason) {
    case 'NUMERIC_SPELLED_CONFLICT': return 'Số viết bằng chữ không khớp số học'
    case 'INVALID_DATE': return 'Ngày tháng không hợp lệ'
    case 'RELATIVE_REFERENCE': return 'Dẫn chiếu tương đối chưa rõ đích'
    case 'GROUPING_SEPARATOR_AMBIGUOUS': return 'Dấu phân cách số chưa rõ ràng'
    case 'RANGE_NUMBER': return 'Khoảng giá trị cần kiểm tra'
    case 'UNPARSEABLE_NUMBER': return 'Số liệu chưa chuẩn hóa được'
    default: return reason || 'Giá trị mơ hồ'
  }
}

export function relationTypeLabel(relationType: NodeRelation['relation_type']): string {
  switch (relationType) {
    case 'ONE_TO_MANY_SPLIT': return 'Tách điều khoản'
    case 'MANY_TO_ONE_MERGE': return 'Gộp điều khoản'
    case 'MANY_TO_MANY_RESTRUCTURE': return 'Tái cấu trúc điều khoản'
    case 'CROSS_TYPE_MATCH': return 'Đối chiếu khác cấp cấu trúc'
    case 'PARAGRAPH_MOVE': return 'Di chuyển đoạn văn'
    case 'TABLE_ROW_MOVE': return 'Di chuyển hàng bảng'
  }
}

function formatNumberHeading(label: string, nodeType: NodeType): string {
  if (nodeType === 'CLAUSE' && !/^(?:khoản|điều|mục|phụ lục|chương|phần|bảng)\b/iu.test(label.trim())) {
    return `Khoản ${label}`
  }
  return label
}

export function treeNodeLabels(
  row: AlignmentRow,
  index: number,
  oldNode: CompactNode | null,
  newNode: CompactNode | null,
): { heading: string; description: string } {
  const typeText = nodeTypeLabel(row.node_type)
  const primary = oldNode ?? newNode
  let heading: string
  if (row.label_change?.old_label && row.label_change?.new_label && row.label_change.old_label !== row.label_change.new_label) {
    heading = `${formatNumberHeading(row.label_change.old_label, row.node_type)} → ${row.label_change.new_label}`
  } else if (primary?.number_label) {
    heading = formatNumberHeading(primary.number_label, row.node_type)
  } else if (primary?.title) {
    heading = primary.title
  } else if (primary?.section_context) {
    heading = primary.section_context
  } else {
    heading = typeText
  }

  const entityPreview = row.old_entities[0]?.raw_text ?? row.new_entities[0]?.raw_text
  let description: string
  if (primary?.title && primary.title !== heading) {
    description = primary.title
  } else if (entityPreview) {
    description = entityPreview
  } else if (primary?.section_context && primary.section_context !== heading) {
    description = primary.section_context
  } else if (primary?.own_text) {
    const raw = primary.own_text.replace(/\s+/g, ' ').trim()
    const stripped = primary.number_label && raw.startsWith(primary.number_label)
      ? raw.slice(primary.number_label.length).replace(/^[\s.:;)-]+/, '')
      : raw
    const text = stripped || raw
    description = text.length > 72 ? `${text.slice(0, 72).trimEnd()}…` : text
  } else {
    description = `${typeText} ${index + 1}`
  }

  return { heading, description }
}

export function reasonLabel(reason: string): string {
  return formatReasonLabel(reason)
}

function formatReasonLabel(reason: string): string {
  const skippedTables = tableParseBudgetWarning.exec(reason)
  if (skippedTables) return `Không phân tích cấu trúc ${skippedTables[1]} bảng do vượt giới hạn xử lý`
  const imagePages = digitalImagePagesWarning.exec(reason)
  if (imagePages) {
    const oldCsv = imagePages[1]
    const newCsv = imagePages[2] ?? imagePages[3]
    const parts: string[] = []
    if (oldCsv) parts.push(`Cũ: trang ${oldCsv.split(',').join(', ')}`)
    if (newCsv) parts.push(`Mới: trang ${newCsv.split(',').join(', ')}`)
    return `Trang có hình ảnh: hãy xem lại trên bản gốc (${parts.join('; ')})`
  }
  const ocrPagesMatch = ocrSidePagesWarning.exec(reason)
  if (ocrPagesMatch) {
    const kind = ocrPagesMatch[1]
    const oldCsv = ocrPagesMatch[2]
    const newCsv = ocrPagesMatch[3] ?? ocrPagesMatch[4]
    const parts: string[] = []
    if (oldCsv) parts.push(`bản cũ trang ${oldCsv.split(',').join(', ')}`)
    if (newCsv) parts.push(`bản mới trang ${newCsv.split(',').join(', ')}`)
    const where = parts.join('; ')
    if (kind === 'OCR_PAGES') return `Chữ được nhận dạng bằng OCR: ${where}.`
    if (kind === 'OCR_FAILED_PAGES') return `Không nhận dạng được chữ: ${where}.`
    return `Chữ OCR độ tin cậy thấp, cần đối chiếu bản gốc: ${where}.`
  }
  const unavailable = ocrUnavailableWarning.exec(reason)
  if (unavailable) return ocrUnavailableMessage(unavailable[1] as 'old' | 'new')
  switch (reason) {
    case 'OCR_PAGE_UNCOMPARED': return 'Chưa so sánh được vì trang tương ứng ở bản kia OCR lỗi'
    case 'OCR_UNAVAILABLE': return 'Chưa nhận dạng được chữ cho một bản. Kết quả chưa so sánh phần này.'
    case 'SEMANTIC_ANALYSIS_INCOMPLETE': return 'Phân tích tín hiệu chưa hoàn tất'
    case 'ALIGNMENT_ANALYSIS_INCOMPLETE': return 'Căn chỉnh điều khoản chưa hoàn tất, cần kiểm tra thủ công'
    case 'UNEXPLAINED_NUMBER_CHANGE': return 'Số liệu thay đổi chưa được giải thích'
    case 'UNEXPLAINED_NEGATION_CHANGE': return 'Từ phủ định thay đổi chưa được giải thích'
    case 'NEGATION_CHANGE': return 'Phủ định trong điều khoản thay đổi'
    case 'UNEXPLAINED_AMOUNT_CHANGE': return 'Số liệu gần cụm từ chỉ khoản tiền cần kiểm tra'
    case 'ANTONYM_CHANGE': return 'Điều kiện chuyển sang nghĩa đối lập'
    case 'PARTY_SWAP': return 'Hai bên đổi vai trò trong điều khoản'
    case 'DATE_OR_DURATION_CHANGE': return 'Thay đổi ngày hoặc thời hạn'
    case 'INTERNAL_CROSS_REFERENCE_RISK': return 'Rủi ro dẫn chiếu nội bộ'
    case 'CROSS_REFERENCE_TARGET_RENUMBERED': return 'Đích dẫn chiếu đã được đánh số lại'
    case 'UNRESOLVED_CROSS_REFERENCE': return 'Dẫn chiếu chưa xác định rõ đích'
    case 'AMBIGUOUS_ENTITY': return 'Giá trị thực thể mơ hồ cần kiểm tra'
    case 'AMBIGUOUS_CLAUSE_ALIGNMENT': return 'Căn chỉnh điều khoản cần kiểm tra'
    case 'CRITICAL_PRIORITY_CHANGE': return 'Thay đổi mức nghiêm trọng'
    case 'PARENT_CHANGE_REQUIRES_REVIEW': return 'Khoản chuyển sang điều khác'
    case 'TABLE_REQUIRES_MANUAL_REVIEW': return 'Bảng cần kiểm tra thủ công'
    case 'COLUMN_ALIGNMENT_AMBIGUOUS': return 'Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra'
    case 'TABLE_GRID_TOO_LARGE': return 'Bảng quá lớn vượt giới hạn phân tích cấu trúc'
    case 'IRREGULAR_TABLE_STRUCTURE': return 'Cấu trúc bảng không đều cần kiểm tra thủ công'
    case 'TABLE_BUDGET_EXCEEDED': return 'Phân tích bảng vượt giới hạn xử lý, cần kiểm tra thủ công'
    case 'TABLE_PARSE_BUDGET_EXCEEDED': return 'Không phân tích cấu trúc một số bảng do vượt giới hạn xử lý'
    case 'DIFF_SEGMENT_APPROXIMATED': return 'Đoạn so sánh quá lớn đã được gom khối xấp xỉ'
    case 'PARAGRAPH_MOVE_DETECTED': return 'Đoạn văn bị thay đổi vị trí trong cùng điều khoản'
    case 'CROSS_TYPE_ALIGNMENT': return 'Khớp điều khoản khác loại cấu trúc cần kiểm tra'
    case 'SPLIT_RESTRUCTURE_REVIEW': return 'Điều khoản bị tách hoặc gộp cần kiểm tra'
    case 'COMPLEX_RESTRUCTURING': return 'Tái cấu trúc nhiều điều khoản cần kiểm tra thủ công'
    case 'RECOVERY_BUDGET_EXCEEDED': return 'Phục hồi quan hệ dừng sớm do giới hạn xử lý'
    case 'CROSS_ARTICLE_CLAUSE_MOVE': return 'Khoản di chuyển sang điều khác'
    case 'PARENT_ALIGNMENT_UNKNOWN': return 'Chưa xác định điều cha tương ứng'
    case 'CLAUSE_STRUCTURE_MISMATCH': return 'Cấu trúc điều khoản có sai khác'
    case 'TITLE_ONE_SIDED': return 'Chỉ một phiên bản có tiêu đề điều'
    case 'STRUCTURAL_SCOPE_CHANGED': return 'Phạm vi áp dụng của điều khoản đã thay đổi'
    case 'STRUCTURAL_OPERATIVE_ORDER_CHANGED': return 'Thứ tự các điều khoản có hiệu lực đã thay đổi'
    case 'STRUCTURAL_REFERENCE_TARGET_CHANGED': return 'Điều khoản được dẫn chiếu đã thay đổi'
    case 'SENSITIVE_PROVISION_RENUMBERED': return 'Điều khoản quan trọng đã đổi số'
    case 'SECTION_CONTEXT_CHANGED': return 'Ngữ cảnh mục hoặc chương đã thay đổi'
    case 'AMBIGUOUS_CLAUSE_CANDIDATE': return 'Phát hiện dòng nghi là khoản chưa rõ ràng'
    case 'CLAUSE_INDENT_MISMATCH': return 'Thụt lề khoản không đồng nhất'
    case 'DUPLICATE_CLAUSE_NUMBER': return 'Số thứ tự khoản bị trùng lặp'
    case 'NON_CONSECUTIVE_CLAUSE_NUMBER': return 'Số thứ tự khoản không liên tiếp'
    case 'NUMBERING_PARENT_MISMATCH': return 'Đánh số khoản không khớp với điều cha'
    case 'ARTICLE_TITLE_UNRESOLVED': return 'Chưa tách rõ tiêu đề của điều'
    case 'STRUCTURE_AFTER_SIGNATURE': return 'Có nội dung cấu trúc sau phần chữ ký'
    case 'UNCERTAIN_HEADING': return 'Tiêu đề mục chưa chắc chắn'
    case 'OCR_CLAUSE_SEPARATOR_UNCERTAIN': return 'Kiểm tra dấu câu sau số khoản trên ảnh gốc'
    case 'NO_STRUCTURE_DETECTED': return 'Không nhận diện được cấu trúc điều khoản'
    case 'ALL_CONTENT_MASKED': return 'Toàn bộ nội dung bị che bởi bộ lọc bố cục'
    case 'EMPTY_OR_SCANNED_PAGE': return 'Trang không có chữ đọc được (trang trống hoặc bản scan)'
    case 'OCR_PAGES': return 'Trang đã nhận dạng chữ (OCR)'
    case 'OCR_FAILED_PAGES': return 'Trang không xử lý được OCR'
    case 'OCR_LOW_CONFIDENCE': return 'Trang OCR độ tin cậy thấp, cần đối chiếu'
    case 'GARBLED_TEXT_ENCODING': return 'Lỗi mã hóa ký tự trong trang PDF'
    case 'LINE_GEOMETRY_UNAVAILABLE': return 'Thiếu tọa độ dòng trên trang PDF'
    case 'LAYOUT_CANDIDATE': return 'Phát hiện dòng nghi là tiêu đề/chân trang'
    case 'EMPTY_TEXT': return 'Tài liệu không có chữ đọc được'
    case 'NULL_CHARACTER': return 'Phát hiện ký tự điều khiển rỗng trong văn bản'
    case 'LABEL_NOT_AT_START': return 'Nhãn điều khoản không nằm ở đầu đoạn'
    case 'MONEY_CHANGE_MATERIAL': return 'Thay đổi giá trị tiền tệ trọng yếu'
    case 'PERCENTAGE_CHANGE_MATERIAL': return 'Thay đổi tỷ lệ phần trăm trọng yếu'
    case 'MODALITY_SIGNAL_CHANGE_MATERIAL': return 'Thay đổi nghĩa vụ hoặc quyền hạn trọng yếu'
    case 'ARTICLE_ADD_DELETE': return 'Thêm hoặc xóa toàn bộ điều khoản'
    case 'CLAUSE_OR_TABLE_ADD_DELETE': return 'Thêm hoặc xóa khoản hoặc bảng'
    case 'MOVED_AND_MODIFIED': return 'Điều khoản vừa di chuyển vừa sửa nội dung'
    case 'VERBATIM_MOVE': return 'Di chuyển nguyên văn điều khoản'
    case 'TEXT_MOVED_ELSEWHERE': return 'Nội dung chuyển sang vị trí khác trong tài liệu'
    case 'PROSE_TEXT_MODIFICATION': return 'Chỉnh sửa nội dung văn bản'
    case 'TEXT_EDIT': return 'Chỉnh sửa câu chữ văn bản'
    default: {
      const paramMatch = /^([A-Z][A-Z0-9_]*):(.+)$/u.exec(reason)
      if (paramMatch) {
        const baseTranslated = formatReasonLabel(paramMatch[1])
        if (baseTranslated !== paramMatch[1]) {
          return `${baseTranslated} (${paramMatch[2]})`
        }
      }
      return reason
    }
  }
}

export function indexNodesById(nodes: CompactNode[]): Map<string, CompactNode> {
  return new Map(nodes.map((node) => [node.node_id, node]))
}

export function formatNodeShortLabel(
  node: CompactNode | null,
  nodesById?: Map<string, CompactNode> | null,
): string {
  if (!node) return 'mục khác'
  const parent = node.parent_id ? nodesById?.get(node.parent_id) : undefined
  const article = parent?.node_type === 'ARTICLE' ? parent : undefined
  if (node.node_type === 'CLAUSE' && node.number_label) {
    if (article?.number_label) {
      const clauseLabel = /^(?:khoản|điều|mục|phụ lục|chương|phần|bảng)\b/iu.test(node.number_label.trim())
        ? node.number_label
        : `khoản ${node.number_label}`
      return `${article.number_label}, ${clauseLabel}`
    }
    return formatNumberHeading(node.number_label, 'CLAUSE')
  }
  if (node.number_label) {
    return formatNumberHeading(node.number_label, node.node_type)
  }
  if (article?.number_label) {
    return `${article.number_label}, ${nodeTypeLabel(node.node_type).toLowerCase()}`
  }
  if (node.title) return node.title
  if (node.section_context) return node.section_context
  return nodeTypeLabel(node.node_type)
}

export function formatNodeLocation(
  node: CompactNode | null,
  nodesById?: Map<string, CompactNode> | null,
): string {
  if (!node) return 'mục khác'
  const shortLabel = formatNodeShortLabel(node, nodesById)
  if (node.title && node.title !== shortLabel && node.title !== node.number_label && node.title !== node.section_context) {
    return `${shortLabel} · ${node.title}`
  }
  return shortLabel
}

export function resolveTableNewNodeId(
  table: Pick<TableDiffResult, 'new_node_id'>,
  row?: Pick<AlignmentRow, 'new_node_id'> | null,
): string | null {
  return table.new_node_id ?? row?.new_node_id ?? null
}

export function resolveTableNewNode(
  table: Pick<TableDiffResult, 'new_node_id'>,
  row: Pick<AlignmentRow, 'new_node_id'> | null | undefined,
  newNodesById?: Map<string, CompactNode> | null,
  fallbackNewNode: CompactNode | null = null,
): CompactNode | null {
  if (table.new_node_id != null) {
    if (newNodesById) return newNodesById.get(table.new_node_id) ?? null
    return fallbackNewNode?.node_id === table.new_node_id ? fallbackNewNode : null
  }
  if (row !== undefined && newNodesById) {
    return row?.new_node_id ? (newNodesById.get(row.new_node_id) ?? null) : null
  }
  return fallbackNewNode
}

export interface CrossReferenceItem {
  key: string
  direction: 'to' | 'from'
  text: string
  label: string
  shortLabel: string
  targetRowIndex: number | null
}

export function indexClauseReferences(result: Pick<StructuredResult, 'alignments' | 'old_document' | 'new_document'>) {
  const oldNodes = indexNodesById(result.old_document.nodes)
  const newNodes = indexNodesById(result.new_document.nodes)
  const oldRows = new Map<string, number>()
  const newRows = new Map<string, number>()
  const incomingTables = new Map<string, CrossReferenceItem[]>()
  result.alignments.forEach((candidate, idx) => {
    if (candidate.old_node_id && !oldRows.has(candidate.old_node_id)) oldRows.set(candidate.old_node_id, idx)
    if (candidate.new_node_id && !newRows.has(candidate.new_node_id)) newRows.set(candidate.new_node_id, idx)
    const destinations = new Set((candidate.table_diffs ?? []).map((table) => table.new_node_id))
    for (const destination of destinations) {
      if (!destination || destination === candidate.new_node_id) continue
      const source = candidate.old_node_id ? oldNodes.get(candidate.old_node_id) ?? null : null
      const label = source ? formatNodeLocation(source, oldNodes) : 'điều khoản khác'
      const shortLabel = source ? formatNodeShortLabel(source, oldNodes) : 'mục nguồn'
      const items = incomingTables.get(destination) ?? []
      items.push({
        key: `${idx}:${candidate.old_node_id ?? ''}`,
        direction: 'from',
        text: `Bảng chuyển đến từ ${label}`,
        label,
        shortLabel,
        targetRowIndex: idx,
      })
      incomingTables.set(destination, items)
    }
  })
  return { oldNodes, newNodes, oldRows, newRows, incomingTables }
}

export function incomingTableMovesForRow(row: AlignmentRow, result: StructuredResult): CrossReferenceItem[] {
  return row.new_node_id ? indexClauseReferences(result).incomingTables.get(row.new_node_id) ?? [] : []
}

export function movedTextItemsForRow(
  row: AlignmentRow,
  result: StructuredResult,
  references?: ReturnType<typeof indexClauseReferences>,
): CrossReferenceItem[] {
  const links = row.moved_text ?? []
  if (!links.length) return []
  const { oldNodes, newNodes, oldRows, newRows } = references ?? indexClauseReferences(result)
  const items: CrossReferenceItem[] = []
  const seen = new Set<string>()
  for (const link of links) {
    if (row.old_node_id !== null && link.from_node_id === row.old_node_id) {
      const key = `to:${link.to_node_id}`
      if (!seen.has(key)) {
        seen.add(key)
        const targetNode = newNodes.get(link.to_node_id) ?? null
        const label = targetNode ? formatNodeLocation(targetNode, newNodes) : 'điều khoản khác'
        const shortLabel = targetNode ? formatNodeShortLabel(targetNode, newNodes) : 'mục đích'
        const targetIdx = newRows.get(link.to_node_id) ?? null
        items.push({
          key,
          direction: 'to',
          text: `Đã chuyển sang ${label}`,
          label,
          shortLabel,
          targetRowIndex: targetIdx,
        })
      }
    }
    if (row.new_node_id !== null && link.to_node_id === row.new_node_id) {
      const key = `from:${link.from_node_id}`
      if (!seen.has(key)) {
        seen.add(key)
        const sourceNode = oldNodes.get(link.from_node_id) ?? null
        const label = sourceNode ? formatNodeLocation(sourceNode, oldNodes) : 'điều khoản khác'
        const shortLabel = sourceNode ? formatNodeShortLabel(sourceNode, oldNodes) : 'mục nguồn'
        const targetIdx = oldRows.get(link.from_node_id) ?? null
        items.push({
          key,
          direction: 'from',
          text: `Chuyển đến từ ${label}`,
          label,
          shortLabel,
          targetRowIndex: targetIdx,
        })
      }
    }
  }
  return items
}

export function rowReviewItems(row: Pick<AlignmentRow, 'review_reasons' | 'warnings'>): string[] {
  const seen = new Set<string>()
  const items: string[] = []
  for (const code of [...row.review_reasons, ...row.warnings]) {
    if (!seen.has(code)) {
      seen.add(code)
      items.push(code)
    }
  }
  return items
}

export function shouldShowRowReview(row: AlignmentRow, result: StructuredResult): boolean {
  if (!row.needs_review) return false
  if (!isSemanticIncomplete(result)) return true
  if (rowHasVisibleChange(row)) return true
  return rowReviewItems(row).some((code) => code !== 'SEMANTIC_ANALYSIS_INCOMPLETE')
}

export function effectiveRowReviewItems(row: AlignmentRow, result: StructuredResult): string[] {
  const items = rowReviewItems(row)
  if (isSemanticIncomplete(result) && !rowHasVisibleChange(row)) {
    return items.filter((code) => code !== 'SEMANTIC_ANALYSIS_INCOMPLETE')
  }
  return items
}

export interface DocumentPageWarning {
  side: 'old' | 'new'
  page: number
  warnings: string[]
}

export interface DocumentWarning {
  side: 'old' | 'new'
  warnings: string[]
}

export function documentWarnings(result: StructuredResult): DocumentWarning[] {
  const items: DocumentWarning[] = []
  for (const [side, doc] of [['old', result.old_document], ['new', result.new_document]] as const) {
    const unique = [...new Set(doc.warnings ?? [])]
    if (unique.length) items.push({ side, warnings: unique })
  }
  return items
}

export function documentPageWarnings(result: StructuredResult): DocumentPageWarning[] {
  const items: DocumentPageWarning[] = []
  for (const [side, doc] of [['old', result.old_document], ['new', result.new_document]] as const) {
    const pages = new Map<number, string[]>()
    for (const entry of doc.page_warnings ?? []) {
      if (entry.warnings.length) pages.set(entry.page_number, entry.warnings)
    }
    for (const [page, warnings] of pages) items.push({ side, page, warnings })
  }
  return items
}

const parametrisedWarningPattern = /^([A-Z][A-Z0-9_]*):(.+)$/u

function warningBaseCode(code: string): string {
  const match = parametrisedWarningPattern.exec(code)
  return match ? match[1] : code
}

function isParametrisedWarning(code: string): boolean {
  return parametrisedWarningPattern.test(code)
}

export interface GlobalWarningEntry {
  source: 'old' | 'new' | 'both_docs' | 'routing' | 'top'
  codes: string[]
  showSource: boolean
}

export function collectGlobalWarningEntries(
  result: StructuredResult,
  options?: {
    excludeCodes?: ReadonlySet<string>
    pageCodes?: ReadonlySet<string>
    suppressIncompleteSemantic?: boolean
  },
): GlobalWarningEntry[] {
  const docSideWarnings = documentWarnings(result)
  const oldCodes = docSideWarnings.find((d) => d.side === 'old')?.warnings ?? []
  const newCodes = docSideWarnings.find((d) => d.side === 'new')?.warnings ?? []
  const pageCodeList = options?.pageCodes ? [...options.pageCodes] : []
  const excluded = options?.excludeCodes ?? new Set<string>()

  const parametrisedBases = new Set<string>()
  for (const code of [
    ...oldCodes,
    ...newCodes,
    ...(result.warnings ?? []),
    ...(result.routing_metadata?.limitations ?? []),
  ]) {
    if (isParametrisedWarning(code)) {
      parametrisedBases.add(warningBaseCode(code))
    }
  }

  const isRedundantBare = (code: string) =>
    !isParametrisedWarning(code) && parametrisedBases.has(code)

  const oldSet = new Set(oldCodes)
  const newSet = new Set(newCodes)
  const bothDocCodes = oldCodes.filter((c) => newSet.has(c))
  const oldOnlyCodes = oldCodes.filter((c) => !newSet.has(c))
  const newOnlyCodes = newCodes.filter((c) => !oldSet.has(c))
  const docSideCodeSet = new Set([...oldCodes, ...newCodes])

  const routingCodes = [...new Set(result.routing_metadata?.limitations ?? [])]
  const routingLimitations = routingCodes.filter(
    (code) =>
      !isRedundantBare(code)
      && !docSideCodeSet.has(code)
      && !excluded.has(code),
  )
  const routingSet = new Set(routingLimitations)

  const topWarnings = [...new Set(result.warnings ?? [])].filter(
    (code) =>
      !isRedundantBare(code)
      && !(options?.suppressIncompleteSemantic && code === 'SEMANTIC_ANALYSIS_INCOMPLETE')
      && !docSideCodeSet.has(code)
      && !routingSet.has(code)
      && !excluded.has(code),
  )

  const distinctByBase = new Map<string, Set<string>>()
  for (const code of [...oldCodes, ...newCodes, ...pageCodeList, ...routingLimitations, ...topWarnings]) {
    const base = warningBaseCode(code)
    let set = distinctByBase.get(base)
    if (!set) {
      set = new Set<string>()
      distinctByBase.set(base, set)
    }
    set.add(code)
  }

  const entries: GlobalWarningEntry[] = []
  for (const code of topWarnings) {
    const hasDiffering = (distinctByBase.get(warningBaseCode(code))?.size ?? 0) > 1
    entries.push({ source: 'top', codes: [code], showSource: hasDiffering })
  }
  for (const code of routingLimitations) {
    const hasDiffering = (distinctByBase.get(warningBaseCode(code))?.size ?? 0) > 1
    entries.push({ source: 'routing', codes: [code], showSource: hasDiffering })
  }
  if (bothDocCodes.length > 0) {
    entries.push({ source: 'both_docs', codes: bothDocCodes, showSource: true })
  }
  if (oldOnlyCodes.length > 0) {
    entries.push({ source: 'old', codes: oldOnlyCodes, showSource: true })
  }
  if (newOnlyCodes.length > 0) {
    entries.push({ source: 'new', codes: newOnlyCodes, showSource: true })
  }
  return entries
}

export function isResultPartial(result: StructuredResult): boolean {
  return (
    isSemanticIncomplete(result)
    || result.routing_metadata?.processing_status === 'PARTIAL'
    || (result.routing_metadata?.limitations?.length ?? 0) > 0
    || result.alignments.some((row) => (row.table_diffs ?? []).some((td) => td.table_status !== 'COMPLETE'))
  )
}

export function hasResultWarningsOrReview(result: StructuredResult): boolean {
  const incomplete = isSemanticIncomplete(result)
  return (
    Boolean(result.needs_review)
    || Boolean(result.old_document.needs_review)
    || Boolean(result.new_document.needs_review)
    || isResultPartial(result)
    || (result.warnings?.length ?? 0) > 0
    || documentWarnings(result).length > 0
    || documentPageWarnings(result).length > 0
    || result.alignments.some(
      (row) =>
        shouldShowRowReview(row, result)
        || row.review_priority === 'UNASSESSED'
        || (row.warnings ?? []).some(
          (code) => !(incomplete && !rowHasVisibleChange(row) && code === 'SEMANTIC_ANALYSIS_INCOMPLETE'),
        ),
    )
  )
}

export interface SummaryWarning {
  text: string
  /** Blocking: part of the documents was not compared (OCR failed / unavailable). */
  blocking: boolean
}

const BLOCKING_WARNING_BASES = new Set(['OCR_UNAVAILABLE', 'OCR_FAILED_PAGES', 'OCR_PAGE_UNCOMPARED'])

export function isBlockingWarning(code: string): boolean {
  return BLOCKING_WARNING_BASES.has(warningBaseCode(code))
}

function namesSide(code: string): boolean {
  return /(?:^|[:;])(?:old|new)=/u.test(code) || /:(?:old|new)$/u.test(code)
}

function capitalize(text: string): string {
  return text ? text.charAt(0).toLocaleUpperCase('vi-VN') + text.slice(1) : text
}

/**
 * Plain, de-duplicated warning sentences for the result header: one sentence per
 * code and side ("Bản mới: …"), blocking warnings (OCR failed / not compared) first.
 */
export function buildSummaryWarnings(
  globalEntries: GlobalWarningEntry[],
  pageWarnings: DocumentPageWarning[],
): SummaryWarning[] {
  const allCodes = new Set<string>([
    ...globalEntries.flatMap((entry) => entry.codes),
    ...pageWarnings.flatMap((entry) => entry.warnings),
  ])
  // "Tài liệu không có chữ" says the same as the per-page "trang không có chữ" warning.
  const suppressed = new Set<string>()
  if (allCodes.has('EMPTY_OR_SCANNED_PAGE')) suppressed.add('EMPTY_TEXT')

  const seen = new Set<string>()
  const out: SummaryWarning[] = []
  const push = (text: string, code: string) => {
    const sentence = text.trim()
    if (seen.has(sentence)) return
    seen.add(sentence)
    out.push({ text: sentence, blocking: isBlockingWarning(code) })
  }
  const sidePrefix: Record<GlobalWarningEntry['source'], string | null> = {
    old: 'Bản cũ', new: 'Bản mới', both_docs: 'Cả hai bản', routing: null, top: null,
  }

  for (const entry of globalEntries) {
    for (const code of entry.codes) {
      if (suppressed.has(code)) continue
      const label = reasonLabel(code)
      const prefix = entry.showSource && !namesSide(code) ? sidePrefix[entry.source] : null
      push(prefix ? `${prefix}: ${label}` : label, code)
    }
  }

  const pagesByCode = new Map<string, { old: number[]; new: number[] }>()
  for (const entry of pageWarnings) {
    for (const code of new Set(entry.warnings)) {
      if (suppressed.has(code)) continue
      const bucket = pagesByCode.get(code) ?? { old: [], new: [] }
      if (!bucket[entry.side].includes(entry.page)) bucket[entry.side].push(entry.page)
      pagesByCode.set(code, bucket)
    }
  }
  for (const [code, pages] of pagesByCode) {
    const parts: string[] = []
    if (pages.old.length) parts.push(`bản cũ trang ${pages.old.sort((a, b) => a - b).join(', ')}`)
    if (pages.new.length) parts.push(`bản mới trang ${pages.new.sort((a, b) => a - b).join(', ')}`)
    const label = reasonLabel(code).replace(/[.]$/u, '')
    push(`${label}: ${parts.join('; ')}`, code)
  }

  return [...out.filter((w) => w.blocking), ...out.filter((w) => !w.blocking)].map((w) => ({ ...w, text: capitalize(w.text) }))
}
