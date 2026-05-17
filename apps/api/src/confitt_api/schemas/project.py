"""Pydantic schemas for project create + read.

Mirrors the `ConferenceMetadata` shape decided in `docs/prototype-scope.md`
§ Decisions resolved this round.
"""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProjectCreate(BaseModel):
    """Inbound payload for POST /api/projects."""

    name: str = Field(min_length=1, max_length=255)
    year: int = Field(ge=1990, le=2100)
    dates_start: date
    dates_end: date
    audience_profile: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _dates_ordered(self) -> "ProjectCreate":
        if self.dates_end < self.dates_start:
            msg = "dates_end must be >= dates_start"
            raise ValueError(msg)
        return self


class ProjectResponse(BaseModel):
    """Outbound payload for project endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    year: int
    dates_start: date
    dates_end: date
    audience_profile: str
    created_at: datetime
