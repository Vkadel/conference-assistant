"""Jina Reader — URL → clean markdown extraction.

Calls `https://r.jina.ai/<url>` which returns a Markdown rendering of the
target page. Behind the `SearchProvider` family architecturally but with
a different surface — it's URL → text, not query → URLs.
"""

import httpx

from ..config import get_settings
from .cache import get_shared_cache
from .provider import SearchProviderError
from .safe_fetch import _validate_url  # internal reuse is fine


async def extract_url(url: str) -> str:
    """Fetch + extract `url` via Jina Reader; cap-check, cache, return markdown."""
    cache = get_shared_cache()
    cached = cache.get("jina", "extract", url)
    if cached is not None and cached:
        # We stash the markdown as a single SearchResult.snippet entry.
        return cached[0].snippet

    settings = get_settings()
    if not settings.jina_api_key:
        msg = "JINA_API_KEY not set"
        raise SearchProviderError(msg)
    cache.check_and_charge("jina", settings.search_budget_jina)

    # SSRF gate on the *target* URL (Jina itself reaches it for us).
    _validate_url(url)

    jina_url = f"https://r.jina.ai/{url}"
    headers = {"Authorization": f"Bearer {settings.jina_api_key}", "Accept": "text/markdown"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(jina_url, headers=headers)
            response.raise_for_status()
            markdown = response.text
    except httpx.HTTPError as exc:
        msg = f"jina reader failed for {url!r}: {exc}"
        raise SearchProviderError(msg) from exc

    # Stash under the provider for cache lookups.
    from .provider import SearchResult  # noqa: PLC0415  # break circular at module load

    cache.put(
        "jina",
        "extract",
        url,
        [SearchResult(url=url, title="", snippet=markdown, provider="jina")],
    )
    return markdown
