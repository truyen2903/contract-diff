"""Reserved, immutable artifacts on the P2a-qualified scratch mount."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
import errno
import os
from pathlib import Path
import secrets
import stat
from threading import Condition, RLock

from app.core.scan_ocr_config import (
    SCAN_INSTANCE_MAX_BYTES,
    SCAN_INSTANCE_MAX_INODES,
    SCAN_MAX_SESSIONS,
    SCAN_SESSION_MAX_BYTES,
    ScanOCRArtifactTooLargeError,
    ScanOCRContainmentUnavailableError,
    ScanOCRSessionQuotaError,
    ScanOCRStorageQuotaError,
    open_verified_tmp_root,
)

# This module also loads in the default-off application on Windows.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW | _CLOEXEC
_READ_FLAGS = os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | _CLOEXEC
_METADATA = 4096
_CAPACITY_ERRORS = (errno.ENOSPC, errno.EDQUOT)


@dataclass(frozen=True, slots=True)
class StorageUsage:
    sessions: int
    reserved_bytes: int
    reserved_inodes: int


@dataclass(frozen=True, slots=True)
class FileIdentity:
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def read(cls, info: os.stat_result) -> FileIdentity:
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.geteuid() or info.st_nlink != 1
        ):
            raise ScanOCRContainmentUnavailableError()
        return cls(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True, slots=True)
class PinnedArtifact:
    path: Path
    identity: FileIdentity


def _same_inode(left: os.stat_result, right: os.stat_result) -> bool:
    return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)


def _absent(parent_fd: int, name: str) -> None:
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ScanOCRContainmentUnavailableError()


class ScanStorage:
    """One ledger per qualified API lifespan. Mutations hold the ledger lock."""

    def __init__(self, root: Path, root_fd: int, *, mount_id: int | None = None) -> None:
        self.root = root
        self._root_fd = root_fd
        self._root_info = os.fstat(root_fd)
        self._mount_id = mount_id
        self._lock = RLock()
        self._drained = Condition(self._lock)
        self._sessions: set[StorageSession] = set()
        self._bytes = self._inodes = 0
        self._pending_bytes = self._pending_inodes = 0
        self._fault = False
        self._closing = False

    @classmethod
    def open(cls, root_path: str) -> ScanStorage:
        """Pin the configured mount for validation on both sides of worker startup."""
        fd, _, _, mount_id = open_verified_tmp_root(
            root_path, min_free_bytes=0, min_free_inodes=0, require_dedicated=True,
        )
        try:
            return cls(Path("/") / root_path.lstrip("/"), fd, mount_id=mount_id)
        except BaseException:
            os.close(fd)
            raise

    @property
    def available(self) -> bool:
        with self._lock:
            return self._root_fd >= 0 and not self._fault and not self._closing

    def snapshot(self) -> StorageUsage:
        with self._lock:
            return StorageUsage(len(self._sessions), self._bytes, self._inodes)

    def verify_root(self) -> None:
        with self._lock:
            self._verify_root()

    def _verify_root(self) -> None:
        if not self.available:
            raise ScanOCRContainmentUnavailableError()
        try:
            info = os.stat(self.root, follow_symlinks=False)
            if (
                not _same_inode(info, self._root_info) or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise ScanOCRContainmentUnavailableError()
            if self._mount_id is not None:
                fresh_fd, device, inode, mount_id = open_verified_tmp_root(
                    str(self.root), min_free_bytes=0, min_free_inodes=0, require_dedicated=True,
                )
                os.close(fresh_fd)
                if (device, inode, mount_id) != (self._root_info.st_dev, self._root_info.st_ino, self._mount_id):
                    raise ScanOCRContainmentUnavailableError()
        except (OSError, ScanOCRContainmentUnavailableError) as exc:
            self._fault = True
            raise ScanOCRContainmentUnavailableError() from exc

    def _reserve(self, session: StorageSession, size: int, inodes: int) -> Reservation:
        self._verify_root()
        try:
            vfs = os.fstatvfs(self._root_fd)
            block = max(_METADATA, vfs.f_frsize)
            size = ((size + block - 1) // block) * block + _METADATA * inodes
        except OSError as exc:
            self._fault = True
            raise ScanOCRContainmentUnavailableError() from exc
        if (
            session._bytes + size > SCAN_SESSION_MAX_BYTES
            or self._bytes + size > SCAN_INSTANCE_MAX_BYTES
            or self._inodes + inodes > SCAN_INSTANCE_MAX_INODES
            or self._pending_bytes + size > vfs.f_bavail * vfs.f_frsize
            or self._pending_inodes + inodes > vfs.f_favail
        ):
            raise ScanOCRStorageQuotaError()
        charge = Reservation(session, size, inodes)
        session._charges.add(charge)
        session._bytes += size
        self._bytes += size
        self._inodes += inodes
        self._pending_bytes += size
        self._pending_inodes += inodes
        return charge

    def session(self) -> StorageSession:
        with self._lock:
            if not self.available:
                raise ScanOCRContainmentUnavailableError()
            if len(self._sessions) >= SCAN_MAX_SESSIONS:
                raise ScanOCRSessionQuotaError()
            session = StorageSession(self)
            session._directory_charge = self._reserve(session, 0, 1)
            self._sessions.add(session)
            try:
                os.mkdir(session._name, 0o700, dir_fd=self._root_fd)
            except OSError as exc:
                session._creation_failed(exc, session._name, self._root_fd, session._directory_charge)
            except BaseException:
                session.quarantine()
                raise
            try:
                session._fd = os.open(session._name, _DIR_FLAGS, dir_fd=self._root_fd)
                session._verify_directory()
                session._directory_charge.materialize(_METADATA)
            except BaseException:
                session.quarantine()
                raise
            return session

    def close(self, *, timeout_s: float = 0.0) -> bool:
        with self._drained:
            self._closing = True
            if self._root_fd < 0:
                return not self._fault
            for session in tuple(self._sessions):
                try:
                    session.close()
                except ScanOCRContainmentUnavailableError:
                    self._fault = True
            self._finish_close()
            if timeout_s > 0:
                self._drained.wait_for(lambda: self._root_fd < 0, timeout_s)
            return self._root_fd < 0 and not self._fault

    def _finish_close(self) -> None:
        # A late lease or reservation release can finish shutdown after a timed-out caller.
        if not self._closing or self._root_fd < 0 or any(
            not session._quarantined or any(artifact._readers for artifact in session._artifacts)
            for session in self._sessions
        ):
            return
        for session in self._sessions:
            # Preserve quarantined names and charges after their readers have exited.
            try:
                session._close_quarantined_pins()
            except OSError:
                self._fault = True
        fd, self._root_fd = self._root_fd, -1
        try:
            os.close(fd)
        except OSError:
            self._fault = True
        finally:
            self._drained.notify_all()


class Reservation:
    def __init__(self, session: StorageSession, size: int, inodes: int) -> None:
        self._session = session
        self.bytes = size
        self.inodes = inodes
        self._pending = True
        self._released = False

    def __enter__(self) -> Reservation:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def materialize(self, measured_bytes: int) -> None:
        storage = self._session._storage
        with storage._lock:
            if type(measured_bytes) is not int or measured_bytes < 0:
                raise ValueError("Invalid measured reservation size")
            if not self._pending or self._released or self._session._quarantined:
                raise ScanOCRContainmentUnavailableError()
            if measured_bytes > self.bytes:
                self._session.quarantine()
                raise ScanOCRContainmentUnavailableError()
            storage._pending_bytes -= self.bytes
            storage._pending_inodes -= self.inodes
            difference = self.bytes - measured_bytes
            storage._bytes -= difference
            self._session._bytes -= difference
            self.bytes = measured_bytes
            self._pending = False

    def close(self) -> None:
        session = self._session
        storage = session._storage
        with storage._lock:
            if self._released or session._quarantined:
                return
            if self._pending:
                storage._pending_bytes -= self.bytes
                storage._pending_inodes -= self.inodes
            session._charges.remove(self)
            session._bytes -= self.bytes
            storage._bytes -= self.bytes
            storage._inodes -= self.inodes
            self._released = True
            session._finish_close()


class StorageSession:
    def __init__(self, storage: ScanStorage) -> None:
        self._storage = storage
        self._name = "session-" + secrets.token_hex(16)
        self._fd = -1
        self._bytes = 0
        self._charges: set[Reservation] = set()
        self._artifacts: set[Artifact] = set()
        self._directory_charge: Reservation
        self._closing = self._quarantined = False

    def __enter__(self) -> StorageSession:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _verify_directory(self) -> None:
        info = os.fstat(self._fd)
        entry = os.stat(self._name, dir_fd=self._storage._root_fd, follow_symlinks=False)
        if (
            not _same_inode(info, entry) or info.st_dev != self._storage._root_info.st_dev
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise ScanOCRContainmentUnavailableError()

    def _check_writable(self) -> None:
        if self._closing or not self._storage.available:
            raise ScanOCRContainmentUnavailableError()
        try:
            self._verify_directory()
        except (OSError, ScanOCRContainmentUnavailableError) as exc:
            self.quarantine()
            raise ScanOCRContainmentUnavailableError() from exc

    def _creation_failed(self, exc: OSError, name: str, parent: int, charge: Reservation) -> None:
        if exc.errno in _CAPACITY_ERRORS:
            try:
                _absent(parent, name)
            except (OSError, ScanOCRContainmentUnavailableError):
                self.quarantine()
                raise ScanOCRContainmentUnavailableError() from exc
            if parent == self._storage._root_fd:
                self._storage._sessions.remove(self)
            charge.close()
            raise ScanOCRStorageQuotaError() from exc
        self.quarantine()
        raise ScanOCRContainmentUnavailableError() from exc

    def reserve_scratch(self, size: int, inodes: int) -> Reservation:
        if size < 0 or inodes < 1:
            raise ValueError("Invalid scratch reservation")
        with self._storage._lock:
            self._check_writable()
            return self._storage._reserve(self, size, inodes)

    def stage(self, limit: int) -> Artifact:
        if limit <= 0:
            raise ValueError("Invalid artifact limit")
        with self._storage._lock:
            self._check_writable()
            artifact = Artifact(self, limit)
            artifact._charge = self._storage._reserve(self, limit, 1)
            self._artifacts.add(artifact)
            try:
                artifact._fd = os.open(
                    artifact._name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC,
                    0o600, dir_fd=self._fd,
                )
                artifact._verify_file()
            except OSError as exc:
                if artifact._fd < 0 and exc.errno in _CAPACITY_ERRORS:
                    self._artifacts.discard(artifact)
                self._creation_failed(exc, artifact._name, self._fd, artifact._charge)
            except BaseException:
                self.quarantine()
                raise
            return artifact

    def quarantine(self) -> None:
        with self._storage._lock:
            self._quarantined = self._storage._fault = True
            self._storage._finish_close()

    def close(self) -> None:
        with self._storage._lock:
            if self._quarantined:
                return
            self._closing = True
            for artifact in tuple(self._artifacts):
                artifact.close()
            self._finish_close()

    def _finish_close(self) -> None:
        if not self._closing or self._quarantined or self._fd < 0 or len(self._charges) > 1:
            return
        root_fd = self._storage._root_fd
        try:
            self._verify_directory()
            os.rmdir(self._name, dir_fd=root_fd)
            if os.fstat(self._fd).st_nlink != 0:
                raise ScanOCRContainmentUnavailableError()
            _absent(root_fd, self._name)
            fd, self._fd = self._fd, -1
            os.close(fd)
        except BaseException as exc:
            self.quarantine()
            raise ScanOCRContainmentUnavailableError() from exc
        self._directory_charge.close()
        self._storage._sessions.remove(self)
        self._storage._finish_close()

    def _close_quarantined_pins(self) -> None:
        for artifact in self._artifacts:
            artifact._close_fd()
        if self._fd >= 0:
            fd, self._fd = self._fd, -1
            os.close(fd)


class Artifact:
    """Writable staging, then a read-only pin. Promotion preserves the inode."""

    def __init__(self, session: StorageSession, limit: int) -> None:
        self._session = session
        self._limit = limit
        self._size = 0
        self._name = "." + secrets.token_hex(16)
        self._fd = -1
        self._charge: Reservation
        self._sealed_identity: FileIdentity | None = None
        self._published = self._retired = False
        self._readers = 0

    def __enter__(self) -> Artifact:
        return self

    def __exit__(self, *exc: object) -> None:
        if not self._published:
            self.close()

    def _verify_file(self) -> FileIdentity:
        info = os.fstat(self._fd)
        entry = os.stat(self._name, dir_fd=self._session._fd, follow_symlinks=False)
        if (
            not _same_inode(info, entry) or info.st_size != self._size
            or info.st_dev != self._session._storage._root_info.st_dev
        ):
            raise ScanOCRContainmentUnavailableError()
        return FileIdentity.read(info)

    def write(self, data: bytes | memoryview) -> None:
        with self._session._storage._lock:
            self._session._check_writable()
            if self._sealed_identity is not None or self._retired:
                raise ScanOCRContainmentUnavailableError()
            if len(data) > self._limit - self._size:
                raise ScanOCRArtifactTooLargeError()
            remaining = memoryview(data)
            try:
                while remaining:
                    written = os.write(self._fd, remaining)
                    if written <= 0:
                        raise OSError(errno.EIO, "Artifact write made no progress")
                    self._size += written
                    remaining = remaining[written:]
            except BaseException as exc:
                if isinstance(exc, OSError) and exc.errno in _CAPACITY_ERRORS:
                    raise ScanOCRStorageQuotaError() from exc
                self._session.quarantine()
                raise ScanOCRContainmentUnavailableError() from exc

    def _pin(self) -> PinnedArtifact:
        self._session._check_writable()
        other_fd = -1
        try:
            self._session._storage._verify_root()
            identity = self._verify_file()
            if self._sealed_identity is None:
                other_fd = os.open(self._name, _READ_FLAGS, dir_fd=self._session._fd)
                if FileIdentity.read(os.fstat(other_fd)) != identity:
                    raise ScanOCRContainmentUnavailableError()
                self._close_fd()
                self._fd, other_fd = other_fd, -1
                info = os.fstat(self._fd)
                vfs = os.fstatvfs(self._session._fd)
                block = max(_METADATA, vfs.f_frsize)
                measured = max(info.st_blocks * 512, ((info.st_size + block - 1) // block) * block)
                self._charge.materialize(measured + _METADATA)
                self._sealed_identity = identity
            elif self._sealed_identity != identity:
                raise ScanOCRContainmentUnavailableError()
            return PinnedArtifact(self._session._storage.root / self._session._name / self._name, identity)
        except BaseException as exc:
            self._session.quarantine()
            if other_fd >= 0:
                os.close(other_fd)
            raise ScanOCRContainmentUnavailableError() from exc

    def pin(self) -> PinnedArtifact:
        with self._session._storage._lock:
            return self._pin()

    @contextmanager
    def lease(self) -> Iterator[PinnedArtifact]:
        with self._session._storage._lock:
            if self._retired:
                raise ScanOCRContainmentUnavailableError()
            pin = self._pin()
            self._readers += 1
        try:
            yield pin
        finally:
            storage = self._session._storage
            with storage._lock:
                self._readers -= 1
                if self._retired:
                    self.close()
                storage._finish_close()

    def promote(self) -> PinnedArtifact:
        with self._session._storage._lock:
            before = self._pin()
            if self._published or self._retired or self._readers:
                raise ScanOCRContainmentUnavailableError()
            parent = self._session._fd
            name = self._name[1:]
            try:
                _absent(parent, name)
                try:
                    os.rename(self._name, name, src_dir_fd=parent, dst_dir_fd=parent)
                except OSError as exc:
                    if exc.errno not in _CAPACITY_ERRORS or self._verify_file() != before.identity:
                        raise
                    _absent(parent, name)
                    raise ScanOCRStorageQuotaError() from exc
                old_name, self._name = self._name, name
                _absent(parent, old_name)
                identity = self._verify_file()
                # A rename changes ctime. The inode, content size and mtime must match.
                if replace(identity, ctime_ns=before.identity.ctime_ns) != before.identity:
                    raise ScanOCRContainmentUnavailableError()
            except ScanOCRStorageQuotaError:
                raise
            except BaseException as exc:
                self._session.quarantine()
                raise ScanOCRContainmentUnavailableError() from exc
            self._published = True
            self._sealed_identity = identity
            return PinnedArtifact(before.path.with_name(name), identity)

    def _close_fd(self) -> None:
        if self._fd >= 0:
            fd, self._fd = self._fd, -1
            os.close(fd)

    def close(self) -> None:
        session = self._session
        with session._storage._lock:
            self._retired = True
            if self._fd < 0 or self._readers or session._quarantined:
                return
            try:
                session._verify_directory()
                self._verify_file()
                os.unlink(self._name, dir_fd=session._fd)
                if os.fstat(self._fd).st_nlink != 0:
                    raise ScanOCRContainmentUnavailableError()
                _absent(session._fd, self._name)
                self._close_fd()
            except BaseException as exc:
                session.quarantine()
                raise ScanOCRContainmentUnavailableError() from exc
            session._artifacts.remove(self)
            self._charge.close()
