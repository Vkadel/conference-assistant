"""Image-analysis routes (Phase 1 of the three-phase pipeline).

The agent's `analyze_image` tool POSTs each completed analysis here; the
UI carousel GETs the current set; PATCH and POST /redo let the user edit
or re-extract a single image. All edits / redos insert a *new* row and
set the previous row's `superseded_by` pointer, so we keep full history.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..audio_transcription import transcribe_audio as run_audio_transcription
from ..db import get_session
from ..image_analysis import analyze_image as run_image_analysis
from ..models import Artifact, ImageAnalysis, Project
from ..schemas import (
    ImageAnalysisCreateRequest,
    ImageAnalysisEditRequest,
    ImageAnalysisRedoRequest,
    ImageAnalysisResponse,
    ImageAnalysisSearchHit,
    ImageAnalysisSearchRequest,
    TranscriptResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects", tags=["image_analyses"])


async def _require_project(session: AsyncSession, project_id: UUID) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"project {project_id} not found")
    return project


async def _require_artifact(
    session: AsyncSession,
    project_id: UUID,
    artifact_id: UUID,
) -> Artifact:
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None or artifact.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"artifact {artifact_id} not in project {project_id}",
        )
    return artifact


async def _next_attempt_number(session: AsyncSession, artifact_id: UUID) -> int:
    """Return max(attempt_number)+1 across ALL analyses for this artifact."""
    stmt = select(ImageAnalysis.attempt_number).where(ImageAnalysis.artifact_id == artifact_id)
    rows = (await session.execute(stmt)).scalars().all()
    return (max(rows, default=0) or 0) + 1


async def _attach_embedding(row: ImageAnalysis) -> None:
    """Compute + assign the bge-base embedding from the row's text fields.

    Best-effort: if the model isn't downloaded yet, or encode raises for
    any reason, log + leave embedding NULL. The analysis still saves
    correctly — semantic search simply won't find this row until a
    backfill runs. Offloaded to a thread to keep the event loop free
    during the ~50-200 ms encode pass.
    """
    try:
        from ..embeddings import build_searchable_text, embed_documents  # noqa: PLC0415

        text = build_searchable_text(
            caption=row.caption,
            visual_summary=row.visual_summary,
            bullets=list(row.bullets) if row.bullets else None,
            raw_text=row.raw_text,
        )
        if not text.strip():
            return
        vecs = await asyncio.to_thread(embed_documents, [text])
        row.embedding = vecs[0]
    except Exception as exc:  # embedding is opportunistic
        logger.warning("embedding compute failed for analysis %s: %s", row.id, exc)


# Keys on `artifact.source_jsonb` that signal an analyze attempt failed
# after exhausting retries. Used by the UI to advance etlComplete past
# partial-failure ETL (chat-pane + slide-grid count failed-and-given-up
# photos as "settled," same as successfully-analyzed ones).
_ANALYZE_FAILED_AT = "analyze_failed_at"
_ANALYZE_ERROR = "analyze_error"
_ANALYZE_ERROR_MAX_CHARS = 300


async def _mark_analyze_failed(
    session: AsyncSession,
    artifact: Artifact,
    exc: BaseException,
) -> None:
    """Stamp a failure marker on artifact.source_jsonb + commit.

    Truncates the error message so a verbose traceback can't blow up the
    JSONB cell. The exception is still re-raised by the caller — this is
    purely durable bookkeeping for the UI's benefit.
    """
    from sqlalchemy.orm.attributes import flag_modified  # noqa: PLC0415

    source = dict(artifact.source_jsonb or {})
    source[_ANALYZE_FAILED_AT] = datetime.now(UTC).isoformat()
    source[_ANALYZE_ERROR] = str(exc)[:_ANALYZE_ERROR_MAX_CHARS]
    artifact.source_jsonb = source
    # JSONB in SQLAlchemy doesn't notice in-place dict edits — reassign
    # then flag_modified to force the UPDATE to fire.
    flag_modified(artifact, "source_jsonb")
    await session.commit()


async def _clear_analyze_failed(session: AsyncSession, artifact: Artifact) -> None:
    """Remove a stale failure marker so a later success doesn't carry it.

    No-op when no marker is set (the common case — most artifacts
    succeed first try).
    """
    source = artifact.source_jsonb or {}
    if _ANALYZE_FAILED_AT not in source and _ANALYZE_ERROR not in source:
        return
    from sqlalchemy.orm.attributes import flag_modified  # noqa: PLC0415

    new_source = {k: v for k, v in source.items() if k not in (_ANALYZE_FAILED_AT, _ANALYZE_ERROR)}
    artifact.source_jsonb = new_source
    flag_modified(artifact, "source_jsonb")
    await session.commit()


async def _resolve_artifact_id(
    session: AsyncSession, project_id: UUID, payload: ImageAnalysisCreateRequest
) -> UUID:
    """Resolve artifact_id from the payload — prefer explicit, fall back to vfs_path."""
    if payload.artifact_id is not None:
        await _require_artifact(session, project_id, payload.artifact_id)
        return payload.artifact_id
    if payload.vfs_path:
        stmt = select(Artifact).where(
            Artifact.project_id == project_id,
            Artifact.vfs_path == payload.vfs_path,
        )
        artifact = (await session.execute(stmt)).scalar_one_or_none()
        if artifact is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail=f"no artifact with vfs_path={payload.vfs_path!r} in project {project_id}",
            )
        return artifact.id
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="must supply either artifact_id or vfs_path",
    )


@router.post(
    "/{project_id}/image_analyses",
    response_model=ImageAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_image_analysis(
    project_id: UUID,
    payload: ImageAnalysisCreateRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ImageAnalysisResponse:
    """Persist one fresh analysis (called by the agent's `analyze_image`).

    Supersedes any prior non-superseded row for the same artifact so the
    "current" analysis is always the row with `superseded_by IS NULL`.
    """
    await _require_project(session, project_id)
    artifact_id = await _resolve_artifact_id(session, project_id, payload)

    attempt = await _next_attempt_number(session, artifact_id)
    new_row = ImageAnalysis(
        project_id=project_id,
        artifact_id=artifact_id,
        run_id=payload.run_id,
        attempt_number=attempt,
        raw_text=payload.raw_text,
        caption=payload.caption,
        bullets=payload.bullets,
        layout=payload.layout,
        visual_summary=payload.visual_summary,
        chart_or_diagram=payload.chart_or_diagram,
        emphasis=payload.emphasis,
        confidence_low_high=payload.confidence_low_high,
        user_correction_hint=payload.user_correction_hint,
    )
    session.add(new_row)
    await session.flush()  # populate new_row.id before the supersedes update
    await _attach_embedding(new_row)

    # Supersede prior current row(s) for this artifact, if any.
    await session.execute(
        update(ImageAnalysis)
        .where(
            ImageAnalysis.artifact_id == artifact_id,
            ImageAnalysis.id != new_row.id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .values(superseded_by=new_row.id)
    )
    await session.commit()
    await session.refresh(new_row)
    return ImageAnalysisResponse.model_validate(new_row)


@router.post(
    "/{project_id}/image_analyses/search",
    response_model=list[ImageAnalysisSearchHit],
)
async def search_image_analyses(
    project_id: UUID,
    payload: ImageAnalysisSearchRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ImageAnalysisSearchHit]:
    """Semantic search across this project's current image analyses.

    Embeds `payload.query` with bge-base, ranks current (non-superseded)
    analyses by cosine similarity, returns the top `payload.k` matches.
    Rows without embeddings are excluded — run the backfill script if
    you see fewer results than expected.

    Cosine values are normalized to `[0, 1]` for typical bge-base output
    (the model L2-normalizes). 0.7+ is a strong topical match; 0.5+ is
    loose; below that, treat as noise.
    """
    await _require_project(session, project_id)
    from ..embeddings import embed_query  # noqa: PLC0415

    try:
        q_vec = await asyncio.to_thread(embed_query, payload.query)
    except FileNotFoundError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    # `<=>` is pgvector's cosine distance operator (0=identical, 2=opposite).
    # Similarity = 1 - distance. The HNSW index handles the ORDER BY for us.
    from sqlalchemy import func as sa_func  # noqa: PLC0415

    distance = ImageAnalysis.embedding.cosine_distance(q_vec)
    stmt = (
        select(
            ImageAnalysis.id,
            ImageAnalysis.artifact_id,
            ImageAnalysis.caption,
            ImageAnalysis.visual_summary,
            (sa_func.cast(1, distance.type) - distance).label("score"),
        )
        .where(
            ImageAnalysis.project_id == project_id,
            ImageAnalysis.superseded_by.is_(None),
            ImageAnalysis.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(payload.k)
    )
    rows = (await session.execute(stmt)).all()
    return [
        ImageAnalysisSearchHit(
            analysis_id=r.id,
            artifact_id=r.artifact_id,
            caption=r.caption,
            visual_summary=r.visual_summary,
            score=float(r.score),
        )
        for r in rows
    ]


@router.get(
    "/{project_id}/image_analyses",
    response_model=list[ImageAnalysisResponse],
)
async def list_image_analyses(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: int | None = None,
    offset: int = 0,
) -> list[ImageAnalysisResponse]:
    """Return the current (non-superseded) analysis per artifact in this project.

    Ordered by `created_at` ascending so the UI carousel can render in
    upload / extraction order. Pagination via `limit` and `offset` query
    params — `limit` unset returns the full list (backwards-compatible
    with callers that consume the whole carousel). Pass `limit` to bound
    the response when an agent or paginated UI consumes the endpoint.
    """
    await _require_project(session, project_id)
    stmt = (
        select(ImageAnalysis)
        .where(
            ImageAnalysis.project_id == project_id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .order_by(ImageAnalysis.created_at.asc())
        .offset(offset)
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [ImageAnalysisResponse.model_validate(r) for r in rows]


@router.get(
    "/{project_id}/image_analyses/by-artifact/{artifact_id}",
    response_model=ImageAnalysisResponse,
)
async def get_image_analysis_by_artifact(
    project_id: UUID,
    artifact_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ImageAnalysisResponse:
    """Return the current (non-superseded) analysis for one artifact.

    Used by the agent's `get_image_analysis` tool to fetch a full row by
    artifact id after the user (or a sub-agent) has narrowed down a
    target via `list_artifact_index` or `search_image_analyses`. Returns
    404 if the artifact has no analysis yet (e.g. ETL has not run, or
    the artifact failed analysis).
    """
    await _require_project(session, project_id)
    stmt = select(ImageAnalysis).where(
        ImageAnalysis.project_id == project_id,
        ImageAnalysis.artifact_id == artifact_id,
        ImageAnalysis.superseded_by.is_(None),
    )
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"no analysis for artifact {artifact_id} in project {project_id}",
        )
    return ImageAnalysisResponse.model_validate(row)


@router.patch(
    "/{project_id}/image_analyses/{analysis_id}",
    response_model=ImageAnalysisResponse,
)
async def edit_image_analysis(
    project_id: UUID,
    analysis_id: UUID,
    payload: ImageAnalysisEditRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ImageAnalysisResponse:
    """User-driven manual edit: insert a new row with the patched fields.

    Pulls the current row, applies whatever subset of fields the user
    supplied, inserts as a new row with attempt_number+1, marks old row as
    superseded. `reviewed_at` is stamped on the new row.
    """
    await _require_project(session, project_id)
    current = await session.get(ImageAnalysis, analysis_id)
    if current is None or current.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"image_analysis {analysis_id} not in project {project_id}",
        )
    if current.superseded_by is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="cannot edit a superseded analysis; edit the current row instead",
        )

    attempt = await _next_attempt_number(session, current.artifact_id)
    edited = ImageAnalysis(
        project_id=project_id,
        artifact_id=current.artifact_id,
        run_id=current.run_id,
        attempt_number=attempt,
        raw_text=payload.raw_text if payload.raw_text is not None else current.raw_text,
        caption=payload.caption if payload.caption is not None else current.caption,
        bullets=payload.bullets if payload.bullets is not None else list(current.bullets),
        layout=payload.layout if payload.layout is not None else current.layout,
        visual_summary=payload.visual_summary
        if payload.visual_summary is not None
        else current.visual_summary,
        chart_or_diagram=payload.chart_or_diagram
        if payload.chart_or_diagram is not None
        else current.chart_or_diagram,
        emphasis=payload.emphasis if payload.emphasis is not None else list(current.emphasis),
        confidence_low_high=current.confidence_low_high,
        user_correction_hint=current.user_correction_hint,
        user_notes=payload.user_notes if payload.user_notes is not None else current.user_notes,
        reviewed_at=datetime.now(UTC),
    )
    session.add(edited)
    await session.flush()
    await _attach_embedding(edited)
    current.superseded_by = edited.id
    await session.commit()
    await session.refresh(edited)
    return ImageAnalysisResponse.model_validate(edited)


@router.post(
    "/{project_id}/artifacts/{artifact_id}/analyze",
    response_model=ImageAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
async def analyze_artifact(
    project_id: UUID,
    artifact_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ImageAnalysisResponse:
    """Run Claude vision on an artifact and persist the result.

    Idempotent: if a non-superseded analysis already exists for this
    artifact, return it without calling Anthropic. The ETL middleware
    (apps/agent) hits this once per photo at run start, and a fresh run
    on an already-extracted project should be near-free.

    Force a re-extraction by hitting `POST /image_analyses/{id}/redo`
    instead — that endpoint always creates a new attempt.
    """
    await _require_project(session, project_id)
    artifact = await _require_artifact(session, project_id, artifact_id)

    existing_stmt = select(ImageAnalysis).where(
        ImageAnalysis.artifact_id == artifact_id,
        ImageAnalysis.superseded_by.is_(None),
    )
    existing = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        return ImageAnalysisResponse.model_validate(existing)

    try:
        result = await run_image_analysis(artifact.vfs_path, hint=None)
    except Exception as exc:
        # Persist a failure marker so the UI can distinguish "still trying"
        # from "tried and gave up." Without this, the chat-pane + slide-grid
        # sit at 99% forever when any photo exhausts its retries.
        await _mark_analyze_failed(session, artifact, exc)
        raise

    # On success, clear any stale failure marker from a prior attempt.
    await _clear_analyze_failed(session, artifact)

    attempt = await _next_attempt_number(session, artifact_id)
    new_row = ImageAnalysis(
        project_id=project_id,
        artifact_id=artifact_id,
        run_id=None,
        attempt_number=attempt,
        raw_text=result.raw_text,
        caption=result.caption,
        bullets=result.bullets,
        layout=result.layout,
        visual_summary=result.visual_summary,
        chart_or_diagram=result.chart_or_diagram,
        emphasis=result.emphasis,
        confidence_low_high=result.confidence_low_high,
    )
    session.add(new_row)
    await session.flush()
    await _attach_embedding(new_row)

    # Supersede any prior current row for this artifact.
    await session.execute(
        update(ImageAnalysis)
        .where(
            ImageAnalysis.artifact_id == artifact_id,
            ImageAnalysis.id != new_row.id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .values(superseded_by=new_row.id)
    )
    await session.commit()
    await session.refresh(new_row)
    return ImageAnalysisResponse.model_validate(new_row)


@router.post(
    "/{project_id}/image_analyses/{analysis_id}/redo",
    response_model=ImageAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
async def redo_image_analysis(
    project_id: UUID,
    analysis_id: UUID,
    payload: ImageAnalysisRedoRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ImageAnalysisResponse:
    """Re-run Claude vision on the artifact, optionally with a hint.

    Calls `image_analysis.analyze_image` directly (no agent involvement)
    and supersedes the prior row. The hint, when present, is appended to
    the analysis prompt so the model treats it as a correction.
    """
    await _require_project(session, project_id)
    current = await session.get(ImageAnalysis, analysis_id)
    if current is None or current.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"image_analysis {analysis_id} not in project {project_id}",
        )
    artifact = await _require_artifact(session, project_id, current.artifact_id)

    result = await run_image_analysis(artifact.vfs_path, hint=payload.hint)

    attempt = await _next_attempt_number(session, current.artifact_id)
    new_row = ImageAnalysis(
        project_id=project_id,
        artifact_id=current.artifact_id,
        run_id=None,  # user-driven redo isn't tied to an agent run
        attempt_number=attempt,
        raw_text=result.raw_text,
        caption=result.caption,
        bullets=result.bullets,
        layout=result.layout,
        visual_summary=result.visual_summary,
        chart_or_diagram=result.chart_or_diagram,
        emphasis=result.emphasis,
        confidence_low_high=result.confidence_low_high,
        user_correction_hint=payload.hint,
        user_notes=current.user_notes,
    )
    session.add(new_row)
    await session.flush()
    await _attach_embedding(new_row)

    # Supersede prior current row(s) for this artifact.
    await session.execute(
        update(ImageAnalysis)
        .where(
            ImageAnalysis.artifact_id == current.artifact_id,
            ImageAnalysis.id != new_row.id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .values(superseded_by=new_row.id)
    )
    await session.commit()
    await session.refresh(new_row)
    return ImageAnalysisResponse.model_validate(new_row)


@router.post(
    "/{project_id}/artifacts/{artifact_id}/transcribe",
    response_model=TranscriptResponse,
    status_code=status.HTTP_201_CREATED,
)
async def transcribe_artifact(
    project_id: UUID,
    artifact_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TranscriptResponse:
    """Run Whisper on an audio artifact and persist the transcript.

    Idempotent: if `artifact.source_jsonb.transcript` already exists, return
    it without re-running Whisper. The ETL middleware (apps/agent) hits this
    once per audio artifact at run start.
    """
    await _require_project(session, project_id)
    artifact = await _require_artifact(session, project_id, artifact_id)
    if artifact.kind != "audio":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"artifact {artifact_id} is kind={artifact.kind!r}; transcribe requires audio",
        )

    # Reuse a previously-computed transcript when one is already cached.
    source = dict(artifact.source_jsonb or {})
    cached = source.get("transcript")
    if isinstance(cached, dict) and "segments" in cached and "language" in cached:
        return TranscriptResponse.model_validate({"artifact_id": str(artifact_id), **cached})

    result = await run_audio_transcription(artifact.vfs_path)
    transcript_payload = result.to_dict()
    source["transcript"] = transcript_payload
    artifact.source_jsonb = source
    await session.commit()
    return TranscriptResponse.model_validate(
        {"artifact_id": str(artifact_id), **transcript_payload}
    )
