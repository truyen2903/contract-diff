import { rowHasVisibleChange } from './evidence'
import { isOcrWarning, nodeUsesOcr, OCR_LABEL, ocrPages, rowHasOcrWarning, tableHasOcrWarning } from './ocr'
import type { AlignmentRow, ChangeCategory, ChangeType, CompactNode, EntityDelta, NodeRelation, NodeType, ReviewPriority, StructuredResult, TableDiffResult } from './types'

export const tableParseBudgetWarning = /^TABLE_PARSE_BUDGET_EXCEEDED:([1-9][0-9]*)$/
const digitalImagePagesWarning = /^DIGITAL_IMAGE_PAGES:(?:old=(\d+(?:,\d+)*)(?:;new=(\d+(?:,\d+)*))?|new=(\d+(?:,\d+)*))$/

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
  }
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
  const label = formatReasonLabel(reason)
  if (!isOcrWarning(reason)) return label
  return label !== reason && label.includes('OCR')
    ? label.replace('OCR', OCR_LABEL)
    : `${OCR_LABEL} · ${label}`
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
  if (reason.startsWith('OCR_UNVERIFIED ')) {
    return 'Vùng hoặc từ ngữ nhận dạng OCR cần đối chiếu với bản gốc'
  }
  const excludedWords = /^(PDF_TEXT_OUTSIDE_CROPBOX_EXCLUDED|INVISIBLE_PDF_TEXT_IGNORED) words=(\d+)$/u.exec(reason)
  if (excludedWords) return `${formatReasonLabel(excludedWords[1])} (${excludedWords[2]} từ)`
  if (reason.startsWith('OCR_PASS_TIMEOUT_DEGRADED ')) return formatReasonLabel('OCR_PASS_TIMEOUT_DEGRADED')
  switch (reason) {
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
    case 'NO_STRUCTURE_DETECTED': return 'Không nhận diện được cấu trúc điều khoản'
    case 'ALL_CONTENT_MASKED': return 'Toàn bộ nội dung bị che bởi bộ lọc bố cục'
    case 'EMPTY_OR_SCANNED_PAGE': return 'Trang trống hoặc PDF scan không có text đọc được'
    case 'GARBLED_TEXT_ENCODING': return 'Lỗi mã hóa ký tự trong trang PDF'
    case 'LINE_GEOMETRY_UNAVAILABLE': return 'Thiếu tọa độ dòng trên trang PDF'
    case 'LAYOUT_CANDIDATE': return 'Phát hiện dòng nghi là tiêu đề/chân trang'
    case 'EMPTY_TEXT': return 'Tài liệu không có nội dung văn bản'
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
    case 'SCANNED_PAGES_OCR': return 'Đã nhận dạng OCR trên trang scan; văn bản cần đối chiếu với bản gốc'
    case 'SCANNED_PAGE_OCR': return 'Trang scan đã được nhận dạng bằng OCR'
    case 'OCR_CONTENT_UNVERIFIED': return 'Nội dung OCR chưa xác thực, cần đối chiếu với bản gốc'
    case 'OCR_CRITICAL_TOKEN_UNVERIFIED': return 'Số tiền, ngày tháng hoặc con số quan trọng từ OCR cần đối chiếu bản gốc'
    case 'OCR_INCOMPLETE': return 'Nhận dạng OCR chưa hoàn tất do giới hạn thời gian xử lý'
    case 'OCR_FAILED': return 'Nhận dạng OCR thất bại trên một số trang scan'
    case 'OCR_ENGINE_UNAVAILABLE': return 'Công cụ nhận dạng OCR hiện không khả dụng'
    case 'OCR_TABLE_PAGE_BOUNDARY': return 'Bảng tiếp giáp ranh giới trang, cần kiểm tra với bản gốc'
    case 'OCR_ORIENTATION_UNAVAILABLE': return 'Chưa xác định được hướng của trang scan'
    case 'OCR_USER_EDITED': return 'Có văn bản đã chỉnh sửa thủ công'
    case 'OCR_LINES_EXCLUDED': return 'Có dòng đã loại trừ khỏi văn bản so sánh'
    case 'OCR_PAGES_EXCLUDED': return 'Có trang đã loại trừ khỏi phạm vi so sánh'
    case 'OCR_SCOPE_PARTIAL': return 'Kết quả chỉ phản ánh phạm vi trang được đưa vào so sánh'
    case 'OCR_SCOPE_GAP_CONTINUATION':
    case 'OCR_SCOPE_PARENT_UNAVAILABLE': return 'Phạm vi đã chọn có thể bắt đầu giữa điều khoản. Kết quả chỉ phản ánh các trang được đưa vào so sánh.'
    case 'OCR_UNRECOGNIZED_INK': return 'Có vùng chữ chưa đọc được'
    case 'OCR_VERIFICATION_INCOMPLETE': return 'Chưa hoàn tất kiểm tra văn bản OCR'
    case 'OCR_READINGS_DISAGREE': return 'Các lượt nhận dạng OCR cho kết quả khác nhau'
    case 'OCR_WARNING_DETAILS_TRUNCATED': return 'Một số chi tiết cảnh báo OCR đã được lược bớt'
    case 'OCR_LOW_QUALITY_PAGE': return 'Trang scan có chất lượng nhận dạng OCR thấp'
    case 'OCR_UNVERIFIED': return 'Vùng hoặc từ ngữ nhận dạng OCR cần đối chiếu với bản gốc'
    case 'OCR_SCOPE_GAP_CONTINUATION': return 'Đoạn nằm sau trang bị loại hoặc không chọn; không nối với điều khoản phía trước'
    case 'OCR_SCOPE_PARENT_UNAVAILABLE': return 'Điều chứa khoản này nằm ngoài phạm vi đã chọn nên không xác định được Điều cha; giữ nguyên nhãn gốc'
    case 'OCR_SCOPE_PARTIAL': return 'Phạm vi trang chỉ là một phần của tài liệu; cấu trúc điều khoản có thể chưa đầy đủ'
    case 'OCR_TABLE_PAGE_BOUNDARY': return 'Bảng có thể tiếp tục sang trang kế; mỗi trang được xử lý riêng, cần kiểm tra thủ công'
    case 'OCR_CROSS_CHECK_UNAVAILABLE': return 'Chưa đối chiếu được kết quả OCR với bản gốc'
    case 'OCR_DOCUMENT_TIMEOUT_DEGRADED':
    case 'OCR_PAGE_TIMEOUT_DEGRADED':
    case 'OCR_PASS_TIMEOUT_DEGRADED':
    case 'OCR_TIMEOUT_DEGRADED': return 'Nhận dạng OCR vượt quá giới hạn thời gian'
    case 'OCR_IMAGE_DECODE_CAP_DEGRADED': return 'Ảnh vượt quá giới hạn giải mã cho OCR'
    case 'OCR_RENDER_FAILED_DEGRADED': return 'Không thể kết xuất trang để nhận dạng OCR'
    case 'VERIFICATION_TIMEOUT_DEGRADED':
    case 'VERIFICATION_PASS_DEGRADED': return 'Chưa hoàn tất xác minh văn bản OCR'
    case 'VERIFICATION_BUDGET_REACHED': return 'Đã đạt giới hạn xử lý khi xác minh văn bản OCR'
    case 'EMPTY_RESULT': return 'Không nhận dạng được văn bản trên trang'
    case 'LOW_CONFIDENCE': return 'Kết quả OCR có độ tin cậy thấp'
    case 'DPI_CLAMPED_BY_PIXEL_CAP': return 'Đã giảm độ phân giải OCR do giới hạn số điểm ảnh'
    case 'GARBLED_PDF_TEXT_REPLACED_BY_OCR': return 'Đã dùng OCR để thay thế lớp văn bản PDF bị lỗi'
    case 'INVISIBLE_PDF_TEXT_IGNORED': return 'Đã bỏ qua văn bản PDF không hiển thị'
    case 'PDF_TEXT_OUTSIDE_CROPBOX_EXCLUDED': return 'Đã bỏ qua văn bản ngoài vùng hiển thị PDF'
    case 'PDF_TEXT_VISIBILITY_UNCONFIRMED': return 'Chưa xác nhận được khả năng hiển thị của văn bản PDF'
    case 'MIXED_PAGE_PARTIAL_OCR': return 'Đã nhận dạng OCR trên một phần của trang'
    case 'MIXED_PAGE_ROTATED_OCR_ORDER_UNCONFIRMED': return 'Chưa xác nhận được thứ tự đọc trên trang xoay có OCR'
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

export function indexOcrSources(
  result: StructuredResult,
  oldNodes = indexNodesById(result.old_document.nodes),
  newNodes = indexNodesById(result.new_document.nodes),
) {
  const oldOcrPages = ocrPages(result, 'old')
  const newOcrPages = ocrPages(result, 'new')

  function rowUsesOcr(row: AlignmentRow): boolean {
    const oldNode = oldNodes.get(row.old_node_id ?? '') ?? null
    const newNode = newNodes.get(row.new_node_id ?? '') ?? null
    if (result.scan_ocr) {
      return nodeUsesOcr(oldNode, oldOcrPages)
        || nodeUsesOcr(newNode, newOcrPages)
        || Boolean(row.table_diffs?.some((table) =>
          nodeUsesOcr(resolveTableNewNode(table, row, newNodes, newNode), newOcrPages)))
    }
    return rowHasOcrWarning(row)
      || nodeUsesOcr(oldNode, oldOcrPages)
      || nodeUsesOcr(newNode, newOcrPages)
      || Boolean(row.table_diffs?.some((table) =>
        tableHasOcrWarning(table)
        || nodeUsesOcr(resolveTableNewNode(table, row, newNodes, newNode), newOcrPages),
      ))
  }

  return { oldOcrPages, newOcrPages, rowUsesOcr }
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
  if (result.scan_ocr && (rowHasOcrWarning(row) || row.table_diffs?.some(tableHasOcrWarning))) return true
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

export function scanWarningOrder(code: string): number {
  if (/^OCR_(?:FAILED|INCOMPLETE|.*DEGRADED|VERIFICATION_INCOMPLETE|WARNING_DETAILS_TRUNCATED)$/.test(code)
    || ['VERIFICATION_BUDGET_REACHED', 'VERIFICATION_TIMEOUT_DEGRADED', 'VERIFICATION_PASS_DEGRADED',
      'OCR_ENGINE_UNAVAILABLE'].includes(code)) return 0
  if (['OCR_UNRECOGNIZED_INK', 'EMPTY_RESULT', 'EMPTY_TEXT', 'EMPTY_OR_SCANNED_PAGE',
    'OCR_LINES_EXCLUDED', 'OCR_PAGES_EXCLUDED', 'OCR_SCOPE_PARTIAL', 'OCR_SCOPE_GAP_CONTINUATION',
    'OCR_SCOPE_PARENT_UNAVAILABLE'].includes(code)) return 1
  if (code === 'OCR_USER_EDITED') return 3
  return isOcrWarning(code) ? 2 : 4
}

export interface DocumentPageWarning {
  side: 'old' | 'new'
  page: number
  warnings: string[]
  failedAttempt?: boolean
}

export interface DocumentWarning {
  side: 'old' | 'new'
  warnings: string[]
}

export function documentWarnings(result: StructuredResult): DocumentWarning[] {
  const items: DocumentWarning[] = []
  for (const [side, doc] of [['old', result.old_document], ['new', result.new_document]] as const) {
    const unique = [...new Set([...(doc.warnings ?? []), ...(result.scan_ocr?.[side].warning_codes ?? [])])]
    if (unique.length) items.push({ side, warnings: unique })
  }
  return items
}

export function documentPageWarnings(result: StructuredResult): DocumentPageWarning[] {
  const items: DocumentPageWarning[] = []
  for (const [side, doc] of [['old', result.old_document], ['new', result.new_document]] as const) {
    const pages = new Map<number, string[]>()
    const scoped = result.scan_ocr?.[side].pages
    const included = scoped && new Set(scoped.map(({ page }) => page))
    for (const entry of doc.page_warnings ?? []) {
      if (entry.warnings.length && (!included || included.has(entry.page_number))) {
        pages.set(entry.page_number, entry.warnings)
      }
    }
    for (const page of result.scan_ocr?.[side].pages ?? []) {
      const warnings = [...new Set([
        ...(pages.get(page.page) ?? []), ...page.warning_codes,
      ])]
      if (warnings.length) pages.set(page.page, warnings)
    }
    for (const [page, warnings] of pages) items.push({ side, page, warnings })
    for (const page of result.scan_ocr?.[side].pages ?? []) {
      if (page.failed_attempt_warning_codes.length) {
        items.push({ side, page: page.page, warnings: page.failed_attempt_warning_codes, failedAttempt: true })
      }
    }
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
    Boolean(result.scan_ocr || result.needs_review)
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
