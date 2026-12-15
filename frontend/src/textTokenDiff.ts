import type { InlineDiffSegment } from './inlineDiff'

type TextPart = string | { tableSlot: number }

const MAX_TABLE_CELLS = 1_000_000

function tokens(text: string): string[] {
  return text.match(/\s+|[^\s]+/gu) ?? []
}

// Lines keep their trailing newline so joining them gives back the exact text.
function lines(text: string): string[] {
  return text.match(/[^\n]*\n|[^\n]+$/gu) ?? []
}

/** LCS walk over two unit lists; null when the table would exceed the bound. */
function lcsWalk<T>(
  oldUnits: string[],
  newUnits: T[],
  matches: (oldUnit: string, newUnit: T) => boolean,
): ('equal' | 'delete' | 'insert')[] | null {
  const stride = newUnits.length + 1
  if ((oldUnits.length + 1) * stride > MAX_TABLE_CELLS) return null
  const lcs = new Uint32Array((oldUnits.length + 1) * stride)
  for (let o = oldUnits.length - 1; o >= 0; o -= 1) {
    for (let n = newUnits.length - 1; n >= 0; n -= 1) {
      const index = o * stride + n
      lcs[index] = matches(oldUnits[o], newUnits[n])
        ? 1 + lcs[index + stride + 1]
        : Math.max(lcs[index + stride], lcs[index + 1])
    }
  }
  const steps: ('equal' | 'delete' | 'insert')[] = []
  let o = 0
  let n = 0
  while (o < oldUnits.length || n < newUnits.length) {
    const index = o * stride + n
    if (o < oldUnits.length && n < newUnits.length && matches(oldUnits[o], newUnits[n])) {
      steps.push('equal')
      o += 1
      n += 1
    } else if (o < oldUnits.length && (n === newUnits.length || lcs[index + stride] >= lcs[index + 1])) {
      steps.push('delete')
      o += 1
    } else {
      steps.push('insert')
      n += 1
    }
  }
  return steps
}

// Used where source coordinates include skipped text (PDF cells and moved tables).
// Keep each visible substring intact and bound the work for unusually large inputs.
export function diffTextParts(oldText: string, newParts: TextPart[], ignoreWrap = false): InlineDiffSegment[] {
  const segments: InlineDiffSegment[] = []
  const append = (kind: 'equal' | 'delete' | 'insert', text: string) => {
    if (!text) return
    const field = kind === 'equal' ? 'text' : kind === 'delete' ? 'oldText' : 'newText'
    const last = segments.at(-1)
    if (last?.kind === kind && last.tableSlot === undefined) last[field] = (last[field] ?? '') + text
    else segments.push({ kind, [field]: text })
  }
  const insert = (part: TextPart) => {
    if (typeof part === 'string') append('insert', part)
    else segments.push({ kind: 'insert', tableSlot: part.tableSlot })
  }

  const diffTokens = (oldTokens: string[], newTokens: TextPart[], allowLines: boolean) => {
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
    for (let index = 0; index < prefix; index += 1) append('equal', newTokens[index] as string)

    const oldMid = oldTokens.slice(prefix, oldEnd)
    const newMid = newTokens.slice(prefix, newEnd)
    const steps = lcsWalk(oldMid, newMid, matches)
    if (steps) {
      let o = 0
      let n = 0
      for (const step of steps) {
        if (step === 'equal') { append('equal', newMid[n] as string); o += 1; n += 1 }
        else if (step === 'delete') append('delete', oldMid[o++])
        else insert(newMid[n++])
      }
    } else if (allowLines) {
      diffLines(oldMid.join(''), newMid)
    } else {
      // Still too large: show the whole region as replaced rather than guess.
      append('delete', oldMid.join(''))
      newMid.forEach(insert)
    }
    for (let index = newEnd; index < newTokens.length; index += 1) append('equal', newTokens[index] as string)
  }

  // Too many tokens for one table: align whole lines first, then diff tokens
  // only inside each run of changed lines.
  const diffLines = (oldMidText: string, newMid: TextPart[]) => {
    const oldLines = lines(oldMidText)
    const newLines: TextPart[] = []
    let pending = ''
    for (const token of newMid) {
      if (typeof token !== 'string') {
        if (pending) newLines.push(...lines(pending))
        pending = ''
        newLines.push(token)
      } else {
        pending += token
      }
    }
    if (pending) newLines.push(...lines(pending))
    const same = (oldLine: string, newLine: TextPart) => typeof newLine === 'string'
      && (oldLine === newLine || (ignoreWrap && oldLine.trimEnd() === newLine.trimEnd()))
    const steps = lcsWalk(oldLines, newLines, same)
    if (!steps) {
      append('delete', oldMidText)
      newMid.forEach(insert)
      return
    }
    let o = 0
    let n = 0
    let runOld: string[] = []
    let runNew: TextPart[] = []
    const flush = () => {
      if (runOld.length || runNew.length) {
        diffTokens(tokens(runOld.join('')), runNew.flatMap<TextPart>((p) => typeof p === 'string' ? tokens(p) : [p]), false)
      }
      runOld = []
      runNew = []
    }
    for (const step of steps) {
      if (step === 'equal') {
        flush()
        append('equal', newLines[n] as string)
        o += 1
        n += 1
      } else if (step === 'delete') {
        runOld.push(oldLines[o++])
      } else {
        runNew.push(newLines[n++])
      }
    }
    flush()
  }

  diffTokens(tokens(oldText), newParts.flatMap<TextPart>((part) => typeof part === 'string' ? tokens(part) : [part]), true)
  return segments
}
