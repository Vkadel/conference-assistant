"""Audio extraction from video files via ffmpeg.

Uses `imageio-ffmpeg` so we don't depend on a system-wide ffmpeg install.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import Any

import imageio_ffmpeg  # type: ignore[import-untyped]  # imageio-ffmpeg ships no stubs
from langsmith import traceable


def _extract_audio_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    """Strip raw video bytes from LangSmith inputs; keep only the byte length."""
    return {"byte_size_in": len(inputs.get("video_bytes", b""))}


@traceable(
    run_type="tool",
    name="ingest.extract_audio_to_wav",
    process_inputs=_extract_audio_inputs,
)
def extract_audio_to_wav(video_bytes: bytes) -> bytes:
    """Run ffmpeg over `video_bytes`; return 16 kHz mono WAV bytes.

    16 kHz mono is what Whisper expects; transcribing at higher rates is
    wasted work since the model resamples internally.
    """
    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()

    with tempfile.NamedTemporaryFile(suffix=".video", delete=False) as in_handle:
        in_handle.write(video_bytes)
        in_path = Path(in_handle.name)
    out_path = in_path.with_suffix(".wav")

    try:
        subprocess.run(  # noqa: S603  # ffmpeg_bin is from imageio-ffmpeg, not user input
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(in_path),
                "-vn",  # no video
                "-ar",
                "16000",  # 16 kHz
                "-ac",
                "1",  # mono
                "-f",
                "wav",
                str(out_path),
            ],
            check=True,
            capture_output=True,
        )
        return out_path.read_bytes()
    finally:
        in_path.unlink(missing_ok=True)
        out_path.unlink(missing_ok=True)


_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


def is_video(mime: str, filename: str | None = None) -> bool:
    """Best-effort detection that a file is video (vs photo / audio)."""
    if mime.lower().startswith("video/"):
        return True
    if filename is None:
        return False
    return Path(filename).suffix.lower() in _VIDEO_EXTS
