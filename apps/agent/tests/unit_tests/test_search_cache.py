"""Unit tests for the in-process search cache + budget counter."""

import pytest
from confitt_agent.search.cache import SearchCache
from confitt_agent.search.provider import SearchProviderError, SearchResult


def _result(url: str) -> SearchResult:
    return SearchResult(url=url, title="t", snippet="s", provider="tavily")


def test_put_and_get_roundtrip() -> None:
    cache = SearchCache()
    cache.put("tavily", "lateral", "q", [_result("https://a")])
    out = cache.get("tavily", "lateral", "q")
    assert out is not None
    assert out[0].url == "https://a"


def test_get_miss_returns_none() -> None:
    cache = SearchCache()
    assert cache.get("tavily", "lateral", "nope") is None


def test_ttl_expires_entries() -> None:
    cache = SearchCache(ttl_seconds=0)
    cache.put("tavily", "lateral", "q", [_result("https://a")])
    # Already expired (ttl=0)
    assert cache.get("tavily", "lateral", "q") is None


def test_check_and_charge_increments() -> None:
    cache = SearchCache()
    cache.check_and_charge("tavily", budget=3)
    cache.check_and_charge("tavily", budget=3)
    assert cache.usage()["tavily"] == 2


def test_check_and_charge_raises_at_cap() -> None:
    cache = SearchCache()
    cache.check_and_charge("tavily", budget=2)
    cache.check_and_charge("tavily", budget=2)
    with pytest.raises(SearchProviderError, match="budget exceeded"):
        cache.check_and_charge("tavily", budget=2)


def test_reset_counters_starts_over() -> None:
    cache = SearchCache()
    cache.check_and_charge("tavily", budget=2)
    cache.reset_counters()
    cache.check_and_charge("tavily", budget=2)
    cache.check_and_charge("tavily", budget=2)
    assert cache.usage()["tavily"] == 2
