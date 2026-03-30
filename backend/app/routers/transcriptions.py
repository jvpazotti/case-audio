import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal, get_db
from ..models import Transcription
from ..schemas import TranscriptionList, TranscriptionResponse
from ..services.asr_service import transcribe_audio
from ..services.llm_service import generate_summary

router = APIRouter(prefix="/transcriptions", tags=["transcriptions"])
logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm", ".mp4"}


def _validate_file(file: UploadFile) -> None:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Formato '{ext}' não suportado. "
                f"Formatos aceitos: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )


def _process_transcription(transcription_id: str, file_path: str) -> None:
    """
    Background task: run ASR → generate summary → update DB row.

    Uses its own DB session (cannot reuse the request session after the
    response has been sent).
    """
    db: Session = SessionLocal()
    try:
        row = db.query(Transcription).filter(Transcription.id == transcription_id).first()
        if row is None:
            logger.error("Transcription %s not found in DB", transcription_id)
            return

        row.status = "processing"
        row.updated_at = datetime.utcnow()
        db.commit()
        logger.info("Transcription %s → processing", transcription_id)

        result = transcribe_audio(file_path)

        logger.info("Transcription %s → generating summary", transcription_id)
        summary = generate_summary(result["text"])

        row.transcription_text = result["text"]
        row.summary = summary
        row.language = result.get("language")
        row.language_probability = result.get("language_probability")
        row.duration = result.get("duration")
        row.segments = result.get("segments", [])
        row.status = "completed"
        row.updated_at = datetime.utcnow()
        db.commit()
        logger.info("Transcription %s → completed", transcription_id)

    except Exception as exc:
        logger.exception("Transcription %s failed: %s", transcription_id, exc)
        try:
            row = db.query(Transcription).filter(Transcription.id == transcription_id).first()
            if row:
                row.status = "failed"
                row.error_message = str(exc)
                row.updated_at = datetime.utcnow()
                db.commit()
        except Exception:
            logger.exception("Could not persist failure status for %s", transcription_id)
    finally:
        db.close()


@router.post("", status_code=202, response_model=TranscriptionResponse)
async def create_transcription(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> Transcription:
    """
    Upload an audio file and initiate transcription.

    Returns HTTP 202 Accepted with the newly created transcription record
    (status=pending). Poll `GET /transcriptions/{id}` for results.
    """
    _validate_file(file)

    # Guard against huge files before buffering
    file.file.seek(0, 2)
    size_bytes = file.file.tell()
    file.file.seek(0)
    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    if size_bytes > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Arquivo muito grande ({size_bytes / 1024 / 1024:.1f} MB). Máximo: {settings.MAX_FILE_SIZE_MB} MB.",
        )

    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)

    transcription_id = str(uuid.uuid4())
    ext = Path(file.filename or "audio").suffix.lower()
    dest = upload_dir / f"{transcription_id}{ext}"

    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    logger.info(
        "Saved %s → %s (%.1f KB)",
        file.filename,
        dest,
        size_bytes / 1024,
    )

    row = Transcription(
        id=transcription_id,
        filename=file.filename or dest.name,
        file_path=str(dest),
        status="pending",
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    background_tasks.add_task(_process_transcription, transcription_id, str(dest))

    return row


@router.get("/{transcription_id}", response_model=TranscriptionResponse)
def get_transcription(transcription_id: str, db: Session = Depends(get_db)) -> Transcription:
    """Return a single transcription by ID."""
    row = db.query(Transcription).filter(Transcription.id == transcription_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Transcrição não encontrada.")
    return row


@router.get("", response_model=TranscriptionList)
def list_transcriptions(
    page: int = Query(1, ge=1, description="Número da página (começa em 1)"),
    page_size: int = Query(10, ge=1, le=100, description="Itens por página"),
    db: Session = Depends(get_db),
) -> dict:
    """List all transcriptions ordered by creation date (newest first)."""
    query = db.query(Transcription).order_by(Transcription.created_at.desc())
    total = query.count()
    total_pages = max(1, (total + page_size - 1) // page_size)
    items = query.offset((page - 1) * page_size).limit(page_size).all()

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }
