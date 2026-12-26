#!/bin/sh
set -eu
engine=$1
deps=$(realpath "$2")
models=$(realpath "$3")
root=$(realpath "$4")
mkdir -p "$root/runs"
docker run --rm --network none --pull never --cap-drop ALL --user "$(id -u):$(id -g)" \
  --security-opt=no-new-privileges -v "$deps:/opt/deps:ro" -v "$models:/cache:ro" \
  -v "$root/UniMER-Test.zip:/data/UniMER-Test.zip:ro" -v "$root/runs:/data/runs" -v "$(realpath "$(dirname "$0")/unimer.py"):/unimer.py:ro" \
  -e PATH=/opt/deps/bin:/usr/local/bin:/usr/bin:/bin -e HF_HOME=/cache/.cache/huggingface -e HOME=/tmp -e PYTHONPATH=/opt/deps -e HF_HUB_OFFLINE=1 -e OMP_NUM_THREADS=1 \
  -e OPENBLAS_NUM_THREADS=1 -e PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
  paradis-fixture-base sh -ec 'mkdir -p /tmp/.paddlex
  ln -s /cache/.paddlex/official_models /tmp/.paddlex/official_models
  if [ "$1" = mineru ]; then mkdir -p /tmp/.mineru; cp /cache/.mineru/config.yaml /tmp/.mineru/; mkdir -p /tmp/.mineru/models; ln -s /cache/.mineru/models/* /tmp/.mineru/models/; fi
  exec python /unimer.py /data/UniMER-Test.zip /data/runs --engine "$1" --count "$2"' sh "$engine" "${5:-5}"
