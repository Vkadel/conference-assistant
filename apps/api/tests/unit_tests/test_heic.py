"""Unit tests for ingest image normalization."""

import io

from confitt_api.heic import is_heic, normalize_to_jpeg
from PIL import Image


def _sample_heic_bytes(size: tuple[int, int] = (4, 4)) -> bytes:
    """Build an in-memory HEIC by encoding an RGB image via pillow-heif."""
    import pillow_heif  # noqa: PLC0415  # only needed in this fixture

    img = Image.new("RGB", size, color=(120, 60, 200))
    out = io.BytesIO()
    pillow_heif.from_pillow(img).save(out, format="HEIF", quality=90)
    return out.getvalue()


def _jpeg_bytes(size: tuple[int, int], color: tuple[int, int, int] = (200, 80, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color=color).save(out, format="JPEG", quality=95)
    return out.getvalue()


def _png_bytes(size: tuple[int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, color=(10, 200, 90, 200)).save(out, format="PNG")
    return out.getvalue()


def test_normalize_heic_returns_jpeg_bytes() -> None:
    heic = _sample_heic_bytes()
    jpeg = normalize_to_jpeg(heic)
    assert jpeg.startswith(b"\xff\xd8\xff")
    with Image.open(io.BytesIO(jpeg)) as img:
        assert img.format == "JPEG"
        assert img.size == (4, 4)


def test_normalize_png_returns_jpeg_bytes() -> None:
    """PNGs are re-encoded to JPEG so `photos/` holds a single format."""
    png = _png_bytes((10, 10))
    jpeg = normalize_to_jpeg(png)
    with Image.open(io.BytesIO(jpeg)) as img:
        assert img.format == "JPEG"
        assert img.mode == "RGB"
        assert img.size == (10, 10)


def test_normalize_downscales_oversize() -> None:
    """A 4000x3000 photo lands at 1568x1176 — under Anthropic's 5 MiB cap."""
    src = _jpeg_bytes((4000, 3000))
    out = normalize_to_jpeg(src)
    with Image.open(io.BytesIO(out)) as img:
        assert max(img.size) == 1568
        # Aspect ratio preserved (4:3 ⇒ 1568:1176).
        assert img.size == (1568, 1176)
    # Anthropic rejects base64 payloads > 5 MiB ⇒ raw must be ≤ 3.93 MiB.
    assert len(out) < 3_900_000


def test_normalize_preserves_small_dimensions() -> None:
    """An already-small image is re-encoded but not upscaled."""
    src = _jpeg_bytes((800, 600))
    out = normalize_to_jpeg(src)
    with Image.open(io.BytesIO(out)) as img:
        assert img.size == (800, 600)


def test_normalize_bakes_in_exif_rotation() -> None:
    """EXIF Orientation=6 (90° CW) is applied so the model sees upright pixels."""
    # Build a 200x100 landscape image whose EXIF claims it should be rotated
    # to portrait. After normalization the bytes should be 100x200.
    landscape = Image.new("RGB", (200, 100), color=(0, 0, 0))
    buf = io.BytesIO()
    exif = landscape.getexif()
    exif[274] = 6  # tag 274 = Orientation, value 6 = rotate 90° CW
    landscape.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)

    out = normalize_to_jpeg(buf.getvalue())
    with Image.open(io.BytesIO(out)) as img:
        assert img.size == (100, 200)


def test_is_heic_by_mime() -> None:
    assert is_heic("image/heic") is True
    assert is_heic("image/heif") is True
    assert is_heic("image/jpeg") is False


def test_is_heic_by_filename() -> None:
    assert is_heic("application/octet-stream", "IMG_1234.HEIC") is True
    assert is_heic("application/octet-stream", "photo.heif") is True
    assert is_heic("application/octet-stream", "photo.jpg") is False
