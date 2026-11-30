import type { ReviewPriority, StructuredResult } from './types'

export const incompleteSemanticMessage = 'Phân tích tín hiệu chưa hoàn tất do giới hạn xử lý. Kết quả thay đổi văn bản vẫn đầy đủ.'

export function isSemanticIncomplete(result: StructuredResult): boolean {
  return result.semantic_stage?.status === 'INCOMPLETE_BUDGET'
}

export function priorityLabel(priority: ReviewPriority): string {
  return priority === 'UNASSESSED' ? 'Chưa đánh giá' : priority
}

export function reasonLabel(reason: string): string {
  return reason === 'SEMANTIC_ANALYSIS_INCOMPLETE' ? 'Phân tích tín hiệu chưa hoàn tất' : reason
}
