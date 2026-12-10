# Roadmap

Planned follow-up work after v0.1.0. Each item should have a dedicated GitHub issue labeled `enhancement`. Some items shipped in v0.1.0 are marked **(partial)**.

| # | Item | Status / labels |
| --- | --- | --- |
| 1 | Mermaid and Graphviz export of plans | **(partial)** DOT + Mermaid shipped; Graphviz rendering CLI still open (`enhancement`) |
| 2 | Parallel step execution where the DAG allows | `enhancement`, `help wanted` |
| 3 | Human-in-the-loop approval gate for risky tools | `enhancement` |
| 4 | Replay a past run from the artifact store | `enhancement` |
| 5 | Cost budget across steps | `enhancement` |
| 6 | Plug-in tools via entry points | `enhancement`, `good first issue` |
| 7 | HTTP API (`POST /v1/run`) | `enhancement` |
| 8 | Streaming step events (SSE) | `enhancement` |
| 9 | Plan lint rules (max fan-out, max depth) | **(partial)** `plan_lint` shipped; CLI tuning + docs still open (`enhancement`, `good first issue`) |
| 10 | Example apps: research brief, data cleanup | `enhancement`, `help wanted` |
| 11 | Comparison of planner prompts (eval suite) | `enhancement` |
| 12 | Docker Compose demo | `enhancement`, `good first issue` |
| 13 | MCP server exposing `run_task` | `enhancement` |
| 14 | Crash recovery / checkpointing | `enhancement` |
| 15 | Docs: when to abstain vs guess | `enhancement`, `good first issue` |

Search open backlog issues:

- [All `enhancement` issues](https://github.com/jian-hong/flowdag/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement)
- [`good first issue`](https://github.com/jian-hong/flowdag/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
- [`help wanted`](https://github.com/jian-hong/flowdag/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)