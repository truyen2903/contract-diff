import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { ComponentProps } from 'react'
import { AnalysisPanel } from './components/AnalysisPanel'
import { reasonLabel } from './semanticStage'
import { expectCspAllowedPageImage, pagePngBytes } from './test/ocrImage'
import { scanEvidenceFixture, scanPageDetail } from './test/scanEvidence'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('keeps scoped critical review visible for unchanged edited text with no delta', () => {
  const result = scanEvidenceFixture()
  render(<AnalysisPanel result={result} row={result.alignments[0]} />)
  expect(screen.getByText(/Bản cũ · Trang 4 · Số liệu.*cần đối chiếu/u)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Chi tiết' }))
  expect(screen.getByText('OCR gốc → Đã sửa')).toBeVisible()
  expect(screen.getAllByText('😀 10', { selector: 'q' })[0]).toBeVisible()
  expect(screen.getByText('Không', { selector: 'q' })).toBeVisible()
})

it('uses per-delta source evidence and refuses unsupported exact attribution', () => {
  const result = scanEvidenceFixture()
  const row = result.alignments[0]
  const entity = row.old_entities[0]
  row.entity_deltas = [{
    old_entity: entity, new_entity: null, signal_type: 'MODALITY_SIGNAL_CHANGE',
    is_value_changed: true, pairing_status: 'DELETED', summary: '',
  }]
  const { container, rerender } = render(<AnalysisPanel result={result} row={row} />)
  const card = within(container.querySelector('.delta-card') as HTMLElement)
  expect(card.getByText(/Bản cũ · Trang 4/u)).toHaveTextContent('Phủ định')
  expect(card.queryByText(/Số liệu/u)).toBeNull()

  const inexact = { ...entity, source_evidence: [{ ...entity.source_evidence[0], raw_exact: false }] }
  const fallback = { ...row, entity_deltas: [{ ...row.entity_deltas[0], old_entity: inexact }] }
  rerender(<AnalysisPanel result={result} row={fallback} />)
  expect(card.getByText(/Bản cũ · Trang 4/u)).toHaveTextContent('Tham chiếu theo trang')
  expect(card.queryByText(/Phủ định/u)).toBeNull()
})

it('paginates the relevant edit excerpts after the first five', () => {
  const result = scanEvidenceFixture()
  const page = result.scan_ocr.old.pages[0]
  page.edits = Array.from({ length: 7 }, (_, index) => ({ ...page.edits[0], before: `OCR-${index}` }))
  render(<AnalysisPanel result={result} row={result.alignments[0]} />)
  fireEvent.click(screen.getByRole('button', { name: 'Chi tiết' }))
  expect(screen.getByText('OCR-4')).toBeVisible()
  expect(screen.queryByText('OCR-5')).toBeNull()
  fireEvent.click(screen.getByText('Xem thêm'))
  expect(screen.getByText('OCR-6')).toBeVisible()
})

it.each(['exact', 'wrong-size', 'wrapped', 'stale', 'expired', 'text-mismatch', 'bad-transform', 'inexact'] as const)(
  'shows original line geometry only for a live exact match (%s)', async (mode) => {
    const result = scanEvidenceFixture()
    const detail = scanPageDetail(result)
    if (mode === 'wrapped') for (const line of detail.recognition!.lines) line.box = null
    if (mode === 'bad-transform') detail.preview!.displayed_pt_to_px[4] = 20
    if (mode === 'inexact') result.old_document.nodes[0].source_segments[0].raw_exact = false
    if (mode === 'stale') detail.recognition!.recognition_revision = 'older'
    if (mode === 'text-mismatch') detail.review!.text = '😀 20\nKhong'
    const context = { old: {
      capability: { sessionId: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', token: 'a'.repeat(43) },
      expiresAt: mode === 'expired' ? '2000-01-01T00:00:00Z' : '2099-01-01T00:00:00Z',
      pages: { 4: detail },
    } }
    // The workspace owns the capability. The test passes a mocked live context directly.
    const props = { result, row: result.alignments[0], imageContext: context } as ComponentProps<typeof AnalysisPanel>
    const mockFetch = vi.fn(async (_url: string, _init: RequestInit) => new Response(pagePngBytes(), { headers: { 'Content-Type': 'image/png' } }))
    vi.stubGlobal('fetch', mockFetch)
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:scan-evidence')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    render(<AnalysisPanel {...props} />)
    fireEvent.click(screen.getByRole('button', { name: 'Chi tiết' }))
    const buttons = screen.queryAllByRole('button', { name: /Xem ngữ cảnh ảnh gốc/u })
    if (mode !== 'exact' && mode !== 'wrong-size') {
      expect(buttons).toHaveLength(0)
      expect(mockFetch).not.toHaveBeenCalled()
      return
    }
    expect(buttons).toHaveLength(2)
    fireEvent.click(buttons[0])
    const image = await screen.findByAltText(/Ảnh gốc · Bản cũ · Trang 4/u)
    const src = expectCspAllowedPageImage(image)
    Object.defineProperties(image, { naturalWidth: { value: mode === 'exact' ? 200 : 199 }, naturalHeight: { value: 100 } })
    fireEvent.load(image)
    if (mode === 'exact') {
      const crop = screen.getByRole('img', { name: /Vùng dòng gốc/u })
      expect(crop).toBeVisible()
      expect(crop.style.backgroundImage).toContain(src)
      fireEvent.click(buttons[1])
      expect(image).not.toBeInTheDocument()
      expect(crop).not.toBeInTheDocument()
      expect(mockFetch.mock.calls[0][1].signal?.aborted).toBe(true)
      const original = await screen.findByAltText(/Ảnh gốc · Bản cũ · Trang 4/u)
      Object.defineProperties(original, { naturalWidth: { value: 200 }, naturalHeight: { value: 100 } })
      fireEvent.load(original)
      expect(screen.getByRole('img', { name: /Vùng dòng gốc.*Trước khi hiệu đính/u })).toBeVisible()
      expect(new Headers(mockFetch.mock.calls[0][1].headers).get('Authorization')).toBe(`Bearer ${context.old.capability.token}`)
    } else {
      expect(screen.queryByRole('img', { name: /Vùng dòng gốc/u })).toBeNull()
      expect(screen.getByText(/Tọa độ vùng chữ không khớp ảnh gốc/u)).toBeVisible()
    }
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(mockFetch.mock.calls).toHaveLength(mode === 'exact' ? 2 : 1)
  },
)

it('attributes the same code to retained OCR and the failed attempt separately', () => {
  const result = scanEvidenceFixture()
  result.scan_ocr.old.pages[0].warning_codes.push('OCR_PAGE_TIMEOUT_DEGRADED')
  render(<AnalysisPanel result={result} row={result.alignments[0]} />)
  const label = reasonLabel('OCR_PAGE_TIMEOUT_DEGRADED')
  expect(screen.getByText(`Bản cũ · Trang 4 · ${label}`)).toBeVisible()
  expect(screen.getByText(`Bản cũ · Trang 4 · Lần thử không thành công · ${label}`)).toBeVisible()
})
