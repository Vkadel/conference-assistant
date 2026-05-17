"""LLM provider abstraction + harness-profile registrations + fallback chain.

All model IDs are pinned in `provider.py` — no string literals elsewhere.
See AGENTS.md § "Pin model IDs in one config module".
"""

from . import profiles as _profiles  # noqa: F401  # import triggers registration
from .anthropic_provider import AnthropicProvider, get_provider
from .provider import (
    DEFAULT_MODEL_ID,
    EVIDENCE_CHECKER_MODEL_ID,
    GOOGLE_FALLBACK_MODEL_ID,
    INSIGHT_SYNTHESIZER_MODEL_ID,
    OPENAI_FALLBACK_MODEL_ID,
    LLMProvider,
    default_fallback_chain,
)

__all__ = [
    "DEFAULT_MODEL_ID",
    "EVIDENCE_CHECKER_MODEL_ID",
    "GOOGLE_FALLBACK_MODEL_ID",
    "INSIGHT_SYNTHESIZER_MODEL_ID",
    "OPENAI_FALLBACK_MODEL_ID",
    "AnthropicProvider",
    "LLMProvider",
    "default_fallback_chain",
    "get_provider",
]
