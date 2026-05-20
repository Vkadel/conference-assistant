"""FastAPI app entry point.

Run locally: `make dev-api` (uvicorn with --reload on :8000).
"""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .db import get_session
from .routes import (
    admin_router,
    design_styles_router,
    image_analyses_router,
    projects_router,
    slides_router,
)

app = FastAPI(
    title="Confitt API",
    version="0.0.0",
    description="Confitt FastAPI backend (prototype phase).",
)

_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects_router)
app.include_router(admin_router)
app.include_router(image_analyses_router)
app.include_router(slides_router)
app.include_router(design_styles_router)


class HealthResponse(BaseModel):
    """Response payload for the `/healthz` route."""

    status: Literal["ok", "degraded"]
    db: Literal["ok", "unreachable"]


@app.get("/healthz", response_model=HealthResponse)
async def healthz(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthResponse:
    """Health probe: confirms the app is up and Postgres is reachable."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception:  # any connection failure → degraded
        return HealthResponse(status="degraded", db="unreachable")
    return HealthResponse(status="ok", db="ok")


class PublicConfig(BaseModel):
    """Settings the frontend is allowed to know about.

    Mirrors a subset of `Settings` so the UI can adapt to backend-configured
    limits (currently just the photo cap) without hardcoding numbers.
    """

    max_photos_per_project: int


@app.get("/api/config", response_model=PublicConfig)
async def get_public_config() -> PublicConfig:
    """Return frontend-visible settings — most importantly the photo cap.

    Single-sources the limit so the uploader counter and the backend's
    400-on-exceed agree by construction.
    """
    from .config import get_settings  # noqa: PLC0415  # local-only

    s = get_settings()
    return PublicConfig(max_photos_per_project=s.max_photos_per_project)
