"""Tests Prompts 07/08/09 : dashboard summary/search, Web Push SSRF/outbox, MFA TOTP, prod guard, purge."""

from __future__ import annotations

from datetime import timedelta
from time import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import HistoryDatabase, upgrade_database
from app.history import Conflict, HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.main import create_app
from app.models import ConnectedSource, Message, Reminder, Task, utcnow
from app.security_hardening import (
    PURGE_PHRASE,
    _totp_at,
    enforce_production_guard,
)
from app.web_push import (
    SimulatedPushTransport,
    deliver_due_push_reminders,
    register_subscription,
    validate_push_endpoint,
)

PASSWORD = "local-security-test-pw"


def test_production_guard_blocks_unsafe_defaults(monkeypatch):
    monkeypatch.setenv("SMARTNOTIFY_ENV", "production")
    monkeypatch.delenv("SMARTNOTIFY_DATA_KEYS", raising=False)
    monkeypatch.delenv("SMARTNOTIFY_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="démo"):
        enforce_production_guard(demo=True)
    with pytest.raises(RuntimeError, match="SMARTNOTIFY_DATA_KEYS"):
        enforce_production_guard(demo=False)
    monkeypatch.setenv("SMARTNOTIFY_DATA_KEYS", Fernet.generate_key().decode())
    with pytest.raises(RuntimeError, match="SMARTNOTIFY_API_KEY"):
        enforce_production_guard(demo=False)
    monkeypatch.setenv("SMARTNOTIFY_API_KEY", "a-strong-random-api-key-value-32chars")
    enforce_production_guard(demo=False)


def test_web_push_ssrf_blocked_single_delivery_and_cancel_prevails(tmp_path):
    # SSRF prevention
    for bad in (
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://127.0.0.1/push",
        "https://localhost/push",
        "https://192.168.1.10/push",
        "https://169.254.169.254/latest/meta-data",
        "https://evil.example.com/push",
    ):
        with pytest.raises(Conflict):
            validate_push_endpoint(bad)

    db = HistoryDatabase(tmp_path / "push.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "push-owner", PASSWORD)
        repo = HistoryRepository(db, owner)
        register_subscription(
            repo,
            endpoint="https://fcm.googleapis.com/fcm/send/test-sub-123456",
            p256dh="BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFg",
            auth="tBHItJI5svbpez7KI4CCXg",
        )
        with db.sessions.begin() as s:
            t1 = Task(
                user_id=owner,
                title_ciphertext=db.encrypt("Rappel actif"),
                state="open",
                due_at=utcnow() + timedelta(minutes=20),
                detected_kind="meeting",
            )
            t2 = Task(
                user_id=owner,
                title_ciphertext=db.encrypt("Rappel annulé"),
                state="cancelled",
                due_at=utcnow() + timedelta(minutes=20),
                detected_kind="meeting",
            )
            s.add_all([t1, t2])
            s.flush()
            s.add(
                Reminder(
                    user_id=owner,
                    task_id=t1.id,
                    fire_at=utcnow() - timedelta(minutes=1),
                    state="scheduled",
                    stable_id="sid-push-1",
                    version=1,
                    delivery_key="sid-push-1:v1",
                )
            )
            s.add(
                Reminder(
                    user_id=owner,
                    task_id=t2.id,
                    fire_at=utcnow() - timedelta(minutes=1),
                    state="cancelled",
                    stable_id="sid-push-2",
                    version=2,
                    delivery_key="sid-push-2:v2",
                )
            )

        transport = SimulatedPushTransport(outcome="accepted")
        assert deliver_due_push_reminders(db, owner, transport) == {"accepted": 1}
        # Replay -> ZERO duplicate push! Cancelled task -> ZERO push!
        assert not deliver_due_push_reminders(db, owner, transport)
        assert len(transport.sent) == 1
        # Minimal lockscreen payload (never leaks task title)
        assert "Rappel actif" not in transport.sent[0]["payload"]["body"]

        # Expired subscription (410) is automatically purged
        with db.sessions.begin() as s:
            t3 = Task(
                user_id=owner,
                title_ciphertext=db.encrypt("Autre rappel"),
                state="open",
                due_at=utcnow() + timedelta(minutes=20),
                detected_kind="deadline",
            )
            s.add(t3)
            s.flush()
            s.add(
                Reminder(
                    user_id=owner,
                    task_id=t3.id,
                    fire_at=utcnow() - timedelta(minutes=1),
                    state="scheduled",
                    stable_id="sid-push-3",
                    version=1,
                    delivery_key="sid-push-3:v1",
                )
            )
        expired_transport = SimulatedPushTransport(outcome="expired")
        assert deliver_due_push_reminders(db, owner, expired_transport) == {
            "expired_subscription": 1
        }
    finally:
        db.engine.dispose()


def test_dashboard_summary_search_mfa_totp_export_and_confirmed_purge(tmp_path):
    db = HistoryDatabase(tmp_path / "sec.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        user_a = create_user(db, "sec-a", PASSWORD)
        user_b = create_user(db, "sec-b", PASSWORD)
        repo_a = HistoryRepository(db, user_a)
        repo_b = HistoryRepository(db, user_b)

        with db.sessions() as s:
            src_a = s.scalar(
                select(ConnectedSource.id).where(ConnectedSource.user_id == user_a)
            )
            src_b = s.scalar(
                select(ConnectedSource.id).where(ConnectedSource.user_id == user_b)
            )
        repo_a.add_message(
            MessageCreate(
                source_id=src_a,
                remote_id="a-1",
                subject="Dossier Alpha",
                content="Contenu confidentiel Alpha à retrouver par recherche.",
            )
        )
        repo_b.add_message(
            MessageCreate(
                source_id=src_b,
                remote_id="b-1",
                subject="Dossier Beta",
                content="Contenu confidentiel Beta de l'utilisateur B.",
            )
        )

        with TestClient(create_app(history_database=db)) as client:
            def login_as(u: str) -> dict[str, str]:
                r = client.post(
                    "/api/v1/auth/login", json={"username": u, "password": PASSWORD}
                )
                return {"Authorization": f"Bearer {r.json()['access_token']}"}

            ha = login_as("sec-a")
            hb = login_as("sec-b")

            # Global KPI summary & owner-scoped decrypted search
            summary = client.get("/api/v1/dashboard/summary", headers=ha).json()
            assert summary["total_messages"] == 1
            search_a = client.get("/api/v1/messages/search?q=Alpha", headers=ha).json()
            assert search_a["total"] == 1
            # User A cannot find User B's message
            assert client.get("/api/v1/messages/search?q=Beta", headers=ha).json()["total"] == 0

            # MFA TOTP enroll -> verify -> disable via recovery code
            enroll = client.post("/api/v1/auth/mfa/enroll", headers=ha).json()
            assert enroll["otpauth_uri"].startswith("otpauth://totp/")
            assert len(enroll["recovery_codes"]) == 6
            valid_code = _totp_at(enroll["secret"], int(time() // 30))
            assert (
                client.post(
                    "/api/v1/auth/mfa/verify", headers=ha, json={"code": valid_code}
                ).json()["mfa_enabled"]
                is True
            )
            assert (
                client.post(
                    "/api/v1/auth/mfa/disable",
                    headers=ha,
                    json={"code": enroll["recovery_codes"][0]},
                ).json()["mfa_enabled"]
                is False
            )

            # Retention & Private Export
            assert (
                client.patch(
                    "/api/v1/privacy/retention",
                    headers=ha,
                    json={"raw_days": 14, "normalized_days": 60, "attachment_days": 14},
                ).status_code
                == 200
            )
            exported = client.get("/api/v1/privacy/export", headers=ha).json()
            assert len(exported["messages"]) == 1
            assert exported["messages"][0]["subject"] == "Dossier Alpha"

            # Purge requires exact phrase AND valid password; leaves user_b completely intact
            assert (
                client.post(
                    "/api/v1/privacy/purge",
                    headers=ha,
                    json={"password": PASSWORD, "confirm_phrase": "MAUVAISE PHRASE"},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    "/api/v1/privacy/purge",
                    headers=ha,
                    json={"password": PASSWORD, "confirm_phrase": PURGE_PHRASE},
                ).json()["purged"]
                is True
            )
            # Session revoked after purge -> 401
            assert client.get("/api/v1/messages", headers=ha).status_code == 401
            # User B data untouched!
            assert client.get("/api/v1/dashboard/summary", headers=hb).json()["total_messages"] == 1
            with db.sessions() as s:
                assert s.scalar(select(func.count()).select_from(Message)) == 1
    finally:
        db.engine.dispose()
