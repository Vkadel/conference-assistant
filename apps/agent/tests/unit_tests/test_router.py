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


def test_theme_discovery_has_corpus_read_tools() -> None:
    """theme-discovery-agent explores the corpus via its own tools (PR D)."""
    assert is_allowed_for("list_artifact_index", "theme-discovery-agent") is True
    assert is_allowed_for("search_image_analyses", "theme-discovery-agent") is True
    assert is_allowed_for("get_image_analysis", "theme-discovery-agent") is True


def test_evidence_checker_has_get_image_analysis_only() -> None:
    """evidence-checker can fetch cited rows; cannot scan or search the corpus."""
    assert is_allowed_for("get_image_analysis", "evidence-checker-agent") is True
    assert is_allowed_for("list_artifact_index", "evidence-checker-agent") is False
    assert is_allowed_for("search_image_analyses", "evidence-checker-agent") is False


def test_evidence_checker_router_locks_out_network_tools() -> None:
    """F11 invariant: evidence-checker is denied network tools at the router.

    Network tools (web_search, fetch_url) carry an explicit whitelist that
    does NOT include evidence-checker. They cannot be called from this
    sub-agent even if a future bug added them to its `tools=` list.
    """
    assert is_allowed_for("web_search", "evidence-checker-agent") is False
    assert is_allowed_for("fetch_url", "evidence-checker-agent") is False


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


def test_subagent_tools_are_read_only() -> None:
    """Defense in depth for F11: every sub-agent's `tools=` list must contain
    only READ-effect tools.

    The router whitelists are the first line of defense; this test pins the
    second — what's actually installed on each sub-agent. A future PR
    adding `add_slide` (write) to evidence-checker would fail this test
    before reaching the security review.
    """
    from confitt_agent.subagents import (  # noqa: PLC0415
        EVIDENCE_CHECKER_SUBAGENT,
        EXTERNAL_SEARCH_SUBAGENT,
        INSIGHT_SYNTHESIZER_SUBAGENT,
        THEME_DISCOVERY_SUBAGENT,
    )

    sub_agents = (
        EVIDENCE_CHECKER_SUBAGENT,
        THEME_DISCOVERY_SUBAGENT,
        EXTERNAL_SEARCH_SUBAGENT,
        INSIGHT_SYNTHESIZER_SUBAGENT,
    )
    for sub_agent in sub_agents:
        for tool in sub_agent.tools:
            # Some sub-agents store tools as bare name strings (e.g.
            # external-search-agent uses `tools=("web_search", "fetch_url")`),
            # others as tool objects with a `.name` attribute.
            tool_name = tool if isinstance(tool, str) else getattr(tool, "name", None)
            descriptor = TOOL_REGISTRY.get(tool_name) if tool_name else None
            assert descriptor is not None, f"{sub_agent.name} has unregistered tool {tool_name!r}"
            assert descriptor.effect is EffectClass.READ, (
                f"{sub_agent.name} has non-read tool {tool_name!r}: {descriptor.effect}"
            )
