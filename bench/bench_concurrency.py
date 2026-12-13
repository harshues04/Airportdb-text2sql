"""Stage 7: concurrency benchmark against the vLLM OpenAI-compatible server.

  python bench/bench_concurrency.py --levels 1 5 10 20 50 --tag util0.75_len4096_seqs64

For each concurrency level N, N worker threads send streamed chat requests (test-set questions,
temperature 0) until --requests-per-level requests are done. Records throughput (req/s, output
tokens/s), end-to-end latency p50/p95 and time-to-first-token p50/p95. While a level runs, the
server's /metrics endpoint is polled for running/waiting requests, KV-cache usage and preemptions.
Results: bench/results/<tag>.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from prompting import DATE_STRING, messages  # noqa: E402

METRIC_NAMES = {
    "running": ["vllm:num_requests_running"],
    "waiting": ["vllm:num_requests_waiting"],
    "kv_usage": ["vllm:kv_cache_usage_perc", "vllm:gpu_cache_usage_perc"],
    "preemptions": ["vllm:num_preemptions_total", "vllm:num_preemptions"],
}


def scrape(base: str) -> dict:
    try:
        text = requests.get(f"{base}/metrics", timeout=5).text
    except requests.RequestException:
        return {}
    out = {}
    for key, names in METRIC_NAMES.items():
        for n in names:
            vals = [float(m.group(1)) for m in re.finditer(rf"^{re.escape(n)}(?:\{{[^}}]*\}})?\s+([0-9.eE+-]+)$",
                                                             text, re.M)]
            if vals:
                out[key] = sum(vals)
                break
    return out


def one_request(api: str, model: str, question: str, max_tokens: int) -> dict:
    body = {"model": model, "messages": messages(question), "temperature": 0.0, "max_tokens": max_tokens,
            "stream": True, "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"date_string": DATE_STRING}}
    t0 = time.perf_counter()
    ttft, tokens = None, 0
    with requests.post(f"{api}/chat/completions", json=body, stream=True, timeout=600) as r:
        r.raise_for_status()
        for line in r.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data: ") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if chunk.get("choices") and chunk["choices"][0]["delta"].get("content") and ttft is None:
                ttft = time.perf_counter() - t0
            if chunk.get("usage"):
                tokens = chunk["usage"]["completion_tokens"]
    return {"latency": time.perf_counter() - t0, "ttft": ttft or 0.0, "output_tokens": tokens}


def pctl(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def run_level(api, base, model, questions, n, total, max_tokens) -> dict:
    lock, results, idx = threading.Lock(), [], [0]
    errors = []
    stop = threading.Event()
    samples = []

    def poll():
        while not stop.is_set():
            samples.append(scrape(base))
            time.sleep(0.25)

    def worker():
        while True:
            with lock:
                if idx[0] >= total:
                    return
                q = questions[idx[0] % len(questions)]
                idx[0] += 1
            try:
                res = one_request(api, model, q, max_tokens)
                with lock:
                    results.append(res)
            except Exception as e:  # noqa: BLE001
                with lock:
                    errors.append(str(e)[:200])

    before = scrape(base)
    poller = threading.Thread(target=poll, daemon=True)
    poller.start()
    t0 = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    stop.set()
    poller.join()
    after = scrape(base)
    lat = [r["latency"] for r in results]
    ttft = [r["ttft"] for r in results]
    toks = sum(r["output_tokens"] for r in results)
    return {
        "concurrency": n, "requests": len(results), "errors": len(errors), "error_samples": errors[:3],
        "wall_seconds": round(wall, 2),
        "throughput_req_s": round(len(results) / wall, 2),
        "output_tokens_s": round(toks / wall, 1),
        "mean_output_tokens": round(toks / max(len(results), 1), 1),
        "latency_p50_s": round(pctl(lat, 0.5), 3), "latency_p95_s": round(pctl(lat, 0.95), 3),
        "ttft_p50_s": round(pctl(ttft, 0.5), 3), "ttft_p95_s": round(pctl(ttft, 0.95), 3),
        "max_running": max((s.get("running", 0) for s in samples), default=None),
        "max_waiting": max((s.get("waiting", 0) for s in samples), default=None),
        "max_kv_cache_usage": max((s.get("kv_usage", 0) for s in samples), default=None),
        "preemptions": (after.get("preemptions", 0) - before.get("preemptions", 0)) if after else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000",
                    help="use 127.0.0.1, not localhost: on Windows localhost tries IPv6 first and WSL2 only forwards IPv4 (~2 s per connection)")
    ap.add_argument("--model", default="airportdb")
    ap.add_argument("--levels", type=int, nargs="+", default=[1, 5, 10, 20, 50])
    ap.add_argument("--requests-per-level", type=int, default=None, help="default: max(40, 4 x concurrency)")
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--tag", required=True, help="server config label, e.g. util0.75_len4096_seqs64")
    args = ap.parse_args()
    api = f"{args.base}/v1"
    with open(ROOT / "data" / "processed" / "test.jsonl", encoding="utf-8") as f:
        questions = [json.loads(l)["question"] for l in f]

    one_request(api, args.model, questions[0], args.max_tokens)  # warm-up
    levels = []
    for n in args.levels:
        total = args.requests_per_level or max(40, 4 * n)
        res = run_level(api, args.base, args.model, questions, n, total, args.max_tokens)
        levels.append(res)
        print(json.dumps(res), flush=True)
    out = ROOT / "bench" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{args.tag}.json").write_text(json.dumps({"tag": args.tag, "model": args.model, "levels": levels},
                                                     indent=2), encoding="utf-8")
    print("wrote", out / f"{args.tag}.json")


if __name__ == "__main__":
    main()
