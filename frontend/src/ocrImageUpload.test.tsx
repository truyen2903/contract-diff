import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { OcrDocumentCard } from './components/OcrDocumentCard'
import { MAX_THUMBNAIL_PREVIEWS } from './components/OcrImageOrderList'
import { OcrModeTab } from './components/OcrModeTab'
import {
  IMAGE_PDF_FILENAME,
  IMAGE_TOO_LARGE_PIXELS_ERROR,
  MAX_IMAGE_BYTES,
  MIXED_SELECTION_ERROR,
  type ImageEncoder,
  type PdfImagePage,
} from './imagePdf'
import { OCR_LABEL } from './ocr'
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
})
