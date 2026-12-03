import { useMemo, useState, type ReactNode } from 'react'
import { sliceCodePoints } from '../evidence'
import { reasonLabel } from '../semanticStage'
import { TableOverlay } from './TableOverlay'
import type { AlignmentRow, StructuredResult } from '../types'

type Filter = 'mod' | 'add' | 'del' | 'mov' | 'num' | 'rv' | null
type Kind = 'mod' | 'add' | 'del' | 'mov' | 'num' | 'same'

const LABEL: Record<Kind, string> = { mod: 'Sửa', add: 'Thêm', del: 'Xóa', mov: 'Chuyển', num: 'Đổi số', same: '' }

function kindOf(row: AlignmentRow): Kind {
  switch (row.category) {
    case 'ADDED': return 'add'
    case 'DELETED': return 'del'
    case 'UNCHANGED': return row.word_changes.length ? 'mod' : 'same'
    case 'MOVED': case 'MOVED_AND_MODIFIED': return 'mov'
    case 'RENUMBERED': return row.word_changes.length ? 'mod' : 'num'
    default: return 'mod'
  }
}

/** Dựng thứ tự đọc theo tài liệu mới; nút bị xóa chèn đúng vị trí cũ. */
function orderRows(result: StructuredResult): AlignmentRow[] {
  const byNew = new Map<string, AlignmentRow>(), byOld = new Map<string, AlignmentRow>()
  for (const row of result.alignments) {
    if (row.new_node_id) byNew.set(row.new_node_id, row)
    if (row.old_node_id) byOld.set(row.old_node_id, row)
  }
  const out: AlignmentRow[] = [], emitted = new Set<string>()
  const oldOrder = result.old_document.nodes.map((n) => n.node_id)
  const flush = (upto: string | null) => {
    for (const id of oldOrder) {
      if (emitted.has(id)) continue
      if (id === upto) break
      const row = byOld.get(id)
      if (row && row.category === 'DELETED') { out.push(row); emitted.add(id) }
    }
  }
  for (const node of result.new_document.nodes) {
    const row = byNew.get(node.node_id)
    if (!row) continue
    if (row.old_node_id) { flush(row.old_node_id); emitted.add(row.old_node_id) }
    out.push(row)
  }
  flush(null)
  return out
}

function needsGap(inserted: string, next: string) {
  return /[\p{L}\p{N}]$/u.test(inserted) && /^[\p{L}\p{N}]/u.test(next) ? ' ' : ''
}

export function OverlayView({ result }: { result: StructuredResult }) {
  const [filter, setFilter] = useState<Filter>(null)
  const [hideSame, setHideSame] = useState(false)
  const [hideNotes, setHideNotes] = useState(false)
  const [hideDel, setHideDel] = useState(false)
  const rows = useMemo(() => orderRows(result), [result])
  const oldNodes = useMemo(() => new Map(result.old_document.nodes.map((n) => [n.node_id, n])), [result])
  const newNodes = useMemo(() => new Map(result.new_document.nodes.map((n) => [n.node_id, n])), [result])
  const moveKeys = useMemo(() => {
    const keys = new Set<string>()
    for (const rel of result.relations ?? []) {
      if (rel.relation_type !== 'PARAGRAPH_MOVE') continue
      for (const m of rel.members) if (m.span) keys.add(`${m.side}:${m.node_id}:${m.span.start}:${m.span.end}`)
    }
    return keys
  }, [result])

  type Seg = { kind: 'txt' | 'del' | 'ins' | 'from' | 'to' | 'table' | 'lold' | 'lnew'; text: string; os?: number; ns?: number; table?: ReactNode }
  /** Thay đổi nhãn (đánh số lại) backend lưu ở label_change, không nằm trong word_changes. */
  const applyLabel = (row: AlignmentRow, segs: Seg[]): Seg[] => {
    const lc = row.label_change
    if (!lc || lc.kind !== 'RENUMBERED' || !lc.old_span || !lc.new_span || row.category === 'ADDED' || row.category === 'DELETED') return segs
    const nt = row.new_node_id ? newNodes.get(row.new_node_id)?.own_text ?? '' : ''
    const { start, end } = lc.old_span
    const idx = segs.findIndex((g) => g.kind === 'txt' && g.os !== undefined && g.os <= start && end <= g.os + Array.from(g.text).length)
    if (idx < 0) return segs
    const g = segs[idx]
    const before = sliceCodePoints(g.text, 0, start - g.os!), oldLabel = sliceCodePoints(g.text, start - g.os!, end - g.os!), after = sliceCodePoints(g.text, end - g.os!)
    const replacement: Seg[] = [
      ...(before ? [{ kind: 'txt' as const, text: before, os: g.os }] : []),
      { kind: 'lold', text: oldLabel }, { kind: 'lnew', text: sliceCodePoints(nt, lc.new_span.start, lc.new_span.end) },
      ...(after ? [{ kind: 'txt' as const, text: after, os: end }] : []),
    ]
    return [...segs.slice(0, idx), ...replacement, ...segs.slice(idx + 1)]
  }
  const segments = (row: AlignmentRow): Seg[] => applyLabel(row, baseSegments(row))
  const baseSegments = (row: AlignmentRow): Seg[] => {
    const ot = row.old_node_id ? oldNodes.get(row.old_node_id)?.own_text ?? '' : ''
    const nt = row.new_node_id ? newNodes.get(row.new_node_id)?.own_text ?? '' : ''
    if (row.category === 'DELETED') return [{ kind: 'del', text: ot, os: 0 }]
    if (row.category === 'ADDED') return [{ kind: 'ins', text: nt, ns: 0 }]
    if (!row.word_changes.length) return [{ kind: 'txt', text: ot, os: 0 }]
    const out: Seg[] = []
    let pos = 0
    const changes = [...row.word_changes].sort((a, b) => (a.old_span?.start ?? a.old_anchor ?? 0) - (b.old_span?.start ?? b.old_anchor ?? 0))
    for (const c of changes) {
      const start = c.old_span?.start ?? c.old_anchor ?? pos
      if (start > pos) out.push({ kind: 'txt', text: sliceCodePoints(ot, pos, start), os: pos })
      if (c.old_span) {
        const moved = moveKeys.has(`old:${row.old_node_id}:${c.old_span.start}:${c.old_span.end}`)
        out.push({ kind: moved ? 'from' : 'del', text: sliceCodePoints(ot, c.old_span.start, c.old_span.end), os: c.old_span.start })
        pos = c.old_span.end
      } else pos = start
      if (c.new_span) {
        const txt = sliceCodePoints(nt, c.new_span.start, c.new_span.end)
        const moved = moveKeys.has(`new:${row.new_node_id}:${c.new_span.start}:${c.new_span.end}`)
        out.push({ kind: moved ? 'to' : 'ins', text: txt, ns: c.new_span.start })
        const gap = moved ? '' : needsGap(txt, sliceCodePoints(ot, pos, pos + 1))
        if (gap) out.push({ kind: 'txt', text: gap })
      }
    }
    out.push({ kind: 'txt', text: sliceCodePoints(ot, pos), os: pos })
    return out
  }
  /** Thay vùng bảng bằng bảng kiểu Excel dựng từ table_grids/table_diffs. */
  const withTables = (row: AlignmentRow, segs: Seg[]): Seg[] => {
    const diffs = row.table_diffs ?? []
    const on = row.old_node_id ? oldNodes.get(row.old_node_id) : undefined
    const nn = row.new_node_id ? newNodes.get(row.new_node_id) : undefined
    const ot = on?.own_text ?? '', nt = nn?.own_text ?? ''
    let cur = segs
    for (const diff of diffs) {
      const og = on?.table_grids?.[diff.table_index], ng = nn?.table_grids?.[diff.table_index]
      if (!og && !ng) continue
      const node: Seg = { kind: 'table', text: '', table: <TableOverlay diff={diff} oldGrid={og} newGrid={ng} oldText={ot} newText={nt} /> }
      const next: Seg[] = []
      let placed = false
      const place = () => { if (!placed) { next.push(node); placed = true } }
      for (const g of cur) {
        const oldBased = g.os !== undefined && (g.kind === 'txt' || g.kind === 'del' || g.kind === 'from')
        const range = oldBased ? og?.span : ng?.span
        const base = oldBased ? g.os! : g.ns
        if (!range || base === undefined) { next.push(g); continue }
        const gs = base, ge = base + Array.from(g.text).length
        if (ge <= range.start || gs >= range.end) { next.push(g); continue }
        if (gs < range.start) next.push({ ...g, text: sliceCodePoints(g.text, 0, range.start - gs) })
        place()
        if (ge > range.end) next.push({ ...g, text: sliceCodePoints(g.text, range.end - gs), ...(oldBased ? { os: range.end } : { ns: range.end }) })
      }
      cur = next
    }
    return cur
  }
  const segNode = (g: Seg, k: number): ReactNode => {
    if (g.kind === 'table') return <div key={k} className="ov-table-slot">{g.table}</div>
    if (g.kind === 'txt') return g.text
    if (g.kind === 'lold') return <span key={k} className="ov-lab-old" title="Số thứ tự cũ">{g.text}</span>
    if (g.kind === 'lnew') return <span key={k} className="ov-lab-new" title="Số thứ tự mới">{g.text}</span>
    if (g.kind === 'del') return <span key={k} className="ov-del" title="Đã xóa">{g.text}</span>
    if (g.kind === 'ins') return <span key={k} className="ov-ins" title="Thêm mới">{g.text}</span>
    if (g.kind === 'from') return <span key={k} className="ov-move from"><span className="ov-chip">↙ Đoạn này đã chuyển đi (vị trí cũ)</span>{g.text}</span>
    return <span key={k} className="ov-move to"><span className="ov-chip">↗ Đoạn được chuyển đến đây (vị trí mới)</span>{g.text}</span>
  }
  /** Tách thành dòng và ô (tab hoặc " | "); các dòng nhiều ô liên tiếp thành bảng thật. */
  const renderBody = (segs: Seg[]): { body: ReactNode; moves: number } => {
    const moves = segs.filter((g) => g.kind === 'from').length
    if (segs.some((g) => g.kind === 'table')) return { body: segs.map(segNode), moves }
    const lines: Seg[][][] = [[[]]]
    for (const g of segs) {
      if (g.kind === 'from' || g.kind === 'to') { lines[lines.length - 1][lines[lines.length - 1].length - 1].push(g); continue }
      const pieces = g.text.split(/(\n|\t| \| )/)
      for (const piece of pieces) {
        if (piece === '\n') lines.push([[]])
        else if (piece === '\t' || piece === ' | ') lines[lines.length - 1].push([])
        else if (piece) lines[lines.length - 1][lines[lines.length - 1].length - 1].push({ kind: g.kind, text: piece })
      }
    }
    const multi = lines.map((l) => l.length > 1)
    if (moves > 0 || lines.filter((_, i) => multi[i]).length < 2) return { body: segs.map(segNode), moves }
    const blocks: ReactNode[] = []
    let i = 0, key = 0
    const cell = (cellSegs: Seg[]) => cellSegs.map((g, j) => segNode(g, j))
    while (i < lines.length) {
      if (multi[i]) {
        const start = i
        while (i < lines.length && multi[i]) i += 1
        const tbl = lines.slice(start, i)
        const cols = Math.max(...tbl.map((r) => r.length))
        const letter = (n: number) => String.fromCharCode(65 + (n % 26))
        blocks.push(<div key={key++} className="ov-xl-wrap"><table className="ov-table ov-xl"><thead><tr><th className="corner" />{Array.from({ length: cols }, (_, ci) => <th key={ci} className="col-letter">{letter(ci)}</th>)}</tr></thead><tbody>{tbl.map((r, ri) => <tr key={ri} className={`${ri === 0 ? 'hdr-row' : ''} ${r.every((c) => c.length && c.every((g) => g.kind === 'ins')) ? 'row-ins' : r.every((c) => !c.length || c.every((g) => g.kind === 'del')) ? 'row-del' : ''}`}><th className="row-num">{ri + 1}</th>{Array.from({ length: cols }, (_, ci) => <td key={ci}>{cell(r[ci] ?? [])}</td>)}</tr>)}</tbody></table></div>)
      } else {
        const text = lines[i][0]
        if (text.length) blocks.push(<div key={key++}>{text.map((g, j) => segNode(g, j))}</div>)
        i += 1
      }
    }
    return { body: blocks, moves }
  }

  const items = rows.map((row) => { const r = renderBody(withTables(row, segments(row))); return { row, kind: kindOf(row), ...r } })
  const count = (f: (i: (typeof items)[number]) => boolean) => items.filter(f).length
  const stats: { key: Exclude<Filter, null>; label: string; value: number }[] = [
    { key: 'mod', label: 'Sửa', value: count((i) => i.kind === 'mod') },
    { key: 'add', label: 'Thêm', value: count((i) => i.kind === 'add') },
    { key: 'del', label: 'Xóa', value: count((i) => i.kind === 'del') },
    { key: 'num', label: 'Đổi số', value: count((i) => i.row.label_change?.kind === 'RENUMBERED') },
    { key: 'mov', label: 'Chuyển', value: items.reduce((n, i) => n + i.moves + (i.kind === 'mov' ? 1 : 0), 0) },
    { key: 'rv', label: 'Cần xem lại', value: count((i) => i.row.needs_review) },
  ]
  const matches = (i: (typeof items)[number]) => !filter || (filter === 'rv' ? i.row.needs_review : filter === 'mov' ? i.moves > 0 || i.kind === 'mov' : filter === 'num' ? i.row.label_change?.kind === 'RENUMBERED' : i.kind === filter)

  return <section className={`overlay-view ${hideNotes ? 'hide-notes' : ''} ${hideDel ? 'hide-del' : ''}`} aria-label="Hiển thị đè trên tài liệu mới">
    <div className="ov-toolbar">
      <div className="ov-stats">{stats.map((s) => <button key={s.key} type="button" className={`ov-stat ${s.key} ${filter === s.key ? 'on' : ''}`} onClick={() => setFilter(filter === s.key ? null : s.key)}><b>{s.value}</b>{s.label}</button>)}</div>
      <div className="ov-legend"><span className="ov-del">đã xóa</span><span className="ov-ins">thêm mới</span><span className="ov-move-key">chuyển</span>
        <label><input type="checkbox" checked={hideSame} onChange={(e) => setHideSame(e.target.checked)} /> Ẩn phần không đổi</label>
        <label><input type="checkbox" checked={hideNotes} onChange={(e) => setHideNotes(e.target.checked)} /> Ẩn ghi chú</label>
        <label><input type="checkbox" checked={hideDel} onChange={(e) => setHideDel(e.target.checked)} /> Ẩn phần đã xóa</label></div>
    </div>
    <article className="ov-paper">
      {items.map(({ row, kind, body }, idx) => !(hideSame && kind === 'same') && <div key={idx} className={`ov-block ${kind} ${row.node_type === 'ARTICLE' ? 'art' : ''} ${matches(items[idx]) ? '' : 'dim'}`}>
        <div className="ov-margin">{kind !== 'same' && <span className={`ov-badge ${kind}`}>{LABEL[kind]}</span>}</div>
        <div className="ov-text">{body}</div>
        {row.needs_review && row.warnings.length > 0 && <aside className="ov-note"><b>⚠ Cần xem lại</b>{[...new Set(row.warnings)].map((w) => <span key={w}>{reasonLabel(w)}</span>)}</aside>}
      </div>)}
    </article>
  </section>
}
