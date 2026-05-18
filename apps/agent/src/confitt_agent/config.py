"""Runtime configuration for the agent.

All env-var access funnels through this module — no `os.environ` reads
elsewhere. See AGENTS.md § "Code style".
"""

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-wide settings sourced from env + `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    anthropic_api_key: str = Field(
        default="",
        description="Anthropic API key — primary LLM provider.",
    )
    openai_api_key: str = Field(
        default="",
        description="OpenAI API key — used by ModelFallbackMiddleware (1st fallback).",
    )
    google_api_key: str = Field(
        default="",
        description="Google AI API key — used by ModelFallbackMiddleware (2nd fallback). "
        "This is the consumer-tier `langchain-google-genai` key, not a Vertex AI "
        "service account.",
    )
    vfs_root: str = Field(
        default="./vfs",
        alias="CONFITT_VFS_ROOT",
        description="Local VFS root, must match apps/api's CONFITT_VFS_ROOT.",
    )
    langsmith_tracing: bool = Field(default=False)
    langsmith_project: str = Field(default="confitt-dev")

    tavily_api_key: str = Field(default="", description="Tavily lateral search.")
    exa_api_key: str = Field(default="", description="Exa semantic adjacency search.")
    jina_api_key: str = Field(default="", description="Jina Reader URL → markdown.")

    # Per-run search budgets (per docs/prototype-scope.md).
    search_budget_tavily: int = Field(default=15)
    search_budget_exa: int = Field(default=8)
    search_budget_jina: int = Field(default=30)

    # Where the agent process POSTs persistence calls (analysis results,
    # search hits). Defaults to the local FastAPI; override for staging/prod.
    api_base_url: str = Field(
        default="http://127.0.0.1:8000",
        alias="CONFITT_API_BASE_URL",
        description="Base URL for the FastAPI backend the agent posts to.",
    )


_PROVIDER_KEY_FIELDS: tuple[tuple[str, str], ...] = (
    ("ANTHROPIC_API_KEY", "anthropic_api_key"),
    ("OPENAI_API_KEY", "openai_api_key"),
    ("GOOGLE_API_KEY", "google_api_key"),
    ("TAVILY_API_KEY", "tavily_api_key"),
    ("EXA_API_KEY", "exa_api_key"),
    ("JINA_API_KEY", "jina_api_key"),
)


def _sync_provider_keys_to_environ(settings: Settings) -> None:
    """Push provider keys from pydantic-settings into `os.environ`.

    pydantic-settings reads `.env` but doesn't propagate values to `os.environ`.
    LangChain's `init_chat_model` (and most provider SDKs) read `os.environ`
    directly. Without this sync, a user with `OPENAI_API_KEY` in `.env` but
    not exported in their shell would see `ModelFallbackMiddleware` try to
    build `ChatOpenAI` and crash with "missing credentials" — even though
    the key *was* configured.

    Existing `os.environ` values are NEVER overwritten — shell exports win.
    """
    for env_key, attr in _PROVIDER_KEY_FIELDS:
        value = getattr(settings, attr, "")
        if value and not os.environ.get(env_key):
            os.environ[env_key] = value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide `Settings` singleton."""
    settings = Settings()
    _sync_provider_keys_to_environ(settings)
    return settings
