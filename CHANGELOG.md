# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-10

### Added

- `flowdag` CLI with `run`, `plan`, and `validate` commands for offline DAG execution with artifact-backed evidence.
- Pydantic v2 plan schema (`tool`, `transform`, `llm` steps) with deterministic topological execution, retries, and per-step timeouts.
- Shell-safe tools (`file_read`, `http_get`, `python_eval` sandbox stub) and transforms (`csv_summary`, `svg_bar_chart`, `text_stats`).
- Evidence gate requiring `[art:<step_id>]` citations and numeric grounding, with explicit abstain when evidence is missing.
- Rule-based offline planner plus optional OpenAI-compatible `LLMPlanner` (disabled without `FLOWDAG_LLM_API_KEY`).
- Mermaid and Graphviz DOT plan exporters, static plan lint rules (max depth, fan-out, step count).
- Examples (`examples/sales.csv`, `examples/csv_chart_plan.json`), benchmarks (`benchmarks/run_benchmarks.py`), and GitHub Actions CI (Ruff, mypy, pytest coverage >= 80%, README smoke test).

[0.1.0]: https://github.com/jian-hong/flowdag/compare/main...cursor/flowdag-mvp-157c