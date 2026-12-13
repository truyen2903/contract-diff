const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const http = require('node:http');
const https = require('node:https');
const os = require('node:os');
const path = require('node:path');
const { createHash, randomUUID } = require('node:crypto');
const { setTimeout: pause } = require('node:timers/promises');
const { pathToFileURL } = require('node:url');
const { parseArgs } = require('node:util');
const { createMock, reply, fixtureDir, sessionsPath, comparePath } = require('./ocr-browser-mock.cjs');

const tabName = 'PDF Scan / OCR';
const reliability = /Có thể bỏ sót hoặc đọc sai chữ, số và từ phủ định/;
const viewports = [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 568]];
const timeout = 12_000;
const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.woff2': 'font/woff2', '.wasm': 'application/wasm',
};
const outcome = { version: 1, startedAt: new Date().toISOString(), status: 'FAILED', checks: [] };

async function until(check, message, ms = timeout) {
  const end = performance.now() + ms;
  do {
    const value = await check();
    if (value) return value;
    await pause(30);
  } while (performance.now() < end);
  assert.fail(message);
}

async function step(name, run) {
  const result = { name, status: 'FAILED' };
  const start = performance.now();
  outcome.checks.push(result);
  try {
    const details = await run();
    result.status = 'PASSED';
    if (details !== undefined) result.details = details;
  } catch (error) {
    result.error = error.message;
    throw error;
  } finally {
    result.durationMs = Math.round(performance.now() - start);
  }
}

function skip(name, reason) {
  outcome.checks.push({ name, status: 'SKIPPED', reason });
}

function proxy(req, res, target) {
  const url = new URL(req.url, target);
  const forward = (url.protocol === 'https:' ? https : http).request(url, {
    method: req.method, headers: { ...req.headers, host: url.host },
  }, (response) => {
    res.writeHead(response.statusCode, response.headers);
    response.pipe(res);
  });
  forward.setTimeout(65_000, () => forward.destroy());
  forward.on('error', () => {
    if (!res.headersSent) reply(res, 502, { detail: 'Live upstream unavailable' });
    else res.destroy();
  });
  req.on('aborted', () => forward.destroy());
  res.on('close', () => { if (!res.writableFinished) forward.destroy(); });
  req.pipe(forward);
}

async function startServer({ dist, mock, backend, port }) {
  await fs.access(path.join(dist, 'index.html')).catch(() => {
    throw new Error(`Missing frontend build at ${dist}. Build with VITE_OCR_FIRST_CLASS_ENABLED=1 and pass --dist.`);
  });
  assert.ok((await fs.readdir(path.join(dist, 'assets'))).some((name) => /^pdf-.*\.js$/.test(name)),
    'Expected a separate production pdf.js chunk to monitor');
  let origin;
  const server = http.createServer(async (req, res) => {
    const { pathname } = new URL(req.url, origin);
    if (pathname.startsWith('/api/')) {
      if (!mock) return proxy(req, res, backend);
      try {
        return await mock.handle(req, res, origin);
      } catch (error) {
        mock.violations.push(error.message);
        return reply(res, 500, { error_code: 'MOCK_CONTRACT_VIOLATION', detail: 'Invalid browser request' });
      }
    }
    try {
      const asset = pathname === '/' ? 'index.html' : pathname.slice(1);
      if (!/^(?:index\.html|assets\/[\w.@-]+)$/.test(asset)) return reply(res, 404);
      const body = await fs.readFile(path.join(dist, asset));
      res.writeHead(200, { 'Content-Type': mime[path.extname(asset)] ?? 'application/octet-stream' });
      res.end(body);
    } catch {
      reply(res, 404);
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  origin = `http://127.0.0.1:${server.address().port}`;
  return {
    origin,
    close: () => new Promise((resolve) => {
      mock?.dispose();
      server.close(resolve);
      server.closeAllConnections();
    }),
  };
}

async function liveAvailability(backend) {
  if (!backend) return 'No live backend URL was supplied';
  let response;
  try {
    response = await fetch(new URL(`${sessionsPath}/${randomUUID()}`, backend), {
      headers: { Authorization: 'Bearer ' + '0'.repeat(43) },
      redirect: 'manual', signal: AbortSignal.timeout(3000),
    });
  } catch (error) {
    return `Capability probe could not reach the configured backend (${error.cause?.code ?? error.name})`;
  }
  const { error_code: code } = await response.json().catch(() => ({}));
  if (response.status === 404 && code === 'OCR_SESSION_NOT_FOUND') return null;
  if ((response.status === 404 && (!code || code === 'OCR_DISABLED'))
    || (response.status === 503 && ['OCR_CONTAINMENT_UNAVAILABLE', 'OCR_ENGINE_UNAVAILABLE'].includes(code))
    || [502, 504].includes(response.status)) {
    return `Live OCR capability unavailable (HTTP ${response.status}${code ? `, ${code}` : ''})`;
  }
  throw new Error(`Unexpected live capability response (HTTP ${response.status}${code ? `, ${code}` : ''})`);
}

// Match production Rollup chunks and separately named pdf.js assets.
const pdfAsset = /\/(?:pdf(?:\.worker(?:\.min)?)?-[^/]+\.m?js|pdfjs-dist\/|OverlayView-[^/]+\.js)|\.(?:bcmap|pfb|wasm)(?:$|\?)/i;

async function browserPage(browser, origin, [width, height], mock, run) {
  const context = await browser.newContext({
    viewport: { width, height }, acceptDownloads: true, serviceWorkers: 'block',
    reducedMotion: 'reduce', hasTouch: width <= 768,
  });
  const monitor = { responses: [], consoleErrors: [], pageErrors: [], external: [], pdfAssets: new Set() };
  const outside = (url) => /^(?:https?|wss?):/.test(url) && new URL(url).origin !== origin;
  await context.route(outside, (route) => route.abort());
  await context.routeWebSocket(/.*/, async (socket) => {
    const url = new URL(socket.url());
    monitor.external.push(`${url.origin}${url.pathname}`);
    await socket.close();
  });
  context.on('request', (request) => {
    const url = request.url();
    if (outside(url)) monitor.external.push(`${new URL(url).origin}${new URL(url).pathname}`);
    if (pdfAsset.test(url)) monitor.pdfAssets.add(new URL(url).pathname);
  });
  context.on('response', (response) => {
    monitor.responses.push({ path: new URL(response.url()).pathname, method: response.request().method(), status: response.status() });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(timeout);
  page.on('pageerror', (error) => monitor.pageErrors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') monitor.consoleErrors.push({
      text: message.text(), url: message.location().url,
    });
  });
  let failure;
  try {
    await run(page, monitor);
  } catch (error) {
    failure = error;
    if (page.url().startsWith(origin + '/')) {
      // Give pagehide a chance to release sessions even when an assertion fails.
      await page.goto('about:blank', { timeout: 3000 }).catch(() => {});
    }
  } finally {
    await context.close();
  }
  await step(`browser isolation and runtime — ${width}px`, () => {
    // Chromium emits resource diagnostics for intentionally returned HTTP errors.
    // Match them to the exact request and response rather than ignoring console errors in general.
    const httpDiagnostics = [];
    const unexpected = monitor.consoleErrors.filter(({ url, text }) => {
      if (!url.startsWith(origin + '/api/')) return true;
      const pathname = new URL(url).pathname;
      const code = Number(text.match(/^Failed to load resource: the server responded with a status of (\d{3})\b/)?.[1]);
      const allowed = (code === 404 && pathname.startsWith(sessionsPath + '/'))
        || (code === 503 && pathname.endsWith('/pages/2/preview') && !!mock)
        || (code === 422 && pathname.endsWith('/pages/4/recognize') && !!mock)
        || (code === 409 && pathname.endsWith('/pages/3/preview') && !!mock);
      if (!allowed || !monitor.responses.some((entry) => entry.path === pathname && entry.status === code)) return true;
      httpDiagnostics.push({ path: pathname.replace(/sessions\/[^/]+/, 'sessions/{id}'), status: code });
      return false;
    });
    assert.deepEqual(monitor.external, [], 'Out-of-origin browser requests');
    assert.deepEqual([...monitor.pdfAssets], [], 'OCR must keep Overlay and pdf.js lazy');
    assert.deepEqual(monitor.pageErrors, [], 'Uncaught browser exceptions');
    assert.deepEqual(unexpected, [], 'Unexpected browser console errors');
    assert.deepEqual(mock?.violations ?? [], [], 'Mock request contract violations');
    return { expectedHttpDiagnostics: httpDiagnostics, outsideOriginRequests: 0, pdfJsRequests: 0 };
  }).catch((error) => { failure ??= error; });
  if (failure) throw failure;
}

function responseFor(page, method, pathname, wait = timeout) {
  const pending = page.waitForResponse((response) => {
    const { pathname: actual } = new URL(response.url());
    return response.request().method() === method
      && (typeof pathname === 'string' ? actual === pathname : pathname.test(actual));
  }, { timeout: wait });
  // The action initiating this response can itself fail. Its error should be
  // recorded while the pending listener is disposed with the browser context.
  void pending.catch(() => {});
  return pending;
}

async function capabilityCase(browser, origin, mock, capability) {
  mock.setCapability(capability);
  await browserPage(browser, origin, viewports[0], mock, async (page) => {
    const probe = responseFor(page, 'GET', /^\/api\/v1\/ocr\/sessions\/[^/]+$/);
    await page.goto(origin);
    assert.equal((await probe).status(), 404);
    await page.getByRole('tab', { name: 'PDF kỹ thuật số' }).waitFor();
    const tab = page.getByRole('tab', { name: tabName, exact: true });
    if (capability === 'enabled') await tab.waitFor();
    else {
      // Let Fetch resolve and React process the probe result before asserting absence.
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.equal(await tab.count(), 0, `OCR tab visible for ${capability} capability`);
    }
    assert.equal(mock.events.filter((event) => event.method !== 'GET').length, 0, 'Probe allocated a session');
  });
}

async function upload(page, card, filename, count, drop) {
  const filePath = path.join(fixtureDir, filename);
  const create = responseFor(page, 'POST', sessionsPath, 45_000);
  if (drop) {
    const bytes = [...await fs.readFile(filePath)];
    const handled = await card.locator('.file-drop-inner').evaluate((element, { bytes, filename }) => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File([new Uint8Array(bytes)], filename, { type: 'application/pdf' }));
      element.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer }));
      return !element.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer }));
    }, { bytes, filename });
    assert.ok(handled, 'File drop must be handled by the application');
  } else {
    await card.locator('input[type="file"]').setInputFiles(filePath);
  }
  const response = await create;
  assert.equal(response.status(), 201, 'OCR session creation');
  const { session_token: token, session } = await response.json();
  assert.equal(session.page_count, count, `Authoritative page count for ${filename}`);
  await card.getByText(new RegExp(`^${count} trang ·`)).waitFor();
  return { id: session.session_id, token };
}

async function tabTo(page, locator) {
  for (let index = 0; index < 55; index++) {
    if (await locator.evaluate((element) => document.activeElement === element)) return;
    await page.keyboard.press('Tab');
  }
  assert.fail('Keyboard Tab could not reach the requested review control');
}

async function enabled(locator) {
  await locator.waitFor();
  await until(() => locator.isEnabled(), 'Expected control to be enabled');
}

async function checkLayout(page, widths, state) {
  const metrics = [];
  for (const [width, height] of widths) {
    await page.setViewportSize({ width, height });
    const layout = await page.evaluate((state) => {
      const root = document.documentElement;
      const image = document.querySelector('.ocr-image-frame img');
      const imageBox = document.querySelector('.ocr-image-pane')?.getBoundingClientRect();
      const editor = document.querySelector('.ocr-editor')?.getBoundingClientRect();
      const confirmation = [...document.querySelectorAll('.ocr-review-workspace button')].find((button) =>
        button.textContent === 'Xác nhận đã đối chiếu ảnh gốc');
      const crop = document.querySelector('.ocr-crop-window')?.getBoundingClientRect();
      return {
        state, width: innerWidth, root: root.scrollWidth, body: document.body.scrollWidth,
        rasters: document.querySelectorAll('.ocr-image-frame img').length,
        imageLoaded: Boolean(image?.complete && image.naturalWidth > 0),
        sideBySide: Boolean(imageBox && editor && imageBox.right <= editor.left && Math.abs(imageBox.top - editor.top) <= 2),
        stacked: Boolean(imageBox && editor && imageBox.bottom <= editor.top),
        confirmHeight: confirmation?.getBoundingClientRect().height,
        cropHeight: crop?.height,
      };
    }, state);
    assert.ok(layout.root <= width && layout.body <= width, `${state} overflows at ${width}px: ${JSON.stringify(layout)}`);
    if (state === 'review') {
      assert.equal(layout.rasters, 1);
      assert.ok(layout.imageLoaded, 'Original page PNG must be decoded');
      assert.equal(width >= 1024 ? layout.sideBySide : layout.stacked, true, `Review arrangement at ${width}px`);
      if (width <= 768) {
        assert.ok(layout.confirmHeight >= 44, 'Review confirmation touch target');
        assert.ok(layout.cropHeight >= 72 && layout.cropHeight <= 96, 'Active-line crop height');
      }
    }
    metrics.push(layout);
  }
  return metrics;
}

async function download(page, click, directory, name) {
  const [file] = await Promise.all([page.waitForEvent('download'), click()]);
  assert.equal(await file.failure(), null);
  const destination = path.join(directory, name);
  await file.saveAs(destination);
  const bytes = await fs.readFile(destination);
  return { destination, text: new TextDecoder('utf-8', { fatal: true }).decode(bytes),
    evidence: { path: destination, bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex') } };
}

async function review(page, pageNumber) {
  await page.getByRole('button', { name: /^Xem và hiệu đính/ }).last().click();
  const section = page.getByRole('region', { name: /^Hiệu đính OCR/ });
  const heading = section.getByRole('heading', { name: /^Hiệu đính OCR/ });
  await until(() => heading.evaluate((element) => document.activeElement === element), 'Review heading did not receive focus');
  const chooser = section.getByLabel('Trang đang xem');
  await chooser.selectOption(String(pageNumber));
  await section.getByRole('img', { name: `Ảnh gốc trang ${pageNumber}`, exact: true }).waitFor();
  await enabled(section.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' }));
  return section;
}

async function confirmReview(page, section, keyboard = false) {
  const button = section.getByRole('button', { name: 'Xác nhận đã đối chiếu ảnh gốc' });
  const response = responseFor(page, 'PUT', /\/pages\/\d+\/review$/);
  if (keyboard) {
    await tabTo(page, button);
    await page.keyboard.press('Enter');
  } else {
    await button.click();
  }
  assert.equal((await response).status(), 200, 'Page review save');
  await section.getByText('Đã lưu bản đối chiếu.', { exact: true }).waitFor();
}

async function editByKeyboard(page, section, mock) {
  const first = section.getByRole('textbox', { name: 'Dòng 1', exact: true });
  const second = section.getByRole('textbox', { name: 'Dòng 2', exact: true });
  await tabTo(page, first);
  const cdp = await page.context().newCDPSession(page);
  try {
    const edited = mock ? 'Article 1. Amount 10 — vérifié' : (await first.inputValue()) + ' — vérifié';
    await page.keyboard.press('Control+a');
    await cdp.send('Input.imeSetComposition', { text: edited, selectionStart: edited.length, selectionEnd: edited.length });
    // Blink owns the preedit text. Send an IME-like shortcut event while composing
    // to verify the application does not handle it as an editor shortcut.
    const ignored = await first.evaluate((element) => element.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'ArrowDown', altKey: true, isComposing: true, bubbles: true, cancelable: true,
    })));
    assert.ok(ignored && await first.evaluate((element) => document.activeElement === element));
    await cdp.send('Input.insertText', { text: edited });
    assert.equal(await first.inputValue(), edited);
    if (await second.count()) {
      await page.keyboard.press('Alt+ArrowDown');
      assert.equal(await second.evaluate((element) => document.activeElement === element), true);
      await page.keyboard.press('Alt+ArrowUp');
      assert.equal(await first.evaluate((element) => document.activeElement === element), true);
    }
    await page.keyboard.press('Escape');
    assert.equal(await first.evaluate((element) => document.activeElement === element.closest('.ocr-editor-line')), true);
    return edited;
  } finally {
    await cdp.detach();
  }
}

async function exercise(browser, origin, viewport, mock, backend, newKind, directory) {
  const caseName = `SCAN→${newKind} at ${viewport[0]}px`;
  await browserPage(browser, origin, viewport, mock, async (page, monitor) => {
    const oldCard = page.getByRole('region', { name: 'Tài liệu PDF cần OCR', exact: true });
    const button = (name) => page.getByRole('button', { name, exact: true });
    let old;
    let next;
    let edited;
    const lastPage = mock ? 4 : 2;

    await step(`${caseName} — capability, one drop, authoritative count and settings`, async () => {
      await page.goto(origin);
      await page.getByRole('tab', { name: tabName, exact: true }).click();
      assert.equal(await page.getByRole('radio', { name: 'OCR 1 tài liệu độc lập', exact: true }).isChecked(), true);
      old = await upload(page, oldCard, 'old-scan.pdf', 4, true);
      await oldCard.getByLabel(/^Phạm vi trang/).selectOption('range');
      await oldCard.getByLabel('Khoảng trang — Tài liệu PDF cần OCR', { exact: true }).fill(`2-${lastPage}`);
      await oldCard.getByLabel('Ngôn ngữ nhận dạng (OCR)').selectOption('eng');
      const force = oldCard.getByRole('checkbox', { name: /^Ép chạy OCR/ });
      assert.equal(await force.isChecked(), true);
      if (mock) await force.uncheck();
      await enabled(button('Bắt đầu nhận dạng OCR'));
      assert.equal(monitor.responses.filter(({ method, path }) => method === 'POST' && path === sessionsPath).length, 1);
      return { physicalPages: 4, selectedPages: [2, lastPage], language: 'eng', policy: mock ? 'AUTO_MIXED' : 'FORCE_OCR' };
    });

    await step(`${caseName} — per-page scheduler`, async () => {
      const selection = responseFor(page, 'PUT', /\/selection$/);
      await button('Bắt đầu nhận dạng OCR').click();
      const saved = await selection;
      assert.equal(saved.status(), 200);
      assert.deepEqual((await saved.json()).selection, {
        first_page: 2, last_page: lastPage, language: 'eng', policy: mock ? 'AUTO_MIXED' : 'FORCE_OCR',
      });
      const status = oldCard.getByRole('list', { name: /^Trạng thái từng trang/ });
      const row = (pageNumber) => status.getByRole('listitem').filter({ hasText: new RegExp(`^Trang ${pageNumber}`) });
      const progress = oldCard.getByRole('progressbar');
      await status.waitFor();
      assert.equal(await status.getByRole('listitem').count(), lastPage - 1);
      assert.equal(await progress.getAttribute('max'), String(lastPage - 1));

      if (mock) {
        await oldCard.getByRole('status').filter({ hasText: 'Đang chờ để thử lại một lần' }).waitFor();
        await row(2).getByText('Kết quả đã lưu · Hoàn tất', { exact: true }).waitFor();
        await row(3).getByText(/Lần gần nhất.*Đang chạy/).waitFor();
        const events = () => mock.events.filter(({ session }) => session === old.id);
        const held = await until(() => events().find(({ path, admitted }) => path.endsWith('/pages/3/preview') && admitted),
          'Page 3 preview was never admitted');
        assert.equal(await progress.getAttribute('value'), '1');
        await button('Hủy nhận dạng').click();
        await oldCard.getByText(/^Đã dừng nhận dạng OCR/).waitFor();
        await row(3).getByText(/Lần gần nhất.*Đã hủy/).waitFor();
        assert.ok(!events().some(({ page }) => page === 4), 'Stop dispatched a pending page');
        const cancel = events().find(({ path }) => path.endsWith('/cancel'));
        assert.equal(cancel?.operation, held.operation);
        assert.equal(cancel?.status, 200);
        assert.ok(events().some(({ method, path, at, status }) =>
          method === 'GET' && path.endsWith(old.id) && at >= cancel.at && status === 200), 'Stop did not reconcile');
        await button('Tiếp tục các trang còn lại').click();
        await row(4).getByText(/Lần gần nhất.*Lỗi/).waitFor();
        assert.equal(await progress.getAttribute('value'), '1');
        assert.equal(events().filter(({ page, path }) => page === 3 && path.endsWith('/preview')).length, 1,
          'Resume must leave cancelled page for explicit retry');
        for (const pageNumber of [4, 3]) {
          await row(pageNumber).getByRole('button', { name: `Thử lại trang ${pageNumber}`, exact: true }).click();
          await row(pageNumber).getByText('Kết quả đã lưu · Hoàn tất', { exact: true }).waitFor();
          await enabled(button('Xem và hiệu đính'));
        }
        const sequence = events().filter(({ method, page }) => method === 'POST' && page);
        assert.ok(held.status === undefined || held.status === 409, 'In-flight preview committed after Stop');
        assert.deepEqual(sequence.map(({ path, status }) => [path.split('/').slice(-2).join('/'), status ?? null]), [
          ['2/preview', 503], ['2/preview', 200], ['2/recognize', 200], ['3/preview', held.status ?? null],
          ['4/preview', 200], ['4/recognize', 422], ['4/recognize', 200], ['3/preview', 200], ['3/recognize', 200],
        ]);
        assert.equal(sequence[0].operation, sequence[1].operation);
        assert.ok(sequence[1].at - sequence[0].at >= 4950, 'Client retried before Retry-After');
        assert.notEqual(sequence[5].operation, sequence[6].operation, 'Explicit retry needs a fresh UUID');
        assert.notEqual(sequence[3].operation, sequence[7].operation, 'Cancelled preview needs a fresh UUID');
        assert.equal(await progress.getAttribute('value'), '3');
        assert.equal(await oldCard.getByLabel('Ngôn ngữ nhận dạng (OCR)').isDisabled(), true,
          'Admission must lock scan settings');
        return {
          attempts: sequence.map(({ path, status }) => ({ stage: path.split('/').slice(-2).join('/'), status: status ?? null })),
          backoffMs: Math.round(sequence[1].at - sequence[0].at), stopReconciled: true, finalProgress: '3/3',
        };
      }
      await row(2).getByText(/Kết quả đã lưu · (Hoàn tất|Chưa hoàn tất)/).waitFor({ timeout: 65_000 });
      assert.equal(await progress.getAttribute('value'), '1');
      return { finalProgress: '1/1' };
    });
    if (!mock) skip(`${caseName} — busy, stop and retry injection`, 'Deterministic faults exist in the mock only');

    await step(`${caseName} — original image, layout, keyboard/IME and provenance`, async () => {
      const section = await review(page, 2);
      const editor = section.getByRole('region', { name: 'Văn bản OCR' });
      await editor.getByText('OCR thử nghiệm', { exact: true }).first().waitFor();
      await tabTo(page, editor.getByRole('textbox', { name: 'Dòng 1', exact: true }));
      if (mock) await section.getByRole('button', { name: 'Vị trí dòng 1 trên ảnh', exact: true }).waitFor();
      const metrics = await checkLayout(page, mock ? viewports : [viewport], mock ? 'review' : 'live review');
      if (!mock) assert.ok(metrics[0].imageLoaded && metrics[0].rasters === 1);
      await page.setViewportSize({ width: viewport[0], height: viewport[1] });
      edited = await editByKeyboard(page, section, mock);
      await editor.getByText('Đã chỉnh sửa thủ công', { exact: true }).first().waitFor();
      await confirmReview(page, section, true);
      await editor.getByText('Đã chỉnh sửa thủ công', { exact: true }).first().waitFor();
      if (mock) {
        await section.getByLabel('Trang đang xem').selectOption('3');
        await editor.getByText('Trích xuất trực tiếp', { exact: true }).first().waitFor();
        await section.getByLabel('Trang đang xem').selectOption('2');
      }
      return { metrics, keyboardReviewSave: true, imeComposition: true };
    });

    await step(`${caseName} — warning-bearing standalone text export`, async () => {
      const before = monitor.responses.filter((event) => event.method === 'PUT' && event.path.endsWith('/review')).length;
      const transcript = await download(page, () => button('Tải văn bản (.txt)').click(), directory, `standalone-${newKind}.txt`);
      assert.match(transcript.text, /^\[CẢNH BÁO: OCR thử nghiệm \(Experimental\)\]/);
      assert.match(transcript.text, reliability);
      assert.match(transcript.text, /old-scan\.pdf/);
      assert.match(transcript.text, /--- Trang 2 ---/);
      assert.ok(transcript.text.includes(edited), 'Export must include the committed Unicode correction');
      if (mock) {
        for (const number of [3, 4]) assert.ok(transcript.text.includes(`--- Trang ${number} ---`));
      }
      assert.equal(monitor.responses.filter((event) => event.method === 'PUT' && event.path.endsWith('/review')).length, before);
      return transcript.evidence;
    });

    await step(`${caseName} — handoff and AEDD result`, async () => {
      const oldStages = () => monitor.responses.filter(({ method, path }) => method === 'POST'
        && path.startsWith(`${sessionsPath}/${old.id}/`) && /\/(?:preview|recognize)$/.test(path)).length;
      const completedStages = oldStages();
      await page.getByRole('button', { name: /^Đưa sang so sánh với tài liệu khác/ }).click();
      const handoff = page.getByRole('heading', { name: 'Phạm vi gửi sang AEDD' });
      await handoff.waitFor();
      await until(() => handoff.evaluate((element) => document.activeElement === element), 'Handoff heading did not receive focus');
      const newCard = page.getByRole('region', { name: 'Phiên bản mới', exact: true });
      const compare = button('So sánh hai phiên bản →');
      assert.equal(await compare.isDisabled(), true);
      if (newKind === 'DIGITAL') await newCard.getByLabel('Loại PDF — Phiên bản mới').selectOption('DIGITAL');
      next = await upload(page, newCard, newKind === 'DIGITAL' ? 'new-digital.pdf' : 'new-scan.pdf', 1, false);
      if (newKind === 'SCAN') {
        await newCard.getByLabel('Ngôn ngữ nhận dạng (OCR)').selectOption('eng');
        await button('Chạy OCR bản mới').click();
        await enabled(button('Xem và hiệu đính — Phiên bản mới'));
        await confirmReview(page, await review(page, 1));
      }
      await page.getByLabel('Khoảng gửi đi — Phiên bản cũ').fill('2-2');
      await page.getByLabel('Khoảng gửi đi — Phiên bản mới').fill('1-1');
      const compareResponse = responseFor(page, 'POST', comparePath, 65_000);
      await compare.click();
      const response = await compareResponse;
      assert.equal(response.status(), 200, 'OCR comparison');
      const { scan_ocr: scope, warnings } = await response.json();
      assert.deepEqual([scope.old.kind, scope.new.kind], ['SCAN', newKind]);
      assert.ok(warnings.includes('OCR_CONTENT_UNVERIFIED'));
      assert.deepEqual(scope.old.range, { first_page: 2, last_page: 2 });
      assert.deepEqual(scope.new.range, { first_page: 1, last_page: 1 });
      const result = page.getByRole('heading', { name: 'Kết quả phân tích' });
      await result.waitFor();
      await until(() => result.evaluate((element) => document.activeElement === element), 'Result heading did not receive focus');
      const summary = page.getByRole('region', { name: 'Tổng hợp trạng thái kết quả' });
      await summary.getByText(reliability).waitFor();
      await summary.getByText(/Trang 2–2/).first().waitFor();
      await summary.getByText(/Trang 1–1/).first().waitFor();
      await summary.getByRole('button', { name: /cảnh báo/ }).click();
      await summary.getByRole('list', { name: 'Danh sách cảnh báo' })
        .getByText(/Nội dung OCR chưa xác thực|Có văn bản đã chỉnh sửa thủ công/).first().waitFor();
      await button('Overlay').click();
      await page.getByText(/Không thể chồng lớp hình học cho kết quả OCR này/).waitFor();
      await button('Toàn văn').click();
      const fullDocument = page.getByRole('region', { name: 'Toàn văn tài liệu đối chiếu' });
      await fullDocument.locator('[data-provenance-side="old"]').getByText('Đã chỉnh sửa thủ công', { exact: true })
        .filter({ visible: true }).first().waitFor();
      await fullDocument.locator('[data-provenance-side="new"]').getByText(
        newKind === 'DIGITAL' ? 'Trích xuất trực tiếp' : 'OCR thử nghiệm', { exact: true })
        .filter({ visible: true }).first().waitFor();
      const metrics = await checkLayout(page, mock ? viewports : [viewport], 'result');
      await page.setViewportSize({ width: viewport[0], height: viewport[1] });
      assert.equal(monitor.responses.filter(({ method, path }) => method === 'POST' && path === sessionsPath).length, 2,
        'Handoff must reuse the uploaded scan session');
      assert.equal(oldStages(), completedStages, 'Handoff must reuse the saved scan recognition');
      if (mock) {
        assert.deepEqual(mock.events.find((event) => event.path === comparePath && event.ranges)?.ranges,
          [{ first_page: 2, last_page: 2 }, { first_page: 1, last_page: 1 }]);
      }
      return { metrics, warningsVisible: true };
    });

    await step(`${caseName} — original line image in result evidence`, async () => {
      const { length: consoleStart } = monitor.consoleErrors;
      const { length: pageErrorStart } = monitor.pageErrors;
      await button('Song song').click();
      const analysis = page.getByRole('region', { name: 'Phân tích điều khoản', exact: true });
      const details = analysis.getByRole('button', { name: 'Chi tiết', exact: true });
      await details.click();
      const audit = analysis.getByRole('heading', { name: 'OCR gốc → Đã sửa', exact: true });
      await audit.waitFor();
      const edit = audit.locator('xpath=following-sibling::ul[1]').getByRole('listitem')
        .filter({ has: page.getByText(edited, { exact: true }) });
      await edit.waitFor();
      assert.equal(await edit.locator('q').nth(1).textContent(), edited, 'Audit must show the committed correction');
      const showContext = edit.getByRole('button', { name: /^Xem ngữ cảnh ảnh gốc · Bản cũ · Trang 2 · Dòng 1 · Trước khi hiệu đính$/ });
      await showContext.click();
      // The source img remains attached but is hidden once its cropped view is ready.
      const image = edit.getByAltText('Ảnh gốc · Bản cũ · Trang 2', { exact: true });
      await image.waitFor({ state: 'attached' });
      const naturalWidth = await until(() => image.evaluate((element) => element.naturalWidth), 'Original image did not decode');
      const crop = edit.getByRole('img', { name: 'Vùng dòng gốc · Bản cũ · Trang 2 · Trước khi hiệu đính', exact: true });
      await crop.waitFor({ state: 'visible' });
      const src = await image.getAttribute('src');
      assert.ok(await crop.evaluate((element, imageSrc) => getComputedStyle(element).backgroundImage.includes(imageSrc), src),
        'Original line crop must use the decoded image');

      await edit.getByRole('button', { name: /^Ẩn ngữ cảnh ảnh gốc/ }).press('Escape');
      await audit.waitFor({ state: 'hidden' });
      assert.equal(await details.getAttribute('aria-expanded'), 'false');
      assert.ok(await details.evaluate((element) => document.activeElement === element), 'Escape must restore focus to Chi tiết');
      assert.deepEqual(monitor.consoleErrors.slice(consoleStart), [], 'Result evidence console errors');
      assert.deepEqual(monitor.pageErrors.slice(pageErrorStart), [], 'Result evidence page errors');
      return { naturalWidth, cropVisible: true, closedWithEscape: true };
    });

    await step(`${caseName} — offline HTML report`, async () => {
      let confirmation;
      page.once('dialog', async (dialog) => {
        confirmation = dialog.message();
        await dialog.accept();
      });
      const report = await download(page, () => button('Xuất báo cáo').click(), directory, `report-${newKind}.html`);
      assert.match(confirmation, /Bạn có muốn tải xuống không/);
      assert.match(report.text, /Phạm vi so sánh OCR/);
      assert.match(report.text, reliability);
      assert.match(report.text, /OCR gốc → Đã sửa/);
      assert.ok(report.text.includes(edited), 'Audit must include the committed correction');
      assert.match(report.text, /default-src 'none'; style-src 'unsafe-inline'/);
      const reportWithoutJumpLinks = report.text.replace(/\s[hH][rR][eE][fF]\s*=\s*(?:(["'])#alignment-\d+\1|#alignment-\d+)(?=[\s>])/g, '');
      assert.doesNotMatch(reportWithoutJumpLinks, /<script\b|<(?:link|iframe|img)\b|\s(?:src|href)\s*=/i);
      const offline = await browser.newContext({ offline: true, serviceWorkers: 'block' });
      try {
        const reportPage = await offline.newPage();
        const requests = [];
        const consoleErrors = [];
        const pageErrors = [];
        reportPage.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()); });
        reportPage.on('pageerror', (error) => pageErrors.push(error.message));
        offline.on('request', (request) => { if (/^https?:/.test(request.url())) requests.push(request.url()); });
        await reportPage.goto(pathToFileURL(report.destination).href);
        await reportPage.getByRole('heading', { name: 'ContractDiff · Báo cáo so sánh' }).waitFor();
        await reportPage.getByRole('heading', { name: 'Phạm vi so sánh OCR' }).waitFor();
        assert.deepEqual(requests, []);
        assert.deepEqual(consoleErrors, [], 'Offline report console errors');
        assert.deepEqual(pageErrors, [], 'Offline report page errors');
      } finally {
        await offline.close();
      }
      return report.evidence;
    });

    await step(`${caseName} — navigation pagehide DELETE`, async () => {
      const capabilities = [old, next];
      await page.goto('about:blank');
      if (mock) {
        await until(() => capabilities.every(({ id }) => mock.events.some(({ method, session, status }) =>
          method === 'DELETE' && session === id && status === 204)), 'Mock did not receive authenticated DELETE for both sessions');
        return { confirmedDeletes: 2, statuses: [204, 204] };
      }
      await Promise.all(capabilities.map(({ id, token }, index) => until(async () => {
        const response = await fetch(new URL(`${sessionsPath}/${id}`, backend), {
          headers: { Authorization: `Bearer ${token}` }, signal: AbortSignal.timeout(3000),
          redirect: 'error',
        });
        if (response.status === 200) {
          await response.body?.cancel();
          return false;
        }
        assert.equal(response.status, 404, 'Unexpected live session lookup status');
        assert.equal((await response.json()).error_code, 'OCR_SESSION_NOT_FOUND');
        return true;
      }, `Live ${index === 0 ? 'old' : 'new'} session was not revoked after pagehide`)));
      return { revokedSessions: 2, lookupStatus: 404, lookupErrorCode: 'OCR_SESSION_NOT_FOUND' };
    });
  });
}

async function main(values) {
  const mode = values.mode;
  assert.ok(['mock', 'live'].includes(mode), '--mode must be mock or live');
  outcome.mode = mode;
  assert.ok(!values.fault || (mode === 'mock' && values.fault === 'page-count'), 'Only mock supports --fault page-count');
  const backendUrl = values['backend-url'] ?? process.env.CONTRACTDIFF_API_TARGET ?? 'http://127.0.0.1:8000';
  const backend = mode === 'live' && backendUrl ? new URL(backendUrl) : null;
  assert.ok(!backend || (['http:', 'https:'].includes(backend.protocol) && !backend.username && !backend.password),
    'Live backend URL must be HTTP(S) with no embedded credentials');
  if (mode === 'live') {
    const unavailable = await liveAvailability(backend);
    if (unavailable) {
      outcome.status = 'SKIPPED';
      outcome.summary = 'SKIPPED: backend not available';
      skip('live browser matrix', unavailable);
      return;
    }
  }

  let browser;
  await step('launch headless Chromium', async () => {
    const { chromium } = require(process.env.CONTRACTDIFF_PLAYWRIGHT_MODULE || 'playwright');
    const executablePath = process.env.CONTRACTDIFF_CHROMIUM_EXECUTABLE;
    const channel = process.env.CONTRACTDIFF_CHROMIUM_CHANNEL;
    browser = await chromium.launch({
      headless: true, chromiumSandbox: true, timeout: 15_000,
      ...(executablePath ? { executablePath } : channel ? { channel } : {}),
    });
    outcome.browser = browser.version();
    return { version: outcome.browser };
  }).catch((error) => {
    skip('OCR browser matrix', 'Headless Chromium did not launch');
    throw error;
  });
  let server;
  try {
    const demo = mode === 'live' && process.env.CONTRACTDIFF_DEMO_URL;
    const dist = path.resolve(values.dist ?? path.join(__dirname, '../dist'));
    const serveBuild = (mock) => startServer({
      dist, mock, backend, port: Number(values.port ?? (mode === 'live' ? 15171 : 0)),
    });
    const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'aedd-ocr-browser-'));
    outcome.artifacts = directory;
    if (mode === 'mock') {
      const probeMock = await createMock();
      server = await serveBuild(probeMock);
      for (const capability of ['disabled', 'generic', 'enabled']) {
        await step(`capability probe — ${capability}`, () => capabilityCase(browser, server.origin, probeMock, capability));
      }
      await server.close();
      server = null;
    }

    const failures = [];
    for (const [index, kind] of ['DIGITAL', 'SCAN'].entries()) {
      if (values.fault && index) break;
      const mock = mode === 'mock' ? await createMock({ fault: values.fault }) : null;
      const viewport = viewports[index === 0 ? 0 : 3];
      try {
        if (!demo) server = await serveBuild(mock);
        await exercise(browser, demo ? new URL(demo).origin : server.origin, viewport, mock, backend, kind, directory);
      } catch (error) {
        failures.push(`SCAN→${kind}: ${error.message}`);
      } finally {
        await server?.close();
        server = null;
      }
    }
    assert.equal(failures.length, 0, failures.join('\n'));
    outcome.status = 'PASSED';
  } finally {
    try {
      await server?.close();
    } finally {
      await browser.close();
    }
  }
}

(async () => {
  let destination = path.join(os.tmpdir(), 'aedd-ocr-browser-result.json');
  try {
    const { values } = parseArgs({ options: {
      mode: { type: 'string', default: 'mock' }, 'backend-url': { type: 'string' }, dist: { type: 'string' },
      out: { type: 'string' }, port: { type: 'string' }, fault: { type: 'string' },
    } });
    destination = path.resolve(values.out ?? destination);
    await main(values);
  } catch (error) {
    outcome.status = 'FAILED';
    outcome.error = error.message;
    process.exitCode = 1;
  }
  outcome.finishedAt = new Date().toISOString();
  const count = (status) => outcome.checks.filter((check) => check.status === status).length;
  const summary = outcome.summary ?? `${outcome.status} (${outcome.mode ?? 'setup'}): ${count('PASSED')} passed, ${count('FAILED')} failed, ${count('SKIPPED')} skipped`;
  await fs.mkdir(path.dirname(destination), { recursive: true });
  await fs.writeFile(destination, JSON.stringify(outcome, null, 2) + '\n');
  console.log(summary);
  if (outcome.error) console.error(outcome.error.split('\n')[0]);
  console.log(`Result JSON: ${destination}`);
})().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
