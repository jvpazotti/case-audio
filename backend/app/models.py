import uuid
from datetime import datetime

from sqlalchemy import Column, String, Text, Float, JSON, DateTime

from .database import Base


class Transcription(Base):
    __tablename__ = "transcriptions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)

    # Status lifecycle: pending -> processing -> completed | failed
    status = Column(String(20), nullable=False, default="pending")

    transcription_text = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)
    language = Column(String(10), nullable=True)
    language_probability = Column(Float, nullable=True)
    duration = Column(Float, nullable=True)

    # JSON list of segment dicts: {id, start, end, text, avg_logprob, no_speech_prob}
    segments = Column(JSON, nullable=True)

    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
