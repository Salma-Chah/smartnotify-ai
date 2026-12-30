"""Deliver due reminders to the owner's connected Gmail inbox."""

from base64 import urlsafe_b64encode
from collections import Counter
from datetime import timedelta
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import make_msgid

import httpx
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.gmail import API_URL, identifier
from app.gmail_delivery import GmailDelivery, single_address
from app.gmail_history import GmailAccount
from app.gmail_oauth import GmailError
from app.gmail_reminder_sync import (
    build_delivery_key,
    get_authority,
    stable_reminder_id,
)
from app.history import Conflict, HistoryRepository
from app.models import (
    ConnectedSource,
    GmailSyncState,
    Message,
    Preference,
    Reminder,
    Task,
    utcnow,
)
from app.reminder_dates import LOCAL_ZONE

PREFERENCE = "gmail.mobile_reminders"


def mobile_enabled(db: HistoryDatabase, owner: str) -> bool:
    with db.sessions() as session:
        return (
            session.scalar(
                select(Preference.id).where(
                    Preference.user_id == owner, Preference.key == PREFERENCE
                )
            )
            is not None
        )


def set_mobile_delivery(db: HistoryDatabase, owner: str, enabled: bool) -> None:
    if enabled and get_authority(db, owner).authority != "local":
        raise Conflict(
            "Le moteur de rappels cloud est actif ou en transition : mets le cloud en pause avant d’activer l’envoi local."
        )
    with db.sessions.begin() as session:
        if enabled:
            exists = session.scalar(
                select(GmailSyncState.id)
                .join(ConnectedSource, ConnectedSource.id == GmailSyncState.source_id)
                .where(
                    GmailSyncState.user_id == owner,
                    ConnectedSource.kind == "gmail",
                    ConnectedSource.enabled.is_(True),
                    GmailSyncState.oauth_ciphertext.is_not(None),
                    GmailSyncState.send_oauth_ciphertext.is_not(None),
                )
                .limit(1)
            )
            if exists is None:
                raise Conflict(
                    "Autorise l’envoi Gmail dans SmartNotify pour activer les rappels sur téléphone."
                )
            session.execute(
                insert(Preference)
                .values(
                    user_id=owner,
                    key=PREFERENCE,
                    value_ciphertext=db.encrypt("enabled"),
                )
                .on_conflict_do_nothing(
                    index_elements=[Preference.user_id, Preference.key]
                )
            )
        else:
            session.execute(
                delete(Preference).where(
                    Preference.user_id == owner, Preference.key == PREFERENCE
                )
            )
        HistoryRepository(db, owner).audit(
            session,
            "gmail.mobile_reminders_enabled"
            if enabled
            else "gmail.mobile_reminders_disabled",
        )


def send_mobile_notice(
    http: httpx.Client,
    account: GmailAccount,
    subject: str,
    text: str,
    *,
    delivery_key: str | None = None,
) -> tuple[str, str | None]:
    email = single_address(account.email)
    message = EmailMessage(policy=SMTP)
    message["To"] = message["From"] = email
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain=email.partition("@")[2])
    message["X-SmartNotify-Reminder"] = "1"
    if delivery_key:
        message["X-SmartNotify-Delivery-Key"] = delivery_key
    message["Importance"] = "high"
    message.set_content(text)
    try:
        response = http.post(
            f"{API_URL}/messages/send",
            follow_redirects=False,
            headers={"Authorization": f"Bearer {account.tokens.access_token}"},
            json={"raw": urlsafe_b64encode(message.as_bytes()).decode("ascii")},
        )
        if response.is_success:
            remote = identifier(response.json()["id"])
            return ("sent", remote) if len(remote) <= 200 else ("unknown", None)
        if response.status_code == 429:
            return "retry", None
        if response.status_code in {400, 401, 403, 404, 413, 422}:
            return "failed", None
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "retry", None
    except (httpx.HTTPError, GmailError, TypeError, ValueError, KeyError):
        pass
    return "unknown", None


def deliver_due(db: HistoryDatabase, owner: str, http: httpx.Client) -> Counter:
    totals = Counter()
    if get_authority(db, owner).authority != "local":
        return totals
    now = utcnow()
    repo = HistoryRepository(db, owner)
    delivery = GmailDelivery(repo, http)
    with db.sessions.begin() as session:
        session.execute(
            update(Reminder)
            .where(
                Reminder.user_id == owner,
                Reminder.mobile_state == "sending",
                Reminder.mobile_updated_at < now - timedelta(minutes=2),
            )
            .values(mobile_state="unknown")
        )
        candidates = session.execute(
            select(Reminder, Task, Message, GmailSyncState)
            .join(Task, Task.id == Reminder.task_id)
            .join(Message, Message.id == Task.message_id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .join(GmailSyncState, GmailSyncState.source_id == ConnectedSource.id)
            .where(
                Reminder.user_id == owner,
                Reminder.state == "scheduled",
                Reminder.mobile_state.is_(None),
                Reminder.fire_at <= now,
                Task.state == "open",
                Task.detected_kind.is_not(None),
                Task.due_at > now,
                ConnectedSource.kind == "gmail",
                ConnectedSource.enabled.is_(True),
                GmailSyncState.oauth_ciphertext.is_not(None),
                GmailSyncState.send_oauth_ciphertext.is_not(None),
                or_(
                    Reminder.mobile_updated_at.is_(None),
                    Reminder.mobile_updated_at <= now - timedelta(minutes=1),
                ),
            )
            .order_by(Task.due_at, Reminder.id)
            .limit(20)
        ).all()
    for reminder, task, msg, state in candidates:
        try:
            account = delivery.access_token(state)
        except (GmailError, Conflict):
            totals["mobile_unavailable"] += 1
            continue
        sid = reminder.stable_id or stable_reminder_id(
            owner, msg.source_id, msg.remote_id, task.detected_kind
        )
        dkey = reminder.delivery_key or build_delivery_key(sid, reminder.version)
        with db.sessions.begin() as session:
            claimed = session.scalar(
                update(Reminder)
                .where(
                    Reminder.id == reminder.id,
                    Reminder.user_id == owner,
                    Reminder.state == "scheduled",
                    Reminder.mobile_state.is_(None),
                    Reminder.fire_at == reminder.fire_at,
                    Reminder.version == reminder.version,
                    select(Task.id)
                    .where(
                        Task.id == task.id,
                        Task.state == "open",
                        Task.due_at == task.due_at,
                    )
                    .exists(),
                    select(Preference.id)
                    .where(Preference.user_id == owner, Preference.key == PREFERENCE)
                    .exists(),
                    select(GmailSyncState.id)
                    .join(
                        ConnectedSource, ConnectedSource.id == GmailSyncState.source_id
                    )
                    .where(
                        GmailSyncState.id == state.id,
                        GmailSyncState.send_oauth_ciphertext
                        == state.send_oauth_ciphertext,
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(
                    mobile_state="sending",
                    mobile_updated_at=utcnow(),
                    stable_id=sid,
                    delivery_key=dkey,
                )
                .returning(Reminder.id)
            )
        if not claimed:
            continue
        kind = "Réunion" if task.detected_kind == "meeting" else "Date limite"
        when = task.due_at.astimezone(LOCAL_ZONE)
        date_text = when.strftime(
            "%d/%m/%Y" if task.date_only else "%d/%m/%Y à %H h %M"
        )
        subject = f"Rappel SmartNotify · {kind}"
        text = f"{kind} prévue le {date_text} (Casablanca).\n\nMail concerné\n{db.decrypt(task.title_ciphertext)}"
        outcome, remote = send_mobile_notice(
            http, account, subject, text, delivery_key=dkey
        )
        with db.sessions.begin() as session:
            session.execute(
                update(Reminder)
                .where(Reminder.id == reminder.id, Reminder.mobile_state == "sending")
                .values(
                    mobile_state=None if outcome == "retry" else outcome,
                    mobile_message_id=remote,
                    mobile_updated_at=utcnow(),
                )
            )
            repo.audit(session, f"gmail.mobile_reminder_{outcome}", reminder.id)
        totals[f"mobile_{outcome}"] += 1
    return totals
