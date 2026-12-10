"""Mermaid flowchart exporter for execution plans and step statuses."""

from __future__ import annotations

from flowdag.dag import ExecutionDAG
from flowdag.models import Plan, StepKind, StepResult, StepStatus

_STATUS_TAG: dict[StepStatus, str] = {
    StepStatus.SUCCEEDED: "ok",
    StepStatus.FAILED: "failed",
    StepStatus.SKIPPED: "skipped",
}


def _escape_mermaid_label(text: str) -> str:
    return text.replace('"', "'").replace("\n", " ").strip()


def plan_to_mermaid(
    plan: Plan,
    results: dict[str, StepResult] | None = None,
) -> str:
    """Render a validated Plan as a Mermaid top-down flowchart."""
    ExecutionDAG(plan)
    lines: list[str] = ["flowchart TD"]

    for step in plan.steps:
        if step.kind == StepKind.TOOL:
            detail = f"tool: {step.tool}"
        elif step.kind == StepKind.TRANSFORM:
            detail = f"transform: {step.transform}"
        else:
            detail = "llm"

        status_suffix = ""
        if results and step.id in results:
            tag = _STATUS_TAG.get(results[step.id].status, results[step.id].status.value)
            status_suffix = f" [{tag}]"

        label = _escape_mermaid_label(f"{step.id} ({detail}){status_suffix}")
        if step.kind == StepKind.LLM:
            lines.append(f'    {step.id}(["{label}"])')
        elif step.kind == StepKind.TRANSFORM:
            lines.append(f"    {step.id}{{{{{label}}}}}")
        else:
            lines.append(f'    {step.id}["{label}"]')

    for step in plan.steps:
        for dep in step.depends_on:
            lines.append(f"    {dep} --> {step.id}")

    return "\n".join(lines)
