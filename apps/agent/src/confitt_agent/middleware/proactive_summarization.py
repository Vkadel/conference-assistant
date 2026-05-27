"""Proactive summarization that fires at the start of an agent invocation.

LangChain's `SummarizationMiddleware` and deepagents' wrapper both hook
`before_model`, which means compaction can trigger in the middle of a
tool-call loop — between the orchestrator's tool call and the next
reasoning step. That's bad for two reasons:

1. The agent's working set (which slide it just fetched, which artifact
   it's about to fetch next) can land inside the summary instead of the
   verbatim recent-messages window. The agent then loses track of what
   it was doing.
2. Mid-turn summarization adds invisible latency right when the user is
   waiting for a reply. The UI can't surface a "compacting" indicator
   because the user already sees the agent as "thinking."

This middleware hooks `before_agent` instead — once per user turn, BEFORE
any model call. If history is above threshold, summarize older messages,
keep the most recent N verbatim, and emit `custom` stream events so the
UI can show a "Compacting…" badge for the (usually 2-5 second) duration.

Cost rationale (deepseek-v4-pro at $0.435/M input):
- Without summarization, message history grows linearly. A 30-turn chat
  can reach 200K+ input tokens per call → ~$0.087/call x 30 ≈ exponential
  bleed.
- With this middleware at threshold=30K, per-call input stays bounded
  at ~36K (system prompt + tools + 30K history) → ~$0.016/call flat,
  plus one summary call (~$0.015) every time the threshold is crossed.
- Net: ~10x cheaper over a long chat.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware, AgentState
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
)
from langchain_core.messages.utils import count_tokens_approximately
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.runtime import Runtime

_log = logging.getLogger(__name__)

# Default: keep the last 20 messages verbatim. Enough to preserve a
# current tool-call sequence (typical: 1 user msg + 3-5 tool calls +
# 3-5 tool results + 1 AI reply = ~10 messages) plus the prior turn for
# resume context. Smaller → cheaper but loses the agent's working
# context; larger → less aggressive compaction. 20 is a reasonable
# middle ground for chat-driven editing.
_DEFAULT_KEEP_RECENT = 20

# Prompt the summarizer reads. Deliberately mechanical — we want a
# structured summary the orchestrator can pick up from, not a
# conversational recap.
_SUMMARY_PROMPT = """You are compacting an agent conversation to keep \
token usage bounded. Read the conversation below and produce a single \
Markdown summary that preserves what the orchestrator needs to continue \
the user's task:

- The user's overall goal and any decisions or constraints they've stated
- Tool calls that landed real changes (slide ids, artifact ids, file
  paths, URLs) — keep the ids verbatim, the agent will reference them
- Search hits, photo analyses, or external notes that informed decisions
- Any open questions, pending tasks, or known issues

Skip: small talk, model thinking, redundant tool results that were \
superseded by later edits.

Output ONE Markdown block, ~300-600 words. No preamble, no commentary."""


class ProactiveSummarizationMiddleware(AgentMiddleware):
    """Compact message history at the start of each agent invocation."""

    # Distinct from langchain's `SummarizationMiddleware` so the
    # langchain factory dedup-by-name check doesn't collide with the
    # built-in (which our harness profiles exclude separately).
    name: str = "ProactiveSummarizationMiddleware"

    def __init__(
        self,
        model_id: str,
        *,
        threshold: int,
        keep_recent: int = _DEFAULT_KEEP_RECENT,
    ) -> None:
        """Initialize summarizer.

        Args:
            model_id: Init-chat-model-shaped id for the summarizer.
                E.g. `"ollama:deepseek-v4-pro:cloud"`.
            threshold: Fire when message-history tokens reach this count.
                The full prompt (system + tools + history) will be roughly
                `~6_000 + threshold` after compaction.
            keep_recent: Most-recent messages preserved verbatim.
        """
        super().__init__()
        self._model_id = model_id
        self._threshold = threshold
        self._keep_recent = keep_recent

    async def abefore_agent(
        self,
        state: AgentState,
        runtime: Runtime[Any] | None = None,
    ) -> dict[str, Any] | None:
        """If history exceeds the threshold, replace older messages with a summary."""
        messages = list(state.get("messages") or [])
        if len(messages) <= self._keep_recent:
            return None

        token_count = count_tokens_approximately(messages)
        if token_count < self._threshold:
            return None

        # Emit a 'compacting' event so the UI shows a status indicator.
        write = _stream_writer()
        write(
            {
                "kind": "compacting",
                "tokens_before": int(token_count),
                "messages_before": len(messages),
                "threshold": self._threshold,
            }
        )

        older = messages[: -self._keep_recent]
        recent = messages[-self._keep_recent :]

        try:
            summary_text = await self._summarize(older)
        except Exception as exc:
            _log.exception("ProactiveSummarizationMiddleware: summarize failed")
            write(
                {
                    "kind": "compacting_failed",
                    "error": str(exc),
                    "fallback": "skipped — keeping full history this turn",
                }
            )
            return None

        header = f"[Earlier conversation summary — compacted {len(older)} prior messages]"
        summary_msg = SystemMessage(
            content=f"{header}\n\n{summary_text}",
            id=f"proactive-summary-{uuid.uuid4()}",
        )

        # Replace ALL messages with [summary, *recent]. Without
        # REMOVE_ALL_MESSAGES the langgraph add_messages reducer would
        # append rather than replace.
        new_messages: list[BaseMessage] = [
            RemoveMessage(id=REMOVE_ALL_MESSAGES),
            summary_msg,
            *recent,
        ]

        write(
            {
                "kind": "compacted",
                "tokens_after": int(count_tokens_approximately([summary_msg, *recent])),
                "messages_after": len(recent) + 1,
                "summary_chars": len(summary_text),
            }
        )

        return {"messages": new_messages}

    async def _summarize(self, older: list[BaseMessage]) -> str:
        """Render `older` and ask the configured model for a summary."""
        from ..llm.factory import build_chat_model  # noqa: PLC0415

        summarizer = build_chat_model(self._model_id)

        # Render the conversation as plain text — the summarizer doesn't
        # need to see the original Message types, just the content +
        # role. This also avoids tool_call / tool_result schema bloat.
        rendered = "\n\n".join(_render_message(m) for m in older)
        prompt: list[BaseMessage] = [
            SystemMessage(content=_SUMMARY_PROMPT),
            HumanMessage(content=f"<conversation>\n{rendered}\n</conversation>"),
        ]
        response = await summarizer.ainvoke(prompt)
        text = response.content if isinstance(response.content, str) else str(response.content)
        return text.strip()


_MAX_PER_MESSAGE_CHARS = 1500


def _render_message(message: BaseMessage) -> str:
    """Compact text rendering of one message for the summary prompt."""
    role = message.__class__.__name__.replace("Message", "").lower()
    content = message.content if isinstance(message.content, str) else str(message.content)
    # Cap individual messages so a single huge tool result doesn't dominate.
    if len(content) > _MAX_PER_MESSAGE_CHARS:
        content = content[:_MAX_PER_MESSAGE_CHARS] + "…"
    return f"[{role}] {content}"


def _stream_writer() -> Any:  # noqa: ANN401 — langgraph writer typing isn't worth importing
    """Best-effort stream writer; no-op when not inside a langgraph run."""
    try:
        from langgraph.config import get_stream_writer  # noqa: PLC0415

        return get_stream_writer()
    except (ImportError, RuntimeError, LookupError):
        return lambda _payload: None
