"""Pydantic-validation tests for `ProjectCreate` (date ordering, bounds)."""

from datetime import date

import pytest
from confitt_api.schemas import ProjectCreate
from pydantic import ValidationError


def test_valid_payload() -> None:
    project = ProjectCreate(
        name="NeurIPS 2026",
        year=2026,
        dates_start=date(2026, 12, 1),
        dates_end=date(2026, 12, 6),
        audience_profile="engineering leads at a mid-stage AI startup",
    )
    assert project.year == 2026


def test_rejects_reversed_dates() -> None:
    with pytest.raises(ValidationError, match="dates_end"):
        ProjectCreate(
            name="X",
            year=2026,
            dates_start=date(2026, 12, 6),
            dates_end=date(2026, 12, 1),
            audience_profile="anyone",
        )


def test_rejects_implausible_year() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(
            name="X",
            year=1800,
            dates_start=date(2026, 1, 1),
            dates_end=date(2026, 1, 2),
            audience_profile="anyone",
        )


def test_rejects_empty_name() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(
            name="",
            year=2026,
            dates_start=date(2026, 1, 1),
            dates_end=date(2026, 1, 2),
            audience_profile="anyone",
        )
