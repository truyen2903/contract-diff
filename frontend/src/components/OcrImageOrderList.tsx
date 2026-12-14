import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowDown, ArrowUp, FileImage, Trash2 } from 'lucide-react'
import { formatFileSize } from '../imagePdf'
import { Button } from './ui'
import './OcrImageOrderList.css'

export const MAX_THUMBNAIL_PREVIEWS = 12
export const MAX_THUMBNAIL_PIXELS = 4_000_000

export interface StagedImageItem {
  id: string
  file: File
  width: number
  height: number
}

function canRenderImageThumbnail(item: Pick<StagedImageItem, 'width' | 'height'>): boolean {
  return (
    Number.isFinite(item.width) &&
    Number.isFinite(item.height) &&
    item.width > 0 &&
    item.height > 0 &&
    item.width * item.height <= MAX_THUMBNAIL_PIXELS
  )
}

function selectThumbnailItems(items: readonly StagedImageItem[]): StagedImageItem[] {
  const selected: StagedImageItem[] = []
  for (const item of items) {
    if (!canRenderImageThumbnail(item)) continue
    selected.push(item)
    if (selected.length >= MAX_THUMBNAIL_PREVIEWS) break
  }
  return selected
}

type FocusTarget =
  | { kind: 'row' | 'up' | 'down'; id: string }
  | { kind: 'fallback' }

export function OcrImageOrderList({
  items,
  busy,
  building,
  validating = false,
  buildBlocked = false,
  onMove,
  onRemove,
  onBuild,
  onClearAll,
  onEmptyFocus,
}: {
  items: readonly StagedImageItem[]
  busy: boolean
  building: boolean
  validating?: boolean
  buildBlocked?: boolean
  onMove: (from: number, to: number) => void
  onRemove: (index: number) => void
  onBuild: () => void
  onClearAll: () => void
  onEmptyFocus?: () => void
}) {
  const id = useId()
  const urlMapRef = useRef(new Map<string, string>())
  const [urls, setUrls] = useState<Record<string, string>>({})
  const [announcement, setAnnouncement] = useState('')
  const rowRefs = useRef(new Map<string, HTMLLIElement>())
  const upRefs = useRef(new Map<string, HTMLButtonElement>())
  const downRefs = useRef(new Map<string, HTMLButtonElement>())
  const pendingFocus = useRef<FocusTarget | null>(null)

  useEffect(() => {
    const visibleItems = selectThumbnailItems(items)
    const activeIds = new Set(visibleItems.map((item) => item.id))
    const map = urlMapRef.current
    let changed = false

    for (const [key, url] of map) {
      if (!activeIds.has(key)) {
        if (typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
        map.delete(key)
        changed = true
      }
    }

    for (const item of visibleItems) {
      if (!map.has(item.id) && typeof URL.createObjectURL === 'function') {
        map.set(item.id, URL.createObjectURL(item.file))
        changed = true
      }
    }

    if (changed) {
      setUrls(Object.fromEntries(map))
    }
  }, [items])

  useEffect(() => {
    const map = urlMapRef.current
    return () => {
      if (typeof URL.revokeObjectURL === 'function') {
        for (const url of map.values()) URL.revokeObjectURL(url)
      }
      map.clear()
    }
  }, [])

  useEffect(() => {
    const target = pendingFocus.current
    if (!target) return
    pendingFocus.current = null
    if (target.kind === 'fallback') {
      onEmptyFocus?.()
      return
    }
    const index = items.findIndex((item) => item.id === target.id)
    if (index === -1) return
    if (target.kind === 'row') {
      rowRefs.current.get(target.id)?.focus()
    } else if (target.kind === 'up') {
      const button = index > 0 ? upRefs.current.get(target.id) : downRefs.current.get(target.id)
      ;(button ?? rowRefs.current.get(target.id))?.focus()
    } else {
      const button = index < items.length - 1 ? downRefs.current.get(target.id) : upRefs.current.get(target.id)
      ;(button ?? rowRefs.current.get(target.id))?.focus()
    }
  }, [items, onEmptyFocus])

  function moveItem(from: number, to: number, focusKind: 'row' | 'up' | 'down') {
    if (busy || to < 0 || to >= items.length || from === to) return
    const item = items[from]
    pendingFocus.current = { kind: focusKind, id: item.id }
    setAnnouncement(`Đã chuyển ${item.file.name} sang trang ${to + 1}.`)
    onMove(from, to)
  }

  function removeItem(index: number) {
    if (busy || index < 0 || index >= items.length) return
    const item = items[index]
    const neighbor = items[index + 1] ?? items[index - 1]
    pendingFocus.current = neighbor ? { kind: 'row', id: neighbor.id } : { kind: 'fallback' }
    setAnnouncement(`Đã xóa ${item.file.name}.`)
    onRemove(index)
  }

  function handleRowKeyDown(event: KeyboardEvent<HTMLLIElement>, index: number) {
    if (busy) return
    const onRowSelf = event.target === event.currentTarget
    if ((event.key === 'ArrowUp' && (event.altKey || onRowSelf)) && index > 0) {
      event.preventDefault()
      moveItem(index, index - 1, 'row')
    } else if ((event.key === 'ArrowDown' && (event.altKey || onRowSelf)) && index < items.length - 1) {
      event.preventDefault()
      moveItem(index, index + 1, 'row')
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && onRowSelf) {
      event.preventDefault()
      removeItem(index)
    }
  }

  if (items.length === 0) return null

  const thumbnailIds = new Set(selectThumbnailItems(items).map((item) => item.id))

  return (
    <section className="ocr-image-order" aria-labelledby={`${id}-title`}>
      <div className="ocr-image-order-header">
        <h4 id={`${id}-title`}>Sắp xếp trang ảnh</h4>
        <span className="ocr-image-order-count tabular">{items.length} trang</span>
      </div>
      <p className="ocr-image-order-hint">
        Dùng nút Lên / Xuống hoặc phím mũi tên trên từng trang để sắp xếp thứ tự trước khi tạo PDF.
      </p>
      <ol className="ocr-image-order-list" aria-labelledby={`${id}-title`}>
        {items.map((item, index) => {
          const metaId = `${id}-meta-${item.id}`
          const eligibleForThumb = canRenderImageThumbnail(item)
          const previewUrl = eligibleForThumb && thumbnailIds.has(item.id) ? urls[item.id] : undefined
          return (
            <li
              key={item.id}
              ref={(element) => {
                if (element) rowRefs.current.set(item.id, element)
                else rowRefs.current.delete(item.id)
              }}
              className="ocr-image-order-item"
              tabIndex={0}
              aria-label={`Trang ${index + 1}: ${item.file.name}, ${formatFileSize(item.file.size)}`}
              onKeyDown={(event) => handleRowKeyDown(event, index)}
            >
              <div className="ocr-image-thumb-wrap">
                {previewUrl ? (
                  <img
                    src={previewUrl}
                    alt={`Xem trước trang ${index + 1}: ${item.file.name}`}
                    className="ocr-image-thumb"
                    width={52}
                    height={68}
                    loading="lazy"
                    decoding="async"
                  />
                ) : !eligibleForThumb ? (
                  <span
                    className="ocr-image-thumb-placeholder ocr-image-thumb-placeholder-large"
                    title={`${item.width}×${item.height} px`}
                  >
                    <FileImage size={16} aria-hidden="true" />
                    <span className="ocr-image-thumb-dims tabular">{item.width}×{item.height}</span>
                  </span>
                ) : (
                  <span className="ocr-image-thumb-placeholder" aria-hidden="true">
                    <FileImage size={16} />
                    <span className="tabular">{index + 1}</span>
                  </span>
                )}
              </div>
              <div id={metaId} className="ocr-image-meta">
                <span className="ocr-image-page tabular">Trang {index + 1}</span>
                <span className="ocr-image-name" title={item.file.name}>{item.file.name}</span>
                <span className="ocr-image-size tabular">{formatFileSize(item.file.size)}</span>
              </div>
              <div className="ocr-image-controls">
                <button
                  type="button"
                  className="button button-secondary ocr-image-btn"
                  ref={(element) => {
                    if (element) upRefs.current.set(item.id, element)
                    else upRefs.current.delete(item.id)
                  }}
                  disabled={busy || index === 0}
                  aria-describedby={metaId}
                  title={`Di chuyển ${item.file.name} lên`}
                  onClick={() => moveItem(index, index - 1, 'up')}
                >
                  <ArrowUp size={15} aria-hidden="true" /> Lên
                </button>
                <button
                  type="button"
                  className="button button-secondary ocr-image-btn"
                  ref={(element) => {
                    if (element) downRefs.current.set(item.id, element)
                    else downRefs.current.delete(item.id)
                  }}
                  disabled={busy || index === items.length - 1}
                  aria-describedby={metaId}
                  title={`Di chuyển ${item.file.name} xuống`}
                  onClick={() => moveItem(index, index + 1, 'down')}
                >
                  <ArrowDown size={15} aria-hidden="true" /> Xuống
                </button>
                <button
                  type="button"
                  className="button button-ghost ocr-image-btn"
                  disabled={busy}
                  aria-describedby={metaId}
                  title={`Xóa ${item.file.name}`}
                  onClick={() => removeItem(index)}
                >
                  <Trash2 size={15} aria-hidden="true" /> Xóa
                </button>
              </div>
            </li>
          )
        })}
      </ol>
      <div className="ocr-image-order-actions">
        <Button type="button" disabled={busy || validating || buildBlocked || items.length === 0} onClick={onBuild}>
          {building ? 'Đang tạo tài liệu từ ảnh…' : 'Tạo tài liệu từ ảnh'}
        </Button>
        <Button type="button" variant="secondary" disabled={busy} onClick={onClearAll}>
          Hủy danh sách ảnh
        </Button>
      </div>
      {building && <p role="status">Đang nén và tạo tệp PDF từ {items.length} ảnh…</p>}
      <p className="sr-only" aria-live="polite">{announcement}</p>
    </section>
  )
}
