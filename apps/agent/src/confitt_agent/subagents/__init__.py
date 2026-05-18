"""Sub-agents (specialists dispatched by the orchestrator via `task`).

Each sub-agent declares: name, description, system prompt, tool whitelist,
execution mode. PR2: `extraction-agent` (was `ocr-agent`). PR3:
`theme-discovery-agent`. PR5: `transcribe-agent`. PR6:
`external-search-agent`. PR8a: `evidence-checker-agent`,
`insight-synthesizer-agent`. PR8b: `deck-composer-agent`.
"""

from .deck_composer import DECK_COMPOSER_SUBAGENT, deck_composer_subagent_dict
from .evidence_checker import EVIDENCE_CHECKER_SUBAGENT, evidence_checker_subagent_dict
from .external_search import EXTERNAL_SEARCH_SUBAGENT, external_search_subagent_dict
from .extraction import EXTRACTION_SUBAGENT, extraction_subagent_dict
from .insight_synthesizer import (
    INSIGHT_SYNTHESIZER_SUBAGENT,
    insight_synthesizer_subagent_dict,
)
from .theme_discovery import THEME_DISCOVERY_SUBAGENT, theme_discovery_subagent_dict
from .transcribe import TRANSCRIBE_SUBAGENT, transcribe_subagent_dict

__all__ = [
    "DECK_COMPOSER_SUBAGENT",
    "EVIDENCE_CHECKER_SUBAGENT",
    "EXTERNAL_SEARCH_SUBAGENT",
    "EXTRACTION_SUBAGENT",
    "INSIGHT_SYNTHESIZER_SUBAGENT",
    "THEME_DISCOVERY_SUBAGENT",
    "TRANSCRIBE_SUBAGENT",
    "deck_composer_subagent_dict",
    "evidence_checker_subagent_dict",
    "external_search_subagent_dict",
    "extraction_subagent_dict",
    "insight_synthesizer_subagent_dict",
    "theme_discovery_subagent_dict",
    "transcribe_subagent_dict",
]
