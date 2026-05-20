"""Read-only access to the bundled design-style catalog.

Source data: https://github.com/VoltAgent/awesome-design-md
Synced via `make sync-design-styles` (dev) or `git clone` at image
build time (container). All reads are filesystem-only — no runtime
network access, so this works inside pods with strict egress policies
and read-only root filesystems.

Catalog layout on disk:

    <design_styles_root>/
      airbnb/DESIGN.md       ← YAML frontmatter + prose
      airtable/DESIGN.md
      ...

Each `DESIGN.md` opens with `---` frontmatter exposing `name`,
`description`, then structured `colors:` and `typography:` blocks
that the orchestrator can directly translate into slide CSS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import get_settings

# Match `description: <single-line text>` in YAML frontmatter. The
# VoltAgent format puts the whole description on one line (often very
# long) so we don't need to handle multi-line YAML scalars.
_DESCRIPTION_RE = re.compile(r"^description:\s*(.+)$", re.MULTILINE)
_COLORS_RE = re.compile(r"^colors:", re.MULTILINE)
_TYPOGRAPHY_RE = re.compile(r"^typography:", re.MULTILINE)

# Defense in depth: design style names come from the agent / user, not
# trusted input. Allow lowercase alphanumerics + `.`, `_`, `-` so dotted
# catalog entries (`x.ai`, `linear.app`, `mistral.ai`, `opencode.ai`,
# `together.ai`) work. The `..` traversal sequence is rejected
# separately by the caller — see `get_style`.
_SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

# Cap how much frontmatter we scan for metadata. Even the largest entries
# fit well under 8 KB at the top of the file.
_FRONTMATTER_SCAN_BYTES = 8192


@dataclass(frozen=True)
class DesignStyleSummary:
    """One catalog entry — what's surfaced to the picker / agent's list call.

    `description` is pulled verbatim from the frontmatter; `has_palette`
    and `has_typography` are quick checks so the UI can show which
    entries are fully specced (some upstream entries are stubs).
    """

    name: str
    description: str
    has_palette: bool
    has_typography: bool


@lru_cache(maxsize=1)
def _catalog_root() -> Path:
    """Resolve the design-styles root to an absolute Path.

    Absolute paths are honored as-is. Relative paths are anchored at the
    repo root so the API process can be launched from any cwd without
    breaking the lookup. The repo root is identified by `uv.lock` —
    that's the workspace's Python lock file and only exists once at the
    root (NOT in per-app subdirectories, which have their own
    `pyproject.toml` but inherit the workspace lock).
    """
    raw = get_settings().design_styles_root
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "uv.lock").is_file():
            return (parent / path).resolve()
    # Fallback — resolve against cwd. Worst case: empty catalog,
    # list_styles() returns [].
    return path.resolve()


def list_styles() -> list[DesignStyleSummary]:
    """Return every catalog entry sorted by name, empty list if not populated."""
    root = _catalog_root()
    if not root.is_dir():
        return []
    out: list[DesignStyleSummary] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        design_md = entry / "DESIGN.md"
        if not design_md.is_file():
            continue
        desc, has_palette, has_typography = _parse_frontmatter_meta(design_md)
        out.append(
            DesignStyleSummary(
                name=entry.name,
                description=desc,
                has_palette=has_palette,
                has_typography=has_typography,
            )
        )
    return out


def get_style(name: str) -> str | None:
    """Return the raw `DESIGN.md` content for `name`, or None if unknown.

    Lowercased + allowlist-validated. Dotted catalog names like `x.ai`
    and `linear.app` are accepted; `..` traversal and slashes are
    rejected. Returns None on any miss so the caller can surface a
    "not in the catalog" message instead of a path-traversal exception.
    """
    safe = name.strip().lower()
    if not _SAFE_NAME_RE.match(safe) or ".." in safe:
        return None
    path = _catalog_root() / safe / "DESIGN.md"
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def _parse_frontmatter_meta(path: Path) -> tuple[str, bool, bool]:
    """Pull description + palette/typography presence from a DESIGN.md head.

    Reads only the first ~8 KB — enough to cover the YAML frontmatter on
    every entry we've seen. Avoids loading the full ~30 KB file just for
    a catalog listing.
    """
    with path.open("rb") as f:
        head = f.read(_FRONTMATTER_SCAN_BYTES).decode("utf-8", errors="replace")
    match = _DESCRIPTION_RE.search(head)
    description = match.group(1).strip()[:500] if match else ""
    return (
        description,
        bool(_COLORS_RE.search(head)),
        bool(_TYPOGRAPHY_RE.search(head)),
    )
