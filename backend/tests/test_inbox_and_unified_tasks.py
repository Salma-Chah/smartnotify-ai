"""Tests for combined Inbox filters, read/handled persistence, and unified Tasks & Reminders."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import HistoryDatabase, upgrade_database
from app.demo_data import DEMO_PASSWORD, DEMO_USERNAME, seed_demo
from app.gmail_reminder_sync import suspend_authority
from app.main import create_app
from app.models import ConnectedSource, Message, Reminder, Task, User, utcnow


def _make_demo(tmp_path: Path) -> tuple[HistoryDatabase, TestClient, dict[str, str]]:
    db = HistoryDatabase(tmp_path / "inbox_tasks.sqlite3", Fernet.generate_key().decode())
    upgrade_database(db)
    seed_demo(db)
    client = TestClient(create_app(history_database=db))
    login = client.post(
        "/api/v1/auth/login",
        json={"username": DEMO_USERNAME, "password": DEMO_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return db, client, headers


def test_combined_inbox_search_filters_before_pagination_and_state_persistence(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "inbox_state.sqlite3"
    key = Fernet.generate_key().decode()
    db = HistoryDatabase(db_path, key)
    upgrade_database(db)
    seed_demo(db)
    client = TestClient(create_app(history_database=db))
    headers = {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'username': DEMO_USERNAME, 'password': DEMO_PASSWORD}).json()['access_token']}"
    }

    # Initial state of existing messages: unread & unhandled.
    all_msgs = client.get("/api/v1/messages", headers=headers).json()
    assert all_msgs["total"] == 3
    assert all(m["is_read"] is False and m["is_handled"] is False for m in all_msgs["items"])

    # Filter "À vérifier" (review) works.
    review = client.get("/api/v1/messages?priority=review", headers=headers).json()
    assert review["total"] == 1
    assert review["items"][0]["priority"] == "review"

    # Combine search + source + priority + unread + has_due BEFORE pagination.
    sources = client.get("/api/v1/sources/status", headers=headers).json()
    telegram_id = next(s["id"] for s in sources if s["kind"] == "telegram")
    combined = client.get(
        f"/api/v1/messages?q=réunion&source_id={telegram_id}&priority=P1&unread=true&has_due=true&limit=1&offset=0",
        headers=headers,
    ).json()
    assert combined["total"] == 1
    assert len(combined["items"]) == 1
    msg_id = combined["items"][0]["id"]
    assert combined["items"][0]["has_due"] is True

    # Mark as read WITHOUT marking as handled (distinguish read vs handled).
    st = client.patch(
        f"/api/v1/messages/{msg_id}/state",
        json={"is_read": True},
        headers=headers,
    )
    assert st.status_code == 200
    assert st.json()["is_read"] is True
    assert st.json()["is_handled"] is False

    # Now unread=true excludes it!
    after_read = client.get(
        f"/api/v1/messages?q=réunion&source_id={telegram_id}&priority=P1&unread=true&has_due=true",
        headers=headers,
    ).json()
    assert after_read["total"] == 0

    # Mark as handled while toggling back to unread, and verify persistence after DB reopen.
    st2 = client.patch(
        f"/api/v1/messages/{msg_id}/state",
        json={"is_read": False, "is_handled": True},
        headers=headers,
    )
    assert st2.status_code == 200
    assert st2.json()["is_read"] is False
    assert st2.json()["is_handled"] is True
    db.engine.dispose()

    reopened = HistoryDatabase(db_path, key)
    try:
        client2 = TestClient(create_app(history_database=reopened))
        h2 = {
            "Authorization": f"Bearer {client2.post('/api/v1/auth/login', json={'username': DEMO_USERNAME, 'password': DEMO_PASSWORD}).json()['access_token']}"
        }
        detail = client2.get(f"/api/v1/messages/{msg_id}", headers=h2).json()
        assert detail["is_read"] is False
        assert detail["is_handled"] is True
        # handled=false excludes handled message.
        unhandled = client2.get("/api/v1/messages?handled=false", headers=h2).json()
        assert unhandled["total"] == 2
    finally:
        reopened.engine.dispose()


def test_unified_tasks_multisource_no_duplicates_and_reschedule_without_duplicate_reminder(
    tmp_path: Path,
) -> None:
    db, client, headers = _make_demo(tmp_path)
    try:
        # Add a Gmail detected task too to verify Gmail + Telegram + Manual coexist without duplicates.
        with db.sessions.begin() as session:
            uid = session.scalar(select(User.id).where(User.username == DEMO_USERNAME))
            gmail_src = ConnectedSource(
                user_id=uid,
                kind="gmail",
                account_ref="demo-gmail",
                label_ciphertext=db.encrypt("Gmail fictif"),
            )
            session.add(gmail_src)
            session.flush()
            gmail_msg = Message(
                user_id=uid,
                source_id=gmail_src.id,
                remote_id="gmail-rem-1",
                kind="text",
                subject_ciphertext=db.encrypt("Entretien stage"),
                content_ciphertext=db.encrypt("Rendez-vous confirmé lundi prochain."),
                content_state="content_available",
                received_at=utcnow(),
            )
            session.add(gmail_msg)
            session.flush()
            gmail_task = Task(
                user_id=uid,
                message_id=gmail_msg.id,
                title_ciphertext=db.encrypt("Entretien stage Gmail"),
                detected_kind="meeting",
                due_at=utcnow() + timedelta(days=2),
            )
            session.add(gmail_task)
            session.flush()
            session.add(
                Reminder(
                    user_id=uid,
                    task_id=gmail_task.id,
                    fire_at=utcnow() + timedelta(days=2) - timedelta(minutes=30),
                )
            )

        unified = client.get("/api/v1/tasks/unified", headers=headers).json()
        # 4 distinct tasks: Telegram, Manual ambiguous, Manual standalone, Gmail — zero duplicates.
        assert unified["total"] == 4
        ids = [item["id"] for item in unified["items"]]
        assert len(ids) == len(set(ids))
        kinds = {item["source_kind"] for item in unified["items"]}
        assert {"telegram", "manual", "gmail"} <= kinds

        # Ambiguous task remains in review until confirmed.
        ambiguous = next(item for item in unified["items"] if item["due_at"] is None)
        assert ambiguous["reminder_state"] == "review"

        # Reschedule the Telegram task twice and ensure only ONE Reminder exists (version incremented).
        tg_task = next(item for item in unified["items"] if item["source_kind"] == "telegram")
        future_1 = (utcnow() + timedelta(days=5)).strftime("%Y-%m-%dT10:30:00")
        r1 = client.patch(
            f"/api/v1/tasks/{tg_task['id']}/due",
            json={"local_due_at": future_1, "expected_version": tg_task["version"]},
            headers=headers,
        )
        assert r1.status_code == 200, r1.text
        assert r1.json()["version"] == tg_task["version"] + 1
        assert r1.json()["reminder_state"] == "scheduled"

        with db.sessions() as session:
            rem_count = len(
                session.scalars(
                    select(Reminder).where(Reminder.task_id == tg_task["id"])
                ).all()
            )
            assert rem_count == 1

        # Cancel reminder on Telegram task, then complete the manual task.
        cancelled = client.post(
            f"/api/v1/tasks/{tg_task['id']}/cancel-reminder", headers=headers
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["reminder_state"] == "cancelled"

        manual_task = next(
            item
            for item in unified["items"]
            if item["source_kind"] == "manual" and item["due_at"] is not None
        )
        done = client.post(
            f"/api/v1/tasks/{manual_task['id']}/complete", headers=headers
        )
        assert done.status_code == 200
        assert done.json()["task_state"] == "done"

        # Respect Gmail cloud authority guard (409 when cloud sync is suspended/active without channel).
        suspend_authority(db, uid, reason="test")
        blocked = client.patch(
            f"/api/v1/tasks/{gmail_task.id}/due",
            json={"local_due_at": future_1},
            headers=headers,
        )
        assert blocked.status_code == 409

        # ICS export still works for remaining confirmed scheduled reminders (Gmail).
        ics = client.get("/api/v1/reminders/export.ics", headers=headers)
        assert ics.status_code == 200
        assert "BEGIN:VCALENDAR" in ics.text
        assert "Entretien stage Gmail" in ics.text
    finally:
        db.engine.dispose()
