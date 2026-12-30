import json
from base64 import urlsafe_b64decode
from datetime import timedelta
from email import policy
from email.parser import BytesParser

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.db import HistoryDatabase, upgrade_database
from app.gmail import normalize_message
from app.gmail_history import GmailAccount, connect_account
from app.gmail_mobile_reminders import deliver_due, mobile_enabled, set_mobile_delivery
from app.gmail_oauth import DesktopClient, OAuthTokens
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.models import GmailSyncState, Reminder, Task, utcnow


@pytest.mark.parametrize("outcome", ["sent", "unknown"])
def test_due_mobile_reminder_uses_owner_mailbox_once(tmp_path, outcome):
    db = HistoryDatabase(tmp_path / "mobile.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "mobile-owner", "local-mobile-reminder-test")
        account = GmailAccount(
            "owner@example.com",
            DesktopClient("test.apps.googleusercontent.com", "test"),
            OAuthTokens("send-access", "refresh", 2**31 - 1),
        )
        source = connect_account(db, owner, account)
        message, _ = HistoryRepository(db, owner).add_message(
            MessageCreate(
                source_id=source,
                remote_id="mail-fixture",
                subject="Planning",
                content="Réunion demain à 15 h.",
            )
        )
        with db.sessions.begin() as s:
            state = s.scalar(
                select(GmailSyncState).where(GmailSyncState.source_id == source)
            )
            state.send_oauth_ciphertext = account.seal(db)
            task = Task(
                user_id=owner,
                message_id=message.id,
                title_ciphertext=db.encrypt("Planning"),
                detected_kind="meeting",
                due_at=utcnow() + timedelta(minutes=20),
            )
            s.add(task)
            s.flush()
            s.add(
                Reminder(
                    user_id=owner,
                    task_id=task.id,
                    fire_at=utcnow() - timedelta(minutes=1),
                )
            )
        sends = []

        def remote(request):
            sends.append(request)
            assert request.headers["Authorization"] == "Bearer send-access"
            parsed = BytesParser(policy=policy.default).parsebytes(
                urlsafe_b64decode(json.loads(request.content)["raw"])
            )
            assert parsed["To"] == parsed["From"] == "owner@example.com"
            assert parsed["X-SmartNotify-Reminder"] == "1"
            assert "Planning" in parsed.get_content()
            if outcome == "unknown":
                raise httpx.ReadTimeout("Ambiguous result", request=request)
            return httpx.Response(200, json={"id": "mobile-accepted"})

        with httpx.Client(transport=httpx.MockTransport(remote)) as http:
            assert not mobile_enabled(db, owner)
            assert not deliver_due(db, owner, http)
            set_mobile_delivery(db, owner, True)
            assert deliver_due(db, owner, http) == {f"mobile_{outcome}": 1}
            assert not deliver_due(db, owner, http)
            set_mobile_delivery(db, owner, False)
            assert not mobile_enabled(db, owner)
        assert len(sends) == 1
        with db.sessions() as s:
            assert s.scalar(select(Reminder)).mobile_state == outcome
    finally:
        db.engine.dispose()


def test_self_sent_mobile_notice_is_not_reimported():
    raw = {
        "id": "test-mail-id",
        "threadId": "test-thread-id",
        "labelIds": ["INBOX", "SENT"],
        "payload": {
            "headers": [
                {"name": "From", "value": "Owner <owner@example.com>"},
                {"name": "X-SmartNotify-Reminder", "value": "1"},
            ]
        },
    }
    assert normalize_message(raw, "owner@example.com") is None
    raw["labelIds"] = ["INBOX"]
    assert normalize_message(raw, "owner@example.com") is not None
