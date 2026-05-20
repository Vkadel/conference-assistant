"""Audio transcript request/response schemas."""

from pydantic import BaseModel, ConfigDict, Field


class TranscriptSegment(BaseModel):
    """One Whisper-aligned chunk of speech."""

    t_start: float = Field(description="Segment start in seconds.")
    t_end: float = Field(description="Segment end in seconds.")
    text: str = Field(description="Transcribed text for this segment.")

    model_config = ConfigDict(from_attributes=True)


class TranscriptResponse(BaseModel):
    """Whisper output for one audio artifact."""

    artifact_id: str
    segments: list[TranscriptSegment]
    language: str = Field(description="ISO-639-1 code Whisper detected.")

    model_config = ConfigDict(from_attributes=True)
