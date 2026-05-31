"""Runtime configuration for the FastAPI app.

All env-var access funnels through this module — no `os.environ` reads
elsewhere in the codebase. See AGENTS.md § "Code style".
"""

import os
from functools import lru_cache

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App-wide settings sourced from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://confitt:confitt@localhost:5432/confitt"),
        description="Async SQLAlchemy URL for the prototype Postgres.",
    )
    cors_allow_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        description="Allowed origins for the Next.js dev server.",
    )
    vfs_root: str = Field(
        default="./vfs",
        description="Filesystem root for the prototype VFS (per AGENTS.md "
        "'shape of code' rule — same interface as the future S3VfsBackend).",
    )
    user_id: str = Field(
        default="dev-user",
        description="Hardcoded single-user id for prototype (per docs/prototype-scope.md).",
    )
    langgraph_url: str = Field(
        default="http://localhost:2024",
        description="URL of the local `langgraph dev` server.",
    )
    langgraph_graph_id: str = Field(
        default="confitt",
        description="Graph id declared in apps/agent/langgraph.json.",
    )
    youtube_api_key: str | None = Field(
        default=None,
        description=(
            "YouTube Data API v3 key (free; Google Cloud Console). "
            "Used to enrich YouTube-sourced audio with metadata. "
            "Audio download itself goes through yt-dlp and does not require this key."
        ),
    )
    anthropic_api_key: str = Field(
        default="",
        description=(
            "Anthropic API key — the API process calls Claude vision directly "
            "via image_analysis.py (for /artifacts/{id}/analyze and /redo). "
            "Without this key those endpoints return 500."
        ),
    )
    max_photos_per_project: int = Field(
        default=50,
        description=(
            "Hard cap on `photo` artifacts per project. Beyond this, "
            "Anthropic vision rate limits + the ~$5 per-run cost envelope "
            "from docs/prototype-scope.md start biting. For the full "
            "~351-photo conference corpus, use stride sampling at ingest time."
        ),
    )
    design_styles_root: str = Field(
        default="./design-styles",
        description=(
            "Filesystem root for the bundled design-style catalog. "
            "Locally: run `make sync-design-styles` once to populate. "
            "In containers: the Dockerfile bakes the same path at build "
            "time. Relative paths are resolved against the repo root so "
            "the API process can be launched from any cwd."
        ),
    )
    thread_ttl_days: int = Field(
        default=3,
        alias="CONFITT_THREAD_TTL_DAYS",
        description=(
            "Threads (agent_runs + langgraph checkpoint rows) older than "
            "this many days are deleted by the background cleanup task. "
            "Default 3 — prototype phase, conversations don't usually "
            "stay relevant past that. Raise for long-running deck-authoring "
            "sessions, lower to control DB growth."
        ),
    )
    thread_cleanup_interval_hours: int = Field(
        default=6,
        alias="CONFITT_THREAD_CLEANUP_INTERVAL_HOURS",
        description=(
            "How often the background cleanup task wakes up. The first "
            "run fires immediately at app startup (catch-up); subsequent "
            "runs fire every `interval_hours`. 6 = 4x per day, plenty for "
            "the prototype's churn rate."
        ),
    )


def _sync_anthropic_key_to_environ(settings: Settings) -> None:
    """Push ANTHROPIC_API_KEY into os.environ.

    pydantic-settings reads `.env` but doesn't propagate into os.environ.
    `image_analysis.analyze_image` and `judge.judge_theme` both call
    `os.environ.get("ANTHROPIC_API_KEY")` directly (matching the
    Anthropic SDK convention). Without this sync, a `.env`-only key
    silently fails.

    Existing os.environ values are NEVER overwritten — shell exports
    win, so production setups using AWS Secrets / Kubernetes secrets
    keep their precedence.
    """
    if settings.anthropic_api_key and not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide `Settings` singleton."""
    settings = Settings()
    _sync_anthropic_key_to_environ(settings)
    return settings
