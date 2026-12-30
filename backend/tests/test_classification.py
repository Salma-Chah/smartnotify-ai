from time import time

from cryptography.fernet import Fernet
from sqlalchemy import func, select, update

from app.classification import ClassifierInput, local_classifier, normalize
from app.classification_worker import KIND, process_history, store_prediction
from app.db import HistoryDatabase, upgrade_database
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.jobs import claim_job
from app.models import Classification, ConnectedSource, ProcessingJob


def test_incomplete_messages_and_quoted_instructions_are_not_treated_as_current():
    classifier = local_classifier()
    assert (
        normalize(
            "Bonjour\n> Urgent, appelle-moi\nLe client a écrit :\nAction immédiate"
        )
        == "bonjour"
    )
    absent = classifier.classify(ClassifierInput("gmail", "partial", subject="Urgent"))
    assert absent.priority == "review"
    notice = classifier.classify(
        ClassifierInput(
            "linkedin_notification", "missing", notification="private_message"
        )
    )
    assert notice.priority == "P2" and notice.action_type == "reply"


def test_worker_backfills_notifications_and_preserves_manual_priority(tmp_path):
    db = HistoryDatabase(tmp_path / "classify.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "classifier-test", "password-for-local-test")
        repo = HistoryRepository(db, owner)
        with db.sessions.begin() as session:
            manual_source = session.scalar(
                repo.owned(ConnectedSource).where(ConnectedSource.kind == "manual")
            )
            whatsapp = ConnectedSource(
                user_id=owner,
                kind="whatsapp_business",
                account_ref="fixture",
                label_ciphertext=db.encrypt("WA"),
            )
            session.add(whatsapp)
        manual, _ = repo.add_message(
            MessageCreate(
                source_id=manual_source.id,
                remote_id="manual-review",
                content="Urgent. Le système est bloqué. Merci d’intervenir immédiatement.",
            )
        )
        repo.set_priority(manual.id, "review")
        waiting, _ = repo.add_message(
            MessageCreate(
                source_id=manual_source.id,
                remote_id="metadata-only",
                subject="Bonjour",
                content_state="missing",
            )
        )
        wa_msg, _ = repo.add_message(
            MessageCreate(source_id=whatsapp.id, remote_id="wa-msg", content="Bonjour")
        )

        assert sum(process_history(db, owner).values()) == 3
        assert not process_history(db, owner)
        assert repo.message(manual.id).priority == "review"
        assert repo.message(manual.id).classifications[0].urgency == "high"
        assert repo.message(waiting.id).classifications[0].priority == "review"
        assert len(repo.message(wa_msg.id).classifications) == 1
        with db.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Classification)) == 3
            assert (
                session.scalar(
                    select(ProcessingJob.state).where(
                        ProcessingJob.message_id == wa_msg.id
                    )
                )
                == "done"
            )
    finally:
        db.engine.dispose()


def test_expired_job_cannot_write_a_classification(tmp_path):
    db = HistoryDatabase(tmp_path / "lease.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        owner = create_user(db, "classifier-lease", "password-for-local-test")
        repo = HistoryRepository(db, owner)
        source = repo.sources(limit=10, offset=0).items[0]
        repo.add_message(
            MessageCreate(
                source_id=source.id,
                remote_id="expiring",
                content="Prépare les documents de la réunion.",
            )
        )
        claimed = claim_job(db, KIND, user_id=owner)
        with db.sessions.begin() as session:
            session.execute(
                update(ProcessingJob)
                .where(ProcessingJob.id == claimed.id)
                .values(lease_until=int(time()) - 1)
            )
        prediction = local_classifier().classify(
            ClassifierInput(
                "manual",
                "content_available",
                content="Prépare les documents de la réunion.",
            )
        )
        assert not store_prediction(db, claimed, local_classifier().version, prediction)
        with db.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Classification)) == 0
    finally:
        db.engine.dispose()
