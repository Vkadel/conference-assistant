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

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from .. import agent_client, youtube
from ..audio import extract_audio_to_wav, is_video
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


def _write_photo(project_id: UUID, raw: bytes, ext: str, mime: str) -> Artifact:
    sha = hashlib.sha256(raw).hexdigest()
    rel_path = f"{_project_prefix(project_id)}/photos/{sha}{ext}"
    _vfs().write(rel_path, raw)
    return Artifact(
        project_id=project_id,
        kind="photo",
        vfs_path=rel_path,
        mime=mime,
        sha256=sha,
        byte_size=len(raw),
    )


def _write_video_with_audio(
    project_id: UUID,
    raw: bytes,
    ext: str,
    mime: str,
) -> tuple[Artifact, Artifact]:
    """Persist a video artifact AND its extracted WAV audio sibling."""
    sha = hashlib.sha256(raw).hexdigest()
    video_path = f"{_project_prefix(project_id)}/videos/{sha}{ext}"
    _vfs().write(video_path, raw)
    video_row = Artifact(
        project_id=project_id,
        kind="video",
        vfs_path=video_path,
        mime=mime,
        sha256=sha,
        byte_size=len(raw),
    )

    wav_bytes = extract_audio_to_wav(raw)
    wav_sha = hashlib.sha256(wav_bytes).hexdigest()
    wav_path = f"{_project_prefix(project_id)}/audio/{wav_sha}.wav"
    _vfs().write(wav_path, wav_bytes)
    audio_row = Artifact(
        project_id=project_id,
        kind="audio",
        vfs_path=wav_path,
        mime="audio/wav",
        sha256=wav_sha,
        byte_size=len(wav_bytes),
        source_jsonb={"derived_from_video_sha256": sha},
    )
    return video_row, audio_row


@router.post(
    "/{project_id}/artifacts",
    response_model=list[ArtifactResponse],
    status_code=status.HTTP_201_CREATED,
)
async def upload_artifact(
    project_id: UUID,
    file: UploadFile,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ArtifactResponse]:
    """Accept one multipart file upload.

    Photos: HEIC is converted to JPEG. Videos: a WAV audio sibling is
    extracted via ffmpeg so `transcribe-agent` can pick it up. Returns
    a list so the video-with-audio case can return both rows.
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    raw = await file.read()
    mime = file.content_type or "application/octet-stream"
    filename = file.filename or "unnamed"

    rows: list[Artifact] = []
    if is_video(mime, filename):
        ext = Path(filename).suffix.lower() or ".mp4"
        video_row, audio_row = _write_video_with_audio(project_id, raw, ext, mime)
        rows.extend([video_row, audio_row])
    elif is_heic(mime, filename):
        rows.append(_write_photo(project_id, heic_to_jpeg(raw), ".jpg", "image/jpeg"))
    else:
        ext = Path(filename).suffix.lower() or ".bin"
        rows.append(_write_photo(project_id, raw, ext, mime))

    for row in rows:
        session.add(row)
    await session.commit()
    for row in rows:
        await session.refresh(row)
    return [ArtifactResponse.model_validate(r) for r in rows]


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
    video_exts = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
    created: list[Artifact] = []
    for src in sorted(source_dir.rglob("*")):
        if not src.is_file():
            continue
        suffix = src.suffix.lower()
        raw = src.read_bytes()

        if suffix in photo_exts:
            if suffix in {".heic", ".heif"}:
                created.append(_write_photo(project_id, heic_to_jpeg(raw), ".jpg", "image/jpeg"))
            else:
                mime = f"image/{suffix.lstrip('.')}".replace("image/jpg", "image/jpeg")
                created.append(_write_photo(project_id, raw, suffix, mime))
        elif suffix in video_exts:
            mime = f"video/{suffix.lstrip('.')}"
            video_row, audio_row = _write_video_with_audio(project_id, raw, suffix, mime)
            created.extend([video_row, audio_row])

    for row in created:
        session.add(row)
    await session.commit()
    for art in created:
        await session.refresh(art)
    return [ArtifactResponse.model_validate(a) for a in created]


# ─── YouTube ingest ────────────────────────────────────────────────────────


class IngestYoutubeRequest(BaseModel):
    """Inbound payload for POST /api/projects/{id}/ingest_youtube."""

    url: str


@router.post(
    "/{project_id}/ingest_youtube",
    response_model=ArtifactResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_youtube(
    project_id: UUID,
    payload: IngestYoutubeRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ArtifactResponse:
    """Download YouTube audio via yt-dlp; create an `audio` artifact.

    Metadata is fetched via the official Data API when `YOUTUBE_API_KEY`
    is set; otherwise a stub `{provider, video_id, original_url}` is recorded.
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    try:
        video_id = youtube.extract_video_id(payload.url)
    except youtube.YouTubeUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = get_settings()
    metadata = None
    if settings.youtube_api_key:
        metadata = await youtube.fetch_video_metadata(video_id, settings.youtube_api_key)
    if metadata is None:
        metadata = youtube.stub_metadata(video_id)

    # Download to a temp dir, then read bytes into the VFS at a sha-keyed path.
    import tempfile  # noqa: PLC0415  # only needed on this path

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = youtube.download_audio(payload.url, Path(tmp))
        wav_bytes = wav_path.read_bytes()

    sha = hashlib.sha256(wav_bytes).hexdigest()
    rel_path = f"{_project_prefix(project_id)}/audio/{sha}.wav"
    _vfs().write(rel_path, wav_bytes)

    artifact = Artifact(
        project_id=project_id,
        kind="audio",
        vfs_path=rel_path,
        mime="audio/wav",
        sha256=sha,
        byte_size=len(wav_bytes),
        source_jsonb=metadata,
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return ArtifactResponse.model_validate(artifact)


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


# ─── Deck retrieval (PR8b) ─────────────────────────────────────────────────


@router.get("/{project_id}/artifacts", response_model=list[ArtifactResponse])
async def list_artifacts(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ArtifactResponse]:
    """List every artifact uploaded to a project, oldest first.

    Used by the image-gallery UI to render thumbnails as soon as upload
    completes — well before extraction has produced an image_analysis.
    """
    from sqlalchemy import select as _select  # noqa: PLC0415  # local-only

    stmt = (
        _select(Artifact)
        .where(Artifact.project_id == project_id)
        .order_by(Artifact.created_at.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [ArtifactResponse.model_validate(r) for r in rows]


@router.get("/{project_id}/artifacts/{artifact_id}/content", response_class=Response)
async def get_artifact_content(
    project_id: UUID,
    artifact_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Serve the raw bytes of an artifact (image, audio, etc).

    Used by the image-gallery UI to render the original photo. Streams
    the file from the VFS with the artifact's recorded MIME type.
    """
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None or artifact.project_id != project_id:
        raise HTTPException(status_code=404, detail="artifact not found")

    vfs = _vfs()
    if not vfs.exists(artifact.vfs_path):
        raise HTTPException(status_code=404, detail="artifact file missing from VFS")

    content = vfs.read(artifact.vfs_path)
    return Response(content=content, media_type=artifact.mime)


@router.delete(
    "/{project_id}/artifacts/{artifact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_artifact(
    project_id: UUID,
    artifact_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Delete an artifact: the DB row, all cascade rows, and the VFS file.

    `image_analyses` and any other rows with `ON DELETE CASCADE` go away
    automatically. The VFS file is removed best-effort — if it's already
    missing we still complete the DB delete so the user isn't stuck with
    an unreachable row.
    """
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None or artifact.project_id != project_id:
        raise HTTPException(status_code=404, detail="artifact not found")

    vfs_path = artifact.vfs_path
    await session.delete(artifact)
    await session.commit()

    # Best-effort: remove the file from the VFS. If anything goes wrong
    # (already gone, permission issue), log and move on — the DB is the
    # source of truth and that's already consistent. Offloaded to a thread
    # so the async handler doesn't block on disk I/O.
    import asyncio  # noqa: PLC0415  # local-only

    vfs = _vfs()
    if vfs.exists(vfs_path):
        await asyncio.to_thread(_unlink_quiet, get_settings().vfs_root, vfs_path)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _unlink_quiet(vfs_root: str, vfs_path: str) -> None:
    """Best-effort delete of a VFS file. Swallows OS errors."""
    try:
        abs_path = Path(vfs_root).expanduser().resolve() / vfs_path
        abs_path.unlink(missing_ok=True)
    except OSError:
        pass


@router.get("/{project_id}/runs/{run_id}/deck", response_class=Response)
async def get_run_deck(
    project_id: UUID,
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    download: bool = False,
) -> Response:
    """Serve the HTML deck produced by `execute_skill_script("html-build", ...)`.

    The deck lives at a deterministic VFS path the orchestrator writes via
    the html-build skill: ``dev-user/<project_id>/decks/<run_id>.html``.
    PR8b stores no `decks` table row — the file's presence in VFS IS the
    deck. Later PRs can add provenance/history if multi-deck workflows
    matter.
    """
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")

    rel_path = f"{_project_prefix(project_id)}/decks/{run_id}.html"
    vfs = _vfs()
    if not vfs.exists(rel_path):
        raise HTTPException(status_code=404, detail="deck not yet rendered")

    content = vfs.read(rel_path).decode("utf-8")
    headers = {}
    if download:
        headers["content-disposition"] = (
            f'attachment; filename="confitt-{project_id}-{run_id}.html"'
        )
    return Response(content=content, media_type="text/html; charset=utf-8", headers=headers)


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
    """Best-effort extraction of which tool triggered the interrupt.

    Handles both shapes the langgraph SDK has emitted for HITL interrupts:
    - value.tool_call.name (older deepagents builds)
    - value.action_requests[].name (current builds)
    Falls back to "propose_themes" since that's the only kind we currently
    raise; widen when more interrupts ship.
    """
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
                action_requests = value.get("action_requests")
                if isinstance(action_requests, list) and action_requests:
                    first_req = action_requests[0]
                    if isinstance(first_req, dict):
                        name = first_req.get("name")
                        if isinstance(name, str):
                            return name
    return "propose_themes"


def _normalize_event(event: Any) -> dict[str, Any]:  # noqa: ANN401  # SDK type sprawl
    """Coerce a langgraph SDK event into a plain dict.

    The SDK yields `StreamPart(event=str, data=Any, id=Optional[str])`
    objects (dataclass-ish, NOT dicts). The earlier implementation
    treated anything non-dict as `{"raw": str(event)}`, which buried
    the `__interrupt__` marker inside an opaque repr — propose_themes
    interrupts were never detected.
    """
    if isinstance(event, dict):
        return event
    if hasattr(event, "event") and hasattr(event, "data"):
        return {
            "event": getattr(event, "event", None),
            "data": getattr(event, "data", None),
            "id": getattr(event, "id", None),
        }
    return {"raw": str(event)}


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
            payload = _normalize_event(event)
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

            project = await session.get(Project, project_id)
            if project is None:
                yield {"event": "error", "data": json.dumps({"detail": "project not found"})}
                return

            artifact_rows = (
                (await session.execute(select(Artifact).where(Artifact.project_id == project_id)))
                .scalars()
                .all()
            )
            photo_paths = [a.vfs_path for a in artifact_rows if a.kind == "photo"]
            audio_paths = [a.vfs_path for a in artifact_rows if a.kind == "audio"]

            run.status = "running"
            await session.commit()

            # IMPORTANT: include project_id + run_id so the agent can build
            # the deck-output path exactly the way the API expects to read it
            # back: dev-user/<project_id>/decks/<run_id>.html. Without these
            # the agent falls back to using the project NAME, the file lands
            # at the wrong path, and GET /deck returns 404.
            project_meta = {
                "id": str(project_id),
                "name": project.name,
                "year": project.year,
                "audience_profile": project.audience_profile,
            }
            input_payload = {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Extract text from slides, transcribe audio, find external "
                            "coverage, and propose themes.\n"
                            f"project (JSON): {json.dumps(project_meta)}\n"
                            f"run_id: {run_id}\n"
                            f"photo_paths (JSON): {json.dumps(photo_paths)}\n"
                            f"audio_paths (JSON): {json.dumps(audio_paths)}"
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
    """Inbound payload for POST /api/projects/{id}/runs/{run_id}/resume.

    `response` may be either:
      - The deepagents-native shape `{"decisions": [{"type": "approve"|...}]}`
        (passed through unchanged), or
      - The legacy UI shape `{"accepted": [int], "rejected": [int], "edited":
        {int: str}}` indexed into the proposed-themes list. Translated to a
        single deepagents `decisions[]` with an "edit" action that prunes
        rejected themes and applies edits, or "approve" if nothing changed.
    """

    interrupt_id: UUID
    response: dict[str, Any]


def _translate_resume_response(legacy: dict[str, Any], interrupt: Interrupt) -> dict[str, Any]:
    """Map `{accepted, rejected, edited}` to the deepagents `{decisions: [...]}` shape.

    If the payload already has a `decisions` key, return it untouched. Otherwise,
    look up the proposed themes from the interrupt's prompt_jsonb, drop the
    rejected indices, apply edits to claim text, and emit a single
    `{type: "edit", edited_action: {...}}` decision (or `{type: "approve"}` if
    no changes).
    """
    if "decisions" in legacy:
        return legacy

    accepted = legacy.get("accepted") or []
    rejected = legacy.get("rejected") or []
    edited = legacy.get("edited") or {}

    # Pull the original action_request from the interrupt envelope.
    interrupts_list = interrupt.prompt_jsonb.get("interrupts") or []
    first = interrupts_list[0] if interrupts_list else {}
    value = first.get("value") if isinstance(first, dict) else {}
    action_requests = (value.get("action_requests") if isinstance(value, dict) else None) or []
    action = action_requests[0] if action_requests else {}
    action_name = action.get("name") if isinstance(action, dict) else None
    action_args = action.get("args") if isinstance(action, dict) else None
    if not action_name or not isinstance(action_args, dict):
        # Nothing to edit — approve as-is (best the translator can do).
        return {"decisions": [{"type": "approve"}]}

    original_themes = list(action_args.get("themes") or [])

    # If nothing was rejected / edited and every theme was accepted, just approve.
    edited_keys = {int(k) for k in (edited.keys() if isinstance(edited, dict) else [])}
    rejected_set = {int(i) for i in rejected}
    if (
        not rejected_set
        and not edited_keys
        and (not accepted or len(accepted) == len(original_themes))
    ):
        return {"decisions": [{"type": "approve"}]}

    # Otherwise: build the new themes list and send an edit decision.
    accepted_set = {int(i) for i in accepted}
    new_themes: list[dict[str, Any]] = []
    for idx, theme in enumerate(original_themes):
        if idx in rejected_set:
            continue
        if accepted and idx not in accepted_set:
            continue
        if not isinstance(theme, dict):
            new_themes.append(theme)
            continue
        out_theme = theme
        if idx in edited_keys:
            edited_claim = edited.get(str(idx)) or edited.get(idx)
            if isinstance(edited_claim, str):
                out_theme = {**theme, "claim": edited_claim}
        new_themes.append(out_theme)

    return {
        "decisions": [
            {
                "type": "edit",
                "edited_action": {
                    "name": action_name,
                    "args": {**action_args, "themes": new_themes},
                },
            }
        ]
    }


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

            # deepagents expects {"decisions": [...]}. Translate the legacy
            # {accepted, rejected, edited} shape the UI ships before
            # forwarding to langgraph.
            translated = _translate_resume_response(payload.response, interrupt)

            async for sse_event in _stream_events_to_sse(
                session,
                run,
                agent_client.resume_run(run.langgraph_thread_id, translated),
            ):
                yield sse_event

    return EventSourceResponse(_gen())
