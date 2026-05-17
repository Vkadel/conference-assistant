"""Host-side tools + capability-gated tool router.

Per AGENTS.md § "Search providers go through the abstraction" and
§ "Compose behavior through middleware":
- Host tools live in `host_tools.py`.
- The router declares each tool's effect class (read | write_internal |
  write_external) so the F11 capability gate can enforce "no external
  writes in a turn that contains <untrusted_external> content."
- PR2 ships the declaration; enforcement lands in PR5 with the search
  providers.
"""

from .host_tools import extract_text_from_image, propose_themes, transcribe_audio
from .router import TOOL_REGISTRY, EffectClass, ToolDescriptor

__all__ = [
    "TOOL_REGISTRY",
    "EffectClass",
    "ToolDescriptor",
    "extract_text_from_image",
    "propose_themes",
    "transcribe_audio",
]
