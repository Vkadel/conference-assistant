"""Host-side tools + capability-gated tool router.

Per AGENTS.md § "Search providers go through the abstraction" and
§ "Compose behavior through middleware":
- Host tools live in `host_tools.py`
- The router declares each tool's effect class
- F11 enforcement (PR6) lives in `capability_gate.py` and is invoked
  inline at the top of each gated tool
"""

from .capability_gate import (
    can_call,
    gated_denial_message,
    mark_untrusted_seen,
    query_hash,
    untrusted_wrap,
)
from .capability_gate import (
    reset as reset_gate,
)
from .host_tools import (
    execute_skill_script,
    extract_text_from_image,
    fetch_url,
    propose_themes,
    transcribe_audio,
    web_search,
)
from .router import TOOL_REGISTRY, EffectClass, ToolDescriptor

__all__ = [
    "TOOL_REGISTRY",
    "EffectClass",
    "ToolDescriptor",
    "can_call",
    "execute_skill_script",
    "extract_text_from_image",
    "fetch_url",
    "gated_denial_message",
    "mark_untrusted_seen",
    "propose_themes",
    "query_hash",
    "reset_gate",
    "transcribe_audio",
    "untrusted_wrap",
    "web_search",
]
