"""Stage 5 (and Stage 7 correctness): generate SQL for the test set and score it on airportdb.

  python scripts/05_evaluate.py --name base
  python scripts/05_evaluate.py --name finetuned --adapter models/llama32-1b-airportdb-lora
  python scripts/05_evaluate.py --name vllm_finetuned --backend vllm --served-model airportdb

Local backend: transformers, base model in bf16 (+ LoRA adapter), greedy decoding.
vLLM backend: OpenAI-compatible chat API, temperature 0, same prompt (date pinned).
Outputs eval/<name>_predictions.jsonl and eval/<name>_metrics.json; metrics also go to MLflow.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from common import ROOT, connect
from prompting import DATE_STRING, extract_sql, messages, render
from sql_eval import classify_error, exact_match, results_match, run_sql

EVAL = ROOT / "eval"
BASE_MODEL = json.loads((ROOT / "configs" / "train_1b.json").read_text())["base_model"]
MAX_NEW_TOKENS = 256


def generate_local(rows, adapter: str | None, batch_size: int) -> list[dict]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(adapter or BASE_MODEL)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = "<|finetune_right_pad_id|>"
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=torch.bfloat16, device_map="cuda")
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, str(ROOT / adapter))
    model.eval()
    eos = [tok.convert_tokens_to_ids(t) for t in ("<|eot_id|>", "<|end_of_text|>", "<|eom_id|>")]
    out = []
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        prompts = [render(tok, r["question"]) for r in batch]
        enc = tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to("cuda")
        t0 = time.time()
        with torch.no_grad():
            gen = model.generate(**enc, max_new_tokens=MAX_NEW_TOKENS, do_sample=False, temperature=None,
                                 top_p=None, eos_token_id=eos, pad_token_id=tok.pad_token_id)
        dt = (time.time() - t0) / len(batch)
        for j, r in enumerate(batch):
            new = gen[j, enc["input_ids"].shape[1]:]
            n_tok = int((~torch.isin(new, torch.tensor(eos + [tok.pad_token_id], device=new.device))).sum())
            out.append({"raw_output": tok.decode(new, skip_special_tokens=True), "output_tokens": n_tok,
                        "gen_seconds": round(dt, 3)})
        print(f"generated {min(i + batch_size, len(rows))}/{len(rows)}", flush=True)
    return out


def generate_vllm(rows, base_url: str, served_model: str, workers: int) -> list[dict]:
    import requests

    def one(r):
        body = {"model": served_model, "messages": messages(r["question"]), "temperature": 0.0,
                "max_tokens": MAX_NEW_TOKENS, "chat_template_kwargs": {"date_string": DATE_STRING}}
        t0 = time.time()
        resp = requests.post(f"{base_url}/chat/completions", json=body, timeout=300)
        resp.raise_for_status()
        js = resp.json()
        return {"raw_output": js["choices"][0]["message"]["content"],
                "output_tokens": js["usage"]["completion_tokens"], "gen_seconds": round(time.time() - t0, 3)}

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, rows))


def score(rows, gens) -> list[dict]:
    conn = connect()
    results = []
    for r, g in zip(rows, gens):
        pred_sql = extract_sql(g["raw_output"])
        gold = run_sql(conn, r["sql"])
        assert gold["ok"] and gold["rows"], f"gold failed for {r['id']}: {gold['error']}"
        pred = run_sql(conn, pred_sql) if pred_sql else {"ok": False, "rows": None, "error_code": "empty",
                                                         "error": "no SQL in output"}
        correct = pred["ok"] and results_match(gold["rows"], pred["rows"], r["order_sensitive"], r.get("tie_key"))
        lenient = pred["ok"] and results_match(gold["rows"], pred["rows"], r["order_sensitive"], r.get("tie_key"),
                                               allow_extra_cols=True)
        results.append({
            "id": r["id"], "template_id": r["template_id"], "family": r["family"], "tier": r["tier"],
            "question": r["question"], "gold_sql": r["sql"], "pred_sql": pred_sql, **g,
            "valid_sql": pred["ok"], "correct": bool(correct), "correct_extra_cols_ok": bool(lenient),
            "exact_match": exact_match(pred_sql, r["sql"]),
            "error_type": None if correct else classify_error(pred_sql, r["sql"], pred),
            "exec_error": pred["error"], "pred_row_count": len(pred["rows"]) if pred["ok"] else None,
            "gold_row_count": len(gold["rows"]),
        })
    conn.close()
    return results


def summarize(results) -> dict:
    def rate(rs, key):
        return round(sum(r[key] for r in rs) / len(rs), 4) if rs else None

    by = lambda k: {v: [r for r in results if r[k] == v] for v in sorted({r[k] for r in results})}
    return {
        "n": len(results),
        "execution_accuracy": rate(results, "correct"),
        "execution_accuracy_extra_cols_ok": rate(results, "correct_extra_cols_ok"),
        "valid_sql_rate": rate(results, "valid_sql"),
        "exact_match_rate": rate(results, "exact_match"),
        "by_tier": {t: {"n": len(rs), "execution_accuracy": rate(rs, "correct"), "valid_sql_rate": rate(rs, "valid_sql"),
                        "exact_match_rate": rate(rs, "exact_match")}
                    for t, rs in sorted(by("tier").items(), key=lambda kv: ["easy", "medium", "hard"].index(kv[0]))},
        "by_family": {f: {"tier": rs[0]["tier"], "n": len(rs), "execution_accuracy": rate(rs, "correct")}
                      for f, rs in by("family").items()},
        "error_types": dict(Counter(r["error_type"] for r in results if r["error_type"])),
        "error_types_by_tier": {t: dict(Counter(r["error_type"] for r in rs if r["error_type"]))
                                for t, rs in by("tier").items()},
        "mean_output_tokens": round(sum(r["output_tokens"] for r in results) / len(results), 1),
        "mean_gen_seconds": round(sum(r["gen_seconds"] for r in results) / len(results), 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--backend", choices=["local", "vllm"], default="local")
    ap.add_argument("--adapter", default=None, help="LoRA adapter dir (local backend)")
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    ap.add_argument("--served-model", default="airportdb")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None, help="debug: first N questions")
    ap.add_argument("--rescore", action="store_true",
                    help="re-score existing eval/<name>_predictions.jsonl without generating again")
    args = ap.parse_args()

    with open(ROOT / "data" / "processed" / f"{args.split}.jsonl", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f][:args.limit]
    if args.rescore:
        prev_metrics = json.loads((EVAL / f"{args.name}_metrics.json").read_text(encoding="utf-8"))
        prev = {p["id"]: p for p in map(json.loads, open(EVAL / f"{args.name}_predictions.jsonl", encoding="utf-8"))}
        gens = [{k: prev[r["id"]][k] for k in ("raw_output", "output_tokens", "gen_seconds")} for r in rows]
        gen_minutes = prev_metrics["generation_minutes"]
        args.backend, args.adapter = prev_metrics["backend"], prev_metrics["adapter"]
    else:
        t0 = time.time()
        gens = (generate_local(rows, args.adapter, args.batch_size) if args.backend == "local"
                else generate_vllm(rows, args.base_url, args.served_model, args.workers))
        gen_minutes = (time.time() - t0) / 60
    results = score(rows, gens)
    metrics = {"name": args.name, "split": args.split, "backend": args.backend,
               "model": BASE_MODEL if args.backend == "local" else args.served_model, "adapter": args.adapter,
               "generation_minutes": round(gen_minutes, 1), **summarize(results)}

    EVAL.mkdir(exist_ok=True)
    with open(EVAL / f"{args.name}_predictions.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (EVAL / f"{args.name}_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    import mlflow
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    mlflow.set_experiment("airportdb-text2sql")
    with mlflow.start_run(run_name=f"eval-{args.name}"):
        mlflow.set_tags({"stage": "evaluate", "backend": args.backend, "split": args.split})
        mlflow.log_params({"model": metrics["model"], "adapter": args.adapter or "none", "n": len(results),
                           "max_new_tokens": MAX_NEW_TOKENS, "decoding": "greedy / temperature 0"})
        mlflow.set_tag("rescored", str(args.rescore))
        flat = {"execution_accuracy": metrics["execution_accuracy"],
                "execution_accuracy_extra_cols_ok": metrics["execution_accuracy_extra_cols_ok"],
                "valid_sql_rate": metrics["valid_sql_rate"],
                "exact_match_rate": metrics["exact_match_rate"], "generation_minutes": metrics["generation_minutes"]}
        flat.update({f"{t}.execution_accuracy": v["execution_accuracy"] for t, v in metrics["by_tier"].items()})
        mlflow.log_metrics(flat)
        mlflow.log_artifact(str(EVAL / f"{args.name}_metrics.json"))
        mlflow.log_artifact(str(EVAL / f"{args.name}_predictions.jsonl"))
    print(json.dumps({k: metrics[k] for k in ("name", "n", "execution_accuracy", "valid_sql_rate",
                                              "exact_match_rate", "by_tier", "error_types")}, indent=2))


if __name__ == "__main__":
    main()
