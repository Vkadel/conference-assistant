"""In-process 24h TTL cache for search responses + per-run budget counters.

The production version writes to `search_query_cache` in Postgres and
archives full responses to S3 (per docs/plan.md § Search providers). PR6
ships the simplest viable thing — a dict keyed by (provider, mode, query)
with TTL and per-provider counters.
"""

import time
from dataclasses import dataclass

from .provider import SearchProviderError, SearchResult


@dataclass
class CacheEntry:
    """One cached search response."""

    results: list[SearchResult]
    inserted_at: float


class SearchCache:
    """Thread-unsafe in-process cache + budget counter. One per process is fine.

    PR6 keeps this simple: a single global instance shared by all providers.
    Budgets are per-process, which for the prototype (single user, single
    process) is equivalent to per-run.
    """

    def __init__(self, ttl_seconds: float = 60 * 60 * 24) -> None:
        """Construct an empty cache with `ttl_seconds` retention per entry."""
        self.ttl_seconds = ttl_seconds
        self._store: dict[tuple[str, str, str], CacheEntry] = {}
        self._counters: dict[str, int] = {}

    def _now(self) -> float:
        return time.monotonic()

    def get(self, provider: str, mode: str, query: str) -> list[SearchResult] | None:
        """Return cached results for `(provider, mode, query)` or None."""
        entry = self._store.get((provider, mode, query))
        if entry is None:
            return None
        if self._now() - entry.inserted_at > self.ttl_seconds:
            del self._store[(provider, mode, query)]
            return None
        return list(entry.results)

    def put(self, provider: str, mode: str, query: str, results: list[SearchResult]) -> None:
        """Insert or replace the cache entry for `(provider, mode, query)`."""
        self._store[(provider, mode, query)] = CacheEntry(
            results=list(results), inserted_at=self._now()
        )

    def check_and_charge(self, provider: str, budget: int) -> None:
        """Atomically charge one call against `provider`'s budget; raise on cap."""
        current = self._counters.get(provider, 0)
        if current >= budget:
            msg = f"search budget exceeded for {provider!r}: {current} calls used, cap = {budget}"
            raise SearchProviderError(msg)
        self._counters[provider] = current + 1

    def reset_counters(self) -> None:
        """Test helper / per-run reset hook."""
        self._counters.clear()

    def usage(self) -> dict[str, int]:
        """Return a snapshot of per-provider call counts."""
        return dict(self._counters)


_shared_cache: SearchCache | None = None


def get_shared_cache() -> SearchCache:
    """Process-wide singleton."""
    global _shared_cache  # noqa: PLW0603
    if _shared_cache is None:
        _shared_cache = SearchCache()
    return _shared_cache
