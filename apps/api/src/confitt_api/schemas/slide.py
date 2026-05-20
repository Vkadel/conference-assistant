"""Pydantic request/response schemas for deck slides."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SlideResponse(BaseModel):
    """One slide row, metadata + the path to its HTML file.

    The HTML body is NOT included by default to keep list payloads small;
    fetch `GET /slides/{id}/render` for the rendered HTML. `GET /slides/{id}`
    returns this same metadata.
    """

    id: UUID
    project_id: UUID
    position: float
    vfs_path: str
    title: str
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SlideWithContentResponse(SlideResponse):
    """Slide metadata + the rendered HTML body."""

    html_content: str


class SlideCreateRequest(BaseModel):
    """Create a new slide at `position`.

    Position uses floats so the agent can insert "between A and B" with a
    single midpoint update — no cascading renumber needed.
    """

    title: str = Field(min_length=1, max_length=255)
    html_content: str = Field(description="Raw HTML for the slide body.")
    position: float | None = Field(
        default=None,
        description="Order key. Omit to append at the end (max(position) + 1).",
    )
    notes: str | None = None


class SlideUpdateRequest(BaseModel):
    """Patch a slide. Any subset of fields may be supplied."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    html_content: str | None = None
    position: float | None = None
    notes: str | None = None


class SlideReorderRequest(BaseModel):
    """Bulk-reorder slides by listing their ids in the desired order."""

    slide_ids: list[UUID] = Field(min_length=1)
