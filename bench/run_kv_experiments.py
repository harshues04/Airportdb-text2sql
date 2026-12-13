"""Stage 7: KV-cache / paging experiments. Run from Windows (the server runs in WSL2).

  python bench/run_kv_experiments.py

For each server config below: stop any running vLLM, start it with serve/launch_vllm.sh inside WSL,
wait until it is ready, record what vLLM reports at startup (KV cache memory, KV tokens, blocks,
max concurrency), then run bench/bench_concurrency.py at a few concurrency levels (which records
running/waiting requests, KV usage and preemptions from /metrics). Results: bench/results/kv_experiments.json
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DISTRO = "Ubuntu-24.04"
WSL_REPO = "/mnt/c/projects/airportdb-text2sql"
BASE = "http://127.0.0.1:8000"
LEVELS = ["10", "50"]

# (label, gpu_memory_utilization, max_model_len, max_num_seqs, extra args)
CONFIGS = [
    ("util0.60", "0.6", "4096", "64", []),
    ("util0.75 (baseline)", "0.75", "4096", "64", []),
    ("util0.90", "0.9", "4096", "64", []),   # fails here: Windows keeps ~1 GB of the 6 GB for the desktop
    ("util0.83 (max that fits)", "0.83", "4096", "64", []),
    ("len2048", "0.75", "2048", "64", []),
    ("len8192", "0.75", "8192", "64", []),
    ("seqs8", "0.75", "4096", "8", []),
    ("seqs128", "0.75", "4096", "128", []),
    ("util0.60, no prefix cache", "0.6", "4096", "64", ["--no-enable-prefix-caching"]),
    ("256 blocks, no prefix cache", "0.75", "4096", "64",
     ["--num-gpu-blocks-override", "256", "--no-enable-prefix-caching"]),
]

PATTERNS = {
    "model_load_gib": r"Model loading took ([0-9.]+) GiB",
    "kv_cache_mem_gib": r"Available KV cache memory: ([0-9.]+) GiB",
    "kv_cache_tokens": r"GPU KV cache size: ([0-9,]+) tokens",
    "max_concurrency_at_max_len": r"Maximum concurrency for [0-9,]+ tokens per request: ([0-9.]+)x",
    "cuda_graph_gib": r"CUDA graph pool memory: ([0-9.]+) GiB \(actual\)",
}


def wsl(cmd: list[str], timeout: int = 180) -> str:
    out = subprocess.run(["wsl", "-d", DISTRO, "-u", "root", "-e", *cmd], capture_output=True, timeout=timeout)
    return out.stdout.decode("utf-8", "replace") + out.stderr.decode("utf-8", "replace")


def wait_ready(log: Path, timeout: int = 600) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        if "Application startup complete" in text:
            return "ready"
        if re.search(r"Traceback|RuntimeError|ValueError|out of memory|Engine core initialization failed", text):
            return "failed"
        time.sleep(3)
    return "timeout"


def cache_config() -> dict:
    try:
        text = requests.get(f"{BASE}/metrics", timeout=5).text
    except requests.RequestException:
        return {}
    m = re.search(r"^vllm:cache_config_info\{([^}]*)\}", text, re.M)
    if not m:
        return {}
    labels = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
    return {k: labels.get(k) for k in ("block_size", "num_gpu_blocks", "enable_prefix_caching")}


def main() -> None:
    out_path = ROOT / "bench" / "results" / "kv_experiments.json"
    results = json.loads(out_path.read_text()) if out_path.exists() else {}
    for label, util, max_len, seqs, extra in CONFIGS:
        tag = f"util{util}_len{max_len}_seqs{seqs}" + ("_" + "_".join(a.strip("-") for a in extra) if extra else "")
        if tag in results and results[tag].get("status") == "ready":
            print(f"skip {tag} (done)", flush=True)
            continue
        print(f"==> {label}: {tag}", flush=True)
        print(wsl(["bash", f"{WSL_REPO}/serve/stop_vllm.sh"]).strip(), flush=True)
        print(wsl(["bash", f"{WSL_REPO}/serve/launch_vllm.sh", util, max_len, seqs, *extra]).strip(), flush=True)
        wsl_log = (ROOT / "logs" / "vllm.current_log").read_text().strip()
        log = ROOT / wsl_log.replace(WSL_REPO + "/", "")
        status = wait_ready(log)
        text = log.read_text(encoding="utf-8", errors="replace")
        rec = {"label": label, "gpu_memory_utilization": float(util), "max_model_len": int(max_len),
               "max_num_seqs": int(seqs), "extra_args": extra, "status": status, "log": str(log.relative_to(ROOT))}
        for key, pat in PATTERNS.items():
            m = re.search(pat, text)
            rec[key] = float(m.group(1).replace(",", "")) if m else None
        if status != "ready":
            err = [ln for ln in text.splitlines() if re.search(r"Error|error|memory", ln)]
            rec["error_tail"] = err[-5:]
            print(f"   {status}: {rec['error_tail']}", flush=True)
        else:
            rec.update(cache_config())
            bench = subprocess.run([sys.executable, str(ROOT / "bench" / "bench_concurrency.py"), "--levels", *LEVELS,
                                    "--tag", tag], capture_output=True, text=True, encoding="utf-8")
            rec["bench"] = [json.loads(ln) for ln in bench.stdout.splitlines() if ln.startswith("{")]
            if bench.returncode != 0:
                rec["bench_error"] = bench.stderr[-2000:]
        print("   " + json.dumps({k: v for k, v in rec.items() if k != "bench"}), flush=True)
        for b in rec.get("bench", []):
            print(f"   c={b['concurrency']}: {b['throughput_req_s']} req/s, p50 {b['latency_p50_s']} s, "
                  f"p95 {b['latency_p95_s']} s, ttft p50 {b['ttft_p50_s']} s, max running {b['max_running']}, "
                  f"max waiting {b['max_waiting']}, kv {b['max_kv_cache_usage']}, preempt {b['preemptions']}",
                  flush=True)
        results[tag] = rec
        out_path.write_text(json.dumps(results, indent=2))
    print(wsl(["bash", f"{WSL_REPO}/serve/stop_vllm.sh"]).strip(), flush=True)
    print(f"wrote {out_path}", flush=True)


if __name__ == "__main__":
    main()
