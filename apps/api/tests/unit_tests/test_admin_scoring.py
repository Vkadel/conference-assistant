"""Unit tests for the admin scoring helpers (PR9).

Live route + judge tests live in the integration suite; here we cover the
pure helpers + extraction logic that don't need Anthropic or Postgres.
"""

from confitt_api.routes.admin import (
    _EXPERT_SOURCE,
    _JUDGE_SOURCE,
    _extract_themes_from_interrupt,
    _summarize_event,
)


def test_extract_themes_from_canonical_interrupt_payload() -> None:
    """Matches the shape `_detect_interrupt` builds in routes/projects.py."""
    payload = {
        "interrupts": [
            {
                "id": "i1",
                "value": {
                    "tool_call": {
                        "name": "propose_themes",
                        "args": {
                            "themes": [
                                {
                                    "claim": "Synthetic data is the bottleneck.",
                                    "evidence_refs": ["dev-user/p/photos/a.jpg"],
                                    "confidence": 0.8,
                                },
                                {
                                    "claim": "Public benchmarks are leaking.",
                                    "evidence_refs": [],
                                    "confidence": 0.5,
                                },
                            ]
                        },
                    }
                },
            }
        ]
    }
    themes = _extract_themes_from_interrupt(payload)
    assert len(themes) == 2
    assert themes[0].index == 0
    assert themes[0].claim.startswith("Synthetic data")
    assert themes[0].confidence == 0.8
    assert themes[1].evidence_refs == []


def test_extract_themes_returns_empty_on_malformed_payload() -> None:
    """Pre-interrupt or malformed shapes return [] (route handles separately)."""
    assert _extract_themes_from_interrupt({}) == []
    assert _extract_themes_from_interrupt({"interrupts": []}) == []
    assert _extract_themes_from_interrupt({"interrupts": [{}]}) == []
    assert _extract_themes_from_interrupt({"interrupts": ["nope"]}) == []
    assert (
        _extract_themes_from_interrupt(
            {"interrupts": [{"value": {"tool_call": {"name": "x", "args": {}}}}]}
        )
        == []
    )


def test_extract_themes_skips_non_dict_theme_entries() -> None:
    payload = {
        "interrupts": [
            {
                "value": {
                    "tool_call": {
                        "name": "propose_themes",
                        "args": {"themes": ["not-a-dict", {"claim": "ok"}]},
                    }
                }
            }
        ]
    }
    themes = _extract_themes_from_interrupt(payload)
    assert len(themes) == 1
    assert themes[0].claim == "ok"
    # Note: index reflects POSITION in the input list, including bad entries
    # — caller may want to renumber, but the route uses original positions.


def test_source_constants_match_expected_labels() -> None:
    """Locked: documented label sources go into quality_labels.source."""
    assert _EXPERT_SOURCE == "expert:vir"
    assert _JUDGE_SOURCE == "llm_judge:v0"


def test_summarize_event_handles_orchestrator_updates() -> None:
    line = _summarize_event({"event": "updates", "data": {"orchestrator": "dispatching ocr-agent"}})
    assert "updates" in line
    assert "orchestrator" in line


def test_summarize_event_handles_interrupt_marker() -> None:
    line = _summarize_event({"event": "updates", "data": {"__interrupt__": [{"id": "x"}]}})
    assert "__interrupt__" in line


def test_summarize_event_truncates_long_payloads() -> None:
    huge = "x" * 10000
    line = _summarize_event({"event": "messages", "data": {"messages": huge}})
    # Should be short — the full payload is shown when the user expands the details.
    assert len(line) < 200


def test_summarize_event_handles_non_dict_data() -> None:
    """When `data` isn't a dict, still produce a usable label."""
    line = _summarize_event({"event": "messages", "data": "string content"})
    assert "messages" in line
