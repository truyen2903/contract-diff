import type { InlineDiffSegment } from './inlineDiff'

type TextPart = string | { tableSlot: number }

function tokens(text: string): string[] {
  return text.match(/\s+|[^\s]+/gu) ?? []
}

// Used where source coordinates include skipped text (PDF cells and moved tables).
// Keep each visible substring intact and bound the work for unusually large inputs.
export function diffTextParts(oldText: string, newParts: TextPart[], ignoreWrap = false): InlineDiffSegment[] {
  const oldTokens = tokens(oldText)
  const newTokens = newParts.flatMap<TextPart>((part) => typeof part === 'string' ? tokens(part) : [part])
  const matches = (oldToken: string, newToken: TextPart) => typeof newToken === 'string'
    && (oldToken === newToken || (ignoreWrap && /^\s/u.test(oldToken) && /^\s/u.test(newToken)))
  let prefix = 0
  let oldEnd = oldTokens.length
  let newEnd = newTokens.length
  while (prefix < oldEnd && prefix < newEnd && matches(oldTokens[prefix], newTokens[prefix])) prefix += 1
  while (oldEnd > prefix && newEnd > prefix && matches(oldTokens[oldEnd - 1], newTokens[newEnd - 1])) {
    oldEnd -= 1
    newEnd -= 1
  }

  const oldCount = oldEnd - prefix
  const newCount = newEnd - prefix
  const stride = newCount + 1
  const size = (oldCount + 1) * stride
  const lcs = size <= 1_000_000 ? new Uint32Array(size) : null
  for (let oldIndex = oldCount - 1; lcs && oldIndex >= 0; oldIndex -= 1) {
    for (let newIndex = newCount - 1; newIndex >= 0; newIndex -= 1) {
      const index = oldIndex * stride + newIndex
      lcs[index] = matches(oldTokens[prefix + oldIndex], newTokens[prefix + newIndex])
        ? 1 + lcs[index + stride + 1]
        : Math.max(lcs[index + stride], lcs[index + 1])
    }
  }

  const segments: InlineDiffSegment[] = []
  const append = (kind: 'equal' | 'delete' | 'insert', text: string) => {
    const field = kind === 'equal' ? 'text' : kind === 'delete' ? 'oldText' : 'newText'
    const last = segments.at(-1)
    if (last?.kind === kind && last.tableSlot === undefined) last[field] = (last[field] ?? '') + text
    else segments.push({ kind, [field]: text })
  }
  const insert = (part: TextPart) => {
    if (typeof part === 'string') append('insert', part)
    else segments.push({ kind: 'insert', tableSlot: part.tableSlot })
  }

  for (let index = 0; index < prefix; index += 1) append('equal', newTokens[index] as string)
  let oldIndex = prefix
  let newIndex = prefix
  while (oldIndex < oldEnd || newIndex < newEnd) {
    const position = (oldIndex - prefix) * stride + newIndex - prefix
    if (oldIndex < oldEnd && newIndex < newEnd && matches(oldTokens[oldIndex], newTokens[newIndex])) {
      append('equal', newTokens[newIndex] as string)
      oldIndex += 1
      newIndex += 1
    } else if (oldIndex < oldEnd && (newIndex === newEnd || !lcs || lcs[position + stride] >= lcs[position + 1])) {
      append('delete', oldTokens[oldIndex++])
    } else {
      insert(newTokens[newIndex++])
    }
  }
  for (; newIndex < newTokens.length; newIndex += 1) append('equal', newTokens[newIndex] as string)
  return segments
}
