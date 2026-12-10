# Contributing to flowdag

Thank you for helping improve `flowdag`. **Author credit:** Jian Hong (Gerald) Oo.

## Local setup

```bash
git clone https://github.com/jian-hong/flowdag.git
cd flowdag
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip "setuptools>=77" wheel
pip install -e ".[dev]"
```

## Required checks

```bash
ruff check src tests benchmarks
ruff format --check src tests benchmarks
mypy src/flowdag
pytest --cov=flowdag -v
bash scripts/smoke_readme_quickstart.sh
python -m build
```

Coverage must stay **>= 80%** (`pyproject.toml` `fail_under`).

## Design rules

- **Offline first:** CI and README quickstart must pass with zero API keys.
- **Shell-safe tools:** No `subprocess(..., shell=True)`, `os.system`, `eval`, or `exec` in tool paths.
- **Evidence before prose:** Non-abstained answers cite succeeded `tool`/`transform` artifacts.
- **Measured README numbers:** Regenerate [`benchmarks/results/latest.json`](benchmarks/results/latest.json) with `python benchmarks/run_benchmarks.py` when performance or test counts change.

## Good first issues

Look for GitHub issues labeled `good first issue` or `help wanted` (see [ROADMAP.md](ROADMAP.md)). Comment before starting work to avoid duplicate PRs.

## Demo GIF (optional)

```bash
bash scripts/record_demo.sh   # requires vhs + ttyd; see assets/demo.tape
```

## Commits

Use meaningful messages. Commits in this repository are authored as **Jian Hong** (`112492415+jian-hong@users.noreply.github.com`).