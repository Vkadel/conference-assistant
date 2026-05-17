"""Test-wide isolation: prevent pydantic-settings from reading the real `.env`.

Without this, tests that monkey-patch env vars to simulate "key X is unset"
silently fail when the developer's `apps/agent/.env` contains the key —
pydantic-settings reads `.env` regardless of `os.environ` state.

The fixture `chdir`s into a clean tmp dir per test so Settings' `env_file=".env"`
resolves to a non-existent path.
"""

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _isolate_from_real_env_file(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Run every unit test from a tmp cwd so the real `apps/agent/.env` isn't read."""
    monkeypatch.chdir(tmp_path)  # type: ignore[arg-type]
    # Also clear the get_settings lru_cache so each test gets a fresh read.
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
