from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import TranscriptionResult, TranscriptionSegment
from app.transcription import TranscriptionBusyError, TranscriptionUnavailableError


class FakeService:
    def transcribe(self, path: Path, *, language, duration_seconds):
        assert path.is_file()
        assert path.stat().st_size > 0
        return TranscriptionResult(
            text="Bonjour, rendez-vous demain à 14h.", language="fr",
            language_probability=0.98, duration_seconds=duration_seconds,
            segments=[TranscriptionSegment(start=0, end=1, text="Bonjour, rendez-vous demain à 14h.")],
            model="tiny",
        )


def client(api_key="secret123", *, service=None, inspector=None):
    app = create_app(
        settings=Settings(api_key=api_key, max_upload_bytes=8, max_audio_seconds=5),
        service=service or FakeService(),
        inspector=inspector or (lambda path, **kwargs: 1.2),
    )
    return TestClient(app)


def test_health_no_model_download():
    r = client().get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_unauthorized_does_not_transcribe():
    r = client().post(
        "/api/v1/transcriptions",
        files={"file": ("a.wav", b"abc", "audio/wav")},
    )
    assert r.status_code == 401


def test_transcription_route_success_and_cleanup():
    r = client().post(
        "/api/v1/transcriptions",
        data={"language": "fr"},
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 200
    assert r.json()["language"] == "fr"
    assert r.json()["text"].startswith("Bonjour")


def test_upload_size_limit():
    r = client().post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"123456789", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 413


def test_bad_extension():
    r = client().post(
        "/api/v1/transcriptions",
        files={"file": ("evil.exe", b"abc", "application/octet-stream")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 415


def test_audio_corruption_reported():
    from app.audio_validation import AudioValidationError

    def broken(*_a, **_kw):
        raise AudioValidationError("Fichier audio illisible ou corrompu.")

    r = client(inspector=broken).post(
        "/api/v1/transcriptions",
        files={"file": ("invalid.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 422


def test_transcription_busy():
    class BusyService:
        def transcribe(self, *_a, **_kw):
            raise TranscriptionBusyError("Occupé")

    r = client(service=BusyService()).post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 429


def test_no_configured_key_is_disabled():
    r = client(api_key="").post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "anything"},
    )
    assert r.status_code == 503


def test_temp_file_deleted_after_success():
    seen = []

    class TrackingService:
        def transcribe(self, path, *, language, duration_seconds):
            seen.append(Path(path))
            return FakeService().transcribe(path, language=language, duration_seconds=duration_seconds)

    r = client(service=TrackingService()).post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 200
    assert seen and not seen[0].exists()


def test_temp_file_deleted_after_corruption():
    seen = []

    from app.audio_validation import AudioValidationError

    def bad_audio(path, *, max_duration_seconds):
        seen.append(Path(path))
        raise AudioValidationError("Données incorrectes")

    r = client(inspector=bad_audio).post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 422
    assert seen and not seen[0].exists()


def test_service_unavailable_reports_cleanly():
    class BrokenService:
        def transcribe(self, *_a, **_kw):
            raise TranscriptionUnavailableError("Module indisponible")

    r = client(service=BrokenService()).post(
        "/api/v1/transcriptions",
        files={"file": ("voice.wav", b"abc", "audio/wav")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 503
