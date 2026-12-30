"""Process owner-scoped classification jobs against the existing history."""

import json
from collections import Counter
from email.utils import parseaddr

from cryptography.fernet import InvalidToken
from sqlalchemy import and_, or_, select, update

from app.classification import ClassifierInput, Prediction
from app.db import HistoryDatabase
from app.history import HistoryRepository
from app.jobs import claim_job, enqueue, finish_job, finish_job_in
from app.models import (
    Attachment,
    AttachmentExtraction,
    Classification,
    ConnectedSource,
    Feedback,
    ImportedMessageInfo,
    Message,
    ProcessingJob,
    VipCompany,
    VipContact,
    VoiceRecording,
)
from app.personalization import get_user_preferences, load_owner_classifier

KIND = "classify_message"
SOURCES = (
    "gmail",
    "telegram",
    "whatsapp_business",
    "linkedin_notification",
    "manual",
)


def enqueue_history(db: HistoryDatabase, user_id: str) -> None:
    with db.sessions.begin() as session:
        ids = session.scalars(
            select(Message.id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(
                Message.user_id == user_id,
                ConnectedSource.kind.in_(SOURCES),
                or_(Message.kind != "voice", Message.content_state != "missing"),
                ~select(VoiceRecording.id)
                .where(
                    VoiceRecording.message_id == Message.id,
                    VoiceRecording.user_id == user_id,
                    VoiceRecording.transcribed_at.is_(None),
                )
                .exists(),
                ~select(ProcessingJob.id)
                .where(
                    ProcessingJob.message_id == Message.id, ProcessingJob.kind == KIND
                )
                .exists(),
                ~select(Classification.id)
                .where(Classification.message_id == Message.id)
                .exists(),
            )
        ).all()
        for message_id in ids:
            enqueue(session, user_id=user_id, message_id=message_id, kind=KIND)


def vip_match(db, session, user_id, sender: str, actor: str, company: str) -> bool:
    address = parseaddr(sender)[1].strip().casefold()
    domain = address.rpartition("@")[2]
    if address or actor:
        contacts = session.scalars(
            select(VipContact).where(VipContact.user_id == user_id)
        )
        for contact in contacts:
            if (
                address
                and contact.address_ciphertext
                and db.decrypt(contact.address_ciphertext).strip().casefold() == address
            ):
                return True
            if (
                actor
                and db.decrypt(contact.name_ciphertext).strip().casefold() == actor
            ):
                return True
    if domain or company:
        companies = session.scalars(
            select(VipCompany).where(VipCompany.user_id == user_id)
        )
        for row in companies:
            if (
                domain
                and row.domain_ciphertext
                and db.decrypt(row.domain_ciphertext).strip().casefold() == domain
            ):
                return True
            if (
                company
                and db.decrypt(row.name_ciphertext).strip().casefold() == company
            ):
                return True
    return False


def read_message(db: HistoryDatabase, job: ProcessingJob) -> ClassifierInput | None:
    with db.sessions() as session:
        row = session.execute(
            select(
                Message, ConnectedSource.kind, ImportedMessageInfo.details_ciphertext
            )
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .outerjoin(
                ImportedMessageInfo,
                and_(
                    ImportedMessageInfo.message_id == Message.id,
                    ImportedMessageInfo.user_id == job.user_id,
                ),
            )
            .where(
                Message.id == job.message_id,
                Message.user_id == job.user_id,
                ConnectedSource.kind.in_(SOURCES),
            )
        ).one_or_none()
        if row is None:
            return None
        message, source, encrypted_details = row
        # Do not declare a voice recording final while transcription is still pending.
        if message.kind == "voice" and (
            message.content_state == "missing"
            or session.scalar(
                select(VoiceRecording.id).where(
                    VoiceRecording.message_id == message.id,
                    VoiceRecording.user_id == job.user_id,
                    VoiceRecording.transcribed_at.is_(None),
                )
            )
            is not None
        ):
            return None
        details = json.loads(db.decrypt(encrypted_details)) if encrypted_details else {}
        notice = details.get("notification") or {}
        has_attachment = (
            session.scalar(
                select(Attachment.id)
                .where(
                    Attachment.user_id == job.user_id,
                    Attachment.message_id == message.id,
                )
                .limit(1)
            )
            is not None
        )
        base_content = (
            db.decrypt(message.content_ciphertext)
            if message.content_ciphertext
            else ""
        )
        extractions = session.scalars(
            select(AttachmentExtraction)
            .where(
                AttachmentExtraction.user_id == job.user_id,
                AttachmentExtraction.message_id == message.id,
            )
            .order_by(AttachmentExtraction.updated_at.desc())
        ).all()
        extracted_texts: list[str] = []
        extraction_uncertain = False
        extracted_lang = message.transcription_language
        for ext in extractions:
            if ext.state in {"partial", "failed", "unsupported", "missing"}:
                extraction_uncertain = True
            if ext.extracted_ciphertext and ext.state in {"extracted", "partial"}:
                ext_data = json.loads(db.decrypt(ext.extracted_ciphertext))
                chunk = (ext_data.get("text") or "").strip()
                if chunk:
                    extracted_texts.append(chunk)
                if not extracted_lang and ext_data.get("language"):
                    extracted_lang = ext_data["language"]
        combined_content = "\n\n".join(
            part for part in (base_content, *extracted_texts) if part
        )
        effective_state = message.content_state
        if extracted_texts and effective_state == "missing":
            effective_state = "partial" if extraction_uncertain else "content_available"
        elif extraction_uncertain and not base_content and not extracted_texts:
            effective_state = "missing"
        elif extraction_uncertain and not base_content:
            effective_state = "partial"

        user_prefs = get_user_preferences(db, job.user_id)
        return ClassifierInput(
            source=source,
            content_state=effective_state,
            subject=db.decrypt(message.subject_ciphertext)
            if message.subject_ciphertext
            else "",
            content=combined_content,
            language_hint=extracted_lang,
            notification=notice.get("event"),
            has_attachment=has_attachment,
            vip=vip_match(
                db,
                session,
                job.user_id,
                details.get("sender") or "",
                (notice.get("actor") or "").strip().casefold(),
                (notice.get("company") or "").strip().casefold(),
            ),
            keyword_rules=user_prefs.keyword_rules,
        )


def store_prediction(
    db: HistoryDatabase, job: ProcessingJob, model: str, prediction: Prediction
) -> bool:
    with db.sessions.begin() as session:
        if not finish_job_in(session, job.id, job.lease_token, succeeded=True):
            return False
        session.add(
            Classification(
                user_id=job.user_id,
                message_id=job.message_id,
                model=model,
                priority=prediction.priority,
                confidence=prediction.confidence,
                urgency=prediction.urgency,
                action_type=prediction.action_type,
                reason=prediction.reason,
                language=prediction.language,
            )
        )
        session.execute(
            update(Message)
            .where(
                Message.id == job.message_id,
                Message.user_id == job.user_id,
                Message.priority_manual.is_(False),
                ~select(Feedback.id)
                .where(
                    Feedback.message_id == job.message_id,
                    Feedback.user_id == job.user_id,
                )
                .exists(),
            )
            .values(priority=prediction.priority)
        )
        HistoryRepository(db, job.user_id).audit(
            session, "message.classified", job.message_id
        )
        return True


def process_history(db: HistoryDatabase, user_id: str) -> Counter:
    classifier = load_owner_classifier(db, user_id)
    enqueue_history(db, user_id)
    counts = Counter()
    while job := claim_job(db, KIND, user_id=user_id, source_kinds=SOURCES):
        try:
            message = read_message(db, job)
            if message is None:
                finish_job(db, job.id, job.lease_token, succeeded=True)
                continue
            prediction = classifier.classify(message)
            if store_prediction(db, job, classifier.version, prediction):
                counts[prediction.priority] += 1
        except (InvalidToken, ValueError):
            finish_job(db, job.id, job.lease_token, succeeded=False)
            counts["error"] += 1
    return counts
