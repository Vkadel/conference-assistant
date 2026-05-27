"""Harness profile for `qwen3:32b` served via Ollama.

Qwen 3 base (not the coder variant) — passes the tool-call probe
cleanly with structured `tool_calls`, no JSON-in-content drift, no
XML-tag leakage. Speed varies: this model has optional reasoning
("thinking") capability. With thinking off, expect ~50-60 tok/s on a
3090 (vs 8 tok/s for gemma4's always-on thinking).

Behavioral note: qwen3:32b without coder fine-tuning tends to be more
conversational than its coder sibling and more decisive than gemma —
hits the structured channel first try, less likely to default to
"let me explain in prose what I would do" mode. Good fit for this
agent's chat-driven editing workflow.

The profile carries the same planning + grounded-answer + tool-result
reflection guardrails as the gemma profile. Anti-format clauses
(forbidding JSON-in-content / XML tags) are skipped because qwen3
isn't drifting into those shapes — explicit negatives in prompts
sometimes prime weaker models to mimic them, so we leave them out
unless a failure mode is observed.
"""

from typing import Any

from deepagents.middleware.summarization import _DeepAgentsSummarizationMiddleware
from deepagents.profiles.harness.harness_profiles import (
    HarnessProfile,
    register_harness_profile,
)

_KEY = "qwen3:32b"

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


def _extra_middleware() -> list[Any]:
    """Lazy factory — invoked at agent-build time, after settings load."""
    from ...middleware import make_proactive_summarization  # noqa: PLC0415

    return [make_proactive_summarization(f"ollama:{_KEY}")]


def register() -> None:
    """Register the qwen3:32b harness profile with deepagents."""
    register_harness_profile(
        _KEY,
        HarnessProfile(
            system_prompt_suffix=_SUFFIX,
            # Drop deepagents' built-in summarization (fires before_model,
            # ignores per-model budgets) and replace with our proactive
            # before_agent variant sized from `model_configs.py`. Must
            # exclude by class — the string "SummarizationMiddleware"
            # name is ambiguous with langchain's public class.
            excluded_middleware=frozenset({_DeepAgentsSummarizationMiddleware}),
            extra_middleware=_extra_middleware,
        ),
    )
