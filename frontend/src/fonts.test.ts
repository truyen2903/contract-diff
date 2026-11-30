/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

// Georgia ships without precomposed Vietnamese stacked diacritics (e.g. "ề"), so
// Chrome falls back to base letter + combining mark and renders "Điê`u".
// Newsreader is never loaded (no external fonts), so it cannot cover for Georgia.
describe('Vietnamese-capable serif stacks', () => {
  it('never lets Georgia render contract text before a Vietnamese-complete font', () => {
    const stacks = [...css.matchAll(/font(?:-family)?:([^;}]*)/g)].map((match) => match[1])
      .filter((stack) => /(^|,)\s*serif\s*$/.test(stack))
    expect(stacks.length).toBeGreaterThan(0)
    for (const stack of stacks) {
      const families = stack.replace(/^[^A-Za-z'"]*\d[^ ]* /, '').split(',').map((family: string) => family.trim().replace(/['"]/g, ''))
      const georgia = families.indexOf('Georgia')
      const times = families.indexOf('Times New Roman')
      expect(times, stack).toBeGreaterThanOrEqual(0)
      if (georgia >= 0) expect(times, stack).toBeLessThan(georgia)
    }
  })
})
