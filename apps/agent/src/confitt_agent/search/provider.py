"""SearchProvider Protocol + shared types.

Concrete impls live in `tavily.py`, `exa.py`, `jina.py`. See AGENTS.md
§ "Search providers go through the abstraction" for the invariants.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol


class SearchMode(str, Enum):
    """How the provider should interpret the query."""

    LATERAL = "lateral"
    """Keyword/topical (Tavily). 'Find recap blogs of NeurIPS 2026.'"""

    ADJACENT = "adjacent"
    """Neural similarity (Exa). 'Find conferences whose themes resemble X.'"""

    SPECIALIZED = "specialized"
    """Source-specific (Reddit, OpenAlex, arXiv, …) — not in PR6 scope."""


class SearchProviderError(RuntimeError):
    """Raised when a provider call fails or hits a budget cap."""


@dataclass(frozen=True)
class SearchResult:
    """One row returned by a `SearchProvider.execute()` call."""

    url: str
    title: str
    snippet: str
    provider: str
    score: float = 0.0
    extras: dict[str, str] = field(default_factory=dict)


class SearchProvider(Protocol):
    """Every concrete provider satisfies this surface.

    Implementations must:
    - Self-enforce the per-run budget via the shared cache / counter
    - Never raise on a soft failure (return empty list); raise on cap hit
      or hard failure (auth, network)
    """

    name: str
    mode: SearchMode

    async def execute(self, query: str, limit: int = 5) -> list[SearchResult]:
        """Run the query and return up to `limit` results."""
        ...
