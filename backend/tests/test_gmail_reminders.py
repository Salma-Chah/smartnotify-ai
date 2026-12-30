from datetime import UTC, date, datetime, timedelta

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import HistoryDatabase, upgrade_database
from app.gmail_reminders import scan_gmail
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.main import create_app
from app.models import ConnectedSource, Reminder
from app.reminder_dates import LOCAL_ZONE, alert_at, detect

NOW = datetime(2026, 12, 16, 10, tzinfo=UTC)
PASSWORD = "local-test-reminders"


def test_dates_and_times_are_tied_to_the_mail_context():
    meeting, deadline = detect(
        "Planning",
        "La réunion est prévue le 18 décembre 2026 de 14h30 à 15h.\nDate limite le 21 décembre 2026.",
        NOW,
    )
    assert meeting.kind == "meeting"
    assert meeting.due_at.astimezone(LOCAL_ZONE).replace(tzinfo=None) == datetime(
        2026, 12, 18, 14, 30
    )
    assert alert_at(
        meeting.due_at, meeting.kind, meeting.date_only, NOW
    ) == meeting.due_at - timedelta(minutes=30)
    assert deadline.kind == "deadline" and deadline.date_only
    fire = alert_at(deadline.due_at, deadline.kind, deadline.date_only, NOW).astimezone(
        LOCAL_ZONE
    )
    assert fire.date() == date(2026, 12, 20) and fire.hour == 9
    explicit = detect("Meeting", "Our meeting is tomorrow at 2:30 PM UTC+02:00.", NOW)[
        0
    ]
    assert explicit.due_at == datetime(2026, 12, 17, 12, 30, tzinfo=UTC)
    assert detect("Meeting", "Meeting tomorrow at 2:30 PM EST.", NOW)[0].due_at is None


def test_incomplete_rescheduled_and_quoted_dates_do_not_schedule_alerts():
    assert (
        detect("Réunion", "Confirme la réunion le 05/06/2027 à 14h00.", NOW)[0].due_at
        is None
    )
    assert detect("Réunion", "Réunion le 21 décembre.", NOW)[0].due_at is None
    assert (
        detect("Réunion", "Réunion reportée au 21 décembre à 14h.", NOW)[0].due_at
        is None
    )
    assert detect("Merci", "Bonne journée.\n> Réunion demain à 10h.", NOW) == []
    assert detect("Réunion", "Réunion. https://example.com/13/12/2027", NOW) == []


def test_reminder_replay_review_and_acknowledgement(tmp_path, monkeypatch):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: NOW)
    db = HistoryDatabase(tmp_path / "reminders.sqlite3", Fernet.generate_key().decode())
    upgrade_database(db)
    try:
        owner = create_user(db, "reminder-owner", PASSWORD)
        other = create_user(db, "another-owner", PASSWORD)
        repo = HistoryRepository(db, owner)
        with db.sessions.begin() as session:
            source = ConnectedSource(
                user_id=owner,
                kind="gmail",
                account_ref="test",
                label_ciphertext=db.encrypt("Gmail"),
            )
            session.add(source)
        for remote_id, text in (
            ("near-meeting", "Réunion le 16 décembre 2026 à 10h10 UTC."),
            ("check-date", "Date limite le 05/06/2027 à 15h UTC."),
        ):
            repo.add_message(
                MessageCreate(
                    source_id=source.id,
                    remote_id=remote_id,
                    subject=remote_id,
                    content=text,
                    received_at=NOW,
                )
            )
        assert scan_gmail(db, owner) == {"scheduled": 1, "review": 1}
        assert not scan_gmail(db, owner)
        assert not scan_gmail(db, other)
        with db.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Reminder)) == 1

        with TestClient(create_app(history_database=db)) as client:
            assert client.get("/rappels").status_code == 200
            endpoint = "/api/v1/gmail-reminders"

            def auth(username):
                login = client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": PASSWORD},
                )
                return {"Authorization": f"Bearer {login.json()['access_token']}"}

            headers = auth("reminder-owner")
            other_headers = auth("another-owner")
            assert client.get(endpoint, headers=other_headers).json()["total"] == 0
            meeting, uncertain = client.get(endpoint, headers=headers).json()["items"]
            assert meeting["state"] == "due" and uncertain["state"] == "review"
            target = f"{endpoint}/{uncertain['id']}"
            new_date = {"local_due_at": "2026-12-23T16:00"}
            assert (
                client.patch(target, headers=other_headers, json=new_date).status_code
                == 404
            )
            confirmed = client.patch(target, headers=headers, json=new_date).json()
            assert confirmed["state"] == "scheduled"
            assert (
                client.post(f"{target}/cancel", headers=headers).json()["state"]
                == "cancelled"
            )
            dismissed = client.post(
                f"{endpoint}/{meeting['id']}/dismiss", headers=headers
            )
            assert dismissed.json()["state"] == "dismissed"
    finally:
        db.engine.dispose()
