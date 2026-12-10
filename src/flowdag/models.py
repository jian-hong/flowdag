"""Pydantic schemas for plans, execution artifacts, and grounded final answers."""

from __future__ import annotations

import json
import re
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

STEP_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class StepKind(StrEnum):
    TOOL = "tool"
    TRANSFORM = "transform"
    LLM = "llm"


class StepStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class StepSpec(BaseModel):
    """Single node in an execution plan DAG."""

    id: str
    kind: StepKind
    description: str = ""
    depends_on: list[str] = Field(default_factory=list)
    tool: str | None = None
    transform: str | None = None
    prompt: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    retries: int = Field(default=0, ge=0, le=10)
    timeout_s: float = Field(default=10.0, gt=0.0, le=300.0)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not STEP_ID_PATTERN.match(value):
            raise ValueError(
                f"Invalid step id {value!r}; expected alphanumeric, '_' or '-' (1..64 chars)."
            )
        return value

    @model_validator(mode="after")
    def _validate_kind_fields(self) -> StepSpec:
        if self.kind == StepKind.TOOL and not self.tool:
            raise ValueError(f"Step {self.id!r} of kind 'tool' requires a 'tool' name.")
        if self.kind == StepKind.TRANSFORM and not self.transform:
            raise ValueError(f"Step {self.id!r} of kind 'transform' requires a 'transform' name.")
        if self.kind == StepKind.LLM and not self.prompt:
            raise ValueError(f"Step {self.id!r} of kind 'llm' requires a 'prompt' string.")
        return self


class Plan(BaseModel):
    """Human-editable JSON execution plan representing a typed DAG of steps."""

    version: str = "1.0"
    task: str = Field(min_length=1)
    steps: list[StepSpec] = Field(min_length=1)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.model_dump(exclude_none=True), indent=indent) + "\n"

    @classmethod
    def from_json(cls, source: str | Path) -> Plan:
        raw = source.read_text(encoding="utf-8") if isinstance(source, Path) else source
        return cls.model_validate_json(raw)


class Artifact(BaseModel):
    """Persisted step output stored on disk with content digest."""

    artifact_id: str
    step_id: str
    kind: StepKind
    status: StepStatus
    created_at: str
    sha256: str
    path: str
    extra_files: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class StepResult(BaseModel):
    """Runtime outcome for a single DAG step."""

    step_id: str
    kind: StepKind
    status: StepStatus
    attempts: int = Field(ge=0)
    duration_ms: float = Field(ge=0.0)
    artifact_id: str
    artifact_path: str
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class FinalAnswer(BaseModel):
    """Grounded final response that either cites upstream artifacts or abstains."""

    abstained: bool
    answer: str = ""
    citations: list[str] = Field(default_factory=list)
    reason: str | None = None


class RunRecord(BaseModel):
    """Full execution manifest written to <run_dir>/run.json."""

    run_id: str
    created_at: str
    run_dir: str
    plan: Plan
    execution_order: list[str]
    steps: list[StepResult]
    final_answer: FinalAnswer
