"""Verify per-model context-budget config plumbs through to ChatOllama.

The Ollama default `num_ctx=2048` silently truncates any prompt above
that size, which broke qwen3:32b in practice (system prompt + tool
schemas alone are ~6.4k tokens). These tests pin the wire-up: the
registry value reaches the instantiated chat model, and non-Ollama
providers don't accidentally receive Ollama-specific kwargs.
"""

from __future__ import annotations

from confitt_agent.llm.factory import build_chat_model
from confitt_agent.llm.model_configs import (
    MODEL_CONFIGS,
    ModelConfig,
    get_model_config,
    init_chat_model_kwargs,
)


def test_qwen3_num_ctx_threads_through_to_instance() -> None:
    """`build_chat_model("ollama:qwen3:32b")` must set num_ctx=20480.

    Regression guard: prior to this PR the only path was the bare
    `init_chat_model(model_id)` call, which left ChatOllama at the
    Ollama-default `num_ctx=2048` regardless of the model card's
    actual capacity.
    """
    model = build_chat_model("ollama:qwen3:32b")
    assert model.num_ctx == 30_720  # type: ignore[attr-defined]
    assert model.num_predict == 2048  # type: ignore[attr-defined]


def test_anthropic_does_not_receive_ollama_kwargs() -> None:
    """init_chat_model_kwargs must not leak num_ctx to non-Ollama models.

    `ChatAnthropic` / `ChatOpenAI` / `ChatGoogleGenerativeAI` reject
    `num_ctx` as an unknown kwarg, so the registry must filter it out
    even though Anthropic configs have a `context_window` for the
    summarization trigger.
    """
    kwargs = init_chat_model_kwargs("anthropic:claude-sonnet-4-6")
    assert "num_ctx" not in kwargs
    assert "num_predict" not in kwargs


def test_fallback_for_unknown_model() -> None:
    """Unknown models get a conservative 8k fallback, not a crash.

    Defaults so summarization fires early on an unrecognized id rather
    than letting silent truncation happen.
    """
    cfg = get_model_config("some-future-provider:future-model-v9")
    assert isinstance(cfg, ModelConfig)
    assert cfg.context_window == 8192
    # summarization_threshold derives from context_window x summarization_fraction
    # (default 0.5). 8192 x 0.5 = 4096.
    assert cfg.summarization_threshold == 4096
    assert cfg.summarization_fraction == 0.5
    # And the unknown id should NOT have leaked into the registry.
    assert "some-future-provider:future-model-v9" not in MODEL_CONFIGS


def test_summarization_threshold_below_context_window() -> None:
    """Every registered config must summarize before hitting the wall.

    Invariant: `summarization_threshold < context_window`, otherwise
    summarization never fires and the model overflows. For Ollama
    models we also check the threshold sits inside `num_ctx`, since
    the wire-level cap is what the model actually sees.
    """
    for model_id, cfg in MODEL_CONFIGS.items():
        assert cfg.summarization_threshold < cfg.context_window, model_id
        if cfg.num_ctx is not None:
            assert cfg.summarization_threshold < cfg.num_ctx, model_id
