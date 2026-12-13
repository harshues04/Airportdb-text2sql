# Model card: Llama 3.2 1B Instruct + airportdb text-to-SQL LoRA

A LoRA adapter that turns English questions about the **airportdb** MySQL sample database into a single
MySQL `SELECT` statement. It is a small research and teaching model. It is not meant to answer
questions about any other database.

| | |
|---|---|
| Base model | `meta-llama/Llama-3.2-1B-Instruct`, loaded from the ungated mirror `unsloth/Llama-3.2-1B-Instruct` (same weights) |
| License | Llama 3.2 Community License (inherited from the base model) |
| Adapter | LoRA r=16, alpha=32, dropout 0, on q/k/v/o/gate/up/down projections; 11.3M trainable parameters (~0.9% of the base); 43 MB |
| Output | One MySQL `SELECT` (or `WITH`) statement, no explanation, no markdown |
| Location | `models/llama32-1b-airportdb-lora/` (git-ignored; rebuilt by `reproduce.ps1`) |
| Training run | MLflow `5fca13a123a941b9bbb699b6556ebc8c`, experiment `airportdb-text2sql`, store `mlruns/` |

## Intended use

- **In scope:** single-turn questions about airportdb (flights, schedules, bookings, passengers, airports,
  airlines, airplanes, employees and weather) run against a read-only database user with a query timeout.
- **Out of scope:** other schemas, writes or DDL, multi-statement scripts, and any setting where a wrong
  answer could be acted on without a human checking it. At 29% execution accuracy on unseen query
  patterns, **most generated queries are wrong**. Treat outputs as drafts to review.

## Prompt format

Llama 3.2 chat template with the date line pinned to `26 Jul 2024`:

- **System turn:** a short instruction (translate to one MySQL SELECT, no markdown, backtick the
  reserved columns `from`/`to`) followed by the compact schema in `data/raw/prompt_schema.txt`. The schema
  covers 12 non-empty tables with types, keys and short value hints (for example the German weather and
  department values, and the passenger sex codes `m`/`w`).
- **User turn:** the question.
- **Assistant turn:** the SQL.

The exact code is in `scripts/prompting.py`. Use greedy decoding (temperature 0). If the prompt differs
from this one (a different date line, a missing schema), expect worse results.

## Training data

All data is synthetic and generated from the airportdb sample database only. No other data was used.

- 175 hand-written question/SQL templates in 115 families, over three difficulty tiers:
  - **easy:** single table with filters
  - **medium:** joins, GROUP BY, ORDER BY/LIMIT
  - **hard:** subqueries, multiple joins, date logic, HAVING
- Slots are filled with real values sampled from the database. Questions are paraphrased, and about half
  get "messy" noise: typos, abbreviations, filler words, lower case or no punctuation. Entity names are
  never altered.
- Every pair was executed. A pair was kept only if it returned a non-empty, non-degenerate result,
  with no ties at a `LIMIT` cutoff and at most 5,000 rows.
  - Kept: 2,609 pairs.
  - Rejected: 400 pairs (13%), logged in `data/processed/rejected.jsonl`.
- The data is split **by template family**, so validation and test patterns never appear in training.
  There are 0 shared families, templates, SQL strings or SQL skeletons between splits.

| Split | Easy | Medium | Hard | Total | Families |
|---|---|---|---|---|---|
| train | 600 | 823 | 633 | 2,056 | 86 |
| val | 75 | 100 | 74 | 249 | 14 |
| test | 93 | 120 | 91 | 304 | 15 |

## Training setup

- **Method:** QLoRA with Unsloth and TRL `SFTTrainer`. The base is in 4-bit NF4 and the LoRA weights in
  bf16. Loss is computed on the SQL (assistant) tokens only.
- **Optimizer and schedule:**
  - adamw_8bit, learning rate 2e-4, cosine schedule with 5% warmup, weight decay 0.01
  - batch 4 × gradient accumulation 4 = effective batch 16
  - max sequence length 2,048; seed 3407
- **Early stopping:**
  - Validation loss was evaluated every 25 steps, with patience 4.
  - Training stopped at step 175 of 387 (about 1.4 epochs).
  - The best checkpoint (step 75, validation loss 0.206) was kept as the final adapter.
- **Cost:** 74.6 minutes on an RTX 3050 Laptop GPU (6 GB), with 3.15 GB peak GPU memory. Standard gradient
  checkpointing was used because Unsloth's CPU-offload variant paged to disk on this 16 GB laptop.
- **Libraries:** torch 2.10.0+cu128, transformers 5.17.0, trl 1.15.0, peft 0.22.0, unsloth 2026.11.13,
  bitsandbytes 0.50.2. Everything is pinned in `requirements.txt`.

Training loss fell to about 0.01. Validation loss bottomed out at step 75 and then rose. Because the
validation families are unseen, this means the model starts memorizing the training templates after
about 0.6 epoch.

## Evaluation

The test set has 304 questions from 15 template families never seen in training. The same prompt and
greedy decoding were used for both models. Full details are in `reports/EVAL_REPORT.md`.

| Metric | Base 1B | Fine-tuned |
|---|---|---|
| **Execution accuracy** | 9.2% | **28.9%** |
| Valid-SQL rate | 47.0% | 69.7% |
| Exact match (normalized) | 0.0% | 18.1% |
| Easy / medium / hard execution accuracy | 25.8 / 3.3 / 0.0% | 66.7 / 11.7 / 13.2% |

How the metrics are scored:

- **Execution accuracy:** gold and predicted SQL both run on airportdb, and the result sets are compared
  as multisets. Order matters only if the gold SQL has ORDER BY. Values are rounded to 4 decimals, and
  columns may appear in any order.
- **Exact match:** sqlglot-normalized SQL is compared.

The most common fine-tuned errors:

- querying the wrong table, for example `flight` instead of `flightschedule`: 92
- referencing columns that do not exist (schema hallucination): 83
- getting the aggregation wrong: 17

## Limitations

- **Generalization is narrow.** The model is strong on patterns close to its training templates (date
  counts, daily weather aggregates: above 95%). It scores 0% on 9 of the 15 unseen families, for example
  latitude/longitude ranges, "compare to entity X" and passenger monthly activity.
- **Schema hallucination remains common.** For example, it uses `airport.latitude`, which actually lives
  in `airport_geo`, and it confuses `flight` with `flightschedule`.
- **Synthetic questions.** Real users phrase things in more varied ways than the templates and noise
  generator do.
- **Execution accuracy is imperfect.** It can accept a wrong query that happens to return the same rows
  (no test-suite databases were used). It can also reject a reasonable query that formats a value
  differently.
- **Single database.** The model is trained for airportdb's schema and conventions. It has not learned
  general text-to-SQL.
- **Safety.** Only run generated SQL as a read-only user with a statement timeout. The evaluation harness
  also refuses anything that is not a single `SELECT` or `WITH` statement.

## Serving

The adapter can be served with vLLM without merging: `--enable-lora --lora-modules airportdb=<adapter dir>`.
See `reports/SERVING_REPORT.md` and `serve/`.
