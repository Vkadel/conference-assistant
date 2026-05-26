"""Default middleware stack — see AGENTS.md § "Compose behavior through middleware".

PR2: `ModelCallLimitMiddleware` (cost guardrail).
PR7: `ModelFallbackMiddleware` (provider redundancy). The chain is built
     dynamically from whichever providers are reachable at startup —
     paid providers detected via API key presence, Ollama detected via
     HTTP probe — so the agent adapts to what's actually exposed instead
     of failing on a missing credential. Order is env-configurable via
     `CONFITT_FALLBACK_ORDER` (default: ollama,openai,google).
ETL: `DeterministicETLMiddleware` runs server-side OCR + transcription via
     the API before the orchestrator's first LLM turn, so the agent never
     sees raw file paths or pays tokens to loop over artifacts.
"""

import logging
import os
from typing import Any

from ..config import get_settings
from ..llm import GOOGLE_FALLBACK_MODEL_ID, OPENAI_FALLBACK_MODEL_ID
from .etl import DeterministicETLMiddleware

_log = logging.getLogger(__name__)


def _ollama_reachable(host: str, timeout_s: float = 2.0) -> bool:
    """Probe `<host>/api/version`; return True iff it answers 2xx fast.

    Synchronous on purpose — runs once at module/middleware build time, not
    on every call. A 2-second timeout keeps slow DNS / unreachable hosts
    from holding up langgraph dev's import; we'd rather skip Ollama than
    stall on startup.
    """
    try:
        import urllib.error  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415

        url = host.rstrip("/") + "/api/version"
        _HTTP_2XX = 2  # local constant — ruff PLR2004
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # noqa: S310  # host comes from a trusted env var
            return resp.status // 100 == _HTTP_2XX
    except (OSError, urllib.error.URLError, ValueError):
        return False


def _ollama_fallback_model_id() -> str | None:
    """Return `ollama:<model>` if OLLAMA_HOST is set and reachable, else None.

    Pulls the model name from `CONFITT_OLLAMA_FALLBACK_MODEL_ID` (sensible
    default for a 3090-class box). Reachability is probed once so an
    unreachable Ollama box drops out of the chain cleanly.
    """
    host = os.environ.get("OLLAMA_HOST")
    if not host:
        return None
    if not _ollama_reachable(host):
        _log.info("ollama host %s not reachable — skipping in fallback chain", host)
        return None
    model = os.environ.get("CONFITT_OLLAMA_FALLBACK_MODEL_ID", "qwen3-coder:30b")
    return f"ollama:{model}"


def _available_fallbacks() -> tuple[str, ...]:
    """Return the fallback chain pruned to providers reachable RIGHT NOW.

    Each provider entry is checked independently:
      - Ollama: HTTP probe on OLLAMA_HOST/api/version
      - OpenAI / Google: presence of API key (the SDK raises at construct
        time without one, so an absent key is effectively unreachable)

    The order is controlled by `CONFITT_FALLBACK_ORDER` (comma-separated
    provider names), defaulting to `ollama,openai,google` — local-first
    because (a) it's free and (b) it survives paid-provider quota
    exhaustion, which is what we hit today. Set
    `CONFITT_FALLBACK_ORDER=openai,google,ollama` to prefer paid quality
    with Ollama as the last-resort backup, or any other ordering.

    Providers that are present in the order but not reachable get
    silently skipped (logged at INFO). Empty chain is valid — the
    primary model on `create_deep_agent` carries the entire load with no
    fallback. We surface this at startup so an operator can tell.
    """
    settings = get_settings()
    available: dict[str, str | None] = {
        "ollama": _ollama_fallback_model_id(),
        "openai": OPENAI_FALLBACK_MODEL_ID if settings.openai_api_key else None,
        "google": GOOGLE_FALLBACK_MODEL_ID if settings.google_api_key else None,
    }
    raw_order = os.environ.get("CONFITT_FALLBACK_ORDER", "ollama,openai,google")
    order = [p.strip().lower() for p in raw_order.split(",") if p.strip()]
    chain = [available[p] for p in order if p in available and available[p] is not None]
    # `chain` is `list[str | None]` after the filter — pyright/mypy can't
    # narrow through the `if available[p] is not None` step. Cast.
    typed_chain: list[str] = [m for m in chain if m is not None]
    if typed_chain:
        _log.info("model fallback chain (live): %s", " -> ".join(typed_chain))
    else:
        _log.info("model fallback chain (live): empty — primary model carries everything")
    return tuple(typed_chain)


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

    fallbacks = _available_fallbacks()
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
