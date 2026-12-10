# flowdag

[![CI](https://github.com/jian-hong/flowdag/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/flowdag/actions/workflows/ci.yml)

A minimal agent orchestrator that turns a natural-language task into a small execution DAG and runs it with evidence.

`flowdag` separates **planning**, **deterministic execution**, and **grounded synthesis**. Every step in a plan (`tool`, `transform`, `llm`) writes a content-hashed artifact to disk, and the final answer must cite valid upstream data artifacts (`[art:<step_id>]`) or explicitly abstain without inventing numbers.

![flowdag terminal demo](assets/demo.gif)

## Features

- **Task -> Typed DAG Plan**: Rule-based offline planner out of the box, plus an optional OpenAI-compatible `LLMPlanner` producing validated JSON plans of `tool`, `transform`, and `llm` steps.
- **Topological Runner**: Cycle detection with exact cycle paths, deterministic Kahn topological ordering, per-step timeouts, and transient error retries.
- **Evidence or Abstain**: Every step writes `<run_dir>/artifacts/<step_id>.json` with a SHA-256 digest. Non-abstained answers must cite succeeded upstream `tool`/`transform` artifacts and pass numeric grounding checks against cited payloads.
- **Shell-Safe Tool Registry**: Workspace-confined `file_read`, SSRF-guarded `http_get` (stdlib `urllib`, no shell calls), and an AST-allowlisted `python_eval` expression sandbox stub.
- **Human-Editable JSON Plans**: Export a plan with `flowdag plan`, edit steps/retries/timeouts in JSON, validate with `flowdag validate`, and execute with `flowdag run --plan`.

## Install

Requires Python 3.11+.

```bash
git clone https://github.com/jian-hong/flowdag.git
cd flowdag
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quickstart

Run the offline CSV summary + SVG chart workflow directly from natural language (no API keys required):

```bash
flowdag run "summarize this CSV and plot a chart"
```

Inspect, edit, and validate a JSON execution plan before running it:

```bash
# 1. Generate a human-editable JSON plan
flowdag plan "summarize examples/sales.csv and plot a chart" -o my_plan.json

# 2. Validate schema, dependencies, and DAG acyclicity (prints Mermaid graph)
flowdag validate my_plan.json

# 3. Execute the validated plan and store artifacts in ./my_run
flowdag run --plan my_plan.json --out-dir ./my_run
```

When a task lacks supporting evidence artifacts, `flowdag` abstains instead of guessing:

```bash
flowdag run "predict global lithium spot prices in 2035"
# Final Answer: ABSTAINED -- Insufficient evidence: no upstream tool or transform artifacts available.
```

### Optional LLM Planner & Synthesizer

By default, `flowdag` uses `RuleBasedPlanner` and deterministic grounded synthesis so CI and local runs work 100% offline. To enable an OpenAI-compatible model while keeping the same DAG validation and numeric evidence checks:

```bash
export FLOWDAG_LLM_API_KEY="your-api-key"
export FLOWDAG_LLM_BASE_URL="https://api.openai.com/v1"   # optional
export FLOWDAG_LLM_MODEL="gpt-4o-mini"                    # optional
flowdag run "summarize examples/sales.csv and plot a chart"
```

## Demo: Grounded CSV Summary + Chart

Given [`examples/sales.csv`](examples/sales.csv):

```csv
quarter,revenue_usd,orders
2026-Q1,42000,310
2026-Q2,47500,345
2026-Q3,51000,370
2026-Q4,58000,415
```

Running `flowdag run --plan examples/csv_chart_plan.json` prints the Mermaid plan:

```mermaid
flowchart TD
    read_csv["read_csv (tool: file_read)"]
    profile_csv{{"profile_csv (transform: csv_summary)"}}
    plot_chart{{"plot_chart (transform: svg_bar_chart)"}}
    draft_answer(["draft_answer (llm)"])
    read_csv --> profile_csv
    profile_csv --> plot_chart
    profile_csv --> draft_answer
    plot_chart --> draft_answer
```

Each step writes a JSON artifact under `<run_dir>/artifacts/`, generates the SVG chart below from the exact parsed rows, and verifies that every number in the final answer (`4`, `3`, `198500`, `49625`, `42000`, `58000`, `1440`, `360`, `310`, `415`) appears in `[art:profile_csv]` or `[art:plot_chart]`:

![Sample SVG bar chart](assets/sample_chart.svg)

## Python API

```python
from pathlib import Path
from flowdag import DAGRunner, RuleBasedPlanner

planner = RuleBasedPlanner(workspace_root=Path("."))
plan = planner.plan("summarize examples/sales.csv and plot a chart")

runner = DAGRunner(workspace_root=Path("."))
record = runner.run(plan)

print(record.execution_order)
print(record.final_answer.answer)
print(record.final_answer.citations)
```

## Development & Tests

```bash
ruff check src tests
ruff format --check src tests
pytest -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines and [ROADMAP.md](ROADMAP.md) for planned improvements.

## License

[MIT](LICENSE)
