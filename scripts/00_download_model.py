"""Download the base model into the Hugging Face cache, resuming and retrying on a slow connection.

  python scripts/00_download_model.py [repo_id]

Default repo: the base_model in configs/train_1b.json. Only the files needed for transformers/vLLM
are fetched (safetensors weights, config, tokenizer, generation config).
"""

from __future__ import annotations

import json
import sys
import time

from huggingface_hub import snapshot_download

from common import ROOT

repo = sys.argv[1] if len(sys.argv) > 1 else json.loads((ROOT / "configs" / "train_1b.json").read_text())["base_model"]
patterns = ["*.json", "*.safetensors", "tokenizer*", "*.txt", "*.model"]
for attempt in range(1, 31):
    try:
        path = snapshot_download(repo, allow_patterns=patterns, max_workers=4)
        print(f"downloaded {repo} -> {path}", flush=True)
        break
    except Exception as e:  # noqa: BLE001  network errors of many types; partial files are kept and resumed
        print(f"attempt {attempt} failed: {type(e).__name__}: {str(e)[:200]}; retrying in 20 s", flush=True)
        time.sleep(20)
else:
    sys.exit(f"could not download {repo}")
