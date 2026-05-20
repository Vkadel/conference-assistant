"""Whisper transcription on the API side.

Mirrors `image_analysis.py`: the ETL middleware in apps/agent calls this
once per audio artifact at run start, persisting results to the artifact's
`source_jsonb.transcript` slot so re-runs and the orchestrator both read
from the same source of truth.

The transcribe-agent sub-agent (and `transcribe_audio` host tool) used to
own this logic. They're gone — the agent loop no longer pays tokens to
loop over audio paths.
"""

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langsmith import traceable

_WHISPER_MODEL_SIZE = "distil-large-v3"
_whisper_singleton: Any = None


def _get_whisper() -> Any:  # noqa: ANN401  # WhisperModel type isn't importable without deferred import
    """Lazy-load the WhisperModel singleton.

    First call downloads ~1.5 GB from HF Hub. CPU-only with int8 quant —
    Apple Silicon CPU achieves ~3-8x real-time.
    """
    global _whisper_singleton  # noqa: PLW0603
    if _whisper_singleton is None:
        from faster_whisper import (  # type: ignore[import-untyped]  # noqa: PLC0415
            WhisperModel,
        )

        _whisper_singleton = WhisperModel(
            _WHISPER_MODEL_SIZE,
            device="cpu",
            compute_type="int8",
        )
    return _whisper_singleton


@dataclass(frozen=True)
class _Segment:
    t_start: float
    t_end: float
    text: str


@dataclass(frozen=True)
class _TranscriptResult:
    segments: list[_Segment]
    language: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "segments": [
                {"t_start": s.t_start, "t_end": s.t_end, "text": s.text} for s in self.segments
            ],
            "language": self.language,
        }


def _run_whisper_sync(wav_bytes: bytes) -> _TranscriptResult:
    """Run faster-whisper.transcribe synchronously on a WAV byte blob."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        handle.write(wav_bytes)
        tmp_path = Path(handle.name)
    try:
        model = _get_whisper()
        segments, info = model.transcribe(str(tmp_path), beam_size=5)
        return _TranscriptResult(
            segments=[
                _Segment(t_start=float(s.start), t_end=float(s.end), text=s.text) for s in segments
            ],
            language=info.language,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def _read_vfs_bytes_sync(vfs_root: str | Path, vfs_path: str) -> bytes:
    """Resolve and read an audio file from the VFS (sync — call via to_thread)."""
    root = Path(vfs_root).expanduser().resolve()
    abs_path = (root / vfs_path).resolve()
    if not abs_path.is_relative_to(root):
        msg = f"path traversal attempt: {vfs_path!r}"
        raise ValueError(msg)
    return abs_path.read_bytes()


@traceable(run_type="tool", name="audio_transcription.transcribe_audio")
async def transcribe_audio(vfs_path: str) -> _TranscriptResult:
    """Transcribe a WAV file via faster-whisper.

    Args:
        vfs_path: Relative path under `CONFITT_VFS_ROOT`, typically
            ``dev-user/<project_id>/audio/<sha256>.wav``.

    Returns:
        `_TranscriptResult` with `segments` (each {t_start, t_end, text})
        and `language` (ISO-639-1 detected by Whisper).
    """
    from .config import get_settings  # noqa: PLC0415

    settings = get_settings()
    wav_bytes = await asyncio.to_thread(_read_vfs_bytes_sync, settings.vfs_root, vfs_path)
    return await asyncio.to_thread(_run_whisper_sync, wav_bytes)
