"""
Endpoint tests for /transcriptions.

ASR and LLM services are mocked so tests run offline without GPU/API.
"""

import io
from datetime import datetime
from unittest.mock import patch

import pytest

from tests.conftest import make_wav_bytes

MOCK_ASR_RESULT = {
    "text": "Olá, este é um teste de transcrição.",
    "language": "pt",
    "language_probability": 0.98,
    "duration": 5.0,
    "segments": [
        {
            "id": 0,
            "start": 0.0,
            "end": 5.0,
            "text": "Olá, este é um teste de transcrição.",
            "avg_logprob": -0.15,
            "no_speech_prob": 0.01,
        }
    ],
}

MOCK_SUMMARY = "**Tema Principal**\nTeste de transcrição.\n\n**Pontos-Chave**\n- Saudação inicial\n\n**Conclusões**\nNão identificadas."

# Patch targets (where they are *used*, not where they are *defined*)
_ASR_PATCH = "app.routers.transcriptions.transcribe_audio"
_LLM_PATCH = "app.routers.transcriptions.generate_summary"
_BG_PATCH = "app.routers.transcriptions._process_transcription"


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

class TestHealth:
    def test_health_ok(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


# ---------------------------------------------------------------------------
# GET /transcriptions — empty list
# ---------------------------------------------------------------------------

class TestListEmpty:
    def test_empty(self, client):
        r = client.get("/transcriptions")
        assert r.status_code == 200
        body = r.json()
        assert body["items"] == []
        assert body["total"] == 0
        assert body["page"] == 1
        assert body["total_pages"] == 1

    def test_pagination_defaults(self, client):
        r = client.get("/transcriptions")
        body = r.json()
        assert body["page_size"] == 10

    def test_invalid_page_zero(self, client):
        r = client.get("/transcriptions?page=0")
        assert r.status_code == 422

    def test_page_size_too_large(self, client):
        r = client.get("/transcriptions?page_size=999")
        assert r.status_code == 422


# ---------------------------------------------------------------------------
# POST /transcriptions
# ---------------------------------------------------------------------------

class TestCreateTranscription:
    def test_create_wav_returns_202(self, client):
        with patch(_BG_PATCH):
            r = client.post(
                "/transcriptions",
                files={"file": ("test.wav", io.BytesIO(make_wav_bytes()), "audio/wav")},
            )
        assert r.status_code == 202
        body = r.json()
        assert "id" in body
        assert body["status"] == "pending"
        assert body["filename"] == "test.wav"
        assert body["transcription_text"] is None
        assert body["summary"] is None

    def test_create_mp3(self, client):
        with patch(_BG_PATCH):
            r = client.post(
                "/transcriptions",
                files={"file": ("audio.mp3", b"fake-mp3-bytes", "audio/mpeg")},
            )
        assert r.status_code == 202

    def test_create_m4a(self, client):
        with patch(_BG_PATCH):
            r = client.post(
                "/transcriptions",
                files={"file": ("audio.m4a", b"fake-m4a-bytes", "audio/m4a")},
            )
        assert r.status_code == 202

    def test_invalid_extension_txt(self, client):
        r = client.post(
            "/transcriptions",
            files={"file": ("doc.txt", b"not audio", "text/plain")},
        )
        assert r.status_code == 400
        assert "suportado" in r.json()["detail"]

    def test_invalid_extension_pdf(self, client):
        r = client.post(
            "/transcriptions",
            files={"file": ("doc.pdf", b"%PDF", "application/pdf")},
        )
        assert r.status_code == 400

    def test_no_file_returns_422(self, client):
        r = client.post("/transcriptions")
        assert r.status_code == 422

    def test_response_has_timestamps(self, client):
        with patch(_BG_PATCH):
            r = client.post(
                "/transcriptions",
                files={"file": ("test.wav", io.BytesIO(make_wav_bytes()), "audio/wav")},
            )
        body = r.json()
        assert "created_at" in body
        assert "updated_at" in body


# ---------------------------------------------------------------------------
# GET /transcriptions/{id}
# ---------------------------------------------------------------------------

class TestGetTranscription:
    def _create(self, client) -> str:
        with patch(_BG_PATCH):
            r = client.post(
                "/transcriptions",
                files={"file": ("get_test.wav", io.BytesIO(make_wav_bytes()), "audio/wav")},
            )
        return r.json()["id"]

    def test_get_pending(self, client):
        tid = self._create(client)
        r = client.get(f"/transcriptions/{tid}")
        assert r.status_code == 200
        assert r.json()["id"] == tid
        assert r.json()["status"] == "pending"

    def test_get_not_found(self, client):
        r = client.get("/transcriptions/does-not-exist")
        assert r.status_code == 404

    def test_get_completed(self, client, db):
        from app.models import Transcription

        row = Transcription(
            id="completed-id",
            filename="completed.wav",
            file_path="/tmp/completed.wav",
            status="completed",
            transcription_text="Hello world",
            summary="A greeting",
            language="en",
            language_probability=0.99,
            duration=2.5,
            segments=[{"id": 0, "start": 0.0, "end": 2.5, "text": "Hello world", "avg_logprob": -0.1, "no_speech_prob": 0.01}],
        )
        db.add(row)
        db.commit()

        r = client.get("/transcriptions/completed-id")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "completed"
        assert body["transcription_text"] == "Hello world"
        assert body["summary"] == "A greeting"
        assert body["language"] == "en"
        assert len(body["segments"]) == 1

    def test_get_failed(self, client, db):
        from app.models import Transcription

        row = Transcription(
            id="failed-id",
            filename="bad.wav",
            file_path="/tmp/bad.wav",
            status="failed",
            error_message="ffmpeg decode error",
        )
        db.add(row)
        db.commit()

        r = client.get("/transcriptions/failed-id")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "failed"
        assert "ffmpeg" in body["error_message"]


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class TestPagination:
    def _seed(self, db, n: int):
        from app.models import Transcription

        for i in range(n):
            db.add(
                Transcription(
                    id=f"seed-{i:03d}",
                    filename=f"audio_{i}.wav",
                    file_path=f"/tmp/audio_{i}.wav",
                    status="completed",
                    created_at=datetime(2025, 1, i + 1),
                )
            )
        db.commit()

    def test_total_and_pages(self, client, db):
        self._seed(db, 25)
        r = client.get("/transcriptions?page=1&page_size=10")
        body = r.json()
        assert body["total"] == 25
        assert body["total_pages"] == 3
        assert len(body["items"]) == 10

    def test_last_page_partial(self, client, db):
        self._seed(db, 25)
        r = client.get("/transcriptions?page=3&page_size=10")
        body = r.json()
        assert len(body["items"]) == 5

    def test_page_beyond_total_returns_empty(self, client, db):
        self._seed(db, 5)
        r = client.get("/transcriptions?page=99&page_size=10")
        body = r.json()
        assert body["items"] == []
        assert body["total"] == 5

    def test_newest_first(self, client, db):
        self._seed(db, 3)
        r = client.get("/transcriptions?page_size=3")
        items = r.json()["items"]
        dates = [item["created_at"] for item in items]
        assert dates == sorted(dates, reverse=True)
