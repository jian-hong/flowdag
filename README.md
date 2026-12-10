# flowdag

A minimal agent orchestrator that turns a natural-language task into a small execution DAG and runs it with evidence.

![flowdag terminal demo](assets/demo.gif)

[![CI](https://github.com/jian-hong/flowdag/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/flowdag/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Author:** Jian Hong (Gerald) Oo

## Why

Many agent frameworks optimize for demo fluency: they chain LLM calls and return plausible prose even when upstream tools never ran or failed silently. That is risky for data and ops workflows where numbers must match machine-readable outputs.

`flowdag` keeps a hard separation between **planning**, **deterministic step execution**, and **grounded synthesis**. Each `tool` or `transform` step writes a content-hashed JSON artifact, and the final answer must cite succeeded upstream artifacts as `[art:<step_id>]` or explicitly **abstain** instead of inventing values.

## 60-second quickstart

Copy-paste from a fresh clone (no API keys; uses the bundled `examples/sales.csv`):

```bash
git clone https://github.com/jian-hong/flowdag.git
cd flowdag
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

flowdag run "summarize this CSV and plot a chart"

flowdag plan "summarize examples/sales.csv and plot a chart" -o my_plan.json
flowdag validate my_plan.json
flowdag run --plan my_plan.json --out-dir ./my_run
```

CI runs the same commands via [`scripts/smoke_readme_quickstart.sh`](scripts/smoke_readme_quickstart.sh).

Optional LLM planner or synthesizer (still enforces citations and numeric grounding when enabled):

```bash
export FLOWDAG_LLM_API_KEY="your-api-key"   # never commit this
flowdag run "summarize examples/sales.csv and plot a chart"
```

## Features

- **Typed DAG plans**: Human-editable JSON with `tool`, `transform`, and `llm` steps; validated for missing deps and cycles before execution.
- **Topological runner**: Per-step timeouts, transient retries, skipped downstream steps on failure, and `run.json` manifests under `<run_dir>/`.
- **Evidence or abstain**: SHA-256 artifact files per step plus citation and numeric grounding checks on the final answer.
- **Shell-safe tools**: Workspace-confined `file_read`, SSRF-guarded `http_get`, AST-allowlisted `python_eval` expression stub (no shell, no `eval()`).
- **Offline by default**: Rule-based planner and deterministic grounded synthesis with zero API keys (CI and quickstart).
- **Plan lint + exports**: Static limits on depth, fan-out, and step count; Mermaid (`plan_to_mermaid`) and Graphviz DOT (`plan_to_dot`) exporters.

## Architecture

```mermaid
flowchart LR
    subgraph inputs
        T[Natural-language task]
        P[Optional JSON plan]
    end

    subgraph planner
        RB[RuleBasedPlanner offline]
        LLM[LLMPlanner optional]
        VAL[ExecutionDAG validate]
        LINT[plan_lint rules]
    end

    subgraph runner
        TOPO[Topological executor]
        TOOLS[Tool registry]
        TX[Transform registry]
        ART[ArtifactStore SHA-256 JSON]
    end

    subgraph output
        SYN[LLM / grounded synthesizer]
        GATE[enforce_evidence]
        ANS[Final answer or abstain]
    end

    T --> RB
    T --> LLM
    P --> VAL
    RB --> VAL
    LLM --> VAL
    VAL --> LINT
    LINT --> TOPO
    TOPO --> TOOLS
    TOPO --> TX
    TOOLS --> ART
    TX --> ART
    ART --> SYN
    SYN --> GATE
    GATE --> ANS
```

## Benchmarks and measured results

Numbers below come from committed benchmark output. Regenerate locally:

```bash
python benchmarks/run_benchmarks.py          # writes benchmarks/results/latest.json
python benchmarks/render_charts.py           # writes assets/benchmark_step_latency.png
bash scripts/record_demo.sh                  # optional: re-record assets/demo.gif with vhs
```

| Metric | Value | Source |
| --- | ---: | --- |
| Pytest tests collected | 29 | [`benchmarks/results/latest.json`](benchmarks/results/latest.json) |
| Line+branch coverage (`flowdag`) | 83.34% | [`benchmarks/results/latest.json`](benchmarks/results/latest.json) |
| CSV demo plan steps | 4 | [`benchmarks/results/latest.json`](benchmarks/results/latest.json) |
| CSV demo wall time median | 128.816 ms | [`benchmarks/results/latest.json`](benchmarks/results/latest.json) |
| CSV demo wall time p95 | 130.62 ms | [`benchmarks/results/latest.json`](benchmarks/results/latest.json) |

**Runner note (latest committed benchmark):** Linux `x86_64`, Python `3.12.3`, recorded `2026-12-10T08:39:48+00:00` in `benchmarks/results/latest.json` (`platform` field).

![Per-step latency from the last benchmark run](assets/benchmark_step_latency.png)

## Comparison (honest, offline-first scope)

| | **flowdag** | **LangGraph** | **CrewAI** | **AutoGen** |
| --- | --- | --- | --- | --- |
| Primary artifact | Editable JSON DAG + per-step JSON artifacts | Python graph / state machine | Agent roles + tasks | Multi-agent chat |
| Default offline path | Yes (rule planner + grounded stub) | Depends on graph design | No (LLM-centric) | No |
| Built-in abstain + numeric grounding gate | Yes (`enforce_evidence`) | Bring your own | Bring your own | Bring your own |
| Shell-safe tool boundary | Documented tools, no shell | Bring your own | Tool ecosystem | Tool ecosystem |
| Best fit | Small evidence-bound workflows you can replay from artifacts | Stateful LangChain apps | Role-based agent teams | Conversational multi-agent setups |

This table compares design intent and defaults, not benchmark winners. Measure your own workload before choosing.

## Roadmap

Tracked in [ROADMAP.md](ROADMAP.md). Open `enhancement` issues (one per backlog item). New contributors should look for [`good first issue`](https://github.com/jian-hong/flowdag/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) and [`help wanted`](https://github.com/jian-hong/flowdag/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) labels.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and [SECURITY.md](SECURITY.md).

**Good first issue call to action:** pick an open issue labeled `good first issue`, comment that you are working on it, and open a PR with tests. Plan lint knobs, export formats, and additional offline transforms are great entry points.

```bash
ruff check src tests benchmarks
mypy src/flowdag
pytest --cov=flowdag -v
bash scripts/smoke_readme_quickstart.sh
python -m build
```

## License

[MIT](LICENSE) (c) 2026 Jian Hong