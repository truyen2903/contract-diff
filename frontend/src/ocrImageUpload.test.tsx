import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { OcrDocumentCard } from './components/OcrDocumentCard'
import { MAX_THUMBNAIL_PIXELS, MAX_THUMBNAIL_PREVIEWS } from './components/OcrImageOrderList'
import { OcrModeTab } from './components/OcrModeTab'
import {
  IMAGE_PDF_FILENAME,
  IMAGE_TOO_LARGE_PIXELS_ERROR,
  MAX_IMAGE_BYTES,
  MAX_IMAGE_COUNT,
  MAX_IMAGE_COUNT_ERROR,
  MIXED_SELECTION_ERROR,
  type ImageEncoder,
  type PdfImagePage,
} from './imagePdf'
import { OCR_LABEL } from './ocr'
import { SlotImageStaging, WorkspaceBuildCoordinator } from './ocrImageStaging'
import { useOcrWorkspace, type OcrDocument, type OcrWorkspaceController } from './ocrWorkspace'
import { createTextPageJpeg } from './test/sampleJpeg'

function emptyDocument(): OcrDocument {
  return {
    kind: 'SCAN',
    file: null,
    capability: null,
    session: null,
    error: null,
    paused: false,
    unavailable: false,
    needsSync: false,
    undecidedOperation: null,
    pageDetails: {},
    reviewDrafts: {},
    compareRange: '',
    draft: { rangeMode: 'all', range: '', language: 'vie+eng', forced: true },
  }
}

function mockController(overrides: Partial<OcrWorkspaceController> = {}): OcrWorkspaceController {
  return {
    setPaired: vi.fn(),
    setKind: vi.fn(),
    setDraft: vi.fn(),
    upload: vi.fn(async () => true),
    close: vi.fn(async () => true),
    run: vi.fn(async () => undefined),
    stop: vi.fn(async () => undefined),
    sync: vi.fn(async () => undefined),
    openReview: vi.fn(),
    closeReview: vi.fn(),
    loadReview: vi.fn(async () => undefined),
    reviewImageError: vi.fn(),
    setReviewDraft: vi.fn(),
    saveReview: vi.fn(async () => true),
    startHandoff: vi.fn(),
    setCompareRange: vi.fn(),
    compare: vi.fn(async () => undefined),
    stopCompare: vi.fn(async () => undefined),
    ...overrides,
  }
}

function makePngHeader(width: number, height: number): Uint8Array {
  const bytes = new Uint8Array(24)
  bytes.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a], 0)
  bytes.set([0x00, 0x00, 0x00, 0x0d], 8)
  bytes.set([0x49, 0x48, 0x44, 0x52], 12)
  const view = new DataView(bytes.buffer)
  view.setUint32(16, width, false)
  view.setUint32(20, height, false)
  return bytes
}

function makeJpegHeader(width: number, height: number): Uint8Array {
  return new Uint8Array([
    0xff, 0xd8,
    0xff, 0xc0, 0x00, 0x0b, 0x08,
    (height >> 8) & 0xff, height & 0xff,
    (width >> 8) & 0xff, width & 0xff,
    0x01, 0x01, 0x11, 0x00,
    0xff, 0xd9,
  ])
}

function makeImageFile(name: string, size = 2048, type = 'image/jpeg', width = 800, height = 600): File {
  const isPng = type === 'image/png' || /\.png$/iu.test(name)
  const header = isPng ? makePngHeader(width, height) : makeJpegHeader(width, height)
  const bytes = new Uint8Array(header.byteLength)
  bytes.set(header)
  const file = new File([bytes], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

function makeDeferredImageFile(name: string, size = 2048, type = 'image/jpeg', width = 800, height = 600) {
  const file = makeImageFile(name, size, type, width, height)
  const origSlice = file.slice.bind(file)
  let release!: () => void
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  let gated = false
  vi.spyOn(file, 'slice').mockImplementation((start?: number, end?: number, contentType?: string) => {
    const sliced = origSlice(start, end, contentType)
    if (!gated) {
      gated = true
      const origArrayBuffer = sliced.arrayBuffer.bind(sliced)
      Object.defineProperty(sliced, 'arrayBuffer', {
        value: async () => {
          await gate
          return origArrayBuffer()
        },
      })
    }
    return sliced
  })
  return { file, release }
}

function OcrModeTabHarness({ encodeImage }: { encodeImage?: ImageEncoder }) {
  const ocr = useOcrWorkspace()
  return <OcrModeTab {...ocr} encodeImage={encodeImage} onComplete={() => undefined} />
}

describe('OCR image intake and ordering UI', () => {
  let urlCounter = 0
  let createObjectURLSpy: ReturnType<typeof vi.spyOn>
  let revokeObjectURLSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    urlCounter = 0
    createObjectURLSpy = vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:test-image-${++urlCounter}`)
    revokeObjectURLSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
  })

  it('extends file input to accept JPG/JPEG/PNG (multiple) and renders the order list with thumbnails, names, sizes, and Vietnamese controls', async () => {
    const controller = mockController()
    const { unmount } = render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    const input = screen.getByLabelText(/Tài liệu PDF cần OCR/, { selector: 'input' }) as HTMLInputElement
    expect(input.multiple).toBe(true)
    expect(input.accept).toContain('.pdf')
    expect(input.accept).toContain('.jpg')
    expect(input.accept).toContain('.jpeg')
    expect(input.accept).toContain('.png')

    const img1 = makeImageFile('trang-1.jpg', 1536, 'image/jpeg')
    const img2 = makeImageFile('trang-2.png', 2 * 1024 * 1024, 'image/png')
    fireEvent.change(input, { target: { files: [img1, img2] } })

    expect(await screen.findByRole('heading', { name: 'Sắp xếp trang ảnh' })).toBeVisible()
    const list = screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })
    const items = within(list).getAllByRole('listitem')
    expect(items).toHaveLength(2)

    const thumb1 = await within(items[0]).findByRole('img', { name: /trang-1\.jpg/ })
    const thumb2 = within(items[1]).getByRole('img', { name: /trang-2\.png/ })
    expect(createObjectURLSpy).toHaveBeenCalledTimes(2)
    expect(thumb1).toHaveAttribute('src', 'blob:test-image-1')
    expect(thumb2).toHaveAttribute('src', 'blob:test-image-2')

    expect(items[0]).toHaveTextContent('trang-1.jpg')
    expect(items[0]).toHaveTextContent('1.5 KB')
    expect(items[1]).toHaveTextContent('trang-2.png')
    expect(items[1]).toHaveTextContent('2.00 MiB')

    expect(within(items[0]).getByRole('button', { name: 'Lên' })).toBeDisabled()
    expect(within(items[0]).getByRole('button', { name: 'Xuống' })).toBeEnabled()
    expect(within(items[1]).getByRole('button', { name: 'Lên' })).toBeEnabled()
    expect(within(items[1]).getByRole('button', { name: 'Xuống' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()

    unmount()
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:test-image-1')
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:test-image-2')
  })

  it('reorders and removes images via buttons and keyboard shortcuts while keeping focus accessible', async () => {
    const user = userEvent.setup()
    const controller = mockController()
    render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    const files = [
      makeImageFile('mot.jpg', 1000),
      makeImageFile('hai.png', 2000, 'image/png'),
      makeImageFile('ba.jpeg', 3000),
    ]
    fireEvent.drop(dropzone, { dataTransfer: { files } })

    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const names = () => within(list).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent)
    expect(names()).toEqual(['mot.jpg', 'hai.png', 'ba.jpeg'])

    // Button move down: move mot.jpg from index 0 to index 1
    await user.click(within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    expect(names()).toEqual(['hai.png', 'mot.jpg', 'ba.jpeg'])

    // Button move up: move ba.jpeg from index 2 to index 1
    await user.click(within(within(list).getAllByRole('listitem')[2]).getByRole('button', { name: 'Lên' }))
    expect(names()).toEqual(['hai.png', 'ba.jpeg', 'mot.jpg'])

    // Keyboard ArrowUp on focused listitem moves ba.jpeg from index 1 to index 0 and retains focus
    const secondRow = within(list).getAllByRole('listitem')[1]
    secondRow.focus()
    expect(secondRow).toHaveFocus()
    fireEvent.keyDown(secondRow, { key: 'ArrowUp' })
    expect(names()).toEqual(['ba.jpeg', 'hai.png', 'mot.jpg'])
    expect(within(list).getAllByRole('listitem')[0]).toHaveFocus()

    // Keyboard Alt+ArrowDown from inside a button moves ba.jpeg back down to index 1
    const moveDownBtn = within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' })
    moveDownBtn.focus()
    fireEvent.keyDown(moveDownBtn, { key: 'ArrowDown', altKey: true })
    expect(names()).toEqual(['hai.png', 'ba.jpeg', 'mot.jpg'])
    expect(within(list).getAllByRole('listitem')[1]).toHaveFocus()

    // Keyboard Delete on focused row removes ba.jpeg and revokes its blob URL
    fireEvent.keyDown(within(list).getAllByRole('listitem')[1], { key: 'Delete' })
    expect(names()).toEqual(['hai.png', 'mot.jpg'])
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:test-image-3')
    expect(within(list).getAllByRole('listitem')[1]).toHaveFocus()

    // Button remove deletes hai.png
    await user.click(within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xóa' }))
    expect(names()).toEqual(['mot.jpg'])
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:test-image-2')
  })

  it('shows exact Vietnamese errors for mixed PDF+images, >15 MiB image, >100 images, and oversized resulting PDF', async () => {
    const user = userEvent.setup()
    const controller = mockController()
    const oversizedPdfEncoder: ImageEncoder = vi.fn(async (): Promise<PdfImagePage> => ({
      jpeg: new Uint8Array(MAX_IMAGE_BYTES + 100),
      width: 2400,
      height: 3200,
    }))

    render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
        encodeImage={oversizedPdfEncoder}
      />,
    )

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    const pdf = new File(['%PDF-1.4'], 'contract.pdf', { type: 'application/pdf' })
    const img = makeImageFile('page1.jpg', 1024)

    // Mixed PDF + image in single selection
    fireEvent.drop(dropzone, { dataTransfer: { files: [pdf, img] } })
    expect(screen.getByRole('alert')).toHaveTextContent(MIXED_SELECTION_ERROR)
    expect(controller.upload).not.toHaveBeenCalled()

    // Oversized single image (> 15 MiB)
    fireEvent.drop(dropzone, { dataTransfer: { files: [makeImageFile('huge.jpg', MAX_IMAGE_BYTES + 1)] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/vượt quá giới hạn 15 MiB/)

    // Over 100 images
    const tooMany = Array.from({ length: 101 }, (_, i) => makeImageFile(`p${i + 1}.jpg`, 512))
    fireEvent.drop(dropzone, { dataTransfer: { files: tooMany } })
    expect(screen.getByRole('alert')).toHaveTextContent(/Tối đa 100 ảnh/)

    // Valid image staged, then PDF dropped -> mixed error
    fireEvent.drop(dropzone, { dataTransfer: { files: [img] } })
    await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.drop(dropzone, { dataTransfer: { files: [pdf] } })
    expect(screen.getByRole('alert')).toHaveTextContent(MIXED_SELECTION_ERROR)

    // Resulting PDF still > 15 MiB after quality + downscale -> clear Vietnamese error, keeps staged list
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/vượt quá giới hạn 15 MiB/)
    expect(screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })).toBeVisible()
    expect(controller.upload).not.toHaveBeenCalled()
  })

  it('builds a valid scan-images.pdf in the chosen order and passes it to the existing upload handler', async () => {
    const user = userEvent.setup()
    const upload = vi.fn(async () => true)
    const controller = mockController({ upload })

    const jpegByFile = new Map<string, PdfImagePage>([
      ['a.jpg', createTextPageJpeg(['PAGE A'], { width: 300, height: 150, scale: 3, colorSpace: 'rgb' })],
      ['b.png', createTextPageJpeg(['PAGE B'], { width: 600, height: 300, scale: 3, colorSpace: 'gray' })],
      ['c.jpeg', createTextPageJpeg(['PAGE C'], { width: 450, height: 300, scale: 3, colorSpace: 'rgb' })],
    ])
    const encodeOrder: string[] = []
    const mockEncode: ImageEncoder = vi.fn(async (file) => {
      encodeOrder.push(file.name)
      return jpegByFile.get(file.name)!
    })

    render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
        encodeImage={mockEncode}
      />,
    )

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    fireEvent.drop(dropzone, {
      dataTransfer: {
        files: [makeImageFile('a.jpg'), makeImageFile('b.png', 2048, 'image/png'), makeImageFile('c.jpeg')],
      },
    })

    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    // Move c.jpeg up to position 2, remove a.jpg -> final order: [b.png, c.jpeg]
    await user.click(within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xóa' }))
    await user.click(within(within(list).getAllByRole('listitem')[1]).getByRole('button', { name: 'Lên' }))
    // Order is now [c.jpeg, b.png]

    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
    expect(encodeOrder).toEqual(['c.jpeg', 'b.png'])

    const [slot, produced] = upload.mock.calls[0] as unknown as [string, File]
    expect(slot).toBe('old')
    expect(produced).toBeInstanceOf(File)
    expect(produced.name).toBe(IMAGE_PDF_FILENAME)
    expect(produced.type).toBe('application/pdf')
    expect(produced.size).toBeGreaterThan(100)
    expect(produced.size).toBeLessThanOrEqual(MAX_IMAGE_BYTES)

    const pdfText = new TextDecoder('latin1').decode(new Uint8Array(await produced.arrayBuffer()))
    expect(pdfText.startsWith('%PDF-1.4\n')).toBe(true)
    expect(pdfText).toContain('/Count 2')
    expect(pdfText).toContain('/MediaBox [0 0 108 72]')
    expect(pdfText).toContain('/MediaBox [0 0 144 72]')
    expect(pdfText.trimEnd().endsWith('%%EOF')).toBe(true)
  })

  it('hands scan-images.pdf into the full App OCR session intake flow while keeping EXPERIMENTAL labels', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const sampleJpeg = createTextPageJpeg(['INTEGRATION'], { width: 300, height: 150, scale: 3, colorSpace: 'rgb' })

    // Mock browser createImageBitmap + canvas for end-to-end App render
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 300, height: 150, close: vi.fn() })))
    const origCreateElement = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
      if (tagName === 'canvas') {
        const blob = new Blob([new Uint8Array(sampleJpeg.jpeg)], { type: 'image/jpeg' })
        return {
          width: 0,
          height: 0,
          getContext: () => ({ fillStyle: '', fillRect: vi.fn(), drawImage: vi.fn() }),
          toBlob: (cb: BlobCallback) => cb(blob),
        } as unknown as HTMLCanvasElement
      }
      return origCreateElement(tagName)
    })

    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      if (url === '/api/v1/ocr/sessions' && init.method === 'POST') {
        const form = init.body as FormData
        const uploaded = form.get('file') as File
        return Response.json({
          session_token: 'a'.repeat(43),
          session: {
            session_id: 'ocr_img_session_01',
            kind: String(form.get('kind')),
            filename: uploaded.name,
            page_count: 2,
            revision: 'rev-1',
            selection: null,
            expires_at: '2027-01-01T00:00:00Z',
            active: null,
            pages: [],
          },
        }, { status: 201 })
      }
      if (init.method === 'DELETE') return new Response(null, { status: 204 })
      return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<App />)

    await user.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
    expect(screen.getByText(new RegExp(OCR_LABEL.replace(/[()]/g, '\\$&')))).toBeVisible()

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    fireEvent.drop(dropzone, {
      dataTransfer: { files: [makeImageFile('p1.jpg'), makeImageFile('p2.png', 1024, 'image/png')] },
    })

    await user.click(await screen.findByRole('button', { name: 'Tạo tài liệu từ ảnh' }))

    expect(await screen.findByText('scan-images.pdf')).toBeVisible()
    expect(await screen.findByText(/^2 trang ·/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' })).toBeEnabled()

    const createCall = fetchMock.mock.calls.find(([url, init]) => url === '/api/v1/ocr/sessions' && init.method === 'POST')
    expect(createCall).toBeDefined()
    const form = createCall![1].body as FormData
    expect(form.get('kind')).toBe('SCAN')
    expect((form.get('file') as File).name).toBe('scan-images.pdf')
  })

  it('rejects a fake 8000x8000 px PNG (> 40 MP) before createObjectURL or createImageBitmap', async () => {
    const createImageBitmapMock = vi.fn(async () => ({ width: 8000, height: 8000, close: vi.fn() }))
    vi.stubGlobal('createImageBitmap', createImageBitmapMock)
    const controller = mockController()

    render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    const bombPng = makeImageFile('bomb.png', 1024, 'image/png', 8000, 8000)
    fireEvent.drop(dropzone, { dataTransfer: { files: [bombPng] } })

    expect(await screen.findByRole('alert')).toHaveTextContent(IMAGE_TOO_LARGE_PIXELS_ERROR)
    expect(screen.queryByRole('list', { name: 'Sắp xếp trang ảnh' })).toBeNull()
    expect(createObjectURLSpy).not.toHaveBeenCalled()
    expect(createImageBitmapMock).not.toHaveBeenCalled()

    // Unreadable header is also rejected before object URL creation
    const badFile = new File(['not-an-image'], 'broken.png', { type: 'image/png' })
    fireEvent.drop(dropzone, { dataTransfer: { files: [badFile] } })
    expect(await screen.findByRole('alert')).toHaveTextContent(/Không thể đọc kích thước ảnh/)
    expect(createObjectURLSpy).not.toHaveBeenCalled()
  })

  it('caps rendered thumbnails at 12 with lazy async imgs, placeholders for the rest, and strict object URL revocation', async () => {
    const user = userEvent.setup()
    const controller = mockController()
    const { unmount } = render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    expect(MAX_THUMBNAIL_PREVIEWS).toBe(12)
    const files = Array.from({ length: 16 }, (_, i) => makeImageFile(`page-${i + 1}.jpg`, 1024 + i))
    fireEvent.drop(screen.getByText('Kéo thả hoặc chọn tệp PDF'), { dataTransfer: { files } })

    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(16)

    // Only the first 12 entries receive object URLs and <img> thumbnails
    expect(createObjectURLSpy).toHaveBeenCalledTimes(12)
    const imgs = within(list).getAllByRole('img')
    expect(imgs).toHaveLength(12)
    for (const img of imgs) {
      expect(img).toHaveAttribute('loading', 'lazy')
      expect(img).toHaveAttribute('decoding', 'async')
      expect(img).toHaveAttribute('width', '52')
      expect(img).toHaveAttribute('height', '68')
    }

    // Remaining entries (13..16) show placeholders instead of <img>
    for (let i = 12; i < 16; i++) {
      expect(within(rows[i]).queryByRole('img')).toBeNull()
      expect(rows[i].querySelector('.ocr-image-thumb-placeholder')).toHaveTextContent(String(i + 1))
    }

    // Removing the first item revokes its URL and promotes page-13 into the 12-thumbnail window
    await user.click(within(rows[0]).getByRole('button', { name: 'Xóa' }))
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:test-image-1')
    expect(createObjectURLSpy).toHaveBeenCalledTimes(13)
    expect(within(list).getAllByRole('img')).toHaveLength(12)

    // Unmounting revokes all remaining active thumbnail URLs
    unmount()
    expect(revokeObjectURLSpy).toHaveBeenCalledTimes(13)
  })

  it('preserves ordered staged list on failed upload, busy other slot, and cancelled replacement confirm, clearing only after upload success', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const sampleJpeg = createTextPageJpeg(['ORDER TEST'], { width: 300, height: 150, scale: 2, colorSpace: 'rgb' })

    let postAttempt = 0
    let pendingNewUpload: ((res: Response) => void) | null = null
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      const method = init.method ?? 'GET'
      if (url === '/api/v1/ocr/sessions' && method === 'POST') {
        const form = init.body as FormData
        const uploaded = form.get('file') as File
        if (uploaded.name === 'other.pdf') {
          return new Promise<Response>((resolve) => {
            pendingNewUpload = resolve
          })
        }
        postAttempt++
        if (postAttempt === 1) {
          return Response.json({ error_code: 'PROCESSING_FAILED', detail: 'Upload failed' }, { status: 500 })
        }
        return Response.json({
          session_token: 'a'.repeat(43),
          session: {
            session_id: `ocr_img_session_0${postAttempt}`,
            kind: String(form.get('kind')),
            filename: uploaded.name,
            page_count: 2,
            revision: 'rev-1',
            selection: { first_page: 1, last_page: 2, language: 'vie+eng', policy: 'FORCE_OCR' },
            expires_at: '2027-01-01T00:00:00Z',
            active: null,
            pages: [{
              page: 1,
              preview_ready: true,
              preview_attempts: 1,
              recognition_attempts: 1,
              last_preview_attempt: { status: 'COMPLETE', error_code: null, warning_codes: [] },
              last_recognition_attempt: { status: 'COMPLETE', error_code: null, warning_codes: [] },
              recognition_status: 'COMPLETE',
              recognition_revision: 'rec-1',
              review_revision: 'rev-page-1',
              review_status: 'CHECKED_AGAINST_IMAGE',
              warning_codes: [],
              failed_attempt_warning_codes: [],
            }, {
              page: 2,
              preview_ready: false,
              preview_attempts: 0,
              recognition_attempts: 0,
              last_preview_attempt: { status: 'PENDING', error_code: null, warning_codes: [] },
              last_recognition_attempt: { status: 'PENDING', error_code: null, warning_codes: [] },
              recognition_status: null,
              recognition_revision: null,
              review_revision: null,
              review_status: 'UNREVIEWED',
              warning_codes: [],
              failed_attempt_warning_codes: [],
            }],
          },
        }, { status: 201 })
      }
      if (method === 'DELETE') return new Response(null, { status: 204 })
      return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    let releaseEncode: (() => void) | null = null
    let holdNextEncode = false
    const mockEncode: ImageEncoder = vi.fn(async () => {
      if (holdNextEncode) {
        holdNextEncode = false
        await new Promise<void>((resolve) => {
          releaseEncode = resolve
        })
      }
      return sampleJpeg
    })

    const user = userEvent.setup()
    render(<OcrModeTabHarness encodeImage={mockEncode} />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    fireEvent.drop(dropzone, {
      dataTransfer: { files: [makeImageFile('first.jpg'), makeImageFile('second.png', 1024, 'image/png')] },
    })

    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const itemNames = () => within(list).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent)
    // Reorder to [second.png, first.jpg]
    await user.click(within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    expect(itemNames()).toEqual(['second.png', 'first.jpg'])

    // 1. Server upload fails (500) -> list & order preserved, error alert shown
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    expect(await screen.findByRole('alert')).toBeVisible()
    expect(itemNames()).toEqual(['second.png', 'first.jpg'])

    // 2. Retry succeeds -> staged list cleared after upload reports success
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    await waitFor(() => expect(screen.queryByRole('list', { name: 'Sắp xếp trang ảnh' })).toBeNull())
    expect(await screen.findByText('scan-images.pdf')).toBeVisible()

    // 3. Replacement confirmation cancelled -> list & order preserved, existing reviewed session kept
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.drop(screen.getByText('scan-images.pdf'), {
      dataTransfer: { files: [makeImageFile('new-a.jpg'), makeImageFile('new-b.jpg')] },
    })
    const list2 = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const itemNames2 = () => within(list2).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent)
    await user.click(within(within(list2).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    expect(itemNames2()).toEqual(['new-b.jpg', 'new-a.jpg'])

    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    await waitFor(() => expect(confirmSpy).toHaveBeenCalledTimes(1))
    expect(itemNames2()).toEqual(['new-b.jpg', 'new-a.jpg'])

    // 4. Switch to compare mode: start building old while other slot starts uploading -> list preserved & error shown
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    holdNextEncode = true
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    await waitFor(() => expect(releaseEncode).not.toBeNull())

    // Start upload on the new slot while old is building
    const newCardRace = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    const newSlotInput = within(newCardRace).getByLabelText(/Phiên bản mới/, { selector: 'input' })
    fireEvent.change(newSlotInput, {
      target: { files: [new File(['%PDF-1.4'], 'other.pdf', { type: 'application/pdf' })] },
    })
    await waitFor(() => expect(pendingNewUpload).not.toBeNull())

    // Finish old build while new slot is still uploading
    releaseEncode!()
    expect(await screen.findByRole('alert')).toHaveTextContent(/Tài liệu khác đang được xử lý/)
    const oldListAfterRace = screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })
    expect(
      within(oldListAfterRace).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['new-b.jpg', 'new-a.jpg'])

    // Clean up deferred upload on new slot
    pendingNewUpload!(
      Response.json({
        session_token: 'b'.repeat(43),
        session: {
          session_id: 'ocr_img_session_new',
          kind: 'SCAN',
          filename: 'other.pdf',
          page_count: 1,
          revision: 'rev-1',
          selection: null,
          expires_at: '2027-01-01T00:00:00Z',
          active: null,
          pages: [],
        },
      }, { status: 201 }),
    )
    await screen.findByText('other.pdf')
  })

  it('preserves staged images and order per slot when switching between single and compare modes', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const fetchMock = vi.fn(async () =>
      Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<OcrModeTabHarness />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())

    // Stage and reorder in single mode (old slot)
    const oldInputSingle = screen.getByLabelText(/Tài liệu PDF cần OCR/, { selector: 'input' })
    fireEvent.change(oldInputSingle, {
      target: { files: [makeImageFile('old-1.jpg'), makeImageFile('old-2.png', 1024, 'image/png')] },
    })
    const oldCardSingle = screen.getByRole('heading', { name: 'Tài liệu PDF cần OCR' }).closest('section')!
    const oldListSingle = await within(oldCardSingle).findByRole('list', { name: 'Sắp xếp trang ảnh' })
    await user.click(within(within(oldListSingle).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    expect(
      within(oldListSingle).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['old-2.png', 'old-1.jpg'])

    // Switch to compare mode -> old slot preserves its order
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    const oldCardCompare = screen.getByRole('heading', { name: 'Phiên bản cũ' }).closest('section')!
    const newCardCompare = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    expect(
      within(within(oldCardCompare).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['old-2.png', 'old-1.jpg'])

    // Stage and reorder in new slot
    const newInput = within(newCardCompare).getByLabelText(/Phiên bản mới/, { selector: 'input' })
    fireEvent.change(newInput, {
      target: {
        files: [makeImageFile('new-1.jpg'), makeImageFile('new-2.jpg'), makeImageFile('new-3.jpg')],
      },
    })
    const newList = await within(newCardCompare).findByRole('list', { name: 'Sắp xếp trang ảnh' })
    await user.click(within(within(newList).getAllByRole('listitem')[2]).getByRole('button', { name: 'Lên' }))
    await user.click(within(within(newList).getAllByRole('listitem')[1]).getByRole('button', { name: 'Lên' }))
    expect(
      within(newList).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['new-3.jpg', 'new-1.jpg', 'new-2.jpg'])

    // Switch back to single mode -> new card unmounts, old slot still intact
    await user.click(screen.getByLabelText('OCR 1 tài liệu độc lập'))
    expect(screen.queryByRole('heading', { name: 'Phiên bản mới' })).toBeNull()
    const oldCardBackSingle = screen.getByRole('heading', { name: 'Tài liệu PDF cần OCR' }).closest('section')!
    expect(
      within(within(oldCardBackSingle).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['old-2.png', 'old-1.jpg'])

    // Switch back to compare mode -> both old and new slots preserve exact list and order
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    const oldCardBackCompare = screen.getByRole('heading', { name: 'Phiên bản cũ' }).closest('section')!
    const newCardBackCompare = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    expect(
      within(within(oldCardBackCompare).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['old-2.png', 'old-1.jpg'])
    expect(
      within(within(newCardBackCompare).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['new-3.jpg', 'new-1.jpg', 'new-2.jpg'])

    // Adding another image to remounted new slot still works with unique keys
    const newInputAgain = within(newCardBackCompare).getByLabelText(/Phiên bản mới/, { selector: 'input' })
    fireEvent.change(newInputAgain, { target: { files: [makeImageFile('new-4.jpg')] } })
    await waitFor(() => {
      expect(
        within(within(newCardBackCompare).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
          .getAllByRole('listitem')
          .map((li) => li.querySelector('.ocr-image-name')?.textContent),
      ).toEqual(['new-3.jpg', 'new-1.jpg', 'new-2.jpg', 'new-4.jpg'])
    })
  })

  it('retains and appends in-flight image batches in drop order when switching single and compare modes mid-validation', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const fetchMock = vi.fn(async () =>
      Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<OcrModeTabHarness />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())

    // Enter compare mode and stage an initial image on the new slot
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    const newCard = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    const newInput = within(newCard).getByLabelText(/Phiên bản mới/, { selector: 'input' })

    // Drop batch 1 whose header check is held open
    const batch1First = makeDeferredImageFile('new-a.jpg')
    const batch1Second = makeImageFile('new-b.png', 1024, 'image/png')
    fireEvent.change(newInput, { target: { files: [batch1First.file, batch1Second] } })

    // Switch to single mode while batch 1 is still checking -> unmounts the new slot card
    await user.click(screen.getByLabelText('OCR 1 tài liệu độc lập'))
    expect(screen.queryByRole('heading', { name: 'Phiên bản mới' })).toBeNull()

    // Let batch 1 finish header validation while the new card is unmounted
    batch1First.release()
    await Promise.resolve()

    // Switch back to compare mode -> batch 1 must be staged in drop order
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    const newCardRemounted = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    const newList = await within(newCardRemounted).findByRole('list', { name: 'Sắp xếp trang ảnh' })
    expect(
      within(newList).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent),
    ).toEqual(['new-a.jpg', 'new-b.png'])
    expect(within(newCardRemounted).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()

    // Also verify switching back BEFORE a second batch finishes keeps "Tạo tài liệu từ ảnh" disabled until it settles
    const batch2 = makeDeferredImageFile('new-c.jpg')
    const newInputRemounted = within(newCardRemounted).getByLabelText(/Phiên bản mới/, { selector: 'input' })
    fireEvent.change(newInputRemounted, { target: { files: [batch2.file] } })
    expect(within(newCardRemounted).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeDisabled()

    await user.click(screen.getByLabelText('OCR 1 tài liệu độc lập'))
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))
    const newCardAgain = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    expect(within(newCardAgain).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeDisabled()

    batch2.release()
    await waitFor(() => {
      expect(
        within(within(newCardAgain).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
          .getAllByRole('listitem')
          .map((li) => li.querySelector('.ocr-image-name')?.textContent),
      ).toEqual(['new-a.jpg', 'new-b.png', 'new-c.jpg'])
      expect(within(newCardAgain).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()
    })
  })

  it('serializes concurrent drops in drop order and disables build button until all pending header checks settle', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const fetchMock = vi.fn(async () =>
      Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<OcrModeTabHarness />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())

    const input = screen.getByLabelText(/Tài liệu PDF cần OCR/, { selector: 'input' })
    const itemNames = () =>
      within(screen.getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent)

    // Seed one image so "Tạo tài liệu từ ảnh" is rendered and initially enabled
    fireEvent.change(input, { target: { files: [makeImageFile('seed.jpg')] } })
    await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const buildButton = () => screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' })
    expect(buildButton()).toBeEnabled()

    // Drop batch 1 (slow/held) -> build button disables immediately
    const batch1 = makeDeferredImageFile('batch1-a.jpg')
    fireEvent.change(input, { target: { files: [batch1.file, makeImageFile('batch1-b.png', 1024, 'image/png')] } })
    expect(buildButton()).toBeDisabled()

    // Drop batch 2 (fast/ungated) and batch 3 (slow/held) while batch 1 is still checking
    fireEvent.change(input, { target: { files: [makeImageFile('batch2-fast.jpg')] } })
    const batch3 = makeDeferredImageFile('batch3-c.jpg')
    fireEvent.change(input, { target: { files: [batch3.file] } })

    // Batch 2 must NOT overtake batch 1 or discard it, and build stays disabled
    await Promise.resolve()
    expect(itemNames()).toEqual(['seed.jpg'])
    expect(buildButton()).toBeDisabled()

    // Release batch 1 -> batch 1 appends first, then batch 2 appends right after it; batch 3 still pending keeps build disabled
    batch1.release()
    await waitFor(() => {
      expect(itemNames()).toEqual(['seed.jpg', 'batch1-a.jpg', 'batch1-b.png', 'batch2-fast.jpg'])
    })
    expect(buildButton()).toBeDisabled()

    // Release batch 3 -> appends last and pending count hits 0, re-enabling "Tạo tài liệu từ ảnh"
    batch3.release()
    await waitFor(() => {
      expect(itemNames()).toEqual(['seed.jpg', 'batch1-a.jpg', 'batch1-b.png', 'batch2-fast.jpg', 'batch3-c.jpg'])
      expect(buildButton()).toBeEnabled()
    })
  })

  it('preserves staged images when closing a reviewed PDF is cancelled or fails, clearing only after close succeeds', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    let deleteAttempt = 0
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      const method = init.method ?? 'GET'
      if (url === '/api/v1/ocr/sessions' && method === 'POST') {
        const form = init.body as FormData
        const uploaded = form.get('file') as File
        return Response.json({
          session_token: 'a'.repeat(43),
          session: {
            session_id: 'ocr_reviewed_session_01',
            kind: String(form.get('kind')),
            filename: uploaded.name,
            page_count: 1,
            revision: 'rev-1',
            selection: { first_page: 1, last_page: 1, language: 'vie+eng', policy: 'FORCE_OCR' },
            expires_at: '2027-01-01T00:00:00Z',
            active: null,
            pages: [{
              page: 1,
              preview_ready: true,
              preview_attempts: 1,
              recognition_attempts: 1,
              last_preview_attempt: { status: 'COMPLETE', error_code: null, warning_codes: [] },
              last_recognition_attempt: { status: 'COMPLETE', error_code: null, warning_codes: [] },
              recognition_status: 'COMPLETE',
              recognition_revision: 'rec-1',
              review_revision: 'rev-page-1',
              review_status: 'CHECKED_AGAINST_IMAGE',
              warning_codes: [],
              failed_attempt_warning_codes: [],
            }],
          },
        }, { status: 201 })
      }
      if (method === 'DELETE') {
        deleteAttempt++
        if (deleteAttempt === 1) {
          return Response.json({ error_code: 'PROCESSING_FAILED', detail: 'Delete failed' }, { status: 500 })
        }
        return new Response(null, { status: 204 })
      }
      return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<OcrModeTabHarness />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())

    // 1. Upload a reviewed PDF session
    const input = screen.getByLabelText(/Tài liệu PDF cần OCR/, { selector: 'input' })
    fireEvent.change(input, {
      target: { files: [new File(['%PDF-1.4'], 'reviewed.pdf', { type: 'application/pdf' })] },
    })
    expect(await screen.findByText('reviewed.pdf')).toBeVisible()

    // 2. Stage and reorder images alongside the open reviewed PDF
    fireEvent.drop(screen.getByText('reviewed.pdf'), {
      dataTransfer: { files: [makeImageFile('staged-1.jpg'), makeImageFile('staged-2.png', 1024, 'image/png')] },
    })
    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const itemNames = () => within(list).getAllByRole('listitem').map((li) => li.querySelector('.ocr-image-name')?.textContent)
    await user.click(within(within(list).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    expect(itemNames()).toEqual(['staged-2.png', 'staged-1.jpg'])

    // 3. Click close and cancel confirmation -> PDF session stays open AND staged images are preserved
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await user.click(screen.getByRole('button', { name: 'Xóa phiên & chọn lại tệp' }))
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(deleteAttempt).toBe(0)
    expect(screen.getByText('reviewed.pdf')).toBeVisible()
    expect(itemNames()).toEqual(['staged-2.png', 'staged-1.jpg'])

    // 4. Confirm close, but server DELETE fails (500) -> session stays open, error shown, staged images preserved
    confirmSpy.mockReturnValue(true)
    await user.click(screen.getByRole('button', { name: 'Xóa phiên & chọn lại tệp' }))
    await waitFor(() => expect(deleteAttempt).toBe(1))
    expect(await screen.findByRole('alert')).toBeVisible()
    expect(screen.getByText('reviewed.pdf')).toBeVisible()
    expect(itemNames()).toEqual(['staged-2.png', 'staged-1.jpg'])

    // 5. Confirm close and server DELETE succeeds (204) -> both PDF session and staged images are cleared
    await user.click(screen.getByRole('button', { name: 'Xóa phiên & chọn lại tệp' }))
    await waitFor(() => expect(deleteAttempt).toBe(2))
    await waitFor(() => {
      expect(screen.queryByText('reviewed.pdf')).toBeNull()
      expect(screen.queryByRole('list', { name: 'Sắp xếp trang ảnh' })).toBeNull()
    })
  })

  it('preserves staged lists, order, and in-flight validation queues across top-level Text and Digital PDF tab switches without keeping thumbnail blob URLs', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const fetchMock = vi.fn(async () =>
      Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<App />)

    await user.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
    await user.click(screen.getByLabelText('So sánh 2 tài liệu (Scan / Hỗn hợp)'))

    const oldCard = screen.getByRole('heading', { name: 'Phiên bản cũ' }).closest('section')!
    const newCard = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    const oldInput = within(oldCard).getByLabelText(/Phiên bản cũ/, { selector: 'input' })
    const newInput = within(newCard).getByLabelText(/Phiên bản mới/, { selector: 'input' })

    // Stage and reorder images in both old and new slots
    fireEvent.change(oldInput, {
      target: { files: [makeImageFile('old-1.jpg'), makeImageFile('old-2.png', 1024, 'image/png')] },
    })
    fireEvent.change(newInput, {
      target: { files: [makeImageFile('new-1.jpg'), makeImageFile('new-2.jpg')] },
    })
    const oldList = await within(oldCard).findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const newList = await within(newCard).findByRole('list', { name: 'Sắp xếp trang ảnh' })
    await user.click(within(within(oldList).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))
    await user.click(within(within(newList).getAllByRole('listitem')[0]).getByRole('button', { name: 'Xuống' }))

    // Enqueue a deferred batch in each slot so both validation queues are in-flight
    const oldDeferred = makeDeferredImageFile('old-3.jpg')
    const newDeferred = makeDeferredImageFile('new-3.jpg')
    fireEvent.change(oldInput, { target: { files: [oldDeferred.file] } })
    fireEvent.change(newInput, { target: { files: [newDeferred.file] } })
    expect(within(oldCard).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeDisabled()
    expect(within(newCard).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeDisabled()

    const createdBeforeLeave = createObjectURLSpy.mock.calls.length
    expect(createdBeforeLeave).toBe(4)

    // Switch to top-level Văn bản tab -> OcrModeTab unmounts and revokes all thumbnail blob URLs
    await user.click(screen.getByRole('tab', { name: 'Văn bản' }))
    expect(screen.queryByRole('heading', { name: 'Phiên bản cũ' })).toBeNull()
    expect(revokeObjectURLSpy).toHaveBeenCalledTimes(createdBeforeLeave)

    // Complete old slot validation while away; keep new slot pending across Digital PDF tab too
    oldDeferred.release()
    await user.click(screen.getByRole('tab', { name: 'PDF kỹ thuật số' }))
    await user.click(screen.getByRole('tab', { name: 'PDF Scan / OCR' }))

    const oldCardBack = screen.getByRole('heading', { name: 'Phiên bản cũ' }).closest('section')!
    const newCardBack = screen.getByRole('heading', { name: 'Phiên bản mới' }).closest('section')!
    const namesIn = (card: HTMLElement) =>
      within(within(card).getByRole('list', { name: 'Sắp xếp trang ảnh' }))
        .getAllByRole('listitem')
        .map((li) => li.querySelector('.ocr-image-name')?.textContent)

    await waitFor(() => {
      expect(namesIn(oldCardBack)).toEqual(['old-2.png', 'old-1.jpg', 'old-3.jpg'])
      expect(within(oldCardBack).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()
    })
    expect(namesIn(newCardBack)).toEqual(['new-2.jpg', 'new-1.jpg'])
    expect(within(newCardBack).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeDisabled()

    // Release new slot validation after returning -> appends in drop order and enables build
    newDeferred.release()
    await waitFor(() => {
      expect(namesIn(newCardBack)).toEqual(['new-2.jpg', 'new-1.jpg', 'new-3.jpg'])
      expect(within(newCardBack).getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()
    })
  })

  it('caps queued + in-flight + staged files at 100 per slot on repeated drops while header validation is pending', async () => {
    const controller = mockController()
    render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    const dropzone = screen.getByText('Kéo thả hoặc chọn tệp PDF')
    const firstPending = makeDeferredImageFile('b1-1.jpg')
    const batch1 = [
      firstPending.file,
      ...Array.from({ length: MAX_IMAGE_COUNT - 1 }, (_, i) => makeImageFile(`b1-${i + 2}.jpg`, 512)),
    ]
    const batch2 = Array.from({ length: MAX_IMAGE_COUNT }, (_, i) => makeImageFile(`b2-${i + 1}.jpg`, 512))
    const batch2SliceSpy = vi.spyOn(batch2[0], 'slice')
    const extraOne = makeImageFile('b3-1.jpg', 512)
    const extraOneSliceSpy = vi.spyOn(extraOne, 'slice')

    // First 100-image drop starts in-flight header validation
    fireEvent.drop(dropzone, { dataTransfer: { files: batch1 } })
    expect(screen.getByText('Đang kiểm tra định dạng và kích thước ảnh…')).toBeVisible()

    // Repeated 100-image drop (and 1-image drop) while pending are rejected immediately without enqueueing
    fireEvent.drop(dropzone, { dataTransfer: { files: batch2 } })
    expect(screen.getByRole('alert')).toHaveTextContent(MAX_IMAGE_COUNT_ERROR)
    fireEvent.drop(dropzone, { dataTransfer: { files: [extraOne] } })
    expect(screen.getByRole('alert')).toHaveTextContent(MAX_IMAGE_COUNT_ERROR)

    // Let batch 1 finish -> exactly 100 images staged, rejected batches never read, limit error remains visible
    firstPending.release()
    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    await waitFor(() => {
      expect(within(list).getAllByRole('listitem')).toHaveLength(MAX_IMAGE_COUNT)
      expect(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()
    })
    expect(screen.getByRole('alert')).toHaveTextContent(MAX_IMAGE_COUNT_ERROR)
    expect(batch2SliceSpy).not.toHaveBeenCalled()
    expect(extraOneSliceSpy).not.toHaveBeenCalled()
  })

  it('reserves staged + in-flight + queued capacity in SlotImageStaging and releases capacity on failure or removal', async () => {
    const staging = new SlotImageStaging()
    staging.activate()

    // 1. Seed 30 staged images
    const seed = Array.from({ length: 30 }, (_, i) => makeImageFile(`seed-${i + 1}.jpg`, 512))
    expect(staging.enqueue(seed)).toBe(true)
    await waitFor(() => expect(staging.getSnapshot().items).toHaveLength(30))
    expect(staging.getSnapshot().pendingFileCount).toBe(0)

    // 2. Enqueue 40 in-flight + 20 queued = 90 reserved
    const inFlightHead = makeDeferredImageFile('inf-1.jpg')
    const inFlightBatch = [
      inFlightHead.file,
      ...Array.from({ length: 39 }, (_, i) => makeImageFile(`inf-${i + 2}.jpg`, 512)),
    ]
    const queuedBatch = Array.from({ length: 20 }, (_, i) => makeImageFile(`q-${i + 1}.jpg`, 512))
    expect(staging.enqueue(inFlightBatch)).toBe(true)
    expect(staging.enqueue(queuedBatch)).toBe(true)
    expect(staging.getSnapshot().pendingCount).toBe(2)
    expect(staging.getSnapshot().pendingFileCount).toBe(60)

    // 3. Batch of 11 exceeds 100 (90 + 11) -> whole batch rejected, none queued
    const overflowBatch = Array.from({ length: 11 }, (_, i) => makeImageFile(`ov-${i + 1}.jpg`, 512))
    const overflowSliceSpy = vi.spyOn(overflowBatch[0], 'slice')
    expect(staging.enqueue(overflowBatch)).toBe(false)
    expect(staging.getSnapshot().error).toBe(MAX_IMAGE_COUNT_ERROR)
    expect(staging.getSnapshot().pendingCount).toBe(2)
    expect(staging.getSnapshot().pendingFileCount).toBe(60)

    // 4. Batch of 10 fits exactly (90 + 10 = 100) -> accepted and clears previous error
    const exactFitBatch = Array.from({ length: 10 }, (_, i) => makeImageFile(`fit-${i + 1}.jpg`, 512))
    expect(staging.enqueue(exactFitBatch)).toBe(true)
    expect(staging.getSnapshot().error).toBeNull()
    expect(staging.getSnapshot().pendingCount).toBe(3)
    expect(staging.getSnapshot().pendingFileCount).toBe(70)

    // 5. Removing 1 staged item frees 1 slot immediately while in-flight/queued batches are still pending
    staging.remove(0)
    expect(staging.getSnapshot().items).toHaveLength(29)
    expect(staging.enqueue([makeImageFile('after-remove.jpg', 512)])).toBe(true)
    expect(staging.getSnapshot().pendingCount).toBe(4)
    expect(staging.getSnapshot().pendingFileCount).toBe(71)

    // 6. Another 1-file drop now exceeds 100 (29 + 71 + 1) -> rejected
    const oneTooMany = makeImageFile('over-101.jpg', 512)
    const oneTooManySliceSpy = vi.spyOn(oneTooMany, 'slice')
    expect(staging.enqueue([oneTooMany])).toBe(false)
    expect(staging.getSnapshot().error).toBe(MAX_IMAGE_COUNT_ERROR)

    // Release in-flight batch -> settles to exact 100 items, rejected files never read
    inFlightHead.release()
    await waitFor(() => expect(staging.getSnapshot().pendingCount).toBe(0))
    expect(staging.getSnapshot().items).toHaveLength(MAX_IMAGE_COUNT)
    expect(staging.getSnapshot().pendingFileCount).toBe(0)
    expect(staging.getSnapshot().error).toBe(MAX_IMAGE_COUNT_ERROR)
    expect(overflowSliceSpy).not.toHaveBeenCalled()
    expect(oneTooManySliceSpy).not.toHaveBeenCalled()

    // 7. Capacity is released when an in-flight batch fails header validation
    const failStaging = new SlotImageStaging()
    failStaging.activate()
    const badFile = new File(['not-an-image'], 'corrupt.png', { type: 'image/png' })
    const origSlice = badFile.slice.bind(badFile)
    let releaseBad!: () => void
    const badGate = new Promise<void>((resolve) => {
      releaseBad = resolve
    })
    let gated = false
    vi.spyOn(badFile, 'slice').mockImplementation((start?: number, end?: number, contentType?: string) => {
      const sliced = origSlice(start, end, contentType)
      if (!gated) {
        gated = true
        const origArrayBuffer = sliced.arrayBuffer.bind(sliced)
        Object.defineProperty(sliced, 'arrayBuffer', {
          value: async () => {
            await badGate
            return origArrayBuffer()
          },
        })
      }
      return sliced
    })
    const failingBatch = [
      badFile,
      ...Array.from({ length: 59 }, (_, i) => makeImageFile(`fail-${i + 2}.jpg`, 512)),
    ]
    const nextFifty = Array.from({ length: 50 }, (_, i) => makeImageFile(`ok-${i + 1}.jpg`, 512))
    expect(failStaging.enqueue(failingBatch)).toBe(true)
    expect(failStaging.enqueue(nextFifty)).toBe(false)
    expect(failStaging.getSnapshot().error).toBe(MAX_IMAGE_COUNT_ERROR)

    releaseBad()
    await waitFor(() => expect(failStaging.getSnapshot().pendingCount).toBe(0))
    expect(failStaging.getSnapshot().pendingFileCount).toBe(0)
    expect(failStaging.getSnapshot().items).toHaveLength(0)
    expect(failStaging.getSnapshot().error).toMatch(/Không thể đọc kích thước ảnh/)

    expect(failStaging.enqueue(nextFifty)).toBe(true)
    await waitFor(() => expect(failStaging.getSnapshot().items).toHaveLength(50))
    expect(failStaging.getSnapshot().pendingFileCount).toBe(0)
    expect(failStaging.getSnapshot().error).toBeNull()
  })

  it('never renders <img> or creates object URLs for images above 4 MP while keeping the 12-thumbnail cap', async () => {
    const user = userEvent.setup()
    const controller = mockController()
    const { unmount } = render(
      <OcrDocumentCard
        slot="old"
        label="Tài liệu PDF cần OCR"
        document={emptyDocument()}
        paired={false}
        controller={controller}
        work={null}
      />,
    )

    expect(MAX_THUMBNAIL_PIXELS).toBe(4_000_000)
    expect(MAX_THUMBNAIL_PREVIEWS).toBe(12)

    const largeFirst = makeImageFile('large-scan.jpg', 4096, 'image/jpeg', 2500, 2000) // 5 MP > 4 MP
    const exactBoundary = makeImageFile('exact-4mp.png', 2048, 'image/png', 2000, 2000) // 4 MP == cap
    const justOver = makeImageFile('just-over.jpg', 4096, 'image/jpeg', 2001, 2000) // 4.002 MP > 4 MP
    const smallPages = Array.from({ length: 13 }, (_, i) =>
      makeImageFile(`small-${i + 1}.jpg`, 1024 + i, 'image/jpeg', 800, 600),
    )

    fireEvent.drop(screen.getByText('Kéo thả hoặc chọn tệp PDF'), {
      dataTransfer: { files: [largeFirst, exactBoundary, justOver, ...smallPages] },
    })

    const list = await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(16)

    // Large images (> 4 MP) NEVER get <img> or URL.createObjectURL; show page icon + dimensions placeholder
    expect(within(rows[0]).queryByRole('img')).toBeNull()
    const largePlaceholder1 = rows[0].querySelector('.ocr-image-thumb-placeholder')
    expect(largePlaceholder1).not.toBeNull()
    expect(largePlaceholder1?.querySelector('svg')).not.toBeNull()
    expect(largePlaceholder1).toHaveTextContent('2500×2000')
    expect(largePlaceholder1).toHaveAttribute('title', '2500×2000 px')

    expect(within(rows[2]).queryByRole('img')).toBeNull()
    const largePlaceholder2 = rows[2].querySelector('.ocr-image-thumb-placeholder')
    expect(largePlaceholder2).not.toBeNull()
    expect(largePlaceholder2?.querySelector('svg')).not.toBeNull()
    expect(largePlaceholder2).toHaveTextContent('2001×2000')

    // Exact 4 MP image (2000x2000) + first 11 small images = exactly 12 <img> thumbnails
    expect(within(rows[1]).getByRole('img', { name: /exact-4mp\.png/ })).toBeVisible()
    expect(within(list).getAllByRole('img')).toHaveLength(12)
    expect(createObjectURLSpy).toHaveBeenCalledTimes(12)
    const urlTargets = createObjectURLSpy.mock.calls.map(([arg]: unknown[]) => arg)
    expect(urlTargets).not.toContain(largeFirst)
    expect(urlTargets).not.toContain(justOver)
    expect(urlTargets).toContain(exactBoundary)

    // Small images beyond the 12-thumbnail cap (small-12, small-13 -> rows 14, 15) show page-number placeholders
    expect(within(rows[14]).queryByRole('img')).toBeNull()
    expect(rows[14].querySelector('.ocr-image-thumb-placeholder')).toHaveTextContent('15')
    expect(within(rows[15]).queryByRole('img')).toBeNull()
    expect(rows[15].querySelector('.ocr-image-thumb-placeholder')).toHaveTextContent('16')

    // Removing exact-4mp.png revokes its URL and promotes small-12 without ever creating URLs for large images
    await user.click(within(rows[1]).getByRole('button', { name: 'Xóa' }))
    expect(within(list).getAllByRole('img')).toHaveLength(12)
    expect(createObjectURLSpy).toHaveBeenCalledTimes(13)
    expect(createObjectURLSpy.mock.calls.map(([arg]: unknown[]) => arg)).not.toContain(largeFirst)
    expect(createObjectURLSpy.mock.calls.map(([arg]: unknown[]) => arg)).not.toContain(justOver)

    unmount()
    expect(revokeObjectURLSpy).toHaveBeenCalledTimes(13)
  })

  it('keeps PDF build single-flight across top-level tab switches and releases the lock only when encoder settles', async () => {
    vi.stubEnv('VITE_OCR_FIRST_CLASS_ENABLED', '1')
    const sampleJpeg = createTextPageJpeg(['SINGLE FLIGHT'], { width: 300, height: 150, scale: 2, colorSpace: 'rgb' })

    const pendingBitmaps: {
      resolve: (bitmap: { width: number; height: number; close: ReturnType<typeof vi.fn> }) => void
      reject: (reason?: unknown) => void
    }[] = []
    const createImageBitmapMock = vi.fn(
      () =>
        new Promise<{ width: number; height: number; close: ReturnType<typeof vi.fn> }>((resolve, reject) => {
          pendingBitmaps.push({ resolve, reject })
        }),
    )
    vi.stubGlobal('createImageBitmap', createImageBitmapMock)

    const origCreateElement = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
      if (tagName === 'canvas') {
        const blob = new Blob([new Uint8Array(sampleJpeg.jpeg)], { type: 'image/jpeg' })
        return {
          width: 0,
          height: 0,
          getContext: () => ({ fillStyle: '', fillRect: vi.fn(), drawImage: vi.fn() }),
          toBlob: (cb: BlobCallback) => cb(blob),
        } as unknown as HTMLCanvasElement
      }
      return origCreateElement(tagName)
    })

    let postCount = 0
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      if (url === '/api/v1/ocr/sessions' && init.method === 'POST') {
        postCount++
        const form = init.body as FormData
        const uploaded = form.get('file') as File
        return Response.json({
          session_token: 'a'.repeat(43),
          session: {
            session_id: `ocr_single_flight_0${postCount}`,
            kind: String(form.get('kind')),
            filename: uploaded.name,
            page_count: 2,
            revision: 'rev-1',
            selection: null,
            expires_at: '2027-01-01T00:00:00Z',
            active: null,
            pages: [],
          },
        }, { status: 201 })
      }
      if (init.method === 'DELETE') return new Response(null, { status: 204 })
      return Response.json({ error_code: 'OCR_SESSION_NOT_FOUND', detail: 'probe' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    render(<App />)

    await user.click(await screen.findByRole('tab', { name: 'PDF Scan / OCR' }))
    fireEvent.drop(screen.getByText('Kéo thả hoặc chọn tệp PDF'), {
      dataTransfer: { files: [makeImageFile('p1.jpg'), makeImageFile('p2.png', 1024, 'image/png')] },
    })
    await screen.findByRole('list', { name: 'Sắp xếp trang ảnh' })

    // 1. Start build -> encode begins (1 createImageBitmap call), button disabled with "Đang tạo…"
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    await waitFor(() => expect(createImageBitmapMock).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('button', { name: 'Đang tạo tài liệu từ ảnh…' })).toBeDisabled()

    // 2. Switch away to Văn bản tab and return while encoder is STILL running
    await user.click(screen.getByRole('tab', { name: 'Văn bản' }))
    expect(screen.queryByRole('heading', { name: 'Sắp xếp trang ảnh' })).toBeNull()
    await user.click(screen.getByRole('tab', { name: 'PDF Scan / OCR' }))

    // Button remains disabled with "Đang tạo tài liệu từ ảnh…"; clicking does not start a second encode
    const buildingBtn = screen.getByRole('button', { name: 'Đang tạo tài liệu từ ảnh…' })
    expect(buildingBtn).toBeDisabled()
    expect(screen.getByText('Đang nén và tạo tệp PDF từ 2 ảnh…')).toBeVisible()
    fireEvent.click(buildingBtn)
    expect(createImageBitmapMock).toHaveBeenCalledTimes(1)

    // 3. Reject encoder -> lock releases ONLY on error settlement, alert shown, button re-enabled for retry
    pendingBitmaps.shift()!.reject(new Error('decode failed'))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Không thể đọc ảnh/)
    expect(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' })).toBeEnabled()
    expect(postCount).toBe(0)

    // 4. Retry build, switch to PDF kỹ thuật số tab and back while still encoding -> still single-flight
    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))
    await waitFor(() => expect(createImageBitmapMock).toHaveBeenCalledTimes(2))
    await user.click(screen.getByRole('tab', { name: 'PDF kỹ thuật số' }))
    await user.click(screen.getByRole('tab', { name: 'PDF Scan / OCR' }))
    expect(screen.getByRole('button', { name: 'Đang tạo tài liệu từ ảnh…' })).toBeDisabled()
    expect(createImageBitmapMock).toHaveBeenCalledTimes(2)

    // 5. Resolve page 1 then page 2 -> single upload succeeds and staged list clears
    pendingBitmaps.shift()!.resolve({ width: 300, height: 150, close: vi.fn() })
    await waitFor(() => expect(createImageBitmapMock).toHaveBeenCalledTimes(3))
    pendingBitmaps.shift()!.resolve({ width: 300, height: 150, close: vi.fn() })

    await waitFor(() => expect(screen.queryByRole('list', { name: 'Sắp xếp trang ảnh' })).toBeNull())
    expect(await screen.findByText('scan-images.pdf')).toBeVisible()
    expect(postCount).toBe(1)
  })

  it('reuses the same in-flight promise per slot, enforces workspace single-flight across slots, and holds lock until encoder settles even after dispose', async () => {
    const sampleJpeg = createTextPageJpeg(['LOCK'], { width: 300, height: 150, scale: 2, colorSpace: 'rgb' })
    const coordinator = new WorkspaceBuildCoordinator()
    const oldStaging = new SlotImageStaging({ coordinator })
    const newStaging = new SlotImageStaging({ coordinator })
    oldStaging.activate()
    newStaging.activate()

    oldStaging.enqueue([makeImageFile('old-1.jpg'), makeImageFile('old-2.jpg')])
    newStaging.enqueue([makeImageFile('new-1.jpg')])
    await waitFor(() => {
      expect(oldStaging.getSnapshot().items).toHaveLength(2)
      expect(newStaging.getSnapshot().items).toHaveLength(1)
    })

    // 1. Same slot re-entry reuses exact same in-flight promise (buildPdf & buildAndUpload)
    let releaseOldEncode!: () => void
    const oldGate = new Promise<void>((resolve) => {
      releaseOldEncode = resolve
    })
    const oldEncoder: ImageEncoder = vi.fn(async (file) => {
      if (file.name === 'old-1.jpg') await oldGate
      return sampleJpeg
    })
    const uploadMock = vi.fn(async () => true)

    const run1 = oldStaging.buildAndUpload({ slot: 'old', encodeImage: oldEncoder, upload: uploadMock })
    const run2 = oldStaging.buildAndUpload({ slot: 'old', encodeImage: oldEncoder, upload: uploadMock })
    expect(run2).toBe(run1)

    const pdf1 = oldStaging.buildPdf(oldEncoder)
    const pdf2 = oldStaging.buildPdf(oldEncoder)
    expect(pdf1).not.toBeNull()
    expect(pdf2).toBe(pdf1)
    expect(oldEncoder).toHaveBeenCalledTimes(1)
    expect(oldStaging.getSnapshot().building).toBe(true)

    // 2. Other slot in same workspace sees otherSlotBuilding=true and cannot start a concurrent encode
    expect(newStaging.getSnapshot().otherSlotBuilding).toBe(true)
    const otherEncoder: ImageEncoder = vi.fn(async () => sampleJpeg)
    expect(newStaging.buildPdf(otherEncoder)).toBeNull()
    expect(otherEncoder).not.toHaveBeenCalled()

    // 3. Releasing old encoder completes upload once and unlocks both slots
    releaseOldEncode()
    expect(await run1).toBe(true)
    expect(oldEncoder).toHaveBeenCalledTimes(2)
    expect(uploadMock).toHaveBeenCalledTimes(1)
    expect(oldStaging.getSnapshot().building).toBe(false)
    expect(newStaging.getSnapshot().otherSlotBuilding).toBe(false)

    // 4. Even if dispose() aborts mid-encode, lock stays held until active encoder settles
    let releaseNewEncode!: () => void
    const newGate = new Promise<void>((resolve) => {
      releaseNewEncode = resolve
    })
    const heldNewEncoder: ImageEncoder = vi.fn(async () => {
      await newGate
      return sampleJpeg
    })
    const newBuild = newStaging.buildPdf(heldNewEncoder)!
    expect(newBuild).not.toBeNull()
    expect(newStaging.getSnapshot().building).toBe(true)

    newStaging.dispose()
    await Promise.resolve()
    // Lock MUST NOT release before heldNewEncoder settles
    expect(newStaging.getSnapshot().building).toBe(true)
    expect(oldStaging.getSnapshot().otherSlotBuilding).toBe(true)

    releaseNewEncode()
    await expect(newBuild).rejects.toThrow()
    expect(newStaging.getSnapshot().building).toBe(false)
    expect(oldStaging.getSnapshot().otherSlotBuilding).toBe(false)
  })
})
