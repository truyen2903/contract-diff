/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { AnalysisPanel } from './components/AnalysisPanel'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { AlignmentRow, CompactNode, StructuredResult } from './types'

const cssSource = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function parseHex(hex: string): [number, number, number] {
  const clean = hex.trim().replace(/^#/, '')
  const full = clean.length === 3
    ? clean.split('').map((ch) => ch + ch).join('')
    : clean
  return [
    Number.parseInt(full.slice(0, 2), 16),
    Number.parseInt(full.slice(2, 4), 16),
    Number.parseInt(full.slice(4, 6), 16),
  ]
}

function relativeLuminance([r, g, b]: [number, number, number]): number {
  const channel = (value: number) => {
    const s = value / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
}

function contrastRatio(fgHex: string, bgHex: string): number {
  const l1 = relativeLuminance(parseHex(fgHex))
  const l2 = relativeLuminance(parseHex(bgHex))
  const lighter = Math.max(l1, l2)
  const darker = Math.min(l1, l2)
  return (lighter + 0.05) / (darker + 0.05)
}

function extractCssVars(css: string): Record<string, string> {
  const vars: Record<string, string> = {}
  for (const match of css.matchAll(/(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b/g)) {
    vars[match[1]] = match[2]
  }
  return vars
}

function makeNode(id: string, overrides: Partial<CompactNode> = {}): CompactNode {
  const ownText = overrides.own_text ?? 'Nội dung điều khoản mẫu.'
  return {
    node_id: id,
    node_type: 'CLAUSE',
    parent_id: null,
    own_text: ownText,
    section_context: null,
    number_label: null,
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

function makeAlignment(overrides: Partial<AlignmentRow> = {}): AlignmentRow {
  return {
    old_node_id: 'n1',
    new_node_id: 'n1',
    node_type: 'CLAUSE',
    category: 'UNCHANGED',
    alignment_stage: 'CLAUSE',
    parent_status: 'SAME',
    parent_changed: false,
    similarity_score: 1,
    alignment_confidence: 1,
    second_best_gap: 1,
    alternative_candidates: [],
    warnings: [],
    needs_review: false,
    word_changes: [],
    old_entities: [],
    new_entities: [],
    entity_deltas: [],
    semantic_signals: [],
    review_priority: 'LOW',
    review_reasons: [],
    change_types: [],
    label_change: null,
    relation_ids: [],
    table_diffs: [],
    moved_text: [],
    ...overrides,
  }
}

describe('UI sprint design tokens, offline fonts, contrast, and responsive rules', () => {
  it('enforces >= 4.5:1 WCAG AA contrast across all text and semantic diff token pairs and loads zero external assets', () => {
    expect(cssSource).not.toMatch(/@import|https?:\/\//i)
    expect(cssSource).not.toContain('.eyebrow')

    const vars = extractCssVars(cssSource)
    const pairs: [string, string][] = [
      ['--text-primary', '--bg-surface'],
      ['--text-primary', '--bg-canvas'],
      ['--text-secondary', '--bg-surface'],
      ['--text-secondary', '--bg-canvas'],
      ['--text-secondary', '--bg-subtle'],
      ['--text-muted', '--bg-surface'],
      ['--text-muted', '--bg-canvas'],
      ['--text-muted', '--bg-subtle'],
      ['--brand', '--bg-surface'],
      ['--brand', '--bg-selected'],
      ['--accent', '--bg-surface'],
      ['--added-fg', '--added-bg'],
      ['--deleted-fg', '--deleted-bg'],
      ['--modified-fg', '--modified-bg'],
      ['--moved-fg', '--moved-bg'],
      ['--renumbered-fg', '--renumbered-bg'],
      ['--neutral-fg', '--neutral-bg'],
      ['--warn-fg', '--warn-bg'],
      ['--danger-fg', '--danger-bg'],
    ]

    for (const [fgVar, bgVar] of pairs) {
      expect(vars[fgVar], `missing ${fgVar}`).toBeDefined()
      expect(vars[bgVar], `missing ${bgVar}`).toBeDefined()
      expect(contrastRatio(vars[fgVar], vars[bgVar]), `${fgVar} on ${bgVar}`).toBeGreaterThanOrEqual(4.5)
    }
    expect(contrastRatio('#ffffff', vars['--brand'])).toBeGreaterThanOrEqual(4.5)
  })

  it('defines >= 44px mobile touch targets, visible focus ring, and reduced-motion override', () => {
    expect(cssSource).toContain(':focus-visible')
    expect(cssSource).toContain('min-height: 44px')
    expect(cssSource).toContain('prefers-reduced-motion: reduce')
  })
})

describe('Landing action, upload ergonomics, and top bar navigation', () => {
  it('opens directly on the comparison workspace without duplicate sidebar, swaps inputs, and preserves loaded results in top bar', async () => {
    const payload = makeResult()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()

    const { container } = render(<App />)
    expect(container.querySelector('.sidebar')).toBeNull()
    expect(screen.getByRole('heading', { name: 'So sánh hợp đồng' })).toBeInTheDocument()

    const oldBox = screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…') as HTMLTextAreaElement
    const newBox = screen.getByPlaceholderText('Dán nội dung hợp đồng mới…') as HTMLTextAreaElement
    await user.type(oldBox, 'Bản A')
    await user.type(newBox, 'Bản B')

    await user.click(screen.getByRole('button', { name: /Đổi chiều/ }))
    expect(oldBox.value).toBe('Bản B')
    expect(newBox.value).toBe('Bản A')

    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })

    // Navigate to new comparison via top bar, then switch back to loaded result without re-fetching
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    expect(screen.getByRole('heading', { name: 'So sánh hợp đồng' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Kết quả/ }))
    expect(screen.getByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
  })

  it('shows file size and drag-over feedback on PDF slots', async () => {
    const user = userEvent.setup()
    const { container } = render(<App />)
    await user.click(screen.getByRole('tab', { name: /PDF kỹ thuật số/i }))

    const oldSlot = container.querySelector('.file-drop[data-side="old"]') as HTMLElement
    const oldLabel = oldSlot.querySelector('.file-drop-inner') as HTMLElement
    fireEvent.dragEnter(oldLabel)
    expect(oldSlot).toHaveClass('file-drop-dragging')
    fireEvent.dragLeave(oldLabel)
    expect(oldSlot).not.toHaveClass('file-drop-dragging')

    const pdfBytes = new Uint8Array(2048)
    await user.upload(screen.getByLabelText(/Phiên bản cũ/i), new File([pdfBytes], 'hop-dong.pdf', { type: 'application/pdf' }))
    expect(within(oldSlot).getByText('hop-dong.pdf')).toBeInTheDocument()
    expect(within(oldSlot).getByText('2.0 KB')).toBeInTheDocument()
  })
})

describe('HARD RULE: never show completion or all-clear signal on PARTIAL or INCOMPLETE results', () => {
  async function submitWithResult(payload: StructuredResult) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })
  }

  it('never shows completion/all-clear when routing_metadata.processing_status is PARTIAL even without warnings', async () => {
    const base = makeResult()
    const partialRouting: StructuredResult = {
      ...base,
      warnings: [],
      needs_review: false,
      alignments: [{ ...base.alignments[0], category: 'UNCHANGED', needs_review: false, warnings: [], review_reasons: [] }],
      routing_metadata: {
        processing_status: 'PARTIAL',
        decisions: [],
        limitations: ['RECOVERY_BUDGET_EXCEEDED'],
      },
    }
    await submitWithResult(partialRouting)

    expect(screen.getByText('Có nội dung cần xem lại')).toBeInTheDocument()
    expect(screen.getByText(/Chỉ xử lý một phần do giới hạn tài nguyên/)).toBeInTheDocument()
    expect(screen.queryByText('Đối chiếu hoàn tất')).toBeNull()
    expect(screen.queryByText('Các phiên bản đã được xử lý đầy đủ')).toBeNull()

    const html = buildHtmlReport({ ...partialRouting, alignments: [] })
    expect(html).toContain('Chỉ xử lý một phần do giới hạn tài nguyên')
    expect(html).not.toContain('không có mục cần xem lại')
  })

  it.each(['INCOMPLETE_BUDGET', 'REFUSED_IRREGULAR'] as const)(
    'never shows completion/all-clear when a table diff has status %s',
    async (tableStatus) => {
      const base = makeResult()
      const partialTable: StructuredResult = {
        ...base,
        warnings: [],
        needs_review: false,
        alignments: [{
          ...base.alignments[0],
          category: 'MODIFIED',
          needs_review: false,
          warnings: [],
          review_reasons: [],
          table_diffs: [{
            table_index: 0,
            table_status: tableStatus,
            has_header: false,
            key_columns: [],
            columns: [],
            rows: [],
            review_priority: 'LOW',
            warnings: [],
            needs_review: false,
          }],
        }],
      }
      await submitWithResult(partialTable)

      expect(screen.getByText('Có nội dung cần xem lại')).toBeInTheDocument()
      expect(screen.queryByText('Đối chiếu hoàn tất')).toBeNull()
      expect(screen.queryByText('Các phiên bản đã được xử lý đầy đủ')).toBeNull()
    },
  )
})

describe('Triage filtering, change minimap, on-demand evidence, and mobile side selection', () => {
  it('filters tree via triage strip, navigates via minimap, auto- switches mobile side on ADDED rows, and resets filter on cross-link jump', async () => {
    const oldNodes = [
      makeNode('a1', { node_type: 'ARTICLE', number_label: 'Điều 1', own_text: 'Điều 1. Giữ nguyên' }),
      makeNode('c_del', { node_type: 'CLAUSE', parent_id: 'a1', number_label: '1', own_text: '1. Nội dung chuyển đi.' }),
    ]
    const newNodes = [
      makeNode('a1', { node_type: 'ARTICLE', number_label: 'Điều 1', own_text: 'Điều 1. Giữ nguyên' }),
      makeNode('c_add', { node_type: 'CLAUSE', parent_id: 'a1', number_label: '2', own_text: '2. Nội dung mới thêm.' }),
    ]
    const payload = makeResult({
      old_document: { side: 'old', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: oldNodes },
      new_document: { side: 'new', source_type: 'PLAIN_TEXT', page_count: 1, page_warnings: [], warnings: [], needs_review: false, nodes: newNodes },
      alignments: [
        makeAlignment({
          old_node_id: 'a1',
          new_node_id: 'a1',
          node_type: 'ARTICLE',
          category: 'UNCHANGED',
          moved_text: [{ from_node_id: 'c_del', to_node_id: 'a1', similarity: 0.92 }],
        }),
        makeAlignment({
          old_node_id: 'c_del',
          new_node_id: null,
          node_type: 'CLAUSE',
          category: 'DELETED',
          change_types: ['DELETED'],
          needs_review: true,
          review_priority: 'HIGH',
          review_reasons: ['TEXT_MOVED_ELSEWHERE'],
          moved_text: [{ from_node_id: 'c_del', to_node_id: 'a1', similarity: 0.92 }],
        }),
        makeAlignment({
          old_node_id: null,
          new_node_id: 'c_add',
          node_type: 'CLAUSE',
          category: 'ADDED',
          change_types: ['ADDED'],
        }),
      ],
    })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    const { container } = render(<App />)

    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    await screen.findByRole('heading', { name: 'Kết quả phân tích' })

    // Minimap renders 3 ticks
    const minimap = screen.getByRole('group', { name: 'Bản đồ vị trí thay đổi' })
    expect(within(minimap).getAllByRole('button')).toHaveLength(3)

    // Filter to "Cần xem lại" via triage strip -> only index 1 remains visible
    const triage = screen.getByLabelText('Tổng hợp trạng thái kết quả')
    await user.click(within(triage).getByRole('button', { name: /Cần xem lại/ }))
    expect(screen.getAllByRole('treeitem')).toHaveLength(1)

    // Jumping via moved_text to UNCHANGED Điều 1 automatically clears filter so target row is reachable
    await user.click(screen.getByRole('button', { name: 'chuyển đến Điều 1' }))
    expect(screen.getAllByRole('treeitem')).toHaveLength(3)
    expect(screen.getAllByRole('treeitem')[0]).toHaveAttribute('aria-selected', 'true')

    // Switch to Song song to verify mobile side selection on two-pane view
    await user.click(screen.getByRole('button', { name: 'Song song' }))

    // Clicking minimap tick 3 (ADDED row, old_node_id === null) switches mobile active pane to 'new'
    await user.click(within(minimap).getAllByRole('button')[2])
    expect(container.querySelector('.diff-pane.new')).not.toHaveClass('mobile-inactive')

    // Stacked mobile tab shows both panes simultaneously
    const mobileTabs = screen.getByRole('group', { name: 'Chọn phiên bản hiển thị' })
    await user.click(within(mobileTabs).getByRole('button', { name: 'Xếp chồng' }))
    expect(container.querySelector('.diff-pane.old')).not.toHaveClass('mobile-inactive')
    expect(container.querySelector('.diff-pane.new')).not.toHaveClass('mobile-inactive')
  })

  it('keeps clean clauses collapsed by default in AnalysisPanel and reveals provenance on demand', async () => {
    const user = userEvent.setup()
    const result = makeResult({
      alignments: [makeAlignment({
        old_node_id: 'old-1',
        new_node_id: 'old-1',
        category: 'MODIFIED',
        change_types: ['CONTENT_MODIFIED'],
        needs_review: false,
        entity_deltas: [],
        review_priority: 'LOW',
      })],
    })

    render(<AnalysisPanel result={result} row={result.alignments[0]} />)
    expect(screen.getByText('Nguồn trang 1')).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: /^Chi tiết$/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText(/Ánh xạ ký tự nguồn chính xác/)).toBeNull()

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Không phát hiện thay đổi số liệu hoặc mốc thời gian.')).toBeInTheDocument()
    expect(screen.getByText(/Ánh xạ ký tự nguồn chính xác/)).toBeInTheDocument()
    expect(screen.getByText(/Loại biến động: Sửa nội dung/)).toBeInTheDocument()
  })
})
