"""Provider-wide harness profile for any Anthropic-served model.

Our `default_middleware()` constructs its own `SummarizationMiddleware`
sized from the per-model registry in `model_configs.py`. Deepagents
auto-injects its `_DeepAgentsSummarizationMiddleware` alongside, and
both classes report `.name == "SummarizationMiddleware"` so langchain's
factory dedup check rejects the pair.

The exclusion below drops the deepagents copy whenever the orchestrator
model is `anthropic:*` (bare-provider key match). It does NOT add a
system-prompt suffix — Claude doesn't need the discipline reminders the
Ollama profiles carry, since its tool-call behavior is reliable out of
the box. Per-model Anthropic profiles can be added if a specific id
ever needs prompt-shaping; until then, the provider-wide entry covers
Opus/Sonnet/Haiku uniformly.
"""

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "anthropic"


def register() -> None:
    """Register the provider-wide Anthropic harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
        ),
    )
