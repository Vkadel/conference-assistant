"""Locate the skills root for `create_deep_agent(skills=...)`.

Skills live at `apps/agent/skills/<skill_name>/SKILL.md` (sibling to `src/`).
This module finds that root from inside the installed package so the agent
can find skills regardless of where it's invoked from.
"""

from pathlib import Path


def skills_root() -> Path:
    """Return the absolute path to the `apps/agent/skills/` directory.

    Search order:
      1. CONFITT_SKILLS_ROOT env var (advanced users / tests)
      2. Sibling `skills/` of the installed `confitt_agent` package
    """
    import os  # noqa: PLC0415  # only used here

    override = os.environ.get("CONFITT_SKILLS_ROOT")
    if override:
        return Path(override).expanduser().resolve()

    # `confitt_agent/skills_loader.py` is the current file. Walk up to the
    # `apps/agent/` directory; `skills/` is its child.
    current = Path(__file__).resolve()
    # confitt_agent/ → src/ → apps/agent/
    apps_agent = current.parent.parent.parent
    return apps_agent / "skills"


def skills_root_str() -> str:
    """Convenience wrapper for `create_deep_agent(skills=[...])`."""
    return str(skills_root())
