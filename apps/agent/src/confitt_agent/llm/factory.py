"""Cross-provider `BaseChatModel` factory with per-provider rate limiters.

OCR's fallback chain spans multiple providers (Anthropic → OpenAI), and
each provider has its own rate-limit pool. A single shared `InMemoryRate
Limiter` would either over-throttle the looser provider or under-throttle
the tighter one. We keep one bucket per provider prefix and dispatch at
build time so the same model id always grabs the right limiter.

`build_chat_model(model_id)` is the single entry point — pass an
`init_chat_model`-shaped id (e.g. `"anthropic:claude-haiku-4-5"`,
`"openai:gpt-5-mini"`) and receive a `BaseChatModel` ready to call.
"""

from typing import TYPE_CHECKING

from langchain_core.rate_limiters import InMemoryRateLimiter

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel


# Anthropic's default org cap on `claude-sonnet-4-6` is 30,000 input tokens
# per minute; a 1568-px slide image costs ~2,460 vision tokens. 0.25 req/s
# sustained (~15 req/min, ~2k avg tokens) keeps a vision-heavy run under
# cap with a 3-call burst window for short spikes. Haiku has the same
# overall org cap but lower per-call cost — same setting stays safe and
# leaves headroom.
_ANTHROPIC_LIMITER = InMemoryRateLimiter(
    requests_per_second=0.25,
    check_every_n_seconds=0.1,
    max_bucket_size=3,
)

# OpenAI Tier 1+ defaults are an order of magnitude looser than Anthropic
# prototype tiers (10k+ RPM on the smaller models). Throttle modestly so a
# spillover from the Anthropic side doesn't immediately blow OpenAI's caps
# either — 2 req/s leaves plenty of room while still preventing runaway.
_OPENAI_LIMITER = InMemoryRateLimiter(
    requests_per_second=2.0,
    check_every_n_seconds=0.1,
    max_bucket_size=10,
)

# Google Gemini gets its own bucket when we wire it; left unset for now
# so an attempt to use it surfaces as an explicit "no limiter configured"
# warning rather than silently flooding Google.
_PROVIDER_LIMITERS: dict[str, InMemoryRateLimiter] = {
    "anthropic": _ANTHROPIC_LIMITER,
    "openai": _OPENAI_LIMITER,
}


def _limiter_for(model_id: str) -> InMemoryRateLimiter | None:
    """Return the rate limiter for `model_id`'s provider prefix, or None."""
    prefix = model_id.split(":", 1)[0]
    return _PROVIDER_LIMITERS.get(prefix)


def build_chat_model(model_id: str) -> "BaseChatModel":
    """Build a rate-limited `BaseChatModel` for any supported provider.

    Args:
        model_id: An `init_chat_model`-shaped id like
            `"anthropic:claude-haiku-4-5"` or `"openai:gpt-5-mini"`.

    Returns:
        A `BaseChatModel` with the provider-appropriate rate limiter pre-
        attached. Identity-stable for repeated calls with the same id only
        in the limited sense that the underlying limiter is the same
        process-wide singleton — the chat model itself is freshly built so
        the caller can chain `.with_structured_output(...)` or
        `.with_retry(...)` without mutating shared state.
    """
    from langchain.chat_models import init_chat_model  # noqa: PLC0415

    from .model_configs import init_chat_model_kwargs  # noqa: PLC0415

    limiter = _limiter_for(model_id)
    extra = init_chat_model_kwargs(model_id)
    if limiter is None:
        return init_chat_model(model_id, timeout=60, **extra)
    return init_chat_model(model_id, timeout=60, rate_limiter=limiter, **extra)


def anthropic_limiter() -> InMemoryRateLimiter:
    """Expose the Anthropic limiter for callers that build their own model.

    `AnthropicProvider.build_chat_model()` reaches for this so its
    `ChatAnthropic` instance shares the same token bucket as the
    factory-built models — one rate-limit pool across the whole process.
    """
    return _ANTHROPIC_LIMITER
