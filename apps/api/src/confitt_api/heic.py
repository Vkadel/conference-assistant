"""Image normalization at ingest.

Every photo that lands in the VFS passes through `normalize_to_jpeg`:
HEIC and PNG are converted, EXIF rotation is baked into pixels, and the
longest edge is bounded so the result fits inside Claude vision's
5 MiB base64 cap. Downstream consumers (`analyze_image`, evidence
checker, replay) can therefore assume "everything in `photos/` is an
upright, ≤1568-px-edge JPEG."
"""

import io
from typing import Any

import pillow_heif  # type: ignore[import-untyped]  # pillow-heif ships no stubs
from langsmith import traceable
from PIL import Image, ImageOps

# Register HEIF/HEIC opener globally so `Image.open(...)` handles them.
pillow_heif.register_heif_opener()

# Claude vision downsamples to ≤1568 px on the longest edge internally.
# Sending more wastes bytes and tokens, and a base64-encoded payload
# above 5 MiB is rejected outright. 1568 px at q=85 lands well under cap.
_MAX_EDGE = 1568
_JPEG_QUALITY = 85


def _normalize_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    """Strip raw bytes from LangSmith inputs; keep only the byte length."""
    return {
        "byte_size_in": len(inputs.get("raw_bytes", b"")),
        "max_edge": inputs.get("max_edge"),
        "quality": inputs.get("quality"),
    }


@traceable(run_type="tool", name="ingest.normalize_to_jpeg", process_inputs=_normalize_inputs)
def normalize_to_jpeg(
    raw_bytes: bytes,
    *,
    max_edge: int = _MAX_EDGE,
    quality: int = _JPEG_QUALITY,
) -> bytes:
    """Return a JPEG bounded by `max_edge` on its longest edge.

    Accepts any Pillow-decodable format (JPEG, PNG, HEIC, …). EXIF
    Orientation is applied to pixels so the model sees the image upright
    even when the encoder forgot to bake rotation in.

    Args:
        raw_bytes: Source image bytes in any Pillow-decodable format.
        max_edge: Maximum length of the longest edge in pixels.
        quality: JPEG encoder quality (1-95).

    Returns:
        JPEG bytes, RGB, EXIF-oriented, ≤ max_edge on the longest edge.
    """
    with Image.open(io.BytesIO(raw_bytes)) as img:
        # Apply EXIF Orientation to pixels — iPhone JPEGs commonly carry
        # Orientation=6 (90° CW) that the model would otherwise see rotated.
        oriented = ImageOps.exif_transpose(img) or img
        rgb = oriented.convert("RGB")
        if max(rgb.size) > max_edge:
            rgb.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        rgb.save(out, format="JPEG", quality=quality, optimize=True)
        return out.getvalue()


def is_heic(mime: str, filename: str | None = None) -> bool:
    """Best-effort detection that a file is HEIC/HEIF."""
    if mime.lower() in {"image/heic", "image/heif"}:
        return True
    if filename is None:
        return False
    return filename.lower().endswith((".heic", ".heif"))
