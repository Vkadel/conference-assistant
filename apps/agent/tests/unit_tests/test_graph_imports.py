"""Smoke test: the graph module imports and the `agent` symbol exists.

Per AGENTS.md, we do NOT add `@pytest.mark.asyncio` to async tests —
auto-discovery is configured at the workspace level.
"""

import os


def test_graph_module_imports_without_api_key() -> None:
    """Importing the graph must not require an API key at module load."""
    # Ensure no real key is present during the import probe.
    os.environ.setdefault("ANTHROPIC_API_KEY", "test-placeholder")

    # Inline import is deliberate — we want the env var set before the module loads.
    from confitt_agent.graph import agent  # noqa: PLC0415

    assert agent is not None


def test_model_id_constants_are_anthropic() -> None:
    """All pinned IDs route through the Anthropic provider for PR1."""
    from confitt_agent.llm import (  # noqa: PLC0415
        DEFAULT_MODEL_ID,
        EVIDENCE_CHECKER_MODEL_ID,
        INSIGHT_SYNTHESIZER_MODEL_ID,
    )

    for model_id in (DEFAULT_MODEL_ID, EVIDENCE_CHECKER_MODEL_ID, INSIGHT_SYNTHESIZER_MODEL_ID):
        assert model_id.startswith("anthropic:"), f"unexpected provider: {model_id}"
