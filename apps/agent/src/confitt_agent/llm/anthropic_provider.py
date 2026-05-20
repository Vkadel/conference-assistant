"""Concrete `AnthropicProvider` — wraps `ChatAnthropic` from langchain-anthropic.

PR1 shipped the Protocol + the pinned model-ID constants only. PR2 added
the first real impl: the `analyze_image` host tool calls this to do
Claude vision multimodal image analysis. Every `ChatAnthropic` built here
shares a module-level token-bucket rate limiter so the orchestrator and
its sub-agents respect Anthropic's org-wide tokens-per-minute cap
collectively, not each in isolation.
"""

from functools import lru_cache
from typing import TYPE_CHECKING

from .factory import anthropic_limiter
from .provider import DEFAULT_MODEL_ID

if TYPE_CHECKING:
    from langchain_anthropic import ChatAnthropic


class AnthropicProvider:
    """`LLMProvider` impl backed by Claude via langchain-anthropic."""

    def __init__(self, model_id: str = DEFAULT_MODEL_ID) -> None:
        """Pin this provider to a specific model id from `llm/provider.py`."""
        self._model_id = model_id

    def model_id(self) -> str:
        """Return the pinned model ID this provider wraps."""
        return self._model_id

    def build_chat_model(self) -> "ChatAnthropic":
        """Construct a `ChatAnthropic` instance (deferred import per AGENTS.md)."""
        from langchain_anthropic import ChatAnthropic  # noqa: PLC0415

        # Strip the `anthropic:` provider prefix used in init_chat_model strings.
        model_name = self._model_id.removeprefix("anthropic:")
        return ChatAnthropic(
            model_name=model_name,
            timeout=60,
            stop=None,
            rate_limiter=anthropic_limiter(),
        )


@lru_cache(maxsize=8)
def get_provider(model_id: str = DEFAULT_MODEL_ID) -> AnthropicProvider:
    """Return a cached provider instance for the given pinned model ID."""
    return AnthropicProvider(model_id=model_id)
