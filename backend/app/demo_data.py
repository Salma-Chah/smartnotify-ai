"""Fictitious fixtures for a disposable, isolated local demo."""

from datetime import timedelta

from sqlalchemy import select

from app.db import HistoryDatabase
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.models import (
    Attachment,
    Classification,
    ConnectedSource,
    DraftResponse,
    Reminder,
    Task,
    utcnow,
)

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "smartnotify-demo-local"


def seed_demo(db: HistoryDatabase) -> None:
    user_id = create_user(db, DEMO_USERNAME, DEMO_PASSWORD)
    repo = HistoryRepository(db, user_id)
    with db.sessions.begin() as session:
        manual = session.scalar(
            select(ConnectedSource.id).where(ConnectedSource.user_id == user_id)
        )
        fictional_bot = ConnectedSource(
            user_id=user_id,
            kind="telegram",
            account_ref="demo-telegram",
            label_ciphertext=db.encrypt("Telegram fictif"),
        )
        session.add(fictional_bot)
        session.flush()
        telegram = fictional_bot.id

    message, _ = repo.add_message(
        MessageCreate(
            source_id=telegram,
            remote_id="demo-vocal-1",
            kind="voice",
            subject="Réunion projet",
            content="La réunion de préparation est prévue demain à 9 h dans la salle 27.",
            transcription_language="fr",
            conversation_ref="demo-planification",
        )
    )
    repo.set_priority(message.id, "P1")
    agenda, _ = repo.add_message(
        MessageCreate(
            source_id=manual,
            remote_id="demo-message-2",
            kind="text",
            subject="Ordre du jour",
            content="Préparer les trois points de la réunion de vendredi.",
        )
    )
    repo.set_priority(agenda.id, "P2")
    repo.add_message(
        MessageCreate(
            source_id=manual,
            remote_id="demo-notification-3",
            kind="notification",
            subject="Notification de démo",
            content_state="missing",
        )
    )

    due = utcnow() + timedelta(days=1)
    manual_due = utcnow() + timedelta(days=3)
    with db.sessions.begin() as session:
        task = Task(
            user_id=user_id,
            message_id=message.id,
            title_ciphertext=db.encrypt("Préparer la réunion"),
            detected_kind="meeting",
            due_at=due,
        )
        ambiguous_task = Task(
            user_id=user_id,
            message_id=agenda.id,
            title_ciphertext=db.encrypt("Réunion de vendredi (date à confirmer)"),
            detected_kind="meeting",
            due_at=None,
            detection_note="Date ambiguë (« vendredi ») : choisis la date exacte pour programmer le rappel.",
        )
        manual_task = Task(
            user_id=user_id,
            message_id=None,
            title_ciphertext=db.encrypt("Envoyer le compte-rendu mensuel"),
            detected_kind="deadline",
            due_at=manual_due,
        )
        session.add_all(
            [
                task,
                ambiguous_task,
                manual_task,
                Classification(
                    user_id=user_id,
                    message_id=message.id,
                    priority="P1",
                    confidence=0.94,
                    model="fixture",
                ),
                DraftResponse(
                    user_id=user_id,
                    message_id=message.id,
                    body_ciphertext=db.encrypt(
                        "Bonjour, je confirme ma présence à la réunion. À demain."
                    ),
                ),
                Attachment(
                    user_id=user_id,
                    message_id=agenda.id,
                    filename_ciphertext=db.encrypt("agenda-demo.pdf"),
                    media_type="application/pdf",
                    size_bytes=1_200,
                ),
            ]
        )
        session.flush()
        session.add(
            Reminder(
                user_id=user_id, task_id=task.id, fire_at=due - timedelta(minutes=30)
            )
        )
