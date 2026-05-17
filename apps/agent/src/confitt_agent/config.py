"""Runtime configuration for the agent.

All env-var access funnels through this module — no `os.environ` reads
elsewhere. See AGENTS.md § "Code style".
"""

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide `Settings` singleton."""
    return Settings()
