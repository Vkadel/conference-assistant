"""Unit tests for the `external-search-agent` sub-agent spec + tool registration."""

from confitt_agent.subagents import (
    EXTERNAL_SEARCH_SUBAGENT,
    external_search_subagent_dict,
)
from confitt_agent.subagents.base import ExecutionMode
from confitt_agent.tools import fetch_url, web_search
from confitt_agent.tools.router import TOOL_REGISTRY, EffectClass


def test_subagent_dict_has_required_deepagents_keys() -> None:
    spec = external_search_subagent_dict()
    assert spec["name"] == "external-search-agent"
    assert "description" in spec
    assert "system_prompt" in spec
    assert len(spec["tools"]) == 2  # web_search + fetch_url


def test_subagent_metadata_is_async_per_scope() -> None:
    """docs/prototype-scope.md locks external-search to async (parallel with OCR)."""
    assert EXTERNAL_SEARCH_SUBAGENT.execution_mode is ExecutionMode.ASYNC


def test_description_under_1024_chars_per_skill_convention() -> None:
    assert len(EXTERNAL_SEARCH_SUBAGENT.description) <= 1024


def test_web_search_registered_as_read_with_network() -> None:
    desc = TOOL_REGISTRY["web_search"]
    assert desc.effect is EffectClass.READ
    assert desc.network is True
    assert desc.sub_agent_whitelist == frozenset({"external-search-agent"})


def test_fetch_url_registered_as_read_with_network() -> None:
    desc = TOOL_REGISTRY["fetch_url"]
    assert desc.effect is EffectClass.READ
    assert desc.network is True
    assert desc.sub_agent_whitelist == frozenset({"external-search-agent"})


def test_tools_are_langchain_tools() -> None:
    assert web_search.name == "web_search"
    assert fetch_url.name == "fetch_url"
    assert hasattr(web_search, "ainvoke")
    assert hasattr(fetch_url, "ainvoke")
