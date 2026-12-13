"""Stage 4: QLoRA fine-tuning of Llama 3.2 1B Instruct on airportdb text-to-SQL pairs.

  python scripts/04_train.py --config configs/train_1b.json

Unsloth + TRL SFTTrainer, loss on the SQL answer only, validation loss every eval_steps,
best checkpoint kept (early stopping on eval_loss). Everything is logged to MLflow (mlruns/).
Run it in the background and redirect output to logs/train_<timestamp>.log.
"""

from __future__ import annotations

# Unsloth must be imported before transformers/trl so its patches apply.
import unsloth  # noqa: F401  isort: skip
from unsloth import FastLanguageModel  # isort: skip
from unsloth.chat_templates import train_on_responses_only  # isort: skip

import argparse
import importlib.metadata as md
import json
import os
import platform
import time
from pathlib import Path

import mlflow
import torch
from datasets import Dataset
from transformers import EarlyStoppingCallback, set_seed
from trl import SFTConfig, SFTTrainer

from common import ROOT
from prompting import DATE_STRING, SYSTEM_PROMPT, render

LIBS = ["torch", "transformers", "trl", "peft", "unsloth", "unsloth_zoo", "bitsandbytes", "datasets",
        "accelerate", "mlflow", "triton-windows", "triton"]


def lib_versions() -> dict:
    out = {}
    for lib in LIBS:
        try:
            out[lib] = md.version(lib)
        except md.PackageNotFoundError:
            pass
    return out


def load_split(name: str) -> list[dict]:
    with open(ROOT / "data" / "processed" / f"{name}.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/train_1b.json")
    ap.add_argument("--max-steps", type=int, default=-1, help="debug: stop after N steps")
    args = ap.parse_args()
    cfg = json.loads((ROOT / args.config).read_text(encoding="utf-8"))
    if args.max_steps > 0:  # debug runs stay visible in MLflow but never overwrite the real adapter
        cfg["run_name"] += "-debug"
        cfg["output_dir"] += "-debug"
    set_seed(cfg["seed"])
    out_dir = ROOT / cfg["output_dir"]
    ckpt_dir = out_dir / "checkpoints"

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=cfg["base_model"], max_seq_length=cfg["max_seq_length"],
        load_in_4bit=cfg["load_in_4bit"], dtype=None,
        use_exact_model_name=True)  # quantize the exact base weights on load (no swap to a pre-quantized repo)
    model = FastLanguageModel.get_peft_model(
        model, r=cfg["lora_r"], lora_alpha=cfg["lora_alpha"], lora_dropout=cfg["lora_dropout"],
        target_modules=cfg["target_modules"], bias="none",
        use_gradient_checkpointing="unsloth" if cfg.get("gradient_checkpointing") == "unsloth" else True,
        random_state=cfg["seed"])

    train_rows, val_rows = load_split("train"), load_split("val")
    to_ds = lambda rows: Dataset.from_list([{"text": render(tokenizer, r["question"], r["sql"])} for r in rows])
    train_ds, val_ds = to_ds(train_rows), to_ds(val_rows)
    lengths = [len(tokenizer(t)["input_ids"]) for t in train_ds["text"]]
    print(f"train {len(train_ds)}  val {len(val_ds)}  tokens/example max {max(lengths)} "
          f"mean {sum(lengths) / len(lengths):.0f}", flush=True)
    assert max(lengths) <= cfg["max_seq_length"], "an example exceeds max_seq_length"

    bf16 = torch.cuda.is_bf16_supported()
    sft_cfg = SFTConfig(
        output_dir=str(ckpt_dir), run_name=cfg["run_name"], dataset_text_field="text",
        max_length=cfg["max_seq_length"], packing=False,
        num_train_epochs=cfg["num_train_epochs"], max_steps=args.max_steps,
        per_device_train_batch_size=cfg["per_device_train_batch_size"],
        per_device_eval_batch_size=cfg["per_device_eval_batch_size"],
        gradient_accumulation_steps=cfg["gradient_accumulation_steps"],
        learning_rate=cfg["learning_rate"], lr_scheduler_type=cfg["lr_scheduler_type"],
        warmup_ratio=cfg["warmup_ratio"], weight_decay=cfg["weight_decay"], optim=cfg["optim"],
        bf16=bf16, fp16=not bf16, logging_steps=cfg["logging_steps"],
        eval_strategy="steps", eval_steps=cfg["eval_steps"],
        save_strategy="steps", save_steps=cfg["save_steps"], save_total_limit=3,
        load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
        report_to=["mlflow"], seed=cfg["seed"], data_seed=cfg["seed"], dataloader_num_workers=0)
    trainer = SFTTrainer(model=model, processing_class=tokenizer, train_dataset=train_ds, eval_dataset=val_ds,
                         args=sft_cfg,
                         callbacks=[EarlyStoppingCallback(early_stopping_patience=cfg["early_stopping_patience"])])
    trainer = train_on_responses_only(
        trainer, instruction_part="<|start_header_id|>user<|end_header_id|>\n\n",
        response_part="<|start_header_id|>assistant<|end_header_id|>\n\n")

    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    mlflow.set_experiment("airportdb-text2sql")
    with mlflow.start_run(run_name=cfg["run_name"]) as run:
        mlflow.log_params({f"cfg.{k}": (",".join(v) if isinstance(v, list) else v) for k, v in cfg.items()})
        mlflow.log_params({"data.train_pairs": len(train_ds), "data.val_pairs": len(val_ds),
                           "data.max_tokens": max(lengths), "prompt.date_string": DATE_STRING,
                           "env.python": platform.python_version(), "env.platform": platform.platform(),
                           "env.gpu": torch.cuda.get_device_name(0), "env.bf16": bf16,
                           **{f"lib.{k}": v for k, v in lib_versions().items()}})
        mlflow.log_text(SYSTEM_PROMPT, "prompt/system_prompt.txt")
        mlflow.log_dict(cfg, "config/train_config.json")
        trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
        mlflow.log_param("model.trainable_params", trainable)
        print(f"trainable params {trainable:,}  mlflow run {run.info.run_id}", flush=True)

        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        result = trainer.train()
        runtime = time.time() - t0

        out_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))
        summary = {
            "mlflow_run_id": run.info.run_id, "train_runtime_min": round(runtime / 60, 1),
            "global_steps": result.global_step, "final_train_loss": round(result.training_loss, 4),
            "best_eval_loss": trainer.state.best_metric, "best_checkpoint": trainer.state.best_model_checkpoint,
            "peak_gpu_mem_gb": round(torch.cuda.max_memory_reserved() / 1024**3, 2),
            "trainable_params": trainable, "libs": lib_versions(),
            "log_history": trainer.state.log_history,
        }
        (out_dir / "train_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        mlflow.log_metrics({"summary.train_runtime_min": summary["train_runtime_min"],
                            "summary.best_eval_loss": summary["best_eval_loss"],
                            "summary.peak_gpu_mem_gb": summary["peak_gpu_mem_gb"]})
        mlflow.log_artifact(str(out_dir / "train_summary.json"))
        mlflow.log_artifact(str(out_dir / "adapter_config.json"), "adapter")
        print(json.dumps({k: v for k, v in summary.items() if k != "log_history"}, indent=2), flush=True)


if __name__ == "__main__":
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    main()
