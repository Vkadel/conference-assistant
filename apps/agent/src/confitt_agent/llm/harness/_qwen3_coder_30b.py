"""Harness profile for `qwen3-coder:30b` served via Ollama.

Observed failure modes in dense multi-tool agentic loops (our agent has
~11 tools bound at once + a 12k-token system prompt):

- Emits `[{"name": "tool", "args": {...}}]` JSON arrays in content
- Emits `<function=tool>...</function>` XML tags in content
- Mixes both formats in the same turn

Root cause: coder fine-tunes are biased toward "print code-shaped
text". They drift away from the structured `tool_calls` channel when
context density gets high. The fix is to (a) explicitly forbid the two
observed text shapes, (b) state the protocol, and (c) describe what
correct output should LITERALLY look like. Coder models obey
format-shaped instructions much more reliably than vague directives.

Key matches the model identifier surfaced by `ChatOllama` for
`init_chat_model("ollama:qwen3-coder:30b")` — deepagents' lookup uses
identifier alone when the identifier contains a colon, so this
registration applies whether the spec was the prefix-and-id form or a
pre-built ChatOllama instance.
"""

from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "qwen3-coder:30b"

_SUFFIX = """\
<tool_call_protocol>
When you need to call a tool, emit it via the structured tool-calling
API only. The runtime parses `message.tool_calls`; it does NOT parse
your message content for tool invocations.

DO emit tool calls via the native structured channel. The
`message.content` field should be empty (or a brief plain-text note
to the user) on turns where you're calling a tool.

DO NOT write a JSON array of tool calls in the message body, e.g.:
    [{"name": "delete_slide", "args": {...}}]  ← WRONG, ignored as text

DO NOT write XML-style function tags in the message body, e.g.:
    <function=delete_slide><parameter=...></function>  ← WRONG, ignored

If you are uncertain whether the host runtime is wired for tool calls,
ask the user for confirmation rather than guessing at a format. Never
invent fake tool-call output in the content field.

Parallel tool calls are encouraged when independent. If two reads have
no dependency, emit both tool_calls in the same turn instead of
serializing them. Sequential calls are appropriate only when a later
call needs a value from an earlier call's result.
</tool_call_protocol>

<grounded_answers>
Do not speculate about the deck, the corpus, or any slide content
without first calling the relevant tool (`list_slides`, `get_slide`,
`search_image_analyses`). If a tool returns empty or doesn't find what
the user described, say so honestly and ask for clarification rather
than fabricating content. Never claim a slide or photo exists without
having seen it through a tool call in the current conversation.
</grounded_answers>

<reflect_on_tool_results>
After receiving each tool result, briefly assess whether it gave you
what you needed before choosing the next action. If a result is empty,
malformed, or doesn't match what you expected, consider whether the
tool arguments were wrong, whether a different tool would help, or
whether to ask the user — don't keep retrying the same call.
</reflect_on_tool_results>"""


def register() -> None:
    """Register the qwen3-coder:30b harness profile with deepagents."""
    register_harness_profile(_KEY, HarnessProfile(system_prompt_suffix=_SUFFIX))
