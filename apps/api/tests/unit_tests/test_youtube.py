"""Unit tests for the YouTube URL parser + Data API helper."""

import pytest
from confitt_api.youtube import (
    YouTubeUrlError,
    extract_video_id,
    stub_metadata,
)


def test_extract_video_id_from_standard_watch_url() -> None:
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_extract_video_id_from_youtu_be_short_url() -> None:
    assert extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_extract_video_id_from_shorts_url() -> None:
    assert extract_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_extract_video_id_from_embed_url() -> None:
    assert extract_video_id("https://www.youtube.com/embed/dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_extract_video_id_ignores_trailing_query() -> None:
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s") == "dQw4w9WgXcQ"


def test_extract_video_id_rejects_non_youtube() -> None:
    with pytest.raises(YouTubeUrlError):
        extract_video_id("https://vimeo.com/12345")
    with pytest.raises(YouTubeUrlError):
        extract_video_id("https://example.com/youtube.com/watch?v=xxx")


def test_extract_video_id_rejects_short_id() -> None:
    """YouTube video IDs are exactly 11 chars."""
    with pytest.raises(YouTubeUrlError):
        extract_video_id("https://www.youtube.com/watch?v=short")


def test_stub_metadata_records_provenance() -> None:
    meta = stub_metadata("dQw4w9WgXcQ")
    assert meta["provider"] == "youtube"
    assert meta["video_id"] == "dQw4w9WgXcQ"
    assert "youtube.com" in meta["original_url"]
