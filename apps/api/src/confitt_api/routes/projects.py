"""Project, artifact, and run routes.

Single-user prototype: every request implicitly belongs to
`settings.user_id`. Multi-tenancy lands with WorkOS in a later phase.
"""

import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from .. import agent_client
from ..config import get_settings
from ..db import SessionLocal, get_session
from ..heic import heic_to_jpeg, is_heic
from ..models import AgentRun, Artifact, Project
from ..schemas import ArtifactResponse, ProjectCreate, ProjectResponse, RunCreateResponse
from ..transcripts import record_transcript_event
from ..vfs import LocalVfsBackend

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _vfs() -> LocalVfsBackend:
    settings = get_settings()
    return LocalVfsBackend(settings.vfs_root)


def _project_prefix(project_id: UUID) -> str:
    settings = get_settings()
    return f"{settings.user_id}/{project_id}"


# ─── Project create + read ────────────────────────────────────────────────


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProjectResponse:
    """Create a conference project from a validated `ProjectCreate` payload."""
    project = Project(**payload.model_dump())
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return ProjectResponse.model_validate(project)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProjectResponse:
    """Return a single project by id."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    return ProjectResponse.model_validate(project)


# ─── Artifact upload (multipart) ──────────────────────────────────────────


@router.post(
    "/{project_id}/artifacts",
    response_model=ArtifactResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_artifact(
    project_id: UUID,
    file: UploadFile,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ArtifactResponse:
    """Accept one multipart file upload; HEIC is converted to JPEG inline."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    raw = await file.read()
    mime = file.content_type or "application/octet-stream"
    filename = file.filename or "unnamed"

    # Convert HEIC → JPEG at ingest so downstream only sees JPEG.
    if is_heic(mime, filename):
        raw = heic_to_jpeg(raw)
        mime = "image/jpeg"
        ext = ".jpg"
    else:
        ext = Path(filename).suffix.lower() or ".bin"

    sha = hashlib.sha256(raw).hexdigest()
    rel_path = f"{_project_prefix(project_id)}/photos/{sha}{ext}"
    _vfs().write(rel_path, raw)

    artifact = Artifact(
        project_id=project_id,
        kind="photo",
        vfs_path=rel_path,
        mime=mime,
        sha256=sha,
        byte_size=len(raw),
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return ArtifactResponse.model_validate(artifact)


# ─── Local-path ingest (faster than drag-drop for the author's first runs) ─


class IngestLocalPathRequest(BaseModel):
    """Inbound payload for `POST /api/projects/{id}/ingest_local_path`."""

    path: str


@router.post(
    "/{project_id}/ingest_local_path",
    response_model=list[ArtifactResponse],
    status_code=status.HTTP_201_CREATED,
)
async def ingest_local_path(
    project_id: UUID,
    payload: IngestLocalPathRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ArtifactResponse]:
    """Walk a local directory and ingest every image inside as a `photo` artifact.

    Faster than drag-drop for the author's first manual runs (per
    `docs/prototype-scope.md` § Upload).
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    source_dir = Path(payload.path).expanduser().resolve()  # noqa: ASYNC240  # local-dev tool; trio isn't in the stack
    if not source_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {source_dir}")

    photo_exts = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
    created: list[Artifact] = []
    vfs = _vfs()
    for src in sorted(source_dir.rglob("*")):
        if not src.is_file() or src.suffix.lower() not in photo_exts:
            continue
        raw = src.read_bytes()
        mime = (
            "image/heic" if src.suffix.lower() in {".heic", ".heif"} else f"image/{src.suffix[1:]}"
        )
        if is_heic(mime, src.name):
            raw = heic_to_jpeg(raw)
            mime = "image/jpeg"
            ext = ".jpg"
        else:
            ext = src.suffix.lower()
        sha = hashlib.sha256(raw).hexdigest()
        rel_path = f"{_project_prefix(project_id)}/photos/{sha}{ext}"
        vfs.write(rel_path, raw)
        artifact = Artifact(
            project_id=project_id,
            kind="photo",
            vfs_path=rel_path,
            mime=mime,
            sha256=sha,
            byte_size=len(raw),
        )
        session.add(artifact)
        created.append(artifact)

    await session.commit()
    for art in created:
        await session.refresh(art)
    return [ArtifactResponse.model_validate(a) for a in created]


# ─── Agent runs + SSE event stream ────────────────────────────────────────


@router.post(
    "/{project_id}/runs",
    response_model=RunCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_run(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunCreateResponse:
    """Create a new langgraph thread for the project; client then streams events."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    thread_id = await agent_client.create_thread()
    run = AgentRun(
        project_id=project_id,
        langgraph_thread_id=thread_id,
        status="pending",
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    return RunCreateResponse.model_validate(run)


@router.get("/{project_id}/runs/{run_id}/events")
async def stream_run_events(
    project_id: UUID,
    run_id: UUID,
) -> EventSourceResponse:
    """Proxy `langgraph dev`'s SSE stream, writing transcript rows as we go."""

    async def _gen() -> AsyncIterator[dict[str, str]]:
        # Open our own session so it lives for the duration of the stream.
        async with SessionLocal() as session:
            run = await session.get(AgentRun, run_id)
            if run is None or run.project_id != project_id:
                yield {"event": "error", "data": json.dumps({"detail": "run not found"})}
                return

            project = await session.get(Project, project_id)
            assert project is not None  # nosec  # FK guarantees this

            artifact_rows = (
                (
                    await session.execute(
                        select(Artifact).where(
                            Artifact.project_id == project_id,
                            Artifact.kind == "photo",
                        )
                    )
                )
                .scalars()
                .all()
            )
            photo_paths = [a.vfs_path for a in artifact_rows]

            run.status = "running"
            await session.commit()

            input_payload = {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Extract text from these slide photos. "
                            f"Photo paths (JSON): {json.dumps(photo_paths)}"
                        ),
                    }
                ],
            }

            seq = 0
            try:
                async for event in agent_client.stream_run(run.langgraph_thread_id, input_payload):
                    payload = event if isinstance(event, dict) else {"raw": str(event)}
                    await record_transcript_event(session, run_id, seq, payload)
                    seq += 1
                    yield {
                        "event": str(payload.get("event") or payload.get("type") or "message"),
                        "data": json.dumps(payload, default=str),
                    }
                run.status = "succeeded"
            except Exception as exc:  # surface to client + transcript
                run.status = "failed"
                await record_transcript_event(
                    session,
                    run_id,
                    seq,
                    {"event": "error", "detail": str(exc)},
                )
                yield {"event": "error", "data": json.dumps({"detail": str(exc)})}
            finally:
                await session.commit()

    return EventSourceResponse(_gen())
