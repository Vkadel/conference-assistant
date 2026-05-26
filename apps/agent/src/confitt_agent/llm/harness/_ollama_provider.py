"""Provider-wide fallback harness profile for any Ollama-served model.

Catches Ollama models that don't have their own per-model profile
file. Lighter touch than per-model profiles because we don't know
which model — generic "use the structured tool-call channel" reminder
only. Per-model profiles in sibling files take precedence (deepagents
prefers the specific `<provider>:<identifier>` key over the bare
`<provider>` fallback).

Why register a provider-wide entry at all: it silences the
"No harness profile matched" warning for any Ollama model, and gives a
baseline of tool-call discipline to models that would otherwise inherit
deepagents' Anthropic-shaped defaults.
"""

from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "ollama"

_SUFFIX = """\
<tool_call_protocol>
Emit tool calls only via the structured tool-calling API. The runtime
parses `message.tool_calls`, not your message content. Do not write
JSON tool-call arrays or XML function tags in your reply text — they
will be treated as prose and discarded.
</tool_call_protocol>"""


def register() -> None:
    """Register the provider-wide Ollama harness profile with deepagents."""
    register_harness_profile(_KEY, HarnessProfile(system_prompt_suffix=_SUFFIX))
