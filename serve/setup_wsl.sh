#!/usr/bin/env bash
# Stage 7 one-time setup inside WSL2 Ubuntu 24.04 (run from the repo: bash serve/setup_wsl.sh).
# Creates a separate vLLM venv (so it cannot break the Windows training env) and copies the base
# model + LoRA adapter into the WSL filesystem.
#
# Prerequisites: Stage 4 finished (adapter in models/), base model in the Windows Hugging Face cache
# (scripts/00_download_model.py), NVIDIA driver with WSL support on Windows.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WIN_HF="${WIN_HF:-/mnt/c/Users/$(cmd.exe /c 'echo %USERNAME%' 2>/dev/null | tr -d '\r')/.cache/huggingface/hub}"

sudo apt-get update -qq
sudo apt-get install -y -qq python3.12-venv python3-pip
python3 -m venv "$HOME/venvs/vllm"
"$HOME/venvs/vllm/bin/pip" install --upgrade pip
"$HOME/venvs/vllm/bin/pip" install -r "$REPO/serve/requirements-vllm.txt"

mkdir -p "$HOME/models/airportdb-lora"
SNAP="$(ls -d "$WIN_HF"/models--unsloth--Llama-3.2-1B-Instruct/snapshots/* | head -1)"
cp -rL "$SNAP" "$HOME/models/Llama-3.2-1B-Instruct"
cp "$REPO"/models/llama32-1b-airportdb-lora/{adapter_config.json,adapter_model.safetensors,tokenizer.json,tokenizer_config.json,chat_template.jinja} \
   "$HOME/models/airportdb-lora/"
echo "setup done; start the server with: bash serve/launch_vllm.sh 0.75 4096 64"
