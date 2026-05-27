"""Provider-wide harness profile for any OpenAI-served model.

Same purpose as `_anthropic_provider.py`: drop deepagents' built-in
`_DeepAgentsSummarizationMiddleware` so our model-aware copy (added in
`default_middleware()`) is the sole summarizer in the stack.

No prompt suffix added — GPT-5.x emits structured tool calls reliably
without nudging, and OpenAI is currently only in the fallback chain
(not a primary), so prompt-shaping wouldn't run on the orchestrator
turns anyway. Keep this file lean; promote to per-model profiles if a
specific id needs custom guidance.
"""

from typing import Any

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "openai"


def _extra_middleware() -> list[Any]:
    """Lazy factory — uses the orchestrator's primary model as summarizer."""
    from ...llm.availability import resolve_primary_model_id  # noqa: PLC0415
    from ...middleware import make_proactive_summarization  # noqa: PLC0415

    return [make_proactive_summarization(resolve_primary_model_id())]


def register() -> None:
    """Register the provider-wide OpenAI harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
            extra_middleware=_extra_middleware,
        ),
    )
