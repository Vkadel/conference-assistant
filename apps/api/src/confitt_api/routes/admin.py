"""Admin scoring routes (PR9).

Per `docs/prototype-scope.md` § Validation session steps 7-9:
- GET  /api/admin/runs/{rid}/score-data — bundle of themes + labels
- POST /api/admin/runs/{rid}/labels — author submits one label
- POST /api/admin/runs/{rid}/judge — trigger the LLM-judge over all themes
- GET  /api/admin/runs/{rid}/trajectory — replay event log

Hardcoded single-user prototype: there's no auth check on "admin" —
the same `user_id="dev-user"` from settings covers it.
"""

from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..judge import judge_theme
from ..models import AgentRun, AgentRunTranscript, Interrupt, QualityLabel
from ..schemas import (
    LabelSubmitRequest,
    QualityLabelResponse,
    ScoreDataResponse,
    ThemeForScoring,
    TrajectoryEvent,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


_EXPERT_SOURCE = "expert:vir"
_JUDGE_SOURCE = "llm_judge:v0"


# ─── Extract themes from the propose_themes interrupt ─────────────────────


def _extract_themes_from_interrupt(prompt_jsonb: dict[str, Any]) -> list[ThemeForScoring]:
    """Parse the candidate themes out of an Interrupt.prompt_jsonb payload.

    Shape is what `routes/projects.py::_detect_interrupt` builds. Handles
    both langgraph SDK shapes:
      {"interrupts": [{"value": {"tool_call": {"name": "propose_themes",
                                                  "args": {"themes": [...]}}}}]}
    or
      {"interrupts": [{"value": {"action_requests": [{"name": "propose_themes",
                                                       "args": {"themes": [...]}}]}}]}
    """
    interrupts = prompt_jsonb.get("interrupts")
    if not isinstance(interrupts, list) or not interrupts:
        return []
    first = interrupts[0]
    if not isinstance(first, dict):
        return []
    value = first.get("value")
    if not isinstance(value, dict):
        return []
    args_dict: dict[str, Any] | None = None
    tool_call = value.get("tool_call")
    if isinstance(tool_call, dict):
        args_dict = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else None
    if args_dict is None:
        action_requests = value.get("action_requests")
        if isinstance(action_requests, list) and action_requests:
            first_req = action_requests[0]
            if isinstance(first_req, dict):
                req_args = first_req.get("args")
                if isinstance(req_args, dict):
                    args_dict = req_args
    if args_dict is None:
        return []
    themes_raw = args_dict.get("themes") or []
    out: list[ThemeForScoring] = []
    for idx, t in enumerate(themes_raw):
        if not isinstance(t, dict):
            continue
        out.append(
            ThemeForScoring(
                index=idx,
                claim=str(t.get("claim", "")),
                evidence_refs=list(t.get("evidence_refs") or []),
                confidence=float(t["confidence"]) if "confidence" in t else None,
            )
        )
    return out


# ─── GET /admin/runs/{rid}/score-data ─────────────────────────────────────


@router.get("/runs/{run_id}/score-data", response_model=ScoreDataResponse)
async def get_score_data(
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ScoreDataResponse:
    """Return everything the scoring page needs in one call."""
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")

    # Get project metadata for audience_profile
    from ..models import Project  # noqa: PLC0415

    project = await session.get(Project, run.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    # Find the propose_themes interrupt for this run (latest one)
    interrupt_rows = (
        (
            await session.execute(
                select(Interrupt)
                .where(Interrupt.run_id == run_id, Interrupt.kind == "propose_themes")
                .order_by(Interrupt.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not interrupt_rows:
        # Run hasn't reached the interrupt yet, or used a different kind.
        themes: list[ThemeForScoring] = []
    else:
        themes = _extract_themes_from_interrupt(interrupt_rows[0].prompt_jsonb)

    # Existing labels (both expert and judge)
    label_rows = (
        (
            await session.execute(
                select(QualityLabel)
                .where(QualityLabel.run_id == run_id)
                .order_by(QualityLabel.theme_index, QualityLabel.source)
            )
        )
        .scalars()
        .all()
    )

    return ScoreDataResponse(
        run_id=run_id,
        project_id=run.project_id,
        audience_profile=project.audience_profile,
        themes=themes,
        labels=[QualityLabelResponse.model_validate(r) for r in label_rows],
    )


# ─── POST /admin/runs/{rid}/labels ────────────────────────────────────────


@router.post(
    "/runs/{run_id}/labels",
    response_model=QualityLabelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def submit_expert_label(
    run_id: UUID,
    payload: LabelSubmitRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> QualityLabelResponse:
    """Persist one author label. Multiple labels per (run, theme) are kept."""
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")

    # Look up the original theme claim from the most recent propose_themes interrupt
    interrupt_rows = (
        (
            await session.execute(
                select(Interrupt)
                .where(Interrupt.run_id == run_id, Interrupt.kind == "propose_themes")
                .order_by(Interrupt.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    themes = (
        _extract_themes_from_interrupt(interrupt_rows[0].prompt_jsonb) if interrupt_rows else []
    )
    theme_claim = ""
    for t in themes:
        if t.index == payload.theme_index:
            theme_claim = t.claim
            break

    label = QualityLabel(
        id=uuid4(),
        run_id=run_id,
        theme_index=payload.theme_index,
        theme_claim=theme_claim,
        source=_EXPERT_SOURCE,
        would_use=payload.would_use,
        whats_missing=payload.whats_missing,
        rubric_jsonb=payload.rubric,
    )
    session.add(label)
    await session.commit()
    await session.refresh(label)
    return QualityLabelResponse.model_validate(label)


# ─── POST /admin/runs/{rid}/judge ─────────────────────────────────────────


@router.post(
    "/runs/{run_id}/judge",
    response_model=list[QualityLabelResponse],
    status_code=status.HTTP_201_CREATED,
)
async def run_judge(
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[QualityLabelResponse]:
    """Run the LLM-judge over all themes in this run; write judge labels."""
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    from ..models import Project  # noqa: PLC0415

    project = await session.get(Project, run.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    interrupt_rows = (
        (
            await session.execute(
                select(Interrupt)
                .where(Interrupt.run_id == run_id, Interrupt.kind == "propose_themes")
                .order_by(Interrupt.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    themes = (
        _extract_themes_from_interrupt(interrupt_rows[0].prompt_jsonb) if interrupt_rows else []
    )
    if not themes:
        raise HTTPException(status_code=400, detail="no themes to judge")

    written: list[QualityLabel] = []
    for theme in themes:
        verdict = await judge_theme(
            audience_profile=project.audience_profile,
            theme_claim=theme.claim,
            evidence_refs=theme.evidence_refs,
        )
        label = QualityLabel(
            id=uuid4(),
            run_id=run_id,
            theme_index=theme.index,
            theme_claim=theme.claim,
            source=_JUDGE_SOURCE,
            would_use=verdict.would_use,
            whats_missing=verdict.whats_missing,
            rubric_jsonb=verdict.rubric,
        )
        session.add(label)
        written.append(label)

    await session.commit()
    for label in written:
        await session.refresh(label)
    return [QualityLabelResponse.model_validate(label) for label in written]


# ─── GET /admin/runs/{rid}/trajectory ─────────────────────────────────────


def _summarize_event(payload: dict[str, Any]) -> str:
    """One-line text summary the trajectory replay shows inline."""
    event = payload.get("event") or payload.get("type") or "event"
    data = payload.get("data")
    if isinstance(data, dict):
        # Pick out a representative key
        for key in ("orchestrator", "messages", "updates", "custom", "__interrupt__"):
            if key in data:
                value = data[key]
                summary = str(value)
                return f"{event}: {key} → {summary[:120]}"
        keys = list(data.keys())
        return f"{event}: keys={keys[:5]}"
    return f"{event}"


@router.get(
    "/runs/{run_id}/trajectory",
    response_model=list[TrajectoryEvent],
)
async def get_trajectory(
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    since: int = -1,
) -> list[TrajectoryEvent]:
    """Return the run's transcript events shaped for the replay panel.

    `since` (query, default -1) returns only rows with `seq > since`. The
    REST-polling chat UI passes the highest seq it has so each poll is a
    cheap delta.

    Cold-replay (`since<0`) compacts `messages/partial`: each partial
    holds the full accumulated text for its message id, so a 5k-token
    reply writes hundreds of progressively-larger rows. We keep only the
    highest-seq partial per message id (the "final" partial), which
    carries the complete message. LangGraph never emits
    `messages/complete` for AI text in our stream config (only for tool
    messages), so we can't filter on that — see `transcripts.py`
    `collapse_redundant_partials` for the matching server-side compaction.

    Live deltas (`since>=0`) return every partial so the typing-indicator
    UX during an active turn stays intact.
    """
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")

    if since < 0:
        # Cold-replay path: include all non-partial rows + one partial per
        # message id (the highest seq). Subquery picks the survivor seqs;
        # outer query loads those plus everything that isn't a partial.
        # `payload_jsonb` is `json`; cast for the JSON path lookup. Guard
        # with `jsonb_typeof` so a malformed row (data not an array) is
        # ignored rather than crashing the route.
        #
        # Encryption mode: when LANGGRAPH_AES_KEY is set, payload_jsonb
        # holds `{"_enc":"fernet","ct":"..."}` ciphertext and the JSON
        # path returns NULL — `survivor_seqs` would be empty, the
        # `(kind != 'messages/partial') | seq.in_(...)` would degenerate
        # to dropping every AI text row. Same gap `collapse_redundant_partials`
        # in transcripts.py documents — proper fix is a plaintext
        # `message_id` sidecar column. Until then, fall back to including
        # ALL partials (no compaction) so cold-replay isn't worse than
        # pre-PR-48 behavior in encrypted deployments.
        from ..encryption import encryption_enabled  # noqa: PLC0415

        if encryption_enabled():
            stmt = (
                select(AgentRunTranscript)
                .where(AgentRunTranscript.run_id == run_id)
                .order_by(AgentRunTranscript.seq)
            )
        else:
            survivor_seqs = text("""
                SELECT MAX(seq) AS seq
                FROM agent_run_transcripts
                WHERE run_id = CAST(:rid AS uuid)
                  AND kind = 'messages/partial'
                  AND jsonb_typeof((payload_jsonb::jsonb) -> 'data') = 'array'
                  AND (payload_jsonb::jsonb -> 'data' -> 0 ->> 'id') IS NOT NULL
                GROUP BY (payload_jsonb::jsonb -> 'data' -> 0 ->> 'id')
            """).bindparams(rid=str(run_id))
            stmt = (
                select(AgentRunTranscript)
                .where(AgentRunTranscript.run_id == run_id)
                .where(
                    (AgentRunTranscript.kind != "messages/partial")
                    | AgentRunTranscript.seq.in_(survivor_seqs)
                )
                .order_by(AgentRunTranscript.seq)
            )
    else:
        stmt = (
            select(AgentRunTranscript)
            .where(AgentRunTranscript.run_id == run_id)
            .where(AgentRunTranscript.seq > since)
            .order_by(AgentRunTranscript.seq)
        )
    rows = (await session.execute(stmt)).scalars().all()
    from ..encryption import decrypt_payload  # noqa: PLC0415  # local-only

    out: list[TrajectoryEvent] = []
    for row in rows:
        # Decrypt transparently. Mixed-mode safe: rows from before the
        # encryption key was set come through as-is; rows written under a
        # key get plaintext-restored here. Errors (wrong key, corrupt row)
        # raise loudly rather than silently surfacing ciphertext.
        payload = decrypt_payload(row.payload_jsonb)
        out.append(
            TrajectoryEvent(
                seq=row.seq,
                ts=row.ts,
                kind=row.kind,
                source=row.source,
                summary=_summarize_event(payload),
                payload_jsonb=payload,
            )
        )
    return out
