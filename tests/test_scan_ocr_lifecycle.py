"""P2c lifecycle through the ASGI boundary with synthetic contained job results."""

import asyncio
import importlib
import re
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.core import scan_ocr_jobs, scan_ocr_worker
from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError
from app.core.worker import WorkerBusyError, WorkerTimeoutError
from app.services.scan_ocr_storage import ScanStorage, StorageUsage

from test_scan_ocr_storage import (
    ORIGIN, UPLOAD, _CLEAN_CUSTODY, _EXTENDED_NAME, expect, extended_upload, request, upload,
)


@pytest.fixture
def clock():
    return SimpleNamespace(now=1000.0)


@pytest.fixture
def runtime(tmp_path, monkeypatch, clock):
    import os

    main = importlib.import_module("app.main")
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    ledger = ScanStorage(root, os.open(root, os.O_RDONLY | os.O_DIRECTORY))
    manager = SimpleNamespace(is_open=True, host_diagnostics=_CLEAN_CUSTODY)
    monkeypatch.setattr(scan_ocr_worker, "get_default_manager", lambda: manager)
    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")
    monkeypatch.setenv("OCR_FIRST_CLASS_TMP_ROOT", str(root))
    monkeypatch.setenv("OCR_FIRST_CLASS_ORIGIN", ORIGIN)
    intake = main._open_scan_intake(ORIGIN, str(root), ledger)
    assert intake is not None
    monkeypatch.setattr(intake.registry, "_clock", lambda: clock.now)
    monkeypatch.setattr(main.app.state, "scan_intake", intake, raising=False)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", worker_result)
    yield intake
    ledger.close()


def worker_result(descriptor, **kwargs):
    if descriptor.kind == "intake_count":
        return SimpleNamespace(payload={"page_count": 2})
    assert descriptor.kind == "page_recognize_force"
    assert descriptor.source_identity is not None
    return SimpleNamespace(duration_s=0.1, payload={
        "page": descriptor.page, "source": "OCR", "width": 200, "height": 200,
        "rotation": 0, "text": "Khoản 1",
        "lines": [{"text": "Khoản 1", "bbox": [1, 2, 60, 20], "words": []}],
        "warnings": ["OCR_UNVERIFIED bbox=[1,25,60,40] ink_without_recognized_text"],
    })


def create(kind="SCAN"):
    response = request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=upload(kind=kind.encode()))
    assert response.status_code == 201, response.text
    body = response.json()
    return UPLOAD + "/" + body["session"]["session_id"], body["session_token"]


def headers(token):
    return {"Origin": ORIGIN, "Authorization": "Bearer " + token, "Content-Type": "application/json"}


def cancel(path, operation, token):
    return request("POST", f"{path}/operations/{operation}/cancel", headers=headers(token))


def recognize(path, operation, token, page=1):
    return request("POST", f"{path}/pages/{page}/recognize", headers=headers(token),
                   content='{"operation_id":"' + operation + '"}')


def status(path, token):
    response = request("GET", path, headers=headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def test_independent_capabilities_and_delete(runtime):
    old, old_token = create()
    new, new_token = create("DIGITAL")
    assert old != new and old_token != new_token
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", old_token)
    for path, wrong in ((old, new_token), (new, old_token)):
        expect(request("GET", path, headers=headers(wrong)), 404, "OCR_SESSION_NOT_FOUND")
        expect(request("DELETE", path, headers=headers(wrong)), 404, "OCR_SESSION_NOT_FOUND")
    for _ in range(2):
        assert request("DELETE", old, headers=headers(old_token)).status_code == 204
    expect(request("GET", old, headers=headers(old_token)), 404, "OCR_SESSION_NOT_FOUND")
    assert status(new, new_token)["pages"] == []
    assert runtime.storage.snapshot().sessions == 1


def test_cancel_before_admit_and_lost_response_replay(runtime):
    path, token = create()
    before = status(path, token)
    stopped = str(uuid4())
    assert cancel(path, stopped, token).json() == {"status": "CANCEL_REQUESTED"}
    expect(recognize(path, stopped, token), 409, "OCR_OPERATION_CANCELLED")
    assert status(path, token)["revision"] == before["revision"]
    assert status(path, token)["pages"][0]["recognition_attempts"] == 0
    operation = str(uuid4())
    first = recognize(path, operation, token)
    assert first.status_code == 200, first.text
    published = status(path, token)
    assert cancel(path, operation, token).json() == {"status": "TERMINAL"}
    replay = recognize(path, operation, token)
    assert (replay.status_code, replay.content) == (200, first.content)
    assert status(path, token)["revision"] == published["revision"]
    expect(recognize(path, operation, token, page=2), 422, "OCR_INVALID_REQUEST")


def test_cancel_ring_never_evicts_and_rate_recovers(runtime, clock):
    path, token = create()
    first = str(uuid4())
    for operation in [first] + [str(uuid4()) for _ in range(15)]:
        assert cancel(path, operation, token).status_code == 200
    expect(cancel(path, str(uuid4()), token), 429, "OCR_OPERATION_QUOTA")
    expect(recognize(path, first, token), 409, "OCR_OPERATION_CANCELLED")
    for _ in range(2):
        assert request("GET", path, headers=headers(token)).status_code == 200
    expect(request("GET", path, headers=headers(token)), 429, "OCR_OPERATION_QUOTA")
    clock.now += 60
    assert recognize(path, first, token).status_code == 200
    assert cancel(path, str(uuid4()), token).status_code == 200


def test_busy_and_failed_retry_preserve_partial(runtime, monkeypatch):
    path, token = create()
    partial_id, busy_id, failure_id = (str(uuid4()) for _ in range(3))
    first = recognize(path, partial_id, token)
    assert first.status_code == 200 and first.json()["status"] == "PARTIAL"
    original = status(path, token)

    def fail_with(error):
        def fail(*args, **kwargs):
            raise error("PRIVATE-worker-output")
        monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", fail)

    fail_with(WorkerBusyError)
    expect(recognize(path, busy_id, token), 503, "SERVER_BUSY")
    assert status(path, token)["revision"] == original["revision"]
    fail_with(WorkerTimeoutError)
    failure = recognize(path, failure_id, token)
    expect(failure, 504, "PROCESSING_TIMEOUT")
    assert recognize(path, failure_id, token).content == failure.content
    expect(recognize(path, partial_id, token), 409, "OCR_ATTEMPT_SUPERSEDED")
    page = status(path, token)["pages"][0]
    assert page["recognition_revision"] == first.json()["recognition_revision"]
    assert page["recognition_status"] == "PARTIAL"
    assert page["recognition_attempts"] == 2
    assert page["last_recognition_attempt"]["status"] == "FAILED"


def test_testclient_capability_contract(runtime):
    from starlette.testclient import TestClient
    from app.main import app

    client = TestClient(app, base_url=ORIGIN)
    response = client.post(UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=upload())
    assert response.status_code == 201
    created = response.json()
    path = UPLOAD + "/" + created["session"]["session_id"]
    assert client.get(path, headers=headers(created["session_token"])).status_code == 200
    expect(client.get(path), 404, "OCR_SESSION_NOT_FOUND")


def test_selection_is_closed_idempotent_and_locks_on_recognition(runtime):
    path, token = create()
    selection = {"first_page": 2, "last_page": 2, "policy": "FORCE_OCR", "language": "eng"}

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            for invalid in (dict(selection, first_page=True), dict(selection, first_page=2.0),
                            dict(selection, unexpected=1)):
                expect(await client.put(path + "/selection", headers=headers(token), json=invalid),
                       422, "OCR_INVALID_REQUEST")
            chosen = await client.put(path + "/selection", headers=headers(token), json=selection)
            repeated = await client.put(path + "/selection", headers=headers(token), json=selection)
            assert chosen.status_code == repeated.status_code == 200
            assert chosen.json()["revision"] == repeated.json()["revision"]
            assert [page["page"] for page in chosen.json()["pages"]] == [2]
            op = str(uuid4())
            recognition = await client.post(path + "/pages/2/recognize", headers=headers(token),
                                            json={"operation_id": op})
            assert recognition.status_code == 200
            expect(await client.put(path + "/selection", headers=headers(token),
                                    json=dict(selection, first_page=1)), 409, "OCR_SELECTION_LOCKED")

    asyncio.run(run())


def app():
    from app.main import app as application

    return application


async def wait_entered(event):
    async with asyncio.timeout(5):
        while not event.is_set():
            await asyncio.sleep(.01)


def test_cancel_during_pre_dispatch_reservation(runtime, monkeypatch):
    from app.services.scan_ocr_storage import StorageSession

    path, token = create()
    original_stage = StorageSession.stage
    entered, resume = Event(), Event()

    def slow_stage(storage, limit):
        if limit == 1024 * 1024:
            entered.set()
            assert resume.wait(5)
        return original_stage(storage, limit)

    monkeypatch.setattr(StorageSession, "stage", slow_stage)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            ident = str(uuid4())
            work = asyncio.create_task(client.post(path + "/pages/1/recognize", headers=headers(token),
                                                   json={"operation_id": ident}))
            try:
                await wait_entered(entered)
                intent = await client.post(path + f"/operations/{ident}/cancel", headers=headers(token))
                assert intent.json() == {"status": "CANCEL_REQUESTED"}
            finally:
                resume.set()
            expect(await work, 409, "OCR_OPERATION_CANCELLED")

    before = status(path, token)
    asyncio.run(run())
    after = status(path, token)
    assert after["revision"] == before["revision"]
    assert after["pages"][0]["recognition_attempts"] == 0
    assert runtime.storage.snapshot().reserved_inodes == 2


def test_active_cancel_bypasses_rate_and_full_controls_retaining_partial(runtime, monkeypatch):
    path, token = create()
    first = recognize(path, str(uuid4()), token).json()
    op = str(uuid4())
    entered, cancelled = Event(), Event()

    def wait_for_cancel(descriptor, *, cancel_token, **kwargs):
        entered.set()
        for _ in range(500):
            if cancel_token.is_cancelled():
                cancelled.set()
                return worker_result(descriptor, **kwargs)
            Event().wait(.01)
        pytest.fail("active cancellation did not reach the worker")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", wait_for_cancel)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            auth = headers(token)
            pending = asyncio.create_task(client.post(
                path + "/pages/1/recognize", headers=auth, json={"operation_id": op},
            ))
            await wait_entered(entered)
            active = (await client.get(path, headers=auth)).json()
            assert active["active"]["operation_id"] == op
            assert active["pages"][0]["last_recognition_attempt"]["status"] == "RUNNING"
            for _ in range(17):
                assert (await client.get(path, headers=auth)).status_code == 200
            expect(await client.get(path, headers=auth), 429, "OCR_OPERATION_QUOTA")
            blockers = asyncio.Queue()
            release = asyncio.Event()

            async def blocked_body():
                blockers.put_nowait(True)
                await release.wait()
                yield b"{}"

            held = [asyncio.create_task(client.put(path + "/selection", headers=auth, content=blocked_body()))
                    for _ in range(7)]
            try:
                async with asyncio.timeout(5):
                    for _ in held:
                        await blockers.get()
                expect(await client.get(path, headers=auth), 429, "OCR_OPERATION_QUOTA")
                assert (await client.post(path + f"/operations/{op}/cancel", headers=auth)).json() == {
                    "status": "CANCEL_REQUESTED",
                }
                expect(await pending, 409, "OCR_OPERATION_CANCELLED")
            finally:
                release.set()
                await asyncio.gather(*held)
            assert cancelled.is_set()

    asyncio.run(run())
    runtime.registry._clock = lambda: 1010.0
    after = request("GET", path + "/pages/1", headers=headers(token)).json()
    assert after["state"]["recognition_attempts"] == 2
    assert after["state"]["last_recognition_attempt"]["status"] == "CANCELLED"
    assert after["recognition"] == first
    expect(recognize(path, op, token), 409, "OCR_OPERATION_CANCELLED")


def test_close_wins_publication_and_releases_files_and_slot(runtime, monkeypatch):
    path, token = create()
    entered, resume = Event(), Event()

    def staged_result(descriptor, **kwargs):
        if descriptor.kind == "page_recognize_force":
            entered.set()
            assert resume.wait(5)
        return worker_result(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", staged_result)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            active = asyncio.create_task(client.post(
                path + "/pages/1/recognize", headers=headers(token), json={"operation_id": str(uuid4())},
            ))
            await wait_entered(entered)
            try:
                assert (await client.delete(path, headers=headers(token))).status_code == 204
                assert (await client.delete(path, headers=headers(token))).status_code == 204
                expect(await client.get(path, headers=headers(token)), 404, "OCR_SESSION_NOT_FOUND")
                assert runtime.storage.snapshot().sessions == 1
            finally:
                resume.set()
            expect(await active, 409, "OCR_OPERATION_CANCELLED")

    asyncio.run(run())
    assert runtime.storage.snapshot().sessions == 0
    assert list(runtime.storage.root.iterdir()) == []
    next_path, next_token = create()
    assert recognize(next_path, str(uuid4()), next_token).status_code == 200


@pytest.mark.parametrize(("job_kind", "times_out"), [
    ("intake_count", False), ("page_recognize_force", False), ("intake_count", True),
])
def test_lifespan_waits_for_request_custody(runtime, monkeypatch, job_kind, times_out):
    main = importlib.import_module("app.main")
    entered, worker_closed, resume = Event(), Event(), Event()
    storage = runtime.storage
    pinned = []

    def run_job(descriptor, *, lease_ref, cancel_token, **kwargs):
        if descriptor.kind == job_kind:
            pinned.append(lease_ref.path)
            entered.set()
            assert resume.wait(5)
            assert cancel_token.is_cancelled()
            assert lease_ref.path.exists()
        return worker_result(descriptor, **kwargs)

    def shutdown(grant):
        assert grant.revoked
        runtime.manager.is_open = False
        worker_closed.set()
        return True

    monkeypatch.setattr(main, "_prepare_scan_storage", lambda root: storage)
    monkeypatch.setattr(main, "_lifespan_sync_start", lambda grant: None)
    monkeypatch.setattr(main, "_lifespan_sync_shutdown", shutdown)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run_job)
    if times_out:
        monkeypatch.setattr(main, "_SCAN_STORAGE_DRAIN_SECONDS", 0.01)

    async def run():
        started, leave = asyncio.Event(), asyncio.Event()

        async def lifespan():
            async with main._lifespan(main.app):
                started.set()
                await leave.wait()

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            lifetime = asyncio.create_task(lifespan())
            await asyncio.wait_for(started.wait(), 5)
            upload_headers = {"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test"}
            if job_kind == "intake_count":
                active = asyncio.create_task(client.post(UPLOAD, headers=upload_headers, content=upload()))
            else:
                created = await client.post(UPLOAD, headers=upload_headers, content=extended_upload(_EXTENDED_NAME))
                assert created.status_code == 201, created.text
                body = created.json()
                assert body["session"]["filename"] == "Hợp đồng.pdf"
                path = f"{UPLOAD}/{body['session']['session_id']}/pages/1/recognize"
                active = asyncio.create_task(client.post(path, headers={
                    **headers(body["session_token"]), "Content-Type": "application/json; charset=UTF-8",
                }, json={"operation_id": str(uuid4())}))
            try:
                await wait_entered(entered)
                leave.set()
                await wait_entered(worker_closed)
                if times_out:
                    with pytest.raises(ScanOCRContainmentUnavailableError, match="shutdown could not be verified"):
                        await lifetime
                else:
                    assert not lifetime.done()
                assert main.app.state.scan_intake is None
                assert pinned[0].exists()
                assert storage.snapshot().sessions == 1
                assert storage._root_fd >= 0
            finally:
                resume.set()
            expect(await active, 409, "OCR_OPERATION_CANCELLED")
            if not times_out:
                await lifetime

    asyncio.run(run())
    assert storage.snapshot() == StorageUsage(0, 0, 0)
    assert list(storage.root.iterdir()) == []
    assert storage._root_fd == -1


def test_recognition_unverified_custody_preserves_ledger(runtime, monkeypatch):
    path, token = create()
    before = runtime.storage.snapshot()

    def run_job(descriptor, **kwargs):
        runtime.manager.host_diagnostics = {**_CLEAN_CUSTODY, "quarantined_bytes": 1}
        return worker_result(descriptor, **kwargs)

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run_job)
    expect(recognize(path, str(uuid4()), token), 503, "OCR_CONTAINMENT_UNAVAILABLE")
    after = runtime.storage.snapshot()
    assert after.reserved_bytes > before.reserved_bytes
    assert after.reserved_inodes > before.reserved_inodes
    assert after.sessions == 1
    assert not runtime.storage.available


def test_idle_absolute_expiry_and_restart_revoke_credentials(runtime, clock):
    path, token = create()
    observer = status(path, token)
    clock.now += 299
    assert status(path, token)["expires_at"] == observer["expires_at"]
    clock.now += 1
    expect(request("GET", path, headers=headers(token)), 410, "OCR_SESSION_EXPIRED")
    expect(request("GET", path, headers=headers("a" * 43)), 404, "OCR_SESSION_NOT_FOUND")
    assert runtime.storage.snapshot().sessions == 0
    clock.now += 300
    expect(request("DELETE", path, headers=headers(token)), 404, "OCR_SESSION_NOT_FOUND")

    # P4 will supply the transition that records the first positive confirmation.
    confirmed, confirmed_token = create()
    entry = runtime.registry._sessions[confirmed.rsplit("/", 1)[1]]
    entry.confirmed = True
    clock.now += 899
    assert status(confirmed, confirmed_token)["kind"] == "SCAN"
    entry.activity = clock.now
    clock.now += 899
    entry.activity = clock.now
    clock.now += 2
    expect(request("GET", confirmed, headers=headers(confirmed_token)), 410, "OCR_SESSION_EXPIRED")

    live, live_token = create()
    runtime.registry.sweep(shutdown=True)
    assert runtime.storage.snapshot().sessions == 0
    runtime.registry = type(runtime.registry)(runtime.storage, runtime.manager, clock=lambda: clock.now)
    expect(request("GET", live, headers=headers(live_token)), 404, "OCR_SESSION_NOT_FOUND")


def test_delete_unverifiable_cleanup_quarantines_and_returns_no_success(runtime, caplog):
    path, token = create()
    directory, = runtime.storage.root.iterdir()
    (directory / "PRIVATE-unowned-residue").write_bytes(b"PRIVATE-contents")
    expect(request("DELETE", path, headers=headers(token)), 503, "OCR_CONTAINMENT_UNAVAILABLE")
    assert not runtime.storage.available
    assert runtime.storage.snapshot().sessions == 1
    expect(request("DELETE", path, headers=headers(token)), 503, "OCR_CONTAINMENT_UNAVAILABLE")
    assert "PRIVATE-" not in caplog.text


def test_recognition_disconnect_cancels_and_releases_the_attempt(runtime, monkeypatch):
    import json
    from urllib.parse import urlsplit

    session, token = create()
    op = str(uuid4())
    path = session + "/pages/1/recognize"
    entered = Event()
    released = Event()

    def observe_cancel(descriptor, *, cancel_token, **kwargs):
        entered.set()
        for _ in range(500):
            if cancel_token.is_cancelled():
                released.set()
                return worker_result(descriptor, **kwargs)
            Event().wait(.01)
        raise AssertionError("disconnect did not cancel the worker")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", observe_cancel)

    async def run():
        authority = urlsplit(ORIGIN)
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": "POST", "root_path": "", "path": path, "query_string": b"",
            "scheme": authority.scheme, "server": (authority.hostname, authority.port),
            "headers": [(key.lower().encode(), value.encode()) for key, value in
                        dict(headers(token), Host=authority.netloc).items()],
        }
        sent = []
        first = True

        async def receive():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": json.dumps({"operation_id": op}).encode()}
            await wait_entered(entered)
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await app()(scope, receive, send)
        assert sent[0]["status"] == 409

    asyncio.run(run())
    assert released.is_set()
    state = status(session, token)
    assert state["active"] is None
    assert state["pages"][0]["recognition_attempts"] == 1
    assert state["pages"][0]["recognition_status"] == "CANCELLED"
    assert runtime.storage.snapshot().reserved_inodes == 2
    expect(recognize(session, op, token), 409, "OCR_OPERATION_CANCELLED")


def test_empty_native_result_remains_failed_and_never_suggests_blank(runtime, monkeypatch):
    path, token = create()

    def blank_payload(descriptor, **kwargs):
        outcome = worker_result(descriptor, **kwargs)
        outcome.payload.update(text="", lines=[])
        return outcome

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", blank_payload)
    op = str(uuid4())
    for _ in range(2):
        expect(recognize(path, op, token), 422, "OCR_UNRECOGNIZED_INK")
    page = request("GET", path + "/pages/1", headers=headers(token)).json()
    assert page["state"]["recognition_attempts"] == 1
    result = page["recognition"]
    assert result["status"] == "FAILED"
    assert result["text"] == "" and not result["blank_suggested"]
    assert any(warning.get("box") == [1, 25, 60, 40] for warning in result["warnings"])


def test_three_attempt_limit_and_session_tombstone_limit(runtime, clock):
    path, token = create()
    for _ in range(3):
        assert recognize(path, str(uuid4()), token).status_code == 200
    expect(recognize(path, str(uuid4()), token), 422, "OCR_ATTEMPT_LIMIT")

    from app.core.scan_ocr_worker import ScanCancelToken

    first = None
    last = None
    for _ in range(65):
        stored = runtime.storage.session()
        source = stored.stage(32)
        source.write(b"%PDF-1.7")
        source.promote()
        created = runtime.registry.publish_upload(stored, source, "DIGITAL", "example.pdf", 1, ScanCancelToken())
        last = (UPLOAD + "/" + created.session.session_id, created.session_token)
        if first is None:
            first = last
        runtime.registry.delete(created.session.session_id, created.session_token.encode())
    expect(request("DELETE", first[0], headers=headers(first[1])), 404, "OCR_SESSION_NOT_FOUND")
    assert request("DELETE", last[0], headers=headers(last[1])).status_code == 204
    assert runtime.storage.snapshot().sessions == 1


async def _post_recognition(client, path, token, operation, page=1):
    return await client.post(f"{path}/pages/{page}/recognize", headers=headers(token),
                             json={"operation_id": operation})


@pytest.mark.parametrize("refused", [False, True], ids=["committed", "refused"])
def test_review_observations_during_recognition_cleanup(runtime, monkeypatch, refused):
    from app.services.scan_ocr_storage import Artifact

    path, token = create()
    prior, operation = str(uuid4()), str(uuid4())
    original = recognize(path, prior, token)
    assert original.status_code == 200
    if refused:
        def busy(*args, **kwargs):
            raise WorkerBusyError()
        monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", busy)

    original_close = Artifact.close
    loop = None
    entered = asyncio.Event()
    resume = Event()

    def pause_close(artifact):
        if not resume.is_set():
            loop.call_soon_threadsafe(entered.set)
            assert resume.wait(10)
        return original_close(artifact)

    monkeypatch.setattr(Artifact, "close", pause_close)

    async def run():
        nonlocal loop
        loop = asyncio.get_running_loop()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            work = asyncio.create_task(_post_recognition(client, path, token, operation))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                pages = [await client.get(f"{path}/pages/{page}", headers=headers(token)) for page in (1, 2)]
                replay = await _post_recognition(client, path, token, prior if refused else operation)
            finally:
                resume.set()
                completed = await work
            assert [page.status_code for page in pages] == [200, 200], [page.text for page in pages]
            assert pages[1].json()["recognition"] is None
            if refused:
                expect(completed, 503, "SERVER_BUSY")
            else:
                assert completed.status_code == 200
            expected = original if refused else completed
            assert (replay.status_code, replay.content) == (200, expected.content)
            assert pages[0].json()["recognition"] == expected.json()

    asyncio.run(run())


@pytest.mark.parametrize("page", [1, 2], ids=["replacement", "other-page"])
def test_review_recognition_during_page_read_lease(runtime, monkeypatch, page):
    from contextlib import contextmanager

    path, token = create()
    previous = recognize(path, str(uuid4()), token)
    assert previous.status_code == 200
    original_open = scan_ocr_jobs._open_immutable_source
    loop = None
    entered = asyncio.Event()
    resume = Event()

    @contextmanager
    def pause_read(*args, **kwargs):
        with original_open(*args, **kwargs) as stream:
            loop.call_soon_threadsafe(entered.set)
            assert resume.wait(10)
            yield stream

    monkeypatch.setattr(scan_ocr_jobs, "_open_immutable_source", pause_read)

    async def run():
        nonlocal loop
        loop = asyncio.get_running_loop()
        before = runtime.storage.snapshot()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            read = asyncio.create_task(client.get(path + "/pages/1", headers=headers(token)))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                result = await _post_recognition(client, path, token, str(uuid4()), page)
                during = runtime.storage.snapshot()
            finally:
                resume.set()
                old = await read
            assert result.status_code == 200, result.text
            assert old.status_code == 200
            assert old.json()["recognition"] == previous.json()
            assert during.reserved_inodes == before.reserved_inodes + 1
            assert runtime.storage.snapshot().reserved_inodes == before.reserved_inodes + (page == 2)

    asyncio.run(run())


@pytest.mark.parametrize(("condition", "expected_status", "code"), [
    ("unavailable", 503, "OCR_CONTAINMENT_UNAVAILABLE"),
    ("chunked", 413, "PAYLOAD_TOO_LARGE"),
    ("controls-full", 429, "OCR_OPERATION_QUOTA"),
    ("ready", 422, "OCR_INVALID_REQUEST"),
])
def test_review_invalid_cancel_id_respects_request_guard(runtime, monkeypatch, condition, expected_status, code):
    path, token = create()
    if condition == "unavailable":
        runtime.manager.is_open = False

    async def nonempty_body():
        yield b"unexpected body"

    async def run():
        entered, resume = asyncio.Event(), asyncio.Event()
        occupied = 0
        route = importlib.import_module("app.api.routes.scan_ocr")
        original = route.run_scan_facade

        async def hold_controls(action, *args, **kwargs):
            nonlocal occupied
            if action == runtime.registry.sweep and occupied < 8:
                occupied += 1
                if occupied == 8:
                    entered.set()
                await resume.wait()
            return await original(action, *args, **kwargs)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url=ORIGIN) as client:
            holders = []
            if condition == "controls-full":
                monkeypatch.setattr(route, "run_scan_facade", hold_controls)
                holders = [asyncio.create_task(client.get(path, headers=headers(token))) for _ in range(8)]
            try:
                if holders:
                    await asyncio.wait_for(entered.wait(), 5)
                response = await client.post(f"{path}/operations/not-a-uuid/cancel", headers=headers(token),
                                             content=nonempty_body() if condition == "chunked" else None)
                expect(response, expected_status, code)
            finally:
                resume.set()
                assert all(response.status_code == 200 for response in await asyncio.gather(*holders))

    asyncio.run(run())


@pytest.mark.parametrize(("error", "http_status", "code"), [
    ("disabled", 404, "OCR_DISABLED"),
    ("unavailable", 503, "OCR_CONTAINMENT_UNAVAILABLE"),
])
def test_review_system_refusals_do_not_commit_attempt(runtime, monkeypatch, error, http_status, code):
    from app.core.scan_ocr_config import ScanOCRDisabledError

    path, token = create()
    operation = str(uuid4())
    before = status(path, token)
    custody_checks = []
    verify = scan_ocr_jobs.verify_scan_job_custody

    def verify_custody(storage, manager):
        custody_checks.append(manager)
        return verify(storage, manager)

    def refuse(*args, **kwargs):
        if error == "disabled":
            raise ScanOCRDisabledError()
        raise ScanOCRContainmentUnavailableError()

    monkeypatch.setattr(scan_ocr_jobs, "verify_scan_job_custody", verify_custody)
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", refuse)
    expect(recognize(path, operation, token), http_status, code)
    assert custody_checks == [runtime.manager]
    assert status(path, token) == before
    response = request("PUT", f"{path}/selection", headers=headers(token), content=(
        '{"first_page":1,"last_page":1,"policy":"FORCE_OCR","language":"eng"}'
    ))
    assert response.status_code == 200, response.text
    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", worker_result)
    assert recognize(path, operation, token).status_code == 200


def test_review_worker_invalid_pdf_is_a_replayable_bad_request(runtime, monkeypatch):
    from app.extractors.pdf_extractor import InvalidPDFError

    path, token = create()
    operation = str(uuid4())

    def invalid(*args, **kwargs):
        raise InvalidPDFError("PRIVATE-native-detail")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", invalid)
    first = recognize(path, operation, token)
    expect(first, 400, "INVALID_OR_ENCRYPTED_PDF")
    assert recognize(path, operation, token).content == first.content
    assert status(path, token)["pages"][0]["recognition_attempts"] == 1


@pytest.mark.parametrize(("kind", "page", "code"), [
    ("DIGITAL", 1, "OCR_INVALID_REQUEST"),
    ("SCAN", 99, "OCR_INVALID_PAGE_RANGE"),
])
def test_review_invalid_target_precedes_cancel_intent(runtime, kind, page, code):
    path, token = create(kind)
    operation = str(uuid4())
    assert cancel(path, operation, token).status_code == 200
    expect(recognize(path, operation, token, page), 422, code)


def test_review_busy_refusal_receipt_keeps_its_page(runtime, monkeypatch):
    path, token = create()
    for _ in range(16):
        assert cancel(path, str(uuid4()), token).status_code == 200

    operation = str(uuid4())
    ident = path.rsplit("/", 1)[-1]

    def cancelled_before_busy_return(descriptor, *, cancel_token, **kwargs):
        assert runtime.registry.cancel(ident, token.encode(), operation) == "CANCEL_REQUESTED"
        assert cancel_token.is_cancelled()
        raise WorkerBusyError()

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", cancelled_before_busy_return)
    expect(recognize(path, operation, token), 409, "OCR_OPERATION_CANCELLED")
    expect(recognize(path, operation, token, page=2), 422, "OCR_INVALID_REQUEST")
    expect(recognize(path, operation, token), 409, "OCR_OPERATION_CANCELLED")


@pytest.mark.parametrize("empty", [False, True], ids=["partial", "failed"])
def test_review_bounded_force_warnings_preserve_summaries(runtime, monkeypatch, empty):
    path, token = create()

    def capped_payload(descriptor, **kwargs):
        outcome = worker_result(descriptor, **kwargs)
        outcome.payload["warnings"] = [
            f"OCR_UNVERIFIED bbox=[{i % 100},25,{i % 100 + 1},40] ink_without_recognized_text"
            for i in range(255)
        ] + ["OCR_UNVERIFIED line=1 word=1 low_confidence=40.0"]
        if empty:
            outcome.payload.update(text="", lines=[])
        return outcome

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", capped_payload)
    result = recognize(path, str(uuid4()), token)
    if empty:
        expect(result, 422, "OCR_UNRECOGNIZED_INK")
        result = request("GET", path + "/pages/1", headers=headers(token))
        assert result.status_code == 200
        recognition = result.json()["recognition"]
    else:
        assert result.status_code == 200, result.text
        recognition = result.json()
    warnings = recognition["warnings"]
    assert len(warnings) == 256
    assert {warning["code"] for warning in warnings if warning.get("box") is None} == {
        "OCR_UNRECOGNIZED_INK", "OCR_UNVERIFIED",
    }
    assert sum(warning.get("box") is not None for warning in warnings) == 254


@pytest.mark.parametrize("boundary", ["session", "stage", "finish"])
def test_review_upload_checks_shutdown_at_intake_boundaries(runtime, monkeypatch, boundary):
    from app.api.routes.scan_ocr import ScanMultipart
    from app.services.scan_ocr_storage import StorageSession

    def unexpected(*args):
        pytest.fail(f"cancelled upload called {boundary}")

    def stop():
        runtime.registry.sweep(shutdown=True)

    if boundary == "session":
        original_begin = runtime.registry.begin_upload

        def begin(token):
            original_begin(token)
            stop()

        monkeypatch.setattr(runtime.registry, "begin_upload", begin)
        monkeypatch.setattr(runtime.storage, "session", unexpected)
    elif boundary == "stage":
        original_session = runtime.storage.session

        def session():
            result = original_session()
            stop()
            return result

        monkeypatch.setattr(runtime.storage, "session", session)
        monkeypatch.setattr(StorageSession, "stage", unexpected)
    else:
        original_feed = ScanMultipart.feed

        def feed(parser, chunk):
            original_feed(parser, chunk)
            stop()

        monkeypatch.setattr(ScanMultipart, "feed", feed)
        monkeypatch.setattr(ScanMultipart, "finish", unexpected)

    response = request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=upload())
    expect(response, 409, "OCR_OPERATION_CANCELLED")
    assert runtime.registry.drained()
    assert runtime.storage.snapshot() == StorageUsage(0, 0, 0)
