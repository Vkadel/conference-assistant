"""Harness-profile registrations.

deepagents v0.6 lets us declare per-provider behavior tweaks via
`HarnessProfile`. Built-ins ship for `anthropic` and `openai`; we add
`google_genai` here so Gemini behaves sensibly when the fallback chain
swaps to it mid-conversation.

Registration is idempotent — calling `register_harness_profile` again
under the same key merges the new profile on top. The module-level
`_register_all()` runs once when `confitt_agent.llm` is imported.
"""

from threading import Lock

_registered = False
_lock = Lock()


def _register_all() -> None:
    """Register Confitt's harness-profile tweaks. Idempotent."""
    global _registered  # noqa: PLW0603
    with _lock:
        if _registered:
            return
        from deepagents import HarnessProfile, register_harness_profile  # noqa: PLC0415

        # Gemini behaves better when prompted to commit to strict-JSON for
        # tool calls (it occasionally wraps JSON in prose otherwise).
        register_harness_profile(
            "google_genai",
            HarnessProfile(
                system_prompt_suffix=(
                    "When the user's instructions ask for JSON output or a tool "
                    "call, respond with ONLY the JSON object / tool call. Do not "
                    "wrap it in prose, code fences, or commentary."
                ),
            ),
        )

        # OpenAI: encourage parallel tool calls. GPT-5 will batch independent
        # calls if asked; the model spec is already designed for this but
        # nudging the prompt avoids serial fallbacks. (No-op when not the
        # active provider.)
        register_harness_profile(
            "openai",
            HarnessProfile(
                system_prompt_suffix=(
                    "When multiple tool calls are independent of each other, "
                    "issue them in parallel in a single response."
                ),
            ),
        )

        _registered = True


# Run on import so any caller of `from confitt_agent.llm import …` gets the
# profiles registered before `create_deep_agent` resolves a model.
_register_all()
