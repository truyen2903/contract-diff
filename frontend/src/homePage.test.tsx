import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import App from './App'

test('opens on the home page and starts a comparison from the call to action', async () => {
  render(<App initialView="home" />)
  expect(screen.getByRole('heading', { level: 1, name: /Thấy ngay điều khoản nào đã đổi/u })).toBeVisible()
  expect(screen.getByText('Mức ưu tiên là gợi ý kỹ thuật theo quy tắc, không phải tư vấn pháp lý.')).toBeVisible()
  await userEvent.click(screen.getAllByRole('button', { name: /Bắt đầu so sánh/u })[0])
  expect(screen.getByRole('heading', { level: 1, name: 'So sánh hợp đồng' })).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: /Trang chủ/u }))
  expect(screen.getByRole('heading', { level: 1, name: /Thấy ngay điều khoản nào đã đổi/u })).toBeVisible()
})

test('keeps the comparison form as the default view when no initial view is given', () => {
  render(<App />)
  expect(screen.getByRole('heading', { level: 1, name: 'So sánh hợp đồng' })).toBeVisible()
})
