"""
Pytest fixtures.

Strategy:
  - Create ONE shared in-memory SQLite engine (StaticPool) and patch it
    directly into app.database so the lifespan, SessionLocal, and every
    request handler all hit the same database.
  - Override the FastAPI `get_db` dependency to use the test session.
  - ASR and LLM services are patched at the module boundary in each test,
    so tests run offline and instantly.

Why StaticPool?
  SQLite's sqlite:///:memory: creates a brand-new empty database for EVERY
  new connection. Without StaticPool, create_all() writes to connection A
  while the test session opens connection B — which is a different, empty
  database with no tables. StaticPool forces all connections from the same
  engine to reuse a single underlying connection, so every access shares
  the same in-memory database.
"""

import io
import os
import struct

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Set env vars BEFORE importing app modules so pydantic-settings picks them up.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("UPLOAD_DIR", "/tmp/test_transcription_uploads")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")
os.environ.setdefault("WHISPER_MODEL", "base")

import app.database as _db_module  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

# Single shared in-memory engine — StaticPool ensures all connections reuse
# the same SQLite database so create_all() and test sessions see the same tables.
_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(autocommit=False, autoflush=False, bind=_engine)

# Patch app.database so the lifespan's create_all() and SessionLocal()
# (used by _recover_stuck_rows) also target the test engine.
_db_module.engine = _engine
_db_module.SessionLocal = _TestSession


@pytest.fixture(autouse=True)
def _fresh_db():
    """Recreate all tables before every test, drop afterwards."""
    Base.metadata.create_all(bind=_engine)
    yield
    Base.metadata.drop_all(bind=_engine)


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(db):
    def _override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_wav_bytes(sample_rate: int = 16000, duration_ms: int = 100) -> bytes:
    """Return a minimal valid WAV file as bytes."""
    num_samples = sample_rate * duration_ms // 1000
    data_size = num_samples * 2  # 16-bit mono
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,          # chunk size
        1,           # PCM
        1,           # mono
        sample_rate,
        sample_rate * 2,  # byte rate
        2,           # block align
        16,          # bits per sample
        b"data",
        data_size,
    )
    return header + bytes(data_size)


@pytest.fixture
def wav_file() -> io.BytesIO:
    return io.BytesIO(make_wav_bytes())
