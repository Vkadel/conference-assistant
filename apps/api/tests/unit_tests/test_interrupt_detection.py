"""Unit tests for the interrupt-detection helpers in `routes.projects`."""

from confitt_api.routes.projects import _detect_interrupt, _interrupt_kind


def test_detect_interrupt_returns_none_when_absent() -> None:
    assert _detect_interrupt({"event": "messages", "data": {"role": "assistant"}}) is None


def test_detect_interrupt_finds_top_level_marker() -> None:
    envelope = _detect_interrupt(
        {"event": "values", "data": {"__interrupt__": [{"id": "abc", "value": {}}]}}
    )
    assert envelope is not None
    assert envelope["interrupts"][0]["id"] == "abc"


def test_detect_interrupt_finds_nested_marker_under_updates() -> None:
    """`stream_mode=updates` nests the marker one level deep, under per-node keys."""
    envelope = _detect_interrupt(
        {
            "event": "updates",
            "data": {"agent_node": {"__interrupt__": [{"id": "xyz", "value": {"tool_call": {}}}]}},
        }
    )
    assert envelope is not None
    assert envelope["interrupts"][0]["id"] == "xyz"


def test_interrupt_kind_extracts_tool_name_when_present() -> None:
    envelope = {
        "interrupts": [{"id": "1", "value": {"tool_call": {"name": "propose_themes", "args": {}}}}]
    }
    assert _interrupt_kind(envelope) == "propose_themes"


def test_interrupt_kind_defaults_to_propose_themes_when_unknown() -> None:
    """PR3's only interrupt kind is the safe default."""
    assert _interrupt_kind({"interrupts": []}) == "propose_themes"
    assert _interrupt_kind({"interrupts": [{"id": "1", "value": {}}]}) == "propose_themes"
