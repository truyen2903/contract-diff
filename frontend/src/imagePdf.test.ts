import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  buildPdf,
  encodeImage,
  IMAGE_PDF_FILENAME,
  ImagePdfError,
  imagesToPdfFile,
  MAX_IMAGE_BYTES,
  MAX_IMAGE_COUNT,
  MAX_OUTPUT_PDF_BYTES,
  MIXED_SELECTION_ERROR,
  PDF_COMPRESSION_STEPS,
  validateIntakeSelection,
  type PdfImagePage,
} from './imagePdf'
import { createTextPageJpeg } from './test/sampleJpeg'

const latin1Decoder = new TextDecoder('latin1')

function parsePdfStructure(bytes: Uint8Array) {
  const text = latin1Decoder.decode(bytes)
  expect(text.startsWith('%PDF-1.4\n')).toBe(true)
  expect(text.trimEnd().endsWith('%%EOF')).toBe(true)

  const startxrefMatch = /startxref\n(\d+)\n%%EOF\s*$/.exec(text)
  expect(startxrefMatch).not.toBeNull()
  const xrefOffset = Number(startxrefMatch![1])
  expect(text.slice(xrefOffset, xrefOffset + 5)).toBe('xref\n')

  const xrefHeader = /^xref\n0 (\d+)\n/.exec(text.slice(xrefOffset))
  expect(xrefHeader).not.toBeNull()
  const objectCount = Number(xrefHeader![1])

  const trailerMatch = /trailer\n<<\s*\/Size (\d+) \/Root (\d+) 0 R\s*>>\nstartxref/.exec(text.slice(xrefOffset))
  expect(trailerMatch).not.toBeNull()
  expect(Number(trailerMatch![1])).toBe(objectCount)
  expect(Number(trailerMatch![2])).toBe(1)

  const tableStart = xrefOffset + xrefHeader![0].length
  const offsets: number[] = []
  for (let id = 0; id < objectCount; id++) {
    const entry = text.slice(tableStart + id * 20, tableStart + (id + 1) * 20)
    expect(entry).toHaveLength(20)
    if (id === 0) {
      expect(entry).toBe('0000000000 65535 f \n')
      offsets.push(0)
    } else {
      const parsed = /^(\d{10}) 00000 n \n$/.exec(entry)
      expect(parsed, `invalid xref entry for object ${id}: ${JSON.stringify(entry)}`).not.toBeNull()
      const offset = Number(parsed![1])
      expect(text.slice(offset, offset + `${id} 0 obj\n`.length)).toBe(`${id} 0 obj\n`)
      offsets.push(offset)
    }
  }

  function objectSlice(id: number): string {
    const start = offsets[id]
    const nextStart = id + 1 < objectCount ? offsets[id + 1] : xrefOffset
    return text.slice(start, nextStart)
  }

  const catalog = objectSlice(1)
  expect(catalog).toContain('/Type /Catalog')
  expect(catalog).toContain('/Pages 2 0 R')

  const pagesDict = objectSlice(2)
  const countMatch = /\/Count (\d+)/.exec(pagesDict)
  expect(countMatch).not.toBeNull()
  const pageCount = Number(countMatch![1])

  const pages = []
  for (let i = 0; i < pageCount; i++) {
    const pageId = 3 + i * 3
    const imgId = 4 + i * 3
    const contentId = 5 + i * 3

    const pageObj = objectSlice(pageId)
    const mediaBoxMatch = /\/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]/.exec(pageObj)
    expect(mediaBoxMatch).not.toBeNull()
    expect(pageObj).toContain(`/Im0 ${imgId} 0 R`)
    expect(pageObj).toContain(`/Contents ${contentId} 0 R`)

    const imgObj = objectSlice(imgId)
    const widthMatch = /\/Width (\d+)/.exec(imgObj)
    const heightMatch = /\/Height (\d+)/.exec(imgObj)
    const colorSpaceMatch = /\/ColorSpace \/(DeviceRGB|DeviceGray|DeviceCMYK)/.exec(imgObj)
    const lengthMatch = /\/Length (\d+)/.exec(imgObj)
    expect(widthMatch).not.toBeNull()
    expect(heightMatch).not.toBeNull()
    expect(colorSpaceMatch).not.toBeNull()
    expect(lengthMatch).not.toBeNull()
    expect(imgObj).toContain('/Filter /DCTDecode')

    const streamMarker = 'stream\n'
    const streamHeaderIdx = imgObj.indexOf(streamMarker)
    expect(streamHeaderIdx).toBeGreaterThan(-1)
    const jpegStart = offsets[imgId] + streamHeaderIdx + streamMarker.length
    const jpegLength = Number(lengthMatch![1])
    const jpegBytes = bytes.slice(jpegStart, jpegStart + jpegLength)
    expect(text.slice(jpegStart + jpegLength, jpegStart + jpegLength + '\nendstream'.length)).toBe('\nendstream')

    const contentObj = objectSlice(contentId)
    expect(contentObj).toContain(`${mediaBoxMatch![1]} 0 0 ${mediaBoxMatch![2]} 0 0 cm`)
    expect(contentObj).toContain('/Im0 Do')

    pages.push({
      mediaBox: [0, 0, Number(mediaBoxMatch![1]), Number(mediaBoxMatch![2])],
      width: Number(widthMatch![1]),
      height: Number(heightMatch![1]),
      colorSpace: colorSpaceMatch![1],
      jpegBytes,
    })
  }

  return { objectCount, xrefOffset, pageCount, pages }
}

function makeSizedFile(name: string, size: number, type: string): File {
  const file = new File(['x'], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

describe('buildPdf (pure PDF 1.4 writer)', () => {
  it('writes a valid single-page PDF 1.4 with 300 dpi MediaBox and exact xref offsets', () => {
    const sample = createTextPageJpeg(['PAGE 1 TEST'], { width: 600, height: 300, scale: 4, colorSpace: 'rgb' })
    const pdf = buildPdf([sample])
    const parsed = parsePdfStructure(pdf)

    expect(parsed.pageCount).toBe(1)
    expect(parsed.pages).toHaveLength(1)
    expect(parsed.pages[0].mediaBox).toEqual([0, 0, 144, 72])
    expect(parsed.pages[0].width).toBe(600)
    expect(parsed.pages[0].height).toBe(300)
    expect(parsed.pages[0].colorSpace).toBe('DeviceRGB')
    expect(parsed.pages[0].jpegBytes).toEqual(sample.jpeg)
  })

  it('writes multi-page PDFs supporting both DeviceRGB and DeviceGray JPEGs and exact A4 300 dpi MediaBox', () => {
    const page1 = createTextPageJpeg(['CLAUSE 1'], { width: 320, height: 160, scale: 3, colorSpace: 'rgb' })
    const page2 = createTextPageJpeg(['CLAUSE 2'], { width: 240, height: 320, scale: 3, colorSpace: 'gray' })
    const page3 = { jpeg: page1.jpeg, width: 2480, height: 3508 }

    const pdf = buildPdf([page1, page2, page3])
    const parsed = parsePdfStructure(pdf)

    expect(parsed.pageCount).toBe(3)
    expect(parsed.pages[0].colorSpace).toBe('DeviceRGB')
    expect(parsed.pages[0].mediaBox).toEqual([0, 0, 76.8, 38.4])
    expect(parsed.pages[1].colorSpace).toBe('DeviceGray')
    expect(parsed.pages[1].mediaBox).toEqual([0, 0, 57.6, 76.8])
    expect(parsed.pages[1].jpegBytes).toEqual(page2.jpeg)
    expect(parsed.pages[2].colorSpace).toBe('DeviceRGB')
    expect(parsed.pages[2].mediaBox).toEqual([0, 0, 595.2, 841.92])
  })

  it('rejects empty page list and invalid dimensions', () => {
    expect(() => buildPdf([])).toThrow(ImagePdfError)
    expect(() => buildPdf([{ jpeg: new Uint8Array([0xff, 0xd8]), width: 0, height: 100 }])).toThrow(ImagePdfError)
    expect(() => buildPdf([{ jpeg: new Uint8Array(), width: 100, height: 100 }])).toThrow(ImagePdfError)
  })
})

describe('imagesToPdfFile (adaptive compression and limits)', () => {
  const tinyJpeg = createTextPageJpeg(['OK'], { width: 120, height: 80, scale: 2, colorSpace: 'rgb' }).jpeg

  it('builds scan-images.pdf on first pass (3600px, quality 0.85) when within 15 MiB', async () => {
    const calls: { name: string; maxLongSide?: number; quality?: number }[] = []
    const mockEncode = vi.fn(async (file: File, maxLongSide?: number, quality?: number): Promise<PdfImagePage> => {
      calls.push({ name: file.name, maxLongSide, quality })
      return { jpeg: tinyJpeg, width: 1200, height: 800 }
    })

    const f1 = new File(['a'], 'p1.jpg', { type: 'image/jpeg' })
    const f2 = new File(['b'], 'p2.png', { type: 'image/png' })
    const out = await imagesToPdfFile([f1, f2], { encodeImage: mockEncode })

    expect(out).toBeInstanceOf(File)
    expect(out.name).toBe(IMAGE_PDF_FILENAME)
    expect(out.type).toBe('application/pdf')
    expect(calls).toEqual([
      { name: 'p1.jpg', maxLongSide: 3600, quality: 0.85 },
      { name: 'p2.png', maxLongSide: 3600, quality: 0.85 },
    ])

    const bytes = new Uint8Array(await out.arrayBuffer())
    const parsed = parsePdfStructure(bytes)
    expect(parsed.pageCount).toBe(2)
  })

  it('steps JPEG quality 0.85 -> 0.7 -> 0.55 when PDF exceeds the byte limit', async () => {
    const qualities: number[] = []
    const mockEncode = vi.fn(async (_file: File, _maxLongSide = 3600, quality = 0.85): Promise<PdfImagePage> => {
      qualities.push(quality)
      const size = quality > 0.6 ? 6000 : 1200
      return { jpeg: new Uint8Array(size).fill(0x42), width: 300, height: 300 }
    })

    const file = new File(['img'], 'scan.jpg', { type: 'image/jpeg' })
    const out = await imagesToPdfFile([file], { encodeImage: mockEncode, maxPdfBytes: 4000 })

    expect(qualities).toEqual([0.85, 0.7, 0.55])
    expect(out.size).toBeLessThanOrEqual(4000)
    expect(out.name).toBe('scan-images.pdf')
  })

  it('downscales after quality 0.55 still exceeds limit, and errors cleanly if never small enough', async () => {
    const attempts: { maxLongSide: number; quality: number }[] = []
    const downscaleEncode = vi.fn(async (_file: File, maxLongSide = 3600, quality = 0.85): Promise<PdfImagePage> => {
      attempts.push({ maxLongSide, quality })
      const size = maxLongSide >= 2400 ? 6000 : 800
      return { jpeg: new Uint8Array(size).fill(0x21), width: maxLongSide, height: maxLongSide }
    })

    const file = new File(['img'], 'huge.png', { type: 'image/png' })
    const out = await imagesToPdfFile([file], { encodeImage: downscaleEncode, maxPdfBytes: 4000 })
    expect(attempts).toEqual([
      { maxLongSide: 3600, quality: 0.85 },
      { maxLongSide: 3600, quality: 0.7 },
      { maxLongSide: 3600, quality: 0.55 },
      { maxLongSide: 2400, quality: 0.55 },
      { maxLongSide: 1800, quality: 0.55 },
    ])
    expect(out.size).toBeLessThanOrEqual(4000)

    const alwaysTooBig = vi.fn(async (): Promise<PdfImagePage> => ({
      jpeg: new Uint8Array(10_000),
      width: 1000,
      height: 1000,
    }))
    await expect(imagesToPdfFile([file], { encodeImage: alwaysTooBig, maxPdfBytes: 4000 }))
      .rejects.toThrow(/vượt quá giới hạn 15 MiB/i)
    expect(alwaysTooBig).toHaveBeenCalledTimes(PDF_COMPRESSION_STEPS.length)
  })

  it('enforces per-image 15 MiB limit and max 100 images limit', async () => {
    const mockEncode = vi.fn(async (): Promise<PdfImagePage> => ({ jpeg: tinyJpeg, width: 100, height: 100 }))

    const oversized = makeSizedFile('giant.jpg', MAX_IMAGE_BYTES + 1, 'image/jpeg')
    await expect(imagesToPdfFile([oversized], { encodeImage: mockEncode }))
      .rejects.toThrow(/vượt quá giới hạn 15 MiB/i)

    const tooMany = Array.from({ length: MAX_IMAGE_COUNT + 1 }, (_, i) =>
      new File(['a'], `page-${i + 1}.jpg`, { type: 'image/jpeg' }),
    )
    await expect(imagesToPdfFile(tooMany, { encodeImage: mockEncode }))
      .rejects.toThrow(/Tối đa 100 ảnh/i)

    expect(mockEncode).not.toHaveBeenCalled()
    expect(MAX_OUTPUT_PDF_BYTES).toBe(15 * 1024 * 1024)
  })
})

describe('encodeImage (browser bitmap/canvas pipeline)', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('uses createImageBitmap with from-image orientation, fills white background, downscales, and closes bitmap', async () => {
    const close = vi.fn()
    const createImageBitmapMock = vi.fn(async () => ({ width: 4800, height: 2400, close }))
    vi.stubGlobal('createImageBitmap', createImageBitmapMock)

    const calls: string[] = []
    let assignedFillStyle = ''
    const fakeCtx = {
      set fillStyle(val: string) {
        assignedFillStyle = val
        calls.push(`fillStyle:${val}`)
      },
      get fillStyle() {
        return assignedFillStyle
      },
      fillRect: vi.fn((x: number, y: number, w: number, h: number) => {
        calls.push(`fillRect:${x},${y},${w},${h}`)
      }),
      drawImage: vi.fn((_img: unknown, x: number, y: number, w: number, h: number) => {
        calls.push(`drawImage:${x},${y},${w},${h}`)
      }),
    }

    const fakeBlob = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: 'image/jpeg' })
    const toBlob = vi.fn((cb: BlobCallback, _type?: string, _quality?: number) => cb(fakeBlob))
    const origCreateElement = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
      if (tagName === 'canvas') {
        return {
          width: 0,
          height: 0,
          getContext: () => fakeCtx,
          toBlob,
        } as unknown as HTMLCanvasElement
      }
      return origCreateElement(tagName)
    })

    const pngFile = new File(['png'], 'transparent.png', { type: 'image/png' })
    const encoded = await encodeImage(pngFile, 3600, 0.7)

    expect(createImageBitmapMock).toHaveBeenCalledWith(pngFile, { imageOrientation: 'from-image' })
    expect(encoded.width).toBe(3600)
    expect(encoded.height).toBe(1800)
    expect(encoded.jpeg).toEqual(new Uint8Array([0xff, 0xd8, 0xff, 0xd9]))
    expect(calls).toEqual([
      'fillStyle:#ffffff',
      'fillRect:0,0,3600,1800',
      'drawImage:0,0,3600,1800',
    ])
    expect(toBlob).toHaveBeenCalledWith(expect.any(Function), 'image/jpeg', 0.7)
    expect(close).toHaveBeenCalledTimes(1)
  })
})

describe('validateIntakeSelection', () => {
  it('rejects mixed PDF and images with the exact Vietnamese error', () => {
    const pdf = new File(['%PDF'], 'doc.pdf', { type: 'application/pdf' })
    const img = new File(['jpg'], 'page1.jpg', { type: 'image/jpeg' })

    expect(validateIntakeSelection([pdf, img], 0)).toEqual({
      kind: 'error',
      message: MIXED_SELECTION_ERROR,
    })
    expect(validateIntakeSelection([pdf], 2)).toEqual({
      kind: 'error',
      message: MIXED_SELECTION_ERROR,
    })
  })

  it('validates image count, per-image size, multiple PDFs, and unsupported extensions', () => {
    const pdf1 = new File(['%PDF'], 'a.pdf', { type: 'application/pdf' })
    const pdf2 = new File(['%PDF'], 'b.pdf', { type: 'application/pdf' })
    const jpg = new File(['a'], 'p1.jpeg', { type: 'image/jpeg' })
    const png = new File(['b'], 'p2.PNG', { type: 'image/png' })
    const txt = new File(['c'], 'notes.txt', { type: 'text/plain' })
    const huge = makeSizedFile('huge.png', MAX_IMAGE_BYTES + 1, 'image/png')

    expect(validateIntakeSelection([pdf1])).toEqual({ kind: 'pdf', file: pdf1 })
    expect(validateIntakeSelection([jpg, png])).toEqual({ kind: 'images', files: [jpg, png] })
    expect(validateIntakeSelection([pdf1, pdf2])).toEqual({
      kind: 'error',
      message: 'Chỉ chọn một tệp PDF cho mỗi tài liệu.',
    })
    expect(validateIntakeSelection([txt])).toEqual({
      kind: 'error',
      message: 'Chỉ hỗ trợ tệp PDF hoặc ảnh JPG, JPEG, PNG.',
    })
    expect(validateIntakeSelection([huge])).toEqual({
      kind: 'error',
      message: 'Ảnh “huge.png” vượt quá giới hạn 15 MiB.',
    })
    expect(validateIntakeSelection([jpg, png], 99)).toEqual({
      kind: 'error',
      message: 'Tối đa 100 ảnh cho mỗi tài liệu.',
    })
  })
})
