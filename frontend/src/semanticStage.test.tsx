import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { compareText } from './api'
import { AnalysisPanel } from './components/AnalysisPanel'
import { buildHtmlReport } from './report'
import { makeResult } from './test/fixtures'
import type { StructuredResult } from './types'

function partial(): StructuredResult {
  const base = makeResult()
  return {
    ...base,
    semantic_stage: { status: 'INCOMPLETE_BUDGET', error: { error_code: 'ALIGNMENT_BUDGET_EXCEEDED', detail: 'development budget boundary' } },
    alignments: base.alignments.map((row) => ({ ...row, review_priority: 'UNASSESSED', warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'], review_reasons: ['SEMANTIC_ANALYSIS_INCOMPLETE'] })),
    warnings: ['SEMANTIC_ANALYSIS_INCOMPLETE'],
  }
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('incomplete semantic analysis', () => {
  it('does not describe unassessed signals as no change or LOW', () => {
    const result = partial()
    render(<AnalysisPanel result={result} row={result.alignments[0]} />)
    expect(screen.getByText('Chưa đánh giá')).toBeInTheDocument()
    expect(screen.getByText(/Phân tích tín hiệu chưa hoàn tất do giới hạn/)).toBeInTheDocument()
    expect(screen.queryByText(/Không phát hiện thay đổi semantic/)).not.toBeInTheDocument()
    expect(screen.queryByText('LOW')).not.toBeInTheDocument()
  })

  it('preserves the incomplete warning in HTML exports even without changed rows', () => {
    const result = partial()
    const html = buildHtmlReport(result)
    expect(html).toContain('Phân tích tín hiệu chưa hoàn tất')
    expect(html).toContain('Chưa đánh giá')
    expect(html).toContain('Giá trị là 10.')
    result.alignments[0].category = 'UNCHANGED'
    expect(buildHtmlReport(result)).toContain('Phân tích tín hiệu chưa hoàn tất')
  })

  it('rejects a partial response that falsely labels an unassessed row LOW', async () => {
    const bad = partial()
    bad.alignments[0].review_priority = 'LOW'
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(bad), { status: 200 })))
    await expect(compareText('old', 'new')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })

  it('shows text results and an unknown semantic count in the results screen', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(partial()), { status: 200 })))
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /Tạo lần so sánh mới/ }))
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng cũ…'), 'Cũ')
    await user.type(screen.getByPlaceholderText('Dán nội dung hợp đồng mới…'), 'Mới')
    await user.click(screen.getByRole('button', { name: /Phân tích phiên bản/ }))
    expect(await screen.findByRole('heading', { name: 'Kết quả phân tích' })).toBeInTheDocument()
    expect(screen.getByText('Semantic chưa đánh giá')).toBeInTheDocument()
    expect(screen.getAllByText(/Phân tích tín hiệu chưa hoàn tất/).length).toBeGreaterThan(0)
  })
})
