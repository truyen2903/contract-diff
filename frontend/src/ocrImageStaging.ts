import { MAX_IMAGE_COUNT, validateImageDimensions } from './imagePdf'
import type { StagedImageItem } from './components/OcrImageOrderList'

let stagedImageSeq = 1

function nextStagedImageId(): string {
  return `img-${stagedImageSeq++}`
}

export interface SlotImageStagingSnapshot {
  readonly items: readonly StagedImageItem[]
  readonly pendingCount: number
  readonly error: string | null
  readonly suppressDocError: boolean
}

interface ValidationQueueRun {
  readonly gen: number
  readonly jobs: File[][]
  running: boolean
}

export class SlotImageStaging {
  private snapshot: SlotImageStagingSnapshot = {
    items: [],
    pendingCount: 0,
    error: null,
    suppressDocError: false,
  }
  private listeners = new Set<() => void>()
  private generation = 0
  private activeRun: ValidationQueueRun = { gen: 0, jobs: [], running: false }
  private disposed = false

  getSnapshot = () => this.snapshot

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  activate = () => {
    this.disposed = false
  }

  dispose = () => {
    this.disposed = true
  }

  private update(change: Partial<SlotImageStagingSnapshot>) {
    this.snapshot = { ...this.snapshot, ...change }
    for (const listener of this.listeners) listener()
  }

  setError = (error: string | null) => {
    if (this.snapshot.error !== error) this.update({ error })
  }

  setSuppressDocError = (suppressDocError: boolean) => {
    if (this.snapshot.suppressDocError !== suppressDocError) this.update({ suppressDocError })
  }

  enqueue = (files: File[]) => {
    if (this.disposed || files.length === 0) return
    const run = this.activeRun
    run.jobs.push(files)
    this.update({ pendingCount: this.snapshot.pendingCount + 1 })
    if (!run.running) {
      void this.drain(run)
    }
  }

  private async drain(run: ValidationQueueRun) {
    run.running = true
    try {
      while (run.jobs.length > 0) {
        if (this.disposed || run.gen !== this.generation) return
        const files = run.jobs.shift()!
        let validationError: string | null = null
        try {
          for (const picked of files) {
            await validateImageDimensions(picked)
            if (this.disposed || run.gen !== this.generation) return
          }
        } catch (caught) {
          if (this.disposed || run.gen !== this.generation) return
          validationError =
            caught instanceof Error && caught.message
              ? caught.message
              : 'Không thể đọc kích thước ảnh. Tệp có thể bị hỏng hoặc không đúng định dạng JPG/PNG.'
        }
        if (this.disposed || run.gen !== this.generation) return
        const nextPending = Math.max(0, this.snapshot.pendingCount - 1)
        if (validationError) {
          this.update({ pendingCount: nextPending, error: validationError })
          continue
        }
        if (this.snapshot.items.length + files.length > MAX_IMAGE_COUNT) {
          this.update({
            pendingCount: nextPending,
            error: `Tối đa ${MAX_IMAGE_COUNT} ảnh cho mỗi tài liệu.`,
          })
          continue
        }
        this.update({
          pendingCount: nextPending,
          error: null,
          suppressDocError: true,
          items: [
            ...this.snapshot.items,
            ...files.map((picked) => ({ id: nextStagedImageId(), file: picked })),
          ],
        })
      }
    } finally {
      run.running = false
      if (!this.disposed && run.gen === this.generation && run.jobs.length > 0) {
        void this.drain(run)
      }
    }
  }

  move = (from: number, to: number) => {
    const previous = this.snapshot.items
    if (from < 0 || to < 0 || from >= previous.length || to >= previous.length || from === to) {
      if (this.snapshot.error !== null) this.update({ error: null })
      return
    }
    const next = [...previous]
    const [moved] = next.splice(from, 1)
    next.splice(to, 0, moved)
    this.update({ items: next, error: null })
  }

  remove = (index: number) => {
    const previous = this.snapshot.items
    if (index < 0 || index >= previous.length) {
      if (this.snapshot.error !== null) this.update({ error: null })
      return
    }
    this.update({
      items: previous.filter((_, current) => current !== index),
      error: null,
    })
  }

  clear = () => {
    this.generation++
    this.activeRun = { gen: this.generation, jobs: [], running: false }
    this.update({
      items: [],
      pendingCount: 0,
      error: null,
      suppressDocError: false,
    })
  }
}
