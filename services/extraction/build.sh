#!/bin/sh
set -eu
if [ -n "${PARADIS_MODEL_HOME:-}" ]; then
    PARADIS_MODEL_HOME=$(realpath -m "$PARADIS_MODEL_HOME")
fi
cd "$(dirname "$0")"
engine=${1:-docling-lite}
action=${2:-}
case "$engine" in
    docling-lite) set -- docling-parse==7.29.1 rapidocr==3.10.1 onnxruntime==1.32.0 opencv-python-headless==5.1.0.95 ;;
    docling) set -- docling==2.159.2 onnxruntime==1.32.0 rapidocr==3.10.1 ;;
    paddleocr-vl) set -- 'paddleocr[doc-parser]==3.8.0' paddlepaddle==3.3.1 tokenizers==1.0.1 ;;
    pp-structure) set -- 'paddleocr[doc-parser]==3.8.0' paddlepaddle==3.3.1 tokenizers==0.22.2 ;;
    mineru) set -- mineru==4.5.4 ;;
    surya) set -- surya-ocr==0.24.1 ;;
    *) exit 2 ;;
esac
runtime=${PARADIS_RUNTIME:-docker}
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
cp worker.py Containerfile "$dir"
uv pip install --python 3.12 --target "$dir/deps" --torch-backend cpu "$@" pypdfium2==5.16.0
if [ "$action" = --provision ]; then
    : "${PARADIS_MODEL_HOME:?Set a dedicated empty model cache directory}"
    mkdir -p "$PARADIS_MODEL_HOME"
    test -z "$(ls -A "$PARADIS_MODEL_HOME")" || { echo "Expected empty model cache" >&2; exit 2; }
    HOME="$PARADIS_MODEL_HOME" PYTHONPATH="$dir/deps" sh provision.sh "$engine"
elif [ -n "$action" ]; then
    exit 2
fi
mkdir "$dir/models"
if [ -n "${PARADIS_MODEL_HOME:-}" ]; then
    test -d "$PARADIS_MODEL_HOME"
    cp -R "$PARADIS_MODEL_HOME/." "$dir/models/"
    chmod -R a+rX "$dir/models"
fi
chmod -R a+rX "$dir/deps"
"$runtime" build --build-arg MODEL_USER="$(id -u):$(id -g)" --build-arg ENGINE="$engine" -t "paradis-$engine:local" -f "$dir/Containerfile" "$dir"
