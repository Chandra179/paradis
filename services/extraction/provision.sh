#!/bin/sh
# Invoked by build.sh with the isolated dependency directory on PYTHONPATH.
set -eu
engine=$1
if [ "$engine" = surya ]; then
    base=https://huggingface.co/datalab-to/surya-ocr-2.5-gguf/resolve/bb8e8dc4ee1dd3609bf31b3f738d70589ffb7ec2
    (
        cd "$HOME"
        curl --retry 3 -fLsS "$base/surya-2.5.gguf" -o surya-2.5.gguf
        curl --retry 3 -fLsS "$base/surya-2.5-mmproj.gguf" -o surya-2.5-mmproj.gguf
        curl --retry 3 -fLsS https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-ubuntu-x64.tar.gz -o llama.tgz
        sha256sum -c <<'HASHES'
45fa3e587cf5a475f06e949fbe40e67b759dbcee1830e7effbcb172445d4b6bf  surya-2.5.gguf
f245dbf784cf73683a273a37fefae0d0d7983b083a5d2fecf9309476f861f659  surya-2.5-mmproj.gguf
c88b424a2f51751706c078811b5927c11c2d7d22b720678470d06caf86cad8ac  llama.tgz
HASHES
        tar xzf llama.tgz
        rm llama.tgz
    )
    exit 0
fi
export HF_HUB_DISABLE_XET=1 PADDLE_PDX_MODEL_SOURCE=HUGGINGFACE
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
python3.12 ../../benchmarks/document/fixture.py "$HOME/probe.pdf"
trap 'rm -f "$HOME/probe.pdf"' EXIT
python3.12 - "$engine" <<'PY'
import sys
from pathlib import Path
import worker

# Use only generated material during connected provisioning.
path = Path.home() / "probe.pdf"
parse = worker.initialize(sys.argv[1], path)
if sys.argv[1] == "pp-structure":
    # Table orientation is lazy even when page orientation is disabled.
    from huggingface_hub import snapshot_download
    dest = Path.home() / ".paddlex/official_models/PP-LCNet_x1_0_doc_ori"
    snapshot_download("PaddlePaddle/PP-LCNet_x1_0_doc_ori", local_dir=dest)
elif sys.argv[1] in ("docling", "mineru"):
    parse(1, None)
PY
