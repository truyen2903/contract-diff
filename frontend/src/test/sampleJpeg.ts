/**
 * Minimal pure-TypeScript Baseline DCT JPEG encoder (ISO/IEC 10918-1) and bitmap text renderer
 * for tests and sample fixture generation. Zero DOM or external dependencies.
 */

// Standard Annex K.1 quantization tables (quality ~90 scaled by 0.25, clamped >= 1)
const BASE_Y_QT = [
  16, 11, 10, 16, 24, 40, 51, 61,
  12, 12, 14, 19, 26, 58, 60, 55,
  14, 13, 16, 24, 40, 57, 69, 56,
  14, 17, 22, 29, 51, 87, 80, 62,
  18, 22, 37, 56, 68, 109, 103, 77,
  24, 35, 55, 64, 81, 104, 113, 92,
  49, 64, 78, 87, 103, 121, 120, 101,
  72, 92, 95, 98, 112, 100, 103, 99,
]

const BASE_C_QT = [
  17, 18, 24, 47, 99, 99, 99, 99,
  18, 21, 26, 66, 99, 99, 99, 99,
  24, 26, 56, 99, 99, 99, 99, 99,
  47, 66, 99, 99, 99, 99, 99, 99,
  99, 99, 99, 99, 99, 99, 99, 99,
  99, 99, 99, 99, 99, 99, 99, 99,
  99, 99, 99, 99, 99, 99, 99, 99,
  99, 99, 99, 99, 99, 99, 99, 99,
]

const ZIGZAG = [
  0, 1, 5, 6, 14, 15, 27, 28,
  2, 4, 7, 13, 16, 26, 29, 42,
  3, 8, 12, 17, 25, 30, 41, 43,
  9, 11, 18, 24, 31, 40, 44, 53,
  10, 19, 23, 32, 39, 45, 52, 54,
  20, 22, 33, 38, 46, 51, 55, 60,
  21, 34, 37, 47, 50, 56, 59, 61,
  35, 36, 48, 49, 57, 58, 62, 63,
]

const STD_DC_LUM_NRCODES = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
const STD_DC_LUM_VALUES = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]

const STD_AC_LUM_NRCODES = [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7d]
const STD_AC_LUM_VALUES = [
  0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07,
  0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xa1, 0x08, 0x23, 0x42, 0xb1, 0xc1, 0x15, 0x52, 0xd1, 0xf0,
  0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0a, 0x16, 0x17, 0x18, 0x19, 0x1a, 0x25, 0x26, 0x27, 0x28,
  0x29, 0x2a, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3a, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49,
  0x4a, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5a, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69,
  0x6a, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7a, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
  0x8a, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9a, 0xa2, 0xa3, 0xa4, 0xa5, 0xa6, 0xa7,
  0xa8, 0xa9, 0xaa, 0xb2, 0xb3, 0xb4, 0xb5, 0xb6, 0xb7, 0xb8, 0xb9, 0xba, 0xc2, 0xc3, 0xc4, 0xc5,
  0xc6, 0xc7, 0xc8, 0xc9, 0xca, 0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xd7, 0xd8, 0xd9, 0xda, 0xe1, 0xe2,
  0xe3, 0xe4, 0xe5, 0xe6, 0xe7, 0xe8, 0xe9, 0xea, 0xf1, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7, 0xf8,
  0xf9, 0xfa,
]

const STD_DC_CHROM_NRCODES = [0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0]
const STD_DC_CHROM_VALUES = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]

const STD_AC_CHROM_NRCODES = [0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77]
const STD_AC_CHROM_VALUES = [
  0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71,
  0x13, 0x22, 0x32, 0x81, 0x08, 0x14, 0x42, 0x91, 0xa1, 0xb1, 0xc1, 0x09, 0x23, 0x33, 0x52, 0xf0,
  0x15, 0x62, 0x72, 0xd1, 0x0a, 0x16, 0x24, 0x34, 0xe1, 0x25, 0xf1, 0x17, 0x18, 0x19, 0x1a, 0x26,
  0x27, 0x28, 0x29, 0x2a, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3a, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48,
  0x49, 0x4a, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5a, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68,
  0x69, 0x6a, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7a, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
  0x88, 0x89, 0x8a, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9a, 0xa2, 0xa3, 0xa4, 0xa5,
  0xa6, 0xa7, 0xa8, 0xa9, 0xaa, 0xb2, 0xb3, 0xb4, 0xb5, 0xb6, 0xb7, 0xb8, 0xb9, 0xba, 0xc2, 0xc3,
  0xc4, 0xc5, 0xc6, 0xc7, 0xc8, 0xc9, 0xca, 0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xd7, 0xd8, 0xd9, 0xda,
  0xe2, 0xe3, 0xe4, 0xe5, 0xe6, 0xe7, 0xe8, 0xe9, 0xea, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7, 0xf8,
  0xf9, 0xfa,
]

interface HuffCode {
  code: number
  len: number
}

function buildHuffTable(nrcodes: readonly number[], values: readonly number[]): Map<number, HuffCode> {
  const table = new Map<number, HuffCode>()
  let code = 0
  let pos = 0
  for (let len = 1; len <= 16; len++) {
    const count = nrcodes[len - 1]
    for (let i = 0; i < count; i++) {
      table.set(values[pos++], { code, len })
      code++
    }
    code <<= 1
  }
  return table
}

const Y_DC_HUFF = buildHuffTable(STD_DC_LUM_NRCODES, STD_DC_LUM_VALUES)
const Y_AC_HUFF = buildHuffTable(STD_AC_LUM_NRCODES, STD_AC_LUM_VALUES)
const C_DC_HUFF = buildHuffTable(STD_DC_CHROM_NRCODES, STD_DC_CHROM_VALUES)
const C_AC_HUFF = buildHuffTable(STD_AC_CHROM_NRCODES, STD_AC_CHROM_VALUES)

const COS = Array.from({ length: 8 }, (_, u) => {
  const alpha = u === 0 ? Math.SQRT1_2 / 2 : 0.5
  return Array.from({ length: 8 }, (_, x) => alpha * Math.cos(((2 * x + 1) * u * Math.PI) / 16))
})

function scaleQuantTable(base: readonly number[], quality: number): Uint8Array {
  const q = Math.max(1, Math.min(100, quality))
  const scale = q < 50 ? Math.floor(5000 / q) : 200 - q * 2
  const out = new Uint8Array(64)
  for (let i = 0; i < 64; i++) {
    out[ZIGZAG[i]] = Math.max(1, Math.min(255, Math.floor((base[i] * scale + 50) / 100)))
  }
  return out
}

function forwardDct(block: Float64Array, quant: Uint8Array): Int32Array {
  const tmp = new Float64Array(64)
  for (let y = 0; y < 8; y++) {
    const row = y * 8
    for (let u = 0; u < 8; u++) {
      let sum = 0
      for (let x = 0; x < 8; x++) sum += block[row + x] * COS[u][x]
      tmp[row + u] = sum
    }
  }
  const out = new Int32Array(64)
  for (let u = 0; u < 8; u++) {
    for (let v = 0; v < 8; v++) {
      let sum = 0
      for (let y = 0; y < 8; y++) sum += tmp[y * 8 + u] * COS[v][y]
      const zz = ZIGZAG[v * 8 + u]
      out[zz] = Math.round(sum / quant[zz])
    }
  }
  return out
}

class BitWriter {
  private bytes: number[] = []
  private bitBuf = 0
  private bitCount = 0

  writeBits(val: number, len: number) {
    for (let i = len - 1; i >= 0; i--) {
      this.bitBuf = (this.bitBuf << 1) | ((val >>> i) & 1)
      this.bitCount++
      if (this.bitCount === 8) {
        const b = this.bitBuf & 0xff
        this.bytes.push(b)
        if (b === 0xff) this.bytes.push(0x00)
        this.bitBuf = 0
        this.bitCount = 0
      }
    }
  }

  flush(): number[] {
    if (this.bitCount > 0) {
      const pad = 8 - this.bitCount
      this.writeBits((1 << pad) - 1, pad)
    }
    return this.bytes
  }
}

function bitCategory(value: number): { bits: number; code: number } {
  const abs = Math.abs(value)
  if (abs === 0) return { bits: 0, code: 0 }
  let bits = 0
  let v = abs
  while (v > 0) {
    v >>= 1
    bits++
  }
  const code = value > 0 ? value : value + ((1 << bits) - 1)
  return { bits, code }
}

function encodeBlock(
  coeffs: Int32Array,
  prevDc: number,
  dcHuff: Map<number, HuffCode>,
  acHuff: Map<number, HuffCode>,
  writer: BitWriter,
): number {
  const diff = coeffs[0] - prevDc
  const dcCat = bitCategory(diff)
  const dcEntry = dcHuff.get(dcCat.bits)!
  writer.writeBits(dcEntry.code, dcEntry.len)
  if (dcCat.bits > 0) writer.writeBits(dcCat.code, dcCat.bits)

  let lastNonZero = 63
  while (lastNonZero > 0 && coeffs[lastNonZero] === 0) lastNonZero--

  let zeroRun = 0
  for (let i = 1; i <= lastNonZero; i++) {
    const c = coeffs[i]
    if (c === 0) {
      zeroRun++
      if (zeroRun === 16) {
        const zrl = acHuff.get(0xf0)!
        writer.writeBits(zrl.code, zrl.len)
        zeroRun = 0
      }
    } else {
      const acCat = bitCategory(c)
      const sym = (zeroRun << 4) | acCat.bits
      const acEntry = acHuff.get(sym)!
      writer.writeBits(acEntry.code, acEntry.len)
      writer.writeBits(acCat.code, acCat.bits)
      zeroRun = 0
    }
  }
  if (lastNonZero < 63) {
    const eob = acHuff.get(0x00)!
    writer.writeBits(eob.code, eob.len)
  }
  return coeffs[0]
}

function pushU16(out: number[], value: number) {
  out.push((value >> 8) & 0xff, value & 0xff)
}

function pushDht(out: number[], tcTh: number, nrcodes: readonly number[], values: readonly number[]) {
  out.push(0xff, 0xc4)
  pushU16(out, 2 + 1 + 16 + values.length)
  out.push(tcTh)
  for (const n of nrcodes) out.push(n)
  for (const v of values) out.push(v)
}

export function encodeGrayscaleJpeg(gray: Uint8Array, width: number, height: number, quality = 90): Uint8Array {
  const qt = scaleQuantTable(BASE_Y_QT, quality)
  const out: number[] = []
  // SOI
  out.push(0xff, 0xd8)
  // APP0 JFIF (300 dpi)
  out.push(0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x01, 0x01, 0x2c, 0x01, 0x2c, 0x00, 0x00)
  // DQT (table 0)
  out.push(0xff, 0xdb)
  pushU16(out, 2 + 1 + 64)
  out.push(0x00)
  for (const q of qt) out.push(q)
  // SOF0 (1 component = Grayscale)
  out.push(0xff, 0xc0)
  pushU16(out, 8 + 3 * 1)
  out.push(8)
  pushU16(out, height)
  pushU16(out, width)
  out.push(1, 1, 0x11, 0)
  // DHT
  pushDht(out, 0x00, STD_DC_LUM_NRCODES, STD_DC_LUM_VALUES)
  pushDht(out, 0x10, STD_AC_LUM_NRCODES, STD_AC_LUM_VALUES)
  // SOS
  out.push(0xff, 0xda)
  pushU16(out, 6 + 2 * 1)
  out.push(1, 1, 0x00, 0x00, 0x3f, 0x00)

  const writer = new BitWriter()
  const block = new Float64Array(64)
  let prevDc = 0
  for (let by = 0; by < height; by += 8) {
    for (let bx = 0; bx < width; bx += 8) {
      for (let dy = 0; dy < 8; dy++) {
        const y = Math.min(height - 1, by + dy)
        for (let dx = 0; dx < 8; dx++) {
          const x = Math.min(width - 1, bx + dx)
          block[dy * 8 + dx] = gray[y * width + x] - 128
        }
      }
      prevDc = encodeBlock(forwardDct(block, qt), prevDc, Y_DC_HUFF, Y_AC_HUFF, writer)
    }
  }
  for (const b of writer.flush()) out.push(b)
  // EOI
  out.push(0xff, 0xd9)
  return new Uint8Array(out)
}

export function encodeRgbJpeg(rgb: Uint8Array, width: number, height: number, quality = 90): Uint8Array {
  const yQt = scaleQuantTable(BASE_Y_QT, quality)
  const cQt = scaleQuantTable(BASE_C_QT, quality)
  const out: number[] = []
  // SOI
  out.push(0xff, 0xd8)
  // APP0 JFIF (300 dpi)
  out.push(0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x01, 0x01, 0x2c, 0x01, 0x2c, 0x00, 0x00)
  // DQT (tables 0 and 1)
  out.push(0xff, 0xdb)
  pushU16(out, 2 + 1 + 64)
  out.push(0x00)
  for (const q of yQt) out.push(q)
  out.push(0xff, 0xdb)
  pushU16(out, 2 + 1 + 64)
  out.push(0x01)
  for (const q of cQt) out.push(q)
  // SOF0 (3 components 4:4:4 YCbCr)
  out.push(0xff, 0xc0)
  pushU16(out, 8 + 3 * 3)
  out.push(8)
  pushU16(out, height)
  pushU16(out, width)
  out.push(3, 1, 0x11, 0, 2, 0x11, 1, 3, 0x11, 1)
  // DHT
  pushDht(out, 0x00, STD_DC_LUM_NRCODES, STD_DC_LUM_VALUES)
  pushDht(out, 0x10, STD_AC_LUM_NRCODES, STD_AC_LUM_VALUES)
  pushDht(out, 0x01, STD_DC_CHROM_NRCODES, STD_DC_CHROM_VALUES)
  pushDht(out, 0x11, STD_AC_CHROM_NRCODES, STD_AC_CHROM_VALUES)
  // SOS
  out.push(0xff, 0xda)
  pushU16(out, 6 + 2 * 3)
  out.push(3, 1, 0x00, 2, 0x11, 3, 0x11, 0x00, 0x3f, 0x00)

  const writer = new BitWriter()
  const yBlock = new Float64Array(64)
  const cbBlock = new Float64Array(64)
  const crBlock = new Float64Array(64)
  let prevY = 0
  let prevCb = 0
  let prevCr = 0

  for (let by = 0; by < height; by += 8) {
    for (let bx = 0; bx < width; bx += 8) {
      for (let dy = 0; dy < 8; dy++) {
        const y = Math.min(height - 1, by + dy)
        for (let dx = 0; dx < 8; dx++) {
          const x = Math.min(width - 1, bx + dx)
          const idx = (y * width + x) * 3
          const r = rgb[idx]
          const g = rgb[idx + 1]
          const b = rgb[idx + 2]
          const pos = dy * 8 + dx
          yBlock[pos] = 0.299 * r + 0.587 * g + 0.114 * b - 128
          cbBlock[pos] = -0.168736 * r - 0.331264 * g + 0.5 * b
          crBlock[pos] = 0.5 * r - 0.418688 * g - 0.081312 * b
        }
      }
      prevY = encodeBlock(forwardDct(yBlock, yQt), prevY, Y_DC_HUFF, Y_AC_HUFF, writer)
      prevCb = encodeBlock(forwardDct(cbBlock, cQt), prevCb, C_DC_HUFF, C_AC_HUFF, writer)
      prevCr = encodeBlock(forwardDct(crBlock, cQt), prevCr, C_DC_HUFF, C_AC_HUFF, writer)
    }
  }
  for (const b of writer.flush()) out.push(b)
  // EOI
  out.push(0xff, 0xd9)
  return new Uint8Array(out)
}

// Clean 5x7 uppercase/digit bitmap font for generating OCR-readable test images
const FONT_5X7: Record<string, readonly string[]> = {
  ' ': ['.....', '.....', '.....', '.....', '.....', '.....', '.....'],
  '.': ['.....', '.....', '.....', '.....', '.....', '..##.', '..##.'],
  ',': ['.....', '.....', '.....', '.....', '..##.', '..##.', '.##..'],
  ':': ['.....', '..##.', '..##.', '.....', '..##.', '..##.', '.....'],
  '-': ['.....', '.....', '.....', '#####', '.....', '.....', '.....'],
  '/': ['....#', '...#.', '...#.', '..#..', '.#...', '.#...', '#....'],
  '0': ['.###.', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  '1': ['..#..', '.##..', '..#..', '..#..', '..#..', '..#..', '.###.'],
  '2': ['.###.', '#...#', '....#', '..##.', '.#...', '#....', '#####'],
  '3': ['.###.', '#...#', '....#', '..##.', '....#', '#...#', '.###.'],
  '4': ['...#.', '..##.', '.#.#.', '#..#.', '#####', '...#.', '...#.'],
  '5': ['#####', '#....', '####.', '....#', '....#', '#...#', '.###.'],
  '6': ['.###.', '#....', '####.', '#...#', '#...#', '#...#', '.###.'],
  '7': ['#####', '....#', '...#.', '..#..', '.#...', '.#...', '.#...'],
  '8': ['.###.', '#...#', '#...#', '.###.', '#...#', '#...#', '.###.'],
  '9': ['.###.', '#...#', '#...#', '.####', '....#', '....#', '.###.'],
  A: ['..#..', '.#.#.', '#...#', '#...#', '#####', '#...#', '#...#'],
  B: ['####.', '#...#', '#...#', '####.', '#...#', '#...#', '####.'],
  C: ['.###.', '#...#', '#....', '#....', '#....', '#...#', '.###.'],
  D: ['####.', '#...#', '#...#', '#...#', '#...#', '#...#', '####.'],
  E: ['#####', '#....', '#....', '####.', '#....', '#....', '#####'],
  F: ['#####', '#....', '#....', '####.', '#....', '#....', '#....'],
  G: ['.###.', '#...#', '#....', '#..##', '#...#', '#...#', '.###.'],
  H: ['#...#', '#...#', '#...#', '#####', '#...#', '#...#', '#...#'],
  I: ['.###.', '..#..', '..#..', '..#..', '..#..', '..#..', '.###.'],
  J: ['..###', '...#.', '...#.', '...#.', '#..#.', '#..#.', '.##..'],
  K: ['#...#', '#..#.', '#.#..', '##...', '#.#..', '#..#.', '#...#'],
  L: ['#....', '#....', '#....', '#....', '#....', '#....', '#####'],
  M: ['#...#', '##.##', '#.#.#', '#.#.#', '#...#', '#...#', '#...#'],
  N: ['#...#', '##..#', '#.#.#', '#..##', '#...#', '#...#', '#...#'],
  O: ['.###.', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  P: ['####.', '#...#', '#...#', '####.', '#....', '#....', '#....'],
  Q: ['.###.', '#...#', '#...#', '#...#', '#.#.#', '#..#.', '.##.#'],
  R: ['####.', '#...#', '#...#', '####.', '#.#..', '#..#.', '#...#'],
  S: ['.###.', '#...#', '#....', '.###.', '....#', '#...#', '.###.'],
  T: ['#####', '..#..', '..#..', '..#..', '..#..', '..#..', '..#..'],
  U: ['#...#', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  V: ['#...#', '#...#', '#...#', '#...#', '.#.#.', '.#.#.', '..#..'],
  W: ['#...#', '#...#', '#...#', '#.#.#', '#.#.#', '##.##', '#...#'],
  X: ['#...#', '#...#', '.#.#.', '..#..', '.#.#.', '#...#', '#...#'],
  Y: ['#...#', '#...#', '.#.#.', '..#..', '..#..', '..#..', '..#..'],
  Z: ['#####', '....#', '...#.', '..#..', '.#...', '#....', '#####'],
}

export function createTextPageJpeg(
  lines: readonly string[],
  options: { width?: number; height?: number; scale?: number; colorSpace?: 'rgb' | 'gray' } = {},
): { jpeg: Uint8Array; width: number; height: number } {
  const width = options.width ?? 1600
  const height = options.height ?? 600
  const scale = options.scale ?? 8
  const colorSpace = options.colorSpace ?? 'rgb'

  const gray = new Uint8Array(width * height)
  gray.fill(255)

  const charAdvance = 6 * scale
  const lineAdvance = 11 * scale
  const marginX = 80
  const marginY = 96

  for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
    const text = lines[lineIndex].toUpperCase()
    const baseY = marginY + lineIndex * lineAdvance
    for (let charIndex = 0; charIndex < text.length; charIndex++) {
      const glyph = FONT_5X7[text[charIndex]] ?? FONT_5X7[' ']
      const baseX = marginX + charIndex * charAdvance
      for (let gy = 0; gy < 7; gy++) {
        const row = glyph[gy]
        for (let gx = 0; gx < 5; gx++) {
          if (row[gx] !== '#') continue
          for (let sy = 0; sy < scale; sy++) {
            const py = baseY + gy * scale + sy
            if (py < 0 || py >= height) continue
            for (let sx = 0; sx < scale; sx++) {
              const px = baseX + gx * scale + sx
              if (px < 0 || px >= width) continue
              gray[py * width + px] = 16
            }
          }
        }
      }
    }
  }

  if (colorSpace === 'gray') {
    return { jpeg: encodeGrayscaleJpeg(gray, width, height, 92), width, height }
  }
  const rgb = new Uint8Array(width * height * 3)
  for (let i = 0; i < gray.length; i++) {
    const v = gray[i]
    rgb[i * 3] = v
    rgb[i * 3 + 1] = v
    rgb[i * 3 + 2] = v
  }
  return { jpeg: encodeRgbJpeg(rgb, width, height, 92), width, height }
}
