"""Image-analysis routes (Phase 1 of the three-phase pipeline).

The agent's `analyze_image` tool POSTs each completed analysis here; the
UI carousel GETs the current set; PATCH and POST /redo let the user edit
or re-extract a single image. All edits / redos insert a *new* row and
set the previous row's `superseded_by` pointer, so we keep full history.
"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..image_analysis import analyze_image as run_image_analysis
from ..models import Artifact, ImageAnalysis, Project
from ..schemas import (
    ImageAnalysisCreateRequest,
    ImageAnalysisEditRequest,
    ImageAnalysisRedoRequest,
    ImageAnalysisResponse,
)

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
        slide_title=payload.slide_title,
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


@router.get(
    "/{project_id}/image_analyses",
    response_model=list[ImageAnalysisResponse],
)
async def list_image_analyses(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ImageAnalysisResponse]:
    """Return the current (non-superseded) analysis per artifact in this project.

    Ordered by `created_at` ascending so the UI carousel can render in
    upload / extraction order.
    """
    await _require_project(session, project_id)
    stmt = (
        select(ImageAnalysis)
        .where(
            ImageAnalysis.project_id == project_id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .order_by(ImageAnalysis.created_at.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [ImageAnalysisResponse.model_validate(r) for r in rows]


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
        slide_title=payload.slide_title if payload.slide_title is not None else current.slide_title,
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

    Synchronous, single-image extraction trigger — same code path as /redo
    but doesn't require a prior analysis row. Useful for E2E tests and
    for one-off "analyze just this image" UI affordances that don't want
    to invoke the full agent run.
    """
    await _require_project(session, project_id)
    artifact = await _require_artifact(session, project_id, artifact_id)

    result = await run_image_analysis(artifact.vfs_path, hint=None)

    attempt = await _next_attempt_number(session, artifact_id)
    new_row = ImageAnalysis(
        project_id=project_id,
        artifact_id=artifact_id,
        run_id=None,
        attempt_number=attempt,
        raw_text=result.raw_text,
        slide_title=result.slide_title,
        bullets=result.bullets,
        layout=result.layout,
        visual_summary=result.visual_summary,
        chart_or_diagram=result.chart_or_diagram,
        emphasis=result.emphasis,
        confidence_low_high=result.confidence_low_high,
    )
    session.add(new_row)
    await session.flush()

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
        slide_title=result.slide_title,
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
