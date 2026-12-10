"""Topological DAG runner with retries, timeouts, artifact persistence, and abstain gate."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flowdag.dag import ExecutionDAG
from flowdag.evidence import ArtifactStore, enforce_evidence, extract_citations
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
from flowdag.planner import openai_compatible_complete
from flowdag.tools import (
    Registry,
    ToolContext,
    ToolError,
    ToolSafetyError,
    UnknownToolError,
    default_tool_registry,
    default_transform_registry,
)


class StepTimeoutError(TimeoutError):
    """Raised when a single step attempt exceeds its configured timeout_s."""


LLMResponder = Callable[
    [StepSpec, dict[str, dict[str, Any]], dict[str, Artifact]],
    str,
]


def grounded_stub_responder(
    step: StepSpec,
    upstream_outputs: dict[str, dict[str, Any]],
    upstream_artifacts: dict[str, Artifact],
) -> str:
    """Deterministic offline synthesizer that formats only verified upstream outputs."""
    data_deps = [
        dep_id
        for dep_id in step.depends_on
        if dep_id in upstream_outputs
        and f"art:{dep_id}" in upstream_artifacts
        and upstream_artifacts[f"art:{dep_id}"].status == StepStatus.SUCCEEDED
    ]
    if not data_deps:
        return "ABSTAIN: Insufficient evidence: no upstream tool or transform artifacts available."

    fragments: list[str] = []
    for dep_id in data_deps:
        out = upstream_outputs[dep_id]
        if "numeric_columns" in out and "row_count" in out:
            row_count = out["row_count"]
            col_count = out.get("column_count", len(out.get("columns", [])))
            metrics_parts: list[str] = []
            for col, stats in out["numeric_columns"].items():
                metrics_parts.append(
                    f"{col} (sum={stats['sum']:g}, mean={stats['mean']:g}, "
                    f"min={stats['min']:g}, max={stats['max']:g})"
                )
            metrics_str = "; ".join(metrics_parts) if metrics_parts else "no numeric columns"
            fragments.append(
                f"CSV summary: {row_count} rows across {col_count} columns; "
                f"{metrics_str} [art:{dep_id}]."
            )
        elif "chart_path" in out and "point_count" in out:
            chart_file = Path(str(out["chart_path"])).name
            fragments.append(
                f"Chart: plotted {out['point_count']} bars for {out['value_column']} "
                f"by {out['label_column']} ({chart_file}) [art:{dep_id}]."
            )
        elif "expression" in out and "result" in out:
            fragments.append(f"Computed result: {out['result']} [art:{dep_id}].")
        elif "word_count" in out and "line_count" in out:
            fragments.append(
                f"Text stats: {out['line_count']} lines, {out['word_count']} words, "
                f"{out['char_count']} chars [art:{dep_id}]."
            )
        elif "size_bytes" in out and "line_count" in out and "path" in out:
            fragments.append(
                f"Read {out['path']} ({out['line_count']} lines, "
                f"{out['size_bytes']} bytes) [art:{dep_id}]."
            )
        else:
            scalars = [
                f"{k}={v}"
                for k, v in out.items()
                if not k.startswith("_") and isinstance(v, int | float | str) and len(str(v)) <= 80
            ]
            detail = ", ".join(scalars) if scalars else f"keys={sorted(out.keys())}"
            fragments.append(f"Step {dep_id}: {detail} [art:{dep_id}].")

    return " ".join(fragments)


def openai_grounded_responder(
    step: StepSpec,
    upstream_outputs: dict[str, dict[str, Any]],
    upstream_artifacts: dict[str, Artifact],
) -> str:
    if not upstream_outputs:
        return "ABSTAIN: Insufficient evidence: no upstream artifacts available."
    evidence_view = {
        f"art:{dep_id}": {
            k: v for k, v in out.items() if k not in {"content", "body", "_extra_files"}
        }
        for dep_id, out in upstream_outputs.items()
    }
    prompt = (
        "You are a grounded synthesis step in flowdag.\n"
        "Rules:\n"
        "1. Use ONLY numbers and facts present in the upstream artifacts JSON below.\n"
        "2. Cite every used artifact inline as [art:<step_id>].\n"
        "3. If the artifacts cannot answer the prompt, output 'ABSTAIN: <reason>'.\n\n"
        f"Step prompt: {step.prompt}\n"
        f"Upstream artifacts:\n{json.dumps(evidence_view, indent=2)}\n"
    )
    return openai_compatible_complete(prompt)


class DAGRunner:
    """Executes a validated Plan in topological order with artifacts and abstain checks."""

    def __init__(
        self,
        workspace_root: Path | None = None,
        runs_root: Path | None = None,
        tools: Registry | None = None,
        transforms: Registry | None = None,
        llm_responder: LLMResponder | None = None,
        retry_backoff_s: float = 0.02,
        allow_private_hosts: bool = False,
        check_numeric_grounding: bool = True,
    ) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.runs_root = (runs_root or (self.workspace_root / ".flowdag" / "runs")).resolve()
        self.tools = tools or default_tool_registry()
        self.transforms = transforms or default_transform_registry()
        if llm_responder is not None:
            self.llm_responder = llm_responder
        elif os.environ.get("FLOWDAG_LLM_API_KEY"):
            self.llm_responder = openai_grounded_responder
        else:
            self.llm_responder = grounded_stub_responder
        self.retry_backoff_s = retry_backoff_s
        self.allow_private_hosts = allow_private_hosts
        self.check_numeric_grounding = check_numeric_grounding

    def _execute_once(
        self,
        step: StepSpec,
        store: ArtifactStore,
        succeeded_outputs: dict[str, dict[str, Any]],
        artifacts_by_id: dict[str, Artifact],
    ) -> dict[str, Any]:
        dep_outputs = {
            dep: succeeded_outputs[dep] for dep in step.depends_on if dep in succeeded_outputs
        }
        ctx = ToolContext(
            workspace_root=self.workspace_root,
            artifacts_dir=store.artifacts_dir,
            step_id=step.id,
            upstream_outputs=dep_outputs,
            allow_private_hosts=self.allow_private_hosts,
        )
        if step.kind == StepKind.TOOL:
            if not step.tool:
                raise ToolError(f"Step {step.id!r} is missing a tool name.")
            return self.tools.invoke(step.tool, step.params, ctx)
        if step.kind == StepKind.TRANSFORM:
            if not step.transform:
                raise ToolError(f"Step {step.id!r} is missing a transform name.")
            return self.transforms.invoke(step.transform, step.params, ctx)
        response_text = self.llm_responder(step, dep_outputs, artifacts_by_id)
        return {"response": response_text}

    def _run_step_with_timeout(
        self,
        fn: Callable[[], dict[str, Any]],
        step: StepSpec,
    ) -> dict[str, Any]:
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(fn)
            raw_output = future.result(timeout=step.timeout_s)
        except FuturesTimeoutError as exc:
            executor.shutdown(wait=False, cancel_futures=True)
            raise StepTimeoutError(
                f"Step {step.id!r} exceeded timeout of {step.timeout_s}s."
            ) from exc
        except Exception:
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        else:
            executor.shutdown(wait=True)
            return raw_output

    def run(
        self,
        plan: Plan,
        run_dir: Path | None = None,
        on_step_complete: Callable[[StepResult], None] | None = None,
    ) -> RunRecord:
        dag = ExecutionDAG(plan)
        ordered_steps = dag.topological_order()

        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        target_run_dir = (run_dir or (self.runs_root / run_id)).resolve()
        store = ArtifactStore(target_run_dir)

        results_by_id: dict[str, StepResult] = {}
        artifacts_by_id: dict[str, Artifact] = {}
        succeeded_outputs: dict[str, dict[str, Any]] = {}
        ordered_results: list[StepResult] = []

        for step in ordered_steps:
            failed_deps = [
                dep
                for dep in step.depends_on
                if dep not in results_by_id
                or results_by_id[dep].status != StepStatus.SUCCEEDED
            ]
            if failed_deps:
                skip_msg = (
                    f"Skipped because upstream step(s) did not succeed: {', '.join(failed_deps)}"
                )
                art = store.write(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.SKIPPED,
                    payload={"error": skip_msg},
                )
                artifacts_by_id[art.artifact_id] = art
                res = StepResult(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.SKIPPED,
                    attempts=0,
                    duration_ms=0.0,
                    artifact_id=art.artifact_id,
                    artifact_path=art.path,
                    output={},
                    error=skip_msg,
                )
                results_by_id[step.id] = res
                ordered_results.append(res)
                if on_step_complete:
                    on_step_complete(res)
                continue

            max_attempts = 1 + step.retries
            attempts = 0
            last_error: str | None = None
            raw_output: dict[str, Any] | None = None
            started = time.perf_counter()

            while attempts < max_attempts:
                attempts += 1
                try:

                    def _attempt(step_spec: StepSpec = step) -> dict[str, Any]:
                        return self._execute_once(
                            step_spec, store, succeeded_outputs, artifacts_by_id
                        )

                    raw_output = self._run_step_with_timeout(_attempt, step)
                    last_error = None
                    break
                except (ToolSafetyError, UnknownToolError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    if attempts < max_attempts and self.retry_backoff_s > 0:
                        time.sleep(self.retry_backoff_s)

            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)

            if last_error is None and raw_output is not None:
                clean_output = dict(raw_output)
                extra_files = [str(p) for p in clean_output.pop("_extra_files", [])]
                art = store.write(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.SUCCEEDED,
                    payload=clean_output,
                    extra_files=extra_files,
                )
                artifacts_by_id[art.artifact_id] = art
                succeeded_outputs[step.id] = clean_output
                res = StepResult(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.SUCCEEDED,
                    attempts=attempts,
                    duration_ms=duration_ms,
                    artifact_id=art.artifact_id,
                    artifact_path=art.path,
                    output=clean_output,
                    error=None,
                )
            else:
                err_text = last_error or "Unknown step failure"
                art = store.write(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.FAILED,
                    payload={"error": err_text},
                )
                artifacts_by_id[art.artifact_id] = art
                res = StepResult(
                    step_id=step.id,
                    kind=step.kind,
                    status=StepStatus.FAILED,
                    attempts=attempts,
                    duration_ms=duration_ms,
                    artifact_id=art.artifact_id,
                    artifact_path=art.path,
                    output={},
                    error=err_text,
                )

            results_by_id[step.id] = res
            ordered_results.append(res)
            if on_step_complete:
                on_step_complete(res)

        final_answer = self._build_final_answer(
            ordered_steps=ordered_steps,
            results_by_id=results_by_id,
            artifacts_by_id=artifacts_by_id,
            succeeded_outputs=succeeded_outputs,
        )

        record = RunRecord(
            run_id=run_id,
            created_at=datetime.now(UTC).isoformat(),
            run_dir=str(target_run_dir),
            plan=plan,
            execution_order=[s.id for s in ordered_steps],
            steps=ordered_results,
            final_answer=final_answer,
        )
        (target_run_dir / "run.json").write_text(
            json.dumps(record.model_dump(), indent=2) + "\n", encoding="utf-8"
        )
        return record

    def _build_final_answer(
        self,
        ordered_steps: list[StepSpec],
        results_by_id: dict[str, StepResult],
        artifacts_by_id: dict[str, Artifact],
        succeeded_outputs: dict[str, dict[str, Any]],
    ) -> FinalAnswer:
        failed = [r for r in results_by_id.values() if r.status == StepStatus.FAILED]
        sink = ordered_steps[-1]

        if sink.kind == StepKind.LLM:
            sink_result = results_by_id[sink.id]
            if sink_result.status != StepStatus.SUCCEEDED:
                cause = failed[0].error if failed else sink_result.error
                return FinalAnswer(
                    abstained=True,
                    answer="",
                    citations=[],
                    reason=f"Cannot produce grounded answer: {cause}",
                )
            raw_text = str(sink_result.output.get("response", "")).strip()
            if raw_text.upper().startswith("ABSTAIN:"):
                reason = raw_text.split(":", 1)[1].strip()
                return enforce_evidence(
                    FinalAnswer(abstained=True, reason=reason),
                    artifacts=artifacts_by_id,
                    sink_step_id=sink.id,
                    check_numeric_grounding=self.check_numeric_grounding,
                )
            candidate = FinalAnswer(
                abstained=False,
                answer=raw_text,
                citations=extract_citations(raw_text),
            )
            return enforce_evidence(
                candidate,
                artifacts=artifacts_by_id,
                sink_step_id=sink.id,
                check_numeric_grounding=self.check_numeric_grounding,
            )

        if failed:
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=f"Execution failed at step {failed[0].step_id!r}: {failed[0].error}",
            )

        dep_ids = [s.id for s in ordered_steps if s.id in succeeded_outputs]
        synth_step = StepSpec(
            id="_synth",
            kind=StepKind.LLM,
            prompt="Synthesize grounded outputs.",
            depends_on=dep_ids,
        )
        text = grounded_stub_responder(synth_step, succeeded_outputs, artifacts_by_id)
        if text.upper().startswith("ABSTAIN:"):
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=text.split(":", 1)[1].strip(),
            )
        return enforce_evidence(
            FinalAnswer(
                abstained=False,
                answer=text,
                citations=extract_citations(text),
            ),
            artifacts=artifacts_by_id,
            sink_step_id=None,
            check_numeric_grounding=self.check_numeric_grounding,
        )
