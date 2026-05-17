"""Sub-agents (specialists dispatched by the orchestrator via `task`).

Each sub-agent declares: name, description, system prompt, tool whitelist,
execution mode. PR2: `ocr-agent`. PR3: `theme-discovery-agent`.
PR5: `transcribe-agent`. PR6: `external-search-agent`.
"""

from .external_search import EXTERNAL_SEARCH_SUBAGENT, external_search_subagent_dict
from .ocr import OCR_SUBAGENT, ocr_subagent_dict
from .theme_discovery import THEME_DISCOVERY_SUBAGENT, theme_discovery_subagent_dict
from .transcribe import TRANSCRIBE_SUBAGENT, transcribe_subagent_dict

__all__ = [
    "EXTERNAL_SEARCH_SUBAGENT",
    "OCR_SUBAGENT",
    "THEME_DISCOVERY_SUBAGENT",
    "TRANSCRIBE_SUBAGENT",
    "external_search_subagent_dict",
    "ocr_subagent_dict",
    "theme_discovery_subagent_dict",
    "transcribe_subagent_dict",
]
