"""Runtime configuration for the FastAPI app.

All env-var access funnels through this module — no `os.environ` reads
elsewhere in the codebase. See AGENTS.md § "Code style".
"""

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide `Settings` singleton."""
    return Settings()
