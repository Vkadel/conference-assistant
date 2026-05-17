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
    "extract_text_from_image": ToolDescriptor(
        name="extract_text_from_image",
        effect=EffectClass.READ,
        sub_agent_whitelist=frozenset({"ocr-agent"}),
        network=True,  # calls Anthropic
    ),
    "propose_themes": ToolDescriptor(
        name="propose_themes",
        effect=EffectClass.WRITE_INTERNAL,  # writes to interrupt state, not external surface
        sub_agent_whitelist=None,  # orchestrator-only (per AGENTS.md HITL rule);
        # sub-agents return data, orchestrator decides when to interrupt
        network=False,
    ),
    "transcribe_audio": ToolDescriptor(
        name="transcribe_audio",
        effect=EffectClass.READ,
        sub_agent_whitelist=frozenset({"transcribe-agent"}),
        network=False,  # faster-whisper runs locally on CPU; no API call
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
