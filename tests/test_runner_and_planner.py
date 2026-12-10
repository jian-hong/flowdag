from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from flowdag.models import Plan, StepKind, StepSpec, StepStatus
from flowdag.planner import LLMPlanner, RuleBasedPlanner
from flowdag.runner import DAGRunner
from flowdag.tools import Registry, ToolContext, ToolSafetyError


def test_mocked_llm_planner_with_fake_tools_end_to_end(tmp_path: Path) -> None:
    captured_prompts: list[str] = []

    def fake_planner_llm(prompt: str) -> str:
        captured_prompts.append(prompt)
        plan_payload = {
            "version": "1.0",
            "task": "check cluster latency",
            "steps": [
                {
                    "id": "fetch_metrics",
                    "kind": "tool",
                    "tool": "fake_metrics",
                    "params": {"region": "ap-southeast"},
                    "depends_on": [],
                },
                {
                    "id": "aggregate_metrics",
                    "kind": "transform",
                    "transform": "fake_agg",
                    "params": {"source_step": "fetch_metrics"},
                    "depends_on": ["fetch_metrics"],
                },
                {
                    "id": "summarize",
                    "kind": "llm",
                    "prompt": "Report p95 latency.",
                    "depends_on": ["aggregate_metrics"],
                },
            ],
        }
        return "```json\n" + json.dumps(plan_payload) + "\n```"

    tools = Registry("tool")
    tools.register(
        "fake_metrics",
        lambda params, ctx: {"region": params["region"], "samples_ms": [12.0, 18.0, 24.0]},
    )

    transforms = Registry("transform")
    transforms.register(
        "fake_agg",
        lambda params, ctx: {
            "mean_ms": 18.0,
            "max_ms": max(ctx.upstream_outputs["fetch_metrics"]["samples_ms"]),
        },
    )

    def fake_responder(step: StepSpec, upstream: dict[str, dict[str, Any]], _arts: Any) -> str:
        agg = upstream["aggregate_metrics"]
        return (
            f"Mean latency is {agg['mean_ms']} ms and max is {agg['max_ms']} ms "
            "[art:aggregate_metrics]."
        )

    planner = LLMPlanner(
        fake_planner_llm,
        available_tools=tools.names(),
        available_transforms=transforms.names(),
    )
    plan = planner.plan("check cluster latency")
    assert len(captured_prompts) == 1

    runner = DAGRunner(
        workspace_root=tmp_path,
        runs_root=tmp_path / "runs",
        tools=tools,
        transforms=transforms,
        llm_responder=fake_responder,
    )
    record = runner.run(plan)
    assert record.execution_order == ["fetch_metrics", "aggregate_metrics", "summarize"]
    assert record.final_answer.abstained is False
    assert record.final_answer.citations == ["art:aggregate_metrics"]
    assert "18.0 ms" in record.final_answer.answer
    assert (Path(record.run_dir) / "run.json").is_file()


def test_runner_retries_transient_failure_and_succeeds(tmp_path: Path) -> None:
    call_count = 0

    def flaky_tool(_params: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise RuntimeError("temporary upstream glitch")
        return {"count": 7}

    tools = Registry("tool")
    tools.register("flaky", flaky_tool)

    plan = Plan(
        task="retry test",
        steps=[
            StepSpec(id="fetch", kind=StepKind.TOOL, tool="flaky", retries=2, timeout_s=2.0),
            StepSpec(id="report", kind=StepKind.LLM, prompt="report", depends_on=["fetch"]),
        ],
    )
    runner = DAGRunner(
        workspace_root=tmp_path,
        runs_root=tmp_path / "runs",
        tools=tools,
        retry_backoff_s=0.0,
    )
    record = runner.run(plan)
    fetch_res = record.steps[0]
    assert fetch_res.status == StepStatus.SUCCEEDED
    assert fetch_res.attempts == 3
    assert record.final_answer.abstained is False
    assert "art:fetch" in record.final_answer.citations


def test_runner_does_not_retry_safety_error(tmp_path: Path) -> None:
    calls = 0

    def unsafe_tool(_params: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise ToolSafetyError("blocked path")

    tools = Registry("tool")
    tools.register("unsafe", unsafe_tool)

    plan = Plan(
        task="safety stop",
        steps=[StepSpec(id="s1", kind=StepKind.TOOL, tool="unsafe", retries=4)],
    )
    runner = DAGRunner(workspace_root=tmp_path, runs_root=tmp_path / "runs", tools=tools)
    record = runner.run(plan)
    assert calls == 1
    assert record.steps[0].attempts == 1
    assert record.steps[0].status == StepStatus.FAILED
    assert record.final_answer.abstained is True


def test_runner_enforces_step_timeout_and_skips_downstream(tmp_path: Path) -> None:
    def slow_tool(_params: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
        time.sleep(0.35)
        return {"value": 1}

    tools = Registry("tool")
    tools.register("slow", slow_tool)

    plan = Plan(
        task="timeout test",
        steps=[
            StepSpec(id="slow_step", kind=StepKind.TOOL, tool="slow", timeout_s=0.05, retries=0),
            StepSpec(
                id="downstream",
                kind=StepKind.LLM,
                prompt="report",
                depends_on=["slow_step"],
            ),
        ],
    )
    runner = DAGRunner(workspace_root=tmp_path, runs_root=tmp_path / "runs", tools=tools)
    record = runner.run(plan)
    assert record.steps[0].status == StepStatus.FAILED
    assert "StepTimeoutError" in (record.steps[0].error or "")
    assert record.steps[1].status == StepStatus.SKIPPED
    assert record.final_answer.abstained is True


def test_rule_based_planner_abstains_when_no_evidence_source(tmp_path: Path) -> None:
    planner = RuleBasedPlanner(workspace_root=tmp_path)
    plan = planner.plan("predict Mars GDP in 2099")
    runner = DAGRunner(workspace_root=tmp_path, runs_root=tmp_path / "runs")
    record = runner.run(plan)
    assert record.final_answer.abstained is True
    assert "insufficient evidence" in (record.final_answer.reason or "").lower()
