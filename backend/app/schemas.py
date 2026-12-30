"""Contrats de sortie du module STT."""

from pydantic import BaseModel, Field


class TranscriptionSegment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str


class TranscriptionResult(BaseModel):
    text: str
    language: str
    language_probability: float = Field(ge=0, le=1)
    duration_seconds: float = Field(ge=0)
    segments: list[TranscriptionSegment]
    requires_review: bool = False
    warnings: list[str] = Field(default_factory=list)
    engine: str = "faster-whisper"
    model: str = "tiny"
