"""LLMProvider abstraction + pinned model IDs + fallback chain.

Per AGENTS.md, code outside this module must never write a model
string literal — import from here. All model IDs are env-overridable
via `CONFITT_<NAME>_MODEL_ID` so operators can swap models without
editing source. Format matches LangChain's `init_chat_model`:
`<provider>:<model_id>` (e.g. `anthropic:claude-sonnet-4-6`,
`openai:gpt-4o`, `google_genai:gemini-2.5-flash`,
`bedrock_converse:anthropic.claude-3-5-sonnet-20241022-v2:0`,
`ollama:llama3.2-vision`).

For provider availability, install the matching extras:
    uv add langchain-openai          # for OPENAI provider
    uv add langchain-google-genai    # for GOOGLE_GENAI
    uv add langchain-aws             # for BEDROCK_CONVERSE
    uv add langchain-ollama          # for OLLAMA
"""

import os
from typing import Protocol

# ─── Primary (Anthropic) pinned model IDs ─────────────────────────────────
# Defaults verified against Anthropic's docs at release time per the
# "always use the latest GA model" directive in AGENTS.md. Override any
# of these per-process with the matching env var — no code change needed.

DEFAULT_MODEL_ID = os.environ.get("CONFITT_DEFAULT_MODEL_ID", "anthropic:claude-sonnet-4-6")
"""Default model for the orchestrator and most sub-agents."""

EVIDENCE_CHECKER_MODEL_ID = os.environ.get(
    "CONFITT_EVIDENCE_CHECKER_MODEL_ID", "anthropic:claude-haiku-4-5"
)
"""Smaller / cheaper model for `evidence-checker-agent`."""

INSIGHT_SYNTHESIZER_MODEL_ID = os.environ.get(
    "CONFITT_INSIGHT_SYNTHESIZER_MODEL_ID", "anthropic:claude-opus-4-7"
)
"""Strongest model for `insight-synthesizer-agent` synthesis pass."""

# ─── OCR / image analysis (per-call, with provider fallback) ───────────────
# OCR is the hot path for token consumption (~2,460 vision tokens per slide
# at 1568 px). Keeping it on Sonnet exhausts the org's 30k input-tok/min cap
# the moment more than ~10 photos fan out in parallel. Haiku-4.5 gives a
# fresh Anthropic per-model rate-limit pool that doesn't compete with the
# orchestrator's Sonnet calls; GPT-5 mini is a fully-independent backup so a
# sustained Anthropic outage doesn't stall extraction.

OCR_MODEL_ID = os.environ.get("CONFITT_OCR_MODEL_ID", "anthropic:claude-haiku-4-5")
"""Primary multimodal model for `analyze_image`."""

SUMMARIZATION_MODEL_ID = os.environ.get(
    "CONFITT_SUMMARIZATION_MODEL_ID", "anthropic:claude-haiku-4-5"
)
"""Model for `SummarizationMiddleware` to compress chat history when the
orchestrator approaches its context window. Haiku is fine here — the
summarization pass is a one-shot read of recent messages, doesn't need
Sonnet-level reasoning, and keeping it on a different model than the
orchestrator gives it its own rate-limit pool too."""

OCR_FALLBACK_MODEL_IDS: tuple[str, ...] = ("openai:gpt-5.4-mini",)
"""Ordered chain of cross-provider OCR backups. Each entry is tried on
`RateLimitError` from the previous in the list. `gpt-5.4-mini` matches the
generation pinned in `OPENAI_FALLBACK_MODEL_ID`; switch to `gpt-5.4-nano`
for cheaper extraction or `gpt-5.5` once GA stability is confirmed."""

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
