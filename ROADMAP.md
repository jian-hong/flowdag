# Roadmap

Planned follow-up milestones after the v0.1 MVP. Tracked as `enhancement` issues on GitHub:

1. **Mermaid and Graphviz export of plans**: Add DOT/Graphviz export alongside `plan_to_mermaid` and CLI `--format` options.
2. **Parallel step execution where the DAG allows**: Execute independent ready frontier steps concurrently with bounded worker pools.
3. **Human-in-the-loop approval gate for risky tools**: Allow steps or tools to require explicit interactive or callback approval before running.
4. **Replay a past run from the artifact store**: Re-run downstream synthesis or specific steps from an existing `<run_dir>` without re-fetching upstream inputs.
5. **Cost budget across steps**: Track token and tool budgets per run and halt cleanly when a configured ceiling is reached.
6. **Plug-in tools via entry points**: Discover third-party tools and transforms registered under Python `entry_points` (`flowdag.tools`, `flowdag.transforms`).
7. **HTTP API (`POST /v1/run`)**: Optional FastAPI server wrapper exposing plan validation and task execution over HTTP.
8. **Streaming step events (SSE)**: Stream step start, retry, artifact write, and completion events over Server-Sent Events.
9. **Plan lint rules (max fan-out, max depth)**: Configurable static plan checks enforcing maximum node count, fan-out, and critical-path depth.
10. **Example apps: research brief, data cleanup**: End-to-end reference pipelines demonstrating multi-file synthesis and tabular cleaning.
11. **Comparison of planner prompts (eval suite)**: Offline benchmark harness comparing plan validity, step economy, and grounding across planner prompts.
12. **Docker Compose demo**: Reproducible containerized setup for the CLI and optional HTTP API.
13. **MCP server exposing `run_task`**: Model Context Protocol server wrapper so external IDE and desktop agents can invoke `flowdag` with artifact citations.
14. **Crash recovery / checkpointing**: Resume interrupted runs by reusing verified `succeeded` step artifacts from `run.json`.
15. **Docs: when to abstain vs guess**: Design guide detailing numeric grounding tolerances, partial upstream failures, and abstain thresholds.
