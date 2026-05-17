"""Base types shared across sub-agents.

Per AGENTS.md § "Sub-agents over supervisor sprawl": every sub-agent
declares its `execution_mode` so the orchestrator knows whether to block
on the result or fire-and-forget. Sync results feed the orchestrator's
next decision; async results join in later via the inbox.
"""

from dataclasses import dataclass
from enum import Enum


class ExecutionMode(str, Enum):
    """How a sub-agent integrates with the orchestrator's turn."""

    SYNC = "sync"
    """Orchestrator blocks until the sub-agent returns its result."""

    ASYNC = "async"
    """Sub-agent runs in a child run; result arrives via inbox event."""

    EITHER = "either"
    """Caller decides per-dispatch."""


@dataclass(frozen=True)
class SubAgentSpec:
    """Static metadata about a sub-agent.

    `tools` is the bounded whitelist — the orchestrator may only see a tool
    in this list when dispatching to this sub-agent.
    """

    name: str
    description: str
    prompt: str
    execution_mode: ExecutionMode
    tools: tuple[str, ...]
