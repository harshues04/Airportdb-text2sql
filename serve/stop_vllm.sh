#!/usr/bin/env bash
# Stop the vLLM server started by serve/launch_vllm.sh and wait until the GPU memory is released.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PID="$(cat "$REPO/logs/vllm.pid" 2>/dev/null || true)"
if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  for _ in $(seq 1 60); do kill -0 "$PID" 2>/dev/null || break; sleep 1; done
  kill -9 "$PID" 2>/dev/null || true
fi
pkill -f "vllm serve" 2>/dev/null || true
for _ in $(seq 1 30); do
  used="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)"
  [ "${used:-0}" -lt 300 ] && break; sleep 1
done
echo "vLLM stopped; GPU memory used: $(nvidia-smi --query-gpu=memory.used --format=csv,noheader)"
