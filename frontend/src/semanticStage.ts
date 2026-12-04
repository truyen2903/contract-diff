import type { AlignmentRow, ReviewPriority, StructuredResult } from './types'

export const tableParseBudgetWarning = /^TABLE_PARSE_BUDGET_EXCEEDED:([1-9][0-9]*)$/

export const incompleteSemanticMessage = 'Phân tích tín hiệu chưa hoàn tất do giới hạn xử lý. Kết quả thay đổi văn bản vẫn đầy đủ.'

export function isSemanticIncomplete(result: StructuredResult): boolean {
  return result.semantic_stage?.status === 'INCOMPLETE_BUDGET'
}

export function priorityLabel(priority: ReviewPriority): string {
  return priority === 'UNASSESSED' ? 'Chưa đánh giá' : priority
}

export function reasonLabel(reason: string): string {
  const skippedTables = tableParseBudgetWarning.exec(reason)
  if (skippedTables) return `Không phân tích cấu trúc ${skippedTables[1]} bảng do vượt giới hạn xử lý`
  switch (reason) {
    case 'SEMANTIC_ANALYSIS_INCOMPLETE': return 'Phân tích tín hiệu chưa hoàn tất'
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
    case 'TABLE_GRID_TOO_LARGE': return 'Bảng quá lớn vượt giới hạn phân tích cấu trúc'
    case 'IRREGULAR_TABLE_STRUCTURE': return 'Cấu trúc bảng không đều cần kiểm tra thủ công'
    case 'TABLE_BUDGET_EXCEEDED': return 'Phân tích bảng vượt giới hạn xử lý, cần kiểm tra thủ công'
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
    case 'TEXT_EDIT': return 'Chỉnh sửa câu chữ văn bản'
    default: return reason
  }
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
    for (const entry of doc.page_warnings ?? []) {
      if (entry.warnings.length) items.push({ side, page: entry.page_number, warnings: entry.warnings })
    }
  }
  return items
}

export function hasResultWarningsOrReview(result: StructuredResult): boolean {
  return (
    Boolean(result.needs_review)
    || Boolean(result.old_document.needs_review)
    || Boolean(result.new_document.needs_review)
    || isSemanticIncomplete(result)
    || (result.warnings?.length ?? 0) > 0
    || documentWarnings(result).length > 0
    || documentPageWarnings(result).length > 0
  )
}
