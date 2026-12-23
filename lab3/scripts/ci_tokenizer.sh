#!/usr/bin/env bash
# Reuse the public vocabulary from a known release. No image code is executed.
set -euo pipefail
cd "$(dirname "$0")/.."
seed=undefined
if container=$(docker create "$seed"); then
  trap 'docker container rm "$container" >/dev/null' EXIT
  docker cp "$container:/app/model/qwen3-tokenizer.json" model/qwen3-tokenizer.json
fi
# Checks the bytes against the pinned fingerprint. On a registry outage the
# original upstream download remains available and is subject to the same check.
python3 model/fetch_tokenizer.py
