"""Tool router declaration tests.

PR2 ships the declaration only; F11 enforcement (deny external writes
after `<untrusted_external>`) lands with the search providers in PR5.
The contracts asserted here are what the router will rely on.
"""

from confitt_agent.tools.router import (
    TOOL_REGISTRY,
    EffectClass,
    is_allowed_for,
)


def test_registry_has_expected_keys() -> None:
    assert "analyze_image" in TOOL_REGISTRY


def test_analyze_image_is_read_class_with_network() -> None:
    desc = TOOL_REGISTRY["analyze_image"]
    assert desc.effect is EffectClass.READ
    assert desc.network is True
    assert desc.sub_agent_whitelist == frozenset({"extraction-agent"})


def test_whitelist_admits_extraction_agent() -> None:
    assert is_allowed_for("analyze_image", "extraction-agent") is True


def test_whitelist_denies_other_subagent() -> None:
    assert is_allowed_for("analyze_image", "evidence-checker") is False


def test_orchestrator_is_allowed_for_any_registered_tool() -> None:
    assert is_allowed_for("analyze_image", None) is True


def test_unknown_tool_is_denied() -> None:
    assert is_allowed_for("nope", "extraction-agent") is False
    assert is_allowed_for("nope", None) is False
