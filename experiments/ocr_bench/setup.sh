#!/usr/bin/env bash
# Cài dependency và tải model công khai. Benchmark sau bước này chạy offline.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
bench=experiments/ocr_bench
venvs="$bench/.venvs"
models="$PWD/$bench/.models"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/$venvs/cache}"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
export UV_LINK_MODE=copy

install_env() {
    local name="$1"
    uv venv --allow-existing --python 3.12 "$venvs/$name"
}

install_torch() {
    uv pip install --python "$1" --index https://download.pytorch.org/whl/cpu \
        --index-strategy unsafe-best-match 'torch==2.15.0+cpu' 'torchvision==0.29.2+cpu'
}

setup() {
    local name="$1"
    local python="$venvs/$name/bin/python"
    case "$name" in
        bench)
            install_env "$name"
            uv pip install --python "$python" -r requirements.txt pillow==13.0.0 numpy==2.5.5 \
                opencv-python-headless==5.1.0.95 reportlab==5.1.3 pymupdf==2.2
            ;;
        rapid)
            install_env "$name"
            uv pip install --python "$python" rapidocr==3.10.1 onnxruntime==1.32.0 \
                opencv-python-headless==5.1.0.95 numpy==2.5.5
            mkdir -p "$models/rapid"
            local base=https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5
            curl --fail --location --retry 2 --max-time 120 --silent --show-error \
                "$base/det/ch_PP-OCRv5_det_mobile.onnx" -o "$models/rapid/ch_PP-OCRv5_det_mobile.onnx"
            curl --fail --location --retry 2 --max-time 120 --silent --show-error \
                "$base/rec/latin_PP-OCRv5_rec_mobile.onnx" -o "$models/rapid/latin_PP-OCRv5_rec_mobile.onnx"
            (cd "$models/rapid" && sha256sum --check <<'HASHES'
4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae  ch_PP-OCRv5_det_mobile.onnx
b20bd37c168a570f583afbc8cd7925603890efbcdc000a59e22c269d160b5f5a  latin_PP-OCRv5_rec_mobile.onnx
HASHES
            )
            ;;
        paddle)
            install_env "$name"
            uv pip install --python "$python" paddleocr==3.8.0 paddlepaddle==3.3.1 paddlex==3.8.0
            "$python" -c 'from experiments.ocr_bench.engines.paddle import create_ocr; create_ocr(download=True)'
            ;;
        viet)
            install_env "$name"
            install_torch "$python"
            uv pip install --python "$python" --no-deps vietocr==0.3.13
            uv pip install --python "$python" pillow==13.0.0 numpy==2.5.5 einops gdown pyyaml requests tqdm lmdb
            mkdir -p "$models/viet"
            TMPDIR="$models/viet" "$python" -c 'from experiments.ocr_bench.engines.viet import prepare; prepare()'
            ;;
        easy)
            install_env "$name"
            install_torch "$python"
            uv pip install --python "$python" easyocr==1.7.2
            "$python" -c 'from experiments.ocr_bench.engines.easy import create_ocr; create_ocr(download=True)'
            ;;
        doctr)
            install_env "$name"
            uv pip install --python "$python" --no-deps python-doctr==1.2.0
            ;;
        *)
            printf 'Môi trường không hợp lệ: %s\n' "$name" >&2
            return 2
            ;;
    esac
}
if (( $# == 0 )); then
    set -- bench rapid paddle viet easy doctr
fi
for name in "$@"; do
    (setup "$name")
done
