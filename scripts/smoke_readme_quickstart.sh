#!/usr/bin/env bash
# Runs the README "60-second quickstart" commands exactly as documented.
# Expects: repository root as CWD, `pip install -e ".[dev]"` already completed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [ -x "$ROOT/.venv/bin/flowdag" ]; then
  export PATH="$ROOT/.venv/bin:$PATH"
fi
unset FLOWDAG_LLM_API_KEY OPENAI_API_KEY
if ! command -v flowdag >/dev/null 2>&1; then
  echo "flowdag not found on PATH; run: pip install -e '.[dev]'" >&2
  exit 127
fi

flowdag run "summarize this CSV and plot a chart"

flowdag plan "summarize examples/sales.csv and plot a chart" -o my_plan.json
flowdag validate my_plan.json
flowdag run --plan my_plan.json --out-dir ./my_run

test -d ./my_run/artifacts
test -f ./my_run/run.json

rm -f my_plan.json
rm -rf ./my_run