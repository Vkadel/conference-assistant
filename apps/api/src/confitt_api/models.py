"""SQLAlchemy models for the prototype subset of the schema.

PR1 ships only `Project`. The remaining 10 tables from `docs/plan.md`
§ Data model land in PR2 alongside the walking-skeleton sub-agent.
"""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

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
