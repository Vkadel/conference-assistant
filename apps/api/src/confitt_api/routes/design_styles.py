"""GET /api/design-styles — design-style catalog routes.

The agent's `apply_design_style` host tool calls into these endpoints
to load brand spec sheets at chat time. The UI can also hit them
directly for a picker (future). All filesystem-backed; no runtime
network calls.
"""

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from ..design_styles import get_style, list_styles

router = APIRouter(prefix="/api/design-styles", tags=["design-styles"])


class DesignStyleSummary(BaseModel):
    """One row in the catalog response — name + frontmatter blurb."""

    name: str
    description: str
    has_palette: bool
    has_typography: bool


@router.get("", response_model=list[DesignStyleSummary])
async def list_design_styles_route() -> list[DesignStyleSummary]:
    """Return every available design style (sorted by name).

    Empty list signals the catalog hasn't been synced. Run
    `make sync-design-styles` locally; in containers the Dockerfile
    bakes the directory at image build time.
    """
    return [
        DesignStyleSummary(
            name=s.name,
            description=s.description,
            has_palette=s.has_palette,
            has_typography=s.has_typography,
        )
        for s in list_styles()
    ]


@router.get("/{name}", response_class=Response)
async def get_design_style_route(name: str) -> Response:
    """Return the raw `DESIGN.md` for one style.

    The agent's `apply_design_style` tool reads this verbatim and uses
    the YAML-frontmatter color / typography tokens when generating
    slide HTML. Returns 404 (rather than empty) when the name doesn't
    match a catalog entry — the agent's tool surfaces that as a hint
    to call `list_design_styles` to see what's available.
    """
    content = get_style(name)
    if content is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"design style {name!r} not found in the catalog",
        )
    return Response(content=content, media_type="text/markdown; charset=utf-8")
