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
            Used to derive `summarization_threshold` and to sanity-check
            that `num_ctx` (when set) stays within capacity.
        summarization_fraction: Fire summarization when message-history
            tokens reach `context_window * summarization_fraction`. 0.5
            is the default — fires at half the model's headline context,
            leaving the other half for the system prompt, tools, and
            the model's response. Lower this for cost-sensitive models
            where you want compaction earlier; raise it for models with
            very deep context that rarely need it.
        num_ctx: Ollama-only. KV cache size to allocate per request.
            `None` for non-Ollama providers. Bigger `num_ctx` = more
            VRAM and slower prompt eval; pick the smallest value that
            fits expected chat depth.
        num_predict: Ollama-only. Maximum output tokens per turn.
        extras: Arbitrary kwargs forwarded to `init_chat_model()`. Use
            for provider-specific levers (e.g. `reasoning=False` to
            disable qwen3's thinking mode).
    """

    context_window: int
    summarization_fraction: float = 0.5
    num_ctx: int | None = None
    num_predict: int | None = None
    extras: Mapping[str, Any] = field(default_factory=dict)

    @property
    def effective_context(self) -> int:
        """The context size actually available per request.

        For Ollama models with `num_ctx` explicitly set, this is the
        configured allocation (smaller than the model card's max, sized
        to fit our GPU). For everything else, this is the model card's
        `context_window` — the host server allocates on its own.
        """
        return self.num_ctx if self.num_ctx is not None else self.context_window

    @property
    def summarization_threshold(self) -> int:
        """Token count at which summarization fires.

        Derived from `effective_context * summarization_fraction`. Using
        the EFFECTIVE context (not the model card max) means an Ollama
        model with `context_window=262 144` but `num_ctx=16 384` triggers
        at 8 192, not at 131 072 — which would be unreachable.
        """
        return int(self.effective_context * self.summarization_fraction)


# Fallback for unknown models — conservative enough that nothing breaks
# silently. Chosen to roughly match an 8K-context "small" model so
# summarization fires early rather than letting truncation happen.
_FALLBACK_CONFIG = ModelConfig(
    context_window=8192,
)


MODEL_CONFIGS: dict[str, ModelConfig] = {
    # ── Anthropic ────────────────────────────────────────────────
    # Source: platform.claude.com/docs/en/docs/about-claude/models/overview
    # (verified 2026-05-26). Claude 4.x dropped the old 200K cap on
    # flagship models — Opus 4.7 and Sonnet 4.6 are 1M natively, no
    # beta header needed. Haiku stays at 200K.
    "anthropic:claude-opus-4-7": ModelConfig(
        context_window=1_000_000,
    ),
    "anthropic:claude-sonnet-4-6": ModelConfig(
        context_window=1_000_000,
    ),
    "anthropic:claude-haiku-4-5": ModelConfig(
        context_window=200_000,
    ),
    # ── OpenAI ───────────────────────────────────────────────────
    # Source: developers.openai.com/api/docs/models/gpt-5.4{,-mini}.
    # GPT-5.4 jumped to 1M total context (272K standard tier, surcharge
    # above); mini stays at 400K. Both ship 128K max output.
    "openai:gpt-5.4": ModelConfig(
        context_window=1_000_000,
    ),
    "openai:gpt-5.4-mini": ModelConfig(
        context_window=400_000,
    ),
    # ── Google ───────────────────────────────────────────────────
    # Source: docs.cloud.google.com/vertex-ai/.../gemini/2-5-pro.
    # Gemini 2.5 Pro: 1,048,576 input / 65,536 output.
    "google_genai:gemini-2.5-pro": ModelConfig(
        context_window=1_048_576,
    ),
    # ── Ollama Cloud (hosted via the local Ollama server using
    #    `<model>:cloud` model id; transparent proxy to ollama.com) ──
    # 1.6T-parameter MoE (49B activated), FP8 quantized, native 1M
    # context, hosted in the US. capability list includes 'tools' and
    # 'thinking' (opt-in, not default). Probed tool-call latency: ~1.6 s
    # per call, ~2.5 s on a 25K-token prompt. Replaces qwen3:32b as the
    # orchestrator's primary because:
    #   - 26x more context (1M vs 30k effective on a 3090)
    #   - dramatically cleaner tool-call discipline (no empty-content
    #     failures, no placeholder UUID hallucinations)
    #   - 100x+ faster wall-clock per call
    # No `num_ctx` — cloud manages allocation. No `reasoning=False` —
    # thinking is opt-in on this model.
    "ollama:deepseek-v4-pro:cloud": ModelConfig(
        context_window=1_048_576,
        # 50% default → fires at 524 288 tokens of message history. With
        # the system prompt + tools (~6K) added, per-call input peaks at
        # ~530K before compaction kicks in. Adjust `summarization_fraction`
        # if cost optimization matters more than retained context.
    ),
    # ── Ollama (local — kept for reference + offline fallback) ────
    # Source: `/api/show` on the Ollama server. The context_window
    # field is the model card maximum; `num_ctx` is what we actually
    # request — half-capacity by default to keep prompt eval fast on
    # a single 24 GB GPU. Raise if you see truncation, lower if you
    # see KV-cache OOM.
    "ollama:qwen3:32b": ModelConfig(
        context_window=40_960,
        # 50% default → fires at ~20K tokens. With the system prompt +
        # tools (~6K), per-call input peaks at ~26K under our 30,720
        # `num_ctx` ceiling. 30K is the EMPIRICAL VRAM CEILING on a
        # single 3090 — 32K OOMs the runner. The durable fix for context
        # pressure is trimming what fills the prompt (state hygiene,
        # tool result pagination), not raising num_ctx.
        num_ctx=30_720,
        num_predict=2048,
        # Disable qwen3's internal `<think>` chain. With reasoning=True
        # (the default), qwen3 emits hundreds of thinking tokens before
        # any visible output — and frequently hits its `done` reason
        # mid-thought without ever producing content or a tool_call.
        # Observed: 441 eval_tokens, empty content, no tool_calls on a
        # request that should have dispatched theme-discovery-agent.
        # `reasoning=False` on ChatOllama maps to Ollama's `think=false`
        # in /api/chat options.
        extras={"reasoning": False},
    ),
    "ollama:gemma4:31b": ModelConfig(
        context_window=262_144,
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
