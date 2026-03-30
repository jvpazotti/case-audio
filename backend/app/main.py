import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import Base, SessionLocal, engine
from .models import Transcription
from .routers import transcriptions

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


def _recover_stuck_rows() -> None:
    """
    On startup, any transcription still in 'processing' state means the server
    restarted mid-task. Mark them as failed so clients are not stuck polling.
    """
    db = SessionLocal()
    try:
        stuck = (
            db.query(Transcription)
            .filter(Transcription.status == "processing")
            .all()
        )
        if stuck:
            logger.warning("Found %d stuck 'processing' transcription(s) — marking as failed", len(stuck))
            for row in stuck:
                row.status = "failed"
                row.error_message = "Servidor reiniciado durante o processamento."
                row.updated_at = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def _ensure_db_dir() -> None:
    """Create the directory for the SQLite file if it doesn't exist yet."""
    url = settings.DATABASE_URL
    if not url.startswith("sqlite"):
        return
    # sqlite:///./data/transcriptions.db  →  ./data/transcriptions.db
    # sqlite:////abs/path/transcriptions.db  →  /abs/path/transcriptions.db
    db_path = url.split("///", 1)[-1]
    db_dir = Path(db_path).parent
    if db_dir and str(db_dir) != ".":
        db_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Ensured DB directory exists: %s", db_dir)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Audio Transcription API")
    _ensure_db_dir()
    Base.metadata.create_all(bind=engine)
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    _recover_stuck_rows()
    logger.info("Upload dir: %s | DB: %s | Whisper model: %s",
                settings.UPLOAD_DIR, settings.DATABASE_URL, settings.WHISPER_MODEL)
    yield
    logger.info("Shutting down Audio Transcription API")


app = FastAPI(
    title="Audio Transcription API",
    description=(
        "Recebe arquivos de áudio, transcreve com faster-whisper (Whisper local) "
        "e gera resumos automáticos com Claude (Anthropic)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(transcriptions.router)


@app.get("/health", tags=["health"])
def health() -> dict:
    """Liveness check."""
    return {"status": "ok", "version": "1.0.0"}
