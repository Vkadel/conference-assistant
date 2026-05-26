"""Tool router declaration tests.

OCR + transcription tools (`analyze_image`, `transcribe_audio`) used to
live in the registry under the `extraction-agent` / `transcribe-agent`
whitelists. They moved to deterministic server-side ETL when the
`DeterministicETLMiddleware` shipped — they're no longer LLM-callable
tools and no longer have router entries.
"""

from confitt_agent.tools.router import (
    TOOL_REGISTRY,
    EffectClass,
    is_allowed_for,
)


def test_registry_has_expected_keys() -> None:
    """LLM-callable tools after the ETL refactor + chat-driven slide authoring."""
    assert set(TOOL_REGISTRY.keys()) == {
        "propose_themes",
        "web_search",
        "fetch_url",
        "execute_skill_script",
        "list_slides",
        "get_slide",
        "add_slide",
        "update_slide",
        "delete_slide",
        "reorder_slides",
        "search_image_analyses",
        "list_artifact_index",
        "get_image_analysis",
    }


def test_web_search_is_read_class_with_network() -> None:
    desc = TOOL_REGISTRY["web_search"]
    assert desc.effect is EffectClass.READ
    assert desc.network is True
    assert desc.sub_agent_whitelist == frozenset({"external-search-agent"})


def test_whitelist_admits_external_search_agent() -> None:
    assert is_allowed_for("web_search", "external-search-agent") is True


def test_whitelist_denies_other_subagent() -> None:
    assert is_allowed_for("web_search", "evidence-checker") is False


def test_orchestrator_is_allowed_for_any_registered_tool() -> None:
    assert is_allowed_for("web_search", None) is True
    assert is_allowed_for("propose_themes", None) is True


def test_unknown_tool_is_denied() -> None:
    assert is_allowed_for("nope", "external-search-agent") is False
    assert is_allowed_for("nope", None) is False


def test_removed_etl_tools_are_not_registered() -> None:
    """analyze_image + transcribe_audio left the LLM tool surface in the ETL refactor."""
    assert "analyze_image" not in TOOL_REGISTRY
    assert "transcribe_audio" not in TOOL_REGISTRY
