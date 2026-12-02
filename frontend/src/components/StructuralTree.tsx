import { AlertTriangle, ChevronDown, ChevronRight, FileDiff } from 'lucide-react'
import { useState } from 'react'
import type { AlignmentRow, StructuredResult } from '../types'
import { Badge, Card } from './ui'

interface StructuralTreeProps { result: StructuredResult; selected: number; onSelect: (index: number) => void }

export function StructuralTree({ result, selected, onSelect }: StructuralTreeProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const rows = result.alignments

  // F-13: Explicit parent map from CompactDocument.nodes so clauses collapse strictly under their real parent ARTICLE.
  const oldParentById = new Map<string, string | null>()
  for (const node of result.old_document.nodes) {
    oldParentById.set(node.node_id, node.parent_id)
  }
  const newParentById = new Map<string, string | null>()
  for (const node of result.new_document.nodes) {
    newParentById.set(node.node_id, node.parent_id)
  }
  const articleKeyByOldId = new Map<string, string>()
  const articleKeyByNewId = new Map<string, string>()
  for (const row of rows) {
    if (row.node_type === 'ARTICLE') {
      const key = `${row.old_node_id ?? ''}:${row.new_node_id ?? ''}`
      if (row.old_node_id) articleKeyByOldId.set(row.old_node_id, key)
      if (row.new_node_id) articleKeyByNewId.set(row.new_node_id, key)
    }
  }

  let fallbackArticleKey: string | null = null
  const visibleRows: { row: AlignmentRow; index: number; key: string; articleKey: string | null }[] = []
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index]
    const key = `${row.old_node_id ?? ''}:${row.new_node_id ?? ''}`
    if (row.node_type === 'ARTICLE') {
      fallbackArticleKey = key
      visibleRows.push({ row, index, key, articleKey: key })
      continue
    }
    let parentArticleKey: string | null = null
    if (row.node_type === 'CLAUSE') {
      const oldPid = row.old_node_id ? oldParentById.get(row.old_node_id) ?? null : null
      const newPid = row.new_node_id ? newParentById.get(row.new_node_id) ?? null : null
      if (oldPid && articleKeyByOldId.has(oldPid)) {
        parentArticleKey = articleKeyByOldId.get(oldPid) ?? null
      } else if (newPid && articleKeyByNewId.has(newPid)) {
        parentArticleKey = articleKeyByNewId.get(newPid) ?? null
      } else if (oldPid === null && newPid === null) {
        parentArticleKey = fallbackArticleKey
      }
    }
    if (!parentArticleKey || expanded[parentArticleKey] !== false) {
      visibleRows.push({ row, index, key, articleKey: parentArticleKey })
    }
  }
  return <Card className="tree-card"><div className="panel-heading"><div><p className="eyebrow">Cấu trúc</p><h2>Cây điều khoản</h2></div><span className="count-label">{rows.length} nút</span></div><div className="tree-list" role="tree" aria-label="Cây điều khoản">{visibleRows.map(({ row, index, key }) => <TreeRow key={key} row={row} index={index} selected={index === selected} expanded={expanded[key] ?? true} onToggle={() => setExpanded((current) => ({ ...current, [key]: !(current[key] ?? true) }))} onSelect={() => onSelect(index)} />)}</div></Card>
}

function TreeRow({ row, index, selected, expanded, onToggle, onSelect }: { row: AlignmentRow; index: number; selected: boolean; expanded: boolean; onToggle: () => void; onSelect: () => void }) {
  const label = row.node_type === 'ARTICLE' ? 'Điều' : row.node_type === 'CLAUSE' ? 'Khoản' : row.node_type
  const text = row.old_entities[0]?.raw_text ?? row.new_entities[0]?.raw_text
  const level = row.node_type === 'ARTICLE' ? 1 : 2
  return <div className={`tree-row ${selected ? 'selected' : ''} tree-${row.node_type.toLowerCase()}`} role="treeitem" aria-level={level} aria-selected={selected}><button className="tree-toggle" aria-label={`${expanded ? 'Thu gọn' : 'Mở rộng'} ${label} ${index + 1}`} aria-expanded={row.node_type === 'ARTICLE' ? expanded : undefined} onClick={onToggle}>{row.node_type === 'ARTICLE' ? (expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />) : <span className="tree-dot" />}</button><button className="tree-content" onClick={onSelect}><span className="tree-line"><strong>{row.node_type === 'ARTICLE' ? row.old_node_id ?? row.new_node_id : row.node_type}</strong><Badge tone={row.category}>{row.category}</Badge>{row.needs_review && <AlertTriangle size={14} className="warning-icon" aria-label="Cần xem lại" />}</span><span className="tree-description">{text ?? `${label} ${index + 1}`} {row.semantic_signals.length > 0 && <span className="semantic-mark"><FileDiff size={12} /> {row.semantic_signals.length}</span>}</span></button></div>
}
