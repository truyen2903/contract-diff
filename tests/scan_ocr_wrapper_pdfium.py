#!/home/truien/venvs/contractdiff-ocr/bin/python
"""Test-only PDFium render wrapper executable for deterministic input-delivery checkpoints.

Reads the exact framed request sent by ``app.extractors.ocr.render._RenderWorkerClient``
(``>I req_len + req_bytes + >I pdf_len + pdf_bytes`` without waiting for EOF, because
``_RenderWorkerClient`` keeps stdin open while waiting for stdout), reports PID and payload
over the test harness FIFO, redirects stdin to the test-fed FIFO, and ``os.execv``s the real
Python interpreter in the same PID.
"""

from __future__ import annotations

import json
import os
import struct
import sys


def _read_exact(fd: int, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = os.read(fd, n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    sent = 0
    while sent < len(data):
        n = os.write(fd, view[sent:])
        if n <= 0:
            raise OSError("short write to ack FIFO")
        sent += n


def _claim_once(marker_path: str | None) -> bool:
    if not marker_path:
        return True
    try:
        fd = os.open(marker_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(2)
    cfg_path = sys.argv[1]
    child_args = sys.argv[2:]
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    real_bin = cfg["real_bin"]
    if not _claim_once(cfg.get("once_marker")):
        os.execv(real_bin, [real_bin, *child_args])

    lb = _read_exact(0, 4)
    if lb is None:
        os.execv(real_bin, [real_bin, *child_args])
    req_len = struct.unpack(">I", lb)[0]
    req_bytes = _read_exact(0, req_len)
    if req_bytes is None:
        raise SystemExit(3)
    plb = _read_exact(0, 4)
    if plb is None:
        raise SystemExit(3)
    pdf_len = struct.unpack(">I", plb)[0]
    pdf_bytes = _read_exact(0, pdf_len)
    if pdf_bytes is None:
        raise SystemExit(3)
    full_frame = lb + req_bytes + plb + pdf_bytes

    ack_fd = os.open(cfg["ack_fifo"], os.O_WRONLY)
    try:
        header = f"{os.getpid()}\n".encode("ascii") + struct.pack(">I", len(full_frame))
        _write_all(ack_fd, header + full_frame)
    finally:
        os.close(ack_fd)

    feed_fd = os.open(cfg["feed_fifo"], os.O_RDONLY)
    if feed_fd != 0:
        os.dup2(feed_fd, 0)
        os.close(feed_fd)

    os.execv(real_bin, [real_bin, *child_args])
    return 127


if __name__ == "__main__":
    raise SystemExit(main())
