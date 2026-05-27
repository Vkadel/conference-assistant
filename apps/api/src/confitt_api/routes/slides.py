"""Slide CRUD — per-slide HTML files + DB rows for chat-driven authoring.

Each slide is one HTML file on the VFS at
``dev-user/<project_id>/slides/<slide_id>.html`` and one ``deck_slides``
row carrying metadata (position, title, notes, vfs_path). The agent edits
slides via these endpoints; the UI's two-pane chat view polls them.
"""

import contextlib
import html
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..models import Artifact, DeckSlide, ImageAnalysis, Project
from ..schemas import (
    SlideCreateRequest,
    SlideReorderRequest,
    SlideResponse,
    SlideUpdateRequest,
    SlideWithContentResponse,
)
from ..vfs import LocalVfsBackend

router = APIRouter(prefix="/api/projects", tags=["slides"])


def _vfs() -> LocalVfsBackend:
    return LocalVfsBackend(get_settings().vfs_root)


async def _require_project(session: AsyncSession, project_id: UUID) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"project {project_id} not found")
    return project


async def _require_slide(session: AsyncSession, project_id: UUID, slide_id: UUID) -> DeckSlide:
    slide = await session.get(DeckSlide, slide_id)
    if slide is None or slide.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"slide {slide_id} not in project {project_id}",
        )
    return slide


def _slide_vfs_path(project_id: UUID, slide_id: UUID) -> str:
    return f"{get_settings().user_id}/{project_id}/slides/{slide_id}.html"


def _read_slide_html(slide: DeckSlide) -> str:
    """Best-effort: read the HTML file the row points at, or return empty."""
    vfs = _vfs()
    if not vfs.exists(slide.vfs_path):
        return ""
    return vfs.read(slide.vfs_path).decode("utf-8")


async def _next_position(session: AsyncSession, project_id: UUID) -> float:
    """Return `max(position) + 1.0`, or 1.0 if no slides exist yet."""
    stmt = select(DeckSlide.position).where(DeckSlide.project_id == project_id)
    rows = (await session.execute(stmt)).scalars().all()
    return (max(rows, default=0.0) or 0.0) + 1.0


# ─── List + read ────────────────────────────────────────────────────────────


@router.get("/{project_id}/slides", response_model=list[SlideResponse])
async def list_slides(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[SlideResponse]:
    """Return every slide in this project, ordered by `position` ascending."""
    await _require_project(session, project_id)
    stmt = (
        select(DeckSlide)
        .where(DeckSlide.project_id == project_id)
        .order_by(DeckSlide.position.asc(), DeckSlide.created_at.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [SlideResponse.model_validate(r) for r in rows]


@router.get("/{project_id}/slides/{slide_id}", response_model=SlideWithContentResponse)
async def get_slide(
    project_id: UUID,
    slide_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> SlideWithContentResponse:
    """Return metadata + HTML body for one slide."""
    slide = await _require_slide(session, project_id, slide_id)
    html_content = _read_slide_html(slide)
    return SlideWithContentResponse.model_validate(
        {
            **SlideResponse.model_validate(slide).model_dump(),
            "html_content": html_content,
        }
    )


@router.get("/{project_id}/slides/{slide_id}/render", response_class=Response)
async def render_slide(
    project_id: UUID,
    slide_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Serve the raw slide HTML. Used by the two-pane UI's iframe preview."""
    slide = await _require_slide(session, project_id, slide_id)
    if not _vfs().exists(slide.vfs_path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="slide HTML missing on disk")
    content = _vfs().read(slide.vfs_path).decode("utf-8")
    return Response(content=content, media_type="text/html; charset=utf-8")


# ─── Deck export (single self-contained navigable HTML) ─────────────────────


_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(name: str) -> str:
    """Slug a project name into something acceptable in a Content-Disposition."""
    slug = _FILENAME_SAFE_RE.sub("-", name).strip("-")
    return slug or "deck"


# Style + script blocks for the exported deck. Kept verbatim (no f-string
# interpolation) so JS object literals and `:` selectors don't need curly-brace
# doubling and don't fight ruff's 100-char line limit inside f-strings.
_DECK_EXPORT_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; min-height: 100%;
  background: #09090b; color: #e4e4e7;
  font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;
}
header.deck-header {
  position: fixed; top: 0; left: 0; right: 0;
  padding: 12px 24px;
  background: rgba(9,9,11,0.85);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid #27272a;
  z-index: 10; font-size: 13px;
  display: flex; gap: 12px; align-items: center;
}
header.deck-header .project { font-weight: 600; color: #fafafa; }
header.deck-header .slide-title { color: #a1a1aa; flex: 1; }
header.deck-header button.presenter-toggle {
  background: #18181b; border: 1px solid #3f3f46; color: #e4e4e7;
  padding: 6px 12px; border-radius: 6px; cursor: pointer;
  font-size: 12px; font-family: inherit;
}
header.deck-header button.presenter-toggle:hover {
  background: #27272a; border-color: #52525b;
}
body.presenter header.deck-header button.presenter-toggle {
  background: #064e3b; border-color: #10b981; color: #6ee7b7;
}
main.deck {
  display: flex; align-items: center; justify-content: center;
  min-height: 100vh; padding: 80px 24px 96px;
}
.slide-card {
  width: 100%; max-width: 1280px; aspect-ratio: 16 / 9;
  background: #ffffff; color: #18181b;
  border-radius: 16px; box-shadow: 0 24px 80px rgba(0,0,0,0.55);
  overflow: hidden; display: none; position: relative;
}
.slide-card.active { display: block; }
.slide-card iframe {
  width: 100%; height: 100%; border: 0; display: block; background: #ffffff;
}
/* Notes side panel — only visible in presenter mode. */
aside.notes-panel {
  display: none;
  position: fixed; top: 56px; right: 0; bottom: 72px; width: 38vw;
  max-width: 560px;
  padding: 24px 28px;
  background: #0a0a0c; border-left: 1px solid #27272a;
  overflow-y: auto;
  font-size: 16px; line-height: 1.6; color: #e4e4e7;
  z-index: 5;
}
aside.notes-panel h2 {
  margin: 0 0 12px; font-size: 11px;
  font-weight: 600; letter-spacing: 0.08em;
  color: #34d399; text-transform: uppercase;
}
aside.notes-panel p { margin: 0; white-space: pre-wrap; }
aside.notes-panel .empty {
  color: #71717a; font-style: italic; font-size: 14px;
}
body.presenter aside.notes-panel { display: block; }
body.presenter main.deck { padding-right: calc(38vw + 48px); }
@media (max-width: 900px) {
  body.presenter aside.notes-panel {
    position: static; width: 100%; max-width: none;
    border-left: 0; border-top: 1px solid #27272a;
  }
  body.presenter main.deck { padding-right: 24px; }
}
footer.deck-nav {
  position: fixed; bottom: 0; left: 0; right: 0; height: 72px;
  background: rgba(9,9,11,0.92);
  backdrop-filter: blur(8px);
  border-top: 1px solid #27272a;
  display: flex; align-items: center; justify-content: center;
  gap: 16px; z-index: 10;
}
footer.deck-nav button {
  background: #18181b; border: 1px solid #3f3f46; color: #e4e4e7;
  padding: 10px 18px; border-radius: 8px; cursor: pointer;
  font-size: 14px; font-family: inherit;
  transition: background 120ms ease, border-color 120ms ease;
}
footer.deck-nav button:hover:not(:disabled) {
  background: #27272a; border-color: #52525b;
}
footer.deck-nav button:disabled { opacity: 0.35; cursor: not-allowed; }
footer.deck-nav .counter {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px; min-width: 80px; text-align: center; color: #a1a1aa;
}
footer.deck-nav .hint {
  position: absolute; right: 24px;
  font-size: 11px; color: #52525b; font-family: ui-monospace, monospace;
}
@media (max-width: 640px) { footer.deck-nav .hint { display: none; } }
"""

_DECK_EXPORT_SCRIPT_TEMPLATE = """
(function () {
  const titles = __TITLES__;
  const notes = __NOTES__;
  const cards = document.querySelectorAll('.slide-card');
  const total = cards.length;
  const counter = document.getElementById('counter');
  const slideTitle = document.getElementById('slideTitle');
  const prevBtn = document.getElementById('prev');
  const nextBtn = document.getElementById('next');
  const notesEl = document.getElementById('notesBody');
  const presenterBtn = document.getElementById('presenterToggle');
  let idx = 0;
  function renderNotes() {
    const n = notes[idx];
    if (n && n.trim()) {
      notesEl.textContent = n;
      notesEl.classList.remove('empty');
    } else {
      notesEl.textContent = 'No notes for this slide.';
      notesEl.classList.add('empty');
    }
  }
  function show(i) {
    if (total === 0) return;
    idx = Math.max(0, Math.min(total - 1, i));
    cards.forEach((c, j) => c.classList.toggle('active', j === idx));
    counter.textContent = (idx + 1) + ' / ' + total;
    slideTitle.textContent = titles[idx] || '';
    prevBtn.disabled = idx === 0;
    nextBtn.disabled = idx === total - 1;
    renderNotes();
    if (history.replaceState) {
      history.replaceState(null, '', '#slide-' + (idx + 1));
    }
  }
  function togglePresenter() {
    document.body.classList.toggle('presenter');
    try {
      localStorage.setItem(
        'confitt:deck:presenter',
        document.body.classList.contains('presenter') ? '1' : '0',
      );
    } catch (e) { /* storage may be disabled */ }
  }
  prevBtn.addEventListener('click', () => show(idx - 1));
  nextBtn.addEventListener('click', () => show(idx + 1));
  presenterBtn.addEventListener('click', togglePresenter);
  document.addEventListener('keydown', (e) => {
    const tag = e.target && e.target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
      e.preventDefault(); show(idx - 1);
    } else if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') {
      e.preventDefault(); show(idx + 1);
    } else if (e.key === 'Home') {
      show(0);
    } else if (e.key === 'End') {
      show(total - 1);
    } else if (e.key === 'p' || e.key === 'P') {
      togglePresenter();
    }
  });
  try {
    if (localStorage.getItem('confitt:deck:presenter') === '1') {
      document.body.classList.add('presenter');
    }
  } catch (e) { /* storage may be disabled */ }
  const hash = (window.location.hash || '').match(/^#slide-(\\d+)$/);
  show(hash ? parseInt(hash[1], 10) - 1 : 0);
})();
"""


def _build_speaker_notes_md(project_name: str, slides: list[tuple[DeckSlide, str]]) -> str:
    """Render every slide's notes as a single markdown file.

    Used by the zip bundle so the presenter can review notes offline or
    drop them into a teleprompter / printing tool. The HTML body of each
    slide is intentionally not embedded here — this is a notes-only
    artifact; see `deck.html` for the rendered deck.
    """
    lines: list[str] = [f"# {project_name} — Speaker Notes", ""]
    for i, (slide, _body) in enumerate(slides, start=1):
        title = slide.title or f"Slide {i}"
        lines.append(f"## {i}. {title}")
        lines.append("")
        if slide.notes and slide.notes.strip():
            lines.append(slide.notes.strip())
        else:
            lines.append("_No notes for this slide._")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _build_export_html(project_name: str, slides: list[tuple[DeckSlide, str]]) -> str:
    """Build the standalone deck HTML.

    Each slide's HTML body is embedded in its own srcdoc iframe so its CSS/JS
    stays isolated from the navigator chrome. The iframe sandbox stays
    restrictive — same as the in-app preview iframe. Presenter mode (toggled
    via the header button or `P` key) reveals a side panel with the current
    slide's speaker notes; the choice persists in localStorage.
    """
    cards_html_parts: list[str] = []
    titles: list[str] = []
    notes_per_slide: list[str] = []
    for i, (slide, body) in enumerate(slides):
        titles.append(slide.title or f"Slide {i + 1}")
        notes_per_slide.append(slide.notes or "")
        escaped_body = html.escape(body, quote=True)
        escaped_title = html.escape(slide.title or "")
        cards_html_parts.append(
            f'<section class="slide-card" data-index="{i}">'
            f'<iframe sandbox="" srcdoc="{escaped_body}" title="{escaped_title}"></iframe>'
            f"</section>"
        )
    cards_html = "\n".join(cards_html_parts)
    # `</` escape: json.dumps leaves "</" intact, so a slide title or note
    # containing `</script>` would close our wrapping <script> tag and
    # enable stored-XSS if the deck is ever shared. Replacing it with the
    # equivalent `<\/` JSON escape is the standard mitigation.
    titles_json = json.dumps(titles).replace("</", "<\\/")
    notes_json = json.dumps(notes_per_slide).replace("</", "<\\/")
    project_title = html.escape(project_name)
    # Single-pass substitution. Sequential `.replace("__TITLES__", t).replace("__NOTES__", n)`
    # would scramble the navigator JS if a slide title legitimately contained
    # the literal substring `__NOTES__` — the second replace is global and
    # would mangle the just-substituted titles. `re.sub` with a callback
    # makes both substitutions in one pass against the template, not against
    # the user-supplied content.
    _placeholders = {"__TITLES__": titles_json, "__NOTES__": notes_json}
    script_body = re.sub(
        r"__TITLES__|__NOTES__",
        lambda m: _placeholders[m.group(0)],
        _DECK_EXPORT_SCRIPT_TEMPLATE,
    )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8" />\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        f"<title>{project_title} — Deck</title>\n"
        f"<style>{_DECK_EXPORT_STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        '<header class="deck-header">'
        f'<span class="project">{project_title}</span>'
        '<span class="slide-title" id="slideTitle"></span>'
        '<button class="presenter-toggle" id="presenterToggle" type="button" '
        'title="Toggle presenter mode (P)" aria-pressed="false">Presenter (P)</button>'
        "</header>\n"
        f'<main class="deck" id="deck">\n{cards_html}\n</main>\n'
        '<aside class="notes-panel" aria-label="Speaker notes">'
        "<h2>Speaker Notes</h2>"
        '<p id="notesBody" class="empty">No notes for this slide.</p>'
        "</aside>\n"
        '<footer class="deck-nav">'
        '<button id="prev" aria-label="Previous slide">&lsaquo; Prev</button>'
        '<span class="counter" id="counter">0 / 0</span>'
        '<button id="next" aria-label="Next slide">Next &rsaquo;</button>'
        '<span class="hint">&larr; / &rarr; / space · P presenter</span>'
        "</footer>\n"
        f"<script>{script_body}</script>\n"
        "</body>\n"
        "</html>\n"
    )


@router.get("/{project_id}/decks/export", response_class=Response)
async def export_deck(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    download: bool = True,
) -> Response:
    """Bundle every slide in the project into one navigable HTML file.

    Each slide renders inside its own sandboxed `<iframe srcdoc>` to keep
    per-slide CSS/JS isolated. The wrapper adds a fixed-bottom navigator
    (prev/next/counter), keyboard arrow handling, and a fragment-based
    deep link (`#slide-3`) so users can share a position in the deck.

    `download=true` (default) sets Content-Disposition so the browser
    saves to disk; pass `download=false` to preview inline.
    """
    project = await _require_project(session, project_id)

    stmt = (
        select(DeckSlide)
        .where(DeckSlide.project_id == project_id)
        .order_by(DeckSlide.position.asc(), DeckSlide.created_at.asc())
    )
    slides = list((await session.execute(stmt)).scalars().all())
    if not slides:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"project {project_id} has no slides to export",
        )

    rendered: list[tuple[DeckSlide, str]] = []
    for slide in slides:
        body = _read_slide_html(slide)
        rendered.append((slide, body))

    html_doc = _build_export_html(project.name, rendered)

    headers: dict[str, str] = {}
    if download:
        filename = f"{_safe_filename(project.name)}-deck.html"
        headers["content-disposition"] = f'attachment; filename="{filename}"'
    return Response(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers=headers,
    )


# ─── Bundle export (zip: deck + slides + metadata.json) ──────────────────


_README = """\
# Confitt deck bundle

Generated {generated_at} from project "{project_name}" (id: {project_id}).

## Contents

- `deck.html` — standalone navigable HTML deck (open in any browser; no
  internet needed). Each slide is sandboxed in its own iframe; bottom
  navigator has prev / next / counter and keyboard arrows. Press `P` (or
  click the header button) to toggle presenter mode — a side panel with
  the current slide's speaker notes appears, alongside the slide.
- `slides/<NN>-<slug>.html` — each slide as its own HTML file, in order.
  Same content the navigable deck embeds via srcdoc.
- `SPEAKER_NOTES.md` — every slide's notes in plain markdown. Use this
  for offline review, copy-paste into a teleprompter, or printing.
- `metadata.json` — machine-readable export. Top-level keys:
    project          — name, year, audience_profile, dates_start/end
    slides[]         — id, position, title, notes, html_file (relative path)
    image_analyses[] — full Claude-vision extraction per photo:
                       raw_text, caption, bullets, layout,
                       visual_summary, chart_or_diagram, emphasis,
                       confidence_low_high, sha256 (content hash of the
                       source image — use it to look up the original on
                       your disk; the bundle deliberately does NOT
                       re-ship the source photos)
    artifacts[]      — every artifact row (photos, videos, audio) with
                       sha256, vfs_path, mime, byte_size

The schema mirrors the database rows. Reuse:
  - to bootstrap a new project from the same corpus without re-running
    OCR, load `image_analyses` and `artifacts` into the new project.
  - to diff with a future re-analysis (compare `raw_text` etc.).
  - to attach each analysis back to its source photo on your local
    disk, hash your local files and match against `sha256`.
"""


def _serialize_artifact(art: Artifact) -> dict[str, Any]:
    return {
        "id": str(art.id),
        "kind": art.kind,
        "mime": art.mime,
        "sha256": art.sha256,
        "byte_size": art.byte_size,
        "vfs_path": art.vfs_path,
        "source_jsonb": art.source_jsonb,
        "created_at": art.created_at.isoformat() if art.created_at else None,
    }


def _serialize_image_analysis(analysis: ImageAnalysis, source_sha256: str | None) -> dict[str, Any]:
    return {
        "id": str(analysis.id),
        "artifact_id": str(analysis.artifact_id),
        "run_id": str(analysis.run_id) if analysis.run_id else None,
        "attempt_number": analysis.attempt_number,
        "raw_text": analysis.raw_text,
        "caption": analysis.caption,
        "bullets": analysis.bullets,
        "layout": analysis.layout,
        "visual_summary": analysis.visual_summary,
        "chart_or_diagram": analysis.chart_or_diagram,
        "emphasis": analysis.emphasis,
        "confidence_low_high": analysis.confidence_low_high,
        "user_correction_hint": analysis.user_correction_hint,
        # Lookup key for the original photo on the user's local disk —
        # hash their files and match against this. We deliberately do NOT
        # re-ship the source images in the bundle.
        "sha256": source_sha256,
    }


_SLIDE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _slide_slug(title: str | None, fallback_index: int) -> str:
    """Slugify a slide title for use as a filename."""
    raw = title or f"slide-{fallback_index}"
    slug = _SLIDE_SLUG_RE.sub("-", raw).strip("-").lower() or f"slide-{fallback_index}"
    return slug[:80]


@router.get("/{project_id}/decks/export.zip", response_class=Response)
async def export_deck_bundle(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Return a zip bundle with deck + slides + metadata.

    The zip contains: a standalone navigable `deck.html`, each slide as
    its own HTML file under `slides/`, and a machine-readable
    `metadata.json` with full image analyses keyed by source artifact
    `sha256`. Source photos are NOT bundled — the user already has the
    originals on disk; they can rehydrate by hashing local files and
    matching against the sha256 in each analysis row.
    """
    project = await _require_project(session, project_id)

    slide_stmt = (
        select(DeckSlide)
        .where(DeckSlide.project_id == project_id)
        .order_by(DeckSlide.position.asc(), DeckSlide.created_at.asc())
    )
    slides = list((await session.execute(slide_stmt)).scalars().all())

    artifact_stmt = (
        select(Artifact)
        .where(Artifact.project_id == project_id)
        .order_by(Artifact.created_at.asc())
    )
    artifacts = list((await session.execute(artifact_stmt)).scalars().all())

    # Only the "current" analysis per artifact — the one with no superseded_by.
    analysis_stmt = (
        select(ImageAnalysis)
        .where(
            ImageAnalysis.project_id == project_id,
            ImageAnalysis.superseded_by.is_(None),
        )
        .order_by(ImageAnalysis.created_at.asc())
    )
    analyses = list((await session.execute(analysis_stmt)).scalars().all())
    artifact_by_id = {a.id: a for a in artifacts}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # README
        zf.writestr(
            "README.md",
            _README.format(
                generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
                project_name=project.name,
                project_id=str(project_id),
            ),
        )

        # Standalone deck.html
        rendered = [(s, _read_slide_html(s)) for s in slides]
        if rendered:
            zf.writestr("deck.html", _build_export_html(project.name, rendered))

        # Per-slide HTML files
        slide_records: list[dict[str, Any]] = []
        for i, (slide, body) in enumerate(rendered, start=1):
            slug = _slide_slug(slide.title, i)
            rel_path = f"slides/{i:02d}-{slug}.html"
            zf.writestr(rel_path, body)
            slide_records.append(
                {
                    "id": str(slide.id),
                    "position": slide.position,
                    "title": slide.title,
                    "notes": slide.notes,
                    "html_file": rel_path,
                    "created_at": slide.created_at.isoformat() if slide.created_at else None,
                    "updated_at": slide.updated_at.isoformat() if slide.updated_at else None,
                }
            )

        # Plain-markdown speaker notes — handy for offline review or print.
        if rendered:
            zf.writestr("SPEAKER_NOTES.md", _build_speaker_notes_md(project.name, rendered))

        # image_analyses (analyses only — source images are NOT bundled;
        # the user already has the originals on disk. Each analysis carries
        # the source artifact's sha256 so they can hash local files and
        # match them up).
        image_records: list[dict[str, Any]] = []
        for analysis in analyses:
            art = artifact_by_id.get(analysis.artifact_id)
            source_sha = art.sha256 if art is not None else None
            image_records.append(_serialize_image_analysis(analysis, source_sha))

        # metadata.json
        metadata = {
            "schema_version": 1,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "project": {
                "id": str(project.id),
                "name": project.name,
                "year": project.year,
                "dates_start": (project.dates_start.isoformat() if project.dates_start else None),
                "dates_end": project.dates_end.isoformat() if project.dates_end else None,
                "audience_profile": project.audience_profile,
                "created_at": (project.created_at.isoformat() if project.created_at else None),
            },
            "slides": slide_records,
            "image_analyses": image_records,
            "artifacts": [_serialize_artifact(a) for a in artifacts],
        }
        zf.writestr("metadata.json", json.dumps(metadata, indent=2, default=str))

    buf.seek(0)
    filename = f"{_safe_filename(project.name)}-bundle.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"content-disposition": f'attachment; filename="{filename}"'},
    )


# ─── Create / update / delete / reorder ─────────────────────────────────────


@router.post(
    "/{project_id}/slides",
    response_model=SlideResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_slide(
    project_id: UUID,
    payload: SlideCreateRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> SlideResponse:
    """Create a new slide. Writes the HTML file then the DB row.

    `position` is optional — omitting it appends at the end. Pass a float
    between two existing positions to insert (e.g. `1.5` between `1.0`
    and `2.0`).
    """
    await _require_project(session, project_id)
    slide_id = uuid4()
    vfs_path = _slide_vfs_path(project_id, slide_id)
    _vfs().write(vfs_path, payload.html_content.encode("utf-8"))

    position = payload.position
    if position is None:
        position = await _next_position(session, project_id)

    row = DeckSlide(
        id=slide_id,
        project_id=project_id,
        position=position,
        vfs_path=vfs_path,
        title=payload.title,
        notes=payload.notes,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return SlideResponse.model_validate(row)


@router.patch(
    "/{project_id}/slides/{slide_id}",
    response_model=SlideResponse,
)
async def update_slide(
    project_id: UUID,
    slide_id: UUID,
    payload: SlideUpdateRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> SlideResponse:
    """Patch any subset of {title, html_content, position, notes}.

    Field semantics: a key OMITTED from the request body is left
    untouched. A key set to JSON `null` is honored — for `notes` that
    clears the field; for the non-nullable fields (title, position,
    html_content) an explicit null is a 422 (rejecting it here is
    cleaner than relying on a downstream constraint error).
    `model_fields_set` distinguishes omitted-vs-null cleanly; the prior
    `is not None` checks couldn't, so a `notes: null` PATCH was
    silently dropped — UPDATE never ran, updated_at never advanced,
    optimistic clients flashed cleared then reverted.
    """
    slide = await _require_slide(session, project_id, slide_id)
    fields_set = payload.model_fields_set
    if "title" in fields_set:
        if payload.title is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="title cannot be null",
            )
        slide.title = payload.title
    if "notes" in fields_set:
        slide.notes = payload.notes  # explicit null clears the column
    if "position" in fields_set:
        if payload.position is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="position cannot be null",
            )
        slide.position = payload.position
    if "html_content" in fields_set:
        if payload.html_content is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="html_content cannot be null",
            )
        _vfs().write(slide.vfs_path, payload.html_content.encode("utf-8"))
    await session.commit()
    await session.refresh(slide)
    return SlideResponse.model_validate(slide)


@router.delete(
    "/{project_id}/slides/{slide_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_slide(
    project_id: UUID,
    slide_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """Delete a slide row and its HTML file (best-effort on the file)."""
    slide = await _require_slide(session, project_id, slide_id)
    vfs_path = slide.vfs_path
    await session.delete(slide)
    await session.commit()

    abs_path = Path(get_settings().vfs_root).expanduser().resolve() / vfs_path  # noqa: ASYNC240  # local-dev cleanup; trio isn't in the stack
    with contextlib.suppress(OSError):
        abs_path.unlink(missing_ok=True)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/slides/reorder",
    response_model=list[SlideResponse],
)
async def reorder_slides(
    project_id: UUID,
    payload: SlideReorderRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[SlideResponse]:
    """Bulk-reorder slides. Assigns position = 1.0, 2.0, … in the given order.

    The request must list every slide in the project; missing slides retain
    their old positions but get pushed to the end (>= len(list)+1).
    """
    await _require_project(session, project_id)
    stmt = select(DeckSlide).where(DeckSlide.project_id == project_id)
    all_slides = list((await session.execute(stmt)).scalars().all())
    by_id = {s.id: s for s in all_slides}

    requested_ids = list(payload.slide_ids)
    seen: set[UUID] = set()
    for new_position, slide_id in enumerate(requested_ids, start=1):
        slide = by_id.get(slide_id)
        if slide is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                detail=f"slide {slide_id} is not in project {project_id}",
            )
        slide.position = float(new_position)
        seen.add(slide_id)

    # Slides not in the request keep relative ordering but go past the end.
    leftover = [s for s in all_slides if s.id not in seen]
    leftover.sort(key=lambda s: s.position)
    for offset, slide in enumerate(leftover, start=len(requested_ids) + 1):
        slide.position = float(offset)

    await session.commit()

    # Re-query post-commit. The previous implementation re-used the
    # in-memory ORM instances directly, but `session.commit()` expires
    # all attributes — so `SlideResponse.model_validate(s)` triggered
    # a lazy reload of `updated_at` (and any other unloaded column)
    # outside the original greenlet context, raising MissingGreenlet.
    # A fresh SELECT loads everything eagerly in the current request's
    # async context.
    refreshed_stmt = (
        select(DeckSlide)
        .where(DeckSlide.project_id == project_id)
        .order_by(DeckSlide.position.asc())
    )
    refreshed = (await session.execute(refreshed_stmt)).scalars().all()
    return [SlideResponse.model_validate(s) for s in refreshed]
