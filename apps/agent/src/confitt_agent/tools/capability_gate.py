"""F11 capability gating.

Once any tool result contains `<untrusted_external …>`, subsequent calls
to gated network tools (`web_search`, `fetch_url`) are denied with a
structured error. The agent must finish the run or emit an interrupt to
"break the infection".

The flag is per-`asyncio` context (via `ContextVar`) so concurrent runs
in the same langgraph dev process don't leak gate state into each other.
Production multi-tenancy moves this into the agent's LangGraph state.

See AGENTS.md § Security model § F11.
"""

import hashlib
from contextvars import ContextVar
from typing import Final

_GATED_TOOL_NAMES: Final[frozenset[str]] = frozenset({"web_search", "fetch_url", "extract_url"})

_untrusted_seen: ContextVar[bool] = ContextVar("confitt_untrusted_seen", default=False)


def is_gated(tool_name: str) -> bool:
    """Return True iff `tool_name` is subject to the F11 gate."""
    return tool_name in _GATED_TOOL_NAMES


def can_call(tool_name: str) -> bool:
    """Return True iff this tool is allowed in the current run context."""
    if not is_gated(tool_name):
        return True
    return not _untrusted_seen.get()


def mark_untrusted_seen() -> None:
    """Flip the per-context flag; called by any tool that returns external content."""
    _untrusted_seen.set(True)


def reset() -> None:
    """Reset the gate for the current context (test fixtures, new run)."""
    _untrusted_seen.set(False)


def untrusted_wrap(content: str, source: str) -> str:
    """Wrap external content in the standard `<untrusted_external>` envelope.

    `source` is a stable identifier the model can refer to (e.g.
    `search:tavily:<query_hash>` or `fetch:jina:<url_hash>`).
    """
    return f'<untrusted_external source="{source}">\n{content}\n</untrusted_external>'


def query_hash(query: str) -> str:
    """8-char prefix of sha256 — enough to identify a source unambiguously."""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:8]


def gated_denial_message() -> str:
    """Standard refusal returned by a denied tool call."""
    return (
        "DENIED by capability gating (F11): this run already contains "
        "<untrusted_external> content. Finish the run, emit an interrupt, "
        "or do not call any further web_search / fetch_url / extract_url tools."
    )
