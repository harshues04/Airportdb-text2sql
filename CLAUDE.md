# Project: airportdb Text-to-SQL Fine-Tuning

## Goal
Fine-tune a small, non-Chinese open-source LLM to turn natural-language questions into
correct MySQL queries for the **airportdb** sample database. Evaluate it the way industry and
academic benchmarks do (Spider/BIRD-style execution accuracy). The result must be
reproducible by someone else from this repo.

## Constraints (do not change without asking)
- **Models:** non-Chinese open-source only. Default: `meta-llama/Llama-3.2-1B-Instruct`.
  Stretch: `Llama-3.2-3B-Instruct` if it fits in memory. Never use Qwen, DeepSeek, Yi, GLM or other Chinese-origin models.
- **Python:** 3.12 (do not downgrade; if a package lacks 3.12 wheels, pin a newer version of that package).
- **Hardware:** Windows laptop, NVIDIA RTX 3050 Laptop GPU (6 GB VRAM), 16 GB RAM.
  Use 4-bit QLoRA, small batch sizes and gradient accumulation. If native Windows gives
  trouble with Unsloth/bitsandbytes, propose WSL2 before trying workarounds.
- **Training library:** Unsloth (Python library) + TRL `SFTTrainer`.
- **Data:** airportdb only. **Never** connect to or read real company data or documents.
- **Experiment tracking:** MLflow (local file store under `mlruns/`).
- **Serving (Stage 7 only):** vLLM, run inside **WSL2 (Ubuntu)** because vLLM does not support
  native Windows. Stages 1–6 may run on Windows or WSL2; Stage 7 must run in WSL2. Keep a
  separate Python venv for vLLM so it can't break the training environment.

## Database connection
- Engine: MySQL 26.10 (Community Server, local Windows service `MySQL2610`)
- Host: `localhost`  Port: `3306`  Database: `airportdb`
- User: `sql_reader`. Read the password from the `AIRPORTDB_PASSWORD` env var.
  Never hard-code it or write it to any file or log.
- Use a **read-only** user. Never run INSERT/UPDATE/DELETE/DDL.
- Some tables are very large (e.g. booking). Every query must have a timeout
  (e.g. `SET SESSION MAX_EXECUTION_TIME=10000`). Test on `LIMIT`ed queries first.

## Folder layout
```
data/raw/          schema dump, table/column descriptions
data/processed/    train.jsonl, val.jsonl, test.jsonl
scripts/           numbered pipeline scripts (01_extract_schema.py, 02_generate_pairs.py, ...)
models/            LoRA adapters + merged/GGUF exports (git-ignored)
eval/              predictions, per-question results
reports/           evaluation report, model card
mlruns/            MLflow tracking
serve/             vLLM launch scripts and configs (Stage 7)
bench/             load-test scripts and raw benchmark results (Stage 7)
logs/              training, eval and server logs
```

## Pipeline stages (stop and wait for my approval after EACH stage)
1. **Schema:** extract DDL, primary/foreign keys, row counts and sample values. Write short
   plain-English descriptions of each table and column to `data/raw/schema_notes.md`.
2. **Dataset:** generate question→SQL pairs across difficulty tiers:
   easy (single table, filters), medium (joins, GROUP BY, ORDER BY/LIMIT),
   hard (nested queries, multiple joins, date logic, HAVING). Target ~2,000 train,
   ~250 val and ~300 test pairs. Include paraphrases and realistic, messy user phrasing.
3. **Split:** split by **query template/pattern**, not by random row, so test patterns never appear in
   train. Report the tier distribution for each split.
4. **Train:** QLoRA (LoRA rank, alpha and target modules logged), prompt = schema + question
   → SQL only. Run training in the background, log to `logs/train_<timestamp>.log`, save
   checkpoints. Log all hyperparameters and losses to MLflow.
5. **Evaluate:** run base model and fine-tuned model on the same test set. Metrics:
   - **Execution accuracy** (primary): result sets match the gold result
     (order-insensitive unless the gold SQL has ORDER BY)
   - Valid-SQL rate (query parses and executes)
   - Exact-match rate (secondary)
   - Breakdown by difficulty tier and by error type (wrong table, wrong join,
     wrong filter, wrong aggregation, syntax)
6. **Package:** model card (`reports/MODEL_CARD.md`), evaluation report
   (`reports/EVAL_REPORT.md`), README with one-command reproduction steps, and an optional
   GGUF export for Ollama.
7. **Serve with vLLM (WSL2):** use the 1B model only (6 GB VRAM).
   - Serve base Llama 3.2 1B with the LoRA adapter loaded via `--enable-lora` / `--lora-modules`
     (no merge needed), behind vLLM's OpenAI-compatible API. Run the server in the background
     and log to `logs/vllm_<timestamp>.log`.
   - **Correctness:** re-run the Stage 5 test set through the server and confirm execution
     accuracy matches Stage 5 (within ~1 point). Investigate any gap (e.g. prompt template or
     sampling differences). Use temperature 0.
   - **Concurrency benchmark:** send 1, 5, 10, 20 (and 50 if stable) concurrent requests using
     test-set questions. Record throughput (req/s, output tokens/s), latency p50/p95, and
     time-to-first-token.
   - **KV cache / paging experiments:** vary `--gpu-memory-utilization` (e.g. 0.6, 0.75, 0.9),
     `--max-model-len` and `--max-num-seqs`. For each, record the KV cache size/blocks vLLM
     reports at startup, max concurrency reached, and when requests start queueing or are
     preempted. Explain the results in terms of PagedAttention (KV cache split into fixed-size
     blocks, allocated on demand).
   - Write `reports/SERVING_REPORT.md` with: setup, tables/plots of throughput and latency vs
     concurrency, the KV cache experiments, a recommended config for this GPU, and notes on
     how it would scale to a bigger GPU or model.

## Hard rules
- **Every** SQL pair in the dataset must execute successfully and return a non-empty
  result. Discard and log any that don't (`data/processed/rejected.jsonl`).
- No overlap between test and train: no identical SQL and no shared templates.
- Fix random seeds; record library versions in `requirements.txt` (pinned).
- Long-running jobs (training, full eval) run in the background with log files. Never
  block on them, and check progress by reading the log.
- Ask before installing system-level software, changing CUDA/drivers or deleting files.
- After each stage, give me a short summary: what was done, key numbers, anything suspicious.

## Definition of done
- `reports/EVAL_REPORT.md` shows base vs fine-tuned execution accuracy with tier and error breakdowns
- MLflow has the full run history
- Model card covers: base model, data, training setup, metrics, limitations
- A fresh clone + README steps reproduces the dataset, training and evaluation
- `reports/SERVING_REPORT.md` shows vLLM serving the fine-tuned model with accuracy matching
  Stage 5, plus concurrency and KV cache results
