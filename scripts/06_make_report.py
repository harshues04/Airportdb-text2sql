"""Stage 6: build reports/EVAL_REPORT.md (and a loss-curve figure) from eval/ and training outputs.

  python scripts/06_make_report.py
"""

from __future__ import annotations

import json
import random
from collections import Counter

from common import ROOT, SEED

EVAL, REPORTS = ROOT / "eval", ROOT / "reports"
TIERS = ["easy", "medium", "hard"]
ERRORS = ["syntax", "unknown_column", "wrong_table", "wrong_join", "wrong_filter", "wrong_aggregation", "timeout",
          "no_sql", "unsafe", "other"]


def load(name):
    m = json.loads((EVAL / f"{name}_metrics.json").read_text(encoding="utf-8"))
    p = [json.loads(l) for l in open(EVAL / f"{name}_predictions.jsonl", encoding="utf-8")]
    return m, p


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def loss_plot(summary) -> str | None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    hist = summary["log_history"]
    tr = [(h["step"], h["loss"]) for h in hist if "loss" in h]
    ev = [(h["step"], h["eval_loss"]) for h in hist if "eval_loss" in h]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(*zip(*tr), label="train loss", color="#3b6ea5")
    ax.plot(*zip(*ev), label="validation loss", color="#d1762f", marker="o", markersize=3)
    ax.set_xlabel("optimizer step")
    ax.set_ylabel("loss (SQL tokens only)")
    ax.set_title("QLoRA fine-tuning, Llama 3.2 1B Instruct")
    ax.grid(alpha=0.3)
    ax.legend()
    (REPORTS / "figures").mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(REPORTS / "figures" / "loss_curve.png", dpi=130)
    return "figures/loss_curve.png"


def main() -> None:
    base_m, base_p = load("base")
    ft_m, ft_p = load("finetuned")
    cfg = json.loads((ROOT / "configs" / "train_1b.json").read_text())
    summary = json.loads((ROOT / cfg["output_dir"] / "train_summary.json").read_text())
    split = json.loads((ROOT / "data" / "processed" / "split_manifest.json").read_text())
    test_tiers = Counter(p["tier"] for p in ft_p)
    fig = loss_plot(summary)

    L = ["# Evaluation report: airportdb text-to-SQL", "",
         f"Base model `{cfg['base_model']}` vs. the same model with the QLoRA adapter from Stage 4, "
         f"scored on the held-out test set ({ft_m['n']} questions: "
         + ", ".join(f"{test_tiers[t]} {t}" for t in TIERS) + ").", "",
         "## Headline", "",
         "| Metric | Base | Fine-tuned | Change |", "|---|---|---|---|"]
    for key, label in (("execution_accuracy", "**Execution accuracy** (primary)"),
                       ("execution_accuracy_extra_cols_ok", "Execution accuracy, extra columns allowed"),
                       ("valid_sql_rate", "Valid-SQL rate (parses and executes)"),
                       ("exact_match_rate", "Exact match (normalized SQL)")):
        d = ft_m[key] - base_m[key]
        L.append(f"| {label} | {pct(base_m[key])} | {pct(ft_m[key])} | {'+' if d >= 0 else ''}{100 * d:.1f} pts |")
    L += ["", "## By difficulty tier", "",
          "| Tier | n | Base exec. acc. | Fine-tuned exec. acc. | Base valid SQL | Fine-tuned valid SQL |",
          "|---|---|---|---|---|---|"]
    for t in TIERS:
        b, f = base_m["by_tier"][t], ft_m["by_tier"][t]
        L.append(f"| {t} | {f['n']} | {pct(b['execution_accuracy'])} | {pct(f['execution_accuracy'])} | "
                 f"{pct(b['valid_sql_rate'])} | {pct(f['valid_sql_rate'])} |")

    L += ["", "## Error types (wrong answers only)", "",
          "Each wrong prediction gets the first matching category, checked in this order: did not execute "
          "(`syntax`; `unknown_column` = references a column that does not exist, i.e. schema hallucination; "
          "`wrong_table` also covers non-existent tables; `timeout`), then for queries that ran: different set of "
          "tables, different join conditions, different aggregation or GROUP BY, different filter columns or "
          "values, anything else (`other`, e.g. wrong output columns).", "",
          "| Error type | Base | Fine-tuned |", "|---|---|---|"]
    for e in ERRORS:
        b, f = base_m["error_types"].get(e, 0), ft_m["error_types"].get(e, 0)
        if b or f:
            L.append(f"| {e} | {b} | {f} |")
    L.append(f"| **total wrong** | {sum(base_m['error_types'].values())} | {sum(ft_m['error_types'].values())} |")
    L += ["", "Fine-tuned errors by tier:", "", "| Tier | " + " | ".join(ERRORS) + " |",
          "|---|" + "---|" * len(ERRORS)]
    for t in TIERS:
        c = ft_m["error_types_by_tier"].get(t, {})
        L.append(f"| {t} | " + " | ".join(str(c.get(e, 0)) for e in ERRORS) + " |")

    fam_ns = [f["n"] for f in ft_m["by_family"].values()]
    L += ["", "## By test family (unseen query patterns)", "",
          "Each family is a query pattern that never appears in training. Scores move in large steps "
          f"because each family has only {min(fam_ns)}–{max(fam_ns)} questions.", "",
          "| Tier | Family | n | Base | Fine-tuned |", "|---|---|---|---|---|"]
    fams = sorted(ft_m["by_family"].items(), key=lambda kv: (TIERS.index(kv[1]["tier"]), kv[0]))
    for fam, f in fams:
        b = base_m["by_family"][fam]
        L.append(f"| {f['tier']} | {fam} | {f['n']} | {pct(b['execution_accuracy'])} | {pct(f['execution_accuracy'])} |")

    rng = random.Random(SEED)
    wrong = [p for p in ft_p if not p["correct"]]
    right = [p for p in ft_p if p["correct"]]
    L += ["", "## Example fine-tuned predictions", ""]
    for title, sample in (("Wrong", rng.sample(wrong, min(5, len(wrong)))),
                          ("Correct", rng.sample(right, min(3, len(right))))):
        L += [f"### {title}", ""]
        for p in sample:
            L += [f"**{p['tier']} / {p['family']}** — {p['question']}", "",
                  f"- gold: `{p['gold_sql']}`", f"- predicted: `{p['pred_sql']}`"]
            if not p["correct"]:
                L.append(f"- error type: {p['error_type']}" + (f" ({p['exec_error']})" if p["exec_error"] else ""))
            L.append("")

    L += ["## Training run", "",
          f"- MLflow run: `{summary['mlflow_run_id']}` (experiment `airportdb-text2sql`, store `mlruns/`)",
          f"- {summary['global_steps']} optimizer steps in {summary['train_runtime_min']} min; "
          f"peak GPU memory {summary['peak_gpu_mem_gb']} GB",
          f"- final train loss {summary['final_train_loss']}, best validation loss {summary['best_eval_loss']:.4f} "
          f"({summary['best_checkpoint'] and summary['best_checkpoint'].split('checkpoints')[-1].strip(chr(92) + '/')})",
          f"- LoRA r={cfg['lora_r']}, alpha={cfg['lora_alpha']}, dropout={cfg['lora_dropout']}, "
          f"targets {', '.join(cfg['target_modules'])}; lr {cfg['learning_rate']} {cfg['lr_scheduler_type']}, "
          f"effective batch {cfg['per_device_train_batch_size'] * cfg['gradient_accumulation_steps']}", ""]
    if fig:
        L += [f"![Loss curve]({fig})", ""]

    L += ["## How the numbers were produced", "",
          "- **Same test set, same prompt** for both models: system prompt with the airportdb schema "
          "(`data/raw/prompt_schema.txt`), the question as the user turn, Llama 3.2 chat template with a pinned date.",
          "- **Decoding:** greedy, at most 256 new tokens; base model in bf16, fine-tuned = same bf16 base + LoRA adapter.",
          "- **Execution accuracy:** predicted and gold SQL both run on airportdb (read-only user, 10 s timeout). "
          "Result rows are compared as multisets, order-sensitive only when the gold SQL has ORDER BY (rows tied on "
          "the sort key may swap). Numbers are rounded to 4 decimals; columns may come in any order; extra or "
          "missing columns are wrong. Only single SELECT statements are executed.",
          "- **Exact match:** both queries normalized with sqlglot (MySQL dialect), case and backticks ignored.",
          "- **Test set:** split by template family (`reports/SPLIT_REPORT.md`), so every test question uses a query "
          f"pattern absent from training; {len(set(split['group_to_split']))} family groups in total.", "",
          "## Limitations", "",
          "- One database and synthetic, template-generated questions; real users phrase things more variously.",
          f"- The test set covers {len(ft_m['by_family'])} unseen families, so per-tier numbers rest on a "
          "handful of patterns each.",
          "- Execution accuracy can accept a wrong query that happens to return the same rows (no test-suite "
          "databases were used), and can reject a reasonable query that formats values differently "
          "(for example rounding an average).",
          "- Error types come from a rule-based structural comparison and are approximate."]
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "EVAL_REPORT.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("wrote", REPORTS / "EVAL_REPORT.md")


if __name__ == "__main__":
    main()
