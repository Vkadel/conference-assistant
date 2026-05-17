"""Pydantic schemas for the search_results table (Phase 2 of three-phase pipeline)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SearchResultResponse(BaseModel):
    """One row from search_results as the UI grid renders it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    run_id: UUID | None
    query: str
    query_source: str  # initial | find_more | find_more_about
    parent_search_id: UUID | None
    url: str
    title: str | None
    snippet: str | None
    provider: str  # tavily | exa | jina
    score: float | None
    full_content: str | None
    dismissed_at: datetime | None
    created_at: datetime


class SearchResultCreateRequest(BaseModel):
    """Agent-side POST body when persisting one hit from a search call."""

    run_id: UUID | None = None
    query: str
    query_source: str = "initial"
    parent_search_id: UUID | None = None
    url: str
    title: str | None = None
    snippet: str | None = None
    provider: str
    score: float | None = None
    full_content: str | None = None


class FindMoreRequest(BaseModel):
    """User-side POST body for the broader "find more" follow-up.

    The agent re-runs the initial query with broader scope (longer result
    list, alternative providers).
    """

    parent_search_id: UUID | None = None  # if rooted in a specific prior hit


class FindMoreAboutRequest(BaseModel):
    """User-side POST body for a drill-down "find more about <topic>" follow-up."""

    topic: str
    parent_search_id: UUID | None = None
