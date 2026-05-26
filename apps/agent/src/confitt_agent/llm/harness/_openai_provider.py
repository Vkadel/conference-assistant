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

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "openai"


def register() -> None:
    """Register the provider-wide OpenAI harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
        ),
    )
