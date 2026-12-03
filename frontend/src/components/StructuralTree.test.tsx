import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import { makeResult } from '../test/fixtures'
import { StructuralTree } from './StructuralTree'

afterEach(cleanup)

it('keeps added and deleted articles with the same local ID independent', async () => {
  const user = userEvent.setup()
  const [row] = makeResult().alignments
  const result = makeResult({ alignments: [
    { ...row, node_type: 'ARTICLE', category: 'DELETED', old_node_id: 'n0001', new_node_id: null },
    { ...row, category: 'DELETED', old_node_id: 'n0002', new_node_id: null },
    { ...row, node_type: 'ARTICLE', category: 'ADDED', old_node_id: null, new_node_id: 'n0001' },
    { ...row, category: 'ADDED', old_node_id: null, new_node_id: 'n0002' },
  ] })
  render(<StructuralTree result={result} selected={0} onSelect={() => {}} />)

  await user.click(screen.getByRole('button', { name: 'Thu gọn Điều 1' }))

  expect(screen.getByRole('button', { name: 'Thu gọn Điều 3' })).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getAllByRole('treeitem')).toHaveLength(3)
})

it('uses explicit document parent map so collapsing an article does not hide unrelated paragraphs or other articles clauses (F-13)', async () => {
  const user = userEvent.setup()
  const base = makeResult()
  const [row] = base.alignments
  const nodeTpl = base.old_document.nodes[0]
  const result = makeResult({
    old_document: {
      ...base.old_document,
      nodes: [
        { ...nodeTpl, node_id: 'a1', node_type: 'ARTICLE', parent_id: null },
        { ...nodeTpl, node_id: 'c1', node_type: 'CLAUSE', parent_id: 'a1' },
        { ...nodeTpl, node_id: 'p1', node_type: 'PARAGRAPH', parent_id: null },
        { ...nodeTpl, node_id: 'a2', node_type: 'ARTICLE', parent_id: null },
        { ...nodeTpl, node_id: 'c2', node_type: 'CLAUSE', parent_id: 'a2' },
      ],
    },
    new_document: {
      ...base.new_document,
      nodes: [
        { ...nodeTpl, node_id: 'a1', node_type: 'ARTICLE', parent_id: null },
        { ...nodeTpl, node_id: 'c1', node_type: 'CLAUSE', parent_id: 'a1' },
        { ...nodeTpl, node_id: 'p1', node_type: 'PARAGRAPH', parent_id: null },
        { ...nodeTpl, node_id: 'a2', node_type: 'ARTICLE', parent_id: null },
        { ...nodeTpl, node_id: 'c2', node_type: 'CLAUSE', parent_id: 'a2' },
      ],
    },
    alignments: [
      { ...row, node_type: 'ARTICLE', old_node_id: 'a1', new_node_id: 'a1' },
      { ...row, node_type: 'CLAUSE', old_node_id: 'c1', new_node_id: 'c1' },
      { ...row, node_type: 'PARAGRAPH', old_node_id: 'p1', new_node_id: 'p1' },
      { ...row, node_type: 'ARTICLE', old_node_id: 'a2', new_node_id: 'a2' },
      { ...row, node_type: 'CLAUSE', old_node_id: 'c2', new_node_id: 'c2' },
    ],
  })
  render(<StructuralTree result={result} selected={0} onSelect={() => {}} />)
  expect(screen.getAllByRole('treeitem')).toHaveLength(5)

  await user.click(screen.getByRole('button', { name: 'Thu gọn Điều 1' }))
  // Only c1 (child of a1) hides; p1 (top-level PARAGRAPH), a2, and c2 stay visible!
  expect(screen.getAllByRole('treeitem')).toHaveLength(4)
})
