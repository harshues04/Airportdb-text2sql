# Serving report: vLLM + LoRA on a 6 GB laptop GPU

Stage 7 serves the fine-tuned model with vLLM's OpenAI-compatible API. It covers three things:
- a check that served accuracy matches Stage 5
- throughput and latency under concurrency
- how the KV cache settings change capacity

## Setup

| | |
|---|---|
| GPU | NVIDIA RTX 3050 Laptop, 6 GB. Windows keeps ~1 GB for the desktop, so 5.04 GiB is free for WSL |
| Host | Windows 11 → WSL2 Ubuntu 24.04 (7.7 GB RAM, 20 vCPUs). Requests come from Windows over WSL's localhost forwarding |
| Driver / CUDA | 576.52 / CUDA 12.9 |
| vLLM | 0.19.1 (PyTorch 2.10, CUDA 12.8) in a separate venv `~/venvs/vllm`. Newer vLLM needs CUDA 13, which needs driver 580 or newer |
| Model | `Llama-3.2-1B-Instruct` in bf16 (2.35 GiB of weights) with the LoRA adapter loaded at runtime: `--enable-lora --max-lora-rank 16 --max-loras 1 --lora-modules airportdb=...`. No merge needed |
| Default config | `--gpu-memory-utilization 0.75 --max-model-len 4096 --max-num-seqs 64`, prefix caching on (the vLLM default), FlashAttention 2, CUDA graphs |
| Workload | Test-set questions. Each prompt is 1,176–1,192 tokens, almost all of it the shared schema system prompt (1,138 tokens). The answer is ~40 tokens of SQL. Temperature 0, at most 256 new tokens |
| Scripts | `serve/launch_vllm.sh`, `serve/stop_vllm.sh`, `bench/bench_concurrency.py`, `bench/run_kv_experiments.py`, `bench/plot_bench.py`. Raw results are in `bench/results/`, server logs in `logs/vllm_*.log` |

## 1. Correctness: served accuracy matches Stage 5

The test set was re-run through the server with `scripts/05_evaluate.py --backend vllm`. The prompt is the
same (system prompt with the schema, and the chat template with the date pinned through
`chat_template_kwargs`), and decoding is greedy.

| | Stage 5 (transformers + PEFT, bf16) | vLLM + LoRA | Difference |
|---|---|---|---|
| Execution accuracy | 28.9% (88/304) | 28.6% (87/304) | −0.3 pts |
| Valid-SQL rate | 69.7% | 66.8% | −2.9 pts |
| Exact match | 18.1% | 18.1% | 0 |
| Easy / medium / hard execution accuracy | 66.7 / 11.7 / 13.2% | 66.7 / 10.0 / 14.3% | |

**The result is within the 1-point target.**
- 279 of 304 generated queries are identical character for character. 25 differ, and only 3 of those
  change the verdict: 2 lost and 1 gained.
- The differences are greedy near-ties. In bf16, vLLM's batched LoRA (Punica) kernels and PEFT's LoRA
  layers round differently, so when two tokens have almost equal probability the argmax can flip. For
  example, one model wrote `g.latitude` where the other wrote `a.latitude`.
- They are not a prompt or template mismatch. That would change nearly every output, not 8%.
- The valid-SQL rate moves more than accuracy because several of the flipped queries were wrong either
  way: one version runs and returns the wrong rows, the other fails to execute.

## 2. Concurrency benchmark

Config: util 0.75, max-len 4096, max-seqs 64. At each level, N client threads send streamed requests
until 40 requests are done, or 4×N when that is larger. Time to first token (TTFT) and latency are
measured on the client.

| Concurrent requests | Throughput (req/s) | Output tokens/s | Latency p50 | Latency p95 | TTFT p50 | TTFT p95 | Max running | Max waiting | Peak KV use | Preemptions |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.92 | 42 | 0.88 s | 2.16 s | 0.09 s | 0.11 s | 1 | 0 | 2.5% | 0 |
| 5 | 3.74 | 169 | 1.04 s | 2.56 s | 0.12 s | 0.15 s | 5 | 0 | 3.0% | 0 |
| 10 | 5.69 | 256 | 1.19 s | 2.84 s | 0.15 s | 0.18 s | 10 | 0 | 3.8% | 0 |
| 20 | 10.02 | 427 | 1.42 s | 3.24 s | 0.18 s | 0.26 s | 20 | 0 | 4.8% | 0 |
| 50 | 16.22 | 641 | 2.12 s | 5.43 s | 0.26 s | 0.56 s | 50 | 0 | 8.2% | 0 |

![Throughput vs concurrency](figures/serving_throughput.png)
![Latency vs concurrency](figures/serving_latency.png)

**Batching is nearly free up to about 20 concurrent requests.**
- One request decodes at about 50 tokens/s.
- 20 concurrent requests reach 427 tokens/s, 10× the throughput, while p50 latency grows only from 0.88 s
  to 1.42 s.
- Decoding a 1B model is limited by memory bandwidth: each step reads all the weights once, whatever the
  batch size. Adding sequences to the batch therefore costs little until compute becomes the limit.

**Past 20 the gains shrink.**
- Going from 20 to 50 requests raises throughput by only 1.6×, and p50 latency rises 50%.
- The p95 latency of ~2–5 s comes from the long tail: a few questions generate up to 256 tokens.
- The whole sweep ran without errors, queueing or preemption. At 50 concurrent requests the KV cache was
  only 8% full (see section 3 for why).

**One measurement pitfall.**
- The first benchmark run used `http://localhost:8000` from Windows. It showed a constant TTFT of about
  2.2 s and throughput about 3× lower.
- The cause: Windows resolves `localhost` to IPv6 `::1` first, and WSL2's port forwarding accepts only
  IPv4. Every new connection waits about 2.1 s before falling back to 127.0.0.1. A trivial request took
  2.1 s via `localhost` and 0.02 s via `127.0.0.1`.
- All scripts now default to `127.0.0.1`. The invalid run is kept as
  `bench/results/invalid_localhost_ipv6_util0.75_len4096_seqs64.json`.
- The correctness run above also used `localhost`. That inflated its wall time (2.1 min for 304 questions)
  but has no effect on accuracy.

## 3. KV cache and paging experiments

### Background: PagedAttention

- Every token in flight needs its keys and values cached in every layer. For Llama 3.2 1B that is
  16 layers × 8 KV heads × 64 dimensions × 2 (K and V) × 2 bytes = **32 KiB per token**.
- vLLM does not reserve one contiguous `max_model_len` slab per request. It splits the KV cache into
  fixed-size **blocks of 16 tokens (512 KiB each)** and hands them out on demand as a sequence grows,
  much as an operating system pages memory.
- At startup vLLM sizes the pool as: `gpu_memory_utilization × total GPU memory − weights −
  activation peak − CUDA graphs − memory used by other processes`. The KV pool gets whatever is left.
- A request waits in the queue when there are not enough free blocks for its prompt.
- If running sequences need a new block while the pool is full, the scheduler **preempts** one of them:
  it frees that sequence's blocks and recomputes the sequence later.
- With **prefix caching**, blocks are content-hashed, so requests that start with the same tokens share
  the same physical blocks.

### Results

Each config was started fresh and benchmarked at 10 and 50 concurrent requests (40 and 200 requests).
The first five columns come from the startup log; the rest come from `/metrics` during the run.

| Config (util / max-len / max-seqs) | KV memory | KV tokens | Blocks | vLLM "max concurrency" at max-len | c=50 req/s | c=50 p50 / p95 | c=50 TTFT p50 | Max running / waiting | Peak KV use | Preemptions |
|---|---|---|---|---|---|---|---|---|---|---|
| 0.60 / 4096 / 64 | 1.07 GiB | 34,992 | 2,187 | 8.5× | 15.09 | 2.32 / 5.88 s | 0.27 s | 50 / 0 | 11.9% | 0 |
| **0.75 / 4096 / 64** (baseline) | 1.97 GiB | 64,480 | 4,030 | 15.7× | 16.34 | 2.15 / 5.33 s | 0.25 s | 50 / 0 | 6.4% | 0 |
| 0.83 / 4096 / 64 (largest that fits) | 2.45 GiB | 80,208 | 5,013 | 19.6× | 15.47 | 2.24 / 5.77 s | 0.27 s | 50 / 0 | 5.2% | 0 |
| 0.90 / 4096 / 64 | — | — | — | — | fails at startup: only 5.04 of the requested 5.4 GiB is free | | | | | |
| 0.75 / **2048** / 64 | 1.97 GiB | 64,480 | 4,030 | 31.5× | 15.64 | 2.26 / 5.75 s | 0.27 s | 50 / 0 | 6.5% | 0 |
| 0.75 / **8192** / 64 | 1.97 GiB | 64,480 | 4,030 | 7.9× | 16.16 | 2.15 / 5.44 s | 0.25 s | 50 / 0 | 6.4% | 0 |
| 0.75 / 4096 / **8** | 1.98 GiB | 64,752 | 4,047 | 15.8× | **5.24** | **9.08 / 10.91 s** | **7.97 s** | **8 / 42** | 2.8% | 0 |
| 0.75 / 4096 / **128** | 1.86 GiB | 60,960 | 3,810 | 14.9× | 16.08 | 2.15 / 5.47 s | 0.25 s | 50 / 0 | 6.7% | 0 |
| 0.60 / 4096 / 64, **no prefix cache** | 1.07 GiB | 34,992 | 2,187 | 8.5× | **3.31** | **13.1 / 22.8 s** | **7.17 s** | **29 / 43** | **98%** | **2** |
| 0.75 / 4096 / 64, **256 blocks**, no prefix cache | 4,096 tokens (forced) | 4,096 | 256 | 1.0× | **1.78** | **27.6 / 29.8 s** | **26.4 s** | **3 / 47** | 92% | 0 |

At 10 concurrent requests, all configs except the last three ran 4.6–6.4 req/s with no queueing. Full
numbers are in `bench/results/kv_experiments.json`.

### What the numbers show

1. **`--gpu-memory-utilization` sets the size of the block pool, and nothing else.**
   - Weights (2.35 GiB) and CUDA graphs (~0.25 GiB) are fixed, so each extra 0.15 of utilization
     (0.9 GB) adds about 0.9 GiB of KV: 2,187 → 4,030 → 5,013 blocks.
   - 1.97 GiB / 32 KiB per token = 64.5k tokens, which matches the logged 64,480.
   - On Windows the ceiling is about 0.83. The desktop holds ~1 GB of the GPU, and vLLM refuses to start
     if the requested share is not free (0.90 failed).
   - The KV size also depends on what else is using the GPU at startup. The very first launch of the
     baseline config got 1.6 GiB (52,352 tokens) rather than 1.97 GiB, presumably because other Windows
     processes held more GPU memory at that moment.
2. **`--max-model-len` does not change the pool.**
   - All three lengths get the same 4,030 blocks.
   - It changes only the longest request that is accepted, and therefore the worst case vLLM prints
     ("15.7× at 4,096 tokens", which is 64,480 / 4,096).
   - Because blocks are allocated on demand, a 1.2k-token request uses about 77 blocks whether the limit
     is 2,048 or 8,192. Throughput is the same within noise.
   - This is the main difference from pre-allocating systems, which would reserve `max_model_len` slots
     per request and fit half as many requests at 8,192.
3. **`--max-num-seqs` limits the batch before memory does.**
   - With 8 sequences allowed, at most 8 run and the rest queue (42 waiting at c=50). Throughput is stuck
     at 5.2 req/s, and TTFT jumps to 8 s because requests wait in the queue, not on the GPU.
   - Raising it from 64 to 128 changes nothing at these loads. It costs some KV memory, though (1.97 →
     1.86 GiB), because vLLM captures CUDA graphs for larger batch sizes (0.43 GiB of graphs instead of
     0.25 GiB).
4. **Prefix caching is why the KV cache stays almost empty.**
   - 1,138 of a prompt's ~1,183 tokens are the same schema system prompt. Its ~71 full blocks are stored
     once and shared by every request.
   - Each request then adds only about 4–6 private blocks: the end of its prompt plus about 40 output
     tokens.
   - So 50 concurrent requests need about 71 + 50 × 5 ≈ 320 blocks, which is 8% of 4,030. That matches
     the measured 6–8%. Without sharing they would need 50 × 77 = 3,850 blocks.
5. **With prefix caching off, the pool runs out, so requests queue and get preempted.**
   - At util 0.60 without prefix caching, each request needs its own ~77 blocks. 2,187 / 77 ≈ 28 requests
     fit, and the server peaked at **29 running with 43 waiting, KV 98% full and 2 preemptions**.
   - The preemptions happened when running sequences needed one more block for decoding and none were
     free.
   - Throughput fell from 15.1 to 3.3 req/s, and p95 latency rose from 5.9 s to 22.8 s.
   - Forcing the pool down to 256 blocks shows the same effect in its simplest form: 256 / 77 = 3 requests
     fit, and exactly 3 ran while the other 47 queued. TTFT became 26 s, made up almost entirely of
     waiting for blocks.

## Recommended config for this GPU

```
serve/launch_vllm.sh 0.75 2048 64      # prefix caching on (default)
```

- **`--gpu-memory-utilization 0.75`** leaves ~0.5 GB of headroom below the ~0.84 hard limit. That margin
  absorbs other GPU users on Windows, such as a browser. The 4,000 blocks are far more than this workload
  uses. Going to 0.83 brings no measurable throughput gain.
- **`--max-model-len 2048`.** Prompts are ~1.2k tokens and answers at most 256, so 2,048 covers every
  request. It also rejects runaway inputs early. It costs nothing, because the pool is the same.
- **`--max-num-seqs 64`.** This is above the ~20–50 concurrent requests at which throughput levels off,
  and larger values only spend memory on CUDA graphs.
- **Keep prefix caching on.** For this workload it cuts KV use about 10× and is the main reason a 6 GB
  GPU can run 50 concurrent requests without queueing.
- **Expected performance:** about 16 req/s (640 output tokens/s) at 50 concurrent requests, with p50
  latency of ~2.1 s and p50 TTFT of ~0.25 s. One user sees ~0.9 s per query.

## Scaling to a bigger GPU or model

- **Bigger GPU, same model.** On a 24 GB GPU at util 0.9, about 19 GiB is left for KV after the 2.35 GiB of
  weights. That is ~620k tokens, about 10× this laptop.
  - This workload is not limited by KV memory, though. Throughput is limited by decode compute and
    bandwidth, so the gain would come mostly from the faster GPU.
  - Raise `--max-num-seqs` to 256 or more, so the scheduler can batch more requests together.
- **Bigger model.** For Llama 3.2 3B in bf16, the weights alone are ~6.4 GB, so it does not fit on this
  6 GB GPU. Options:
  - quantize it (AWQ or GPTQ, ~2 GB, with a LoRA trained to match)
  - use a GPU with at least 12 GB
  - A 3B model needs ~112 KiB of KV per token (28 layers × 8 KV heads × 128 dims × 2 × 2 bytes), 3.5× the
    1B model. At the same memory budget the block pool shrinks to under a third. Shared-prefix caching
    and a modest `--max-model-len` then matter more.
  - 8B-class models need a 24 GB+ GPU or tensor parallelism (`--tensor-parallel-size`).
- **Many adapters.** `--max-loras` / `--max-lora-rank` let one base model serve several fine-tunes at once,
  for example one per database. Each active adapter slot reserves GPU memory, which comes out of the KV
  pool.
- **Workload shape matters more than any flag here.** The schema prompt dominates every request. Keeping
  it byte-identical across requests (fixed system prompt, pinned date) is what makes prefix caching
  effective. A deployment that puts per-user text *before* the schema would lose most of the sharing.

## Reproduce

```powershell
wsl -d Ubuntu-24.04 -e bash /mnt/c/<repo>/serve/setup_wsl.sh            # once
wsl -d Ubuntu-24.04 -e bash /mnt/c/<repo>/serve/launch_vllm.sh 0.75 4096 64
.\.venv\Scripts\python.exe scripts\05_evaluate.py --name vllm_finetuned --backend vllm --served-model airportdb
.\.venv\Scripts\python.exe bench\bench_concurrency.py --levels 1 5 10 20 50 --tag concurrency_util0.75_len4096_seqs64
.\.venv\Scripts\python.exe bench\run_kv_experiments.py      # restarts the server per config (~3 min each)
.\.venv\Scripts\python.exe bench\plot_bench.py
wsl -d Ubuntu-24.04 -e bash /mnt/c/<repo>/serve/stop_vllm.sh
```

Note: if the laptop sleeps during a run, the measurements are wrong. A suspended level 1 once recorded
78 minutes of wall time for 40 requests. Rerun any level whose wall time looks implausible.
