"""Tests multicanaux : pipeline unifié, WhatsApp/Telegram/Gmail/LinkedIn et API statut/contrôle."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.audio_validation import AudioInfo
from app.classification_worker import process_history
from app.config import Settings
from app.connectors import apply_late_text, record_source_error
from app.db import HistoryDatabase, upgrade_database
from app.gmail_history import GmailAccount, connect_account
from app.gmail_oauth import (
    DesktopClient,
    GmailAuthRequired,
    GmailWebOAuthService,
    OAuthTokens,
    WebOAuthClient,
)
from app.history import HistoryRepository
from app.history_auth import create_user
from app.main import create_app
from app.models import (
    Attachment,
    Classification,
    ConnectedSource,
    Message,
    ProcessingJob,
    VoiceRecording,
)
from app.schemas import TranscriptionResult
from app.telegram import TelegramVoiceConnector
from app.telegram_history import TelegramHistory
from app.whatsapp import WhatsAppError, WhatsAppSettings, fetch_business_media
from app.whatsapp_api import create_webhook_app

PASSWORD = "local-multichannel-test"


def _wa_config(owner: str = "multi-owner") -> WhatsAppSettings:
    return WhatsAppSettings(
        owner=owner,
        business_id="100200300",
        phone_id="400500600",
        app_secret="super-secret-wa-app-key-1234",
        verify_token="verify-token-secret-1234",
        graph_version="v21.0",
        media_token="meta-media-token-fixture",
    )


def _sign_wa(raw: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_whatsapp_signed_events_pipeline_late_text_and_expired_media(tmp_path):
    db = HistoryDatabase(tmp_path / "wa_pipe.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "multi-owner", PASSWORD)
        cfg = _wa_config("multi-owner")
        webhook_app = create_webhook_app(db, cfg)

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": cfg.business_id,
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "metadata": {"phone_number_id": cfg.phone_id},
                                "messages": [
                                    {
                                        "id": "wamid.text01",
                                        "from": "212600000001",
                                        "timestamp": "1766220000",
                                        "type": "text",
                                        "text": {
                                            "body": "Urgent : merci d'envoyer le rapport avant demain 10h."
                                        },
                                    },
                                    {
                                        "id": "wamid.audio01",
                                        "from": "212600000001",
                                        "timestamp": "1766220060",
                                        "type": "audio",
                                        "audio": {
                                            "id": "99887766",
                                            "mime_type": "audio/ogg",
                                        },
                                    },
                                    {
                                        "id": "wamid.doc01",
                                        "from": "212600000002",
                                        "timestamp": "1766220120",
                                        "type": "document",
                                        "document": {
                                            "id": "55443322",
                                            "mime_type": "application/pdf",
                                            "filename": "contrat.pdf",
                                            "caption": "Contrat à relire",
                                        },
                                    },
                                    {
                                        "id": "wamid.img01",
                                        "from": "212600000002",
                                        "timestamp": "1766220180",
                                        "type": "image",
                                        "image": {
                                            "id": "11223344",
                                            "mime_type": "image/jpeg",
                                        },
                                    },
                                ],
                            },
                        }
                    ],
                }
            ],
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"X-Hub-Signature-256": _sign_wa(raw, cfg.app_secret)}

        with TestClient(webhook_app) as client:
            # Replay same signed payload twice -> idempotent, zero duplicate messages or jobs
            assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers=headers).status_code == 200
            assert client.post("/api/v1/webhooks/whatsapp", content=raw, headers=headers).status_code == 200

        with db.sessions() as s:
            msgs = {
                m.remote_id: m
                for m in s.scalars(select(Message).where(Message.user_id == owner)).all()
            }
            assert set(msgs) == {
                "wamid.text01",
                "wamid.audio01",
                "wamid.doc01",
                "wamid.img01",
            }
            extract_jobs = s.scalars(
                select(ProcessingJob).where(
                    ProcessingJob.user_id == owner,
                    ProcessingJob.kind == "extract_media",
                )
            ).all()
            assert len(extract_jobs) == 3  # audio, document, image

        # Run classification: audio (voice + missing) MUST NOT be classified yet; text/doc/img are classified
        counts = process_history(db, owner)
        assert sum(counts.values()) == 3
        with db.sessions() as s:
            audio_cls = s.scalars(
                select(Classification).where(
                    Classification.message_id == msgs["wamid.audio01"].id
                )
            ).all()
            assert audio_cls == []

        # Set manual priority on doc01 -> must NOT be overwritten when late text arrives
        repo = HistoryRepository(db, owner)
        repo.set_priority(msgs["wamid.doc01"].id, "P3")

        # Late text arrives for audio01 (transcription) AND doc01 (PDF extraction)
        assert apply_late_text(
            db,
            owner,
            msgs["wamid.audio01"].id,
            "Urgent : réunion confirmée demain matin, merci de répondre rapidement.",
            language="fr",
        )
        assert apply_late_text(
            db,
            owner,
            msgs["wamid.doc01"].id,
            "Urgent : merci de signer ce contrat immédiatement.",
        )

        # Re-run classification: both get classified, zero duplicate jobs, manual P3 preserved on doc01!
        recounts = process_history(db, owner)
        assert sum(recounts.values()) == 2
        with db.sessions() as s:
            jobs_doc = s.scalars(
                select(ProcessingJob).where(
                    ProcessingJob.message_id == msgs["wamid.doc01"].id,
                    ProcessingJob.kind == "classify_message",
                )
            ).all()
            assert len(jobs_doc) == 1 and jobs_doc[0].state == "done"
        assert repo.message(msgs["wamid.doc01"].id).priority == "P3"
        assert len(repo.message(msgs["wamid.audio01"].id).classifications) == 1

        # Expired media at Meta Graph (404) raises clean WhatsAppError(404)
        with httpx.Client(
            transport=httpx.MockTransport(lambda _req: httpx.Response(404))
        ) as http:
            with pytest.raises(WhatsAppError) as exc:
                fetch_business_media(http, cfg, "99887766")
            assert exc.value.status == 404
    finally:
        db.engine.dispose()


def test_telegram_paired_bot_text_media_and_pending_voice_not_final(tmp_path):
    db = HistoryDatabase(tmp_path / "tg_multi.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "tg-owner", PASSWORD)
        history = TelegramHistory(
            db, owner_id=owner, bot_id="777000", username="smartnotify_test_bot"
        )
        connector = TelegramVoiceConnector(
            api=None,  # type: ignore[arg-type]
            settings=Settings(api_key="test"),
            whisper=None,  # type: ignore[arg-type]
            history=history,
            output=lambda _msg: None,
        )
        connector.start_pairing()
        token_cmd = connector._pairing_message

        # Pair private chat 4242
        connector._handle_message(
            {
                "chat": {"id": 4242, "type": "private"},
                "from": {"id": 4242, "is_bot": False},
                "text": token_cmd,
            }
        )
        assert history.chat_id() == 4242

        # Reject third-party chat, group chat, and forwarded message
        for rejected in (
            {
                "message_id": 10,
                "date": 1766220000,
                "chat": {"id": 9999, "type": "private"},
                "from": {"id": 9999, "is_bot": False},
                "text": "Intrus",
            },
            {
                "message_id": 11,
                "date": 1766220001,
                "chat": {"id": -1001, "type": "group"},
                "from": {"id": 4242, "is_bot": False},
                "text": "Groupe",
            },
            {
                "message_id": 12,
                "date": 1766220002,
                "chat": {"id": 4242, "type": "private"},
                "from": {"id": 4242, "is_bot": False},
                "forward_origin": {"type": "user"},
                "text": "Transféré",
            },
        ):
            connector._handle_message(rejected)

        # Accept authorized text & document from paired private chat 4242
        connector._handle_message(
            {
                "message_id": 20,
                "date": 1766220100,
                "chat": {"id": 4242, "type": "private"},
                "from": {"id": 4242, "is_bot": False},
                "text": "Merci de préparer la présentation pour demain 9h.",
            }
        )
        connector._handle_message(
            {
                "message_id": 21,
                "date": 1766220110,
                "chat": {"id": 4242, "type": "private"},
                "from": {"id": 4242, "is_bot": False},
                "document": {
                    "file_id": "BQACAgQAAxkBAA",
                    "file_name": "note.pdf",
                    "mime_type": "application/pdf",
                    "file_size": 2048,
                },
                "caption": "Document important",
            }
        )

        # Save a pending voice note (not transcribed yet) -> must NOT be classified before finish()
        rec = history.save(
            4242,
            22,
            received_at=datetime(2026, 12, 16, 10, 0, tzinfo=UTC),
            audio=b"OggS-fake-bytes",
            info=AudioInfo(media_type="audio/ogg", duration_seconds=4.5),
        )
        assert process_history(db, owner)  # classifies text + doc, skips pending voice
        with db.sessions() as s:
            assert s.scalar(select(func.count()).select_from(Message)) == 3
            assert s.scalar(select(func.count()).select_from(Attachment)) == 1
            assert (
                s.scalars(
                    select(Classification).where(
                        Classification.message_id == rec.message_id
                    )
                ).all()
                == []
            )
            assert (
                s.scalar(
                    select(VoiceRecording.transcribed_at).where(
                        VoiceRecording.id == rec.id
                    )
                )
                is None
            )

        # Finish voice transcription -> automatically requeues and classifies!
        history.finish(
            4242,
            rec.id,
            TranscriptionResult(
                text="Urgent, rappelle le client aujourd'hui.",
                language="fr",
                language_probability=0.95,
                duration_seconds=4.5,
                model="tiny",
                requires_review=False,
                warnings=[],
                segments=[],
            ),
        )
        assert sum(process_history(db, owner).values()) == 1
        with db.sessions() as s:
            assert (
                len(
                    s.scalars(
                        select(Classification).where(
                            Classification.message_id == rec.message_id
                        )
                    ).all()
                )
                == 1
            )
    finally:
        db.engine.dispose()


def test_gmail_web_oauth_service_pkce_state_and_errors():
    # Reject non-HTTPS public redirect URI
    with pytest.raises(ValueError):
        WebOAuthClient(
            "demo.apps.googleusercontent.com",
            "secret-123",
            "http://example.com/oauth2callback",
        )

    client = WebOAuthClient(
        "demo.apps.googleusercontent.com",
        "secret-123",
        "https://app.smartnotify.example/oauth2callback",
    )
    service = GmailWebOAuthService(client, ttl_seconds=120)
    auth = service.start(login_hint="owner@example.com")
    qs = parse_qs(urlsplit(auth.authorize_url).query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["state"] == [auth.state]
    assert qs["login_hint"] == ["owner@example.com"]

    def token_endpoint(request: httpx.Request) -> httpx.Response:
        body = parse_qs(request.content.decode("utf-8"))
        assert body["code"] == ["auth-code-123"]
        assert body["code_verifier"] == [auth.code_verifier]
        return httpx.Response(
            200,
            json={
                "access_token": "web-access-tok",
                "refresh_token": "web-refresh-tok",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/gmail.readonly",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(token_endpoint)) as http:
        with pytest.raises(GmailAuthRequired, match="state"):
            service.complete(
                http,
                callback_url="https://app.smartnotify.example/oauth2callback?state=wrong&code=auth-code-123",
                auth=auth,
            )
        tokens = service.complete(
            http,
            callback_url=f"https://app.smartnotify.example/oauth2callback?state={auth.state}&code=auth-code-123",
            auth=auth,
        )
        assert tokens.access_token == "web-access-tok"
        assert tokens.refresh_token == "web-refresh-tok"


def test_connector_status_and_lifecycle_api_with_ownership_isolation(tmp_path):
    db = HistoryDatabase(tmp_path / "status_api.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "status-owner", PASSWORD)
        create_user(db, "status-other", PASSWORD)
        account = GmailAccount(
            "owner@example.com",
            DesktopClient("test.apps.googleusercontent.com", "test"),
            OAuthTokens("access", "refresh", 2**31 - 1),
        )
        gmail_id = connect_account(db, owner, account)
        with db.sessions.begin() as s:
            gmail_src = s.get(ConnectedSource, gmail_id)
            s.add(
                ConnectedSource(
                    user_id=owner,
                    kind="linkedin_notification",
                    account_ref=gmail_src.account_ref,
                    label_ciphertext=db.encrypt("LinkedIn via Gmail"),
                    enabled=True,
                )
            )

        record_source_error(db, owner, gmail_id, "Quota temporaire Gmail (429)")

        with TestClient(create_app(history_database=db)) as client:
            def login_as(username: str) -> dict[str, str]:
                r = client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": PASSWORD},
                )
                return {"Authorization": f"Bearer {r.json()['access_token']}"}

            h_owner = login_as("status-owner")
            h_other = login_as("status-other")

            statuses = client.get("/api/v1/sources/status", headers=h_owner).json()
            by_id = {item["id"]: item for item in statuses}
            assert by_id[gmail_id]["status"] == "degraded"
            assert by_id[gmail_id]["last_error"] == "Quota temporaire Gmail (429)"
            assert by_id[gmail_id]["capabilities"]["can_send_confirmed"] is True

            # Ownership isolation: other user gets 404 on status, pause, resume, revoke
            for method, suffix in (
                ("get", "/status"),
                ("post", "/pause"),
                ("post", "/resume"),
                ("post", "/revoke"),
            ):
                resp = getattr(client, method)(
                    f"/api/v1/sources/{gmail_id}{suffix}", headers=h_other
                )
                assert resp.status_code == 404

            # Pause & resume
            paused = client.post(
                f"/api/v1/sources/{gmail_id}/pause", headers=h_owner
            ).json()
            assert paused["status"] == "paused" and paused["enabled"] is False
            resumed = client.post(
                f"/api/v1/sources/{gmail_id}/resume", headers=h_owner
            ).json()
            assert resumed["enabled"] is True

            # Revoke clears Gmail OAuth and disables companion LinkedIn source
            revoked = client.post(
                f"/api/v1/sources/{gmail_id}/revoke", headers=h_owner
            ).json()
            assert revoked["status"] == "auth_required" and revoked["enabled"] is False

            # Cannot resume Gmail after revocation until re-authorized
            assert (
                client.post(
                    f"/api/v1/sources/{gmail_id}/resume", headers=h_owner
                ).status_code
                == 409
            )
            after = {
                item["kind"]: item
                for item in client.get("/api/v1/sources/status", headers=h_owner).json()
            }
            assert after["linkedin_notification"]["enabled"] is False
            assert after["linkedin_notification"]["status"] == "auth_required"
    finally:
        db.engine.dispose()
