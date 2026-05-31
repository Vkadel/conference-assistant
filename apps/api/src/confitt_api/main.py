"""FastAPI app entry point.

Run locally: `make dev-api` (uvicorn with --reload on :8000).

This process embeds the LangGraph agent directly via the FastAPI
lifespan instead of relying on a separate `langgraph dev` service on
:2024. The embedded agent uses an `AsyncPostgresSaver` checkpointer
(optionally encrypted via `LANGGRAPH_AES_KEY`) so threads persist
across restarts — langgraph dev refuses custom checkpointers per
langgraph#5790. `langgraph dev` is still available as an optional
Studio / graph-debugging UI via `make dev-langgraph`, but the chat
flow served to the browser goes through the embedded agent below.
"""

import contextlib
import logging
import os
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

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

_log = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the embedded LangGraph agent + its AsyncPostgresSaver.

    Builds and stashes on `app.state`:
        - `checkpointer`: AsyncPostgresSaver (optionally AES-encrypted).
        - `agent`: a compiled deepagents graph using that checkpointer.

    Both unwind cleanly via the `async with` context when the app exits.
    """
    settings = get_settings()
    # Pydantic's PostgresDsn isn't a str — coerce explicitly so .replace works.
    conn_string = str(settings.database_url)
    # langgraph_sdk uses asyncpg URL form; psycopg-pool needs libpq.
    if conn_string.startswith("postgresql+asyncpg://"):
        conn_string = conn_string.replace("postgresql+asyncpg://", "postgresql://", 1)

    from confitt_agent.graph import build_agent  # noqa: PLC0415  # defer heavy import
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # noqa: PLC0415

    serde: Any = None
    aes_key = os.getenv("LANGGRAPH_AES_KEY")
    if aes_key:
        from langgraph.checkpoint.serde.encrypted import EncryptedSerializer  # noqa: PLC0415

        serde = EncryptedSerializer.from_pycryptodome_aes()
        _log.info("embedded agent: AsyncPostgresSaver + AES encryption (%d-byte key)", len(aes_key))
    else:
        _log.info(
            "embedded agent: AsyncPostgresSaver (encryption disabled — set LANGGRAPH_AES_KEY)"
        )

    from . import agent_client  # noqa: PLC0415  # local import
    from .cleanup import periodic_cleanup_task  # noqa: PLC0415

    async with AsyncPostgresSaver.from_conn_string(conn_string) as saver:
        if serde is not None:
            saver.serde = serde
        await saver.setup()
        app.state.checkpointer = saver
        app.state.agent = build_agent(checkpointer=saver)
        # Publish to the module-level agent_client so the route layer
        # (which doesn't have direct app.state access without Depends)
        # can call stream_run / resume_run / cancel without HTTP hops.
        agent_client.bind_embedded(app.state.agent, saver)
        _log.info("embedded agent: ready, serving chat from :8000")

        # Spin up the periodic thread-cleanup background task. Runs a
        # catch-up cleanup immediately at startup, then every
        # `thread_cleanup_interval_hours`. Auto-cancels on lifespan exit.
        async with periodic_cleanup_task(
            saver,
            ttl_days=settings.thread_ttl_days,
            interval_hours=settings.thread_cleanup_interval_hours,
        ):
            _log.info(
                "cleanup task: ttl=%dd, interval=%dh — running catch-up now",
                settings.thread_ttl_days,
                settings.thread_cleanup_interval_hours,
            )
            try:
                yield
            finally:
                _log.info("embedded agent: shutting down")


app = FastAPI(
    title="Confitt API",
    version="0.0.0",
    description="Confitt FastAPI backend (prototype phase).",
    lifespan=lifespan,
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
