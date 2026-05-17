"""LLMProvider abstraction + pinned model IDs + fallback chain.

PR1 shipped the Protocol and the Anthropic-only model constants.
PR7 adds:
  - Concrete OpenAI / Gemini fallbacks for `ModelFallbackMiddleware`.
  - `default_fallback_chain()` for the middleware to consume.

Per AGENTS.md, code outside this module must never write a model
string literal — import from here.
"""

from typing import Protocol

# ─── Primary (Anthropic) pinned model IDs ─────────────────────────────────
# Verify against Anthropic's docs at release time per the "always use the
# latest GA model" directive in AGENTS.md. Update in one place when a new
# Claude generation lands.

DEFAULT_MODEL_ID = "anthropic:claude-sonnet-4-6"
"""Default model for the orchestrator and most sub-agents."""

EVIDENCE_CHECKER_MODEL_ID = "anthropic:claude-haiku-4-5"
"""Smaller / cheaper model for `evidence-checker-agent`."""

INSIGHT_SYNTHESIZER_MODEL_ID = "anthropic:claude-opus-4-7"
"""Strongest model for `insight-synthesizer-agent` synthesis pass."""

# ─── Fallback chain ────────────────────────────────────────────────────────
# Consumed by `ModelFallbackMiddleware` registered in `middleware/__init__.py`.
# When the primary fails (network, rate limit, provider outage), retry
# the model call through each entry below in order. Tool-call state,
# message history, and the rest of the agent loop survive the swap.
#
# Why not just register one fallback? Provider outages cluster — if Anthropic
# is down and OpenAI is rate-limiting from spillover traffic, Gemini is the
# next-best fully-independent provider.
#
# Cost note: the middleware retries on ANY failure. Pair with
# ModelCallLimitMiddleware (already in default_middleware) so a flapping
# primary can't run up a tab on the fallback chain.

OPENAI_FALLBACK_MODEL_ID = "openai:gpt-5.4"
GOOGLE_FALLBACK_MODEL_ID = "google_genai:gemini-2.5-pro"


def default_fallback_chain() -> tuple[str, ...]:
    """Return the ordered list of fallback model IDs.

    Kept as a function (not a constant) so tests can monkey-patch the
    chain to assert behavior without touching the agent graph.
    """
    return (OPENAI_FALLBACK_MODEL_ID, GOOGLE_FALLBACK_MODEL_ID)


# ─── Protocol ──────────────────────────────────────────────────────────────


class LLMProvider(Protocol):
    """Protocol every concrete LLM provider must satisfy.

    Intentionally minimal — the surface grows alongside the first real
    consumer. PR2 shipped `AnthropicProvider`; future providers (Bedrock,
    Vertex AI) implement this same protocol when we need them.
    """

    def model_id(self) -> str:
        """Return the pinned model ID this provider wraps."""
        ...
