"""Artifact storage and evidence-or-abstain verification."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flowdag.models import STEP_ID_PATTERN, Artifact, FinalAnswer, StepKind, StepStatus

CITATION_PATTERN = re.compile(r"\[art:([A-Za-z0-9][A-Za-z0-9_-]{0,63})\]")
_PATH_TOKEN_PATTERN = re.compile(r"\b[\w./-]+\.[A-Za-z]{1,6}\b")
_ISO_TIMESTAMP_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b")
_NUMBER_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![A-Za-z0-9_])"
)


class ArtifactStore:
    """Persists step artifacts as content-addressed JSON files under <run_dir>/artifacts."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.artifacts_dir = run_dir / "artifacts"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)

    def write(
        self,
        step_id: str,
        kind: StepKind,
        status: StepStatus,
        payload: dict[str, Any],
        extra_files: list[str] | None = None,
    ) -> Artifact:
        if not STEP_ID_PATTERN.match(step_id):
            raise ValueError(f"Unsafe step_id for artifact path: {step_id!r}")

        canonical_payload = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
        artifact_path = self.artifacts_dir / f"{step_id}.json"

        artifact = Artifact(
            artifact_id=f"art:{step_id}",
            step_id=step_id,
            kind=kind,
            status=status,
            created_at=datetime.now(UTC).isoformat(),
            sha256=digest,
            path=str(artifact_path),
            extra_files=list(extra_files or []),
            payload=payload,
        )
        artifact_path.write_text(
            json.dumps(artifact.model_dump(), indent=2) + "\n", encoding="utf-8"
        )
        return artifact

    def read(self, artifact_or_step_id: str) -> Artifact:
        step_id = artifact_or_step_id.removeprefix("art:")
        if not STEP_ID_PATTERN.match(step_id):
            raise ValueError(f"Invalid artifact identifier: {artifact_or_step_id!r}")
        artifact_path = self.artifacts_dir / f"{step_id}.json"
        if not artifact_path.is_file():
            raise FileNotFoundError(f"Artifact file not found: {artifact_path}")
        try:
            raw = artifact_path.read_text(encoding="utf-8")
            return Artifact.model_validate_json(raw)
        except OSError as exc:
            raise OSError(f"Failed to read artifact {artifact_path}") from exc


def extract_citations(text: str) -> list[str]:
    """Extract deduplicated [art:<step_id>] references in order of appearance."""
    seen: set[str] = set()
    citations: list[str] = []
    for match in CITATION_PATTERN.finditer(text):
        cid = f"art:{match.group(1)}"
        if cid not in seen:
            seen.add(cid)
            citations.append(cid)
    return citations


def collect_ground_numbers(value: Any) -> set[float]:
    """Collect numeric values present anywhere in an artifact payload."""
    numbers: set[float] = set()

    def _add(num: float) -> None:
        if math.isfinite(num):
            numbers.add(num)
            numbers.add(round(num, 0))
            numbers.add(round(num, 1))
            numbers.add(round(num, 2))
            numbers.add(round(num, 3))

    def _walk(item: Any) -> None:
        if isinstance(item, bool) or item is None:
            return
        if isinstance(item, int | float):
            _add(float(item))
            return
        if isinstance(item, str):
            for match in _NUMBER_TOKEN_PATTERN.finditer(item):
                try:
                    _add(float(match.group(0).replace(",", "")))
                except ValueError:
                    continue
            return
        if isinstance(item, dict):
            for k, v in item.items():
                _walk(k)
                _walk(v)
            return
        if isinstance(item, list | tuple | set):
            for elem in item:
                _walk(elem)

    _walk(value)
    return numbers


def extract_claim_numbers(text: str) -> list[tuple[str, float]]:
    """Extract standalone numeric claims from answer prose, ignoring citations and paths."""
    scrubbed = CITATION_PATTERN.sub(" ", text)
    scrubbed = _ISO_TIMESTAMP_PATTERN.sub(" ", scrubbed)
    scrubbed = _PATH_TOKEN_PATTERN.sub(" ", scrubbed)
    claims: list[tuple[str, float]] = []
    for match in _NUMBER_TOKEN_PATTERN.finditer(scrubbed):
        raw = match.group(0)
        try:
            claims.append((raw, float(raw.replace(",", ""))))
        except ValueError:
            continue
    return claims


def _matches_any_ground_number(claim: float, ground: set[float]) -> bool:
    tol = max(1e-2, abs(claim) * 1e-6)
    return any(abs(claim - g) <= tol for g in ground)


def enforce_evidence(
    candidate: FinalAnswer,
    artifacts: dict[str, Artifact],
    sink_step_id: str | None = None,
    check_numeric_grounding: bool = True,
) -> FinalAnswer:
    """Ensure a final answer cites valid upstream evidence artifacts or abstains."""
    if candidate.abstained:
        reason = (candidate.reason or "").strip() or "Abstained due to insufficient evidence."
        return FinalAnswer(abstained=True, answer="", citations=[], reason=reason)

    answer_text = candidate.answer.strip()
    if not answer_text:
        return FinalAnswer(
            abstained=True,
            answer="",
            citations=[],
            reason="Final answer was empty.",
        )

    inline_citations = extract_citations(answer_text)
    merged_citations: list[str] = []
    for cid in [*candidate.citations, *inline_citations]:
        normalized = cid if cid.startswith("art:") else f"art:{cid}"
        if normalized not in merged_citations:
            merged_citations.append(normalized)

    if not merged_citations:
        return FinalAnswer(
            abstained=True,
            answer="",
            citations=[],
            reason="Final answer did not cite any artifacts.",
        )

    cited_artifacts: list[Artifact] = []
    for cid in merged_citations:
        art = artifacts.get(cid)
        if art is None:
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=f"Cited unknown artifact {cid!r}.",
            )
        if sink_step_id is not None and art.step_id == sink_step_id:
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=f"Self-citation {cid!r} is not valid upstream evidence.",
            )
        if art.status != StepStatus.SUCCEEDED:
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=f"Cited artifact {cid!r} belongs to non-succeeded step ({art.status}).",
            )
        cited_artifacts.append(art)

    has_data_evidence = any(
        art.kind in {StepKind.TOOL, StepKind.TRANSFORM} for art in cited_artifacts
    )
    if not has_data_evidence:
        return FinalAnswer(
            abstained=True,
            answer="",
            citations=[],
            reason="Final answer cites no tool or transform evidence artifacts.",
        )

    if check_numeric_grounding:
        ground_numbers: set[float] = set()
        for art in cited_artifacts:
            ground_numbers.update(collect_ground_numbers(art.payload))
        ungrounded = [
            raw
            for raw, num in extract_claim_numbers(answer_text)
            if not _matches_any_ground_number(num, ground_numbers)
        ]
        if ungrounded:
            return FinalAnswer(
                abstained=True,
                answer="",
                citations=[],
                reason=(
                    "Ungrounded numeric claim(s) not found in cited artifacts: "
                    + ", ".join(ungrounded)
                ),
            )

    missing_inline = [cid for cid in merged_citations if f"[{cid}]" not in answer_text]
    if missing_inline:
        suffix = " ".join(f"[{cid}]" for cid in missing_inline)
        answer_text = f"{answer_text} {suffix}"

    return FinalAnswer(
        abstained=False,
        answer=answer_text,
        citations=merged_citations,
        reason=None,
    )
