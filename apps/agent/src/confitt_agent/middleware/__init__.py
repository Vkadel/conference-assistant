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

from ..llm.availability import available_fallback_chain, resolve_primary_model_id
from ..llm.factory import build_chat_model
from ..llm.model_configs import get_model_config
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
    from langchain.agents.middleware.summarization import (  # noqa: PLC0415
        SummarizationMiddleware,
    )

    middleware: list[Any] = []

    # ETL runs first — it must finish before the orchestrator's first LLM
    # call so the analyses + transcripts are persisted to Postgres and
    # the indexed-count flags land in state by the time the orchestrator
    # decides what to dispatch. (Content stays in the data store; the
    # orchestrator reads it via tools.)
    middleware.append(DeterministicETLMiddleware())

    # Model-aware summarization. We construct our own instance instead of
    # leaning on `create_deep_agent`'s auto-injected built-in (which
    # ignores per-model context budgets — same threshold for qwen3's 40k
    # window and Sonnet's 1M). The trigger is sized from the registry
    # so swapping `CONFITT_DEFAULT_MODEL_ID` picks up the right budget.
    # Each registered harness profile must list `SummarizationMiddleware`
    # in `excluded_middleware` to drop deepagents' duplicate.
    primary_id = resolve_primary_model_id()
    primary_cfg = get_model_config(primary_id)
    middleware.append(
        SummarizationMiddleware(
            model=build_chat_model(primary_id),
            trigger=("tokens", primary_cfg.summarization_threshold),
            keep=("messages", 20),
        )
    )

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
