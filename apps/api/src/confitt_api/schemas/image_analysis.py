"""Pydantic schemas for the image_analyses table (Phase 1 of three-phase pipeline)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ImageAnalysisResponse(BaseModel):
    """One image analysis row as the UI carousel renders it.

    Includes the analysis fields plus an `artifact_vfs_path` so the UI can
    request the image bytes directly from the API without a second lookup.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    artifact_id: UUID
    run_id: UUID | None
    attempt_number: int
    raw_text: str
    caption: str | None
    bullets: list[Any] = Field(default_factory=list)
    layout: str
    visual_summary: str
    chart_or_diagram: dict[str, Any] | None
    emphasis: list[Any] = Field(default_factory=list)
    confidence_low_high: bool
    user_correction_hint: str | None
    user_notes: str | None
    reviewed_at: datetime | None
    superseded_by: UUID | None
    created_at: datetime
    updated_at: datetime


class ImageAnalysisCreateRequest(BaseModel):
    """Agent-side POST body when persisting an analyze_image result.

    Provide either `artifact_id` (when the caller already knows it) or
    `vfs_path` (the API resolves it to artifact_id within the project).
    Run_id ties the row to an active agent run when present.
    """

    artifact_id: UUID | None = None
    vfs_path: str | None = None
    run_id: UUID | None = None
    raw_text: str
    caption: str | None = None
    bullets: list[Any] = Field(default_factory=list)
    layout: str
    visual_summary: str
    chart_or_diagram: dict[str, Any] | None = None
    emphasis: list[Any] = Field(default_factory=list)
    confidence_low_high: bool
    user_correction_hint: str | None = None


class ImageAnalysisEditRequest(BaseModel):
    """User-side PATCH body when manually editing analysis fields.

    Every field is optional; the row updates only what was supplied.
    `user_notes` is the free-text scratchpad attached to this image.
    """

    raw_text: str | None = None
    caption: str | None = None
    bullets: list[Any] | None = None
    layout: str | None = None
    visual_summary: str | None = None
    chart_or_diagram: dict[str, Any] | None = None
    emphasis: list[Any] | None = None
    user_notes: str | None = None


class ImageAnalysisRedoRequest(BaseModel):
    """User-side POST body when triggering a redo with optional hint."""

    hint: str | None = None


class ImageAnalysisSearchRequest(BaseModel):
    """POST body for vector-search over a project's image analyses."""

    query: str
    k: int = Field(default=5, ge=1, le=25)


class ImageAnalysisSearchHit(BaseModel):
    """One ranked match from the image-analysis vector search.

    `score` is cosine similarity in [-1, 1]; for the L2-normalized vectors
    bge-base produces, values typically land in [0, 1] with 0.7+ being
    a strong match and 0.5+ a loose topical match.
    """

    artifact_id: UUID
    analysis_id: UUID
    caption: str | None
    visual_summary: str
    score: float
