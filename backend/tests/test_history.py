from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from alembic import command
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from app.db import HistoryDatabase, backup_database, migration_config, upgrade_database
from app.demo_data import DEMO_PASSWORD, DEMO_USERNAME, seed_demo
from app.history import Conflict, HistoryRepository
from app.history_auth import AuthenticationError, create_user, login, revoke
from app.history_schemas import DraftUpdate
from app.jobs import claim_job, enqueue, finish_job
from app.main import create_app
from app.models import (
    Attachment,
    AuditEvent,
    AuthSession,
    Message,
    ProcessingJob,
    User,
    utcnow,
)
from scripts.manage_data import purge_metadata, rotate_history_keys


@pytest.fixture
def history(tmp_path):
    key = Fernet.generate_key().decode()
    db = HistoryDatabase(tmp_path / "history.sqlite3", key)
    upgrade_database(db)
    seed_demo(db)
    try:
        with TestClient(create_app(history_database=db)) as client:
            yield db, client, key
    finally:
        db.engine.dispose()


def login_headers(client, user=DEMO_USERNAME, password=DEMO_PASSWORD):
    response = client.post(
        "/api/v1/auth/login", json={"username": user, "password": password}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def voice_and_draft(client, headers):
    messages = client.get(
        "/api/v1/messages", headers=headers, params={"kind": "voice"}
    ).json()
    voice = messages["items"][0]
    detail = client.get(f"/api/v1/messages/{voice['id']}", headers=headers).json()
    return voice, detail["draft_ids"][0]


def test_migration_upgrade_downgrade_and_no_schema_drift(tmp_path):
    db = HistoryDatabase(tmp_path / "roundtrip.sqlite3", Fernet.generate_key().decode())
    config = migration_config(db.engine)
    try:
        upgrade_database(db)
        command.check(config)
        assert {"messages", "processing_jobs", "send_requests"} <= set(
            inspect(db.engine).get_table_names()
        )
        command.downgrade(config, "base")
        assert inspect(db.engine).get_table_names() == ["alembic_version"]
        upgrade_database(db)
        assert "messages" in inspect(db.engine).get_table_names()
    finally:
        db.engine.dispose()


def test_login_rotation_expiry_and_logout(history):
    db, client, _ = history
    assert client.get("/api/v1/messages").status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "demo", "password": "wrong"}
        ).status_code
        == 401
    )

    old_headers = login_headers(client)
    rotated = client.post("/api/v1/auth/rotate", headers=old_headers)
    assert rotated.status_code == 200
    assert client.get("/api/v1/messages", headers=old_headers).status_code == 401
    new_token = rotated.json()["access_token"]
    headers = {"Authorization": "Bearer " + new_token}
    assert client.get("/api/v1/messages", headers=headers).status_code == 200
    with db.sessions.begin() as session:
        active = session.scalar(
            select(AuthSession).where(AuthSession.revoked_at.is_(None))
        )
        assert active.token_hash != new_token
        active.expires_at = utcnow() - timedelta(seconds=1)
        assert session.scalar(select(User)).password_hash.startswith("$argon2id$")
    assert client.get("/api/v1/messages", headers=headers).status_code == 401

    headers = login_headers(client)
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/messages", headers=headers).status_code == 401


def test_rate_limit_for_failed_logins_is_enforced(history, monkeypatch):
    _, client, _ = history
    monkeypatch.setattr("app.history_auth.time", lambda: 1800)
    invalid = {"username": "nobody", "password": "private-value"}
    for _ in range(8):
        assert client.post("/api/v1/auth/login", json=invalid).status_code == 401
    denied = client.post("/api/v1/auth/login", json=invalid)
    assert denied.status_code == 429
    assert denied.headers["retry-after"] == "60"
    assert "private-value" not in denied.text
    monkeypatch.setattr("app.history_auth.time", lambda: 1861)
    assert client.post("/api/v1/auth/login", json=invalid).status_code == 401


def test_other_account_cannot_read_or_modify_records(history):
    db, client, _ = history
    second_id = create_user(db, "other", "other-test-password")
    owner = login_headers(client)
    other = login_headers(client, "other", "other-test-password")
    message, draft = voice_and_draft(client, owner)
    path = f"/api/v1/messages/{message['id']}"

    assert client.get("/api/v1/messages", headers=other).json()["total"] == 0
    assert client.get("/api/v1/tasks", headers=other).json()["items"] == []
    assert client.get("/api/v1/reminders", headers=other).json()["items"] == []
    assert client.get(path, headers=other).status_code == 404
    assert client.get(f"/api/v1/drafts/{draft}", headers=other).status_code == 404
    assert (
        client.patch(
            f"/api/v1/drafts/{draft}",
            headers=other,
            json={"version": 1, "body": "denied"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{path}/priority", headers=other, json={"priority": "P2"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/feedback",
            headers=other,
            json={"message_id": message["id"], "priority": "P3"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/messages",
            headers=other,
            json={
                "source_id": message["source_id"],
                "remote_id": "new",
                "content": "denied",
            },
        ).status_code
        == 404
    )

    with pytest.raises(IntegrityError), db.sessions.begin() as session:
        session.add(
            Message(
                user_id=second_id,
                source_id=message["source_id"],
                remote_id="attack",
                kind="notification",
                content_state="missing",
            )
        )


def test_paginated_filters_priority_and_feedback(history):
    _, client, _ = history
    headers = login_headers(client)
    first = client.get("/api/v1/messages?limit=1&offset=0", headers=headers).json()
    next_page = client.get("/api/v1/messages?limit=1&offset=1", headers=headers).json()
    assert first["total"] == next_page["total"] == 3
    assert first["items"][0]["id"] != next_page["items"][0]["id"]
    voice, _ = voice_and_draft(client, headers)
    message_id = voice["id"]
    assert (
        client.patch(
            f"/api/v1/messages/{message_id}/priority",
            headers=headers,
            json={"priority": "P3"},
        ).json()["priority"]
        == "P3"
    )
    filtered = client.get(
        "/api/v1/messages", headers=headers, params={"priority": "P3"}
    ).json()
    assert [message["id"] for message in filtered["items"]] == [message_id]
    feedback = client.post(
        "/api/v1/feedback",
        headers=headers,
        json={"message_id": message_id, "priority": "P2", "note": "Correction de test"},
    )
    assert feedback.status_code == 201
    assert feedback.json()["message_id"] == message_id
    assert "note" not in feedback.json()
    assert (
        client.get("/api/v1/reminders?state=scheduled", headers=headers).json()["total"]
        == 1
    )


def test_message_deduplication_encryption_and_restart(history):
    db, client, key = history
    headers = login_headers(client)
    source = client.get("/api/v1/sources", headers=headers).json()["items"][0]["id"]
    real_payload = {
        "source_id": source,
        "remote_id": "Dossier d’Édouard ; archive '01'",
        "kind": "voice",
        "content": "Exemple confidentiel à conserver uniquement chiffré",
        "transcription_language": "fr",
    }
    first = client.post("/api/v1/messages", headers=headers, json=real_payload)
    assert first.status_code == 201
    duplicate = client.post("/api/v1/messages", headers=headers, json=real_payload)
    assert duplicate.status_code == 200 and duplicate.json() == first.json()
    different = client.post(
        "/api/v1/messages",
        headers=headers,
        json={**real_payload, "content": "Autre contenu"},
    )
    assert different.status_code == 409
    message_id = first.json()["id"]
    with db.sessions() as session:
        ciphertext = session.get(Message, message_id).content_ciphertext
        assert ciphertext != real_payload["content"].encode()
        assert db.decrypt(ciphertext) == real_payload["content"]
        assert (
            session.scalar(
                select(func.count())
                .select_from(ProcessingJob)
                .where(ProcessingJob.message_id == message_id)
            )
            == 1
        )

    reopened = HistoryDatabase(db.path, key)
    try:
        with TestClient(create_app(history_database=reopened)) as restarted:
            assert (
                restarted.get(f"/api/v1/messages/{message_id}", headers=headers).json()[
                    "content"
                ]
                == real_payload["content"]
            )
    finally:
        reopened.engine.dispose()


def test_input_limits_and_client_cannot_grant_itself_privileges(history):
    _, client, _ = history
    invalid = client.post(
        "/api/v1/auth/login",
        json={"username": "demo", "password": "x" * 300, "role": "admin"},
    )
    assert invalid.status_code == 422
    assert "x" * 300 not in invalid.text and '"input"' not in invalid.text
    headers = login_headers(client)
    source = client.get("/api/v1/sources", headers=headers).json()["items"][0]["id"]
    data = {"source_id": source, "remote_id": "new", "content": "value"}
    for invalid_data in (
        {"user_id": "forged"},
        {"role": "admin"},
        {"content_state": "missing"},
        {"received_at": "2026-12-13T20:15:00"},
    ):
        assert (
            client.post(
                "/api/v1/messages", headers=headers, json={**data, **invalid_data}
            ).status_code
            == 422
        )
    huge = client.post(
        "/api/v1/messages",
        headers={**headers, "Content-Type": "application/json"},
        content=iter((b"x" * 600_000, b"x" * 600_000)),
    )
    assert huge.status_code == 413
    assert (
        client.post("/api/v1/send_requests", headers=headers, json={}).status_code
        == 404
    )


def test_draft_edit_checks_exact_version_even_under_concurrency(history):
    db, client, _ = history
    headers = login_headers(client)
    _, draft_id = voice_and_draft(client, headers)
    with db.sessions() as session:
        user_id = session.scalar(select(User.id).where(User.username == DEMO_USERNAME))
    repo = HistoryRepository(db, user_id)

    def edit(body):
        try:
            return repo.edit_draft(
                draft_id, DraftUpdate(version=1, body=body, state="saved")
            ).body
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(edit, ["Proposition alpha", "Proposition bravo"]))
    assert outcomes.count(None) == 1
    updated = client.get(f"/api/v1/drafts/{draft_id}", headers=headers).json()
    assert updated["version"] == 2 and updated["state"] == "saved"
    assert updated["body"] in outcomes
    assert (
        client.patch(
            f"/api/v1/drafts/{draft_id}",
            headers=headers,
            json={"version": 2, "body": "X", "state": "approved"},
        ).status_code
        == 422
    )


def test_only_one_concurrent_session_rotation_succeeds(history):
    db, _, _ = history
    token = login(db, DEMO_USERNAME, DEMO_PASSWORD, "concurrent-rotation")

    def rotate(_):
        try:
            return revoke(db, token, rotate=True)
        except AuthenticationError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(rotate, range(2)))
    assert sum(value is not None for value in results) == 1


def test_expired_worker_cannot_finish_and_attempts_are_bounded(history, monkeypatch):
    db, _, _ = history
    now = 2_000_000_000
    monkeypatch.setattr("app.jobs.time", lambda: now)
    with db.sessions.begin() as session:
        message = session.scalar(select(Message))
        for _ in range(2):
            enqueue(
                session,
                user_id=message.user_id,
                message_id=message.id,
                kind="test_leases",
            )

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(
            workers.map(
                lambda _: claim_job(db, "test_leases", lease_seconds=10), range(2)
            )
        )
    first = next(job for job in results if job is not None)
    assert sum(job is not None for job in results) == 1
    now += 11
    second = claim_job(db, "test_leases", lease_seconds=10)
    assert second.id == first.id and second.attempts == 2
    assert not finish_job(db, first.id, first.lease_token, succeeded=True)
    assert finish_job(db, second.id, second.lease_token, succeeded=False)
    assert claim_job(db, "test_leases") is None
    now += 11
    last = claim_job(db, "test_leases", lease_seconds=10)
    assert last.attempts == 3
    now += 11
    assert claim_job(db, "test_leases") is None
    with db.sessions() as session:
        assert session.get(ProcessingJob, first.id).state == "failed"


def test_key_rotation_audit_retention_backup_and_restore(history, tmp_path):
    db, _, old_key = history
    new_key = Fernet.generate_key().decode()
    rotating = HistoryDatabase(db.path, f"{new_key},{old_key}")
    try:
        assert rotate_history_keys(rotating) >= 5
    finally:
        rotating.engine.dispose()
    db = HistoryDatabase(db.path, new_key)
    try:
        with db.sessions.begin() as session:
            user_id = session.scalar(select(User.id))
            session.add(
                AuditEvent(
                    user_id=user_id,
                    action="old.example",
                    created_at=utcnow() - timedelta(days=35),
                )
            )
        assert purge_metadata(db, 30) == 1
        target = tmp_path / "restore.sqlite3"
        backup_database(db.path, target)
        with pytest.raises(FileExistsError):
            backup_database(db.path, target)
        restored = HistoryDatabase(target, new_key)
        try:
            with restored.sessions() as session:
                voice = session.scalar(select(Message).where(Message.kind == "voice"))
                assert "salle 27" in restored.decrypt(voice.content_ciphertext)
                assert (
                    session.scalar(
                        select(AuditEvent).where(AuditEvent.action == "old.example")
                    )
                    is None
                )
                assert session.scalar(select(Attachment)).storage_key is None
        finally:
            restored.engine.dispose()
    finally:
        db.engine.dispose()


def test_attachment_storage_key_rejects_paths(history):
    db, _, _ = history
    with pytest.raises(IntegrityError), db.sessions.begin() as session:
        message = session.scalar(select(Message))
        session.add(
            Attachment(
                user_id=message.user_id,
                message_id=message.id,
                media_type="audio/ogg",
                size_bytes=25,
                storage_key="../voice.ogg",
            )
        )
