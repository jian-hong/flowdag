"""flowdag: minimal agent orchestrator with DAG planning, artifacts, and abstain rules."""

from flowdag.dag import (
    CycleDetectedError,
    DAGValidationError,
    DuplicateStepError,
    ExecutionDAG,
    UnknownDependencyError,
)
from flowdag.evidence import ArtifactStore, enforce_evidence, extract_citations
from flowdag.mermaid import plan_to_mermaid
from flowdag.models import (
    Artifact,
    FinalAnswer,
    Plan,
    RunRecord,
    StepKind,
    StepResult,
    StepSpec,
    StepStatus,
)
from flowdag.planner import LLMPlanner, RuleBasedPlanner, build_default_planner
from flowdag.runner import DAGRunner, StepTimeoutError
from flowdag.tools import (
    Registry,
    ToolContext,
    ToolError,
    ToolSafetyError,
    UnknownToolError,
    default_tool_registry,
    default_transform_registry,
    safe_eval_expr,
)

__all__ = [
    "Artifact",
    "ArtifactStore",
    "CycleDetectedError",
    "DAGRunner",
    "DAGValidationError",
    "DuplicateStepError",
    "ExecutionDAG",
    "FinalAnswer",
    "LLMPlanner",
    "Plan",
    "Registry",
    "RuleBasedPlanner",
    "RunRecord",
    "StepKind",
    "StepResult",
    "StepSpec",
    "StepStatus",
    "StepTimeoutError",
    "ToolContext",
    "ToolError",
    "ToolSafetyError",
    "UnknownDependencyError",
    "UnknownToolError",
    "build_default_planner",
    "default_tool_registry",
    "default_transform_registry",
    "enforce_evidence",
    "extract_citations",
    "plan_to_mermaid",
    "safe_eval_expr",
]

__version__ = "0.1.0"
