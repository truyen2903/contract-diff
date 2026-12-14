import { expect } from 'vitest'
import indexHtml from '../../index.html?raw'

// A 200 × 100 PNG matching the review and evidence fixtures.
const png = 'iVBORw0KGgoAAAANSUhEUgAAAMgAAABkCAAAAADm7SDXAAAAiElEQVR4nO3PAQkAMAzAsPk3/ZsYvJxEQTvnE/M6YIuRGiM1RmqM1BipMVJjpMZIjZEaIzVGaozUGKkxUmOkxkiNkRojNUZqjNQYqTFSY6TGSI2RGiM1RmqM1BipMVJjpMZIjZEaIzVGaozUGKkxUmOkxkiNkRojNUZqjNQYqTFSY6TGSI2RmguWSNZkqazGtQAAAABJRU5ErkJggg=='

export function pagePngBytes() {
  return Uint8Array.from(atob(png), (character) => character.charCodeAt(0))
}

export function expectCspAllowedPageImage(image: HTMLElement) {
  const document = new DOMParser().parseFromString(indexHtml, 'text/html')
  const policy = document.querySelector('meta[http-equiv="Content-Security-Policy"]')?.getAttribute('content')
  const sources = policy?.split(';').map((directive) => directive.trim().split(/\s+/))
    .find(([name]) => name === 'img-src')
  const src = image.getAttribute('src')!
  expect(sources).toEqual(['img-src', "'self'", 'data:', 'blob:'])
  expect(sources).toContain(new URL(src).protocol)
  expect(src).toBe(`data:image/png;base64,${png}`)
  return src
}
