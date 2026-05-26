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
"""

from typing import Any

from ..llm.availability import available_fallback_chain
from .etl import DeterministicETLMiddleware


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
    # call so `image_analyses` and `transcripts` are in state by the time
    # the orchestrator decides what to dispatch.
    middleware.append(DeterministicETLMiddleware())

    # NOTE: `SummarizationMiddleware` is NOT added here. `create_deep_agent`
    # wires its own copy internally (uses the orchestrator's model — Sonnet
    # 4.6 — see deepagents/graph.py:create_summarization_middleware). Adding
    # another instance trips the factory's "remove duplicate middleware
    # instances" assertion. If we ever want a cheaper-model summarization
    # pass (Haiku instead of Sonnet), exclude deepagents' default via its
    # public alias and inject our own; for the prototype the built-in is
    # fine.

    fallbacks = available_fallback_chain()
    if fallbacks:
        # Provider redundancy: when Anthropic (the primary set on
        # create_deep_agent's `model=`) fails, retry through OpenAI then
        # Gemini. Tool-call state + message history survive the swap.
        middleware.append(ModelFallbackMiddleware(*fallbacks))

    # PR2 cap: 20 LLM calls / run, terminate gracefully on hit. Matches
    # the spirit of the search-budget cap in docs/prototype-scope.md.
    # Stays after the fallback so a flapping primary doesn't burn the
    # entire fallback budget on retries.
    middleware.append(ModelCallLimitMiddleware(run_limit=20, exit_behavior="end"))

    return middleware
