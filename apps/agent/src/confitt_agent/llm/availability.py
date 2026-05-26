"""Runtime detection of which LLM providers are actually usable.

Centralizes the "which provider is configured + reachable" check so
both orchestrator primary selection AND the fallback chain agree on
what's available. Commenting out a key (or pointing `OLLAMA_HOST` at
an unreachable box) removes that provider from EVERYWHERE — primary
and fallback alike — instead of silently 401'ing on every call.

Two public entry points:

- `resolve_primary_model_id()` — what `create_deep_agent` should use
  as its `model=`. Honors an explicit `CONFITT_DEFAULT_MODEL_ID`
  (and validates the prefix is available, raising at startup
  otherwise — surface the misconfig loudly, not as a 401 storm).
  Auto-picks the first reachable provider when unset.
- `available_fallback_chain()` — the ordered list of fallback model
  ids for `ModelFallbackMiddleware`. Excludes the primary's provider
  (no point retrying the same provider that just failed).
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache

from ..config import get_settings
from .provider import (
    GOOGLE_FALLBACK_MODEL_ID,
    OPENAI_FALLBACK_MODEL_ID,
)

_log = logging.getLogger(__name__)

# Stable per-provider default used by primary auto-pick AND fallback
# chain. Anthropic intentionally does NOT reference `provider.py`'s
# `DEFAULT_MODEL_ID` — that constant follows `CONFITT_DEFAULT_MODEL_ID`,
# so if the user pointed it at ollama, the "anthropic" slot would
# wrongly resolve to ollama too. Hardcoding the canonical anthropic
# default decouples the two. Per-role overrides
# (CONFITT_EVIDENCE_CHECKER_MODEL_ID, ...) still come from provider.py.
_ANTHROPIC_DEFAULT_PRIMARY_ID = "anthropic:claude-sonnet-4-6"

_PROVIDER_DEFAULT_PRIMARY: dict[str, str] = {
    "ollama": "ollama:" + os.environ.get("CONFITT_OLLAMA_FALLBACK_MODEL_ID", "qwen3-coder:30b"),
    "anthropic": _ANTHROPIC_DEFAULT_PRIMARY_ID,
    "openai": OPENAI_FALLBACK_MODEL_ID,
    "google_genai": GOOGLE_FALLBACK_MODEL_ID,
}

# Default precedence — local-first (free, survives paid-quota exhaustion).
# Override with `CONFITT_PROVIDER_ORDER`. Same env var is used to order
# the fallback chain so primary + fallback stay consistent.
_DEFAULT_PROVIDER_ORDER: tuple[str, ...] = ("ollama", "anthropic", "openai", "google_genai")


def _ollama_reachable(host: str, timeout_s: float = 2.0) -> bool:
    """Probe `<host>/api/version`; return True iff it answers 2xx fast.

    Synchronous on purpose — runs once at module/middleware build time,
    not on every call. 2-second timeout keeps slow DNS / unreachable
    hosts from holding up langgraph dev's import.
    """
    try:
        import urllib.error  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415

        url = host.rstrip("/") + "/api/version"
        _HTTP_2XX = 2  # ruff PLR2004 — local constant
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # noqa: S310  # host from trusted env
            return resp.status // 100 == _HTTP_2XX
    except (OSError, urllib.error.URLError, ValueError):
        return False


@lru_cache(maxsize=1)
def provider_availability() -> dict[str, bool]:
    """Return a {provider_prefix: is_usable} map, cached per process.

    Cached because the probe + key check is a one-shot decision at
    process start — re-probing on every call would spam the Ollama box
    and slow down every LLM dispatch. Reset by restarting the agent.
    """
    settings = get_settings()
    ollama_host = os.environ.get("OLLAMA_HOST")
    avail = {
        "ollama": bool(ollama_host) and _ollama_reachable(ollama_host),
        "anthropic": bool(settings.anthropic_api_key),
        "openai": bool(settings.openai_api_key),
        "google_genai": bool(settings.google_api_key),
    }
    _log.info("provider availability: %s", {k: "yes" if v else "no" for k, v in avail.items()})
    return avail


def _provider_order_from_env(env_var: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """Parse `CONFITT_PROVIDER_ORDER` / `CONFITT_FALLBACK_ORDER`.

    The short-form names `openai` / `google` in the env value are
    normalized to the init_chat_model prefixes (`openai`,
    `google_genai`) used by the rest of this module.
    """
    raw = os.environ.get(env_var)
    if not raw:
        return default
    aliases = {"google": "google_genai", "gemini": "google_genai"}
    out: list[str] = []
    for token in raw.split(","):
        norm = aliases.get(token.strip().lower(), token.strip().lower())
        if norm:
            out.append(norm)
    return tuple(out) if out else default


def resolve_primary_model_id() -> str:
    """Return the model id `create_deep_agent` should use as primary.

    Resolution order:
      1. `CONFITT_DEFAULT_MODEL_ID` if set — validate that the prefix's
         provider is currently usable, else raise (so a misconfigured
         primary surfaces at startup, not as a 401 storm at runtime).
      2. Auto-pick: scan `CONFITT_PROVIDER_ORDER` (or default) and pick
         the first provider whose key is set / endpoint is reachable.
      3. Raise if nothing is available.
    """
    avail = provider_availability()
    explicit = os.environ.get("CONFITT_DEFAULT_MODEL_ID")

    if explicit:
        prefix = explicit.split(":", 1)[0]
        if not avail.get(prefix):
            availability_summary = ", ".join(
                f"{p}={'yes' if ok else 'no'}" for p, ok in avail.items()
            )
            msg = (
                f"CONFITT_DEFAULT_MODEL_ID={explicit!r} but provider "
                f"{prefix!r} is not configured / reachable. "
                f"Availability: {availability_summary}. Either set the "
                f"matching env var (e.g. OLLAMA_HOST, OPENAI_API_KEY) or "
                f"change CONFITT_DEFAULT_MODEL_ID to a usable provider."
            )
            raise RuntimeError(msg)
        _log.info("primary model (explicit CONFITT_DEFAULT_MODEL_ID): %s", explicit)
        return explicit

    order = _provider_order_from_env("CONFITT_PROVIDER_ORDER", _DEFAULT_PROVIDER_ORDER)
    for provider in order:
        if avail.get(provider):
            picked = _PROVIDER_DEFAULT_PRIMARY[provider]
            _log.info(
                "primary model (auto-picked from %s): %s",
                order,
                picked,
            )
            return picked

    msg = (
        "No LLM provider is configured. Set at least one of "
        "ANTHROPIC_API_KEY, OPENAI_API_KEY, GOOGLE_API_KEY, or OLLAMA_HOST "
        "(with a reachable host)."
    )
    raise RuntimeError(msg)


def available_fallback_chain() -> tuple[str, ...]:
    """Return the ordered fallback chain pruned to live providers.

    Excludes the primary's provider — no point retrying through the same
    provider that just emitted the error. Order comes from
    `CONFITT_FALLBACK_ORDER` (defaults to `CONFITT_PROVIDER_ORDER` so the
    same precedence applies unless explicitly diverged).
    """
    avail = provider_availability()
    primary = resolve_primary_model_id()
    primary_prefix = primary.split(":", 1)[0]

    # Default fallback order = same as primary order, minus the primary
    # provider. Operator can override with CONFITT_FALLBACK_ORDER.
    primary_order = _provider_order_from_env("CONFITT_PROVIDER_ORDER", _DEFAULT_PROVIDER_ORDER)
    order = _provider_order_from_env("CONFITT_FALLBACK_ORDER", primary_order)

    chain: list[str] = []
    for provider in order:
        if provider == primary_prefix:
            continue  # no point retrying the same provider
        if avail.get(provider):
            chain.append(_PROVIDER_DEFAULT_PRIMARY[provider])
    if chain:
        _log.info("model fallback chain (live): %s", " -> ".join(chain))
    else:
        _log.info(
            "model fallback chain (live): empty — primary %s carries everything",
            primary,
        )
    return tuple(chain)
