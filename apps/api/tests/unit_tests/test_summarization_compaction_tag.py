"""Re-tagging of SummarizationMiddleware compaction events.

Langchain's `SummarizationMiddleware` produces a synthetic AI message
whose content follows the "## SESSION INTENT / SUMMARY / ARTIFACTS /
NEXT STEPS" template when it compacts history. Without intervention, the
event flows through the SSE proxy and the REST transcript poller as a
regular `messages/complete` event, and the chat UI renders it as a fresh
assistant reply — confusing because (a) it's not a reply, and (b) the
summary frequently lacks the most recent turn's work.

`_normalize_event` re-tags these as `event: "compaction"` at the
boundary between the langgraph SDK and our persistence / streaming
layers. Tests pin the detection logic and the re-tag shape.
"""

from __future__ import annotations

from confitt_api.routes.projects import _is_summarization_message, _normalize_event


def test_real_assistant_message_passes_through_unchanged() -> None:
    """A real AI reply must NOT be re-tagged — that would hide actual replies."""
    payload = {
        "event": "messages/complete",
        "data": [{"type": "ai", "content": "Sure, I'll add the slide now."}],
    }
    normalized = _normalize_event(payload)
    assert normalized["event"] == "messages/complete"
    assert _is_summarization_message(payload) is False


def test_summarization_template_is_retagged() -> None:
    """Compaction output gets `event: "compaction"` and keeps the original kind."""
    payload = {
        "event": "messages/complete",
        "data": [
            {
                "type": "ai",
                "content": (
                    "Here is a summary of the conversation to date:\n\n"
                    "## SESSION INTENT\nUser wants to fix slide 3..."
                ),
            }
        ],
    }
    assert _is_summarization_message(payload) is True
    normalized = _normalize_event(payload)
    assert normalized["event"] == "compaction"
    assert normalized["data"] == {
        "reason": "summarization",
        "original_event": "messages/complete",
    }


def test_session_intent_marker_alone_also_detected() -> None:
    """Some streams emit the body without the preamble; both markers match."""
    payload = {
        "event": "messages/partial",
        "data": [
            {
                "type": "ai",
                "content": "## SESSION INTENT\nUser is building a deck about AI...",
            }
        ],
    }
    assert _is_summarization_message(payload) is True


def test_tool_message_with_session_intent_in_text_is_not_compaction() -> None:
    """Compaction marker only counts on AI-typed messages.

    A tool result that happens to quote the template (e.g. a search hit
    or a content embed) is real work, not internal compaction. The
    `type: "ai"` check guards against that misclassification.
    """
    payload = {
        "event": "messages/complete",
        "data": [
            {
                "type": "tool",
                "content": "User said: ## SESSION INTENT example",
                "name": "search_image_analyses",
            }
        ],
    }
    assert _is_summarization_message(payload) is False


def test_non_message_events_skip_detection() -> None:
    """`updates`, `metadata`, `custom` etc. are never compaction by definition."""
    for event_kind in ("updates", "metadata", "custom", "messages/metadata"):
        payload = {
            "event": event_kind,
            "data": {"node": "SummarizationMiddleware.before_model"},
        }
        assert _is_summarization_message(payload) is False
