"""Unit tests for `evidence-checker-agent` and `insight-synthesizer-agent`."""

from confitt_agent.llm import (
    EVIDENCE_CHECKER_MODEL_ID,
    INSIGHT_SYNTHESIZER_MODEL_ID,
)
from confitt_agent.subagents import (
    EVIDENCE_CHECKER_SUBAGENT,
    INSIGHT_SYNTHESIZER_SUBAGENT,
    evidence_checker_subagent_dict,
    insight_synthesizer_subagent_dict,
)
from confitt_agent.subagents.base import ExecutionMode

# ─── evidence-checker ──────────────────────────────────────────────────────


def test_evidence_checker_has_required_deepagents_keys() -> None:
    spec = evidence_checker_subagent_dict()
    assert spec["name"] == "evidence-checker-agent"
    assert "description" in spec
    assert "system_prompt" in spec


def test_evidence_checker_has_read_only_image_tool() -> None:
    """AGENTS.md § F11 invariant: NO network, NO write tools.

    PR D gave the sub-agent `get_image_analysis` (read-only, local API)
    so it can fetch the artifacts a theme cites instead of receiving them
    inline. The constraint that matters — no exfiltration, no mutation —
    still holds: the only tool is a local read.
    """
    spec = evidence_checker_subagent_dict()
    tool_names = [getattr(t, "name", None) for t in spec["tools"]]
    assert tool_names == ["get_image_analysis"]
    assert len(EVIDENCE_CHECKER_SUBAGENT.tools) == 1
    assert EVIDENCE_CHECKER_SUBAGENT.tools[0].name == "get_image_analysis"


def test_evidence_checker_pinned_to_haiku() -> None:
    spec = evidence_checker_subagent_dict()
    assert spec["model"] == EVIDENCE_CHECKER_MODEL_ID
    assert "haiku" in spec["model"].lower()


def test_evidence_checker_is_sync() -> None:
    """Sync — orchestrator awaits its result before insight synthesis."""
    assert EVIDENCE_CHECKER_SUBAGENT.execution_mode is ExecutionMode.SYNC


def test_evidence_checker_description_under_1024_chars() -> None:
    assert len(EVIDENCE_CHECKER_SUBAGENT.description) <= 1024


def test_evidence_checker_prompt_demands_strict_json_output() -> None:
    """The orchestrator parses the reply as JSON — wandering prose breaks it."""
    assert "JSON" in EVIDENCE_CHECKER_SUBAGENT.prompt
    assert "ONLY" in EVIDENCE_CHECKER_SUBAGENT.prompt or "only" in EVIDENCE_CHECKER_SUBAGENT.prompt


# ─── insight-synthesizer ───────────────────────────────────────────────────


def test_insight_synthesizer_has_required_deepagents_keys() -> None:
    spec = insight_synthesizer_subagent_dict()
    assert spec["name"] == "insight-synthesizer-agent"
    assert "description" in spec
    assert "system_prompt" in spec


def test_insight_synthesizer_has_no_tools() -> None:
    """Pure LLM synthesis — orchestrator passes context in the user message."""
    spec = insight_synthesizer_subagent_dict()
    assert spec["tools"] == []


def test_insight_synthesizer_pinned_to_opus() -> None:
    spec = insight_synthesizer_subagent_dict()
    assert spec["model"] == INSIGHT_SYNTHESIZER_MODEL_ID
    assert "opus" in spec["model"].lower()


def test_insight_synthesizer_is_sync() -> None:
    assert INSIGHT_SYNTHESIZER_SUBAGENT.execution_mode is ExecutionMode.SYNC


def test_insight_synthesizer_description_under_1024_chars() -> None:
    assert len(INSIGHT_SYNTHESIZER_SUBAGENT.description) <= 1024


def test_insight_synthesizer_prompt_carries_5_dim_rubric_language() -> None:
    """docs/prototype-scope.md 5-dim rubric drives the wedge; prompt must reference it."""
    prompt = INSIGHT_SYNTHESIZER_SUBAGENT.prompt.lower()
    rubric_terms = [
        "non-obvious",
        "synthesizing",
        "specific",
        "audience-relevant",
        "actionable",
    ]
    for term in rubric_terms:
        assert term in prompt, f"prompt missing rubric term: {term}"


def test_insight_synthesizer_prompt_demands_audience_framing() -> None:
    """The wedge is audience-tailoring — the prompt must require it."""
    prompt = INSIGHT_SYNTHESIZER_SUBAGENT.prompt
    assert "audience_profile" in prompt
    assert "audience_framing" in prompt
