import json
import sys
import wave
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from alembic import command
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.config import Settings
from app.db import HistoryDatabase, migration_config, upgrade_database
from app.history_auth import create_user
from app.local_vault import dpapi, initialize_key
from app.main import create_app
from app.models import ConnectedSource, Message, ProcessingJob, VoiceRecording
from app.schemas import TranscriptionResult
from app.telegram import TelegramAPI, TelegramVoiceConnector
from app.telegram_history import TelegramHistory, TelegramHistoryError
from app.transcription import TranscriptionUnavailableError

PASSWORD = "local-history-test-pass"
TOKEN = "12345:test-only"
CHAT = 42


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "voices.sqlite3"
    key = Fernet.generate_key().decode("ascii")
    db = HistoryDatabase(path, key)
    upgrade_database(db)
    owner = create_user(db, "notetaker", PASSWORD)
    history = TelegramHistory(
        db, owner_id=owner, bot_id="12345", username="TestHistoryBot"
    )
    yield db, history, key
    db.engine.dispose()


@pytest.fixture
def audio_bytes():
    buffer = BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x07\x00" * 8000)
    return buffer.getvalue()


def telegram_message(chat_id=CHAT, **data):
    return {
        "chat": {"id": chat_id, "type": "private"},
        "from": {"id": chat_id, "is_bot": False},
        **data,
    }


def make_client(handler):
    return httpx.Client(
        base_url="https://api.telegram.org", transport=httpx.MockTransport(handler)
    )


def ok(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def make_connector(api, history, model, output=None):
    return TelegramVoiceConnector(
        TelegramAPI(TOKEN, api),
        Settings(),
        model,
        history=history,
        language="fr",
        output=output or (lambda _line: None),
    )


def test_telegram_voice_is_encrypted_and_retrievable_after_restart(
    archive, audio_bytes
):
    db, history, key = archive
    response = TranscriptionResult(
        text="Rendez-vous salle 27.",
        language="fr",
        language_probability=1,
        duration_seconds=1,
        segments=[],
    )
    model = Mock()
    model.transcribe.return_value = response
    calls = []
    history.pair(CHAT)
    vocal = {"file_id": "demo-voice", "duration": 1}

    def handler(request):
        method = request.url.path.rsplit("/", 1)[-1]
        calls.append(method)
        if method == "getUpdates":
            assert json.loads(request.content)["allowed_updates"] == ["message"]
            return ok(
                [
                    {
                        "update_id": 100,
                        "message": telegram_message(7, message_id=3, voice=vocal),
                    },
                    {
                        "update_id": 101,
                        "message": telegram_message(
                            message_id=3, voice=vocal, forward_origin={"type": "user"}
                        ),
                    },
                    {
                        "update_id": 102,
                        "message": telegram_message(
                            message_id=4, voice=vocal, date=1760000000
                        ),
                    },
                ]
            )
        if method == "getFile":
            return ok({"file_path": "voice/demo.oga"})
        assert method == "demo.oga"
        return httpx.Response(200, stream=httpx.ByteStream(audio_bytes))

    with make_client(handler) as api:
        make_connector(api, history, model).poll_once()
    assert calls == ["getUpdates", "getFile", "demo.oga"]
    assert model.transcribe.call_count == 1

    with db.sessions() as session:
        recording = session.scalar(select(VoiceRecording))
        message = session.get(Message, recording.message_id)
        assert (
            recording.audio_ciphertext != audio_bytes
            and b"salle 27" not in message.content_ciphertext
        )
        assert db.decrypt_bytes(recording.audio_ciphertext) == audio_bytes
        assert message.received_at.timestamp() == 1760000000
        message_id = message.id

    reopened = HistoryDatabase(db.path, key)
    try:
        restarted = TelegramHistory(
            reopened, owner_id=history.owner_id, bot_id="12345", username="RenamedBot"
        )
        assert restarted.chat_id() == CHAT
        calls.clear()
        with make_client(handler) as api:
            make_connector(api, restarted, model).poll_once()
        assert calls == ["getUpdates"]
        assert model.transcribe.call_count == 1

        create_user(reopened, "other-owner", PASSWORD)
        with TestClient(create_app(history_database=reopened)) as client:

            def headers(username):
                login = client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": PASSWORD},
                )
                return {"Authorization": "Bearer " + login.json()["access_token"]}

            mine = headers("notetaker")
            data = client.get(f"/api/v1/messages/{message_id}", headers=mine).json()
            assert data["content"] == response.text
            assert data["voice"]["transcribed_at"]
            url = data["voice"]["download_url"]
            result = client.get(url, headers=mine)
            assert result.content == audio_bytes
            assert result.headers["content-type"] == "audio/wav"
            assert result.headers["cache-control"] == "no-store"
            assert client.get(url, headers=headers("other-owner")).status_code == 404
            assert client.get(url).status_code == 401
    finally:
        reopened.engine.dispose()


def test_recording_survives_transcription_failure_and_resumes_offline(
    archive, audio_bytes
):
    db, history, key = archive
    history.pair(CHAT)
    broken = Mock()
    broken.transcribe.side_effect = TranscriptionUnavailableError("modèle indisponible")

    def handler(request):
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "getUpdates":
            return ok(
                [
                    {
                        "update_id": 100,
                        "message": telegram_message(
                            message_id=8, voice={"file_id": "voice"}
                        ),
                    }
                ]
            )
        if method == "getFile":
            return ok({"file_path": "voice/recording.oga"})
        return httpx.Response(200, stream=httpx.ByteStream(audio_bytes))

    with make_client(handler) as api, pytest.raises(TranscriptionUnavailableError):
        make_connector(api, history, broken).poll_once()
    pending = history.next_pending(CHAT)
    assert pending is not None
    with db.sessions() as session:
        assert session.get(Message, pending.message_id).content_state == "missing"

    reopened = HistoryDatabase(db.path, key)
    try:
        restored = TelegramHistory(
            reopened,
            owner_id=history.owner_id,
            bot_id="12345",
            username="TestHistoryBot",
        )
        model = Mock()
        model.transcribe.side_effect = lambda audio, **_: (
            TranscriptionResult(
                text="Reprise après arrêt.",
                language="fr",
                language_probability=1,
                duration_seconds=1,
                segments=[],
            )
            if audio.read() == audio_bytes
            else pytest.fail("Données audio différentes")
        )

        def exhausted(request):
            assert request.url.path.endswith("/getUpdates")
            assert restored.next_pending(CHAT) is None
            raise KeyboardInterrupt

        with make_client(exhausted) as api, pytest.raises(KeyboardInterrupt):
            make_connector(api, restored, model).run()
        with reopened.sessions() as session:
            message = session.get(Message, pending.message_id)
            assert (
                reopened.decrypt(message.content_ciphertext) == "Reprise après arrêt."
            )
            assert (
                session.scalar(
                    select(ProcessingJob).where(ProcessingJob.message_id == message.id)
                )
                is not None
            )
    finally:
        reopened.engine.dispose()


def test_bot_cannot_be_claimed_by_another_account_and_unpair_survives(archive):
    db, history, _ = archive
    other = create_user(db, "someone-else", PASSWORD)
    with pytest.raises(TelegramHistoryError, match="autre compte"):
        TelegramHistory(db, owner_id=other, bot_id="12345", username="SameBot")
    history.pair(CHAT)
    with pytest.raises(TelegramHistoryError, match="autre chat"):
        history.pair(101)
    history.unpair(CHAT)
    assert (
        TelegramHistory(
            db, owner_id=history.owner_id, bot_id="12345", username="SameBot"
        ).chat_id()
        is None
    )


def test_upgrade_preserves_messages_created_before_audio_history(tmp_path):
    db = HistoryDatabase(
        tmp_path / "legacy.sqlite3", Fernet.generate_key().decode("ascii")
    )
    config = migration_config(db.engine)
    try:
        command.upgrade(config, "0001")
        assert "voice_recordings" not in inspect(db.engine).get_table_names()
        owner = create_user(db, "legacy-owner", PASSWORD)
        message_id = uuid4().hex
        with db.sessions.begin() as session:
            source_id = session.scalar(
                select(ConnectedSource.id).where(ConnectedSource.user_id == owner)
            )
            session.execute(
                text(
                    """INSERT INTO messages
                    (id, user_id, source_id, remote_id, kind, content_state,
                     content_ciphertext, priority, received_at, created_at)
                    VALUES (:id, :owner, :source, 'legacy', 'text', 'content_available',
                            :content, 'review', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"""
                ),
                {
                    "id": message_id,
                    "owner": owner,
                    "source": source_id,
                    "content": db.encrypt("Archive précédente."),
                },
            )
            session.execute(
                text(
                    """INSERT INTO audit_events
                    (id, user_id, action, resource_id, created_at)
                    VALUES (:id, :owner, 'message.priority', :message, CURRENT_TIMESTAMP)"""
                ),
                {"id": uuid4().hex, "owner": owner, "message": message_id},
            )
        upgrade_database(db)
        with db.sessions() as session:
            message = session.get(Message, message_id)
            assert db.decrypt(message.content_ciphertext) == "Archive précédente."
            assert message.priority == "review"
            assert message.priority_manual is True
            assert session.scalar(select(VoiceRecording)) is None
    finally:
        db.engine.dispose()


@pytest.mark.skipif(sys.platform != "win32", reason="Coffre local Windows uniquement")
def test_windows_protected_key_keeps_same_value_after_reopen(tmp_path):
    path = tmp_path / "wrapped-key.dpapi"
    initialize_key(path)
    encrypted = path.read_bytes()
    recovered = dpapi(encrypted, decrypt=True)
    assert encrypted != recovered
    initialize_key(path)
    assert dpapi(path.read_bytes(), decrypt=True) == recovered
