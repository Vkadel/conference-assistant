"""Harness profile for `deepseek-v4-pro:cloud` served via Ollama Cloud.

The 1.6T MoE flagship with 1M native context, FP8 quantized, hosted on
Ollama Cloud's NVIDIA Blackwell infrastructure. Tool-call discipline is
excellent out of the box (no anti-format clauses needed); the `thinking`
capability is opt-in (we don't enable it).

What this profile adds:

1. `excluded_middleware = {_DeepAgentsSummarizationMiddleware}` — drops
   deepagents' built-in summarization (which fires `before_model` and
   uses static thresholds).

2. `extra_middleware = [ProactiveSummarizationMiddleware]` — our own
   summarization that fires `before_agent` (once per user turn, never
   mid-tool-loop), sized from `model_configs.py`. Emits `custom` stream
   events so the chat UI can show a "Compacting…" badge during the
   2-5 second compaction window.

The 30k summarization threshold is deliberately aggressive for a 1M
context model — see `model_configs.py` for the cost rationale (without
aggressive compaction, message-history input grows linearly and per-
turn input cost grows exponentially across a long chat).
"""

from typing import Any

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "deepseek-v4-pro:cloud"


def _extra_middleware() -> list[Any]:
    """Lazy factory — invoked at agent-build time, after settings load."""
    from ...middleware import make_proactive_summarization  # noqa: PLC0415

    return [make_proactive_summarization(f"ollama:{_KEY}")]


def register() -> None:
    """Register the deepseek-v4-pro:cloud harness profile."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
            extra_middleware=_extra_middleware,
        ),
    )
