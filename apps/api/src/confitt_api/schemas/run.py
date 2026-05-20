"""Pydantic schemas for agent-run endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RunCreateResponse(BaseModel):
    """Outbound payload for POST /api/projects/{id}/runs."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    langgraph_thread_id: str
    status: str
    started_at: datetime


class RunResponse(BaseModel):
    """Summary of one agent run, for the project page's runs listing."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    status: str
    started_at: datetime
    finished_at: datetime | None
