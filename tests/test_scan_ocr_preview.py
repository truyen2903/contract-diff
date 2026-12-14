"""Committed previews and private image streaming through the scan API."""

import asyncio
import json
from random import Random
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.core import scan_ocr_jobs
from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError, ScanOCRDisabledError
from app.core.worker import WorkerBusyError, WorkerTimeoutError
from test_scan_ocr_containment import live_scan_api, tmpfs_root
from test_scan_ocr_lifecycle import clock, create, headers, recognize, runtime, status, worker_result
from test_scan_ocr_storage import ORIGIN, UPLOAD, expect, request, upload


def preview(path, token, operation=None, page=1):
    return request("POST", f"{path}/pages/{page}/preview", headers=headers(token),
                   content='{"operation_id":"' + (operation or str(uuid4())) + '"}')


@pytest.fixture
def preview_worker(runtime, monkeypatch):
    from app.core.scan_ocr_jobs import _encode_preview_png

    calls = []
    pngs = {
        1: _encode_preview_png(bytes([247, 123, 60]) * 400, 20, 20, (200, 200, 0), 1),
        2: _encode_preview_png(Random(5).randbytes(192 * 192 * 3), 192, 192, (200, 200, 0), 2),
    }

    def run(descriptor, **kwargs):
        if descriptor.kind == "page_preview":
            assert descriptor.source_identity is not None
            assert kwargs["lease_ref"] is not None and kwargs["candidate_reservation_ref"] is not None
            assert 0 < kwargs["timeout_s"] <= 10
            calls.append(descriptor.page)
            return SimpleNamespace(payload=pngs[descriptor.page])
        return worker_result(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)
    return calls, pngs[1]


def test_preview_wire_and_not_ready(runtime, monkeypatch):
    path, token = create()
    expect(request("GET", f"{path}/pages/1/image", headers=headers(token)), 404, "OCR_PREVIEW_NOT_READY")
    expect(request("GET", f"{path}/pages/1/image", headers=headers(token), content=b"x"),
           413, "PAYLOAD_TOO_LARGE")
    expect(request("POST", f"{path}/pages/1/preview", headers=headers(token), content="{}"),
           422, "OCR_INVALID_REQUEST")
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED")
    expect(request("GET", f"{path}/pages/1/image", headers=headers(token)), 404, "OCR_DISABLED")
    expect(preview(path, token), 404, "OCR_DISABLED")


@pytest.mark.usefixtures("live_scan_api")
def test_reselected_page_can_schedule_fresh_preview():
    from app.main import app
    from test_ocr_api import _build_pdf_ex

    async def exercise():
        pdf = _build_pdf_ex([{}] * 4)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client,
        ):
            created = await client.post(UPLOAD, headers={
                "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
            }, content=upload(pdf))
            assert created.status_code == 201, created.text
            assert created.json()["session"]["page_count"] == 4
            path = UPLOAD + "/" + created.json()["session"]["session_id"]
            auth = headers(created.json()["session_token"])
            page_url = f"{path}/pages/4"
            operation = {"operation_id": str(uuid4())}
            first = await client.post(page_url + "/preview", headers=auth, json=operation)
            assert first.status_code == 200, first.text
            assert (await client.get(page_url + "/image", headers=auth)).status_code == 200
            alias = {"operation_id": str(uuid4())}
            assert (await client.post(page_url + "/preview", headers=auth, json=alias)).content == first.content
            prior = (await client.get(path, headers=auth)).json()["pages"][3]
            assert prior["preview_ready"] and prior["preview_attempts"] == 1
            assert prior["last_preview_attempt"]["status"] == "COMPLETE"

            for last_page in (3, 4):
                selected = await client.put(path + "/selection", headers=auth, json={
                    "first_page": 1, "last_page": last_page, "policy": "FORCE_OCR", "language": "eng",
                })
                assert selected.status_code == 200, selected.text

            session = await client.get(path, headers=auth)
            detail = await client.get(page_url, headers=auth)
            assert session.status_code == detail.status_code == 200
            state = session.json()["pages"][3]
            assert detail.json()["state"] == state and detail.json()["preview"] is None
            assert state["preview_ready"] is False and state["preview_attempts"] == 1
            assert state["last_preview_attempt"] == {"status": "PENDING", "error_code": None, "warning_codes": []}
            expect(await client.get(page_url + "/image", headers=auth), 404, "OCR_PREVIEW_NOT_READY")
            for retired in (operation, alias):
                expect(await client.post(page_url + "/preview", headers=auth, json=retired),
                       409, "OCR_ATTEMPT_SUPERSEDED")
            fresh = await client.post(page_url + "/preview", headers=auth, json={"operation_id": str(uuid4())})
            assert fresh.status_code == 200, fresh.text
            assert (await client.get(page_url, headers=auth)).json()["state"]["preview_attempts"] == 2

    asyncio.run(exercise())


def test_preview_reuse_scope_and_recognition_failure(runtime, preview_worker, monkeypatch):
    calls, png = preview_worker
    path, token = create()
    op = str(uuid4())
    before = status(path, token)
    first = preview(path, token, op)
    assert first.status_code == 200, first.text
    assert first.json() == {"page": 1, "width_px": 20, "height_px": 20, "width_pt": 200.0, "height_pt": 200.0,
                            "displayed_pt_to_px": [.1, 0, 0, .1, 0, 0]}
    committed = status(path, token)
    assert committed["revision"] != before["revision"]
    assert preview(path, token, op).content == first.content
    reused = str(uuid4())
    assert preview(path, token, reused).content == first.content
    assert status(path, token)["revision"] == committed["revision"]
    expect(recognize(path, op, token), 422, "OCR_INVALID_REQUEST")
    expect(recognize(path, reused, token), 422, "OCR_INVALID_REQUEST")
    assert calls == [1]
    assert preview(path, token, page=2).status_code == 200
    selection = '{"first_page":1,"last_page":1,"policy":"FORCE_OCR","language":"vie"}'
    assert request("PUT", path + "/selection", headers=headers(token), content=selection).status_code == 200
    assert preview(path, token, op).content == first.content
    original = scan_ocr_jobs.run_scan_job

    def fail(descriptor, **kwargs):
        if descriptor.kind == "page_recognize_force":
            raise WorkerTimeoutError("private diagnostic")
        return original(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", fail)
    failure = recognize(path, str(uuid4()), token)
    expect(failure, 504, "PROCESSING_TIMEOUT")
    assert "private diagnostic" not in failure.text
    state = request("GET", f"{path}/pages/1", headers=headers(token)).json()
    assert state["preview"] == first.json()
    assert state["state"]["preview_ready"] and state["state"]["preview_attempts"] == 1
    assert state["recognition"]["status"] == "FAILED"
    image_url = f"{path}/pages/1/image"
    expect(request("GET", image_url, headers=headers("x" * 43)), 404, "OCR_SESSION_NOT_FOUND")
    image = request("GET", image_url, headers=headers(token))
    assert image.content == png
    assert image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "no-store"
    assert image.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("transition", ["delete", "expire", "shutdown", "scope", "disconnect"])
def test_stream_keeps_pin_until_delivery_settles(runtime, preview_worker, clock, transition):
    from app.main import app

    path, token = create()
    op = str(uuid4())
    assert preview(path, token, op, page=2).status_code == 200
    image_url = f"{path}/pages/2/image"
    charged = runtime.storage.snapshot()

    async def race():
        blocked = asyncio.Event()
        release = asyncio.Event()
        disconnect = asyncio.Event()
        chunks = []

        async def transport(scope, receive, send):
            request_read = False

            async def blocked_send(message):
                if message["type"] == "http.response.body" and message.get("more_body"):
                    blocked.set()
                    await release.wait()
                    chunks.append(message["body"])
                await send(message)

            async def stream_receive():
                nonlocal request_read
                if not request_read:
                    request_read = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await disconnect.wait()
                return {"type": "http.disconnect"}

            await app(scope, stream_receive if transition == "disconnect" else receive, blocked_send)
            if transition == "disconnect":
                # The socket is gone. Terminate HTTPX's in-process capture separately.
                assert disconnect.is_set() and not chunks
                await send({"type": "http.response.body", "body": b"", "more_body": False})

        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app=transport), base_url=ORIGIN) as streaming,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as control,
        ):
            pending = asyncio.create_task(streaming.get(image_url, headers=headers(token)))
            try:
                await asyncio.wait_for(blocked.wait(), 5)
                if transition == "delete":
                    result = await control.delete(path, headers=headers(token))
                    assert result.status_code == 204
                    assert (await control.delete(path, headers=headers(token))).status_code == 204
                    expect(await control.get(image_url, headers=headers(token)), 404, "OCR_SESSION_NOT_FOUND")
                elif transition == "expire":
                    clock.now += 301
                    expect(await control.get(image_url, headers=headers(token)), 410, "OCR_SESSION_EXPIRED")
                    expect(await control.get(image_url, headers=headers("x" * 43)), 404, "OCR_SESSION_NOT_FOUND")
                elif transition == "shutdown":
                    runtime.registry.sweep(shutdown=True)
                    expect(await control.get(image_url, headers=headers(token)), 404, "OCR_SESSION_NOT_FOUND")
                elif transition == "scope":
                    selection = {"first_page": 1, "last_page": 1, "policy": "FORCE_OCR", "language": "eng"}
                    assert (await control.put(path + "/selection", headers=headers(token), json=selection)).status_code == 200
                    expect(await control.get(image_url, headers=headers(token)), 422, "OCR_INVALID_PAGE_RANGE")
                else:
                    disconnect.set()
                if transition != "disconnect":
                    assert runtime.storage.snapshot() == charged
            finally:
                if transition != "disconnect":
                    release.set()
                response = await asyncio.wait_for(pending, 5)
                assert response.status_code == 200
                if transition == "disconnect":
                    assert response.content == b""
                else:
                    assert len(chunks) >= 2 and response.content == b"".join(chunks)
                    assert max(map(len, chunks)) <= 64 * 1024
        if transition == "disconnect":
            assert not chunks
            expect(await _delete_and_get(), 404, "OCR_SESSION_NOT_FOUND")

    async def _delete_and_get():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            assert (await client.delete(path, headers=headers(token))).status_code == 204
            return await client.get(image_url, headers=headers(token))

    asyncio.run(race())
    final = runtime.storage.snapshot()
    if transition == "scope":
        assert final.sessions == 1 and final.reserved_bytes < charged.reserved_bytes
        selection = '{"first_page":1,"last_page":2,"policy":"FORCE_OCR","language":"eng"}'
        assert request("PUT", path + "/selection", headers=headers(token), content=selection).status_code == 200
        expect(preview(path, token, op, page=2), 409, "OCR_ATTEMPT_SUPERSEDED")
        expect(request("GET", image_url, headers=headers(token)), 404, "OCR_PREVIEW_NOT_READY")
        state = status(path, token)["pages"][1]
        assert not state["preview_ready"] and state["preview_attempts"] == 1
        assert state["last_preview_attempt"]["status"] == "PENDING"
        assert preview(path, token, page=2).status_code == 200
        assert status(path, token)["pages"][1]["preview_attempts"] == 2
    else:
        assert final.sessions == final.reserved_bytes == final.reserved_inodes == 0


@pytest.mark.parametrize(("refusal", "http_status", "code"), [
    (WorkerBusyError, 503, "SERVER_BUSY"),
    (ScanOCRDisabledError, 404, "OCR_DISABLED"),
    (ScanOCRContainmentUnavailableError, 503, "OCR_CONTAINMENT_UNAVAILABLE"),
])
def test_preview_worker_refusal_cancel_and_invalid_frame(
    runtime, preview_worker, monkeypatch, refusal, http_status, code,
):
    from test_scan_ocr_lifecycle import cancel

    path, token = create()
    before = status(path, token)
    stopped = str(uuid4())
    assert cancel(path, stopped, token).json() == {"status": "CANCEL_REQUESTED"}
    expect(preview(path, token, stopped), 409, "OCR_OPERATION_CANCELLED")
    op = str(uuid4())

    custody_checks = []
    verify = scan_ocr_jobs.verify_scan_job_custody

    def verify_custody(storage, manager):
        custody_checks.append(manager)
        return verify(storage, manager)

    def refuse(*args, **kwargs):
        raise refusal()

    monkeypatch.setattr(scan_ocr_jobs, "verify_scan_job_custody", verify_custody)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", refuse)
    expect(preview(path, token, op), http_status, code)
    assert custody_checks == [runtime.manager]
    assert status(path, token) == before
    storage = runtime.storage.snapshot()
    malformed = scan_ocr_jobs._encode_preview_png(bytes(20 * 20 * 3), 20, 20, (100, 200, 0), 1)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", lambda *a, **kw: SimpleNamespace(payload=malformed))
    error = preview(path, token, op)
    expect(error, 500, "OCR_RENDER_FAILED")
    assert preview(path, token, op).content == error.content
    assert runtime.storage.snapshot() == storage
    page = request("GET", f"{path}/pages/1", headers=headers(token)).json()
    assert page["recognition"] is page["preview"] is None
    assert page["state"]["preview_attempts"] == 1
    assert page["state"]["last_preview_attempt"]["status"] == "FAILED"
    for first_page in (2, 1):
        selection = {"first_page": first_page, "last_page": 2, "policy": "FORCE_OCR", "language": "eng"}
        assert request("PUT", path + "/selection", headers=headers(token),
                       content=json.dumps(selection)).status_code == 200
    reselected = status(path, token)["pages"][0]
    assert not reselected["preview_ready"] and reselected["preview_attempts"] == 1
    assert reselected["last_preview_attempt"] == {"status": "PENDING", "error_code": None, "warning_codes": []}
    expect(preview(path, token, op), 409, "OCR_ATTEMPT_SUPERSEDED")


def test_testclient_preview_headers_and_bodyless_contract(runtime, preview_worker):
    from starlette.testclient import TestClient
    from app.main import app

    path, token = create()
    client = TestClient(app, base_url=ORIGIN)
    url = f"{path}/pages/1"
    reply = client.post(url + "/preview", headers=headers(token), json={"operation_id": str(uuid4())})
    assert reply.status_code == 200
    expect(client.request("GET", url + "/image", headers=headers(token), content=b"x"), 413, "PAYLOAD_TOO_LARGE")
    image = client.get(url + "/image", headers=headers(token))
    assert image.content == preview_worker[1]
    assert image.headers["content-length"] == str(len(image.content))
    assert image.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_preview_revocation_wins_over_late_worker_success(runtime, preview_worker, monkeypatch, action):
    from threading import Event
    from app.main import app

    path, token = create()
    op = str(uuid4())
    entered, finish = Event(), Event()
    original = scan_ocr_jobs.run_scan_job
    before = runtime.storage.snapshot()

    def held(descriptor, **kwargs):
        if descriptor.kind == "page_preview":
            entered.set()
            assert finish.wait(5)
            assert kwargs["cancel_token"].is_cancelled()
        return original(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", held)

    async def race():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            auth = headers(token)
            pending = asyncio.create_task(client.post(
                f"{path}/pages/1/preview", headers=auth, json={"operation_id": op},
            ))
            try:
                async with asyncio.timeout(5):
                    while not entered.is_set():
                        await asyncio.sleep(.01)
                current = (await client.get(path, headers=auth)).json()
                assert current["active"] == {"operation_id": op, "page": 1, "stage": "PREVIEW"}
                assert current["pages"][0]["last_preview_attempt"]["status"] == "RUNNING"
                expect(await client.post(f"{path}/pages/1/preview", headers=auth, json={"operation_id": op}),
                       409, "OCR_PAGE_BUSY")
                expect(await client.get(f"{path}/pages/1/image", headers=auth), 404, "OCR_PREVIEW_NOT_READY")
                if action == "delete":
                    assert (await client.delete(path, headers=auth)).status_code == 204
                else:
                    response = await client.post(f"{path}/operations/{op}/cancel", headers=auth)
                    assert response.json() == {"status": "CANCEL_REQUESTED"}
            finally:
                finish.set()
                expect(await asyncio.wait_for(pending, 5), 409, "OCR_OPERATION_CANCELLED")
            if action == "delete":
                expect(await client.get(f"{path}/pages/1/image", headers=auth), 404, "OCR_SESSION_NOT_FOUND")
                assert runtime.storage.snapshot().sessions == 0
            else:
                detail = (await client.get(f"{path}/pages/1", headers=auth)).json()
                assert detail["preview"] is detail["recognition"] is None
                assert detail["state"]["preview_attempts"] == 1
                assert detail["state"]["last_preview_attempt"]["status"] == "CANCELLED"
                expect(await client.post(f"{path}/pages/1/preview", headers=auth, json={"operation_id": op}),
                       409, "OCR_OPERATION_CANCELLED")
                assert runtime.storage.snapshot() == before
                for first_page in (2, 1):
                    selected = await client.put(path + "/selection", headers=auth, json={
                        "first_page": first_page, "last_page": 2, "policy": "FORCE_OCR", "language": "eng",
                    })
                    assert selected.status_code == 200, selected.text
                detail = (await client.get(f"{path}/pages/1", headers=auth)).json()
                assert detail["state"]["preview_attempts"] == 1
                assert detail["state"]["last_preview_attempt"] == {
                    "status": "PENDING", "error_code": None, "warning_codes": [],
                }
                expect(await client.post(f"{path}/pages/1/preview", headers=auth, json={"operation_id": op}),
                       409, "OCR_ATTEMPT_SUPERSEDED")

    asyncio.run(race())
