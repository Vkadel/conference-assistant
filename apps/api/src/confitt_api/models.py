"""SQLAlchemy models for the prototype subset of the schema.

PR1 shipped `Project`. PR2 adds `Artifact`, `AgentRun`, `AgentRunTranscript`,
`Theme` — the minimum the walking-skeleton OCR slice needs. The remaining
tables (`interrupts`, `decks`, `user_memories`, `decision_snapshots`,
`feedback_events`) land alongside the features that read them.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Project(Base):
    """A user-uploaded conference project."""

    __tablename__ = "projects"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    dates_start: Mapped[date] = mapped_column(Date, nullable=False)
    dates_end: Mapped[date] = mapped_column(Date, nullable=False)
    audience_profile: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    artifacts: Mapped[list["Artifact"]] = relationship(back_populates="project")
    runs: Mapped[list["AgentRun"]] = relationship(back_populates="project")


class Artifact(Base):
    """A single user-uploaded or ingested artifact (photo / audio / video / note)."""

    __tablename__ = "artifacts"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # photo|audio|video|note
    vfs_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_jsonb: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    project: Mapped[Project] = relationship(back_populates="artifacts")


class AgentRun(Base):
    """One end-to-end agent invocation for a project."""

    __tablename__ = "agent_runs"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    langgraph_thread_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False
    )  # pending|running|succeeded|failed|cancelled
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship(back_populates="runs")
    transcripts: Mapped[list["AgentRunTranscript"]] = relationship(back_populates="run")


class AgentRunTranscript(Base):
    """Append-only record of every event emitted during an agent run.

    Prototype subset of the production schema (see `docs/data-posture-and-eval.md`):
    no partitioning, no parent_seq, no prompt_template_version, no cost columns —
    those land when the eval-runner needs the slicing dimensions.
    """

    __tablename__ = "agent_run_transcripts"

    transcript_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    run_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)  # monotonic per run
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_jsonb: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    langsmith_trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    run: Mapped[AgentRun] = relationship(back_populates="transcripts")


class Interrupt(Base):
    """A HITL pause emitted by the agent (theme confirmation, etc.).

    `prompt_jsonb` is what the agent showed the user; `response_jsonb` is
    the user's reply (NULL until the run is resumed via POST /resume).
    """

    __tablename__ = "interrupts"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_jsonb: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    response_jsonb: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QualityLabel(Base):
    """One expert or LLM-judge label on one theme of one run.

    Primary signal is `would_use` (binary). `rubric_jsonb` is optional
    diagnostic data. See `docs/prototype-scope.md` § "Why we are not
    optimizing Cohen's κ".
    """

    __tablename__ = "quality_labels"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    theme_index: Mapped[int] = mapped_column(Integer, nullable=False)
    theme_claim: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # expert:vir | llm_judge:v0
    would_use: Mapped[bool | None] = mapped_column(nullable=True)
    whats_missing: Mapped[str | None] = mapped_column(Text, nullable=True)
    rubric_jsonb: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Theme(Base):
    """A candidate (or accepted) theme produced by `theme-discovery-agent`.

    PR2 lays down the table so PR3's interrupt machinery can populate it
    without another migration round-trip.
    """

    __tablename__ = "themes"

    id: Mapped[UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    supporting_evidence_jsonb: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="proposed"
    )  # proposed|accepted|rejected|edited
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
