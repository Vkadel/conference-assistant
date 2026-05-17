"""Host-side tools the agent calls.

PR2 ships one tool: `extract_text_from_image`. It reads an image from
the VFS, base64-encodes it, and calls Claude vision via the
`AnthropicProvider`. Returns a structured slide-OCR result.

Future tools (deck-export, evidence-checker, etc.) land alongside the
sub-agents that need them.
"""

import base64
from typing import Annotated, Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..config import get_settings
from ..llm import get_provider
from ..vfs import LocalVfsBackend


class SlideOcrResult(BaseModel):
    """Structured slide-OCR output from Claude vision."""

    raw_text: str = Field(description="Full text content of the slide, in reading order.")
    slide_title: str | None = Field(
        default=None,
        description="The slide's title, if one is visually distinct.",
    )
    bullets: list[str] = Field(
        default_factory=list,
        description="Top-level bullet points / list items as separate strings.",
    )
    confidence_low_high: bool = Field(
        description=(
            "True if the model has high confidence in the extraction; False if "
            "the image is blurry, low-contrast, partly cut off, or otherwise hard to read."
        ),
    )


_OCR_PROMPT = (
    "Extract the text content from this conference slide. Return:\n"
    "- raw_text: the slide's full text in reading order\n"
    "- slide_title: the title if visually distinct, else null\n"
    "- bullets: each top-level bullet as a separate string\n"
    "- confidence_low_high: true if confident, false if blurry / hard to read\n"
    "Stay faithful to what's on the slide — do not summarize, paraphrase, "
    "or invent content."
)


@tool
async def extract_text_from_image(
    vfs_path: Annotated[str, "Path of the slide image relative to CONFITT_VFS_ROOT."],
) -> dict[str, Any]:
    """Read a slide image from the VFS and extract its text via Claude vision.

    Args:
        vfs_path: Relative path under CONFITT_VFS_ROOT, e.g.
            ``dev-user/<project_id>/photos/<sha256>.jpg``.

    Returns:
        Dict matching `SlideOcrResult`: raw_text, slide_title, bullets,
        confidence_low_high.
    """
    settings = get_settings()
    vfs = LocalVfsBackend(settings.vfs_root)
    image_bytes = vfs.read(vfs_path)

    # Assume JPEG since the API layer normalizes everything to JPEG at ingest.
    b64 = base64.standard_b64encode(image_bytes).decode("ascii")

    provider = get_provider()
    llm = provider.build_chat_model().with_structured_output(SlideOcrResult)
    message = {
        "role": "user",
        "content": [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": b64,
                },
            },
            {"type": "text", "text": _OCR_PROMPT},
        ],
    }
    raw = await llm.ainvoke([message])
    # `with_structured_output(SlideOcrResult)` returns a `SlideOcrResult` at
    # runtime but the typed signature is `dict | BaseModel`; coerce explicitly.
    result = raw if isinstance(raw, SlideOcrResult) else SlideOcrResult.model_validate(raw)
    return result.model_dump()
