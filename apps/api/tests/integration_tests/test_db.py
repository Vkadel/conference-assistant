"""Integration test — requires `make up` (real Postgres + applied migrations).

Marked `integration`; skipped in default `pytest` runs.
"""

from datetime import date
from uuid import uuid4

import pytest
from confitt_api.db import SessionLocal
from confitt_api.models import Project
from sqlalchemy import select

pytestmark = pytest.mark.integration


async def test_project_roundtrip() -> None:
    """Insert and read back a `Project` row to confirm the DB layer is wired."""
    project = Project(
        id=uuid4(),
        name="NeurIPS-test",
        year=2026,
        dates_start=date(2026, 12, 1),
        dates_end=date(2026, 12, 6),
        audience_profile="engineering leads at a mid-stage AI startup",
    )

    async with SessionLocal() as session:
        session.add(project)
        await session.commit()

        result = await session.execute(select(Project).where(Project.id == project.id))
        loaded = result.scalar_one()
        assert loaded.name == "NeurIPS-test"
        assert loaded.year == 2026

        await session.delete(loaded)
        await session.commit()
