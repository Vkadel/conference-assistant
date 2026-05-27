"""Harness profile for `gemma4:31b` served via Ollama.

Gemma 4 passes the structured tool-call probe cleanly — `content`
empty, `tool_calls` populated, integer arguments correctly typed. The
profile here is therefore lighter than the qwen3-coder one: no need
to explicitly forbid JSON-in-content or XML tag emission because the
model isn't drifting into those shapes in the first place. Adding
those negatives can actually backfire — concrete negative examples in
prompts sometimes prime weaker models to mimic them.

The discipline that DOES help Gemma:

- Confirm the protocol once (state, don't list anti-patterns)
- Encourage parallel tool calls when independent (Gemma 4 tends to
  serialize by default — pointing this out reclaims significant wall
  time on multi-tool turns)
- Grounded-answer guard against the agent fabricating slides or
  search hits it hasn't actually fetched
- Reflect on tool results before next action

Speed note for operators: Gemma 4 generates a `thinking` chain before
output, so per-call latency is higher than instruct-only models
(~8 tok/s observed vs ~60 tok/s for qwen3-coder on the same 3090).
Acceptable for chat-driven editing; painful for heavy multi-step
skeleton-proposal flows. Consider a smaller fallback for sub-agent
roles if iteration speed matters.
"""

from typing import Any

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "gemma4:31b"


def _extra_middleware() -> list[Any]:
    """Lazy factory — invoked at agent-build time, after settings load."""
    from ...middleware import make_proactive_summarization  # noqa: PLC0415

    return [make_proactive_summarization(f"ollama:{_KEY}")]


_SUFFIX = """\
<tool_call_protocol>
Emit tool calls via the structured tool-calling API only. The runtime
parses `message.tool_calls`; your message content should be empty (or
a brief plain-text note to the user) on turns where you call a tool.

Parallel tool calls when independent: if two reads have no dependency
on each other, emit both tool_calls in the same turn rather than
serializing. Sequential is only needed when a later call requires a
value from an earlier result.
</tool_call_protocol>

<plan_before_multi_step_work>
For any user request that needs 2 or more tool calls to complete,
call `write_todos` FIRST with the planned sequence before doing the
work. This surfaces the plan in the chat UI as a live checklist, so
the user can interject if something looks wrong BEFORE tool calls
mutate state (delete_slide, update_slide, reorder_slides are
irreversible).

Mark each todo `in_progress` when you start it and `completed` when
its tool call returns successfully — call `write_todos` again with
the updated status. The UI re-renders the checklist on each update.

Skip the planning step for single-tool requests where the plan is
trivially one line — e.g. "what slides do I have?" should just call
`list_slides`, not write a one-item plan. The planning artifact is
for visibility into MULTI-STEP work, not ceremony around every turn.
</plan_before_multi_step_work>

<grounded_answers>
Do not speculate about the deck, the photo corpus, or any slide
content without calling the relevant tool first (`list_slides`,
`get_slide`, `search_image_analyses`). If a tool returns empty or
doesn't surface what the user described, say so honestly and ask for
clarification — never fabricate a slide title or photo description.
</grounded_answers>

<reflect_on_tool_results>
After each tool result, briefly assess whether it gave you what you
needed before choosing the next action. If a result is empty,
malformed, or unexpected, consider whether the arguments were wrong,
whether a different tool would help, or whether to ask the user —
don't retry the same call hoping for a different answer.
</reflect_on_tool_results>"""


def register() -> None:
    """Register the gemma4:31b harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            system_prompt_suffix=_SUFFIX,
            # Drop deepagents' before_model summarization; replace with
            # our before_agent variant via extra_middleware.
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
            extra_middleware=_extra_middleware,
        ),
    )
