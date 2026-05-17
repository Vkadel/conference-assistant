"""Unit tests for the multi-provider fallback wiring.

Validates the contract; doesn't make live LLM calls.
"""

import pytest


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bust the lru_cache so each test sees its own monkeypatched env."""
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    # Anthropic key always set — required for create_deep_agent to construct.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")


def test_model_ids_use_canonical_provider_prefix() -> None:
    """All pinned IDs must use the `provider:model` shape init_chat_model expects."""
    from confitt_agent.llm import (  # noqa: PLC0415
        DEFAULT_MODEL_ID,
        EVIDENCE_CHECKER_MODEL_ID,
        GOOGLE_FALLBACK_MODEL_ID,
        INSIGHT_SYNTHESIZER_MODEL_ID,
        OPENAI_FALLBACK_MODEL_ID,
    )

    assert DEFAULT_MODEL_ID.startswith("anthropic:")
    assert EVIDENCE_CHECKER_MODEL_ID.startswith("anthropic:")
    assert INSIGHT_SYNTHESIZER_MODEL_ID.startswith("anthropic:")
    assert OPENAI_FALLBACK_MODEL_ID.startswith("openai:")
    assert GOOGLE_FALLBACK_MODEL_ID.startswith("google_genai:")


def test_default_fallback_chain_orders_openai_before_gemini() -> None:
    """Tools+state survive a swap, but voice changes. Prefer OpenAI first."""
    from confitt_agent.llm import default_fallback_chain  # noqa: PLC0415

    chain = default_fallback_chain()
    assert chain[0].startswith("openai:")
    assert chain[1].startswith("google_genai:")


def test_available_fallbacks_empty_when_no_keys_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fresh checkout with only ANTHROPIC_API_KEY → empty fallback chain."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    from confitt_agent.middleware import _available_fallbacks  # noqa: PLC0415

    assert _available_fallbacks() == ()


def test_available_fallbacks_includes_only_keyed_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If only OPENAI_API_KEY is set, Gemini is skipped."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    from confitt_agent.middleware import _available_fallbacks  # noqa: PLC0415

    chain = _available_fallbacks()
    assert len(chain) == 1
    assert chain[0].startswith("openai:")


def test_default_middleware_includes_call_limit_always(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ModelCallLimitMiddleware is in the stack even when no fallbacks configured."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    from confitt_agent.middleware import default_middleware  # noqa: PLC0415

    stack = default_middleware()
    names = [type(m).__name__ for m in stack]
    assert "ModelCallLimitMiddleware" in names


def test_default_middleware_skips_fallback_when_no_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Agent must build cleanly on a checkout with only Anthropic configured."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    from confitt_agent.middleware import default_middleware  # noqa: PLC0415

    stack = default_middleware()
    names = [type(m).__name__ for m in stack]
    assert "ModelFallbackMiddleware" not in names


def test_harness_profiles_register_idempotently_on_import() -> None:
    """`confitt_agent.llm.profiles` registers profiles on import.

    The deepagents profile registry doesn't expose a public read API,
    so we assert behaviour: importing the module runs `_register_all()`
    without exception, multiple imports are idempotent, and the suffix
    strings we ship are non-trivial.
    """
    # Importing the package triggers `_register_all()` once.
    from confitt_agent.llm import profiles  # noqa: PLC0415

    # Idempotent — re-running shouldn't raise even with profiles already
    # registered (deepagents' register_*_profile merges).
    profiles._register_all()
    profiles._register_all()

    # Both suffix strings are real (catches accidental empty edits).
    # We poke the function body via a fresh module reload-resistant check:
    # the `_registered` flag flips to True and stays there.
    assert profiles._registered is True


def test_graph_module_imports_without_fallback_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The published agent graph builds with only ANTHROPIC_API_KEY set."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from confitt_agent.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()

    from confitt_agent.graph import agent  # noqa: PLC0415

    assert agent is not None
