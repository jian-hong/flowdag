"""Static lint rules for execution plans (depth, fan-out, step count)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from flowdag.dag import ExecutionDAG
from flowdag.models import Plan


@dataclass(frozen=True, slots=True)
class PlanLintFinding:
    rule: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class PlanLintConfig:
    max_steps: int = 64
    max_depth: int = 16
    max_fan_out: int = 12


def _node_depths(plan: Plan) -> dict[str, int]:
    dag = ExecutionDAG(plan)
    dependents: dict[str, list[str]] = defaultdict(list)
    for step in plan.steps:
        for dep in step.depends_on:
            dependents[dep].append(step.id)

    depths: dict[str, int] = {}
    for step in dag.topological_order():
        if not step.depends_on:
            depths[step.id] = 1
        else:
            depths[step.id] = max(depths[dep] for dep in step.depends_on) + 1
    return depths


def lint_plan(plan: Plan, config: PlanLintConfig | None = None) -> list[PlanLintFinding]:
    """Return lint findings for a validated acyclic plan."""
    cfg = config or PlanLintConfig()
    ExecutionDAG(plan)
    findings: list[PlanLintFinding] = []

    step_count = len(plan.steps)
    if step_count > cfg.max_steps:
        findings.append(
            PlanLintFinding(
                rule="max_steps",
                message=(f"Plan has {step_count} steps, exceeding limit of {cfg.max_steps}."),
            )
        )

    depths = _node_depths(plan)
    worst_id = max(depths, key=lambda step_id: depths[step_id])
    worst_depth = depths[worst_id]
    if worst_depth > cfg.max_depth:
        findings.append(
            PlanLintFinding(
                rule="max_depth",
                message=(
                    f"Critical-path depth is {worst_depth} at step {worst_id!r}, "
                    f"exceeding limit of {cfg.max_depth}."
                ),
            )
        )

    fan_out: dict[str, int] = defaultdict(int)
    for step in plan.steps:
        for dep in step.depends_on:
            fan_out[dep] += 1
    for node_id, count in fan_out.items():
        if count > cfg.max_fan_out:
            findings.append(
                PlanLintFinding(
                    rule="max_fan_out",
                    message=(
                        f"Step {node_id!r} fans out to {count} dependents, "
                        f"exceeding limit of {cfg.max_fan_out}."
                    ),
                )
            )

    return findings
