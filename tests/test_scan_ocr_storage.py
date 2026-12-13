"""P2b filesystem and main-thread ASGI regressions using synthetic data."""

import asyncio
import errno
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core import config
from app.main import app

MIB = 1024 * 1024
ORIGIN = "http://localhost:5173"
UPLOAD = "/api/v1/ocr/sessions"
COMPARE = "/api/v1/comparisons/structured/ocr"


def upload(pdf=b"%PDF-1.7\n", *, filename=b"example.pdf", kind=b"SCAN", extra=b""):
    return (
        b'--test\r\nContent-Disposition: form-data; name="kind"\r\n\r\n' + kind
        + b'\r\n--test\r\nContent-Disposition: form-data; name="file"; filename="' + filename
        + b'"\r\nContent-Type: application/pdf\r\n\r\n' + pdf + extra + b"\r\n--test--\r\n"
    )


def request(method, path, *, headers=None, content=None):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            return await client.request(method, path, headers=headers, content=content)
    return asyncio.run(run())


def expect(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json().keys() == {"detail", "error_code"}
    assert response.json()["error_code"] == code
    assert 0 < len(response.json()["detail"]) <= 256
    assert "PRIVATE-" not in response.text


@pytest.fixture
def ledger(tmp_path):
    if os.name != "posix":
        pytest.skip("Scan artifact storage requires Linux/POSIX file descriptors")
    from app.services.scan_ocr_storage import ScanStorage

    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    storage = ScanStorage(root, os.open(root, os.O_RDONLY | os.O_DIRECTORY))
    try:
        yield storage
    finally:
        storage.close()


@pytest.fixture
def live(ledger, monkeypatch):
    from app.api.routes.scan_ocr import ScanIntake

    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")
    monkeypatch.setattr(
        app.state, "scan_intake", ScanIntake(ledger, ORIGIN, SimpleNamespace(is_open=True)),
        raising=False,
    )
    return ledger


def test_disabled_and_unqualified_are_scoped(monkeypatch):
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    expect(request("POST", UPLOAD + "/"), 404, "OCR_DISABLED")
    assert request("GET", "/api/v1/ocr-unrelated").json() == {"detail": "Not Found"}
    assert request("POST", COMPARE + "/unrelated").json() == {"detail": "Not Found"}
    monkeypatch.setenv("OCR_FIRST_CLASS_ENABLED", "1")
    expect(request("POST", UPLOAD), 503, "OCR_CONTAINMENT_UNAVAILABLE")


@pytest.mark.parametrize("path", [UPLOAD, UPLOAD + "/", COMPARE])
def test_declared_rejection_precedes_receive(live, path):
    async def unread():
        for _ in range(1):
            pytest.fail("oversize declared body was read")
            yield b""

    expect(request(
        "POST", path, headers={"Origin": ORIGIN, "Content-Length": str(16 * MIB)}, content=unread(),
    ), 413, "PAYLOAD_TOO_LARGE")


def test_chunked_limits_and_length_mismatch(live):
    async def chunks():
        for _ in range(16):
            yield b"X" * MIB
        pytest.fail("received beyond the quota")

    expect(request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=with_prefix(chunks())), 413, "PAYLOAD_TOO_LARGE")
    expect(request("POST", COMPARE, headers={
        "Origin": ORIGIN, "Content-Length": "4", "Content-Type": "application/json",
    }, content=b"{}"), 413, "PAYLOAD_TOO_LARGE")
    expect(request("GET", UPLOAD + "/id", content=b"body"), 413, "PAYLOAD_TOO_LARGE")
    assert live.snapshot().sessions == 0


async def with_prefix(chunks):
    yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
    async for chunk in chunks:
        yield chunk


@pytest.mark.parametrize("headers", [
    [("Host", "bad.example"), ("X-Forwarded-Host", "localhost:5173")],
    [("Host", "localhost:5173"), ("Host", "localhost:5173")],
    [("Host", "127.0.0.1:9999@evil")],
    [("Origin", "null")],
    [("Origin", ORIGIN), ("Origin", ORIGIN)],
    [("Origin", "http://localhost:5174")],
    [("Sec-Fetch-Site", "same-site")],
])
def test_hostile_access(live, headers):
    if not any(key == "Origin" for key, _ in headers):
        headers = [("Origin", ORIGIN), *headers]
    expect(request("POST", UPLOAD, headers=headers, content=upload()), 403, "OCR_ORIGIN_NOT_ALLOWED")


def test_get_without_origin_and_proxy_host(live):
    response = request("GET", UPLOAD + "/id", headers={"Host": "127.0.0.1:8000"})
    expect(response, 503, "OCR_CONTAINMENT_UNAVAILABLE")
    expect(request("DELETE", UPLOAD + "/id"), 403, "OCR_ORIGIN_NOT_ALLOWED")


@pytest.mark.parametrize("body", [
    upload(kind=b"PRIVATE-kind"),
    upload(filename=b"PRIVATE-name.exe"),
    upload(kind=b"A" * 65),
    upload(filename=b"A" * 8192 + b".pdf"),
    upload(extra=b'\r\n--test\r\nContent-Disposition: form-data; name="kind"\r\n\r\nSCAN'),
    upload().removesuffix(b"--test--\r\n"),
    upload() + b"PRIVATE-epilogue",
    upload().replace(b'name="kind"', b'name="file"; name="kind"'),
    upload().replace(b"Content-Type: application/pdf", b"Content-Transfer-Encoding: base64"),
])
def test_multipart_hostile_parts(live, body, caplog):
    expect(request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=body), 422, "OCR_INVALID_REQUEST")
    assert list(live.root.iterdir()) == []
    assert "PRIVATE-" not in caplog.text


def test_intake_direct_transfer_and_atomic_promotion(live, monkeypatch, make_pdf):
    from app.core import scan_ocr_jobs
    import tempfile

    def no_spool(*args, **kwargs):
        pytest.fail("upload attempted rollover or copy")

    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", no_spool)
    monkeypatch.setattr(tempfile, "TemporaryFile", no_spool)
    monkeypatch.setattr(tempfile, "mkdtemp", no_spool)

    observed = []
    pdf = make_pdf(["Example"]) + b"\n%" + b"x" * MIB + b"\n"

    def run(descriptor, *, manager, cancel_token, lease_ref):
        path = Path(descriptor.source_path)
        assert path.is_relative_to(live.root)
        assert path.read_bytes() == pdf
        assert path.stat().st_mode & 0o777 == 0o600
        assert descriptor.source_identity.inode == path.stat().st_ino
        assert scan_ocr_jobs.execute_scan_worker_job(
            "intake_count", scan_ocr_jobs._descriptor_to_payload(descriptor),
            worker_deadline=float("inf"), result_cap_bytes=65536,
        ) == b'{"page_count":1}'
        observed.append((path, path.stat().st_ino))
        return SimpleNamespace(payload={"page_count": 1})

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)

    async def chunks():
        body = upload(pdf, filename=b"PRIVATE-dir/example.pdf")
        for i in range(0, 220, 11):
            yield body[i:i + 11]
        for i in range(220, len(body), 65536):
            yield body[i:i + 65536]

    expect(request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=chunks()), 503, "OCR_CONTAINMENT_UNAVAILABLE")
    [(staged_path, _)] = observed
    assert staged_path.name.startswith(".")
    assert list(live.root.iterdir()) == []
    assert live.snapshot().reserved_bytes == live.snapshot().reserved_inodes == 0


def write_exact(artifact, size):
    block = b"X" * min(size, 256 * 1024)
    for _ in range(size // len(block)):
        artifact.write(block)
    artifact.write(block[:size % len(block)])


def test_maximum_envelope_and_aggregate_rejection(ledger):
    from app.core.scan_ocr_config import ScanOCRStorageQuotaError

    def keep(session, size):
        with session.stage(size) as candidate:
            write_exact(candidate, size)
            before = candidate.pin()
            artifact = candidate.promote()
            assert artifact.path.stat().st_ino == before.identity.inode
            assert artifact.identity.size == before.identity.size

    with ledger.session() as first:
        keep(first, 15 * MIB)
        for _ in range(20):
            for size in (MIB, MIB, MIB // 4):
                keep(first, size)
        with first.reserve_scratch(4 * MIB, 8), first.stage(MIB) as replacement:
            write_exact(replacement, MIB)
            scratch = ledger.root / "synthetic-worker-scratch"
            scratch.mkdir(mode=0o700)
            files = [scratch / str(index) for index in range(4)]
            try:
                for file in files:
                    with file.open("xb") as sink:
                        write_exact(sink, MIB)
                peak = ledger.snapshot()
                entries = [path.stat() for path in ledger.root.rglob("*")]
                blocks = sum(entry.st_blocks * 512 for entry in entries)
                assert 65 * MIB <= blocks <= peak.reserved_bytes <= 68 * MIB
                assert len(entries) <= peak.reserved_inodes < 4096
                print(
                    f"single-session charged_bytes={peak.reserved_bytes} charged_inodes={peak.reserved_inodes} "
                    f"allocated_bytes={blocks} disk_entries={len(entries)}"
                )
                with ledger.session() as second:
                    keep(second, 15 * MIB)
                    for _ in range(9):
                        keep(second, 4 * MIB)
                    with pytest.raises(ScanOCRStorageQuotaError):
                        second.reserve_scratch(4 * MIB, 8)
                    print(f"aggregate charged_bytes={ledger.snapshot().reserved_bytes} rejected=4194304")
            finally:
                for file in files:
                    file.unlink(missing_ok=True)
                scratch.rmdir()
        with pytest.raises(ScanOCRStorageQuotaError):
            first.stage(13 * MIB)
    assert ledger.snapshot().reserved_bytes == 0


def test_inode_session_and_free_capacity(ledger, monkeypatch):
    from contextlib import ExitStack
    from app.core.scan_ocr_config import ScanOCRStorageQuotaError
    from app.core.scan_ocr_config import ScanOCRSessionQuotaError

    with ExitStack() as stack:
        sessions = [stack.enter_context(ledger.session()) for _ in range(8)]
        with pytest.raises(ScanOCRSessionQuotaError):
            ledger.session()
        with pytest.raises(ScanOCRStorageQuotaError):
            sessions[0].reserve_scratch(0, 4096)
        monkeypatch.setattr(os, "fstatvfs", lambda fd: SimpleNamespace(
            f_frsize=4096, f_bavail=1, f_favail=1,
        ))
        with pytest.raises(ScanOCRStorageQuotaError):
            sessions[0].stage(4096)
    assert ledger.snapshot().sessions == 0


def test_failed_mutation_retains_charge_and_fences(ledger, monkeypatch):
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    session = ledger.session()
    candidate = session.stage(1024)
    candidate.write(b"%PDF-1.7")
    unlink = os.unlink

    def fail_unlink(*args, **kwargs):
        raise OSError(errno.EBUSY, "PRIVATE-path")

    monkeypatch.setattr(os, "unlink", fail_unlink)
    with pytest.raises(ScanOCRContainmentUnavailableError):
        candidate.close()
    assert ledger.snapshot().reserved_inodes == 2
    with pytest.raises(ScanOCRContainmentUnavailableError):
        ledger.session()
    monkeypatch.setattr(os, "unlink", unlink)


@pytest.mark.skipif(os.name != "posix", reason="Linux/POSIX mount qualification")
@pytest.mark.parametrize("case", [
    "dedicated", "subdirectory", "bind_subtree", "bind_alias", "byte_cap", "inode_cap", "unlimited_inodes",
])
def test_qualified_mount_checks_root_and_hard_caps(tmp_path, monkeypatch, case):
    from app.core import scan_ocr_config as cfg

    root = tmp_path / "root with space"
    root.mkdir(mode=0o700)
    info = root.stat()
    device = f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}"
    mount_point = str(root).replace(" ", r"\040") if case != "subdirectory" else str(tmp_path)
    monkeypatch.setattr(cfg, "_read_fd_mount_id", lambda *args, **kwargs: 123)
    mounts = [
        (123, device, "/other" if case == "bind_subtree" else "/", mount_point, "rw", "tmpfs", "rw"),
    ]
    if case == "bind_alias":
        mounts.append((124, device, "/", "/other", "rw", "tmpfs", "rw"))
    monkeypatch.setattr(cfg, "_parse_mountinfo", lambda *args, **kwargs: mounts)
    monkeypatch.setattr(os, "fstatvfs", lambda fd: SimpleNamespace(
        f_blocks=30721 if case == "byte_cap" else 30720, f_frsize=4096, f_bavail=16384,
        f_files={"inode_cap": 4097, "unlimited_inodes": 0}.get(case, 4096), f_favail=4094,
    ))
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        def verify():
            return cfg._verify_tmpfs_mount_and_capacity(
                fd, info, expected_mnt_id=123, mountinfo_path="/unused",
                min_free_bytes=MIB, min_free_inodes=64, expected_root_path=str(root),
            )
        if case == "dedicated":
            assert verify() == 123
        else:
            with pytest.raises(cfg.ScanOCRContainmentUnavailableError):
                verify()
    finally:
        os.close(fd)


def test_reader_pins_retired_artifact_and_session(ledger):
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    session = ledger.session()
    with session.stage(4096) as candidate:
        candidate.write(b"original")
        source = candidate.promote()
    with candidate.lease() as pin:
        session.close()
        assert pin == source and pin.path.read_bytes() == b"original"
        assert ledger.snapshot().sessions == 1
        assert ledger.snapshot().reserved_inodes == 2
        with pytest.raises(ScanOCRContainmentUnavailableError):
            session.stage(4096)
    assert ledger.snapshot().sessions == ledger.snapshot().reserved_inodes == 0
    assert not source.path.exists()


def test_worker_identity_rejects_replacement(ledger, make_pdf):
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError
    from app.core.scan_ocr_jobs import _count_immutable_source

    with ledger.session() as session, session.stage(MIB) as stage:
        pdf = make_pdf(["First document"])
        stage.write(pdf)
        source = stage.pin()
        # The same inode, mode and size still identify modified bytes through mtime.
        before = source.path.stat()
        source.path.write_bytes(b"!" + pdf[1:])
        os.utime(source.path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000))
        with pytest.raises(ScanOCRContainmentUnavailableError):
            _count_immutable_source(str(source.path), source.identity)


def test_guard_timeout_and_file_limit(live, monkeypatch):
    from app.api.routes import scan_ocr

    async def oversized_pdf():
        async for chunk in with_prefix(blocks()):
            yield chunk

    async def blocks():
        for _ in range(15):
            yield b"X" * MIB
        yield b"X" * 4096

    headers = {"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test"}
    expect(request("POST", UPLOAD, headers=headers, content=oversized_pdf()), 413, "PAYLOAD_TOO_LARGE")

    async def stalled():
        await asyncio.sleep(1)
        yield b""

    monkeypatch.setattr(scan_ocr, "SCAN_BODY_TIMEOUT_SECONDS", 0.05)
    expect(request("POST", UPLOAD, headers=headers, content=stalled()), 504, "PROCESSING_TIMEOUT")
    assert list(live.root.iterdir()) == []


@pytest.mark.parametrize("headers", [
    [("Content-Length", "0"), ("Content-Length", "0")],
    [("Content-Length", "0"), ("Transfer-Encoding", "chunked")],
    [("Content-Length", "-1")],
    [("Content-Length", "0, 0")],
    [("Transfer-Encoding", "gzip, chunked")],
])
def test_invalid_framing_is_scoped(live, headers):
    expect(request("POST", COMPARE + "//", headers=[("Origin", ORIGIN), *headers]), 413, "PAYLOAD_TOO_LARGE")


def test_upload_rate_limit(live, monkeypatch):
    from app.api.routes import scan_ocr

    elapsed = 0
    original_time = scan_ocr.anyio.current_time

    def simulated_clock():
        return original_time() + elapsed

    monkeypatch.setattr(scan_ocr.anyio, "current_time", simulated_clock)
    for _ in range(8):
        expect(request("POST", UPLOAD, headers={"Origin": ORIGIN}), 422, "OCR_INVALID_REQUEST")
    expect(request("POST", UPLOAD, headers={"Origin": ORIGIN}), 429, "OCR_OPERATION_QUOTA")
    elapsed = 61
    expect(request("POST", UPLOAD, headers={"Origin": ORIGIN}), 422, "OCR_INVALID_REQUEST")


def test_prepublication_disconnect_cancels_count_and_releases(live, monkeypatch, make_pdf):
    from app.core import scan_ocr_jobs
    from app.core.scan_ocr_config import ScanOCRCancelledError
    import threading

    worker_entered = threading.Event()
    observed = []

    def run(descriptor, *, manager, cancel_token, lease_ref):
        source = Path(descriptor.source_path)
        worker_entered.set()
        for _ in range(300):
            if cancel_token.is_cancelled():
                observed.append(source.exists())
                raise ScanOCRCancelledError()
            threading.Event().wait(0.005)
        pytest.fail("count was not cancelled")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)

    async def run_scope():
        messages = []
        delivered = False

        async def receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": upload(make_pdf(["Example"])), "more_body": False}
            while not worker_entered.is_set():
                await asyncio.sleep(0.005)
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        await app({
            "type": "http", "method": "POST", "path": UPLOAD, "root_path": "",
            "scheme": "http", "headers": [
                (b"host", b"localhost:5173"), (b"origin", ORIGIN.encode()),
                (b"content-type", b"multipart/form-data; boundary=test"),
            ], "query_string": b"",
        }, receive, send)
        return messages

    messages = asyncio.run(run_scope())
    assert messages[0]["status"] == 409
    assert observed == [True]
    assert live.snapshot().sessions == 0
    assert list(live.root.iterdir()) == []


def test_starlette_client_scan_headers_and_legacy_isolation(live):
    from fastapi.testclient import TestClient

    client = TestClient(app)
    headers = {"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test"}
    expect(client.post(UPLOAD, headers=headers, content=upload(kind=b"PRIVATE-document")), 403, "OCR_ORIGIN_NOT_ALLOWED")
    expect(client.post(UPLOAD, headers={**headers, "Host": "localhost:5173"}, content=upload(kind=b"PRIVATE-document")),
           422, "OCR_INVALID_REQUEST")
    assert client.get("/api/v1/health").status_code == 200


def test_worker_error_is_sanitized_and_stage_is_removed(live, monkeypatch, caplog):
    from app.core import scan_ocr_jobs
    from app.core.scan_ocr_config import ScanOCRStorageQuotaError

    def run(*args, **kwargs):
        raise ScanOCRStorageQuotaError("PRIVATE-file /PRIVATE-scratch", reason="PRIVATE-reason")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)
    expect(request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=upload()), 429, "OCR_STORAGE_QUOTA")
    assert live.snapshot().reserved_bytes == 0
    assert not list(live.root.iterdir())
    assert "PRIVATE-" not in caplog.text


def test_rename_enospc_preserves_old_artifact_and_releases_candidate(ledger, monkeypatch):
    from app.core.scan_ocr_config import ScanOCRStorageQuotaError

    with ledger.session() as session:
        with session.stage(32) as old:
            old.write(b"old data")
            prior = old.promote()

        def no_room(*args, **kwargs):
            raise OSError(errno.ENOSPC, "PRIVATE-scratch")

        with pytest.raises(ScanOCRStorageQuotaError), session.stage(32) as new:
            new.write(b"new data")
            monkeypatch.setattr(os, "rename", no_room)
            new.promote()
        assert prior.path.read_bytes() == b"old data"
        assert ledger.snapshot().reserved_inodes == 2
        assert ledger.available


@pytest.mark.parametrize(("error_name", "status", "code"), [
    ("WorkerBusyError", 503, "SERVER_BUSY"),
    ("WorkerTimeoutError", 504, "PROCESSING_TIMEOUT"),
])
def test_scoped_legacy_worker_error_types(live, monkeypatch, error_name, status, code):
    from app.core import scan_ocr_jobs, worker

    def run(*args, **kwargs):
        raise getattr(worker, error_name)("PRIVATE-worker-output")

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)
    response = request("POST", UPLOAD, headers={
        "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
    }, content=upload())
    expect(response, status, code)
    if code == "SERVER_BUSY":
        assert response.headers["retry-after"] == "5"
    assert live.snapshot().reserved_bytes == 0


def test_shutdown_stops_storage_admission_with_reader(ledger):
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    session = ledger.session()
    with session.stage(32) as artifact:
        artifact.write(b"data")
        artifact.promote()
        with artifact.lease() as source:
            assert not ledger.close()
            assert source.path.read_bytes() == b"data"
            with pytest.raises(ScanOCRContainmentUnavailableError):
                ledger.session()
        assert ledger.close()


def test_sealed_artifact_identity_cannot_change_before_promotion(ledger):
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    with ledger.session() as session, session.stage(4) as artifact:
        artifact.write(b"data")
        with artifact.lease() as source:
            pass
        source.path.write_bytes(b"evil")
        os.utime(source.path, ns=(source.identity.mtime_ns, source.identity.mtime_ns))
        with pytest.raises(ScanOCRContainmentUnavailableError):
            artifact.promote()
        assert not ledger.available


def test_unverifiable_worker_settlement_retains_scratch_charge(ledger, monkeypatch):
    from app.core import scan_ocr_jobs
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    class Manager:
        @property
        def is_open(self):
            raise ScanOCRContainmentUnavailableError()

    def run(*args, **kwargs):
        raise ScanOCRContainmentUnavailableError()

    monkeypatch.setattr(scan_ocr_jobs, "run_scan_job", run)
    with ledger.session() as session, session.stage(32) as candidate:
        candidate.write(b"data")
        with candidate.lease() as source:
            before = ledger.snapshot()
            with pytest.raises(ScanOCRContainmentUnavailableError):
                scan_ocr_jobs.count_staged_scan(source, session, manager=Manager(), cancel_token=None)
            after = ledger.snapshot()
            assert after.reserved_bytes > before.reserved_bytes
            assert after.reserved_inodes > before.reserved_inodes
            assert not ledger.available


def test_worker_rejects_symlink_in_source_ancestors(ledger, make_pdf):
    from app.core import scan_ocr_jobs
    from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError

    session = ledger.session()
    pdf = make_pdf(["Example"])
    artifact = session.stage(len(pdf))
    artifact.write(pdf)
    with artifact.lease() as source:
        other = ledger.root.with_name("moved")
        ledger.root.rename(other)
        ledger.root.symlink_to(other, target_is_directory=True)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                scan_ocr_jobs.execute_scan_worker_job(
                    "intake_count",
                    scan_ocr_jobs._descriptor_to_payload(
                        scan_ocr_jobs.IntakeCountDescriptor(str(source.path), source_identity=source.identity),
                    ),
                    worker_deadline=float("inf"),
                    result_cap_bytes=65536,
                )
        finally:
            ledger.root.unlink()
            other.rename(ledger.root)
    session.close()


def test_upload_limit_denies_third_live_stream_before_receive(live):
    async def run():
        release = asyncio.Event()
        ready = [asyncio.Event(), asyncio.Event()]

        async def parked(index):
            ready[index].set()
            await release.wait()
            yield b"invalid multipart"

        async def unread():
            pytest.fail("request at the stream ceiling consumed a body")
            yield b""

        headers = {"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            tasks = [
                asyncio.create_task(client.post(UPLOAD, headers=headers, content=parked(i)))
                for i in range(2)
            ]
            try:
                await asyncio.wait_for(asyncio.gather(*(event.wait() for event in ready)), timeout=5)
                expect(await client.post(UPLOAD, headers=headers, content=unread()), 429, "OCR_OPERATION_QUOTA")
            finally:
                release.set()
                for response in await asyncio.gather(*tasks):
                    expect(response, 422, "OCR_INVALID_REQUEST")

    asyncio.run(run())
    assert live.snapshot().reserved_bytes == 0
