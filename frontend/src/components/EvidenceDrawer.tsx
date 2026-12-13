import { useEffect, useId, useState } from 'react'
import { formatOcrError, ocrApi, type OcrCapability } from '../api'
import { projectOcrBox, validOcrTransform } from '../evidence'
import { OCR_SOURCE_LABELS, originalLineContext, SOURCE_SIDE_LABELS, type ResultSide, type ScopedEvidence } from '../ocr'
import { changeTypeLabel, indexNodesById, indexOcrSources, isSemanticIncomplete, relationTypeLabel, resolveTableNewNodeId } from '../semanticStage'
import type { AlignmentRow, CompactNode, OcrPageDetail, StructuredResult } from '../types'
import { OcrBadge } from './OcrBadge'

export type EvidenceImageContext = Partial<Record<ResultSide, {
  capability: OcrCapability
  expiresAt: string
  pages: Partial<Record<number, OcrPageDetail>>
}>>

interface EvidenceDrawerProps {
  row: AlignmentRow
  result: StructuredResult
  scoped: ScopedEvidence[]
  deltaSources?: ScopedEvidence[]
  imageContext?: EvidenceImageContext
}

export function EvidenceDrawer({ row, result, scoped, deltaSources, imageContext }: EvidenceDrawerProps) {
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
  const noEntityDelta = !result.scan_ocr && !isSemanticIncomplete(result) && row.entity_deltas.length === 0

  return (
    <div className="evidence-meta-list">
      {result.scan_ocr
        ? <ScopedDrawer pages={scoped} deltaSources={deltaSources} imageContext={imageContext}
            truncated={result.scan_ocr.old.edits_truncated || result.scan_ocr.new.edits_truncated} />
        : <div>Bằng chứng nguồn: {exactness}{usesOcr && <> · <OcrBadge /></>}</div>}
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

const INITIAL_EXCERPTS = 5
type ContextItem = Parameters<typeof originalLineContext>[2]

function ScopedDrawer({ pages, deltaSources = [], imageContext, truncated }: {
  pages: ScopedEvidence[]
  deltaSources?: ScopedEvidence[]
  imageContext?: EvidenceImageContext
  truncated: boolean
}) {
  const [active, setActive] = useState<string | null>(null)
  const [moreSource, setMoreSource] = useState(false)
  const [moreEdits, setMoreEdits] = useState(false)
  const [now, setNow] = useState(Date.now)
  const oldExpiry = Date.parse(imageContext?.old?.expiresAt ?? '')
  const newExpiry = Date.parse(imageContext?.new?.expiresAt ?? '')
  useEffect(() => {
    const timers = [oldExpiry, newExpiry].filter(Number.isFinite).map((deadline) => window.setTimeout(
      () => setNow(Date.now()), Math.min(2 ** 31 - 1, Math.max(0, deadline - Date.now())),
    ))
    return () => timers.forEach((timer) => window.clearTimeout(timer))
  }, [oldExpiry, newExpiry])
  const sourceId = useId()
  const editsId = useId()

  const seen = new Set<string>()
  const sources = [...deltaSources, ...pages].flatMap((entry) => entry.excerpts.flatMap((excerpt) => {
    const key = `source-${entry.side}-${entry.page}-${excerpt.raw.start}-${excerpt.raw.end}-${excerpt.kind}`
    if (seen.has(key)) return []
    seen.add(key)
    return [{ entry, excerpt, key }]
  }))
  const edits = pages.flatMap((entry) => entry.edits.map((edit, index) => ({
    entry, edit, key: `edit-${entry.side}-${entry.page}-${index}`,
  })))

  function imageButton(entry: ScopedEvidence, item: ContextItem, key: string) {
    const connection = imageContext?.[entry.side]
    if (!connection || !(Date.parse(connection.expiresAt) > now)) return null
    const context = originalLineContext(entry, connection.pages[entry.page], item)
    if (!context) return null
    const label = `${SOURCE_SIDE_LABELS[entry.side]} · Trang ${entry.page}`
    const action = active === key ? 'Ẩn ngữ cảnh ảnh gốc' : 'Xem ngữ cảnh ảnh gốc'
    return <div>
      <button type="button" className="button button-ghost" aria-expanded={active === key}
        aria-label={`${action} · ${label} · Dòng ${context.lineNumber}${context.edited ? ' · Trước khi hiệu đính' : ''}`}
        onClick={() => setActive(active === key ? null : key)}>
        {action}
      </button>
      {active === key && <OriginalImage key={key} context={context} capability={connection.capability}
        label={label} expiresAt={connection.expiresAt} />}
    </div>
  }

  return <div className="source-provenance">
    <h3>Bằng chứng nguồn</h3>
    {sources.length > 0 && <p>Đoạn trích lấy từ văn bản dùng để so sánh. Vùng ảnh, khi có, chỉ vị trí dòng gốc.</p>}
    {!pages.length && <p>Chưa xác định vị trí nguồn.</p>}
    {pages.filter(({ fallback, excerpts }) => fallback || !excerpts.length)
      .map(({ side, page }) => <p key={`${side}-${page}`}>{SOURCE_SIDE_LABELS[side]} · Trang {page} · Tham chiếu theo trang</p>)}
    {sources.length > 0 && <ul id={sourceId}>
      {sources.slice(0, moreSource ? undefined : INITIAL_EXCERPTS).map(({ entry, excerpt, key }) =>
        <li key={key}>
          {SOURCE_SIDE_LABELS[entry.side]} · Trang {entry.page} · {OCR_SOURCE_LABELS[excerpt.kind]}{' '}
          <q style={{ whiteSpace: 'pre-wrap' }}>{excerpt.text}</q>
          {imageButton(entry, excerpt, key)}
        </li>)}
    </ul>}
    {sources.length > INITIAL_EXCERPTS && <button type="button" className="button button-ghost"
      aria-controls={sourceId} aria-expanded={moreSource} onClick={() => setMoreSource(!moreSource)}>
      {moreSource ? 'Thu gọn bằng chứng nguồn' : 'Xem thêm bằng chứng nguồn'}
    </button>}
    {edits.length > 0 && <>
      <h3>OCR gốc → Đã sửa</h3>
      <ul id={editsId}>
        {edits.slice(0, moreEdits ? undefined : INITIAL_EXCERPTS).map(({ entry, edit, key }) =>
          <li key={key}>
            {SOURCE_SIDE_LABELS[entry.side]} · Trang {entry.page}
            {!edit.transcript_span && ' · Tham chiếu theo trang'}
            {entry.context.recognition_source === 'PDF_TEXT' && ' · Nguồn ban đầu trích xuất trực tiếp'}{' '}
            <q style={{ whiteSpace: 'pre-wrap' }}>{edit.before || 'Trống'}</q> → <q style={{ whiteSpace: 'pre-wrap' }}>{edit.after || 'Trống'}</q>
            {imageButton(entry, edit, key)}
          </li>)}
      </ul>
      {edits.length > INITIAL_EXCERPTS && <button type="button" className="button button-ghost"
        aria-label={moreEdits ? 'Thu gọn đoạn hiệu đính' : 'Xem thêm đoạn hiệu đính'}
        aria-controls={editsId} aria-expanded={moreEdits} onClick={() => setMoreEdits(!moreEdits)}>
        {moreEdits ? 'Thu gọn' : 'Xem thêm'}
      </button>}
    </>}
    {truncated && <p>Đoạn hiệu đính đã bị lược bớt trong dữ liệu so sánh.</p>}
    {imageContext && <p>Vùng ảnh cần phiên OCR còn hiệu lực và vị trí dòng gốc xác định được.</p>}
  </div>
}

function OriginalImage({ context, capability, label, expiresAt }: {
  context: NonNullable<ReturnType<typeof originalLineContext>>
  capability: OcrCapability
  label: string
  expiresAt: string
}) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [size, setSize] = useState<{ width: number; height: number }>()
  const { preview, line, edited } = context
  const page = preview.page

  useEffect(() => {
    const request = new AbortController()
    let objectUrl = ''
    const release = () => {
      request.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
      objectUrl = ''
    }
    const expire = () => {
      release()
      setUrl('')
      setError('Phiên OCR đã hết hạn. Chỉ còn bằng chứng văn bản.')
    }
    const remaining = Date.parse(expiresAt) - Date.now()
    if (!(remaining > 0)) return expire()
    const timer = window.setTimeout(expire, Math.min(remaining, 2 ** 31 - 1))
    void ocrApi.image(capability, page, request.signal).then((blob) => {
      if (request.signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      setUrl(objectUrl)
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(formatOcrError(failure, { page }))
    })
    return () => {
      window.clearTimeout(timer)
      release()
    }
  }, [capability, expiresAt, page])

  const region = size && validOcrTransform(preview, size.width, size.height) ? projectOcrBox(line.box, preview) : null
  const caption = `Vùng dòng gốc · ${label}${edited ? ' · Trước khi hiệu đính' : ''}`
  return <figure style={{ margin: 0 }}>
    {error ? <p role="status">{error}</p> : !url ? <p role="status">Đang tải ảnh gốc…</p> : <>
      <img src={url} alt={`Ảnh gốc · ${label}`} hidden={Boolean(region)} style={{ maxWidth: '100%' }}
        onLoad={(event) => setSize({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight })}
        onError={() => setError('Không đọc được ảnh gốc.')} />
      {size && !region && <p role="status">Tọa độ vùng chữ không khớp ảnh gốc. Đã tắt đánh dấu trên ảnh.</p>}
      {region && size && <>
        <figcaption>{caption}</figcaption>
        <div role="img" aria-label={caption} style={{
          width: `min(100%, ${region.width * size.width / 100}px)`,
          aspectRatio: region.width * size.width / (region.height * size.height),
          backgroundImage: `url("${url}")`, backgroundRepeat: 'no-repeat',
          backgroundSize: `${10000 / region.width}% ${10000 / region.height}%`,
          backgroundPosition: `${region.width === 100 ? 0 : region.left / (100 - region.width) * 100}% ${region.height === 100 ? 0 : region.top / (100 - region.height) * 100}%`,
        }} />
      </>}
    </>}
  </figure>
}
