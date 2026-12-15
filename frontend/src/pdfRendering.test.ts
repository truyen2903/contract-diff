import { expect, it } from 'vitest'
import { sizePdfCanvas } from './pdfRendering'

it('bounds OCR crops and page rendering in both dimensions and area', () => {
  const canvas = document.createElement('canvas')
  for (const [w, h] of [[50000, 50000], [20, 100000], [32000, 100], [1250, 110]]) {
    const { scaleX, scaleY } = sizePdfCanvas(canvas, w, h, 1)
    expect(canvas.width * canvas.height).toBeLessThanOrEqual(4194304)
    expect(Math.max(canvas.width, canvas.height)).toBeLessThanOrEqual(4096)
    expect(scaleX * w).toBeCloseTo(canvas.width)
    expect(scaleY * h).toBeCloseTo(canvas.height)
  }
  expect(() => sizePdfCanvas(canvas, Infinity, 5, 1)).toThrow()
  expect(() => sizePdfCanvas(canvas, -1, 5, 1)).toThrow()
})
