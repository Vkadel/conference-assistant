"""Unit tests for /healthz — no DB required (DB call is patched)."""

from unittest.mock import AsyncMock

from confitt_api.db import get_session
from confitt_api.main import app
from fastapi.testclient import TestClient


def _ok_session() -> AsyncMock:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=None)
    return session


def _broken_session() -> AsyncMock:
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=RuntimeError("connection refused"))
    return session


def test_healthz_returns_ok_when_db_reachable() -> None:
    async def override():
        yield _ok_session()

    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app)
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "db": "ok"}
    finally:
        app.dependency_overrides.clear()


def test_healthz_reports_degraded_when_db_unreachable() -> None:
    async def override():
        yield _broken_session()

    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app)
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "degraded", "db": "unreachable"}
    finally:
        app.dependency_overrides.clear()
