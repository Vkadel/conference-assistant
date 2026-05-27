"""Default middleware stack — see AGENTS.md § "Compose behavior through middleware".

PR2: `ModelCallLimitMiddleware` (cost guardrail).
PR7: `ModelFallbackMiddleware` (provider redundancy). The chain is built
     from `llm.availability.available_fallback_chain`, which probes each
     provider (key presence for paid, HTTP probe for Ollama) and excludes
     the primary's provider. Commenting out an API key, or pointing
     OLLAMA_HOST at an unreachable box, removes that provider from both
     primary and fallback selection automatically.
ETL: `DeterministicETLMiddleware` runs server-side OCR + transcription via
     the API before the orchestrator's first LLM turn, so the agent never
     sees raw file paths or pays tokens to loop over artifacts.

Summarization: lives in the per-model harness profile's `extra_middleware`,
not in this list. Hooks `before_agent` (start of each user turn) rather
than `before_model` (every model call), so it can never split a tool-call
loop mid-stream. See `proactive_summarization.py`.
"""

from typing import Any

from ..llm.availability import available_fallback_chain
from ..llm.model_configs import get_model_config
from .etl import DeterministicETLMiddleware
from .proactive_summarization import ProactiveSummarizationMiddleware


def default_middleware() -> list[Any]:
    """Return the orchestrator's default middleware list.

    Imported lazily so module-load doesn't pull in langchain prematurely.
    """
    from langchain.agents.middleware.model_call_limit import (  # noqa: PLC0415
        ModelCallLimitMiddleware,
    )
    from langchain.agents.middleware.model_fallback import (  # noqa: PLC0415
        ModelFallbackMiddleware,
    )

    middleware: list[Any] = []

    # ETL runs first — it must finish before the orchestrator's first LLM
    # call so the analyses + transcripts are persisted to Postgres and
    # the indexed-count flags land in state by the time the orchestrator
    # decides what to dispatch. (Content stays in the data store; the
    # orchestrator reads it via tools.)
    middleware.append(DeterministicETLMiddleware())

    fallbacks = available_fallback_chain()
    if fallbacks:
        # Provider redundancy: when the primary fails, retry through the
        # detected reachable providers. Tool-call state + message
        # history survive the swap.
        middleware.append(ModelFallbackMiddleware(*fallbacks))

    # PR2 cap: 20 LLM calls / run, terminate gracefully on hit. Matches
    # the spirit of the search-budget cap in docs/prototype-scope.md.
    # Stays after the fallback so a flapping primary doesn't burn the
    # entire fallback budget on retries.
    middleware.append(ModelCallLimitMiddleware(run_limit=20, exit_behavior="end"))

    return middleware


def make_proactive_summarization(
    model_id: str,
    *,
    threshold: int | None = None,
) -> ProactiveSummarizationMiddleware:
    """Build a per-model summarizer for use in a `HarnessProfile.extra_middleware`.

    Reads `summarization_threshold` from `model_configs.get_model_config(model_id)`
    by default. Passing `threshold` overrides for one-off tuning.
    """
    cfg = get_model_config(model_id)
    return ProactiveSummarizationMiddleware(
        model_id=model_id,
        threshold=threshold if threshold is not None else cfg.summarization_threshold,
    )
