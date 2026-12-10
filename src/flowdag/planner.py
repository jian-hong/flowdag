"""Rule-based and LLM-backed planners producing validated execution DAGs."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from flowdag.dag import ExecutionDAG
from flowdag.models import Plan, StepKind, StepSpec
from flowdag.tools import ToolSafetyError, validate_http_url_target

_URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+")
_CSV_PATH_PATTERN = re.compile(r"([A-Za-z0-9_./-]+\.csv)\b", re.IGNORECASE)
_FILE_PATH_PATTERN = re.compile(
    r"([A-Za-z0-9_./-]+\.(?:txt|md|json|log|yaml|yml|toml|py))\b", re.IGNORECASE
)
_MATH_EXPR_PATTERN = re.compile(
    r"(?:calculate|compute|evaluate|eval)\s+`?([0-9+\-*/()., _A-Za-z]+)`?",
    re.IGNORECASE,
)
_PLOT_KEYWORDS = ("plot", "chart", "graph", "bar", "visual")


class Planner(Protocol):
    def plan(self, task: str, input_path: str | None = None) -> Plan: ...


class RuleBasedPlanner:
    """Deterministic offline planner that maps common analytical tasks into a typed DAG."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()

    def _resolve_csv_path(self, task: str, input_path: str | None) -> str | None:
        if input_path and input_path.lower().endswith(".csv"):
            return input_path
        match = _CSV_PATH_PATTERN.search(task)
        if match:
            return match.group(1)
        if "csv" in task.lower():
            sample = self.workspace_root / "examples" / "sales.csv"
            if sample.is_file():
                return "examples/sales.csv"
        return None

    def plan(self, task: str, input_path: str | None = None) -> Plan:
        cleaned = task.strip()
        if not cleaned:
            raise ValueError("Task must be a non-empty string.")
        lower = cleaned.lower()

        csv_path = self._resolve_csv_path(cleaned, input_path)
        if csv_path or "csv" in lower:
            target_csv = csv_path or (input_path or "missing.csv")
            wants_chart = any(kw in lower for kw in _PLOT_KEYWORDS)
            steps: list[StepSpec] = [
                StepSpec(
                    id="read_csv",
                    kind=StepKind.TOOL,
                    description=f"Read CSV data from {target_csv}",
                    tool="file_read",
                    params={"path": target_csv},
                    depends_on=[],
                ),
                StepSpec(
                    id="profile_csv",
                    kind=StepKind.TRANSFORM,
                    description="Compute exact row count and numeric column statistics",
                    transform="csv_summary",
                    params={"source_step": "read_csv"},
                    depends_on=["read_csv"],
                ),
            ]
            llm_deps = ["profile_csv"]
            if wants_chart:
                steps.append(
                    StepSpec(
                        id="plot_chart",
                        kind=StepKind.TRANSFORM,
                        description="Render SVG bar chart from CSV summary statistics",
                        transform="svg_bar_chart",
                        params={"source_step": "profile_csv"},
                        depends_on=["profile_csv"],
                    )
                )
                llm_deps.append("plot_chart")

            steps.append(
                StepSpec(
                    id="draft_answer",
                    kind=StepKind.LLM,
                    description="Synthesize grounded CSV summary citing upstream artifacts",
                    prompt=(
                        "Summarize the CSV metrics and any generated chart strictly from "
                        "upstream artifacts without inventing numbers."
                    ),
                    depends_on=llm_deps,
                )
            )
            plan = Plan(task=cleaned, steps=steps)
            ExecutionDAG(plan)
            return plan

        url_match = _URL_PATTERN.search(cleaned)
        if url_match:
            url = url_match.group(0).rstrip(".,;)")
            try:
                validate_http_url_target(url, allow_private_hosts=False)
            except ToolSafetyError:
                url_match = None
        if url_match:
            url = url_match.group(0).rstrip(".,;)")
            plan = Plan(
                task=cleaned,
                steps=[
                    StepSpec(
                        id="fetch_url",
                        kind=StepKind.TOOL,
                        description=f"Fetch HTTP resource {url}",
                        tool="http_get",
                        params={"url": url},
                        retries=1,
                    ),
                    StepSpec(
                        id="analyze_body",
                        kind=StepKind.TRANSFORM,
                        description="Compute text statistics for HTTP response body",
                        transform="text_stats",
                        params={"source_step": "fetch_url"},
                        depends_on=["fetch_url"],
                    ),
                    StepSpec(
                        id="draft_answer",
                        kind=StepKind.LLM,
                        description="Summarize fetched document with artifact citations",
                        prompt="Summarize the fetched response using only upstream artifacts.",
                        depends_on=["fetch_url", "analyze_body"],
                    ),
                ],
            )
            ExecutionDAG(plan)
            return plan

        file_path = input_path
        if not file_path:
            file_match = _FILE_PATH_PATTERN.search(cleaned)
            if file_match:
                file_path = file_match.group(1)

        if file_path:
            plan = Plan(
                task=cleaned,
                steps=[
                    StepSpec(
                        id="read_file",
                        kind=StepKind.TOOL,
                        description=f"Read file {file_path}",
                        tool="file_read",
                        params={"path": file_path},
                    ),
                    StepSpec(
                        id="analyze_text",
                        kind=StepKind.TRANSFORM,
                        description="Compute line, word, and character counts",
                        transform="text_stats",
                        params={"source_step": "read_file"},
                        depends_on=["read_file"],
                    ),
                    StepSpec(
                        id="draft_answer",
                        kind=StepKind.LLM,
                        description="Summarize file contents citing artifacts",
                        prompt="Summarize the file statistics and content with citations.",
                        depends_on=["read_file", "analyze_text"],
                    ),
                ],
            )
            ExecutionDAG(plan)
            return plan

        math_match = _MATH_EXPR_PATTERN.search(cleaned)
        if math_match:
            expr = math_match.group(1).strip()
            plan = Plan(
                task=cleaned,
                steps=[
                    StepSpec(
                        id="eval_expr",
                        kind=StepKind.TOOL,
                        description=f"Evaluate expression {expr!r} in AST sandbox",
                        tool="python_eval",
                        params={"expression": expr},
                    ),
                    StepSpec(
                        id="draft_answer",
                        kind=StepKind.LLM,
                        description="Report computed value with artifact citation",
                        prompt="State the exact computed value citing the evaluation artifact.",
                        depends_on=["eval_expr"],
                    ),
                ],
            )
            ExecutionDAG(plan)
            return plan

        plan = Plan(
            task=cleaned,
            steps=[
                StepSpec(
                    id="assess_task",
                    kind=StepKind.LLM,
                    description="Check whether grounded evidence exists for the task",
                    prompt=(
                        "Answer only if upstream evidence artifacts support the claim; "
                        "otherwise abstain."
                    ),
                    depends_on=[],
                )
            ],
        )
        ExecutionDAG(plan)
        return plan


_PLANNER_SYSTEM_PROMPT = """You are a DAG planner for flowdag.
Return ONLY valid JSON matching this schema:
{
  "version": "1.0",
  "task": "<original task>",
  "steps": [
    {
      "id": "<alphanumeric_id>",
      "kind": "tool" | "transform" | "llm",
      "description": "<short description>",
      "tool": "<tool_name if kind == tool>",
      "transform": "<transform_name if kind == transform>",
      "prompt": "<prompt if kind == llm>",
      "params": {},
      "depends_on": ["<upstream_id>"],
      "retries": 0,
      "timeout_s": 10.0
    }
  ]
}
"""


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


class LLMPlanner:
    """Planner that delegates DAG synthesis to an injected or OpenAI-compatible LLM."""

    def __init__(
        self,
        complete_fn: Callable[[str], str],
        available_tools: list[str] | None = None,
        available_transforms: list[str] | None = None,
    ) -> None:
        self._complete_fn = complete_fn
        self._tools = available_tools or ["file_read", "http_get", "python_eval"]
        self._transforms = available_transforms or [
            "csv_summary",
            "svg_bar_chart",
            "text_stats",
        ]

    def plan(self, task: str, input_path: str | None = None) -> Plan:
        cleaned = task.strip()
        if not cleaned:
            raise ValueError("Task must be a non-empty string.")
        input_hint = f"\nInput path: {input_path}" if input_path else ""
        prompt = (
            f"{_PLANNER_SYSTEM_PROMPT}\n"
            f"Available tools: {', '.join(self._tools)}\n"
            f"Available transforms: {', '.join(self._transforms)}\n"
            f"Task: {cleaned}{input_hint}\n"
        )
        raw_json = _strip_json_fences(self._complete_fn(prompt))
        plan = Plan.model_validate_json(raw_json)
        ExecutionDAG(plan)
        return plan


def openai_compatible_complete(prompt: str) -> str:
    """Minimal stdlib client for OpenAI-compatible /chat/completions endpoints."""
    api_key = os.environ.get("FLOWDAG_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("FLOWDAG_LLM_API_KEY is not set.")
    base_url = os.environ.get("FLOWDAG_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("FLOWDAG_LLM_MODEL", "gpt-4o-mini")
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30.0) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        return str(payload["choices"][0]["message"]["content"])


def build_default_planner(workspace_root: Path | None = None) -> Planner:
    if os.environ.get("FLOWDAG_LLM_API_KEY"):
        return LLMPlanner(openai_compatible_complete)
    return RuleBasedPlanner(workspace_root=workspace_root)
