"""Project, artifact, and run routes.

Single-user prototype: every request implicitly belongs to
`settings.user_id`. Multi-tenancy lands with WorkOS in a later phase.
"""

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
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
from ..models import AgentRun, Artifact, Interrupt, Project
from ..schemas import ArtifactResponse, ProjectCreate, ProjectResponse, RunCreateResponse
from ..transcripts import next_seq_for_run, record_transcript_event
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


def _detect_interrupt(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Return the interrupt envelope if `payload` signals an HITL pause, else None.

    Looks for langgraph's `__interrupt__` marker at the top level of the
    payload's data, or nested one level down (which is what `stream_mode=
    ["updates"]` produces under per-node updates).
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    if "__interrupt__" in data:
        return {"interrupts": data["__interrupt__"]}
    for value in data.values():
        if isinstance(value, dict) and "__interrupt__" in value:
            return {"interrupts": value["__interrupt__"]}
    return None


def _interrupt_kind(envelope: dict[str, Any]) -> str:
    """Best-effort extraction of which tool triggered the interrupt."""
    interrupts = envelope.get("interrupts")
    if isinstance(interrupts, list) and interrupts:
        first = interrupts[0]
        if isinstance(first, dict):
            value = first.get("value")
            if isinstance(value, dict):
                tool_call = value.get("tool_call")
                if isinstance(tool_call, dict):
                    name = tool_call.get("name")
                    if isinstance(name, str):
                        return name
    return "propose_themes"  # PR3 only emits this kind; widen in later PRs


async def _stream_events_to_sse(
    session: AsyncSession,
    run: AgentRun,
    event_iter: AsyncIterator[Any],
) -> AsyncIterator[dict[str, str]]:
    """Shape an agent event iterator into SSE messages + persistence side-effects.

    For each event: write a transcript row, detect interrupts (writing an
    `Interrupt` row + emitting a typed SSE `interrupt` event), then emit
    the raw event itself for the client.
    """
    seq = await next_seq_for_run(session, run.id)
    try:
        async for event in event_iter:
            payload = event if isinstance(event, dict) else {"raw": str(event)}
            await record_transcript_event(session, run.id, seq, payload)
            seq += 1

            envelope = _detect_interrupt(payload)
            if envelope is not None:
                kind = _interrupt_kind(envelope)
                interrupt = Interrupt(run_id=run.id, kind=kind, prompt_jsonb=envelope)
                session.add(interrupt)
                await session.flush()
                yield {
                    "event": "interrupt",
                    "data": json.dumps(
                        {
                            "interrupt_id": str(interrupt.id),
                            "kind": kind,
                            "payload": envelope,
                        },
                        default=str,
                    ),
                }

            yield {
                "event": str(payload.get("event") or payload.get("type") or "message"),
                "data": json.dumps(payload, default=str),
            }
        run.status = "succeeded"
    except Exception as exc:  # surface to client + transcript
        run.status = "failed"
        await record_transcript_event(session, run.id, seq, {"event": "error", "detail": str(exc)})
        yield {"event": "error", "data": json.dumps({"detail": str(exc)})}
    finally:
        await session.commit()


@router.get("/{project_id}/runs/{run_id}/events")
async def stream_run_events(
    project_id: UUID,
    run_id: UUID,
) -> EventSourceResponse:
    """Proxy `langgraph dev`'s SSE stream, writing transcript + interrupt rows."""

    async def _gen() -> AsyncIterator[dict[str, str]]:
        async with SessionLocal() as session:
            run = await session.get(AgentRun, run_id)
            if run is None or run.project_id != project_id:
                yield {"event": "error", "data": json.dumps({"detail": "run not found"})}
                return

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
                            "Extract text from these slide photos and propose themes. "
                            f"Photo paths (JSON): {json.dumps(photo_paths)}"
                        ),
                    }
                ],
            }

            async for sse_event in _stream_events_to_sse(
                session,
                run,
                agent_client.stream_run(run.langgraph_thread_id, input_payload),
            ):
                yield sse_event

    return EventSourceResponse(_gen())


# ─── Resume an interrupted run ─────────────────────────────────────────────


class ResumeRequest(BaseModel):
    """Inbound payload for POST /api/projects/{id}/runs/{run_id}/resume."""

    interrupt_id: UUID
    response: dict[str, Any]


@router.post("/{project_id}/runs/{run_id}/resume")
async def resume_run_route(
    project_id: UUID,
    run_id: UUID,
    payload: ResumeRequest,
) -> EventSourceResponse:
    """Resume a paused run with the user's structured interrupt response."""

    async def _gen() -> AsyncIterator[dict[str, str]]:
        async with SessionLocal() as session:
            run = await session.get(AgentRun, run_id)
            if run is None or run.project_id != project_id:
                yield {"event": "error", "data": json.dumps({"detail": "run not found"})}
                return
            interrupt = await session.get(Interrupt, payload.interrupt_id)
            if interrupt is None or interrupt.run_id != run_id:
                yield {"event": "error", "data": json.dumps({"detail": "interrupt not found"})}
                return

            interrupt.response_jsonb = payload.response
            interrupt.resolved_at = datetime.now(UTC)
            run.status = "running"
            await session.commit()

            async for sse_event in _stream_events_to_sse(
                session,
                run,
                agent_client.resume_run(run.langgraph_thread_id, payload.response),
            ):
                yield sse_event

    return EventSourceResponse(_gen())
