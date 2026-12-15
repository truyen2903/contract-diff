import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

describe('tree row layout', () => {
  it('keeps tree rows from shrinking below their content in the scrolling list', () => {
    // .tree-list is a scrolling flex column and .tree-row sets min-height: 40px,
    // which overrides the automatic minimum. Each row must retain space for its content.
    expect(css).toMatch(/\.tree-list\s*\{[^}]*flex-direction:\s*column/)
    expect(css).toMatch(/\.tree-row\s*\{[^}]*flex-shrink:\s*0/)
  })
})
