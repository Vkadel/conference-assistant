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
from .routes import admin_router, image_analyses_router, projects_router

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
