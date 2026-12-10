#!/usr/bin/env python3
"""Render matplotlib charts from benchmarks/results/latest.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS_JSON = ROOT / "benchmarks" / "results" / "latest.json"
OUT_PNG = ROOT / "assets" / "benchmark_step_latency.png"
OUT_PDF_META = ROOT / "benchmarks" / "results" / "chart_meta.json"


def main() -> int:
    if not RESULTS_JSON.is_file():
        print(f"Missing {RESULTS_JSON}; run benchmarks/run_benchmarks.py first.", file=sys.stderr)
        return 1

    payload = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
    steps = payload["metrics"]["csv_demo"]["step_durations_ms_last_run"]
    labels = [s["step_id"] for s in steps]
    values = [float(s["duration_ms"]) for s in steps]

    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=120)
    bars = ax.bar(labels, values, color="#38bdf8", edgecolor="#0ea5e9")
    ax.set_title("CSV demo step latency (last benchmark run)")
    ax.set_ylabel("duration_ms")
    ax.set_xlabel("step_id")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    for bar, val in zip(bars, values, strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f"{val:g}",
            ha="center",
            va="bottom",
            fontsize=9,
        )
    fig.tight_layout()
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG)
    plt.close(fig)

    meta = {
        "source_results": str(RESULTS_JSON.relative_to(ROOT)),
        "chart_path": str(OUT_PNG.relative_to(ROOT)),
        "generated_at": payload["generated_at"],
        "runner": payload["runner"],
        "step_durations_ms": steps,
    }
    OUT_PDF_META.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PNG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
