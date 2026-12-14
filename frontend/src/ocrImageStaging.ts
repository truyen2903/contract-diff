import {
  encodeImage as defaultEncodeImage,
  imagesToPdfFile,
  MAX_IMAGE_COUNT,
  MAX_IMAGE_COUNT_ERROR,
  validateImageDimensions,
  type ImageEncoder,
} from './imagePdf'
import type { StagedImageItem } from './components/OcrImageOrderList'

let stagedImageSeq = 1

function nextStagedImageId(): string {
  return `img-${stagedImageSeq++}`
}

export interface SlotImageStagingSnapshot {
  readonly items: readonly StagedImageItem[]
  readonly pendingCount: number
  readonly pendingFileCount: number
  readonly building: boolean
  readonly otherSlotBuilding: boolean
  readonly error: string | null
  readonly suppressDocError: boolean
}

export interface SlotBuildAndUploadOptions {
  slot: string
  encodeImage?: ImageEncoder
  getActiveWork?: () => { slot: string } | null
  upload: (pdfFile: File) => Promise<boolean>
}

export interface SlotImageStagingOptions {
  coordinator?: WorkspaceBuildCoordinator
  getActiveWork?: () => { slot: string } | null
}

/**
 * Coordinates single-flight PDF encoding across all slots within an OCR workspace.
 */
export class WorkspaceBuildCoordinator {
  private activeSlot: SlotImageStaging | null = null
  private listeners = new Set<() => void>()

  get active(): SlotImageStaging | null {
    return this.activeSlot
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  private notify() {
    for (const listener of this.listeners) listener()
  }

  tryAcquire(owner: SlotImageStaging): boolean {
    if (this.activeSlot !== null && this.activeSlot !== owner) return false
    if (this.activeSlot !== owner) {
      this.activeSlot = owner
      this.notify()
    }
    return true
  }

  release(owner: SlotImageStaging) {
    if (this.activeSlot === owner) {
      this.activeSlot = null
      this.notify()
    }
  }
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
    building: false,
    otherSlotBuilding: false,
    error: null,
    suppressDocError: false,
  }
  private listeners = new Set<() => void>()
  private generation = 0
  private activeRun: ValidationQueueRun = { gen: 0, jobs: [], inFlightFiles: 0, running: false }
  private disposed = false
  private readonly coordinator: WorkspaceBuildCoordinator
  private readonly getActiveWork?: () => { slot: string } | null
  private buildPromise: Promise<File> | null = null
  private buildRunPromise: Promise<boolean> | null = null
  private buildAbort: AbortController | null = null

  constructor(options: SlotImageStagingOptions = {}) {
    this.coordinator = options.coordinator ?? new WorkspaceBuildCoordinator()
    this.getActiveWork = options.getActiveWork
    this.coordinator.subscribe(() => {
      const otherSlotBuilding = this.coordinator.active !== null && this.coordinator.active !== this
      if (this.snapshot.otherSlotBuilding !== otherSlotBuilding) {
        this.update({ otherSlotBuilding })
      }
    })
  }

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
    this.buildAbort?.abort()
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
    if (this.disposed || this.snapshot.building || files.length === 0) return false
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
        const validated: { file: File; width: number; height: number }[] = []
        try {
          for (const picked of files) {
            const dims = await validateImageDimensions(picked)
            if (this.disposed || run.gen !== this.generation) return
            validated.push({ file: picked, width: dims.width, height: dims.height })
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
        if (this.snapshot.items.length + validated.length > MAX_IMAGE_COUNT) {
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
            ...validated.map(({ file, width, height }) => ({
              id: nextStagedImageId(),
              file,
              width,
              height,
            })),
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

  /**
   * Starts or reuses the single-flight PDF build for this slot.
   * Holds the workspace build lock until the active encoder settles (success or error).
   */
  buildPdf = (encodeImage?: ImageEncoder): Promise<File> | null => {
    if (this.buildPromise) return this.buildPromise
    if (this.disposed) return null
    const current = this.snapshot
    if (current.pendingCount > 0 || current.items.length === 0) return null
    if (!this.coordinator.tryAcquire(this)) return null

    const files = current.items.map((item) => item.file)
    const abort = new AbortController()
    this.buildAbort = abort
    this.update({ building: true, error: null, suppressDocError: false })

    const promise = imagesToPdfFile(files, {
      encodeImage: encodeImage ?? defaultEncodeImage,
      signal: abort.signal,
    }).finally(() => {
      if (this.buildPromise === promise) this.buildPromise = null
      if (this.buildAbort === abort) this.buildAbort = null
      this.coordinator.release(this)
      this.update({ building: false })
    })

    this.buildPromise = promise
    return promise
  }

  /**
   * Single-flight build + upload that survives tab switches (OcrDocumentCard unmount/remount).
   * Reuses the in-flight promise if called again while encoding or uploading is still running.
   */
  buildAndUpload = (options: SlotBuildAndUploadOptions): Promise<boolean> => {
    if (this.buildRunPromise) return this.buildRunPromise
    if (this.disposed) return Promise.resolve(false)
    const current = this.snapshot
    if (current.pendingCount > 0 || current.items.length === 0) return Promise.resolve(false)
    const getActiveWork = this.getActiveWork ?? options.getActiveWork
    if (getActiveWork?.()) return Promise.resolve(false)
    if (this.coordinator.active && this.coordinator.active !== this) {
      this.setError('Tài liệu khác đang được xử lý. Hãy đợi hoàn tất rồi thử lại.')
      return Promise.resolve(false)
    }

    const pdfPromise = this.buildPdf(options.encodeImage)
    if (!pdfPromise) return Promise.resolve(false)
    const abort = this.buildAbort

    const runPromise = (async (): Promise<boolean> => {
      let pdfFile: File
      try {
        pdfFile = await pdfPromise
      } catch (caught) {
        if (!this.disposed && !abort?.signal.aborted) {
          this.setError(
            caught instanceof Error && caught.message
              ? caught.message
              : 'Không thể tạo tệp PDF từ danh sách ảnh đã chọn.',
          )
        }
        return false
      }
      if (this.disposed || abort?.signal.aborted) return false
      if (getActiveWork?.()) {
        this.setError('Tài liệu khác đang được xử lý. Hãy đợi hoàn tất rồi thử lại.')
        return false
      }
      let uploaded = false
      try {
        uploaded = await options.upload(pdfFile)
      } catch (caught) {
        if (!this.disposed) {
          this.setError(
            caught instanceof Error && caught.message
              ? caught.message
              : 'Không thể tải lên tệp PDF đã tạo từ ảnh.',
          )
        }
        return false
      }
      if (uploaded) {
        this.clear()
        return true
      }
      if (!this.disposed) {
        const activeWork = getActiveWork?.()
        if (activeWork && activeWork.slot !== options.slot) {
          this.setError('Tài liệu khác đang được xử lý. Hãy đợi hoàn tất rồi thử lại.')
        }
      }
      return false
    })().finally(() => {
      if (this.buildRunPromise === runPromise) this.buildRunPromise = null
    })

    this.buildRunPromise = runPromise
    return runPromise
  }

  move = (from: number, to: number) => {
    if (this.snapshot.building) return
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
    if (this.snapshot.building) return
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
    this.buildAbort?.abort()
    this.update({
      items: [],
      pendingCount: 0,
      pendingFileCount: 0,
      error: null,
      suppressDocError: false,
    })
  }
}
