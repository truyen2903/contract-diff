import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import { buildPdf } from '../src/imagePdf.ts'
import { createTextPageJpeg } from '../src/test/sampleJpeg.ts'

const OUTPUT_PATH = process.argv[2] ?? '/tmp/lite-sample-images.pdf'

const pages = [
  createTextPageJpeg(
    [
      'ARTICLE 1. CONTRACT VALUE',
      'TOTAL AMOUNT: 150,000,000 VND',
      'PAGE 1 OF 3',
    ],
    { width: 1800, height: 600, scale: 8, colorSpace: 'rgb' },
  ),
  createTextPageJpeg(
    [
      'ARTICLE 2. PAYMENT TERM',
      'DUE WITHIN 30 DAYS FROM INVOICE',
      'PAGE 2 OF 3',
    ],
    { width: 1800, height: 600, scale: 8, colorSpace: 'gray' },
  ),
  createTextPageJpeg(
    [
      'ARTICLE 3. EFFECTIVE DATE',
      'START DATE: 01/01/2026',
      'PAGE 3 OF 3',
    ],
    { width: 1800, height: 600, scale: 8, colorSpace: 'rgb' },
  ),
]

const pdf = buildPdf(pages)
const text = new TextDecoder('latin1').decode(pdf)

assert.ok(text.startsWith('%PDF-1.4\n'), 'Expected PDF 1.4 header')
assert.ok(text.trimEnd().endsWith('%%EOF'), 'Expected %%EOF trailer')
assert.ok(text.includes('/Count 3'), 'Expected 3 pages')
assert.ok(text.includes('/MediaBox [0 0 432 144]'), 'Expected 300 dpi MediaBox [0 0 432 144]')
assert.ok(text.includes('/ColorSpace /DeviceRGB'), 'Expected DeviceRGB page')
assert.ok(text.includes('/ColorSpace /DeviceGray'), 'Expected DeviceGray page')

await fs.writeFile(OUTPUT_PATH, pdf)
console.log(`Wrote 3-page sample PDF to ${OUTPUT_PATH} (${pdf.byteLength} bytes)`)
