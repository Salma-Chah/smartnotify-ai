"""Owner-scoped voluntary share ingestion and multimodal extraction worker."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from hashlib import sha256
from secrets import token_hex

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.connector_fields import clean_field
from app.db import HistoryDatabase
from app.file_extraction import (
    EXTRACTOR_VERSION,
    FileValidationError,
    OcrCallable,
    extract_file,
    validate_file_bytes,
)
from app.history import Conflict, HistoryRepository
from app.history_schemas import ExtractionView
from app.jobs import (
    claim_job,
    enqueue,
    finish_job,
    finish_job_in,
    requeue_on_content_change,
)
from app.models import (
    Attachment,
    AttachmentExtraction,
    ConnectedSource,
    Message,
    VoiceRecording,
    utcnow,
)
from app.transcription import TranscriptionBusyError, WhisperService

JOB = "extract_media"
RemoteFetcher = Callable[[HistoryDatabase, str, Message, Attachment], bytes | None]


def ingest_voluntary_share(
    repo: HistoryRepository,
    *,
    text: str | None = None,
    subject: str | None = None,
    filename: str | None = None,
    file_bytes: bytes | None = None,
    declared_mime: str | None = None,
    remote_id: str | None = None,
) -> str:
    """Ingest a voluntary user share (text and/or file) into the owner's manual source."""
    cleaned_text = clean_field(text, 200_000)
    cleaned_subject = clean_field(subject, 300)
    if not cleaned_text and not file_bytes:
        raise Conflict("Fournis au moins un texte ou un fichier à importer.")

    validated = None
    if file_bytes is not None:
        try:
            validated = validate_file_bytes(
                file_bytes, filename=filename, declared_mime=declared_mime
            )
        except FileValidationError as error:
            raise Conflict(str(error)) from None

    rid = clean_field(remote_id, 200) or f"share-{token_hex(12)}"
    kind = (
        "voice"
        if validated and validated.modality == "audio" and not cleaned_text
        else "text"
        if cleaned_text
        else "notification"
    )
    content_state = (
        "partial"
        if validated and cleaned_text
        else "content_available"
        if cleaned_text
        else "missing"
    )

    with repo.db.sessions.begin() as session:
        source_id = session.scalar(
            repo.owned(ConnectedSource)
            .with_only_columns(ConnectedSource.id)
            .where(ConnectedSource.kind == "manual")
            .limit(1)
        )
        if source_id is None:
            src = ConnectedSource(
                user_id=repo.user_id,
                kind="manual",
                account_ref="manual",
                label_ciphertext=repo.db.encrypt("Saisie locale"),
                enabled=True,
            )
            session.add(src)
            session.flush()
            source_id = src.id

        msg_id = session.scalar(
            insert(Message)
            .values(
                user_id=repo.user_id,
                source_id=source_id,
                remote_id=rid,
                kind=kind,
                subject_ciphertext=repo.db.encrypt(cleaned_subject)
                if cleaned_subject
                else None,
                content_ciphertext=repo.db.encrypt(cleaned_text)
                if cleaned_text
                else None,
                content_state=content_state,
            )
            .on_conflict_do_nothing(
                index_elements=[Message.source_id, Message.remote_id]
            )
            .returning(Message.id)
        )
        if msg_id is None:
            existing = session.scalar(
                repo.owned(Message).where(
                    Message.source_id == source_id, Message.remote_id == rid
                )
            )
            if existing is None:
                raise Conflict("Import en conflit.")
            return existing.id

        if validated is not None and file_bytes is not None:
            safe_name = clean_field(filename, 300)
            attachment = Attachment(
                user_id=repo.user_id,
                message_id=msg_id,
                filename_ciphertext=repo.db.encrypt(safe_name) if safe_name else None,
                media_type=validated.media_type,
                size_bytes=validated.size_bytes,
                blob_ciphertext=repo.db.encrypt_bytes(file_bytes),
                content_sha256=validated.sha256,
            )
            session.add(attachment)
            session.flush()
            enqueue(session, user_id=repo.user_id, message_id=msg_id, kind=JOB)

        if cleaned_text:
            enqueue(
                session,
                user_id=repo.user_id,
                message_id=msg_id,
                kind="classify_message",
            )
        repo.audit(session, "ingest.voluntary_share", msg_id)
        return msg_id


def _upsert_extraction(
    session,
    db: HistoryDatabase,
    *,
    user_id: str,
    attachment_id: str,
    message_id: str,
    digest: str,
    modality: str,
    state: str,
    payload: dict | None = None,
    confidence: float | None = None,
    page_count: int | None = None,
    duration_seconds: float | None = None,
    error_code: str | None = None,
) -> None:
    now = utcnow()
    cipher = db.encrypt(json.dumps(payload, ensure_ascii=True)) if payload else None
    stmt = insert(AttachmentExtraction).values(
        user_id=user_id,
        attachment_id=attachment_id,
        message_id=message_id,
        content_sha256=digest,
        extractor_version=EXTRACTOR_VERSION,
        modality=modality,
        state=state,
        extracted_ciphertext=cipher,
        confidence=confidence,
        page_count=page_count,
        duration_seconds=duration_seconds,
        error_code=error_code[:160] if error_code else None,
        updated_at=now,
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[
                AttachmentExtraction.user_id,
                AttachmentExtraction.attachment_id,
                AttachmentExtraction.content_sha256,
                AttachmentExtraction.extractor_version,
            ],
            set_={
                "state": state,
                "extracted_ciphertext": cipher,
                "confidence": confidence,
                "page_count": page_count,
                "duration_seconds": duration_seconds,
                "error_code": error_code[:160] if error_code else None,
                "updated_at": now,
            },
        )
    )


def process_extractions(
    db: HistoryDatabase,
    user_id: str,
    *,
    ocr_fn: OcrCallable | None = None,
    whisper: WhisperService | None = None,
    remote_fetcher: RemoteFetcher | None = None,
) -> Counter:
    """Process queued extract_media jobs without overwriting original message content."""
    totals: Counter = Counter()
    repo = HistoryRepository(db, user_id)

    while job := claim_job(db, JOB, user_id=user_id):
        try:
            with db.sessions() as session:
                msg = session.scalar(
                    repo.owned(Message).where(Message.id == job.message_id)
                )
                if msg is None:
                    finish_job(db, job.id, job.lease_token, succeeded=True)
                    continue

                # Never re-transcribe an already-transcribed Telegram voice recording.
                already_transcribed = (
                    session.scalar(
                        select(VoiceRecording.id).where(
                            VoiceRecording.user_id == user_id,
                            VoiceRecording.message_id == msg.id,
                            VoiceRecording.transcribed_at.is_not(None),
                        )
                    )
                    is not None
                )
                if already_transcribed:
                    finish_job(db, job.id, job.lease_token, succeeded=True)
                    totals["skipped_already_transcribed"] += 1
                    continue

                attachments = session.scalars(
                    select(Attachment).where(
                        Attachment.user_id == user_id,
                        Attachment.message_id == msg.id,
                    )
                ).all()
                attachment_data: list[tuple[Attachment, bytes | None, str | None]] = []
                for att in attachments:
                    raw_bytes = (
                        db.decrypt_bytes(att.blob_ciphertext)
                        if att.blob_ciphertext is not None
                        else None
                    )
                    fname = (
                        db.decrypt(att.filename_ciphertext)
                        if att.filename_ciphertext
                        else None
                    )
                    attachment_data.append((att, raw_bytes, fname))

            for att, raw_bytes, fname in attachment_data:
                if raw_bytes is None and remote_fetcher is not None:
                    raw_bytes = remote_fetcher(db, user_id, msg, att)
                if raw_bytes is None:
                    digest = att.content_sha256 or sha256(att.id.encode()).hexdigest()
                    with db.sessions.begin() as session:
                        _upsert_extraction(
                            session,
                            db,
                            user_id=user_id,
                            attachment_id=att.id,
                            message_id=msg.id,
                            digest=digest,
                            modality="audio"
                            if att.media_type.startswith("audio/")
                            else "pdf"
                            if att.media_type == "application/pdf"
                            else "image"
                            if att.media_type.startswith("image/")
                            else "text",
                            state="missing",
                            error_code="media_unavailable_or_expired",
                        )
                    totals["missing"] += 1
                    continue

                digest = sha256(raw_bytes).hexdigest()
                with db.sessions() as session:
                    existing = session.scalar(
                        select(AttachmentExtraction).where(
                            AttachmentExtraction.user_id == user_id,
                            AttachmentExtraction.attachment_id == att.id,
                            AttachmentExtraction.content_sha256 == digest,
                            AttachmentExtraction.extractor_version == EXTRACTOR_VERSION,
                            AttachmentExtraction.state.in_(("extracted", "partial")),
                        )
                    )
                if existing is not None:
                    totals["idempotent_skip"] += 1
                    continue

                try:
                    validated = validate_file_bytes(
                        raw_bytes, filename=fname, declared_mime=att.media_type
                    )
                except FileValidationError as error:
                    with db.sessions.begin() as session:
                        _upsert_extraction(
                            session,
                            db,
                            user_id=user_id,
                            attachment_id=att.id,
                            message_id=msg.id,
                            digest=digest,
                            modality="text",
                            state="failed",
                            error_code=str(error)[:160],
                        )
                    totals["failed"] += 1
                    continue

                outcome = extract_file(
                    raw_bytes, validated, ocr_fn=ocr_fn, whisper=whisper
                )
                payload = (
                    {
                        "text": outcome.text,
                        "provenance": list(outcome.provenance),
                        "language": outcome.language,
                        "warnings": list(outcome.warnings),
                        "latency_ms": outcome.latency_ms,
                    }
                    if outcome.text or outcome.provenance or outcome.warnings
                    else None
                )
                with db.sessions.begin() as session:
                    _upsert_extraction(
                        session,
                        db,
                        user_id=user_id,
                        attachment_id=att.id,
                        message_id=msg.id,
                        digest=digest,
                        modality=outcome.modality,
                        state=outcome.state,
                        payload=payload,
                        confidence=outcome.confidence,
                        page_count=outcome.page_count,
                        duration_seconds=outcome.duration_seconds,
                        error_code=outcome.error_code,
                    )
                totals[outcome.state] += 1

            with db.sessions.begin() as session:
                if not finish_job_in(session, job.id, job.lease_token, succeeded=True):
                    continue
                requeue_on_content_change(
                    session,
                    user_id=user_id,
                    message_id=job.message_id,
                    kind="classify_message",
                )
                repo.audit(session, "message.media_extracted", job.message_id)
        except TranscriptionBusyError:
            finish_job(db, job.id, job.lease_token, succeeded=False)
            totals["busy_retry"] += 1
        except (InvalidToken, ValueError):
            finish_job(db, job.id, job.lease_token, succeeded=False)
            totals["error"] += 1
    return totals


def list_message_extractions(
    repo: HistoryRepository, message_id: str
) -> list[ExtractionView]:
    with repo.db.sessions() as session:
        repo.get(session, Message, message_id)
        rows = session.scalars(
            select(AttachmentExtraction)
            .where(
                AttachmentExtraction.user_id == repo.user_id,
                AttachmentExtraction.message_id == message_id,
            )
            .order_by(AttachmentExtraction.updated_at.desc())
        ).all()
        views: list[ExtractionView] = []
        for row in rows:
            data = (
                json.loads(repo.db.decrypt(row.extracted_ciphertext))
                if row.extracted_ciphertext
                else {}
            )
            views.append(
                ExtractionView(
                    id=row.id,
                    attachment_id=row.attachment_id,
                    modality=row.modality,
                    state=row.state,
                    extractor_version=row.extractor_version,
                    text=data.get("text") or None,
                    provenance=data.get("provenance") or [],
                    language=data.get("language"),
                    confidence=row.confidence,
                    page_count=row.page_count,
                    duration_seconds=row.duration_seconds,
                    error_code=row.error_code,
                    warnings=data.get("warnings") or [],
                    updated_at=row.updated_at,
                )
            )
        return views
