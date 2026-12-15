// Chụp ảnh và đo luồng "Bản gốc" (OCR) trên giao diện thật bằng Playwright + Chromium.
//
// Không phải test tự động của CI: script này lái giao diện đang chạy, in số đo ra stdout (dạng `key value`)
// và lưu ảnh `<out>-<bước>.png`. Mã thoát khác 0 khi một bước BẮT BUỘC của kịch bản không thấy.
//
// Cần: frontend (vite) + backend đang chạy; Playwright và Chromium có sẵn, ví dụ
//   export NODE_PATH=~/.npm/_npx/9833c18b2d85bc59/node_modules
//   export CHROME_BIN=~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome
//
// Kịch bản (--scenario):
//   change   (mặc định) chọn thay đổi -> xem vị trí ở bản kia -> dòng OCR cần đối chiếu -> mở vùng ảnh gốc
//            -> sửa chữ OCR -> "Cập nhật so sánh" -> tab Song song. Cuộn ngăn chi tiết 60-80 px để xem
//            tiêu đề có bị che không.
//   failed   cặp có một trang quét không đọc được (vd. h-fail-new của experiments/ocr_bench/cases_review.py):
//            dải "Trang cần xử lý" phải hiện, kèm lý do; hàng "Chưa so sánh được" nếu có.
//   timeout  backend phải được chạy với CONTRACTDIFF_OCR_TOTAL_TIMEOUT rất nhỏ (vd. 0.01) để OCR hết giờ cả tệp:
//            dải "Trang cần xử lý" phải hiện; không được có chữ "quá 0 giây"; kết quả không được "sạch".
//
// Ví dụ:
//   node experiments/e2e/shoot_bangoc.cjs --url http://127.0.0.1:5173 \
//     --old experiments/ocr_bench/data/pairs/chg-06-old.pdf --new experiments/ocr_bench/data/pairs/chg-06-new.pdf \
//     --out /tmp/shots/chg06 --width 1440
//   node experiments/e2e/shoot_bangoc.cjs --scenario failed --old DIR/review/h-fail-new-old.pdf \
//     --new DIR/review/h-fail-new-new.pdf --out /tmp/shots/failed
'use strict'

const path = require('path')
const fs = require('fs')
const { chromium } = require('playwright')

function parseArgs(argv) {
  const args = { url: 'http://127.0.0.1:5173', width: 1440, height: 900, scenario: 'change', timeout: 180000 }
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i].replace(/^--/, '')
    if (!(key in args) && !['old', 'new', 'out'].includes(key)) throw new Error(`Tham số lạ: ${argv[i]}`)
    args[key] = argv[i + 1]
    i += 1
  }
  for (const key of ['old', 'new', 'out']) if (!args[key]) throw new Error(`Thiếu --${key}`)
  for (const key of ['width', 'height', 'timeout']) args[key] = Number(args[key])
  if (!['change', 'failed', 'timeout'].includes(args.scenario)) throw new Error(`--scenario không hợp lệ: ${args.scenario}`)
  return args
}

const args = parseArgs(process.argv.slice(2))
fs.mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true })
let failures = 0
const log = (key, value) => console.log(key, typeof value === 'string' ? value : JSON.stringify(value))
const required = (ok, what) => { log('check', `${ok ? 'ok' : 'FAIL'} ${what}`); if (!ok) failures += 1 }

async function shot(page, step) {
  const file = `${args.out}-${step}.png`
  await page.screenshot({ path: file })
  log('screenshot', file)
}

async function openBanGoc(page) {
  await page.goto(args.url)
  await page.getByText('Tạo lần so sánh mới').first().click().catch(() => {})
  await page.getByText(/PDF \(kể cả bản scan\)|PDF kỹ thuật số/).first().click().catch(() => {})
  const inputs = page.locator('input[type=file]')
  await inputs.nth(0).setInputFiles(args.old)
  await inputs.nth(1).setInputFiles(args.new)
  const started = Date.now()
  await page.getByRole('button', { name: /Phân tích phiên bản/ }).click()
  await page.getByText('Kết quả phân tích').waitFor({ timeout: args.timeout })
  log('compare_ms', Date.now() - started)
  await page.waitForTimeout(800)
  // Các tab là nút, tên đúng 'Bản gốc' / 'Song song'.
  await page.getByRole('button', { name: 'Bản gốc', exact: true }).click()
  await page.waitForTimeout(2500)
  await shot(page, '1-layout')
}

// Phần tiêu đề điều khoản đầu tiên của ngăn chi tiết bị thanh "Chi tiết thay đổi" che bao nhiêu px
// (chỉ tính khi phần tử còn nhìn thấy một phần). Ở scrollTop = 0 giá trị khác 0 là lỗi bố cục.
async function headingClip(page) {
  return page.evaluate(() => {
    const header = document.querySelector('.layout-detail-header')
    const bodyEl = document.querySelector('.layout-detail-body')
    if (!header || !bodyEl) return null
    const limit = header.getBoundingClientRect().bottom
    const first = Array.from(bodyEl.querySelectorAll('*')).find((el) => {
      const r = el.getBoundingClientRect()
      return r.height > 0 && r.bottom > limit && el.children.length === 0 && el.textContent.trim()
    })
    if (!first) return null
    const r = first.getBoundingClientRect()
    return { text: first.textContent.trim().slice(0, 40), clipped_px: Math.max(0, Math.round(limit - r.top)) }
  })
}

async function scrollDetail(page, step) {
  const body = page.locator('.layout-detail-body').first()
  if (!(await body.count())) { log('detail_scroll', 'no panel'); return }
  await body.evaluate((el) => { el.scrollTop = 0 })
  await page.waitForTimeout(200)
  const atTop = await headingClip(page)
  const scrollable = await body.evaluate((el) => el.scrollHeight - el.clientHeight)
  for (const amount of [60, 68, 72, 80]) {
    await body.evaluate((el, px) => { el.scrollTop = px }, amount)
    await page.waitForTimeout(200)
    const after = await headingClip(page)
    const actual = await body.evaluate((el) => el.scrollTop)
    log('detail_scroll', { scrollable_px: scrollable, requested_px: amount, scrolled_px: actual, at_top: atTop, after })
    if (after?.text.startsWith('Văn bản')) required(after.clipped_px === 0, 'tiêu đề nội dung không bị che')
  }
  required(!atTop || atTop.clipped_px === 0, 'ngăn chi tiết ở đầu: tiêu đề không bị che')
  await shot(page, step)
}

async function scenarioChange(page) {
  const marks = page.locator('.layout-mark')
  const count = await marks.count()
  log('marks', count)
  required(count > 0, 'có ít nhất một thay đổi vẽ trên trang')
  if (count > 0) {
    await marks.nth(Math.min(1, count - 1)).click()
    await page.waitForTimeout(1200)
    await shot(page, '2-select-change')
    await scrollDetail(page, '2b-detail-scrolled')
  }
  const other = page.getByRole('button', { name: /Xem vị trí ở bản/ })
  required((await other.count()) > 0, 'nút "Xem vị trí ở bản cũ/mới"')
  if (await other.count()) {
    await other.first().click()
    await page.waitForTimeout(1200)
    await shot(page, '3-other-side')
  }
  const chips = page.locator('.layout-ocr-attention button')
  log('attention_chips', await chips.count())
  if (await chips.count()) { await chips.first().click(); await page.waitForTimeout(1500) }
  const ocrLine = page.locator('[aria-label^="Dòng OCR cần đối chiếu"]')
  const lines = await ocrLine.count()
  log('ocr_review_lines_on_page', lines)
  if (!lines) { log('note', 'không có dòng OCR cần đối chiếu: bỏ qua bước sửa (PDF số?)'); return }
  await ocrLine.first().click()
  await page.waitForTimeout(700)
  required(await page.locator('details.detail-ocr-box[open]').isVisible(), 'khối sửa mở khi chọn dòng OCR')
  const crop = page.getByRole('button', { name: 'Mở vùng ảnh gốc' })
  required((await crop.count()) > 0, 'nút "Mở vùng ảnh gốc"')
  if (await crop.count()) {
    await crop.first().click()
    const image = page.locator('.ocr-crop-image-wrap img')
    await image.waitFor({ state: 'visible' })
    required(await image.evaluate((el) => el.naturalWidth > 0 && el.naturalWidth <= 4096), 'ảnh cắt đã tải, trong giới hạn')
    await shot(page, '4-original-crop')
    await page.keyboard.press('Escape')
    await page.getByRole('dialog', { name: 'Vùng ảnh gốc OCR' }).waitFor({ state: 'hidden' })
  }
  const editor = page.getByLabel('Sửa chữ nhận dạng')
  required((await editor.count()) > 0, 'ô "Sửa chữ nhận dạng"')
  if (!(await editor.count())) return
  const sidePicker = page.getByRole('group', { name: 'Phiên bản PDF' })
  const side = await sidePicker.getByRole('button', { name: 'Bản cũ', pressed: true }).count() ? 'old' : 'new'
  const lineId = await page.locator('details.detail-ocr-box').getAttribute('data-ocr-line-id')
  const before = await editor.inputValue()
  await editor.fill(before.endsWith('.') ? before.slice(0, -1) : before + '.')
  await page.getByRole('button', { name: 'Lưu sửa' }).click()
  await page.waitForTimeout(400)
  await shot(page, '5-edit-pending')
  await page.getByRole('button', { name: 'Song song', exact: true }).click()
  required(await page.getByText(/1 dòng đã lưu sửa/).isVisible(), 'Song song báo có sửa chưa cập nhật')
  await page.getByRole('button', { name: 'Mở trong Bản gốc' }).click()
  const update = page.getByRole('button', { name: /Cập nhật so sánh/ })
  await update.waitFor({ state: 'visible' })
  required((await update.count()) > 0, 'nút "Cập nhật so sánh"')
  if (await update.count()) {
    const started = Date.now()
    const response = page.waitForResponse((r) => r.url().includes('/comparisons/structured/pdf'),
                                          { timeout: args.timeout })
    await update.click()
    const status = await response.then((r) => r.status()).catch(() => null)
    log('recompare_ms', Date.now() - started)
    required(status === 200, `so sánh lại trả 200 (nhận ${status})`)
    if (status === 200) {
      const result = await (await response).json()
      const pages = result[side + '_document'].ocr_pages
      const corrected = pages.flatMap((p) => p.lines).find((line) => line.id === lineId)
      required(corrected?.corrected && corrected.needs_review === false, 'API xác nhận đúng dòng vừa sửa')
      log('edited_side', side)
      // Returning from Song song re-opens Bản mới. Compare the same side as before.
      await sidePicker.getByRole('button', { name: side === 'old' ? 'Bản cũ' : 'Bản mới' }).click()
    }
    await page.waitForTimeout(1500)
    required((await page.locator('.layout-ocr-line.is-corrected[aria-label^="Dòng OCR cần đối chiếu"]').count()) === 0,
             'không gắn nhãn cần đối chiếu cho dòng đã sửa')
    log('corrected_labels', await page.getByText(/Chữ OCR đã sửa|Đã xác nhận/).count())
    log('ocr_review_lines_after', await ocrLine.count())
    await shot(page, '6-updated')
  }
}

async function scenarioFailed(page, kind) {
  const band = page.getByRole('region', { name: 'Trang cần xử lý' })
  const visible = (await band.count()) > 0
  required(visible, 'dải "Trang cần xử lý" hiện')
  const text = visible ? (await band.first().innerText()) : ''
  log('attention_text', text.replace(/\s+/g, ' ').slice(0, 300))
  required(!/quá 0 giây/.test(await page.locator('body').innerText()), 'không có "quá 0 giây"')
  const uncompared = await page.getByText(/Chưa so sánh được/).count()
  log('uncompared_labels', uncompared)
  const clean = await page.getByText(/Không có thay đổi|Hai phiên bản giống nhau/).count()
  required(clean === 0, 'kết quả không báo "sạch"')
  if (kind === 'failed') required(uncompared > 0, 'có hàng "Chưa so sánh được" (CONTRACT §3)')
  await shot(page, `2-${kind}`)
  if (visible) {
    const chip = band.first().locator('button')
    if (await chip.count()) { await chip.first().click(); await page.waitForTimeout(1200); await shot(page, `3-${kind}-page`) }
  }
  await scrollDetail(page, `4-${kind}-detail-scrolled`)
}

;(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined })
  try {
    const page = await browser.newPage({ viewport: { width: args.width, height: args.height }, deviceScaleFactor: 1 })
    await openBanGoc(page)
    if (args.scenario === 'change') await scenarioChange(page)
    else await scenarioFailed(page, args.scenario)
    await page.getByRole('button', { name: 'Song song', exact: true }).click()
    await page.waitForTimeout(1200)
    await shot(page, '9-side-by-side')
  } finally {
    await browser.close()
  }
  log('failures', failures)
  process.exit(failures ? 1 : 0)
})().catch((error) => { console.error(error); process.exit(2) })
