"""
ASR Service — faster-whisper wrapper.

faster-whisper uses CTranslate2 under the hood, making it 2-4x faster than
the original OpenAI Whisper while using less memory. It runs fully locally
(no API key, no internet required after model download) and natively returns:
  - Language detection + probability (bonus feature)
  - Per-segment timestamps with start/end times (bonus feature)
  - Per-segment avg_logprob as a confidence proxy (bonus feature)

The WhisperModel is loaded once at module level and protected by a threading.Lock
so concurrent background tasks don't race over the same model instance.
"""

import logging
import threading
from pathlib import Path

from faster_whisper import WhisperModel

from ..config import settings

logger = logging.getLogger(__name__)

_model: WhisperModel | None = None
_model_lock = threading.Lock()


def _get_model() -> WhisperModel:
    global _model
    if _model is None:
        logger.info("Loading Whisper model: %s", settings.WHISPER_MODEL)
        _model = WhisperModel(
            settings.WHISPER_MODEL,
            device="cpu",
            compute_type="int8",
        )
        logger.info("Whisper model loaded")
    return _model


def transcribe_audio(file_path: str) -> dict:
    """
    Transcribe an audio file and return structured results.

    Returns:
        {
            "text": str,                        — full concatenated transcript
            "language": str,                    — ISO 639-1 code, e.g. "pt"
            "language_probability": float,      — 0.0–1.0
            "duration": float,                  — seconds
            "segments": [                       — timestamp + confidence data
                {
                    "id": int,
                    "start": float,
                    "end": float,
                    "text": str,
                    "avg_logprob": float,        — higher (closer to 0) = more confident
                    "no_speech_prob": float,     — closer to 1 = likely silence/noise
                }
            ]
        }
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {file_path}")

    logger.info("Starting transcription: %s", path.name)

    with _model_lock:
        model = _get_model()
        segments_iter, info = model.transcribe(
            str(path),
            beam_size=5,
            vad_filter=True,   # strips leading/trailing silence
            vad_parameters={"min_silence_duration_ms": 500},
        )

        segments = []
        full_text_parts = []

        for seg in segments_iter:
            segments.append(
                {
                    "id": seg.id,
                    "start": round(seg.start, 2),
                    "end": round(seg.end, 2),
                    "text": seg.text.strip(),
                    "avg_logprob": round(seg.avg_logprob, 4) if seg.avg_logprob is not None else None,
                    "no_speech_prob": round(seg.no_speech_prob, 4) if seg.no_speech_prob is not None else None,
                }
            )
            full_text_parts.append(seg.text)

    full_text = " ".join(part.strip() for part in full_text_parts if part.strip())

    logger.info(
        "Transcription complete — language=%s (%.0f%%), duration=%.1fs, segments=%d",
        info.language,
        info.language_probability * 100,
        info.duration,
        len(segments),
    )

    return {
        "text": full_text,
        "language": info.language,
        "language_probability": round(info.language_probability, 4),
        "duration": round(info.duration, 2),
        "segments": segments,
    }
