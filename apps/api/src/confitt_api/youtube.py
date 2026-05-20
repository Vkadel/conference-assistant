"""YouTube ingest — yt-dlp for audio, Data API v3 for metadata.

# noqa context: yt-dlp downloads against YouTube's published terms. For the
# prototype (single user, personal validation of talks the author would
# otherwise watch), this is the same legal posture as ripping audio from a
# video you can play. A production launch will need either (a) the official
# Data API + conference-organizer permission, or (b) integration restricted
# to channels that publish manual captions and using `--write-sub`.
"""

import re
from pathlib import Path
from typing import Any

import httpx
from langsmith import traceable

# Accepts standard watch URLs, youtu.be short links, shorts/, and embed/.
_YOUTUBE_VIDEO_ID_RE = re.compile(
    r"^https?://"
    r"(?:(?:www\.|m\.)?youtube\.com/(?:watch\?v=|shorts/|embed/)|youtu\.be/)"
    r"([0-9A-Za-z_-]{11})"
    r"(?:[?&].*)?$",
)


class YouTubeUrlError(ValueError):
    """Raised when a URL is not a parseable YouTube link."""


def extract_video_id(url: str) -> str:
    """Return the 11-char YouTube video id from `url`, or raise."""
    match = _YOUTUBE_VIDEO_ID_RE.match(url.strip())
    if match is None:
        msg = f"not a YouTube URL: {url!r}"
        raise YouTubeUrlError(msg)
    return match.group(1)


@traceable(run_type="tool", name="ingest.youtube_download_audio")
def download_audio(url: str, output_dir: Path) -> Path:
    """Download the best audio track of `url` into `output_dir` as WAV.

    Returns the path to the resulting `.wav` file.
    """
    import yt_dlp  # type: ignore[import-untyped]  # noqa: PLC0415  # yt-dlp ships no stubs

    video_id = extract_video_id(url)
    output_template = str(output_dir / f"{video_id}.%(ext)s")

    ydl_opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "192",
            }
        ],
        "postprocessor_args": ["-ar", "16000", "-ac", "1"],
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)

    wav_path = output_dir / f"{video_id}.wav"
    if not wav_path.exists():
        msg = f"yt-dlp wrote no .wav for {url!r}"
        raise RuntimeError(msg)
    return wav_path


async def fetch_video_metadata(video_id: str, api_key: str) -> dict[str, Any] | None:
    """Call YouTube Data API v3 `videos.list` for `video_id`.

    Returns the snippet+contentDetails dict or None on any failure / not-found.
    Never raises; metadata enrichment is best-effort.
    """
    url = (
        "https://www.googleapis.com/youtube/v3/videos"
        f"?part=snippet,contentDetails&id={video_id}&key={api_key}"
    )
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url)
            if not response.is_success:
                return None
            items = response.json().get("items") or []
            if not items:
                return None
            item = items[0]
            snippet = item.get("snippet") or {}
            content_details = item.get("contentDetails") or {}
            return {
                "provider": "youtube",
                "video_id": video_id,
                "title": snippet.get("title"),
                "channel": snippet.get("channelTitle"),
                "published_at": snippet.get("publishedAt"),
                "duration": content_details.get("duration"),
                "original_url": f"https://www.youtube.com/watch?v={video_id}",
            }
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def stub_metadata(video_id: str) -> dict[str, Any]:
    """Minimal provenance row when no API key is configured."""
    return {
        "provider": "youtube",
        "video_id": video_id,
        "original_url": f"https://www.youtube.com/watch?v={video_id}",
    }
