#!/bin/sh
# Development benchmark for large models on Docker's space-intensive vfs driver.
# Usage: sh mounted_fixture.sh ENGINE DEPS CACHE FIXTURE > run.jsonl
set -eu
engine=$1
deps=$(realpath "$2")
cache=$(realpath "$3")
pdf=$(realpath "$4")
worker=$(realpath "$(dirname "$0")/../../services/extraction/worker.py")
image=$(docker image inspect --format '{{.Id}}' paradis-fixture-base)
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
echo 0 | docker run --rm -i --pull never --network none --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt=no-new-privileges \
    -v "$deps:/opt/deps:ro" -v "$cache:/cache:ro" \
    -v "$pdf:/source.pdf:ro" -v "$worker:/worker.py:ro" \
    -e HOME=/tmp -e HF_HOME=/cache/.cache/huggingface -e PYTHONPATH=/opt/deps \
    -e OMP_NUM_THREADS=2 -e OPENBLAS_NUM_THREADS=1 -e HF_HUB_OFFLINE=1 \
    -e PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True "$image" sh -ec '
    if [ "$1" = mineru ]; then mkdir -p /tmp/.mineru/models; cp /cache/.mineru/config.yaml /tmp/.mineru/; ln -s /cache/.mineru/models/* /tmp/.mineru/models/; fi
    if [ "$1" = surya ]; then ln -s /cache/llama-b13721 /cache/*.gguf /tmp/; fi
    mkdir -p /tmp/.paddlex
    ln -s /cache/.paddlex/official_models /tmp/.paddlex/official_models
    exec python /worker.py "$1"' sh "$engine" > "$tmp"
python3 "$(dirname "$0")/fixture_stream.py" "$tmp" "$pdf" "$image"
