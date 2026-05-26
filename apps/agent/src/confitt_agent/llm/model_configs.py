"""Per-model context budget + provider-specific overrides.

The agent's stack mixes three classes of models (Anthropic / OpenAI /
Google with effectively unbounded server-side context, plus Ollama
running locally where we *must* tell the server how much KV cache to
allocate). One central registry keeps these three classes coherent so
two consumers can ask the same question and get the right answer:

1. `factory.build_chat_model()` threads Ollama-only `num_ctx` and
   `num_predict` through `init_chat_model()`. Ollama defaults to
   `num_ctx=2048` regardless of what the model card supports — without
   this override, a 12k-token system prompt gets silently truncated to
   the last 2k tokens and the model sees only a fragment of its
   instructions. For Anthropic/OpenAI/Google this is a no-op; the wire
   protocol there sends what we send and the server allocates what's
   needed.
2. `middleware.default_middleware()` reads `summarization_threshold` to
   construct a `SummarizationMiddleware` whose trigger is sized to the
   active orchestrator model, so qwen3 (40k ctx) summarizes at ~14k
   while Sonnet (1M ctx) lets the chat grow much longer before
   compressing.

Numbers verified against vendor docs on 2026-05-26 — see PR description
for the source links. Ollama context lengths come from the model card
returned by `/api/show`. When a new model ships, add an entry here
*before* setting it as `CONFITT_DEFAULT_MODEL_ID` so the registry
covers it on first run.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ModelConfig:
    """Context budget + provider passthrough kwargs for one model.

    Attributes:
        context_window: Maximum input tokens the model supports.
            Reference value — not directly enforced. Used to derive
            `summarization_threshold` defaults and to sanity-check that
            `num_ctx` (when set) stays within capacity.
        summarization_threshold: When the chat history reaches this
            many tokens, `SummarizationMiddleware` compresses older
            messages. Sized at ~70% of effective context so there's
            headroom for the model's response.
        num_ctx: Ollama-only. KV cache size to allocate per request.
            `None` for non-Ollama providers (their server allocates
            on its own). Bigger `num_ctx` = more VRAM and slower
            prompt eval; pick the smallest value that fits expected
            chat depth before summarization kicks in.
        num_predict: Ollama-only. Maximum output tokens per turn.
            `None` defers to the model's own default.
        extras: Arbitrary kwargs forwarded to `init_chat_model()`.
            Use for provider-specific levers (e.g. `reasoning=False`
            to disable qwen3's thinking mode via the Ollama `think`
            parameter). Empty by default — most models don't need any.
    """

    context_window: int
    summarization_threshold: int
    num_ctx: int | None = None
    num_predict: int | None = None
    extras: Mapping[str, Any] = field(default_factory=dict)


# Fallback for unknown models — conservative enough that nothing breaks
# silently. Chosen to roughly match an 8K-context "small" model so
# summarization fires early rather than letting truncation happen.
_FALLBACK_CONFIG = ModelConfig(
    context_window=8192,
    summarization_threshold=5500,
)


MODEL_CONFIGS: dict[str, ModelConfig] = {
    # ── Anthropic ────────────────────────────────────────────────
    # Source: platform.claude.com/docs/en/docs/about-claude/models/overview
    # (verified 2026-05-26). Claude 4.x dropped the old 200K cap on
    # flagship models — Opus 4.7 and Sonnet 4.6 are 1M natively, no
    # beta header needed. Haiku stays at 200K.
    "anthropic:claude-opus-4-7": ModelConfig(
        context_window=1_000_000,
        summarization_threshold=700_000,
    ),
    "anthropic:claude-sonnet-4-6": ModelConfig(
        context_window=1_000_000,
        summarization_threshold=700_000,
    ),
    "anthropic:claude-haiku-4-5": ModelConfig(
        context_window=200_000,
        summarization_threshold=140_000,
    ),
    # ── OpenAI ───────────────────────────────────────────────────
    # Source: developers.openai.com/api/docs/models/gpt-5.4{,-mini}.
    # GPT-5.4 jumped to 1M total context (272K standard tier, surcharge
    # above); mini stays at 400K. Both ship 128K max output.
    "openai:gpt-5.4": ModelConfig(
        context_window=1_000_000,
        summarization_threshold=700_000,
    ),
    "openai:gpt-5.4-mini": ModelConfig(
        context_window=400_000,
        summarization_threshold=280_000,
    ),
    # ── Google ───────────────────────────────────────────────────
    # Source: docs.cloud.google.com/vertex-ai/.../gemini/2-5-pro.
    # Gemini 2.5 Pro: 1,048,576 input / 65,536 output.
    "google_genai:gemini-2.5-pro": ModelConfig(
        context_window=1_048_576,
        summarization_threshold=700_000,
    ),
    # ── Ollama (local) ───────────────────────────────────────────
    # Source: `/api/show` on the Ollama server. The context_window
    # field is the model card maximum; `num_ctx` is what we actually
    # request — half-capacity by default to keep prompt eval fast on
    # a single 24 GB GPU. Raise if you see truncation, lower if you
    # see KV-cache OOM.
    "ollama:qwen3:32b": ModelConfig(
        context_window=40_960,
        # Trigger at ~60% of num_ctx — deliberately aggressive because
        # a single tool result (e.g. 222 image analyses, 60k+ tokens)
        # can overrun the cap in one shot. Earlier summarization is
        # cheaper than another hallucination from truncation.
        summarization_threshold=18_000,
        # 30k is the EMPIRICAL VRAM CEILING on a single 3090 for this
        # model — probed 2026-05-26, 32k OOMs the runner. Cannot raise
        # further on this hardware; the durable fix is trimming what
        # fills the prompt (state hygiene, tool result pagination),
        # not raising the cap. See the "context overflow on multi-turn
        # chat" follow-up.
        num_ctx=30_720,
        num_predict=2048,
    ),
    "ollama:gemma4:31b": ModelConfig(
        context_window=262_144,
        summarization_threshold=11_500,
        num_ctx=16_384,
        num_predict=2048,
    ),
}


def get_model_config(model_id: str) -> ModelConfig:
    """Return the registered config for `model_id` or a conservative fallback.

    The fallback exists so an unrecognized model id (typo, model not yet
    in the registry, etc.) doesn't crash startup — instead the agent
    summarizes early and stays under most context limits. A WARNING is
    not emitted from here on purpose: callers that want strict behavior
    can check `model_id in MODEL_CONFIGS` themselves.

    Args:
        model_id: Init-chat-model-shaped id, e.g. `"anthropic:claude-
            sonnet-4-6"` or `"ollama:qwen3:32b"`.

    Returns:
        The registered `ModelConfig`, or `_FALLBACK_CONFIG` for unknown
        ids.
    """
    return MODEL_CONFIGS.get(model_id, _FALLBACK_CONFIG)


def init_chat_model_kwargs(model_id: str) -> dict[str, Any]:
    """Provider-appropriate kwargs to pass to `init_chat_model(model_id, **kw)`.

    For Ollama models, returns `num_ctx`, `num_predict`, and any
    `extras` from the registry. For non-Ollama providers, returns only
    the `extras` dict — Ollama-specific keys are not forwarded since
    `ChatAnthropic` / `ChatOpenAI` / `ChatGoogleGenerativeAI` would
    reject them as unknown kwargs.

    Args:
        model_id: Init-chat-model-shaped id.

    Returns:
        A dict ready to splat into `init_chat_model(...)`. Empty when
        the model is non-Ollama and has no `extras`.
    """
    cfg = get_model_config(model_id)
    kwargs: dict[str, Any] = dict(cfg.extras)
    if model_id.startswith("ollama:"):
        if cfg.num_ctx is not None:
            kwargs["num_ctx"] = cfg.num_ctx
        if cfg.num_predict is not None:
            kwargs["num_predict"] = cfg.num_predict
    return kwargs
