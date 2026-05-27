"""`TavilyProvider` — lateral (keyword/topical) web search."""

import asyncio
from typing import Any

from ..config import get_settings
from .cache import get_shared_cache
from .provider import SearchMode, SearchProvider, SearchProviderError, SearchResult


class TavilyProvider(SearchProvider):
    """Tavily — agent-optimized lateral web search."""

    name: str = "tavily"
    mode: SearchMode = SearchMode.LATERAL

    async def execute(self, query: str, limit: int = 5) -> list[SearchResult]:
        """Run a Tavily search; cap-check, cache, and wrap results."""
        cache = get_shared_cache()
        cached = cache.get(self.name, self.mode.value, query)
        if cached is not None:
            return cached[:limit]

        settings = get_settings()
        if not settings.tavily_api_key:
            msg = "TAVILY_API_KEY not set"
            raise SearchProviderError(msg)
        cache.check_and_charge(self.name, settings.search_budget_tavily)

        from tavily import TavilyClient  # type: ignore[import-untyped]  # noqa: PLC0415

        client = TavilyClient(api_key=settings.tavily_api_key)

        # Tavily's Python SDK uses sync `requests` internally. Calling it
        # directly inside this ASGI coroutine trips uvicorn's blocking-
        # call detector ("Blocking call to socket.socket.connect"), which
        # surfaces as a SearchProviderError that the orchestrator reads
        # as "search is down". Run the sync call in the default thread
        # pool so it doesn't block the event loop.
        def _call() -> Any:  # noqa: ANN401 — Tavily SDK return type isn't typed
            return client.search(query=query, max_results=limit, search_depth="basic")

        try:
            raw = await asyncio.to_thread(_call)
        except Exception as exc:
            msg = f"tavily search failed: {exc}"
            raise SearchProviderError(msg) from exc

        results = [
            SearchResult(
                url=str(item.get("url", "")),
                title=str(item.get("title", "")),
                snippet=str(item.get("content", "")),
                provider=self.name,
                score=float(item.get("score", 0.0)),
                extras={"raw_score": str(item.get("score", 0.0))},
            )
            for item in raw.get("results", [])
        ]
        cache.put(self.name, self.mode.value, query, results)
        return results


def _coerce_result(item: dict[str, Any]) -> SearchResult:
    """Shared coercion (kept here so the impl is easy to inline-test)."""
    return SearchResult(
        url=str(item.get("url", "")),
        title=str(item.get("title", "")),
        snippet=str(item.get("content", "")),
        provider="tavily",
        score=float(item.get("score", 0.0)),
    )
