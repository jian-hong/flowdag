from __future__ import annotations

from flowdag.graphviz import plan_to_dot
from flowdag.models import Plan, StepKind, StepSpec
from flowdag.plan_lint import PlanLintConfig, lint_plan


def test_plan_lint_flags_excessive_depth_and_fan_out() -> None:
    steps: list[StepSpec] = []
    prev = None
    for idx in range(5):
        step_id = f"s{idx}"
        deps = [prev] if prev else []
        steps.append(
            StepSpec(
                id=step_id,
                kind=StepKind.TOOL,
                tool="file_read",
                depends_on=deps,
            )
        )
        prev = step_id
    hub = StepSpec(id="hub", kind=StepKind.TRANSFORM, transform="csv_summary", depends_on=["s4"])
    leaves = [
        StepSpec(
            id=f"leaf_{i}",
            kind=StepKind.LLM,
            prompt="x",
            depends_on=["hub"],
        )
        for i in range(4)
    ]
    plan = Plan(task="lint stress", steps=steps + [hub] + leaves)
    ok_findings = lint_plan(plan, PlanLintConfig(max_depth=10, max_fan_out=10, max_steps=20))
    assert ok_findings == []

    depth_findings = lint_plan(plan, PlanLintConfig(max_depth=3, max_fan_out=10, max_steps=20))
    assert any(f.rule == "max_depth" for f in depth_findings)

    fan_findings = lint_plan(plan, PlanLintConfig(max_depth=10, max_fan_out=2, max_steps=20))
    assert any(f.rule == "max_fan_out" for f in fan_findings)


def test_plan_to_dot_contains_nodes_and_edges() -> None:
    plan = Plan(
        task="dot export",
        steps=[
            StepSpec(id="a", kind=StepKind.TOOL, tool="file_read"),
            StepSpec(
                id="b",
                kind=StepKind.TRANSFORM,
                transform="csv_summary",
                depends_on=["a"],
            ),
            StepSpec(id="c", kind=StepKind.LLM, prompt="answer", depends_on=["b"]),
        ],
    )
    dot = plan_to_dot(plan)
    assert dot.startswith("digraph flowdag")
    assert "a -> b;" in dot
    assert "b -> c;" in dot
    assert "shape=box" in dot
    assert "shape=diamond" in dot
    assert "shape=ellipse" in dot


def test_cli_validate_strict_lint_exit_code(tmp_path) -> None:
    import json

    from flowdag.cli import main

    deep_steps = []
    prev = None
    for idx in range(20):
        sid = f"n{idx}"
        deep_steps.append(
            {
                "id": sid,
                "kind": "tool",
                "tool": "file_read",
                "depends_on": [prev] if prev else [],
                "params": {"path": "examples/sales.csv"},
            }
        )
        prev = sid
    plan_file = tmp_path / "deep.json"
    plan_file.write_text(
        json.dumps({"version": "1.0", "task": "deep", "steps": deep_steps}),
        encoding="utf-8",
    )
    rc = main(["validate", str(plan_file), "--strict-lint"])
    assert rc == 1
