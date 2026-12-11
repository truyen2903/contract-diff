import { changeTypeLabel, indexNodesById, indexOcrSources, isSemanticIncomplete, relationTypeLabel, resolveTableNewNodeId } from '../semanticStage'
import type { AlignmentRow, CompactNode, StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'

interface EvidenceDrawerProps {
  row: AlignmentRow
  result: StructuredResult
}

export function EvidenceDrawer({ row, result }: EvidenceDrawerProps) {
  const oldNodes = indexNodesById(result.old_document.nodes)
  const newNodes = indexNodesById(result.new_document.nodes)
  const oldNode = row.old_node_id ? oldNodes.get(row.old_node_id) ?? null : null

  const newIds = new Set<string>()
  if (row.new_node_id) newIds.add(row.new_node_id)
  let missingReferencedNode = Boolean(row.old_node_id && !oldNode) || Boolean(row.new_node_id && !newNodes.has(row.new_node_id))
  for (const td of row.table_diffs ?? []) {
    const resolvedId = resolveTableNewNodeId(td, row)
    if (resolvedId) {
      newIds.add(resolvedId)
      if (!newNodes.has(resolvedId)) missingReferencedNode = true
    }
  }

  const presentNewNodes = [...newIds].map((id) => newNodes.get(id)).filter((n): n is CompactNode => Boolean(n))
  const presentNodes = oldNode ? [oldNode, ...presentNewNodes] : presentNewNodes
  const usesOcr = indexOcrSources(result, oldNodes, newNodes).rowUsesOcr(row)

  const allExact =
    !missingReferencedNode
    && presentNodes.length > 0
    && presentNodes.every((n) => n.raw_offsets_exact && n.source_segments.every((seg) => seg.raw_exact))

  const exactness = presentNodes.length === 0
    ? 'Chưa có nút nguồn'
    : allExact
      ? 'Ánh xạ ký tự nguồn chính xác'
      : 'Tham chiếu vùng nguồn xấp xỉ'

  const changeLabels = (row.change_types ?? []).map(changeTypeLabel)
  const rowRelIds = new Set(row.relation_ids ?? [])
  const relations = (result.relations ?? []).filter((rel) => rowRelIds.has(rel.relation_id))
  const totalEntities = row.old_entities.length + row.new_entities.length
  const noEntityDelta = !isSemanticIncomplete(result) && row.entity_deltas.length === 0

  return (
    <div className="evidence-meta-list">
      <div>Bằng chứng nguồn: {exactness}{usesOcr && <> · <OcrBadge /></>}</div>
      {changeLabels.length > 0 && (
        <div>Loại biến động: {changeLabels.join(', ')}</div>
      )}
      {totalEntities > 0 && (
        <div>Thực thể trích xuất: bản cũ {row.old_entities.length}, bản mới {row.new_entities.length}</div>
      )}
      {relations.length > 0 && (
        <div>Quan hệ cấu trúc: {relations.map((rel) => relationTypeLabel(rel.relation_type)).join(', ')}</div>
      )}
      {noEntityDelta && (
        <div>Không phát hiện thay đổi số liệu hoặc mốc thời gian.</div>
      )}
    </div>
  )
}
