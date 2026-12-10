from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowdag.cli import main


def test_cli_run_csv_summary_and_chart_end_to_end(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_file = tmp_path / "metrics.csv"
    csv_file.write_text(
        "month,signups,churn\nJan,120,8\nFeb,150,10\nMar,180,9\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "run_out"

    rc = main(
        [
            "run",
            "summarize metrics.csv and plot a chart",
            "--workspace",
            str(tmp_path),
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "flowchart TD" in captured.out
    assert "sum=450" in captured.out
    assert "mean=150" in captured.out
    assert "art:profile_csv" in captured.out
    assert "art:plot_chart" in captured.out
    assert (out_dir / "artifacts" / "plot_chart.svg").is_file()
    assert (out_dir / "run.json").is_file()


def test_cli_plan_edit_validate_and_run_human_editable_json(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plan_file = tmp_path / "plan.json"
    rc_plan = main(
        [
            "plan",
            "calculate (40 + 60) * 3",
            "--workspace",
            str(tmp_path),
            "--output",
            str(plan_file),
        ]
    )
    assert rc_plan == 0
    capsys.readouterr()

    edited = json.loads(plan_file.read_text(encoding="utf-8"))
    edited["steps"][0]["params"]["expression"] = "(40 + 60) * 4"
    edited["steps"][0]["retries"] = 1
    plan_file.write_text(json.dumps(edited, indent=2), encoding="utf-8")

    rc_val = main(["validate", str(plan_file)])
    assert rc_val == 0
    val_out = capsys.readouterr().out
    assert "Topological order: eval_expr -> draft_answer" in val_out

    rc_run = main(
        [
            "run",
            "--plan",
            str(plan_file),
            "--workspace",
            str(tmp_path),
            "--out-dir",
            str(tmp_path / "edited_run"),
            "--json",
        ]
    )
    assert rc_run == 0
    run_payload = json.loads(capsys.readouterr().out)
    assert run_payload["final_answer"]["abstained"] is False
    assert "400" in run_payload["final_answer"]["answer"]
    assert run_payload["final_answer"]["citations"] == ["art:eval_expr"]


def test_cli_run_invalid_plan_file_returns_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing.json"
    rc = main(["run", "--plan", str(missing), "--workspace", str(tmp_path)])
    assert rc == 1
    assert "INVALID PLAN" in capsys.readouterr().err


def test_cli_validate_rejects_cyclic_json_plan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cyclic = {
        "version": "1.0",
        "task": "broken cycle",
        "steps": [
            {
                "id": "s1",
                "kind": "tool",
                "tool": "file_read",
                "params": {"path": "a.txt"},
                "depends_on": ["s2"],
            },
            {
                "id": "s2",
                "kind": "llm",
                "prompt": "summarize",
                "depends_on": ["s1"],
            },
        ],
    }
    bad_file = tmp_path / "cyclic.json"
    bad_file.write_text(json.dumps(cyclic), encoding="utf-8")

    rc = main(["validate", str(bad_file)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "Cycle detected" in err
