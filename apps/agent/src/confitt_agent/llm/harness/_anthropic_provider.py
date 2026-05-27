"""Provider-wide harness profile for any Anthropic-served model.

Drops deepagents' built-in `_DeepAgentsSummarizationMiddleware` (which
fires `before_model` and uses a static threshold) and replaces it with
our `ProactiveSummarizationMiddleware` (fires `before_agent`, sized
per-model from `model_configs.py`).

Does NOT add a system-prompt suffix — Claude's tool-call discipline is
reliable out of the box. Per-model Anthropic profiles can be added if a
specific id ever needs prompt-shaping; until then, this provider-wide
entry covers Opus/Sonnet/Haiku uniformly.

Summarizer model selection: provider-wide profiles can't know which
specific Anthropic model is the orchestrator at registration time. We
default to the orchestrator's primary model via `resolve_primary_model_id()`
at agent-build time. If that doesn't resolve to an Anthropic model (e.g.
when a sub-agent on a different provider falls back here), the summarizer
is whatever the orchestrator is — fine, because it's already configured
in the registry.
"""

from typing import Any

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "anthropic"


def _extra_middleware() -> list[Any]:
    """Lazy factory — uses the orchestrator's primary model as summarizer."""
    from ...llm.availability import resolve_primary_model_id  # noqa: PLC0415
    from ...middleware import make_proactive_summarization  # noqa: PLC0415

    return [make_proactive_summarization(resolve_primary_model_id())]


def register() -> None:
    """Register the provider-wide Anthropic harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
            extra_middleware=_extra_middleware,
        ),
    )
