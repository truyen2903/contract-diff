import { describe, expect, it, vi } from 'vitest'
import { compareText } from './api'
import { buildEvidenceSegments, renderEvidenceHtml } from './evidence'
import { buildHtmlReport, escapeHtml } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode } from './types'

function makeNode(ownText: string, overrides: Partial<CompactNode> = {}): CompactNode {
  return {
    node_id: 'n1',
    node_type: 'CLAUSE',
    parent_id: 'a1',
    own_text: ownText,
    section_context: null,
    number_label: '1',
    title: null,
    warnings: [],
    body_offset: 0,
    raw_offsets_exact: true,
    source_segments: [{
      page: 1,
      own_start: 0,
      own_end: ownText.length,
      clean_start: 0,
      clean_end: ownText.length,
      raw_start: 0,
      raw_end: ownText.length,
      raw_exact: true,
    }],
    ...overrides,
  }
}

function makeRow(overrides: Partial<AlignmentRow> = {}): AlignmentRow {
  return {
    old_node_id: 'n1',
    new_node_id: 'n2',
    node_type: 'CLAUSE',
    category: 'MODIFIED',
    alignment_stage: 'STAGE1_INTRA_CLAUSE',
    parent_status: 'SAME',
    parent_changed: false,
    similarity_score: 0.9,
    alignment_confidence: 0.9,
    second_best_gap: 0.5,
    alternative_candidates: [],
    warnings: [],
    needs_review: false,
    word_changes: [],
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'MEDIUM',
    review_reasons: [],
    change_types: ['CONTENT_MODIFIED'],
    label_change: null,
    relation_ids: [],
    ...overrides,
  }
}

describe('single-source evidence projection (M2)', () => {
  it('projects zero-length opposite-side anchors at offset 0, interior, and end with astral emoji safety', () => {
    // '📄 ' is 2 code points (3 UTF-16 code units: surrogate pair + space)
    const text = '📄 abc'
    const node = makeNode(text)
    const row = makeRow({
      word_changes: [
        { type: 'insert', old_span: null, new_span: { start: 0, end: 2 }, old_anchor: 0, new_anchor: null },
        { type: 'insert', old_span: null, new_span: { start: 3, end: 5 }, old_anchor: 2, new_anchor: null },
        { type: 'insert', old_span: null, new_span: { start: 6, end: 8 }, old_anchor: 5, new_anchor: null },
      ],
    })
    const segments = buildEvidenceSegments(node, 'old', row)
    expect(segments.map((s) => [s.kind, s.start, s.end, s.text])).toEqual([
      ['anchor', 0, 0, ''],
      ['equal', 0, 2, '📄 '],
      ['anchor', 2, 2, ''],
      ['equal', 2, 5, 'abc'],
      ['anchor', 5, 5, ''],
    ])
  })

  it('projects label_change and FORMAT_CHANGED segments identically across DiffPane and HTML export', () => {
    const oldNode = makeNode('Điều 3: Phí là 100.000 đồng.', { number_label: 'Điều 3', body_offset: 8 })
    const row = makeRow({
      category: 'MODIFIED',
      change_types: ['FORMAT_CHANGED', 'RENUMBERED'],
      label_change: {
        old_label: 'Điều 3',
        new_label: 'Điều 4',
        old_canonical: '3',
        new_canonical: '4',
        old_span: { start: 5, end: 6 },
        new_span: { start: 5, end: 6 },
        kind: 'RENUMBERED',
      },
      word_changes: [
        { type: 'replace', old_span: { start: 23, end: 28 }, new_span: { start: 23, end: 27 } },
      ],
    })
    const segments = buildEvidenceSegments(oldNode, 'old', row)
    expect(segments.find((s) => s.kind === 'label')).toMatchObject({ start: 5, end: 6, text: '3' })
    expect(segments.find((s) => s.kind === 'format')).toMatchObject({ start: 23, end: 28, text: 'đồng.' })

    const html = renderEvidenceHtml(oldNode, 'old', row, [], escapeHtml)
    expect(html).toContain('<mark class="diff-mark label"')
    expect(html).toContain('<mark class="diff-mark format"')
  })

  it('escapes HTML injection inside marked segments and tooltips in buildHtmlReport', () => {
    const base = makeResult()
    base.b3_schema_version = 'b3-v2'
    base.old_document.nodes[0].own_text = 'Điều 1: <img src=x onerror=alert(1)>'
    base.alignments[0].word_changes = [
      { type: 'replace', old_span: { start: 8, end: 36 }, new_span: { start: 8, end: 12 } },
    ]
    const html = buildHtmlReport(base)
    expect(html).not.toContain('<img src=x')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).toContain("Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\"")
  })

  it('preserves higher-priority label, word_change, and anchors nested inside wider relation spans', () => {
    const node = makeNode('Điều 3: Thanh toán trước hạn.', { node_id: 'n1', number_label: 'Điều 3', body_offset: 8 })
    const row = makeRow({
      relation_ids: ['rel-move-1'],
      label_change: {
        old_label: 'Điều 3',
        new_label: 'Điều 4',
        old_canonical: '3',
        new_canonical: '4',
        old_span: { start: 5, end: 6 },
        new_span: { start: 5, end: 6 },
        kind: 'RENUMBERED',
      },
      word_changes: [
        { type: 'insert', old_span: null, new_span: { start: 10, end: 14 }, old_anchor: 13, new_anchor: null },
        { type: 'replace', old_span: { start: 19, end: 24 }, new_span: { start: 19, end: 23 } },
      ],
    })
    const relations = [{
      relation_id: 'rel-move-1',
      relation_type: 'PARAGRAPH_MOVE' as const,
      members: [{ side: 'old' as const, node_id: 'n1', span: { start: 0, end: 29 }, role: 'PARAGRAPH_UNIT' as const }],
      evidence: [],
      confidence: 0.9,
      warnings: [],
      needs_review: false,
      review_priority: 'LOW' as const,
      review_reasons: [],
    }]
    const segments = buildEvidenceSegments(node, 'old', row, relations)
    expect(segments.map((s) => [s.kind, s.start, s.end, s.text])).toEqual([
      ['move', 0, 5, 'Điều '],
      ['label', 5, 6, '3'],
      ['move', 6, 13, ': Thanh'],
      ['anchor', 13, 13, ''],
      ['move', 13, 19, ' toán '],
      ['replace', 19, 24, 'trước'],
      ['move', 24, 29, ' hạn.'],
    ])
  })

  it('api.ts accepts both b3-v1 and b3-v2 and defaults optional b3-v2 fields safely', async () => {
    const v2 = { ...makeResult(), b3_schema_version: 'b3-v2' }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(v2), { status: 200 })))
    const parsed = await compareText('cũ', 'mới')
    expect(parsed.b3_schema_version).toBe('b3-v2')
    expect(parsed.relations).toEqual([])
    expect(parsed.routing_metadata).toBeNull()
    expect(parsed.alignments[0].change_types).toEqual([])
    expect(parsed.alignments[0].relation_ids).toEqual([])
    expect(parsed.alignments[0].table_diffs).toEqual([])
    vi.restoreAllMocks()
  })

  it('M2-B2: projects equal-kappa label-format change without inventing label_change', () => {
    const oldNode = makeNode('Điều 2: Thanh toán', {
      node_id: 'n1',
      node_type: 'ARTICLE',
      number_label: 'Điều 2',
      number_span: { start: 0, end: 6 },
    })
    const newNode = makeNode('ĐIỀU 2: Thanh toán', {
      node_id: 'n1',
      node_type: 'ARTICLE',
      number_label: 'ĐIỀU 2',
      number_span: { start: 0, end: 6 },
    })
    const row = makeRow({
      category: 'UNCHANGED',
      change_types: ['FORMAT_CHANGED'],
      label_change: null,
      word_changes: [],
      needs_review: false,
    })
    const oldSegs = buildEvidenceSegments(oldNode, 'old', row, [], newNode)
    const newSegs = buildEvidenceSegments(newNode, 'new', row, [], oldNode)
    expect(oldSegs[0]).toMatchObject({ kind: 'format', start: 0, end: 6, text: 'Điều 2' })
    expect(newSegs[0]).toMatchObject({ kind: 'format', start: 0, end: 6, text: 'ĐIỀU 2' })
    expect(oldSegs.map((s) => s.text).join('')).toBe(oldNode.own_text)
    expect(newSegs.map((s) => s.text).join('')).toBe(newNode.own_text)
  })
})
