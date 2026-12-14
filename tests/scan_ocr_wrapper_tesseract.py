#!/home/truien/venvs/contractdiff-ocr/bin/python
"""Test-only Tesseract wrapper executable for deterministic input-delivery checkpoints.

Passes metadata probes (such as ``--list-langs``) straight through via ``os.execv``.
For the checkpointed ``stdin`` PNG call, reads stdin to EOF (matching ``tesseract.py`` which
closes stdin after sending the PNG), reports PID and PNG bytes over the test harness FIFO,
redirects stdin to the test-fed FIFO, and ``os.execv``s the real Tesseract binary in the same PID.
"""

from __future__ import annotations

import json
import os
import struct
import sys


def _read_to_eof(fd: int) -> bytes:
    chunks = bytearray()
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        chunks.extend(chunk)
    return bytes(chunks)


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

    is_ocr_stdin_call = "stdin" in child_args and "--list-langs" not in child_args
    # Skip OSD (--psm 0) if checkpoint_psm_exclude specifies it, so we gate on primary OCR
    skip_osd = cfg.get("skip_osd", True) and "--psm" in child_args and "0" in child_args
    if (not is_ocr_stdin_call) or skip_osd or not _claim_once(cfg.get("once_marker")):
        os.execv(real_bin, [real_bin, *child_args])

    png_bytes = _read_to_eof(0)

    ack_fd = os.open(cfg["ack_fifo"], os.O_WRONLY)
    try:
        header = f"{os.getpid()}\n".encode("ascii") + struct.pack(">I", len(png_bytes))
        _write_all(ack_fd, header + png_bytes)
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
