"""Pydantic schemas for the admin scoring page (PR9)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ThemeForScoring(BaseModel):
    """One theme extracted from the run's propose_themes interrupt."""

    index: int
    claim: str
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float | None = None


class QualityLabelResponse(BaseModel):
    """One label row (expert or judge)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    theme_index: int
    theme_claim: str
    source: str  # "expert:vir" | "llm_judge:v0"
    would_use: bool | None
    whats_missing: str | None
    rubric_jsonb: dict[str, Any] | None
    created_at: datetime


class ScoreDataResponse(BaseModel):
    """Bundle the scoring page fetches in one round-trip."""

    run_id: UUID
    project_id: UUID
    audience_profile: str
    themes: list[ThemeForScoring]
    labels: list[QualityLabelResponse]


class LabelSubmitRequest(BaseModel):
    """Inbound payload for POST /admin/runs/{rid}/labels."""

    theme_index: int
    would_use: bool
    whats_missing: str | None = None
    rubric: dict[str, int] | None = None


class TrajectoryEvent(BaseModel):
    """Pre-shaped agent_run_transcripts row for the replay panel."""

    seq: int
    ts: datetime
    kind: str
    source: str
    summary: str  # short text the page renders inline
    payload_jsonb: dict[str, Any]  # full payload, shown when expanded
