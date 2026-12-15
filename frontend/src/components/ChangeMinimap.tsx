import { useRef, useState, type KeyboardEvent } from 'react'
import { rowHasVisibleChange } from '../evidence'
import { categoryLabel, changeTypeLabel } from '../semanticStage'
import type { AlignmentRow, ChangeCategory } from '../types'

interface ChangeMinimapProps {
  rows: AlignmentRow[]
  selected: number
  onSelect: (index: number) => void
}

const MAX_BUCKETS = 64

const CATEGORY_RANK: Record<ChangeCategory, number> = {
  DELETED: 5,
  ADDED: 5,
  MODIFIED: 4,
  MOVED_AND_MODIFIED: 4,
  MOVED: 3,
  RENUMBERED: 2,
  UNCOMPARED: 5,
  UNCHANGED: 0,
}

function rowMinimapMeta(row: AlignmentRow): { rank: number; tone: string; label: string } {
  if (row.category !== 'UNCHANGED') {
    return {
      rank: CATEGORY_RANK[row.category],
      tone: row.category.toLowerCase(),
      label: categoryLabel(row.category),
    }
  }
  const changeTypes = row.change_types ?? []
  if (changeTypes.length > 0 && rowHasVisibleChange(row)) {
    const tone = changeTypes.includes('LABEL_CHANGED') || changeTypes.includes('RENUMBERED')
      ? 'renumbered'
      : changeTypes.includes('MOVED') || changeTypes.includes('PARENT_CHANGED')
        ? 'moved'
        : 'modified'
    return {
      rank: 1,
      tone,
      label: changeTypes.map(changeTypeLabel).join(', '),
    }
  }
  return { rank: 0, tone: 'unchanged', label: categoryLabel('UNCHANGED') }
}

export function ChangeMinimap({ rows, selected, onSelect }: ChangeMinimapProps) {
  const tickRefs = useRef<(HTMLButtonElement | null)[]>([])
  const [prevSelected, setPrevSelected] = useState(selected)
  const [rovingBucket, setRovingBucket] = useState<number | null>(null)
  if (prevSelected !== selected) {
    setPrevSelected(selected)
    setRovingBucket(null)
  }

  if (rows.length <= 1) return null

  const bucketCount = Math.min(rows.length, MAX_BUCKETS)
  const buckets = Array.from({ length: bucketCount }, (_, bucketIdx) => {
    const start = Math.floor((bucketIdx * rows.length) / bucketCount)
    const end = Math.max(start + 1, Math.floor(((bucketIdx + 1) * rows.length) / bucketCount))
    let best = { rank: -1, tone: 'unchanged', label: categoryLabel('UNCHANGED') }
    let targetIndex = start
    let containsSelected = false

    for (let i = start; i < end && i < rows.length; i += 1) {
      const meta = rowMinimapMeta(rows[i])
      if (i === selected) containsSelected = true
      if (meta.rank > best.rank) {
        best = meta
        targetIndex = i
      }
    }

    return {
      key: `${start}-${end}`,
      tone: best.tone,
      targetIndex,
      containsSelected,
      label: `Mục ${targetIndex + 1}: ${best.label}`,
    }
  })

  const selectedBucketIdx = Math.max(0, buckets.findIndex((b) => b.containsSelected))
  const activeStop = rovingBucket !== null && rovingBucket < buckets.length ? rovingBucket : selectedBucketIdx

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    let nextIdx: number | null = null
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      nextIdx = Math.min(buckets.length - 1, activeStop + 1)
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      nextIdx = Math.max(0, activeStop - 1)
    } else if (event.key === 'Home') {
      nextIdx = 0
    } else if (event.key === 'End') {
      nextIdx = buckets.length - 1
    }
    if (nextIdx === null) return
    event.preventDefault()
    setRovingBucket(nextIdx)
    tickRefs.current[nextIdx]?.focus()
    onSelect(buckets[nextIdx].targetIndex)
  }

  return (
    <div
      className="change-minimap"
      role="group"
      aria-label="Bản đồ vị trí thay đổi"
      onKeyDown={handleKeyDown}
    >
      {buckets.map((bucket, idx) => (
        <button
          key={bucket.key}
          ref={(el) => {
            tickRefs.current[idx] = el
          }}
          type="button"
          tabIndex={idx === activeStop ? 0 : -1}
          title={bucket.label}
          aria-label={bucket.label}
          className={`minimap-tick tick-${bucket.tone}${bucket.containsSelected ? ' tick-selected' : ''}`}
          onClick={() => {
            setRovingBucket(idx)
            onSelect(bucket.targetIndex)
          }}
        />
      ))}
    </div>
  )
}
