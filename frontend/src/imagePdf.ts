export const MAX_IMAGE_BYTES = 15 * 1024 * 1024
export const MAX_IMAGE_COUNT = 100
export const MAX_IMAGE_PIXELS = 40_000_000
export const MAX_OUTPUT_PDF_BYTES = 15 * 1024 * 1024
export const DEFAULT_MAX_LONG_SIDE = 3600
export const IMAGE_PDF_FILENAME = 'scan-images.pdf'
export const MIXED_SELECTION_ERROR = 'Chọn PDF hoặc ảnh, không chọn cả hai'
export const IMAGE_TOO_LARGE_PIXELS_ERROR = 'Ảnh quá lớn (> 40 MP)'
export const MAX_IMAGE_COUNT_ERROR = `Tối đa ${MAX_IMAGE_COUNT} ảnh cho mỗi tài liệu.`

export const PDF_COMPRESSION_STEPS: readonly { readonly maxLongSide: number; readonly quality: number }[] = [
  { maxLongSide: DEFAULT_MAX_LONG_SIDE, quality: 0.85 },
  { maxLongSide: DEFAULT_MAX_LONG_SIDE, quality: 0.7 },
  { maxLongSide: DEFAULT_MAX_LONG_SIDE, quality: 0.55 },
  { maxLongSide: 2400, quality: 0.55 },
  { maxLongSide: 1800, quality: 0.55 },
  { maxLongSide: 1200, quality: 0.55 },
  { maxLongSide: 900, quality: 0.5 },
]

export interface ImageDimensions {
  width: number
  height: number
}

export interface PdfImagePage {
  jpeg: Uint8Array
  width: number
  height: number
}

export type ImageEncoder = (
  file: File,
  maxLongSide?: number,
  quality?: number,
) => Promise<PdfImagePage>

export type ImagePdfErrorCode =
  | 'EMPTY_IMAGES'
  | 'TOO_MANY_IMAGES'
  | 'IMAGE_TOO_LARGE'
  | 'IMAGE_DECODE_FAILED'
  | 'PDF_TOO_LARGE'

export class ImagePdfError extends Error {
  readonly code: ImagePdfErrorCode

  constructor(code: ImagePdfErrorCode, message: string) {
    super(message)
    this.name = 'ImagePdfError'
    this.code = code
  }
}

export interface BuildPdfFromImagesOptions {
  encodeImage?: ImageEncoder
  maxPdfBytes?: number
  maxImageBytes?: number
  maxImages?: number
  filename?: string
  signal?: AbortSignal
}

export type IntakeFileKind = 'pdf' | 'image' | 'unsupported'

export type IntakeSelectionResult =
  | { kind: 'empty' }
  | { kind: 'pdf'; file: File }
  | { kind: 'images'; files: File[] }
  | { kind: 'error'; message: string }

const textEncoder = new TextEncoder()
const PDF_BINARY_COMMENT = new Uint8Array([0x25, 0xe2, 0xe3, 0xcf, 0xd3, 0x0a])
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] as const
const HEADER_CHUNK_BYTES = 65_536
const MAX_JPEG_HEADER_HOPS = 512

type JpegScanResult =
  | { kind: 'sof'; width: number; height: number; precision: number; components: number }
  | { kind: 'need_more'; nextOffset: number }
  | { kind: 'invalid' }

function asciiBytes(text: string): Uint8Array {
  return textEncoder.encode(text)
}

function formatPdfNumber(value: number): string {
  if (!Number.isFinite(value) || Math.abs(value) < 1e-6) return '0'
  return value.toFixed(4).replace(/\.?0+$/, '')
}

function scanJpegSegments(bytes: Uint8Array, initialOffset: number): JpegScanResult {
  let offset = initialOffset
  while (offset < bytes.length) {
    const markerStart = offset
    if (bytes[offset] !== 0xff) return { kind: 'invalid' }
    while (offset < bytes.length && bytes[offset] === 0xff) offset++
    if (offset >= bytes.length) return { kind: 'need_more', nextOffset: markerStart }
    const marker = bytes[offset++]
    if (marker === 0x00 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd9)) {
      if (marker === 0xd9) return { kind: 'invalid' }
      continue
    }
    if (marker === 0xda) return { kind: 'invalid' }
    if (offset + 2 > bytes.length) return { kind: 'need_more', nextOffset: markerStart }
    const segmentLength = (bytes[offset] << 8) | bytes[offset + 1]
    if (segmentLength < 2) return { kind: 'invalid' }
    const isSof = marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc
    if (isSof) {
      if (segmentLength < 8) return { kind: 'invalid' }
      if (offset + 8 > bytes.length) return { kind: 'need_more', nextOffset: markerStart }
      const precision = bytes[offset + 2]
      const height = (bytes[offset + 3] << 8) | bytes[offset + 4]
      const width = (bytes[offset + 5] << 8) | bytes[offset + 6]
      const components = bytes[offset + 7]
      return { kind: 'sof', width, height, precision, components }
    }
    const nextOffset = offset + segmentLength
    if (nextOffset > bytes.length) return { kind: 'need_more', nextOffset }
    offset = nextOffset
  }
  return { kind: 'need_more', nextOffset: offset }
}

function detectJpegInfo(jpeg: Uint8Array): {
  colorSpace: 'DeviceRGB' | 'DeviceGray' | 'DeviceCMYK'
  bitsPerComponent: number
} {
  if (jpeg.length >= 2 && jpeg[0] === 0xff && jpeg[1] === 0xd8) {
    const scan = scanJpegSegments(jpeg, 2)
    if (scan.kind === 'sof') {
      const colorSpace = scan.components === 1 ? 'DeviceGray' : scan.components === 4 ? 'DeviceCMYK' : 'DeviceRGB'
      const bitsPerComponent = scan.precision === 8 || scan.precision === 12 ? scan.precision : 8
      return { colorSpace, bitsPerComponent }
    }
  }
  return { colorSpace: 'DeviceRGB', bitsPerComponent: 8 }
}

function parsePngDimensions(bytes: Uint8Array): ImageDimensions | null {
  if (bytes.length < 24) return null
  for (let i = 0; i < PNG_SIGNATURE.length; i++) {
    if (bytes[i] !== PNG_SIGNATURE[i]) return null
  }
  // IHDR chunk tag at bytes 12..15, width/height big-endian uint32 at bytes 16..24
  if (bytes[12] !== 0x49 || bytes[13] !== 0x48 || bytes[14] !== 0x44 || bytes[15] !== 0x52) {
    return null
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const width = view.getUint32(16, false)
  const height = view.getUint32(20, false)
  if (width <= 0 || height <= 0) return null
  return { width, height }
}

/**
 * Sniffs pixel dimensions directly from PNG (IHDR bytes 16..24) or JPEG (SOF segment)
 * headers without decoding pixel data.
 */
export async function sniffImageDimensions(file: Blob): Promise<ImageDimensions | null> {
  const head = await blobToUint8Array(file.slice(0, HEADER_CHUNK_BYTES))
  if (head.length < 2) return null

  if (head[0] === PNG_SIGNATURE[0] && head[1] === PNG_SIGNATURE[1]) {
    return parsePngDimensions(head)
  }

  if (head[0] === 0xff && head[1] === 0xd8) {
    let baseOffset = 0
    let chunk = head
    let startOffset = 2
    for (let hop = 0; hop < MAX_JPEG_HEADER_HOPS; hop++) {
      const scan = scanJpegSegments(chunk, startOffset)
      if (scan.kind === 'sof') {
        return scan.width > 0 && scan.height > 0 ? { width: scan.width, height: scan.height } : null
      }
      if (scan.kind === 'invalid') return null
      if (chunk.length < HEADER_CHUNK_BYTES && scan.nextOffset <= chunk.length) return null
      const absoluteNext = baseOffset + scan.nextOffset
      if (absoluteNext <= baseOffset) return null
      const nextChunk = await blobToUint8Array(file.slice(absoluteNext, absoluteNext + HEADER_CHUNK_BYTES))
      if (nextChunk.length === 0) return null
      baseOffset = absoluteNext
      chunk = nextChunk
      startOffset = 0
    }
  }

  return null
}

/**
 * Validates that an image file has a readable PNG/JPEG header and does not exceed the pixel budget.
 */
export async function validateImageDimensions(
  file: File,
  maxPixels = MAX_IMAGE_PIXELS,
): Promise<ImageDimensions> {
  const dims = await sniffImageDimensions(file)
  if (!dims) {
    throw new ImagePdfError(
      'IMAGE_DECODE_FAILED',
      `Không thể đọc kích thước ảnh “${file.name}”. Tệp có thể bị hỏng hoặc không đúng định dạng JPG/PNG.`,
    )
  }
  if (dims.width * dims.height > maxPixels) {
    throw new ImagePdfError('IMAGE_TOO_LARGE', `${IMAGE_TOO_LARGE_PIXELS_ERROR}: “${file.name}”.`)
  }
  return dims
}

/**
 * Pure PDF 1.4 writer (no DOM dependency).
 * Each JPEG image becomes a single page sized at 300 dpi (MediaBox = px * 72 / 300 pt).
 */
export function buildPdf(pages: readonly PdfImagePage[]): Uint8Array {
  if (pages.length === 0) {
    throw new ImagePdfError('EMPTY_IMAGES', 'Cần ít nhất một trang ảnh để tạo tệp PDF.')
  }

  for (let i = 0; i < pages.length; i++) {
    const page = pages[i]
    if (!Number.isFinite(page.width) || !Number.isFinite(page.height) || page.width <= 0 || page.height <= 0) {
      throw new ImagePdfError('IMAGE_DECODE_FAILED', `Kích thước trang ảnh ${i + 1} không hợp lệ.`)
    }
    if (!page.jpeg || page.jpeg.byteLength === 0) {
      throw new ImagePdfError('IMAGE_DECODE_FAILED', `Dữ liệu ảnh trang ${i + 1} bị trống.`)
    }
  }

  const totalObjects = 3 + pages.length * 3
  const offsets = new Array<number>(totalObjects).fill(0)
  const chunks: Uint8Array[] = []
  let byteOffset = 0

  function push(bytes: Uint8Array) {
    chunks.push(bytes)
    byteOffset += bytes.byteLength
  }

  function pushAscii(text: string) {
    push(asciiBytes(text))
  }

  function beginObject(id: number) {
    offsets[id] = byteOffset
    pushAscii(`${id} 0 obj\n`)
  }

  pushAscii('%PDF-1.4\n')
  push(PDF_BINARY_COMMENT)

  // Object 1: Catalog
  beginObject(1)
  pushAscii('<< /Type /Catalog /Pages 2 0 R >>\nendobj\n')

  // Object 2: Pages tree
  const kidRefs = pages.map((_, index) => `${3 + index * 3} 0 R`).join(' ')
  beginObject(2)
  pushAscii(`<< /Type /Pages /Kids [${kidRefs}] /Count ${pages.length} >>\nendobj\n`)

  // Objects 3..3*N+2: Page, Image XObject, Content stream per page
  for (let index = 0; index < pages.length; index++) {
    const page = pages[index]
    const pageId = 3 + index * 3
    const imgId = 4 + index * 3
    const contentId = 5 + index * 3

    const widthPx = Math.max(1, Math.round(page.width))
    const heightPx = Math.max(1, Math.round(page.height))
    const widthPt = formatPdfNumber((page.width * 72) / 300)
    const heightPt = formatPdfNumber((page.height * 72) / 300)
    const { colorSpace, bitsPerComponent } = detectJpegInfo(page.jpeg)

    beginObject(pageId)
    pushAscii(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${widthPt} ${heightPt}] ` +
      `/Resources << /XObject << /Im0 ${imgId} 0 R >> /ProcSet [/PDF /ImageB /ImageC] >> ` +
      `/Contents ${contentId} 0 R >>\nendobj\n`,
    )

    beginObject(imgId)
    pushAscii(
      `<< /Type /XObject /Subtype /Image /Width ${widthPx} /Height ${heightPx} ` +
      `/ColorSpace /${colorSpace} /BitsPerComponent ${bitsPerComponent} ` +
      `/Filter /DCTDecode /Length ${page.jpeg.byteLength} >>\nstream\n`,
    )
    push(page.jpeg)
    pushAscii('\nendstream\nendobj\n')

    const contentStream = asciiBytes(`q\n${widthPt} 0 0 ${heightPt} 0 0 cm\n/Im0 Do\nQ`)
    beginObject(contentId)
    pushAscii(`<< /Length ${contentStream.byteLength} >>\nstream\n`)
    push(contentStream)
    pushAscii('\nendstream\nendobj\n')
  }

  // Cross-reference table
  const xrefOffset = byteOffset
  pushAscii(`xref\n0 ${totalObjects}\n`)
  pushAscii('0000000000 65535 f \n')
  for (let id = 1; id < totalObjects; id++) {
    pushAscii(`${String(offsets[id]).padStart(10, '0')} 00000 n \n`)
  }

  // Trailer
  pushAscii(
    `trailer\n<< /Size ${totalObjects} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
  )

  const output = new Uint8Array(byteOffset)
  let cursor = 0
  for (const chunk of chunks) {
    output.set(chunk, cursor)
    cursor += chunk.byteLength
  }
  return output
}

export function classifyIntakeFile(file: File): IntakeFileKind {
  const name = file.name.trim()
  if (/\.pdf$/iu.test(name)) return 'pdf'
  if (/\.(?:jpe?g|png)$/iu.test(name)) return 'image'
  const type = file.type.toLowerCase()
  if (type === 'application/pdf') return 'pdf'
  if (type === 'image/jpeg' || type === 'image/png') return 'image'
  return 'unsupported'
}

export function validateIntakeSelection(
  incoming: readonly File[],
  existingImageCount = 0,
  limits: { maxImages?: number; maxImageBytes?: number } = {},
): IntakeSelectionResult {
  if (incoming.length === 0) return { kind: 'empty' }
  const maxImages = limits.maxImages ?? MAX_IMAGE_COUNT
  const maxImageBytes = limits.maxImageBytes ?? MAX_IMAGE_BYTES

  const pdfs: File[] = []
  const images: File[] = []
  const unsupported: File[] = []

  for (const file of incoming) {
    const kind = classifyIntakeFile(file)
    if (kind === 'pdf') pdfs.push(file)
    else if (kind === 'image') images.push(file)
    else unsupported.push(file)
  }

  if (pdfs.length > 0 && (images.length > 0 || existingImageCount > 0)) {
    return { kind: 'error', message: MIXED_SELECTION_ERROR }
  }

  if (unsupported.length > 0) {
    return { kind: 'error', message: 'Chỉ hỗ trợ tệp PDF hoặc ảnh JPG, JPEG, PNG.' }
  }

  if (pdfs.length > 0) {
    if (pdfs.length > 1) {
      return { kind: 'error', message: 'Chỉ chọn một tệp PDF cho mỗi tài liệu.' }
    }
    return { kind: 'pdf', file: pdfs[0] }
  }

  if (existingImageCount + images.length > maxImages) {
    return { kind: 'error', message: `Tối đa ${maxImages} ảnh cho mỗi tài liệu.` }
  }

  const oversized = images.find((file) => file.size > maxImageBytes)
  if (oversized) {
    return { kind: 'error', message: `Ảnh “${oversized.name}” vượt quá giới hạn 15 MiB.` }
  }

  return { kind: 'images', files: images }
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}

async function blobToUint8Array(blob: Blob): Promise<Uint8Array> {
  if (typeof blob.arrayBuffer === 'function') {
    return new Uint8Array(await blob.arrayBuffer())
  }
  return new Promise<Uint8Array>((resolve, reject) => {
    const reader = new FileReader()
    reader.onloadend = () => {
      if (reader.result instanceof ArrayBuffer) resolve(new Uint8Array(reader.result))
      else reject(new Error('Không thể đọc dữ liệu ảnh đã nén.'))
    }
    reader.onerror = () => reject(reader.error ?? new Error('Không thể đọc dữ liệu ảnh đã nén.'))
    reader.readAsArrayBuffer(blob)
  })
}

/**
 * Browser-side image encoder: applies EXIF orientation via createImageBitmap,
 * flattens transparency onto a white background, optionally downscales to maxLongSide,
 * and encodes as JPEG.
 */
export async function encodeImage(
  file: File,
  maxLongSide = DEFAULT_MAX_LONG_SIDE,
  quality = 0.85,
): Promise<PdfImagePage> {
  await validateImageDimensions(file)

  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') {
    throw new ImagePdfError('IMAGE_DECODE_FAILED', 'Trình duyệt không hỗ trợ xử lý ảnh trực tiếp.')
  }

  let bitmap: ImageBitmap
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  } catch {
    throw new ImagePdfError(
      'IMAGE_DECODE_FAILED',
      `Không thể đọc ảnh “${file.name}”. Tệp có thể bị hỏng hoặc không đúng định dạng JPG/PNG.`,
    )
  }

  try {
    if (bitmap.width <= 0 || bitmap.height <= 0) {
      throw new ImagePdfError('IMAGE_DECODE_FAILED', `Ảnh “${file.name}” có kích thước không hợp lệ.`)
    }
    const longSide = Math.max(bitmap.width, bitmap.height)
    const scale = longSide > maxLongSide ? maxLongSide / longSide : 1
    const width = Math.max(1, Math.round(bitmap.width * scale))
    const height = Math.max(1, Math.round(bitmap.height * scale))

    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    try {
      const ctx = canvas.getContext('2d')
      if (!ctx) {
        throw new ImagePdfError('IMAGE_DECODE_FAILED', 'Trình duyệt không hỗ trợ bộ vẽ ảnh (Canvas 2D).')
      }
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, width, height)
      ctx.drawImage(bitmap, 0, 0, width, height)

      const blob = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob(
          (result) => {
            if (result) resolve(result)
            else reject(new ImagePdfError('IMAGE_DECODE_FAILED', `Không thể nén ảnh “${file.name}” sang JPEG.`))
          },
          'image/jpeg',
          quality,
        )
      })
      const jpeg = await blobToUint8Array(blob)
      return { jpeg, width, height }
    } finally {
      canvas.width = 0
      canvas.height = 0
    }
  } finally {
    bitmap.close()
  }
}

/**
 * Encodes a list of image Files into a single PDF File (default name: scan-images.pdf)
 * guaranteed to fit within 15 MiB by stepping JPEG quality down (0.85 -> 0.7 -> 0.55)
 * and then downscaling if necessary.
 */
export async function imagesToPdfFile(
  files: readonly File[],
  options: BuildPdfFromImagesOptions = {},
): Promise<File> {
  const maxPdfBytes = options.maxPdfBytes ?? MAX_OUTPUT_PDF_BYTES
  const maxImageBytes = options.maxImageBytes ?? MAX_IMAGE_BYTES
  const maxImages = options.maxImages ?? MAX_IMAGE_COUNT
  const filename = options.filename ?? IMAGE_PDF_FILENAME
  const encoder = options.encodeImage ?? encodeImage
  const signal = options.signal

  if (files.length === 0) {
    throw new ImagePdfError('EMPTY_IMAGES', 'Hãy chọn ít nhất một ảnh để tạo tài liệu.')
  }
  if (files.length > maxImages) {
    throw new ImagePdfError('TOO_MANY_IMAGES', `Tối đa ${maxImages} ảnh cho mỗi tài liệu.`)
  }
  const oversized = files.find((file) => file.size > maxImageBytes)
  if (oversized) {
    throw new ImagePdfError('IMAGE_TOO_LARGE', `Ảnh “${oversized.name}” vượt quá giới hạn 15 MiB.`)
  }

  for (const step of PDF_COMPRESSION_STEPS) {
    signal?.throwIfAborted()
    const pages: PdfImagePage[] = []
    let rawBytes = 0
    let exceeded = false

    for (const file of files) {
      signal?.throwIfAborted()
      let encoded: PdfImagePage
      try {
        encoded = await encoder(file, step.maxLongSide, step.quality)
      } catch (error) {
        signal?.throwIfAborted()
        if (error instanceof ImagePdfError) throw error
        throw new ImagePdfError(
          'IMAGE_DECODE_FAILED',
          `Không thể xử lý ảnh “${file.name}”. Hãy kiểm tra lại tệp ảnh.`,
        )
      }
      signal?.throwIfAborted()
      pages.push(encoded)
      rawBytes += encoded.jpeg.byteLength
      if (rawBytes > maxPdfBytes) {
        exceeded = true
        break
      }
    }

    if (exceeded) continue

    const pdfBytes = buildPdf(pages)
    if (pdfBytes.byteLength <= maxPdfBytes) {
      const owned = new Uint8Array(pdfBytes.byteLength)
      owned.set(pdfBytes)
      return new File([owned], filename, { type: 'application/pdf' })
    }
  }

  throw new ImagePdfError(
    'PDF_TOO_LARGE',
    'Tệp PDF tạo từ ảnh vẫn vượt quá giới hạn 15 MiB sau khi nén và giảm kích thước. Hãy giảm số lượng ảnh hoặc chọn ảnh có dung lượng nhỏ hơn.',
  )
}
