#!/usr/bin/env bash
# Stage 7: serve Llama 3.2 1B Instruct + the airportdb LoRA adapter with vLLM (run inside WSL2 Ubuntu).
#
#   serve/launch_vllm.sh [GPU_MEM_UTIL] [MAX_MODEL_LEN] [MAX_NUM_SEQS] [extra vllm args...]
#   e.g. serve/launch_vllm.sh 0.75 4096 64
#        serve/launch_vllm.sh 0.6 4096 64 --no-enable-prefix-caching
#
# Starts the OpenAI-compatible server on port 8000 in the background and logs to logs/vllm_<ts>.log.
# The adapter is served as model name "airportdb"; the plain base model stays available under its own name.
set -euo pipefail

GPU_UTIL="${1:-0.75}"
MAX_LEN="${2:-4096}"
MAX_SEQS="${3:-64}"
EXTRA=("${@:4}")
REPO="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${VLLM_VENV:-$HOME/venvs/vllm}"
# Local copies inside the WSL filesystem (see serve/setup_wsl.sh); loading over /mnt/c is much slower.
BASE_MODEL="${BASE_MODEL:-$HOME/models/Llama-3.2-1B-Instruct}"   # = unsloth/Llama-3.2-1B-Instruct
ADAPTER="${ADAPTER:-$HOME/models/airportdb-lora}"               # = models/llama32-1b-airportdb-lora

mkdir -p "$REPO/logs"
TS="$(date +%Y%m%d_%H%M%S)"
SUFFIX=""
[ ${#EXTRA[@]} -gt 0 ] && SUFFIX="_$(echo "${EXTRA[*]}" | tr -c 'A-Za-z0-9.\n' '_' | sed 's/__*/_/g;s/^_//;s/_$//')"
LOG="$REPO/logs/vllm_${TS}_util${GPU_UTIL}_len${MAX_LEN}_seqs${MAX_SEQS}${SUFFIX}.log"

# shellcheck disable=SC1091
source "$VENV/bin/activate"
nohup vllm serve "$BASE_MODEL" \
  --served-model-name llama-3.2-1b-instruct \
  --host 0.0.0.0 --port 8000 \
  --dtype bfloat16 \
  --seed 3407 \
  --gpu-memory-utilization "$GPU_UTIL" \
  --max-model-len "$MAX_LEN" \
  --max-num-seqs "$MAX_SEQS" \
  --enable-lora --max-lora-rank 16 --max-loras 1 \
  --lora-modules "airportdb=$ADAPTER" \
  --generation-config vllm \
  "${EXTRA[@]}" \
  > "$LOG" 2>&1 &
echo "$!" > "$REPO/logs/vllm.pid"
echo "$LOG" > "$REPO/logs/vllm.current_log"
echo "vLLM starting (pid $(cat "$REPO/logs/vllm.pid")), log: $LOG"
