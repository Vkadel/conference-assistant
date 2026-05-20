"""Sub-agents (specialists dispatched by the orchestrator via `task`).

Each sub-agent declares: name, description, system prompt, tool whitelist,
execution mode.

OCR + transcription used to be sub-agents (`extraction-agent`,
`transcribe-agent`) but they moved to deterministic server-side ETL when
the `DeterministicETLMiddleware` shipped — the orchestrator now reads
their results from state instead of dispatching them.
"""

from .deck_composer import DECK_COMPOSER_SUBAGENT, deck_composer_subagent_dict
from .evidence_checker import EVIDENCE_CHECKER_SUBAGENT, evidence_checker_subagent_dict
from .external_search import EXTERNAL_SEARCH_SUBAGENT, external_search_subagent_dict
from .insight_synthesizer import (
    INSIGHT_SYNTHESIZER_SUBAGENT,
    insight_synthesizer_subagent_dict,
)
from .theme_discovery import THEME_DISCOVERY_SUBAGENT, theme_discovery_subagent_dict

__all__ = [
    "DECK_COMPOSER_SUBAGENT",
    "EVIDENCE_CHECKER_SUBAGENT",
    "EXTERNAL_SEARCH_SUBAGENT",
    "INSIGHT_SYNTHESIZER_SUBAGENT",
    "THEME_DISCOVERY_SUBAGENT",
    "deck_composer_subagent_dict",
    "evidence_checker_subagent_dict",
    "external_search_subagent_dict",
    "insight_synthesizer_subagent_dict",
    "theme_discovery_subagent_dict",
]
