"""Sub-agents (specialists dispatched by the orchestrator via `task`).

Each sub-agent declares: name, description, system prompt, tool whitelist,
execution mode. PR2 ships `ocr-agent` only.
"""

from .ocr import OCR_SUBAGENT, ocr_subagent_dict

__all__ = ["OCR_SUBAGENT", "ocr_subagent_dict"]
