"""Project, artifact, and run routes.

Single-user prototype: every request implicitly belongs to
`settings.user_id`. Multi-tenancy lands with WorkOS in a later phase.
"""

import contextlib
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
from ..heic import normalize_to_jpeg
from ..models import AgentRun, Artifact, Interrupt, Project
from ..schemas import (
    ArtifactResponse,
    ProjectCreate,
    ProjectResponse,
    RunCreateResponse,
    RunResponse,
)
from ..transcripts import collapse_redundant_partials, next_seq_for_run, record_transcript_event
from ..vfs import LocalVfsBackend

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _vfs() -> LocalVfsBackend:
    settings = get_settings()
    return LocalVfsBackend(settings.vfs_root)


def _project_prefix(project_id: UUID) -> str:
    settings = get_settings()
    return f"{settings.user_id}/{project_id}"


async def _count_photos(session: AsyncSession, project_id: UUID) -> int:
    """Return how many `photo` artifacts the project already has.

    Used by the photo-cap enforcement on upload + ingest endpoints.
    """
    rows = (
        (
            await session.execute(
                select(Artifact).where(Artifact.project_id == project_id, Artifact.kind == "photo")
            )
        )
        .scalars()
        .all()
    )
    return len(rows)


def _enforce_photo_cap(current: int, incoming: int, limit: int) -> None:
    """Raise 400 if `current + incoming` would exceed the configured cap.

    The detail string is what the UI surfaces verbatim — keep it
    actionable (mentions the cap + the stride suggestion for big corpora).
    """
    if current + incoming <= limit:
        return
    remaining = max(0, limit - current)
    raise HTTPException(
        status_code=400,
        detail=(
            f"This project already has {current} photo{'s' if current != 1 else ''}; "
            f"adding {incoming} more would exceed the {limit}-photo cap. "
            f"{'You can add ' + str(remaining) + ' more.' if remaining else ''} "
            "For larger corpora, pass `stride: N` (every Nth photo) "
            "or `limit: N` to /ingest_local_path."
        ).strip(),
    )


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

    Photos: every format is normalized through `normalize_to_jpeg` so the
    VFS only ever holds upright, ≤1568-px-edge JPEGs that fit Claude
    vision's 5 MiB base64 cap. Videos: a WAV audio sibling is extracted
    via ffmpeg so `transcribe-agent` can pick it up. Returns a list so
    the video-with-audio case can return both rows.
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    raw = await file.read()
    mime = file.content_type or "application/octet-stream"
    filename = file.filename or "unnamed"

    is_a_video = is_video(mime, filename)
    if not is_a_video:
        # Photo upload — enforce the per-project cap before writing anything.
        existing = await _count_photos(session, project_id)
        _enforce_photo_cap(existing, 1, get_settings().max_photos_per_project)

    rows: list[Artifact] = []
    if is_a_video:
        ext = Path(filename).suffix.lower() or ".mp4"
        video_row, audio_row = _write_video_with_audio(project_id, raw, ext, mime)
        rows.extend([video_row, audio_row])
    else:
        rows.append(_write_photo(project_id, normalize_to_jpeg(raw), ".jpg", "image/jpeg"))

    for row in rows:
        session.add(row)
    await session.commit()
    for row in rows:
        await session.refresh(row)
    return [ArtifactResponse.model_validate(r) for r in rows]


# ─── Local-path ingest (faster than drag-drop for the author's first runs) ─


class IngestLocalPathRequest(BaseModel):
    """Inbound payload for `POST /api/projects/{id}/ingest_local_path`.

    `stride` / `limit` sample the photo list temporally so a directory with
    hundreds of photos can be ingested under the per-project cap. Videos are
    always ingested in full (audio extracted for transcription) — they don't
    count against the photo cap and there are typically only one or two
    talk recordings per conference.
    """

    path: str
    stride: int = 1
    """Take every Nth photo (sorted ≈ chronological). Default 1 = take all."""
    limit: int | None = None
    """Cap on photos *after* stride. Default None = no extra cap (cap still enforced)."""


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

    Sampling: pass `stride > 1` to take every Nth photo (preserves temporal
    coverage across a multi-day conference; on iOS the filename ordering is
    chronological enough for this to work). `limit` further caps the result
    after stride. Videos are always ingested.
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    if payload.path.lower().startswith(("http://", "https://")):
        # `Path("https://…").resolve()` silently produces a cwd-relative absolute
        # path; reject early so the user gets a useful error instead of a confusing
        # "not a directory: /.../https:/..." message.
        raise HTTPException(
            status_code=400,
            detail="path looks like a URL; use POST /ingest_youtube for YouTube links",
        )

    stride = max(1, payload.stride)
    if payload.limit is not None and payload.limit < 1:
        raise HTTPException(status_code=400, detail="limit must be >= 1 if provided")

    source_dir = Path(payload.path).expanduser().resolve()  # noqa: ASYNC240  # local-dev tool; trio isn't in the stack
    if not source_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {source_dir}")

    photo_exts = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
    video_exts = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}

    all_files = sorted(p for p in source_dir.rglob("*") if p.is_file())
    all_photos = [p for p in all_files if p.suffix.lower() in photo_exts]
    all_videos = [p for p in all_files if p.suffix.lower() in video_exts]

    # Apply stride first (preserves temporal distribution across the corpus),
    # then limit (hard cap after stride). Videos pass through unfiltered.
    sampled_photos = all_photos[::stride]
    if payload.limit is not None:
        sampled_photos = sampled_photos[: payload.limit]

    existing_photos = await _count_photos(session, project_id)
    _enforce_photo_cap(existing_photos, len(sampled_photos), get_settings().max_photos_per_project)

    created: list[Artifact] = []
    for src in sampled_photos:
        raw = src.read_bytes()
        created.append(_write_photo(project_id, normalize_to_jpeg(raw), ".jpg", "image/jpeg"))
    for src in all_videos:
        suffix = src.suffix.lower()
        raw = src.read_bytes()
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


@router.get(
    "/{project_id}/runs",
    response_model=list[RunResponse],
)
async def list_runs(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[RunResponse]:
    """List agent runs for this project, newest first.

    The chat-driven UI uses this to detect an active session: if any run
    has status in `{pending, running}`, the project page offers "Resume
    chat" instead of "Start chat". Without this guard, clicking the
    button twice creates parallel runs against the same artifacts.
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    stmt = (
        select(AgentRun)
        .where(AgentRun.project_id == project_id)
        .order_by(AgentRun.started_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [RunResponse.model_validate(r) for r in rows]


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

    Also re-tags SummarizationMiddleware compaction output as a
    `compaction` event (instead of the default `messages/*`) so every
    downstream — SSE proxy, REST trajectory poller, transcript replay
    — sees the same distinct shape and the chat UI can ignore them
    uniformly.
    """
    if isinstance(event, dict):
        payload = event
    elif hasattr(event, "event") and hasattr(event, "data"):
        payload = {
            "event": getattr(event, "event", None),
            "data": getattr(event, "data", None),
            "id": getattr(event, "id", None),
        }
    else:
        return {"raw": str(event)}

    if _is_summarization_message(payload):
        return {
            "event": "compaction",
            "data": {"reason": "summarization", "original_event": payload.get("event")},
            "id": payload.get("id"),
        }
    return payload


# Markers that identify langchain's SummarizationMiddleware compaction
# output. The middleware's `summary_prompt` is a hardcoded template that
# instructs the LLM to produce a "## SESSION INTENT / SUMMARY / ARTIFACTS
# / NEXT STEPS" block. That block enters the message stream as a
# synthetic AI message — content-correct for the model, but UX-wrong:
# the user sees it as a fresh assistant reply when it's actually internal
# context-compaction. We match by content prefix because the middleware
# does NOT mark its output with structural metadata that we could key on.
_SUMMARIZATION_MARKERS: tuple[str, ...] = (
    "Here is a summary of the conversation to date:",
    "## SESSION INTENT",
)


def _is_summarization_message(payload: dict[str, Any]) -> bool:
    """Return True if this payload is a SummarizationMiddleware compaction.

    Inspects `messages/partial` and `messages/complete` events for the
    AI-typed message whose content starts with the compaction template.
    Anything else (tool messages, real assistant replies, user messages)
    returns False — i.e. the default is "this is a real message, ship it".
    """
    event_kind = str(payload.get("event") or "")
    if not event_kind.startswith("messages"):
        return False
    data = payload.get("data")
    # `messages/partial` and `messages/complete` use a list of message
    # dicts as the data payload; `messages` (singular) sometimes uses a
    # single dict. Normalize to a list.
    candidates = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    for msg in candidates:
        if not isinstance(msg, dict):
            continue
        if msg.get("type") != "ai":
            continue
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        head = content[:200]
        if any(marker in head for marker in _SUMMARIZATION_MARKERS):
            return True
    return False


# Keepalive cadence for SSE streams during long sub-agent dispatches.
# Without this, intermediaries (browser, OS, proxies) decide an idle
# connection is dead and silently sever it — which is what caused the
# 5-minute gap we observed in run 496c5cd9's transcript. 8s is well
# under the typical 30s "no bytes" timeout most stacks enforce.
_SSE_KEEPALIVE_INTERVAL_S = 8.0
_KEEPALIVE_SENTINEL: Any = object()


async def _with_keepalives(
    event_iter: AsyncIterator[Any],
    interval_s: float = _SSE_KEEPALIVE_INTERVAL_S,
) -> AsyncIterator[Any]:
    """Wrap an event iterator with periodic keepalive sentinels.

    Emits `_KEEPALIVE_SENTINEL` every `interval_s` seconds when no real
    event arrives. Real events flow through unchanged.

    Uses `asyncio.shield` so a timeout from `wait_for` doesn't cancel the
    in-flight `__anext__` — we re-await the same pending task on the next
    iteration until it produces a value.
    """
    import asyncio  # noqa: PLC0415

    iterator = event_iter.__aiter__()
    next_task: asyncio.Task[Any] = asyncio.create_task(iterator.__anext__())
    try:
        while True:
            try:
                event = await asyncio.wait_for(asyncio.shield(next_task), timeout=interval_s)
            except TimeoutError:
                yield _KEEPALIVE_SENTINEL
                continue
            except StopAsyncIteration:
                return
            yield event
            next_task = asyncio.create_task(iterator.__anext__())
    finally:
        if not next_task.done():
            next_task.cancel()
            with contextlib.suppress(BaseException):
                await next_task


async def _stream_events_to_sse(
    session: AsyncSession,
    run: AgentRun,
    event_iter: AsyncIterator[Any],
) -> AsyncIterator[dict[str, str]]:
    """Shape an agent event iterator into SSE messages + persistence side-effects.

    For each event: write a transcript row, detect interrupts (writing an
    `Interrupt` row + emitting a typed SSE `interrupt` event), then emit
    the raw event itself for the client.

    Wraps `event_iter` with `_with_keepalives` so the SSE connection stays
    alive during long sub-agent dispatch windows. Keepalives are NOT
    persisted to the transcript — they're connection padding, not events.
    """
    seq = await next_seq_for_run(session, run.id)
    saw_error_event = False
    try:
        async for event in _with_keepalives(event_iter):
            if event is _KEEPALIVE_SENTINEL:
                yield {"event": "keepalive", "data": "{}"}
                continue
            payload = _normalize_event(event)
            if str(payload.get("event") or "") == "error":
                # LangGraph emits an `error` event when the worker bails
                # (e.g. ModelFallbackMiddleware exhausted, RateLimitError
                # bubbled past the fallback chain). The stream closes
                # cleanly afterward — no exception reaches us — so we
                # have to remember the event saw an error to set
                # run.status correctly. Without this flag, today's
                # double-quota-exhaustion scenario shows run.status
                # = 'succeeded' even though the agent went silent.
                saw_error_event = True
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
        # Don't clobber a terminal state set by another path (e.g. the
        # user clicked Cancel and POST /cancel already wrote 'cancelled').
        # Without this guard, a cleanly-closed stream after cancel would
        # overwrite 'cancelled' with 'succeeded', and the UI would show
        # the run as successful even though the user explicitly stopped it.
        await session.refresh(run)
        if run.status not in ("cancelled", "failed"):
            run.status = "failed" if saw_error_event else "succeeded"
    except Exception as exc:  # surface to client + transcript
        await session.refresh(run)
        if run.status != "cancelled":
            run.status = "failed"
        await record_transcript_event(session, run.id, seq, {"event": "error", "detail": str(exc)})
        yield {"event": "error", "data": json.dumps({"detail": str(exc)})}
    finally:
        # Collapse redundant per-token AI partials before the final commit
        # — each partial stores the full accumulated text so far, so only
        # the highest-seq row per message id is non-redundant. Best-effort:
        # if compaction fails the transcript is still correct, just larger.
        with contextlib.suppress(Exception):
            # Compact per-token AI partials before final commit — each
            # partial stores the full accumulated text, so only the
            # highest-seq row per message id is non-redundant. Opportunistic:
            # if it fails the transcript is still correct, just larger.
            await collapse_redundant_partials(session, run.id)
        await session.commit()


async def _record_user_message(
    session: AsyncSession,
    run_id: UUID,
    content: str,
) -> None:
    """Persist a user-typed chat turn in `agent_run_transcripts`.

    LangGraph's stream only emits AI + tool messages back, so without this
    explicit write the transcript never contains the user's own typing.
    Replays + chat downloads would then show only one side of the
    conversation. Shape matches what the frontend's `extractMessage` parser
    expects (a top-level `messages` event with a `type: "human"` message
    nested in `data`).
    """
    seq = await next_seq_for_run(session, run_id)
    await record_transcript_event(
        session,
        run_id,
        seq,
        {
            "event": "messages",
            "data": {
                "type": "human",
                "content": content,
                "id": f"user-typed-{seq}",
            },
        },
    )
    await session.commit()


# ─── REST polling path (#18, #19) ─────────────────────────────────────────
#
# Background drain task: observe an already-started langgraph run, persist
# every event to `agent_run_transcripts` + record interrupts. No yielding,
# no HTTP client to disconnect — the client side polls the trajectory
# endpoint instead. This is what makes the REST transport robust to
# silently-dropped SSE connections (see task #17).


async def _drain_run_to_transcript(
    api_run_id: UUID,
    thread_id: str,
    *,
    input_payload: dict[str, Any] | None = None,
    command: dict[str, Any] | None = None,
) -> None:
    """Run the agent and persist every stream event to `agent_run_transcripts`.

    Embedded variant: instead of joining an already-running langgraph dev
    run by id, we call `agent_client.stream_run(...)` (fresh turn) or
    `agent_client.resume_run(...)` (interrupt resume) inline. The
    iteration IS the run.

    Spawned as `asyncio.create_task` by the REST start/resume/messages
    endpoints; the task is registered via `agent_client.register_drain_task`
    so the Cancel button can interrupt it.

    On crash: the run is marked `failed` and a synthetic error event
    lands in the transcript so the UI surfaces it through the same code
    path as live error events.
    """
    if (input_payload is None) == (command is None):
        msg = "_drain_run_to_transcript: pass exactly one of input_payload OR command"
        raise ValueError(msg)
    async with SessionLocal() as session:
        run = await session.get(AgentRun, api_run_id)
        if run is None:
            return
        seq = await next_seq_for_run(session, api_run_id)
        saw_error_event = False
        try:
            if input_payload is not None:
                stream = agent_client.stream_run(thread_id, input_payload)
            else:
                # command["resume"] is what propose_themes returns on user accept
                resume_payload = command["resume"]
                stream = agent_client.resume_run(thread_id, resume_payload)
            async for event in stream:
                payload = _normalize_event(event)
                if str(payload.get("event") or "") == "error":
                    # Same as the SSE drain — see comment there. LangGraph
                    # emits an `error` event then closes cleanly when the
                    # worker bails, so we have to flag the failure here
                    # explicitly or run.status ends up wrongly "succeeded".
                    saw_error_event = True
                await record_transcript_event(session, api_run_id, seq, payload)
                seq += 1
                envelope = _detect_interrupt(payload)
                if envelope is not None:
                    kind = _interrupt_kind(envelope)
                    interrupt = Interrupt(run_id=api_run_id, kind=kind, prompt_jsonb=envelope)
                    session.add(interrupt)
                    await session.flush()
                    # Inject a synthetic "interrupt" event into the transcript so
                    # the REST poller can reconstruct interrupts from trajectory
                    # alone, without needing a separate /interrupts endpoint.
                    seq_interrupt = seq
                    seq += 1
                    await record_transcript_event(
                        session,
                        api_run_id,
                        seq_interrupt,
                        {
                            "event": "interrupt",
                            "data": {
                                "interrupt_id": str(interrupt.id),
                                "kind": kind,
                                "payload": envelope,
                            },
                        },
                    )
                await session.commit()
            # Same terminal-status guard as the SSE drain — see comment
            # there. Don't overwrite a 'cancelled' set by POST /cancel.
            await session.refresh(run)
            if run.status not in ("cancelled", "failed"):
                run.status = "failed" if saw_error_event else "succeeded"
        except Exception as exc:  # broad: drain must not crash the worker
            await session.refresh(run)
            if run.status != "cancelled":
                run.status = "failed"
            await record_transcript_event(
                session,
                api_run_id,
                seq,
                {"event": "error", "data": {"detail": str(exc)}},
            )
        finally:
            with contextlib.suppress(Exception):
                # Same compaction as the SSE drain — see comment above.
                await collapse_redundant_partials(session, api_run_id)
            await session.commit()


def _build_initial_input(
    project_id: UUID,
    run_id: UUID,
    project: Project,
    artifact_rows: list[Artifact],
) -> dict[str, Any]:
    """Shape the orchestrator's first user message + state seeds.

    Pulled out of the SSE handler so the REST `/start` endpoint and the
    legacy SSE `/events` endpoint produce identical agent inputs.
    """
    photo_artifact_ids = [str(a.id) for a in artifact_rows if a.kind == "photo"]
    audio_artifact_ids = [str(a.id) for a in artifact_rows if a.kind == "audio"]
    project_meta = {
        "id": str(project_id),
        "name": project.name,
        "year": project.year,
        "audience_profile": project.audience_profile,
    }
    return {
        "project_id": str(project_id),
        "photo_artifact_ids": photo_artifact_ids,
        "audio_artifact_ids": audio_artifact_ids,
        "messages": [
            {
                "role": "user",
                "content": (
                    f"Photos indexed: {len(photo_artifact_ids)}. "
                    f"Audio transcripts indexed: {len(audio_artifact_ids)}. "
                    "Content is in the project's data store — call "
                    "`list_artifact_index` for a scan, "
                    "`search_image_analyses(query=...)` for topical retrieval, "
                    "`get_image_analysis(artifact_id=...)` to drill into one row. "
                    "Find external coverage, propose themes, gather "
                    "evidence, synthesize insights, and compose the deck.\n"
                    f"project (JSON): {json.dumps(project_meta)}\n"
                    f"run_id: {run_id}"
                ),
            }
        ],
    }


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
            photo_artifact_ids = [str(a.id) for a in artifact_rows if a.kind == "photo"]
            audio_artifact_ids = [str(a.id) for a in artifact_rows if a.kind == "audio"]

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
            # The DeterministicETLMiddleware reads `project_id`,
            # `photo_artifact_ids`, and `audio_artifact_ids` from initial
            # state at run start, calls the API's ETL endpoints in parallel
            # (which persist analysis/transcript rows to Postgres), and
            # writes counts back to state. The orchestrator reads content
            # via `list_artifact_index` / `search_image_analyses` /
            # `get_image_analysis` rather than state.
            input_payload = {
                "project_id": str(project_id),
                "photo_artifact_ids": photo_artifact_ids,
                "audio_artifact_ids": audio_artifact_ids,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            f"Photos indexed: {len(photo_artifact_ids)}. "
                            f"Audio transcripts indexed: {len(audio_artifact_ids)}. "
                            "Content is in the project's data store — call "
                            "`list_artifact_index` for a scan, "
                            "`search_image_analyses(query=...)` for topical retrieval, "
                            "`get_image_analysis(artifact_id=...)` to drill into one row. "
                            "Find external coverage, propose themes, gather "
                            "evidence, synthesize insights, and compose the deck.\n"
                            f"project (JSON): {json.dumps(project_meta)}\n"
                            f"run_id: {run_id}"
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


class ChatMessageRequest(BaseModel):
    """One free-form user message into the chat-driven deck-authoring loop."""

    content: str


@router.post("/{project_id}/runs/{run_id}/messages")
async def send_chat_message(
    project_id: UUID,
    run_id: UUID,
    payload: ChatMessageRequest,
) -> EventSourceResponse:
    """Append a user message to the chat thread and stream the agent's reply.

    Differs from `/resume` in that the run isn't necessarily paused on an
    interrupt — we're just continuing a conversation. The LangGraph SDK
    creates a fresh run on the same thread, the orchestrator's state +
    prior message history are preserved by the thread checkpoint.
    """

    async def _gen() -> AsyncIterator[dict[str, str]]:
        async with SessionLocal() as session:
            run = await session.get(AgentRun, run_id)
            if run is None or run.project_id != project_id:
                yield {"event": "error", "data": json.dumps({"detail": "run not found"})}
                return

            # Record the user's typed message BEFORE forwarding to LangGraph.
            # LangGraph won't emit it back through the stream, so this is the
            # only chance to capture it for transcript replay + chat download.
            await _record_user_message(session, run.id, payload.content)
            run.status = "running"
            await session.commit()

            async for sse_event in _stream_events_to_sse(
                session,
                run,
                agent_client.stream_chat_message(run.langgraph_thread_id, payload.content),
            ):
                yield sse_event

    return EventSourceResponse(_gen())


# ─── REST polling endpoints (parallel to /events, /resume, /messages) ──────
#
# Each endpoint kicks off the run on `langgraph dev` via `runs.create`,
# spawns `_drain_run_to_transcript` as a background task on the API
# process, and returns 200 immediately. The client polls
# `GET /api/admin/runs/{rid}/trajectory?since={seq}` to observe events,
# and `GET /api/projects/{pid}/runs/{rid}` to know when the run finishes.


class RunStartResponse(BaseModel):
    """Response shape for the three /start, /resume-async, /messages-async POSTs."""

    ok: bool
    run_id: UUID
    langgraph_run_id: str


async def _kick_off_drain(
    api_run_id: UUID,
    thread_id: str,
    *,
    input_payload: dict[str, Any] | None = None,
    command: dict[str, Any] | None = None,
) -> None:
    """Spawn the background drain task + register for thread-level cancel.

    Pass `input_payload` for a fresh turn, `command` for an interrupt
    resume. Exactly one must be set. Registers the task with
    `agent_client._thread_drain_tasks` so the Cancel button (which
    calls `cancel_runs_on_thread(thread_id)`) can find and cancel it.
    """
    import asyncio  # noqa: PLC0415  # local-only

    task = asyncio.create_task(  # fire-and-forget intentional
        _drain_run_to_transcript(
            api_run_id, thread_id, input_payload=input_payload, command=command
        )
    )
    agent_client.register_drain_task(thread_id, task)


@router.get("/{project_id}/runs/{run_id}", response_model=RunResponse)
async def get_run(
    project_id: UUID,
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunResponse:
    """Return one run's metadata (status, thread_id, timestamps).

    The REST poller hits this to know when a run flips from `running` to
    `succeeded`/`failed`/`paused` so it can stop polling.
    """
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")
    return RunResponse.model_validate(run)


@router.post("/{project_id}/runs/{run_id}/cancel")
async def cancel_run(
    project_id: UUID,
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str | int]:
    """Cancel a running agent turn — user wants to course-correct.

    Soft-cancel via LangGraph SDK: in-flight node finishes cleanly, then
    the worker stops. Avoids the "tool fired but reply never came" race
    that a hard-abort would create (e.g. delete_slide already mutated
    state but the agent's confirmation reply never reached the chat).

    The run's status is set to `cancelled` here. The drain task's
    finally-block respects that — see the `not in (cancelled, failed)`
    guard so a cleanly-closed stream doesn't overwrite our terminal
    state with `succeeded`.

    Idempotent: 409 if the run is already in a terminal state. 404 if
    the run doesn't exist on the project.
    """
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")
    if run.status in ("succeeded", "failed", "cancelled"):
        raise HTTPException(
            status_code=409,
            detail=f"run is {run.status!r}; nothing to cancel",
        )

    cancelled = await agent_client.cancel_runs_on_thread(run.langgraph_thread_id)
    run.status = "cancelled"
    run.finished_at = datetime.now(UTC)
    await session.commit()
    return {"status": "cancelled", "langgraph_runs_cancelled": cancelled}


@router.post("/{project_id}/runs/{run_id}/start", response_model=RunStartResponse)
async def start_run_rest(
    project_id: UUID,
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunStartResponse:
    """REST-transport equivalent of opening `/events` SSE.

    Kicks off the agent on `langgraph dev` without holding a stream open,
    and spawns a background drain task that writes transcript rows. The
    client polls `/trajectory?since=N` to observe.
    """
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    if run.status == "running":
        raise HTTPException(
            status_code=409,
            detail="run is already running — call /trajectory to observe",
        )

    artifact_rows = list(
        (await session.execute(select(Artifact).where(Artifact.project_id == project_id)))
        .scalars()
        .all()
    )

    run.status = "running"
    await session.commit()

    input_payload = _build_initial_input(project_id, run_id, project, artifact_rows)
    lg_run_id = await agent_client.create_run(run.langgraph_thread_id, input_payload=input_payload)
    await _kick_off_drain(run.id, run.langgraph_thread_id, input_payload=input_payload)
    return RunStartResponse(ok=True, run_id=run.id, langgraph_run_id=lg_run_id)


@router.post("/{project_id}/runs/{run_id}/resume-async", response_model=RunStartResponse)
async def resume_run_rest(
    project_id: UUID,
    run_id: UUID,
    payload: ResumeRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunStartResponse:
    """REST-transport equivalent of `/resume` — resume a paused run, no stream."""
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")
    interrupt = await session.get(Interrupt, payload.interrupt_id)
    if interrupt is None or interrupt.run_id != run_id:
        raise HTTPException(status_code=404, detail="interrupt not found")

    interrupt.response_jsonb = payload.response
    interrupt.resolved_at = datetime.now(UTC)
    run.status = "running"
    await session.commit()

    translated = _translate_resume_response(payload.response, interrupt)
    lg_run_id = await agent_client.create_run(
        run.langgraph_thread_id, command={"resume": translated}
    )
    await _kick_off_drain(run.id, run.langgraph_thread_id, command={"resume": translated})
    return RunStartResponse(ok=True, run_id=run.id, langgraph_run_id=lg_run_id)


@router.post("/{project_id}/runs/{run_id}/messages-async", response_model=RunStartResponse)
async def send_chat_message_rest(
    project_id: UUID,
    run_id: UUID,
    payload: ChatMessageRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunStartResponse:
    """REST-transport equivalent of `/messages` — append a user turn, no stream."""
    run = await session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="run not found")

    # Record the user's typed message BEFORE forwarding to LangGraph.
    # LangGraph won't emit it back through the stream, so this is the only
    # chance to capture it for transcript replay + chat download.
    await _record_user_message(session, run.id, payload.content)
    run.status = "running"
    await session.commit()

    chat_input: dict[str, Any] = {"messages": [{"role": "user", "content": payload.content}]}
    lg_run_id = await agent_client.create_run(run.langgraph_thread_id, input_payload=chat_input)
    await _kick_off_drain(run.id, run.langgraph_thread_id, input_payload=chat_input)
    return RunStartResponse(ok=True, run_id=run.id, langgraph_run_id=lg_run_id)
