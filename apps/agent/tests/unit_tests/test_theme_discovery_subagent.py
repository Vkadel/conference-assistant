"""Unit tests for the `theme-discovery-agent` sub-agent + `propose_themes` tool."""

from confitt_agent.subagents import THEME_DISCOVERY_SUBAGENT, theme_discovery_subagent_dict
from confitt_agent.subagents.base import ExecutionMode
from confitt_agent.tools import propose_themes
from confitt_agent.tools.router import TOOL_REGISTRY, EffectClass


def test_subagent_dict_has_required_deepagents_keys() -> None:
    spec = theme_discovery_subagent_dict()
    assert spec["name"] == "theme-discovery-agent"
    assert "description" in spec
    assert "system_prompt" in spec
    # PR D: the sub-agent explores the corpus through its own tools
    # instead of receiving the full payload inline in the dispatch.
    tool_names = sorted(getattr(t, "name", "") for t in spec["tools"])
    assert tool_names == ["get_image_analysis", "list_artifact_index", "search_image_analyses"]


def test_subagent_metadata_is_sync_per_dispatch_policy() -> None:
    """docs/prototype-scope.md: theme-discovery is sync — orchestrator awaits."""
    assert THEME_DISCOVERY_SUBAGENT.execution_mode is ExecutionMode.SYNC


def test_description_under_1024_chars_per_skill_convention() -> None:
    assert len(THEME_DISCOVERY_SUBAGENT.description) <= 1024


def test_propose_themes_registered_with_write_internal_effect() -> None:
    desc = TOOL_REGISTRY["propose_themes"]
    assert desc.effect is EffectClass.WRITE_INTERNAL
    # `None` whitelist = orchestrator-only per the comment in router.py.
    assert desc.sub_agent_whitelist is None
    assert desc.network is False


def test_propose_themes_is_a_langchain_tool() -> None:
    """`@tool` wraps it in a `StructuredTool`; assert the LC tool surface."""
    assert propose_themes.name == "propose_themes"
    assert hasattr(propose_themes, "ainvoke")
    # Description should mention "pause" or "user" so the model picks it correctly.
    assert "user" in propose_themes.description.lower()
