# Contributing to flowdag

Thank you for your interest in improving `flowdag`.

## Local Setup

1. Fork and clone the repository.
2. Create a Python 3.11+ virtual environment and install development dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip "setuptools>=77" wheel
pip install -e ".[dev]"
```

## Quality Checks

All pull requests must pass Ruff and Pytest on the offline execution path without external API keys or paid compute:

```bash
ruff check src tests
ruff format --check src tests
pytest -v
```

## Design Rules

- **Shell-safe tools only**: Never invoke `subprocess(..., shell=True)`, `os.system`, `eval`, or `exec`. File operations must resolve within `ToolContext.workspace_root`, and network tools must validate URL schemes and block private/loopback addresses by default.
- **Evidence before prose**: Every step outcome must be persisted via `ArtifactStore`, and non-abstained final answers must cite succeeded upstream `tool` or `transform` artifacts (`[art:<step_id>]`).
- **Keep dependencies minimal**: Prefer the Python standard library and Pydantic v2 models unless an optional extra is clearly justified.
- **Tests for failure modes**: Include unit or integration tests covering cycle detection, timeouts, retries, safety boundaries, or abstain behavior whenever changing core execution paths.
