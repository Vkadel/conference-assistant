"""Unit tests for the `transcribe-agent` sub-agent + `transcribe_audio` tool."""

from confitt_agent.subagents import TRANSCRIBE_SUBAGENT, transcribe_subagent_dict
from confitt_agent.subagents.base import ExecutionMode
from confitt_agent.tools import transcribe_audio
from confitt_agent.tools.router import TOOL_REGISTRY, EffectClass


def test_subagent_dict_has_required_deepagents_keys() -> None:
    spec = transcribe_subagent_dict()
    assert spec["name"] == "transcribe-agent"
    assert "description" in spec
    assert "system_prompt" in spec
    assert len(spec["tools"]) == 1


def test_subagent_metadata_is_async_per_prototype_scope() -> None:
    """docs/prototype-scope.md locks transcription to async (off critical path)."""
    assert TRANSCRIBE_SUBAGENT.execution_mode is ExecutionMode.ASYNC


def test_description_under_1024_chars_per_skill_convention() -> None:
    assert len(TRANSCRIBE_SUBAGENT.description) <= 1024


def test_transcribe_audio_registered_in_router() -> None:
    desc = TOOL_REGISTRY["transcribe_audio"]
    assert desc.effect is EffectClass.READ
    assert desc.network is False  # faster-whisper runs locally on CPU
    assert desc.sub_agent_whitelist == frozenset({"transcribe-agent"})


def test_transcribe_audio_is_a_langchain_tool() -> None:
    assert transcribe_audio.name == "transcribe_audio"
    assert hasattr(transcribe_audio, "ainvoke")
