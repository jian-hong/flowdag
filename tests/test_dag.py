from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowdag.dag import (
    CycleDetectedError,
    DuplicateStepError,
    ExecutionDAG,
    UnknownDependencyError,
)
from flowdag.mermaid import plan_to_mermaid
from flowdag.models import Plan, StepKind, StepResult, StepSpec, StepStatus


def test_topological_order_diamond_dag() -> None:
    plan = Plan(
        task="diamond pipeline",
        steps=[
            StepSpec(id="sink", kind=StepKind.LLM, prompt="done", depends_on=["left", "right"]),
            StepSpec(id="right", kind=StepKind.TRANSFORM, transform="t2", depends_on=["root"]),
            StepSpec(id="left", kind=StepKind.TRANSFORM, transform="t1", depends_on=["root"]),
            StepSpec(id="root", kind=StepKind.TOOL, tool="file_read", depends_on=[]),
        ],
    )
    ordered_ids = [s.id for s in ExecutionDAG(plan).topological_order()]
    assert ordered_ids[0] == "root"
    assert ordered_ids[-1] == "sink"
    assert ordered_ids[1:3] == ["right", "left"]


def test_cycle_detection_self_loop() -> None:
    plan = Plan(
        task="self loop",
        steps=[
            StepSpec(id="alpha", kind=StepKind.TOOL, tool="file_read", depends_on=["alpha"]),
        ],
    )
    with pytest.raises(CycleDetectedError) as exc_info:
        ExecutionDAG(plan)
    assert exc_info.value.cycle == ["alpha", "alpha"]


def test_cycle_detection_multi_step_cycle() -> None:
    plan = Plan(
        task="three step loop",
        steps=[
            StepSpec(id="a", kind=StepKind.TOOL, tool="file_read", depends_on=["c"]),
            StepSpec(id="b", kind=StepKind.TRANSFORM, transform="csv_summary", depends_on=["a"]),
            StepSpec(id="c", kind=StepKind.LLM, prompt="summarize", depends_on=["b"]),
        ],
    )
    with pytest.raises(CycleDetectedError) as exc_info:
        ExecutionDAG(plan)
    cycle = exc_info.value.cycle
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {"a", "b", "c"}


def test_duplicate_step_id_rejected() -> None:
    plan = Plan(
        task="dup steps",
        steps=[
            StepSpec(id="dup", kind=StepKind.TOOL, tool="file_read"),
            StepSpec(id="dup", kind=StepKind.LLM, prompt="hi"),
        ],
    )
    with pytest.raises(DuplicateStepError, match="dup"):
        ExecutionDAG(plan)


def test_unknown_dependency_rejected() -> None:
    plan = Plan(
        task="missing dep",
        steps=[
            StepSpec(id="step1", kind=StepKind.LLM, prompt="hi", depends_on=["ghost"]),
        ],
    )
    with pytest.raises(UnknownDependencyError, match="ghost"):
        ExecutionDAG(plan)


def test_step_spec_kind_validation() -> None:
    with pytest.raises(ValidationError, match="requires a 'tool' name"):
        StepSpec(id="bad_tool", kind=StepKind.TOOL)
    with pytest.raises(ValidationError, match="requires a 'transform' name"):
        StepSpec(id="bad_tx", kind=StepKind.TRANSFORM)
    with pytest.raises(ValidationError, match="requires a 'prompt' string"):
        StepSpec(id="bad_llm", kind=StepKind.LLM)
    with pytest.raises(ValidationError, match="Invalid step id"):
        StepSpec(id="../escape", kind=StepKind.TOOL, tool="file_read")


def test_mermaid_export_structure_and_status_tags() -> None:
    plan = Plan(
        task="mermaid check",
        steps=[
            StepSpec(id="s1", kind=StepKind.TOOL, tool="file_read"),
            StepSpec(id="s2", kind=StepKind.TRANSFORM, transform="csv_summary", depends_on=["s1"]),
            StepSpec(id="s3", kind=StepKind.LLM, prompt="answer", depends_on=["s2"]),
        ],
    )
    results = {
        "s1": StepResult(
            step_id="s1",
            kind=StepKind.TOOL,
            status=StepStatus.SUCCEEDED,
            attempts=1,
            duration_ms=1.2,
            artifact_id="art:s1",
            artifact_path="/tmp/s1.json",
        )
    }
    diagram = plan_to_mermaid(plan, results=results)
    lines = diagram.splitlines()
    assert lines[0] == "flowchart TD"
    assert any('s1["s1 (tool: file_read) [ok]"]' in line for line in lines)
    assert any("s2{{s2 (transform: csv_summary)}}" in line for line in lines)
    assert any("s1 --> s2" in line for line in lines)
    assert any("s2 --> s3" in line for line in lines)
