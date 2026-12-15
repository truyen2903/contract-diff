#!/usr/bin/env bash
# Start the ContractDiff backend inside WSL (Ubuntu) with OCR First-Class Lite on.
# Prerequisite (once per WSL boot, needs sudo):
#   sudo sh -c 'mkdir -p /var/lib/contractdiff-ocr-scratch && mount -t tmpfs \
#     -o size=120m,nr_inodes=4096,mode=0700,uid=1000,gid=1000 tmpfs /var/lib/contractdiff-ocr-scratch'
# Usage: run-backend-wsl.sh <env root with ocr/, tessdata/ (not group/world-writable) and venv313/> <app dir> [port]
# The venv must use a Python built against the system glibc (e.g. Ubuntu/deadsnakes python3.13):
# python-build-standalone lacks os.POSIX_SPAWN_CLOSEFROM, which OCR Lite containment requires.
set -euo pipefail
ROOT=${1:?env root}
APP=${2:?app dir}
PORT=${3:-18100}

export OCR_FIRST_CLASS_ENABLED=1
export OCR_FIRST_CLASS_TMP_ROOT=/var/lib/contractdiff-ocr-scratch
export OCR_FIRST_CLASS_ORIGIN=${OCR_FIRST_CLASS_ORIGIN:-http://127.0.0.1:5173}
# Local demo machine: WSL has a swap file and pipes core dumps to /wsl-capture-crash.
export OCR_FIRST_CLASS_SWAP_ATTESTED=1
export OCR_FIRST_CLASS_COREDUMP_ATTESTED=1
export OCR_FIRST_CLASS_TESSERACT_BIN="$ROOT/ocr/bin/tesseract"
export OCR_FIRST_CLASS_TESSDATA_PREFIX="$ROOT/tessdata"
export TESSDATA_PREFIX="$ROOT/tessdata"
export PATH="$ROOT/ocr/bin:$PATH"
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}

findmnt -n -o FSTYPE "$OCR_FIRST_CLASS_TMP_ROOT" | grep -qx tmpfs || { echo "tmpfs not mounted at $OCR_FIRST_CLASS_TMP_ROOT" >&2; exit 1; }
cd "$APP"
exec env PYTHONPATH=. "${PYTHON:-$ROOT/venv313/bin/python}" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
