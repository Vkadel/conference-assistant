"""HEIC ↔ JPEG conversion.

iPhone photos default to HEIC; Claude vision and Tesseract both want
JPEG/PNG. Convert at ingest so the rest of the pipeline only ever sees
JPEG.
"""

import io

import pillow_heif  # type: ignore[import-untyped]  # pillow-heif ships no stubs
from PIL import Image

# Register HEIF/HEIC opener globally so `Image.open(...)` handles them.
pillow_heif.register_heif_opener()


def heic_to_jpeg(heic_bytes: bytes, quality: int = 92) -> bytes:
    """Convert HEIC/HEIF bytes to JPEG bytes.

    Args:
        heic_bytes: Raw HEIC file contents.
        quality: JPEG encoder quality (1-95). 92 keeps slide text crisp.

    Returns:
        JPEG-encoded bytes suitable for upload to Claude vision.
    """
    with Image.open(io.BytesIO(heic_bytes)) as img:
        out = io.BytesIO()
        img.convert("RGB").save(out, format="JPEG", quality=quality, optimize=True)
        return out.getvalue()


def is_heic(mime: str, filename: str | None = None) -> bool:
    """Best-effort detection that a file is HEIC/HEIF."""
    if mime.lower() in {"image/heic", "image/heif"}:
        return True
    if filename is None:
        return False
    return filename.lower().endswith((".heic", ".heif"))
