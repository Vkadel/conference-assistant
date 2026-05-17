"""Pydantic schema for artifact responses."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ArtifactResponse(BaseModel):
    """Outbound payload for artifact endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    kind: str
    vfs_path: str
    mime: str
    sha256: str
    byte_size: int
    source_jsonb: dict[str, Any] | None = None
    created_at: datetime
