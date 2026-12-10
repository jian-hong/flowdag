#!/usr/bin/env python3
"""Measure repo metrics (tests, coverage, CSV demo latency) and write JSON results."""

from __future__ import annotations

import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "benchmarks" / "results"
RESULTS_JSON = RESULTS_DIR / "latest.json"
RUN_MANIFEST = ROOT / "benchmarks" / ".last_run.json"


def _offline_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("FLOWDAG_LLM_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    return env


def _run(cmd: list[str], *, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True, env=_offline_env()
    )


def collect_test_count() -> int:
    proc = _run([sys.executable, "-m", "pytest", "--collect-only", "-q"])
    match = re.search(r"(\d+)\s+tests?\s+collected", proc.stdout)
    if match:
        return int(match.group(1))
    per_file = 0
    for line in proc.stdout.splitlines():
        if line.startswith("tests/") and ": " in line:
            per_file += int(line.rsplit(": ", 1)[1])
    if per_file == 0:
        raise RuntimeError(f"Could not parse pytest collection output:\n{proc.stdout}")
    return per_file


def collect_coverage_percent() -> float:
    _run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=flowdag",
            "--cov-report=json",
            "-q",
        ]
    )
    cov_path = ROOT / "coverage.json"
    payload = json.loads(cov_path.read_text(encoding="utf-8"))
    percent = float(payload["totals"]["percent_covered"])
    cov_path.unlink(missing_ok=True)
    return round(percent, 2)


def benchmark_csv_demo(iterations: int = 7) -> dict[str, object]:
    out_parent = ROOT / "benchmarks" / "_runs"
    out_parent.mkdir(parents=True, exist_ok=True)
    samples_ms: list[float] = []
    step_ms: list[float] = []

    for idx in range(iterations):
        run_dir = out_parent / f"run_{idx}"
        if run_dir.exists():
            for child in run_dir.rglob("*"):
                if child.is_file():
                    child.unlink()
            for child in sorted(run_dir.rglob("*"), reverse=True):
                if child.is_dir():
                    child.rmdir()
            run_dir.rmdir()

        started = time.perf_counter()
        _run(
            [
                sys.executable,
                "-m",
                "flowdag.cli",
                "run",
                "--plan",
                "examples/csv_chart_plan.json",
                "--workspace",
                str(ROOT),
                "--out-dir",
                str(run_dir),
                "--json",
            ]
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        samples_ms.append(elapsed_ms)

        manifest = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        if idx == iterations - 1:
            step_ms = [
                {"step_id": s["step_id"], "duration_ms": s["duration_ms"]}
                for s in manifest["steps"]
            ]
            RUN_MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {
        "iterations": iterations,
        "wall_ms_samples": samples_ms,
        "wall_ms_median": round(statistics.median(samples_ms), 3),
        "wall_ms_p95": round(sorted(samples_ms)[max(0, int(len(samples_ms) * 0.95) - 1)], 3),
        "step_durations_ms_last_run": step_ms,
        "demo_plan_steps": len(step_ms),
    }


def main() -> int:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat()
    payload = {
        "generated_at": generated_at,
        "command": f"{sys.executable} benchmarks/run_benchmarks.py",
        "runner": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "processor": platform.processor() or "unknown",
            "machine": platform.machine(),
        },
        "metrics": {
            "tests_collected": collect_test_count(),
            "coverage_percent": collect_coverage_percent(),
            "csv_demo": benchmark_csv_demo(),
        },
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
