"""`ExaProvider` — adjacent (neural similarity) search."""

import asyncio
from typing import Any

from ..config import get_settings
from .cache import get_shared_cache
from .provider import SearchMode, SearchProvider, SearchProviderError, SearchResult


class ExaProvider(SearchProvider):
    """Exa — semantic similarity search. Used for cross-conference adjacency."""

    name: str = "exa"
    mode: SearchMode = SearchMode.ADJACENT

    async def execute(self, query: str, limit: int = 5) -> list[SearchResult]:
        """Run an Exa neural search; cap-check, cache, wrap."""
        cache = get_shared_cache()
        cached = cache.get(self.name, self.mode.value, query)
        if cached is not None:
            return cached[:limit]

        settings = get_settings()
        if not settings.exa_api_key:
            msg = "EXA_API_KEY not set"
            raise SearchProviderError(msg)
        cache.check_and_charge(self.name, settings.search_budget_exa)

        from exa_py import Exa  # noqa: PLC0415  # defer heavy import

        client = Exa(api_key=settings.exa_api_key)

        # `exa_py` uses sync `requests` internally — same ASGI blocking-
        # call issue as TavilyProvider. Offload to a thread.
        def _call() -> Any:  # noqa: ANN401 — exa_py return type isn't typed
            return client.search(query=query, num_results=limit, type="neural")

        try:
            raw = await asyncio.to_thread(_call)
        except Exception as exc:
            msg = f"exa search failed: {exc}"
            raise SearchProviderError(msg) from exc

        results = []
        for item in getattr(raw, "results", []) or []:
            results.append(
                SearchResult(
                    url=getattr(item, "url", "") or "",
                    title=getattr(item, "title", "") or "",
                    snippet=getattr(item, "text", "") or getattr(item, "summary", "") or "",
                    provider=self.name,
                    score=float(getattr(item, "score", 0.0) or 0.0),
                )
            )
        cache.put(self.name, self.mode.value, query, results)
        return results
