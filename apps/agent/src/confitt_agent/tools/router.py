"""Capability-gated tool router.

PR2 ships the **declaration** only — every host tool registers its
effect class so PR5 (search providers) can flip on enforcement without
auditing every tool then.

Effect classes:
    - `read`: pure read, no side effects, safe in any turn.
    - `write_internal`: writes only to the agent's own VFS / state.
    - `write_external`: writes to user-visible surfaces (deck export,
      email, real-world side effects). Requires an interrupt for its
      first occurrence per run.

Once F11 gating is on, the router will additionally deny `write_external`
and `read` tools that hit the network in any turn whose inputs contain
`<untrusted_external>` content, until a user-mediated turn intervenes.
"""

from dataclasses import dataclass
from enum import Enum


class EffectClass(str, Enum):
    """Side-effect classification for a host tool."""

    READ = "read"
    WRITE_INTERNAL = "write_internal"
    WRITE_EXTERNAL = "write_external"


@dataclass(frozen=True)
class ToolDescriptor:
    """Metadata the router uses to enforce capability gates."""

    name: str
    effect: EffectClass
    sub_agent_whitelist: frozenset[str] | None = None
    """Sub-agents allowed to call this tool. `None` = any sub-agent."""

    network: bool = False
    """True if invocation reaches the public internet (vs local VFS / LLM)."""


# ─── Registry ─────────────────────────────────────────────────────────────
# Every tool added to `apps/agent/src/confitt_agent/tools/host_tools.py`
# (and to future sub-agent tool whitelists) must have a row here.

TOOL_REGISTRY: dict[str, ToolDescriptor] = {
    "propose_themes": ToolDescriptor(
        name="propose_themes",
        effect=EffectClass.WRITE_INTERNAL,  # writes to interrupt state, not external surface
        sub_agent_whitelist=None,  # orchestrator-only (per AGENTS.md HITL rule);
        # sub-agents return data, orchestrator decides when to interrupt
        network=False,
    ),
    "web_search": ToolDescriptor(
        name="web_search",
        effect=EffectClass.READ,
        sub_agent_whitelist=frozenset({"external-search-agent"}),
        network=True,
    ),
    "fetch_url": ToolDescriptor(
        name="fetch_url",
        effect=EffectClass.READ,
        sub_agent_whitelist=frozenset({"external-search-agent"}),
        network=True,
    ),
    "execute_skill_script": ToolDescriptor(
        name="execute_skill_script",
        effect=EffectClass.WRITE_INTERNAL,  # writes to the VFS only
        sub_agent_whitelist=None,  # orchestrator-only — sub-agents return data
        network=False,
    ),
    "list_slides": ToolDescriptor(
        name="list_slides",
        effect=EffectClass.READ,
        sub_agent_whitelist=None,  # orchestrator-only (chat-driven authoring)
        network=False,  # local API call, not external
    ),
    "get_slide": ToolDescriptor(
        name="get_slide",
        effect=EffectClass.READ,
        sub_agent_whitelist=None,
        network=False,
    ),
    "add_slide": ToolDescriptor(
        name="add_slide",
        effect=EffectClass.WRITE_INTERNAL,  # writes to VFS + DB row
        sub_agent_whitelist=None,
        network=False,
    ),
    "update_slide": ToolDescriptor(
        name="update_slide",
        effect=EffectClass.WRITE_INTERNAL,
        sub_agent_whitelist=None,
        network=False,
    ),
    "delete_slide": ToolDescriptor(
        name="delete_slide",
        effect=EffectClass.WRITE_INTERNAL,
        sub_agent_whitelist=None,
        network=False,
    ),
    "reorder_slides": ToolDescriptor(
        name="reorder_slides",
        effect=EffectClass.WRITE_INTERNAL,
        sub_agent_whitelist=None,
        network=False,
    ),
    "search_image_analyses": ToolDescriptor(
        name="search_image_analyses",
        effect=EffectClass.READ,
        # theme-discovery uses semantic search to find clusters; the
        # orchestrator uses it for chat-driven photo recall.
        sub_agent_whitelist=frozenset({"theme-discovery-agent"}),
        network=False,  # local API call → local embedding model
    ),
    "list_artifact_index": ToolDescriptor(
        name="list_artifact_index",
        effect=EffectClass.READ,
        # theme-discovery uses the index to scan the whole corpus before
        # forming hypotheses; the orchestrator uses it for "what's here?"
        # chat questions.
        sub_agent_whitelist=frozenset({"theme-discovery-agent"}),
        network=False,
    ),
    "get_image_analysis": ToolDescriptor(
        name="get_image_analysis",
        effect=EffectClass.READ,
        # evidence-checker fetches per-artifact analyses lazily to verify
        # each theme's claims; theme-discovery uses it sparingly during
        # exploration; orchestrator uses it for drill-in.
        sub_agent_whitelist=frozenset({"theme-discovery-agent", "evidence-checker-agent"}),
        network=False,
    ),
}


def is_allowed_for(tool_name: str, sub_agent: str | None) -> bool:
    """Return True iff `sub_agent` may call `tool_name`.

    A `None` sub-agent means the orchestrator itself (always allowed if
    the tool is registered).
    """
    descriptor = TOOL_REGISTRY.get(tool_name)
    if descriptor is None:
        return False
    if sub_agent is None:
        return True
    if descriptor.sub_agent_whitelist is None:
        return True
    return sub_agent in descriptor.sub_agent_whitelist
