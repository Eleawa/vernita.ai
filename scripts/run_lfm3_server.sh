#!/usr/bin/env bash
set -euo pipefail

BASE="${LLAMA_CPP_BASE:-/home/loq/lfm/llama-cpp}"
BIN_DIR="${LLAMA_BIN_DIR:-$BASE/llama-b12675}"
CUDA_DIR="${LLAMA_CUDA_DIR:-$BASE/cudart-llama-b12675-bin-ubuntu-cuda-12.8-x64}"
MODEL_SPEC="${LFM3_GGUF_MODEL:-LiquidAI/LFM3-Omni-2B-GGUF:Q8_0}"
HOST="${LLAMA_HOST:-0.0.0.0}"
PORT="${LLAMA_PORT:-8080}"
CTX_SIZE="${LLAMA_CTX_SIZE:-8192}"

export LD_LIBRARY_PATH="$CUDA_DIR:$BIN_DIR:${LD_LIBRARY_PATH:-}"

exec "$BIN_DIR/llama" serve \
  -hf "$MODEL_SPEC" \
  -c "$CTX_SIZE" \
  --reasoning off \
  --temp 0 \
  --host "$HOST" \
  --port "$PORT"
