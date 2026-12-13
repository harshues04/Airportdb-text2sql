"""Plot throughput and latency vs concurrency for the recommended vLLM config.

  python bench/plot_bench.py [--tag util0.75_len4096_seqs64]

Writes reports/figures/serving_throughput.png and reports/figures/serving_latency.png.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"   # categorical slots 1-3, fixed order
TEXT, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"


def style(ax, xs):
    ax.set_xscale("log")
    ax.set_xticks(xs)
    ax.set_xticklabels([str(x) for x in xs])
    ax.minorticks_off()
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED)
    ax.set_xlabel("concurrent requests", color=TEXT)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="concurrency_util0.75_len4096_seqs64")
    args = ap.parse_args()
    data = json.loads((ROOT / "bench" / "results" / f"{args.tag}.json").read_text())
    levels = data["levels"] if isinstance(data, dict) else data
    xs = [r["concurrency"] for r in levels]
    out = ROOT / "reports" / "figures"
    out.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=150)
    ys = [r["throughput_req_s"] for r in levels]
    ax.plot(xs, ys, color=BLUE, linewidth=2, marker="o", markersize=6)
    for x, y, r in zip(xs, ys, levels):
        ax.annotate(f"{y:g} req/s\n{r['output_tokens_s']:g} tok/s", (x, y), textcoords="offset points",
                    xytext=(0, 8), ha="center", fontsize=7.5, color=TEXT)
    style(ax, xs)
    ax.set_ylim(0, max(ys) * 1.3)
    ax.set_xlim(xs[0] * 0.7, xs[-1] * 1.4)
    ax.set_ylabel("throughput (requests/s)", color=TEXT)
    ax.set_title(f"Throughput vs concurrency ({args.tag.removeprefix('concurrency_')})", color=TEXT, fontsize=10)
    fig.tight_layout()
    fig.savefig(out / "serving_throughput.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=150)
    series = [("latency p95", "latency_p95_s", ORANGE), ("latency p50", "latency_p50_s", BLUE),
              ("time to first token p50", "ttft_p50_s", AQUA)]
    for name, key, color in series:
        ys = [r[key] for r in levels]
        ax.plot(xs, ys, color=color, linewidth=2, marker="o", markersize=6)
        ax.annotate(name, (xs[-1], ys[-1]), textcoords="offset points", xytext=(8, 0), va="center",
                    fontsize=8, color=TEXT)
    style(ax, xs)
    ax.set_xlim(xs[0] * 0.8, xs[-1] * 4)
    ax.set_ylim(0, None)
    ax.set_ylabel("seconds", color=TEXT)
    ax.set_title(f"Latency vs concurrency ({args.tag.removeprefix('concurrency_')})", color=TEXT, fontsize=10)
    fig.tight_layout()
    fig.savefig(out / "serving_latency.png")
    plt.close(fig)
    print(f"wrote {out / 'serving_throughput.png'} and {out / 'serving_latency.png'}")


if __name__ == "__main__":
    main()
