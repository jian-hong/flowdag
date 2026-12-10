from __future__ import annotations

from pathlib import Path

from flowdag.evidence import ArtifactStore, enforce_evidence
from flowdag.models import FinalAnswer, StepKind, StepStatus


def test_artifact_store_persists_sha256_and_roundtrips(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    written = store.write(
        step_id="step_a",
        kind=StepKind.TOOL,
        status=StepStatus.SUCCEEDED,
        payload={"rows": 5, "total": 125.5},
    )
    assert written.artifact_id == "art:step_a"
    assert len(written.sha256) == 64
    loaded = store.read("art:step_a")
    assert loaded == written


def test_enforce_evidence_accepts_grounded_answer_with_citations(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    art = store.write(
        step_id="profile",
        kind=StepKind.TRANSFORM,
        status=StepStatus.SUCCEEDED,
        payload={"row_count": 4, "total": 200.0},
    )
    candidate = FinalAnswer(
        abstained=False,
        answer="Processed 4 rows with total 200 [art:profile].",
    )
    verified = enforce_evidence(candidate, {"art:profile": art}, sink_step_id="draft")
    assert verified.abstained is False
    assert verified.citations == ["art:profile"]
    assert "[art:profile]" in verified.answer


def test_enforce_evidence_abstains_when_missing_citations(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    art = store.write(
        step_id="profile",
        kind=StepKind.TRANSFORM,
        status=StepStatus.SUCCEEDED,
        payload={"row_count": 4},
    )
    candidate = FinalAnswer(abstained=False, answer="Processed 4 rows without citing.")
    verified = enforce_evidence(candidate, {"art:profile": art}, sink_step_id="draft")
    assert verified.abstained is True
    assert verified.citations == []
    assert "did not cite" in (verified.reason or "")


def test_enforce_evidence_abstains_on_unknown_artifact_citation(tmp_path: Path) -> None:
    candidate = FinalAnswer(
        abstained=False,
        answer="Value is 10 [art:nonexistent].",
    )
    verified = enforce_evidence(candidate, {}, sink_step_id="draft")
    assert verified.abstained is True
    assert "unknown artifact" in (verified.reason or "").lower()


def test_enforce_evidence_abstains_on_failed_step_citation(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    failed_art = store.write(
        step_id="fetch",
        kind=StepKind.TOOL,
        status=StepStatus.FAILED,
        payload={"error": "connection refused"},
    )
    candidate = FinalAnswer(
        abstained=False,
        answer="Fetched result successfully [art:fetch].",
    )
    verified = enforce_evidence(candidate, {"art:fetch": failed_art}, sink_step_id="draft")
    assert verified.abstained is True
    assert "non-succeeded" in (verified.reason or "")


def test_enforce_evidence_abstains_on_self_citation_or_llm_only(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    self_art = store.write(
        step_id="draft",
        kind=StepKind.LLM,
        status=StepStatus.SUCCEEDED,
        payload={"response": "circular"},
    )
    other_llm_art = store.write(
        step_id="brainstorm",
        kind=StepKind.LLM,
        status=StepStatus.SUCCEEDED,
        payload={"response": "unverified opinion"},
    )

    self_cited = enforce_evidence(
        FinalAnswer(abstained=False, answer="Self grounded [art:draft]."),
        {"art:draft": self_art},
        sink_step_id="draft",
    )
    assert self_cited.abstained is True
    assert "self-citation" in (self_cited.reason or "").lower()

    llm_only = enforce_evidence(
        FinalAnswer(abstained=False, answer="Opinion only [art:brainstorm]."),
        {"art:brainstorm": other_llm_art},
        sink_step_id="draft",
    )
    assert llm_only.abstained is True
    assert "no tool or transform" in (llm_only.reason or "").lower()


def test_enforce_evidence_abstains_on_invented_numbers(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    art = store.write(
        step_id="profile",
        kind=StepKind.TRANSFORM,
        status=StepStatus.SUCCEEDED,
        payload={"row_count": 4, "revenue_sum": 198500.0},
    )
    hallucinated = FinalAnswer(
        abstained=False,
        answer="Processed 4 rows with revenue 999999 [art:profile].",
    )
    verified = enforce_evidence(hallucinated, {"art:profile": art}, sink_step_id="draft")
    assert verified.abstained is True
    assert "999999" in (verified.reason or "")
