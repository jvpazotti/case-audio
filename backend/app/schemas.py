from pydantic import BaseModel, ConfigDict
from typing import Optional, List
from datetime import datetime


class SegmentSchema(BaseModel):
    id: int
    start: float
    end: float
    text: str
    avg_logprob: Optional[float] = None
    no_speech_prob: Optional[float] = None


class TranscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    status: str
    transcription_text: Optional[str] = None
    summary: Optional[str] = None
    language: Optional[str] = None
    language_probability: Optional[float] = None
    duration: Optional[float] = None
    segments: Optional[List[SegmentSchema]] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class TranscriptionList(BaseModel):
    items: List[TranscriptionResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
