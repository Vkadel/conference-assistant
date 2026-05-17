"""Unit tests for the ffmpeg audio extraction helper."""

import io
import subprocess
import wave

import imageio_ffmpeg  # type: ignore[import-untyped]
from confitt_api.audio import extract_audio_to_wav, is_video


def _make_tiny_mp4() -> bytes:
    """Build a 1-second silent MP4 via ffmpeg lavfi for the test."""
    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    out_path = "/tmp/confitt-test-tiny.mp4"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:r=1",
            "-t",
            "1",
            "-vcodec",
            "libx264",
            "-acodec",
            "aac",
            out_path,
        ],
        check=True,
        capture_output=True,
    )
    with open(out_path, "rb") as f:
        return f.read()


def test_extract_audio_to_wav_returns_riff_wav() -> None:
    mp4 = _make_tiny_mp4()
    wav = extract_audio_to_wav(mp4)
    # WAV magic bytes: "RIFF...WAVE"
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"

    # Re-parse to confirm: 16 kHz mono.
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 16000


def test_is_video_by_mime() -> None:
    assert is_video("video/mp4") is True
    assert is_video("video/quicktime") is True
    assert is_video("image/jpeg") is False


def test_is_video_by_filename() -> None:
    assert is_video("application/octet-stream", "talk.mp4") is True
    assert is_video("application/octet-stream", "talk.mov") is True
    assert is_video("application/octet-stream", "slide.jpg") is False
