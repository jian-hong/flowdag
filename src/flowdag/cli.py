"""Command-line interface for planning, validating, and running flowdag plans."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flowdag.dag import DAGValidationError, ExecutionDAG
from flowdag.graphviz import plan_to_dot
from flowdag.mermaid import plan_to_mermaid
from flowdag.models import Plan, StepResult, StepStatus
from flowdag.plan_lint import lint_plan
from flowdag.planner import build_default_planner
from flowdag.runner import DAGRunner


def _rel_or_str(path_str: str, root: Path) -> str:
    p = Path(path_str)
    try:
        return str(p.resolve().relative_to(root.resolve()))
    except ValueError:
        return path_str


def _cmd_plan(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    planner = build_default_planner(workspace_root=workspace)
    plan = planner.plan(args.task, input_path=args.input)

    if args.dot:
        output_text = plan_to_dot(plan)
    elif args.mermaid:
        output_text = plan_to_mermaid(plan) + "\n"
    else:
        output_text = plan.to_json(indent=2)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
        print(f"Wrote plan to {out_path}")
    else:
        sys.stdout.write(output_text)
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan_file)
    try:
        plan = Plan.from_json(plan_path)
        dag = ExecutionDAG(plan)
        ordered = [s.id for s in dag.topological_order()]
    except (OSError, ValueError, DAGValidationError) as exc:
        print(f"INVALID PLAN: {exc}", file=sys.stderr)
        return 1

    print(f"Valid plan for task: {plan.task}")
    print(f"Topological order: {' -> '.join(ordered)}")
    findings = lint_plan(plan)
    if findings:
        print("\nPlan lint findings:", file=sys.stderr)
        for finding in findings:
            print(f"  - [{finding.rule}] {finding.message}", file=sys.stderr)
    if args.dot_out:
        out_path = Path(args.dot_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(plan_to_dot(plan), encoding="utf-8")
        print(f"Wrote DOT graph to {out_path}")
    print("\n" + plan_to_mermaid(plan))
    if findings and args.strict_lint:
        return 1
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    if args.plan:
        try:
            plan = Plan.from_json(Path(args.plan))
        except (OSError, ValueError) as exc:
            print(f"INVALID PLAN: {exc}", file=sys.stderr)
            return 1
        if args.task:
            plan = plan.model_copy(update={"task": args.task})
    elif args.task:
        planner = build_default_planner(workspace_root=workspace)
        plan = planner.plan(args.task, input_path=args.input)
    else:
        print("Error: provide either a task string or --plan <plan.json>.", file=sys.stderr)
        return 2

    run_dir = Path(args.out_dir).resolve() if args.out_dir else None
    runner = DAGRunner(workspace_root=workspace)

    if args.json:
        record = runner.run(plan, run_dir=run_dir)
        print(json.dumps(record.model_dump(), indent=2))
        return 0 if not record.final_answer.abstained else 0

    print(f"Task: {plan.task}\n")
    print("Plan (Mermaid DAG):")
    print("```mermaid")
    print(plan_to_mermaid(plan))
    print("```\n")
    print("Executing steps:")

    def _report_step(res: StepResult) -> None:
        badge = {
            StepStatus.SUCCEEDED: "OK",
            StepStatus.FAILED: "FAIL",
            StepStatus.SKIPPED: "SKIP",
        }[res.status]
        rel_art = _rel_or_str(res.artifact_path, workspace)
        detail = f"attempts={res.attempts}, {res.duration_ms:.1f}ms -> {rel_art}"
        if res.error:
            detail += f" ({res.error})"
        print(f"  [{badge}] {res.step_id:<14} ({res.kind.value:<9}) {detail}")

    record = runner.run(plan, run_dir=run_dir, on_step_complete=_report_step)
    final = record.final_answer
    print("")
    if final.abstained:
        print(f"Final Answer: ABSTAINED -- {final.reason}")
    else:
        print(f"Final Answer: {final.answer}")
        print(f"Citations:    {', '.join(final.citations)}")
    print(f"Run Manifest: {_rel_or_str(str(Path(record.run_dir) / 'run.json'), workspace)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flowdag",
        description="Turn a natural-language task into a typed execution DAG with evidence.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Plan and execute a task (or execute an edited JSON plan)")
    p_run.add_argument("task", nargs="?", help="Natural-language task description")
    p_run.add_argument("-i", "--input", help="Optional input file path for the planner")
    p_run.add_argument("-p", "--plan", help="Execute an existing JSON plan file")
    p_run.add_argument("-o", "--out-dir", help="Directory where run artifacts are written")
    p_run.add_argument(
        "-w", "--workspace", default=".", help="Workspace root directory for file confinement"
    )
    p_run.add_argument("--json", action="store_true", help="Emit full RunRecord as JSON")
    p_run.set_defaults(func=_cmd_run)

    p_plan = sub.add_parser("plan", help="Generate a human-editable JSON plan without running it")
    p_plan.add_argument("task", help="Natural-language task description")
    p_plan.add_argument("-i", "--input", help="Optional input file path")
    p_plan.add_argument("-o", "--output", help="Write plan to file instead of stdout")
    p_plan.add_argument("--mermaid", action="store_true", help="Print Mermaid flowchart instead")
    p_plan.add_argument("--dot", action="store_true", help="Print Graphviz DOT instead of JSON")
    p_plan.add_argument("-w", "--workspace", default=".", help="Workspace root directory")
    p_plan.set_defaults(func=_cmd_plan)

    p_val = sub.add_parser("validate", help="Validate a JSON plan's schema and DAG acyclicity")
    p_val.add_argument("plan_file", help="Path to JSON plan file")
    p_val.add_argument(
        "--strict-lint",
        action="store_true",
        help="Exit with status 1 when static plan lint rules fail",
    )
    p_val.add_argument(
        "--dot-out",
        help="Write Graphviz DOT export for the plan to this path",
    )
    p_val.set_defaults(func=_cmd_validate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
