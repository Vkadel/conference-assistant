"""LLM provider abstraction.

All model IDs are pinned in `provider.py` — no string literals elsewhere.
See AGENTS.md § "Pin model IDs in one config module".
"""

from .anthropic_provider import AnthropicProvider, get_provider
from .provider import (
    DEFAULT_MODEL_ID,
    EVIDENCE_CHECKER_MODEL_ID,
    INSIGHT_SYNTHESIZER_MODEL_ID,
    LLMProvider,
)

__all__ = [
    "DEFAULT_MODEL_ID",
    "EVIDENCE_CHECKER_MODEL_ID",
    "INSIGHT_SYNTHESIZER_MODEL_ID",
    "AnthropicProvider",
    "LLMProvider",
    "get_provider",
]
