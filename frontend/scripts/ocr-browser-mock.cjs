const assert = require('node:assert/strict');
const { randomBytes, randomUUID } = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');

const sessionsPath = '/api/v1/ocr/sessions';
const comparePath = '/api/v1/comparisons/structured/ocr';
const fixtureDir = path.resolve(__dirname, '../../tests/fixtures/ocr-first-class');
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const fullRange = (session) => ({ first_page: 1, last_page: session.page_count });
const attempt = (status, error_code = null) => ({ status, error_code, warning_codes: [] });
const length = (text) => [...text].length;
const warning = 'OCR_CONTENT_UNVERIFIED';

function reply(res, status, value, headers = {}) {
  res.writeHead(status, {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    ...(value !== undefined && { 'Content-Type': 'application/json' }),
    ...headers,
  });
  res.end(Buffer.isBuffer(value) ? value : JSON.stringify(value));
}

function error(res, status, error_code, headers) {
  reply(res, status, { error_code, detail: error_code }, headers);
}

function keys(object, expected) {
  assert.deepEqual(Object.keys(object).sort(), [...expected].sort(), 'Unexpected request fields');
}

function pendingPage(page) {
  return {
    state: {
      page, preview_ready: false, preview_attempts: 0, recognition_attempts: 0,
      last_preview_attempt: attempt('PENDING'), last_recognition_attempt: attempt('PENDING'),
      recognition_status: null, recognition_revision: null, review_revision: null,
      review_status: 'UNREVIEWED', warning_codes: [], failed_attempt_warning_codes: [],
    },
    preview: null, recognition: null, review: null,
  };
}

function lineSpans(lines) {
  let start = 0;
  return lines.map((line) => {
    const end = start + length(line);
    const span = [start, end];
    start = end + 1;
    return span;
  });
}

function recognition(record, detail, status, source) {
  const { page } = detail.state;
  const lines = status === 'COMPLETE' ? record.fixture.pages[page - 1].lines : [];
  return {
    page, recognition_revision: randomUUID(), status, source,
    requested_language: record.session.selection.language,
    effective_language: source === 'OCR' ? record.session.selection.language : null,
    text: lines.join('\n'),
    lines: lineSpans(lines).map((span, index) => ({
      line_id: `line-${index + 1}`, span, source, words: [],
      box: [17.5, 27.5 + index * 40, 250, 48 + index * 40],
    })),
    warnings: [], tables: [], blank_suggested: false, wall_ms: 10,
  };
}

function scopedSide(record, ref, side) {
  const { session, details, fixture } = record;
  const scan = session.kind === 'SCAN';
  const selection = session.selection ?? fullRange(session);
  const range = ref.range ?? { first_page: selection.first_page, last_page: selection.last_page };
  assert.ok(Number.isInteger(range.first_page) && Number.isInteger(range.last_page)
    && range.first_page >= selection.first_page && range.last_page <= selection.last_page
    && range.first_page <= range.last_page, 'Compare range outside selection');
  const pages = [];
  const nodes = [];
  for (let page = range.first_page; page <= range.last_page; page++) {
    const { state, recognition: baseline, review } = details.get(page) ?? {};
    if (scan) assert.ok(['CHECKED_AGAINST_IMAGE', 'CONFIRMED_BLANK', 'EXCLUDED'].includes(review?.disposition));
    const own_text = scan ? review.text : fixture.pages[page - 1].lines.join('\n');
    const end = length(own_text);
    const original = baseline?.text.split('\n') ?? [];
    const edits = (review?.provenance_runs ?? []).flatMap((run, index) => run.kind === 'USER_EDITED'
      ? [{
        recognition_span: baseline?.lines[index]?.span ?? null, transcript_span: run.span,
        before: original[index] ?? '', after: [...own_text].slice(...run.span).join(''),
      }] : []);
    const warnings = scan ? [...new Set([...state.warning_codes, ...review.warning_codes])].sort() : [];
    pages.push({
      page, review_status: review?.disposition ?? null, recognition_status: state?.recognition_status ?? null,
      recognition_revision: state?.recognition_revision ?? null, review_revision: state?.review_revision ?? null,
      recognition_source: baseline?.source ?? null, provenance_runs: scan ? review.provenance_runs
        : (end ? [{ kind: 'PDF_TEXT', span: [0, end] }] : []),
      critical_spans: [], warning_codes: warnings, failed_attempt_warning_codes: state?.failed_attempt_warning_codes ?? [],
      excluded_line_ids: review?.excluded_line_ids ?? [], edited_line_count: edits.length, edits, tables: [],
    });
    if (end) nodes.push({
      node_id: `${side}-p${page}`, node_type: 'CLAUSE', parent_id: null, own_text, section_context: null,
      number_label: String(page), title: 'Điều khoản minh họa', warnings, body_offset: 0, raw_offsets_exact: true,
      source_segments: [{ page, own_start: 0, own_end: end, clean_start: 0, clean_end: end, raw_start: 0, raw_end: end, raw_exact: true }],
    });
  }
  const warnings = scan ? [...new Set([warning, ...pages.flatMap((page) => page.warning_codes)])].sort() : [];
  return {
    document: {
      side, nodes, source_type: scan ? 'PLAIN_TEXT' : 'PDF_DIGITAL', page_count: session.page_count,
      page_warnings: [], warnings, needs_review: scan,
    },
    scope: {
      kind: session.kind, physical_page_count: session.page_count, revision: session.revision,
      selection, range, pages, warning_codes: warnings, edits_truncated: false,
    },
  };
}

function comparison(oldRecord, newRecord, refs) {
  const old = scopedSide(oldRecord, refs.old, 'old');
  const next = scopedSide(newRecord, refs.new, 'new');
  // Browser fixtures project one comparable page on each side.
  assert.equal(old.document.nodes.length, 1);
  assert.equal(next.document.nodes.length, 1);
  const [before] = old.document.nodes;
  const [after] = next.document.nodes;
  const modified = before.own_text !== after.own_text;
  const warnings = [...new Set([...old.document.warnings, ...next.document.warnings])].sort();
  return {
    old_document: old.document, new_document: next.document,
    alignments: [{
      old_node_id: before.node_id, new_node_id: after.node_id, node_type: 'CLAUSE',
      category: modified ? 'MODIFIED' : 'UNCHANGED', alignment_stage: 'CLAUSE',
      parent_status: 'SAME', parent_changed: false, similarity_score: 0.9, alignment_confidence: 0.9,
      second_best_gap: 0.2, alternative_candidates: [], warnings, needs_review: true,
      word_changes: [], old_entities: [], new_entities: [], entity_deltas: [], semantic_signals: [],
      review_priority: 'MEDIUM', review_reasons: ['OCR_CONTENT_UNVERIFIED'],
    }],
    config: {}, warnings, needs_review: true,
    b3_schema_version: 'b3-v1', entity_rules_version: 'b3-v1', priority_rules_version: 'b3-v1',
    scope_notice: 'Kết quả chỉ phản ánh các trang được đưa vào so sánh.',
    scan_ocr: {
      review_required: true, processing_status: 'COMPLETE', transcript_coverage: 'ALL_INCLUDED_PAGES_REVIEWED',
      old: old.scope, new: next.scope,
    },
  };
}

async function createMock({ fault } = {}) {
  const fixtures = JSON.parse(await fs.readFile(path.join(fixtureDir, 'browser.json'), 'utf8'));
  const records = new Map();
  const events = [];
  const violations = [];
  let capability = 'enabled';

  function revise(record) {
    record.session.revision = randomUUID();
    record.session.pages = [...record.details.values()].map(({ state }) => state);
  }

  async function handle(req, res, origin) {
    const { pathname: url } = new URL(req.url, origin);
    const { method, headers } = req;
    // Capture only control metadata. Never include Bearer values or uploaded data in evidence.
    const event = { method, path: url, at: performance.now() };
    events.push(event);
    res.on('finish', () => { event.status = res.statusCode; });
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const bytes = Buffer.concat(chunks);
    const object = () => {
      assert.match(headers['content-type'] ?? '', /^application\/json(?:;|$)/);
      return JSON.parse(bytes);
    };
    const operation = (body) => {
      assert.match(body.operation_id, uuid);
      event.operation = body.operation_id;
      return body.operation_id;
    };
    if (method === 'GET' || method === 'DELETE' || url.endsWith('/cancel')) assert.equal(bytes.length, 0);
    if (['POST', 'PUT', 'DELETE'].includes(method)) assert.equal(headers.origin, origin, 'Mutation Origin');
    if (url === sessionsPath && method === 'POST') {
      assert.match(headers['content-type'] ?? '', /^multipart\/form-data; boundary=/);
      const form = await new Response(bytes, { headers: { 'Content-Type': headers['content-type'] } }).formData();
      assert.deepEqual([...form.keys()].sort(), ['file', 'kind']);
      const file = form.get('file');
      const kind = form.get('kind');
      const fixture = fixtures[file?.name];
      assert.equal(kind, fixture?.kind);
      assert.equal(file.type, 'application/pdf');
      assert.ok(Buffer.from(await file.arrayBuffer()).equals(await fs.readFile(path.join(fixtureDir, file.name))),
        'Upload must be the exact synthetic PDF');
      const session = {
        session_id: randomUUID(), filename: file.name, kind,
        page_count: fault === 'page-count' ? fixture.pages.length - 1 : fixture.pages.length,
        revision: randomUUID(), active: null, selection: null, pages: [],
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      };
      const token = randomBytes(32).toString('base64url');
      records.set(session.session_id, { session, token, fixture, details: new Map(), ids: new Set(), closed: false });
      event.session = session.session_id;
      event.kind = kind;
      return reply(res, 201, { session, session_token: token });
    }

    if (url === comparePath && method === 'POST') {
      const body = object();
      keys(body, ['operation_id', 'old', 'new']);
      operation(body);
      assert.equal(headers.authorization, undefined);
      const [old, next] = ['old', 'new'].map((side) => {
        const ref = body[side];
        keys(ref, ['session_id', 'revision', ...(ref.range ? ['range'] : [])]);
        const record = records.get(ref.session_id);
        assert.ok(record && !record.closed && !record.session.active);
        assert.equal(record.token === headers[`x-ocr-${side}-token`], true, 'Compare capability');
        assert.equal(ref.revision, record.session.revision, 'Compare must pin the saved revision');
        return record;
      });
      event.kinds = [old.session.kind, next.session.kind];
      event.ranges = [body.old.range, body.new.range];
      return reply(res, 200, comparison(old, next, body));
    }

    assert.ok(url.startsWith(sessionsPath + '/'), 'Unexpected API route');
    const [id, resource, key, action] = url.slice(sessionsPath.length + 1).split('/');
    assert.match(id, /^[A-Za-z0-9_-]{16,64}$/);
    const record = records.get(id);
    if (!record) {
      assert.equal(method, 'GET');
      assert.equal(resource, undefined);
      assert.match(headers.authorization ?? '', /^Bearer [A-Za-z0-9_-]{43}$/);
      return capability === 'disabled' ? error(res, 404, 'OCR_DISABLED')
        : capability === 'generic' ? reply(res, 404, { detail: 'Not Found' })
          : error(res, 404, 'OCR_SESSION_NOT_FOUND');
    }
    if (headers.authorization !== `Bearer ${record.token}`) {
      violations.push('Session request lacked its matching Bearer capability');
      return error(res, 404, 'OCR_SESSION_NOT_FOUND');
    }
    event.session = id;
    const { session, details } = record;
    if (method === 'DELETE' && !resource) {
      record.closed = true;
      record.release?.();
      return reply(res, 204);
    }
    if (record.closed) return error(res, 404, 'OCR_SESSION_NOT_FOUND');
    if (method === 'GET' && !resource) return reply(res, 200, session);

    if (method === 'PUT' && resource === 'selection') {
      const selection = object();
      assert.ok(!session.active);
      assert.ok(session.kind === 'DIGITAL' || !session.pages.some((page) => page.recognition_attempts));
      if (selection !== null) {
        keys(selection, ['first_page', 'last_page', ...(session.kind === 'SCAN' ? ['language', 'policy'] : [])]);
        const { first_page, last_page, language, policy } = selection;
        assert.ok(Number.isInteger(first_page) && Number.isInteger(last_page)
          && first_page >= 1 && first_page <= last_page && last_page <= session.page_count);
        if (session.kind === 'SCAN') {
          assert.ok(['AUTO_MIXED', 'FORCE_OCR'].includes(policy));
          assert.ok(['vie', 'eng', 'vie+eng'].includes(language));
          for (const page of details.keys()) if (page < first_page || page > last_page) details.delete(page);
          for (let page = first_page; page <= last_page; page++) {
            if (!details.has(page)) details.set(page, pendingPage(page));
          }
          record.details = new Map([...details].sort(([a], [b]) => a - b));
        }
      } else {
        assert.equal(session.kind, 'DIGITAL');
      }
      session.selection = event.selection = selection;
      revise(record);
      return reply(res, 200, session);
    }

    if (resource === 'operations' && action === 'cancel' && method === 'POST') {
      assert.match(key, uuid);
      event.operation = key;
      assert.equal(session.active?.operation_id, key, 'Cancel must address the in-flight UUID');
      const detail = details.get(session.active.page);
      assert.equal(session.active.stage, 'PREVIEW');
      detail.state.last_preview_attempt = attempt('CANCELLED', 'OCR_OPERATION_CANCELLED');
      session.active = null;
      revise(record);
      record.release();
      return reply(res, 200, { status: 'CANCEL_REQUESTED' });
    }

    assert.equal(resource, 'pages');
    const page = Number(key);
    const detail = details.get(page);
    assert.ok(detail, 'Page outside selected range');
    const { state } = detail;
    const sourcePage = record.fixture.pages[page - 1];
    event.page = page;
    if (method === 'GET' && !action) return reply(res, 200, detail);
    if (method === 'GET' && action === 'image') {
      if (!detail.preview) return error(res, 409, 'OCR_PREVIEW_NOT_READY');
      return reply(res, 200, await fs.readFile(path.join(fixtureDir, sourcePage.image)), { 'Content-Type': 'image/png' });
    }
    if (method === 'PUT' && action === 'review') {
      const write = object();
      keys(write, ['recognition_revision', 'expected_review_revision', 'disposition', 'text', 'excluded_line_ids']);
      assert.equal(write.recognition_revision, state.recognition_revision);
      assert.equal(write.expected_review_revision, state.review_revision);
      assert.equal(write.disposition, 'CHECKED_AGAINST_IMAGE');
      assert.ok(detail.preview && write.text.trim() && !session.active);
      assert.deepEqual(write.excluded_line_ids, []);
      const lines = write.text.split('\n');
      const original = detail.recognition.text.split('\n');
      const provenance_runs = lineSpans(lines).flatMap((span, i) => {
        if (!lines[i]) return [];
        if (lines[i] !== original[i]) return [{ span, kind: 'USER_EDITED' }];
        return [{ span, kind: detail.recognition.source, recognition_span: detail.recognition.lines[i].span }];
      });
      const review = {
        recognition_revision: write.recognition_revision, review_revision: randomUUID(),
        disposition: write.disposition, text: write.text, excluded_line_ids: [], provenance_runs, critical_spans: [],
        warning_codes: provenance_runs.some(({ kind }) => kind === 'USER_EDITED') ? ['OCR_USER_EDITED'] : [],
        failed_attempt_warning_codes: state.failed_attempt_warning_codes,
      };
      detail.review = review;
      state.review_status = review.disposition;
      state.review_revision = review.review_revision;
      revise(record);
      return reply(res, 200, { review, revision: session.revision });
    }
    assert.ok(method === 'POST' && ['preview', 'recognize'].includes(action), 'Unexpected page action');
    const body = object();
    keys(body, ['operation_id']);
    const idempotencyKey = operation(body);
    assert.equal(session.active, null, 'Page work must be serial');
    assert.ok(!record.ids.has(idempotencyKey), 'Stage UUID reused after admission');
    if (session.filename === 'old-scan.pdf' && page === 2 && action === 'preview' && !record.busy) {
      record.busy = idempotencyKey;
      return error(res, 503, 'SERVER_BUSY', { 'Retry-After': '5' });
    }
    if (page === 2 && action === 'preview' && record.busy) {
      assert.equal(idempotencyKey, record.busy, 'Server busy retry must reuse its UUID');
    }
    record.ids.add(idempotencyKey);
    if (action === 'preview') {
      state.preview_attempts++;
      assert.ok(state.preview_attempts <= 3);
      if (session.filename === 'old-scan.pdf' && page === 3 && state.preview_attempts === 1) {
        event.admitted = true;
        session.active = { operation_id: idempotencyKey, stage: 'PREVIEW', page };
        state.last_preview_attempt = attempt('RUNNING');
        revise(record);
        await new Promise((resolve) => { record.release = resolve; });
        return error(res, 409, 'OCR_OPERATION_CANCELLED');
      }
      detail.preview = { page, width_px: 640, height_px: 400, width_pt: 320, height_pt: 200, displayed_pt_to_px: [2, 0, 0, 2, 0, 0] };
      state.preview_ready = true;
      state.last_preview_attempt = attempt('COMPLETE');
      revise(record);
      return reply(res, 200, detail.preview);
    }
    assert.ok(detail.preview && state.recognition_status !== 'COMPLETE');
    state.recognition_attempts++;
    assert.ok(state.recognition_attempts <= 3);
    const failed = session.filename === 'old-scan.pdf' && page === 4 && state.recognition_attempts === 1;
    const code = 'OCR_UNRECOGNIZED_INK';
    const source = session.selection.policy === 'AUTO_MIXED' && sourcePage.source ? sourcePage.source : 'OCR';
    detail.recognition = recognition(record, detail, failed ? 'FAILED' : 'COMPLETE', failed ? null : source);
    state.recognition_status = detail.recognition.status;
    state.recognition_revision = detail.recognition.recognition_revision;
    state.last_recognition_attempt = attempt(detail.recognition.status, failed ? code : null);
    if (failed) state.failed_attempt_warning_codes = [code];
    revise(record);
    return failed ? error(res, 422, code) : reply(res, 200, detail.recognition);
  }

  return {
    events, violations, handle,
    setCapability(value) { capability = value; },
    dispose() { for (const record of records.values()) record.release?.(); },
  };
}

module.exports = { createMock, reply, fixtureDir, sessionsPath, comparePath };
