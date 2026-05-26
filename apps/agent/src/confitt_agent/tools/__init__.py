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
    add_slide,
    apply_design_style,
    delete_slide,
    execute_skill_script,
    fetch_url,
    get_image_analysis,
    get_slide,
    list_artifact_index,
    list_design_styles,
    list_slides,
    propose_themes,
    reorder_slides,
    search_image_analyses,
    update_slide,
    web_search,
)
from .router import TOOL_REGISTRY, EffectClass, ToolDescriptor

__all__ = [
    "TOOL_REGISTRY",
    "EffectClass",
    "ToolDescriptor",
    "add_slide",
    "apply_design_style",
    "can_call",
    "delete_slide",
    "execute_skill_script",
    "fetch_url",
    "gated_denial_message",
    "get_image_analysis",
    "get_slide",
    "list_artifact_index",
    "list_design_styles",
    "list_slides",
    "mark_untrusted_seen",
    "propose_themes",
    "query_hash",
    "reorder_slides",
    "reset_gate",
    "search_image_analyses",
    "untrusted_wrap",
    "update_slide",
    "web_search",
]
