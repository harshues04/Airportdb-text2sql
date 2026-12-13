# airportdb text-to-SQL: fine-tuning Llama 3.2 1B with QLoRA

This project fine-tunes `meta-llama/Llama-3.2-1B-Instruct` to turn English questions about the
[airportdb](https://dev.mysql.com/doc/airportdb/en/) MySQL sample database into SQL. It evaluates the
model the way Spider and BIRD do (execution accuracy on unseen query patterns) and serves it with vLLM.
Everything runs on a laptop GPU with 6 GB of memory.

| Test set (304 questions, 15 unseen query families) | Base 1B | Fine-tuned |
|---|---|---|
| Execution accuracy | 9.2% | **28.9%** |
| Valid-SQL rate | 47.0% | 69.7% |
| Exact match | 0.0% | 18.1% |
| Served by vLLM (same adapter, temperature 0) | | 28.6% |

Further reading:
- [reports/EVAL_REPORT.md](reports/EVAL_REPORT.md): breakdowns by tier, error type and family
- [reports/MODEL_CARD.md](reports/MODEL_CARD.md): model card
- [reports/SERVING_REPORT.md](reports/SERVING_REPORT.md): vLLM throughput, latency and KV cache results
- [reports/SPLIT_REPORT.md](reports/SPLIT_REPORT.md): how the data was split

## Requirements

- Windows 10/11 with an NVIDIA GPU with at least 6 GB of memory and a recent driver. Developed on an RTX
  3050 Laptop GPU with 16 GB RAM and driver 576.52.
- Python 3.12, available as `py -3.12`.
- MySQL 8+ with the [airportdb sample database](https://dev.mysql.com/doc/airportdb/en/airportdb-installation.html)
  loaded on `localhost:3306`.
- A **read-only** MySQL user named `sql_reader` with `SELECT` on `airportdb`. The scripts read its password
  from the `AIRPORTDB_PASSWORD` environment variable and never store it.

  ```sql
  CREATE USER 'sql_reader'@'localhost' IDENTIFIED BY '...';
  GRANT SELECT ON airportdb.* TO 'sql_reader'@'localhost';
  ```

- For Stage 7 only: WSL2 with Ubuntu 24.04. vLLM does not run on native Windows.

## Reproduce stages 1–6 (one command)

```powershell
$env:AIRPORTDB_PASSWORD = "<sql_reader password>"
.\reproduce.ps1
```

This creates `.venv` and installs the pinned `requirements.txt` (PyTorch cu128 wheels). It then runs the
whole pipeline and logs every step to `logs\reproduce_<timestamp>.log`. The run takes about 2.5–3 hours
on the RTX 3050, mostly for training and evaluating the base model. Seeds are fixed (3407). Small
numeric differences across GPUs or driver versions can still change a few greedy decodes.

| Step | Script | Output |
|---|---|---|
| download base model | `scripts/00_download_model.py` | Hugging Face cache (`unsloth/Llama-3.2-1B-Instruct`, an ungated mirror of the Meta weights) |
| 1. schema | `scripts/01_extract_schema.py` | `data/raw/` (DDL, keys, row counts, samples, compact prompt schema); hand-written notes in `data/raw/schema_notes.md` |
| 2. dataset | `scripts/02_generate_pairs.py` | `data/processed/pairs.jsonl`, `rejected.jsonl`: every pair is executed and kept only if its result is non-empty |
| 3. split | `scripts/03_split.py` | `train/val/test.jsonl`, split by template family; `reports/SPLIT_REPORT.md` |
| 4. train | `scripts/04_train.py --config configs/train_1b.json` | LoRA adapter in `models/llama32-1b-airportdb-lora/`; MLflow run in `mlruns/` |
| 5. evaluate | `scripts/05_evaluate.py --name base` and `--name finetuned --adapter ...` | `eval/*_predictions.jsonl`, `eval/*_metrics.json`; MLflow runs |
| 6. report | `scripts/06_make_report.py` | `reports/EVAL_REPORT.md`, `reports/figures/loss_curve.png` |

To browse the experiment history:

```powershell
$env:MLFLOW_ALLOW_FILE_STORE = "true"
.\.venv\Scripts\mlflow ui --backend-store-uri .\mlruns
```

You can run each script on its own. Training and full evaluation take a long time, so start them in the
background and watch the log, for example:

```powershell
Start-Process -NoNewWindow .\.venv\Scripts\python.exe "scripts\04_train.py --config configs\train_1b.json" -RedirectStandardOutput logs\train.log
```

## Stage 7: serve with vLLM in WSL2

vLLM runs in its own venv inside WSL, so it cannot break the training environment. The pinned version
is vLLM 0.19.1 (PyTorch 2.10, CUDA 12.8). Newer vLLM releases need CUDA 13, which needs NVIDIA driver
580 or newer.

1. One-time setup. This step creates `~/venvs/vllm` and copies the base model and adapter into the WSL
   filesystem. Run it after stages 1–4.

   ```powershell
   wsl -d Ubuntu-24.04 -e bash /mnt/c/<path-to-repo>/serve/setup_wsl.sh
   ```

2. Start the server. It runs in the background, writes its log to `logs/vllm_<ts>_...log`, and serves the
   adapter as model `airportdb`.

   ```powershell
   wsl -d Ubuntu-24.04 -e bash /mnt/c/<path-to-repo>/serve/launch_vllm.sh 0.75 4096 64
   ```

   The three arguments are `--gpu-memory-utilization`, `--max-model-len` and `--max-num-seqs`. The server
   is ready when the log shows `Application startup complete`.

3. Run the checks from Windows. Use `127.0.0.1`, not `localhost`: Windows tries IPv6 first, and WSL2
   forwards only IPv4, which adds about 2 s to every request.

   ```powershell
   .\.venv\Scripts\python.exe scripts\05_evaluate.py --name vllm_finetuned --backend vllm --served-model airportdb
   .\.venv\Scripts\python.exe bench\bench_concurrency.py --levels 1 5 10 20 50 --tag concurrency_util0.75_len4096_seqs64
   .\.venv\Scripts\python.exe bench\run_kv_experiments.py   # restarts the server for each config
   .\.venv\Scripts\python.exe bench\plot_bench.py
   ```

4. Stop the server:

   ```powershell
   wsl -d Ubuntu-24.04 -e bash /mnt/c/<path-to-repo>/serve/stop_vllm.sh
   ```

Example request (OpenAI-compatible API). In practice, send the full system prompt from
`scripts/prompting.py`, because the model was trained with the schema in the system turn:

```bash
curl http://127.0.0.1:8000/v1/chat/completions -H "Content-Type: application/json" -d '{
  "model": "airportdb", "temperature": 0, "max_tokens": 256,
  "messages": [{"role": "system", "content": "<SYSTEM_PROMPT>"}, {"role": "user", "content": "how many flights left on 2015-07-04?"}],
  "chat_template_kwargs": {"date_string": "26 Jul 2024"}}'
```

## Repository layout

```
configs/           training config (hyperparameters)
data/raw/          schema dump, prompt schema, schema notes
data/processed/    generated pairs, rejected pairs, train/val/test splits
scripts/           numbered pipeline scripts + shared modules (common, prompting, sql_eval, pair_templates)
eval/              per-question predictions and metrics (base, fine-tuned, vLLM)
reports/           EVAL_REPORT, MODEL_CARD, SERVING_REPORT, SPLIT_REPORT, figures
mlruns/            MLflow file store (training + evaluation runs)
serve/             WSL setup, vLLM launch/stop scripts, vLLM requirements
bench/             concurrency benchmark, KV cache experiment driver, raw results
models/, logs/     adapters/checkpoints and logs (git-ignored; recreated by the pipeline)
```

## Safety notes

- The database user is read-only. Every session sets `MAX_EXECUTION_TIME=10000` and `READ ONLY`. The
  evaluator runs only single `SELECT` or `WITH` statements.
- The password is read only from `AIRPORTDB_PASSWORD` and is never written to files or logs.
- All training data is synthetic and generated from the public airportdb sample database.
