"""Search-provider abstraction + concrete impls (Tavily / Exa / Jina).

Per AGENTS.md § "Search providers go through the abstraction":
- All external content reaches the agent through this package
- Every response is wrapped in `<untrusted_external source="...">`
- Per-run budgets enforced in-process (no DB cache for prototype; in-memory)
"""

from .cache import get_shared_cache
from .exa import ExaProvider
from .jina import extract_url
from .provider import (
    SearchMode,
    SearchProvider,
    SearchProviderError,
    SearchResult,
)
from .safe_fetch import UnsafeUrlError, safe_get
from .tavily import TavilyProvider

__all__ = [
    "ExaProvider",
    "SearchMode",
    "SearchProvider",
    "SearchProviderError",
    "SearchResult",
    "TavilyProvider",
    "UnsafeUrlError",
    "extract_url",
    "get_shared_cache",
    "safe_get",
]
