import { describe, expect, it } from 'vitest'
import { diffTextParts } from './textTokenDiff'

const lines = (count: number, tag: string) =>
  Array.from({ length: count }, (_, i) => `Dòng ${i} của ${tag} có vài từ để so sánh`).join('\n')

const changed = (segments: ReturnType<typeof diffTextParts>) => segments.filter((s) => s.kind !== 'equal')

describe('diffTextParts', () => {
  it('marks single word edits in a short text', () => {
    const segments = diffTextParts('Bên A trả 100 đồng.', ['Bên A trả 200 đồng.'])
    expect(changed(segments)).toEqual([
      { kind: 'delete', oldText: '100' },
      { kind: 'insert', newText: '200' },
    ])
  })

  it('keeps word-level marks when the text is too long for one token table', () => {
    // About 9.000 tokens per side: the token table alone would exceed the bound.
    const body = lines(500, 'báo cáo')
    const oldText = `${body}\nThời hạn 30 ngày.\n${body}\nPhí 5%.\n${body}`
    const newText = `${body}\nThời hạn 45 ngày.\n${body}\nPhí 8%.\n${body}`

    const segments = diffTextParts(oldText, [newText])
    expect(changed(segments)).toEqual([
      { kind: 'delete', oldText: '30' },
      { kind: 'insert', newText: '45' },
      { kind: 'delete', oldText: '5%.' },
      { kind: 'insert', newText: '8%.' },
    ])
    expect(segments.map((s) => s.text ?? s.newText ?? '').join('')).toBe(newText)
  })

  it('places table slots and added lines inside a long text', () => {
    const body = lines(500, 'chương')
    const oldText = `${body}\nĐoạn giữa.\n${body}`
    const segments = diffTextParts(oldText, [`${body}\nĐoạn giữa.\nĐoạn mới thêm.\n`, { tableSlot: 0 }, `\n${body}`])
    expect(changed(segments)).toEqual([
      { kind: 'insert', newText: 'Đoạn mới thêm.\n' },
      { kind: 'insert', tableSlot: 0 },
      { kind: 'insert', newText: '\n' },
    ])
  })
})
