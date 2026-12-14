import { MAX_IMAGE_COUNT, MAX_IMAGE_COUNT_ERROR, validateImageDimensions } from './imagePdf'
import type { StagedImageItem } from './components/OcrImageOrderList'

let stagedImageSeq = 1

function nextStagedImageId(): string {
  return `img-${stagedImageSeq++}`
}

export interface SlotImageStagingSnapshot {
  readonly items: readonly StagedImageItem[]
  readonly pendingCount: number
  readonly pendingFileCount: number
  readonly error: string | null
  readonly suppressDocError: boolean
}

interface ValidationQueueRun {
  readonly gen: number
  readonly jobs: File[][]
  inFlightFiles: number
  running: boolean
}

export class SlotImageStaging {
  private snapshot: SlotImageStagingSnapshot = {
    items: [],
    pendingCount: 0,
    pendingFileCount: 0,
    error: null,
    suppressDocError: false,
  }
  private listeners = new Set<() => void>()
  private generation = 0
  private activeRun: ValidationQueueRun = { gen: 0, jobs: [], inFlightFiles: 0, running: false }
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

  private reservedPendingFiles(run: ValidationQueueRun): number {
    let total = run.inFlightFiles
    for (const batch of run.jobs) total += batch.length
    return total
  }

  setError = (error: string | null) => {
    if (this.snapshot.error !== error) this.update({ error })
  }

  setSuppressDocError = (suppressDocError: boolean) => {
    if (this.snapshot.suppressDocError !== suppressDocError) this.update({ suppressDocError })
  }

  /**
   * Enqueues a batch of image files if staged + in-flight + queued files stay within MAX_IMAGE_COUNT.
   * Rejects the entire exceeding batch (queues none of it) and sets MAX_IMAGE_COUNT_ERROR.
   */
  enqueue = (files: File[]): boolean => {
    if (this.disposed || files.length === 0) return false
    const run = this.activeRun
    const reserved = this.snapshot.items.length + this.reservedPendingFiles(run)
    if (reserved + files.length > MAX_IMAGE_COUNT) {
      this.setError(MAX_IMAGE_COUNT_ERROR)
      return false
    }
    run.jobs.push([...files])
    this.update({
      pendingCount: this.snapshot.pendingCount + 1,
      pendingFileCount: this.reservedPendingFiles(run),
      error: null,
    })
    if (!run.running) {
      void this.drain(run)
    }
    return true
  }

  private async drain(run: ValidationQueueRun) {
    run.running = true
    try {
      while (run.jobs.length > 0) {
        if (this.disposed || run.gen !== this.generation) return
        const files = run.jobs.shift()!
        run.inFlightFiles = files.length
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
        run.inFlightFiles = 0
        const nextPending = Math.max(0, this.snapshot.pendingCount - 1)
        const nextPendingFiles = this.reservedPendingFiles(run)
        if (validationError) {
          this.update({
            pendingCount: nextPending,
            pendingFileCount: nextPendingFiles,
            error: validationError,
          })
          continue
        }
        if (this.snapshot.items.length + files.length > MAX_IMAGE_COUNT) {
          this.update({
            pendingCount: nextPending,
            pendingFileCount: nextPendingFiles,
            error: MAX_IMAGE_COUNT_ERROR,
          })
          continue
        }
        this.update({
          pendingCount: nextPending,
          pendingFileCount: nextPendingFiles,
          suppressDocError: true,
          items: [
            ...this.snapshot.items,
            ...files.map((picked) => ({ id: nextStagedImageId(), file: picked })),
          ],
        })
      }
    } finally {
      run.inFlightFiles = 0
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
    this.activeRun = { gen: this.generation, jobs: [], inFlightFiles: 0, running: false }
    this.update({
      items: [],
      pendingCount: 0,
      pendingFileCount: 0,
      error: null,
      suppressDocError: false,
    })
  }
}
