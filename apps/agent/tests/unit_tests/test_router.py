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
    assert "extract_text_from_image" in TOOL_REGISTRY


def test_ocr_tool_is_read_class_with_network() -> None:
    desc = TOOL_REGISTRY["extract_text_from_image"]
    assert desc.effect is EffectClass.READ
    assert desc.network is True
    assert desc.sub_agent_whitelist == frozenset({"ocr-agent"})


def test_whitelist_admits_ocr_agent() -> None:
    assert is_allowed_for("extract_text_from_image", "ocr-agent") is True


def test_whitelist_denies_other_subagent() -> None:
    assert is_allowed_for("extract_text_from_image", "evidence-checker") is False


def test_orchestrator_is_allowed_for_any_registered_tool() -> None:
    assert is_allowed_for("extract_text_from_image", None) is True


def test_unknown_tool_is_denied() -> None:
    assert is_allowed_for("nope", "ocr-agent") is False
    assert is_allowed_for("nope", None) is False
