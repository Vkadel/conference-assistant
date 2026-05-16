"""LLMProvider abstraction + pinned model IDs.

PR1 ships the Protocol and the model-ID constants only. Concrete impls
(Anthropic direct, Bedrock, OpenAI) land alongside the first sub-agent
that actually calls an LLM (PR2).

Per AGENTS.md, code outside this module must never write a Claude model
string literal — import from here.
"""

from typing import Protocol

# ─── Pinned model IDs ──────────────────────────────────────────────────────
# Verify against Anthropic's docs at release time per the
# "always use the latest GA model" directive in AGENTS.md.

DEFAULT_MODEL_ID = "anthropic:claude-sonnet-4-5"
"""Default model for the orchestrator and most sub-agents."""

EVIDENCE_CHECKER_MODEL_ID = "anthropic:claude-haiku-4-5"
"""Smaller / cheaper model for `evidence-checker-agent`."""

INSIGHT_SYNTHESIZER_MODEL_ID = "anthropic:claude-opus-4-7"
"""Strongest model for `insight-synthesizer-agent` synthesis pass."""


class LLMProvider(Protocol):
    """Protocol every concrete LLM provider must satisfy.

    Intentionally minimal in PR1 — the surface grows alongside the first
    real consumer.
    """

    def model_id(self) -> str:
        """Return the pinned model ID this provider wraps."""
        ...
