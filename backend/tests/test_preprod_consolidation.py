"""Pre-production consolidation tests: prod guard, MFA login/replay, retention, Web OAuth, supervisor, VAPID, Cloud HTTP."""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path
from time import time

import httpx
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.classification import local_classifier
from app.db import HistoryDatabase, upgrade_database
from app.gmail_oauth import GMAIL_SCOPE, WebOAuthClient
from app.gmail_reminder_sync import (
    HttpCloudSyncTransport,
    SyncPermanentError,
    SyncTemporaryError,
)
from app.history import HistoryRepository
from app.history_auth import create_user
from app.main import create_app
from app.models import (
    Attachment,
    AttachmentExtraction,
    ConnectedSource,
    Message,
    Task,
    utcnow,
)
from app.security_hardening import _totp_at, enforce_retention
from app.web_push import (
    VapidPushTransport,
    default_push_transport,
    deliver_due_push_reminders,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import supervisor as supervisor_script


def _make_db(tmp_path: Path) -> HistoryDatabase:
    db = HistoryDatabase(tmp_path / "preprod.sqlite3", Fernet.generate_key().decode())
    upgrade_database(db)
    return db


def _auth_headers(client: TestClient, username: str, password: str, totp: str | None = None) -> dict[str, str]:
    payload = {"username": username, "password": password}
    if totp is not None:
        payload["totp_code"] = totp
    resp = client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_production_guard_enforced_in_create_app(tmp_path: Path, monkeypatch) -> None:
    db = _make_db(tmp_path)
    monkeypatch.setenv("SMARTNOTIFY_ENV", "production")
    monkeypatch.delenv("SMARTNOTIFY_DATA_KEYS", raising=False)
    monkeypatch.delenv("SMARTNOTIFY_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SMARTNOTIFY_DATA_KEYS"):
        create_app(history_database=db)

    monkeypatch.setenv("SMARTNOTIFY_DATA_KEYS", Fernet.generate_key().decode())
    monkeypatch.setenv("SMARTNOTIFY_API_KEY", "prod-secret-key-at-least-32-chars-long")
    with pytest.raises(RuntimeError, match="démo"):
        create_app(history_database=db, demo_mode=True)

    app = create_app(history_database=db, demo_mode=False)
    client = TestClient(app)
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "no-referrer"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["cache-control"] == "no-store"
    assert client.get("/docs").status_code == 404
    db.engine.dispose()


def test_mfa_enforced_at_login_with_replay_and_single_use_recovery(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    create_user(db, "alice", "StrongPass!2026#Alice")
    client = TestClient(create_app(history_database=db))

    headers = _auth_headers(client, "alice", "StrongPass!2026#Alice")
    enrolled = client.post("/api/v1/auth/mfa/enroll", headers=headers)
    assert enrolled.status_code == 200
    secret = enrolled.json()["secret"]
    recovery = enrolled.json()["recovery_codes"]

    step = int(time() // 30)
    code = _totp_at(secret, step)
    assert client.post("/api/v1/auth/mfa/verify", json={"code": code}, headers=headers).status_code == 200

    # Login without MFA code must be refused.
    assert client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice"}).status_code == 401
    # Login with invalid MFA code must be refused.
    assert client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice", "totp_code": "000000"}).status_code == 401

    # Valid TOTP login succeeds once...
    ok = client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice", "totp_code": code})
    assert ok.status_code == 200

    # ...replaying the exact same TOTP code in the same 30s window is blocked!
    replay = client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice", "totp_code": code})
    assert replay.status_code == 401

    # Single-use recovery code works once, then fails on replay.
    rec_ok = client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice", "totp_code": recovery[0]})
    assert rec_ok.status_code == 200
    rec_replay = client.post("/api/v1/auth/login", json={"username": "alice", "password": "StrongPass!2026#Alice", "totp_code": recovery[0]})
    assert rec_replay.status_code == 401
    db.engine.dispose()


def test_retention_worker_deletes_expired_only(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    uid = create_user(db, "retuser", "StrongPass!2026#Ret")
    client = TestClient(create_app(history_database=db))
    headers = _auth_headers(client, "retuser", "StrongPass!2026#Ret")
    assert client.patch(
        "/api/v1/privacy/retention",
        json={"raw_days": 10, "normalized_days": 30, "attachment_days": 7},
        headers=headers,
    ).status_code == 200

    now = utcnow()
    with db.sessions.begin() as session:
        src = session.scalar(select(ConnectedSource).where(ConnectedSource.user_id == uid))
        old_msg = Message(
            user_id=uid,
            source_id=src.id,
            remote_id="old-1",
            kind="text",
            content_ciphertext=db.encrypt("Ancien message expiré"),
            content_state="content_available",
            received_at=now - timedelta(days=45),
        )
        fresh_msg = Message(
            user_id=uid,
            source_id=src.id,
            remote_id="fresh-1",
            kind="text",
            content_ciphertext=db.encrypt("Message récent à garder"),
            content_state="content_available",
            received_at=now - timedelta(days=2),
        )
        session.add_all([old_msg, fresh_msg])
        session.flush()
        old_att = Attachment(
            user_id=uid,
            message_id=fresh_msg.id,
            media_type="application/pdf",
            size_bytes=12,
            blob_ciphertext=db.encrypt_bytes(b"%PDF-1.4"),
            content_sha256="a" * 64,
            created_at=now - timedelta(days=15),
        )
        session.add(old_att)
        session.flush()
        session.add(
            AttachmentExtraction(
                user_id=uid,
                attachment_id=old_att.id,
                message_id=fresh_msg.id,
                content_sha256="a" * 64,
                extractor_version="extract-v1",
                modality="pdf",
                state="extracted",
            )
        )

    res = client.post("/api/v1/privacy/retention/enforce", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["messages_deleted"] == 1
    assert body["attachments_cleared"] == 1
    # Second run is idempotent.
    assert enforce_retention(db, uid)["messages_deleted"] == 0

    with db.sessions() as session:
        remaining = session.scalars(select(Message.remote_id).where(Message.user_id == uid)).all()
        assert remaining == ["fresh-1"]
    db.engine.dispose()


def test_gmail_web_oauth_routes_pkce_state_and_single_use(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    create_user(db, "oauthu", "StrongPass!2026#OAuth")
    app = create_app(history_database=db)
    web_client = WebOAuthClient(
        client_id="12345-test.apps.googleusercontent.com",
        client_secret="fake-client-secret-not-real",
        redirect_uri="https://app.example.com/oauth2callback",
    )

    def fake_google(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "tok-access-1",
                    "refresh_token": "tok-refresh-1",
                    "expires_in": 3600,
                    "scope": GMAIL_SCOPE,
                },
            )
        if request.url.path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": "alice@example.com"})
        return httpx.Response(404)

    app.state.gmail_web_oauth = web_client
    app.state.gmail_web_oauth_http = httpx.Client(transport=httpx.MockTransport(fake_google))
    client = TestClient(app)
    headers = _auth_headers(client, "oauthu", "StrongPass!2026#OAuth")

    started = client.post("/api/v1/sources/gmail/connect", json={"purpose": "read"}, headers=headers)
    assert started.status_code == 200
    data = started.json()
    assert data["scopes"] == [GMAIL_SCOPE]
    assert "code_challenge_method=S256" in data["authorize_url"]

    # Callback with valid state succeeds.
    cb = client.post(
        "/api/v1/sources/gmail/callback",
        json={
            "state": data["state"],
            "callback_url": f"https://app.example.com/oauth2callback?code=authcode123&state={data['state']}",
        },
        headers=headers,
    )
    assert cb.status_code == 200, cb.text
    assert cb.json()["email"] == "alice@example.com"
    assert cb.json()["purpose"] == "read"

    # Replaying the exact same state must be refused (single-use).
    replay = client.post(
        "/api/v1/sources/gmail/callback",
        json={
            "state": data["state"],
            "callback_url": f"https://app.example.com/oauth2callback?code=authcode123&state={data['state']}",
        },
        headers=headers,
    )
    assert replay.status_code == 409
    db.engine.dispose()


def test_supervisor_runs_multichannel_tasks_and_classifier_has_attachment_feature(tmp_path: Path) -> None:
    # Verify piece_1 is now learned in the TF-IDF vocabulary.
    words_vec = local_classifier().pipeline.named_steps["featureunion"].transformer_list[0][1]
    assert "piece_1" in words_vec.vocabulary_

    db = _make_db(tmp_path)
    uid = create_user(db, "supuser", "StrongPass!2026#Sup")
    with db.sessions.begin() as session:
        src = session.scalar(select(ConnectedSource).where(ConnectedSource.user_id == uid))
        session.add(
            Message(
                user_id=uid,
                source_id=src.id,
                remote_id="manual-deadline-1",
                kind="text",
                subject_ciphertext=db.encrypt("Rapport PFE"),
                content_ciphertext=db.encrypt("Merci de rendre le rapport avant le 28 décembre 2027 à 17h00."),
                content_state="content_available",
                received_at=utcnow(),
            )
        )

    report = supervisor_script.run_cycle(db, uid)
    assert report["multichannel_tasks"] >= 1
    with db.sessions() as session:
        tasks = session.scalars(select(Task).where(Task.user_id == uid)).all()
        assert len(tasks) >= 1
    db.engine.dispose()


def test_vapid_push_and_http_cloud_sync_transports(tmp_path: Path) -> None:
    # Disabled by default -> SimulatedPushTransport.
    assert default_push_transport().__class__.__name__ == "SimulatedPushTransport"

    # Generate ephemeral EC P-256 key for VAPID JWT test.
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    captured: list[httpx.Request] = []

    def push_handler(req: httpx.Request) -> httpx.Response:
        captured.append(req)
        return httpx.Response(201 if len(captured) == 1 else 410)

    transport = VapidPushTransport(
        vapid_public_key="BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U",
        vapid_private_key_pem=priv_pem,
        subject="mailto:security@example.com",
        http=httpx.Client(transport=httpx.MockTransport(push_handler)),
    )
    assert transport.send("https://updates.push.services.mozilla.com/wpush/v2/abc", {"secret": "never-sent"}) == "accepted"
    assert captured[0].headers["authorization"].startswith("vapid t=")
    assert captured[0].content == b""  # Zero private bytes over third-party push relay!
    assert transport.send("https://updates.push.services.mozilla.com/wpush/v2/abc", {}) == "expired"

    # HttpCloudSyncTransport validation & ACK parsing.
    with pytest.raises(ValueError):
        HttpCloudSyncTransport(endpoint_url="http://localhost:8000/sync", bearer_token="a" * 24)

    def cloud_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        if body["mutation"]["operation"] == "fail_perm":
            return httpx.Response(401)
        if body["mutation"]["operation"] == "fail_temp":
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={"stable_id": body["mutation"]["stable_id"], "version": 2, "status": "acked", "applied": True},
        )

    cloud = HttpCloudSyncTransport(
        endpoint_url="https://script.google.com/macros/s/fake-deployment/exec",
        bearer_token="cloud-sync-token-secret-2026",
        http=httpx.Client(transport=httpx.MockTransport(cloud_handler)),
    )
    ack = cloud.push_mutation("u1", "s1", {"stable_id": "rem-1", "version": 2, "operation": "upsert", "delivery_key": "rem-1:v2"})
    assert ack.applied is True and ack.version == 2
    with pytest.raises(SyncPermanentError):
        cloud.push_mutation("u1", "s1", {"stable_id": "rem-1", "version": 2, "operation": "fail_perm"})
    with pytest.raises(SyncTemporaryError):
        cloud.push_mutation("u1", "s1", {"stable_id": "rem-1", "version": 2, "operation": "fail_temp"})

    # Keep deliver_due_push_reminders exercised with real VapidPushTransport mock.
    db = _make_db(tmp_path)
    uid = create_user(db, "pushu", "StrongPass!2026#Push")
    assert deliver_due_push_reminders(db, uid, transport=transport) == {}
    _ = HistoryRepository(db, uid)
    db.engine.dispose()


def test_async_draft_job_queue_and_deploy_preflight(tmp_path: Path) -> None:
    import preflight_deploy

    from app.assistant_service import process_draft_jobs

    ok, errors = preflight_deploy.run_preflight()
    assert ok is True, errors
    gen = preflight_deploy.generate_secrets()
    assert len(gen["SMARTNOTIFY_DATA_KEYS"]) >= 44
    assert len(gen["SMARTNOTIFY_API_KEY"]) >= 32
    assert "BEGIN PRIVATE KEY" in gen["SMARTNOTIFY_VAPID_PRIVATE_KEY_PEM"]

    db = _make_db(tmp_path)
    uid = create_user(db, "draftu", "StrongPass!2026#Draft")
    with db.sessions.begin() as session:
        src = session.scalar(select(ConnectedSource).where(ConnectedSource.user_id == uid))
        msg = Message(
            user_id=uid,
            source_id=src.id,
            remote_id="async-draft-1",
            kind="text",
            subject_ciphertext=db.encrypt("Question réunion"),
            content_ciphertext=db.encrypt("Bonjour, peux-tu confirmer ta disponibilité pour jeudi à 10h ?"),
            content_state="content_available",
            received_at=utcnow(),
        )
        session.add(msg)
        session.flush()
        msg_id = msg.id

    client = TestClient(create_app(history_database=db))
    headers = _auth_headers(client, "draftu", "StrongPass!2026#Draft")
    enq = client.post(f"/api/v1/messages/{msg_id}/drafts/async", headers=headers)
    assert enq.status_code == 202, enq.text
    job_id = enq.json()["job_id"]
    assert client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()["state"] == "pending"

    def fake_ollama(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "done": True,
                "done_reason": "stop",
                "message": {
                    "content": json.dumps(
                        {"body": "Bonjour, je confirme ma disponibilité pour jeudi à 10h."}
                    )
                },
            },
        )

    counts = process_draft_jobs(
        db, uid, client=httpx.Client(transport=httpx.MockTransport(fake_ollama))
    )
    assert counts["generated"] == 1
    assert client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()["state"] == "done"
    db.engine.dispose()
