"""Unit tests for HEIC → JPEG conversion."""

import io

from confitt_api.heic import heic_to_jpeg, is_heic
from PIL import Image


def _sample_heic_bytes() -> bytes:
    """Build a tiny in-memory HEIC by encoding a 4x4 RGB image via pillow-heif."""
    import pillow_heif  # noqa: PLC0415  # only needed in this fixture

    img = Image.new("RGB", (4, 4), color=(120, 60, 200))
    out = io.BytesIO()
    pillow_heif.from_pillow(img).save(out, format="HEIF", quality=90)
    return out.getvalue()


def test_heic_to_jpeg_returns_jpeg_bytes() -> None:
    heic = _sample_heic_bytes()
    jpeg = heic_to_jpeg(heic)
    # JPEG magic bytes
    assert jpeg.startswith(b"\xff\xd8\xff")

    # Reopen with PIL to confirm it's a valid JPEG.
    with Image.open(io.BytesIO(jpeg)) as img:
        assert img.format == "JPEG"
        assert img.size == (4, 4)


def test_is_heic_by_mime() -> None:
    assert is_heic("image/heic") is True
    assert is_heic("image/heif") is True
    assert is_heic("image/jpeg") is False


def test_is_heic_by_filename() -> None:
    assert is_heic("application/octet-stream", "IMG_1234.HEIC") is True
    assert is_heic("application/octet-stream", "photo.heif") is True
    assert is_heic("application/octet-stream", "photo.jpg") is False
