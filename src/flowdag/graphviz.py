"""Graphviz DOT exporter for execution plans."""

from __future__ import annotations

from flowdag.dag import ExecutionDAG
from flowdag.models import Plan, StepKind, StepResult, StepStatus

_STATUS_ATTR: dict[StepStatus, str] = {
    StepStatus.SUCCEEDED: ', style="filled", fillcolor="#dcfce7"',
    StepStatus.FAILED: ', style="filled", fillcolor="#fee2e2"',
    StepStatus.SKIPPED: ', style="filled", fillcolor="#f3f4f6"',
}


def _dot_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def plan_to_dot(
    plan: Plan,
    results: dict[str, StepResult] | None = None,
) -> str:
    """Render a validated Plan as a Graphviz digraph (DOT)."""
    ExecutionDAG(plan)
    lines: list[str] = [
        "digraph flowdag {",
        '  graph [rankdir=TD, bgcolor="white", fontname="Helvetica"];',
        '  node [fontname="Helvetica", fontsize=10];',
        '  edge [fontname="Helvetica", fontsize=9];',
    ]

    for step in plan.steps:
        if step.kind == StepKind.TOOL:
            detail = f"tool: {step.tool}"
            shape = "box"
        elif step.kind == StepKind.TRANSFORM:
            detail = f"transform: {step.transform}"
            shape = "diamond"
        else:
            detail = "llm"
            shape = "ellipse"

        status_suffix = ""
        style_attrs = ""
        if results and step.id in results:
            tag = results[step.id].status.value
            status_suffix = f" [{tag}]"
            style_attrs = _STATUS_ATTR.get(results[step.id].status, "")

        label = _dot_escape(f"{step.id}\\n({detail}){status_suffix}")
        lines.append(f'  {step.id} [label="{label}", shape={shape}{style_attrs}];')

    for step in plan.steps:
        for dep in step.depends_on:
            lines.append(f"  {dep} -> {step.id};")

    lines.append("}")
    return "\n".join(lines) + "\n"
