#!/usr/bin/env python3
"""Render a Confitt DeckOutline JSON (stdin) to flat semantic HTML.

Usage: `python render.py <absolute-output-path>`

Stdin is the DeckOutline JSON. Stdout is a one-line JSON status:
    {"vfs_path": "<output_relpath>", "byte_size": <int>}

Single-file HTML with inline CSS. No external assets except slide-image
refs (which the orchestrator builds as API URLs). Dark theme, 720px
center column, print-friendly.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

_CSS = """
:root {
  color-scheme: dark;
  --bg: #09090b;
  --panel: #18181b;
  --border: #27272a;
  --text: #f4f4f5;
  --muted: #a1a1aa;
  --accent: #10b981;
  --amber: #f59e0b;
  --link: #60a5fa;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
}
main {
  max-width: 720px;
  margin: 0 auto;
  padding: 4rem 1.5rem;
}
header.deck-title { margin-bottom: 4rem; }
header.deck-title h1 {
  font-size: 2rem;
  font-weight: 600;
  letter-spacing: -0.02em;
  margin: 0 0 0.5rem 0;
}
header.deck-title p.subtitle {
  color: var(--muted);
  font-size: 0.95rem;
  margin: 0;
}
section.insight {
  margin-bottom: 4rem;
  padding-bottom: 4rem;
  border-bottom: 1px solid var(--border);
}
section.insight:last-of-type { border-bottom: 0; }
section.insight h2 {
  font-size: 1.4rem;
  font-weight: 600;
  letter-spacing: -0.015em;
  margin: 0 0 1rem 0;
  line-height: 1.3;
}
section.insight .framing {
  font-size: 1rem;
  color: var(--text);
  margin: 0 0 1.5rem 0;
}
section.insight .evidence,
section.insight .open-questions {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 1rem;
  margin: 1rem 0;
}
section.insight .label {
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
  margin-bottom: 0.5rem;
}
section.insight ul { margin: 0; padding-left: 1.2rem; }
section.insight li { margin: 0.25rem 0; font-size: 0.9rem; }
a { color: var(--link); }
footer.confitt {
  text-align: center;
  color: var(--muted);
  font-size: 0.75rem;
  margin-top: 6rem;
  padding-top: 2rem;
  border-top: 1px solid var(--border);
}
@media print {
  body { background: white; color: black; }
  section.insight {
    page-break-inside: avoid;
    border-bottom-color: #e4e4e7;
  }
  section.insight .evidence,
  section.insight .open-questions {
    background: #fafafa;
    border-color: #e4e4e7;
  }
  footer.confitt { display: none; }
}
""".strip()


def _esc(text: object) -> str:
    """HTML-escape and stringify; safe for user-provided content."""
    return html.escape(str(text), quote=True)


def _render_evidence_ref(ref: str) -> str:
    """If `ref` looks like a URL, link it; otherwise render as code."""
    if ref.startswith(("http://", "https://")):
        return f'<a href="{_esc(ref)}" target="_blank" rel="noopener">{_esc(ref)}</a>'
    return f"<code>{_esc(ref)}</code>"


def _render_section(section: dict[str, Any], idx: int) -> str:
    claim = _esc(section.get("claim", ""))
    framing = _esc(section.get("audience_framing", ""))
    evidence = section.get("supporting_evidence_refs") or []
    questions = section.get("open_questions") or []

    evidence_html = ""
    if evidence:
        items = "".join(f"<li>{_render_evidence_ref(str(r))}</li>" for r in evidence)
        evidence_html = (
            f'<div class="evidence"><div class="label">Evidence</div><ul>{items}</ul></div>'
        )

    questions_html = ""
    if questions:
        items = "".join(f"<li>{_esc(q)}</li>" for q in questions)
        questions_html = (
            '<div class="open-questions">'
            '<div class="label">Open questions</div>'
            f"<ul>{items}</ul>"
            "</div>"
        )

    return (
        '<section class="insight">'
        f"<h2>{idx}. {claim}</h2>"
        f'<p class="framing">{framing}</p>'
        f"{evidence_html}"
        f"{questions_html}"
        "</section>"
    )


def render(outline: dict[str, Any]) -> str:
    """Render a DeckOutline dict to a single-file HTML document."""
    title = _esc(outline.get("title", "Conference insights"))
    subtitle = _esc(outline.get("subtitle", ""))
    sections = outline.get("sections") or []

    sections_html = "".join(_render_section(s, i) for i, s in enumerate(sections, start=1))

    return (
        "<!doctype html>"
        '<html lang="en">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{title}</title>"
        f"<style>{_CSS}</style>"
        "</head>"
        "<body>"
        "<main>"
        '<header class="deck-title">'
        f"<h1>{title}</h1>"
        f'<p class="subtitle">{subtitle}</p>'
        "</header>"
        f"{sections_html}"
        '<footer class="confitt">'
        "Generated by Confitt — insight-first conference synthesis."
        "</footer>"
        "</main>"
        "</body>"
        "</html>"
    )


_EXPECTED_ARGC = 2  # script + output path


def main() -> int:
    """Entry point — read outline JSON from stdin, write HTML to argv[1]."""
    if len(sys.argv) != _EXPECTED_ARGC:
        sys.stderr.write("usage: render.py <absolute-output-path>\n")
        return 2

    out_path = Path(sys.argv[1])
    try:
        outline = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"invalid JSON on stdin: {exc}\n")
        return 1

    if not isinstance(outline, dict):
        sys.stderr.write("outline must be a JSON object\n")
        return 1

    html_out = render(outline)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_out, encoding="utf-8")

    sys.stdout.write(
        json.dumps({"vfs_path": str(out_path), "byte_size": len(html_out.encode("utf-8"))})
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
