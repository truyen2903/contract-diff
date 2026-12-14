import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { OcrDocumentCard } from './components/OcrDocumentCard'
import {
  IMAGE_PDF_FILENAME,
  MAX_IMAGE_BYTES,
  MIXED_SELECTION_ERROR,
  type ImageEncoder,
  type PdfImagePage,
} from './imagePdf'
import { OCR_LABEL } from './ocr'
import type { OcrDocument, OcrWorkspaceController } from './ocrWorkspace'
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
    upload: vi.fn(async () => undefined),
    close: vi.fn(async () => undefined),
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

function makeImageFile(name: string, size = 2048, type = 'image/jpeg'): File {
  const file = new File(['img'], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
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

    expect(screen.getByRole('heading', { name: 'Sắp xếp trang ảnh' })).toBeVisible()
    const list = screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })
    const items = within(list).getAllByRole('listitem')
    expect(items).toHaveLength(2)

    expect(createObjectURLSpy).toHaveBeenCalledTimes(2)
    const thumb1 = within(items[0]).getByRole('img', { name: /trang-1\.jpg/ })
    const thumb2 = within(items[1]).getByRole('img', { name: /trang-2\.png/ })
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

    const list = screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })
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
    const upload = vi.fn(async () => undefined)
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

    const list = screen.getByRole('list', { name: 'Sắp xếp trang ảnh' })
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

    await user.click(screen.getByRole('button', { name: 'Tạo tài liệu từ ảnh' }))

    expect(await screen.findByText('scan-images.pdf')).toBeVisible()
    expect(await screen.findByText(/^2 trang ·/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Bắt đầu nhận dạng OCR' })).toBeEnabled()

    const createCall = fetchMock.mock.calls.find(([url, init]) => url === '/api/v1/ocr/sessions' && init.method === 'POST')
    expect(createCall).toBeDefined()
    const form = createCall![1].body as FormData
    expect(form.get('kind')).toBe('SCAN')
    expect((form.get('file') as File).name).toBe('scan-images.pdf')
  })
})
