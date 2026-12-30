"""SQLite schema for the local SmartNotify workspace."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("A timezone is required.")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value is not None else None


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Record:
    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: uuid4().hex
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utcnow)


class OwnedRecord(Record):
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


def owned_reference(column: str, table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["user_id", column], [f"{table}.user_id", f"{table}.id"], ondelete="CASCADE"
    )


class User(Record, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))


class AuthSession(OwnedRecord, Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class RateLimit(Base):
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(index=True)
    hits: Mapped[int]


class ConnectedSource(OwnedRecord, Base):
    __tablename__ = "connected_sources"
    __table_args__ = (
        UniqueConstraint("user_id", "id"),
        UniqueConstraint("user_id", "kind", "account_ref"),
        CheckConstraint(
            "kind IN ('manual', 'telegram', 'gmail', 'linkedin_notification', 'whatsapp_business')",
            name="kind",
        ),
    )

    kind: Mapped[str] = mapped_column(String(32))
    account_ref: Mapped[str] = mapped_column(String(128))
    label_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class TelegramBinding(OwnedRecord, Base):
    __tablename__ = "telegram_bindings"
    __table_args__ = (owned_reference("source_id", "connected_sources"),)

    bot_id: Mapped[str] = mapped_column(String(24), unique=True)
    source_id: Mapped[str] = mapped_column(String(32), unique=True)
    chat_id_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)


class GmailSyncState(OwnedRecord, Base):
    __tablename__ = "gmail_sync_states"
    __table_args__ = (owned_reference("source_id", "connected_sources"),)

    source_id: Mapped[str] = mapped_column(String(32), unique=True)
    oauth_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    send_oauth_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    cursor: Mapped[str | None] = mapped_column(String(32))
    full_cursor: Mapped[str | None] = mapped_column(String(32))
    full_since: Mapped[int | None]
    page_token: Mapped[str | None] = mapped_column(String(2048))
    lease_token: Mapped[str | None] = mapped_column(String(40))
    lease_until: Mapped[int | None]
    last_synced_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Message(OwnedRecord, Base):
    __tablename__ = "messages"
    __table_args__ = (
        owned_reference("source_id", "connected_sources"),
        UniqueConstraint("user_id", "id"),
        UniqueConstraint("source_id", "remote_id"),
        Index("ix_messages_owner_received", "user_id", "received_at", "id"),
        Index(
            "ix_messages_owner_source_received", "user_id", "source_id", "received_at"
        ),
        Index("ix_messages_owner_read", "user_id", "read_at"),
        Index("ix_messages_owner_handled", "user_id", "handled_at"),
        CheckConstraint("kind IN ('text', 'voice', 'notification')", name="kind"),
        CheckConstraint(
            "content_state IN ('content_available', 'partial', 'missing')",
            name="content_state",
        ),
        CheckConstraint(
            "(content_state = 'missing' AND content_ciphertext IS NULL) OR "
            "(content_state <> 'missing' AND content_ciphertext IS NOT NULL)",
            name="content_presence",
        ),
        CheckConstraint("priority IN ('P1', 'P2', 'P3', 'review')", name="priority"),
        CheckConstraint(
            "transcription_language IS NULL OR kind = 'voice'", name="transcript_kind"
        ),
    )

    source_id: Mapped[str] = mapped_column(String(32))
    remote_id: Mapped[str] = mapped_column(String(200))
    conversation_ref: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    subject_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    content_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    content_state: Mapped[str] = mapped_column(String(20))
    transcription_language: Mapped[str | None] = mapped_column(String(12))
    priority: Mapped[str] = mapped_column(String(8), default="review")
    priority_manual: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    handled_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    received_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utcnow)


class ImportedMessageInfo(OwnedRecord, Base):
    __tablename__ = "imported_message_info"
    __table_args__ = (owned_reference("message_id", "messages"),)

    message_id: Mapped[str] = mapped_column(String(32), unique=True)
    details_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class VoiceRecording(OwnedRecord, Base):
    __tablename__ = "voice_recordings"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        Index("ix_voice_recordings_owner_pending", "user_id", "transcribed_at"),
        CheckConstraint("size_bytes BETWEEN 1 AND 10485760", name="size"),
        CheckConstraint(
            "duration_seconds > 0 AND duration_seconds <= 180", name="duration"
        ),
    )

    message_id: Mapped[str] = mapped_column(String(32), unique=True)
    audio_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    media_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    duration_seconds: Mapped[float]
    transcribed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Attachment(OwnedRecord, Base):
    __tablename__ = "attachments"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        Index("uq_attachments_user_id", "user_id", "id", unique=True),
        Index("ix_attachments_owner_message", "user_id", "message_id"),
        CheckConstraint("size_bytes >= 0", name="size"),
        CheckConstraint(
            "storage_key IS NULL OR (length(storage_key) = 32 AND storage_key NOT GLOB '*[^0-9a-f]*')",
            name="storage_key",
        ),
    )

    message_id: Mapped[str] = mapped_column(String(32))
    filename_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    media_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int]
    storage_key: Mapped[str | None] = mapped_column(String(32), unique=True)
    blob_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64))


class AttachmentExtraction(OwnedRecord, Base):
    __tablename__ = "attachment_extractions"
    __table_args__ = (
        owned_reference("attachment_id", "attachments"),
        owned_reference("message_id", "messages"),
        UniqueConstraint(
            "user_id", "attachment_id", "content_sha256", "extractor_version"
        ),
        Index("ix_attachment_extractions_owner_message", "user_id", "message_id"),
        CheckConstraint(
            "modality IN ('pdf', 'image', 'audio', 'text')", name="modality"
        ),
        CheckConstraint(
            "state IN ('pending', 'processing', 'extracted', 'partial', 'missing', 'failed', 'unsupported')",
            name="state",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence",
        ),
    )

    attachment_id: Mapped[str] = mapped_column(String(32))
    message_id: Mapped[str] = mapped_column(String(32))
    content_sha256: Mapped[str] = mapped_column(String(64))
    extractor_version: Mapped[str] = mapped_column(String(32))
    modality: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending"
    )
    extracted_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    confidence: Mapped[float | None]
    page_count: Mapped[int | None]
    duration_seconds: Mapped[float | None]
    error_code: Mapped[str | None] = mapped_column(String(160))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utcnow)


class Classification(OwnedRecord, Base):
    __tablename__ = "classifications"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        Index("ix_classifications_owner_message", "user_id", "message_id"),
        CheckConstraint("priority IN ('P1', 'P2', 'P3', 'review')", name="priority"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence"),
    )

    message_id: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(8))
    confidence: Mapped[float]
    model: Mapped[str] = mapped_column(String(80))
    urgency: Mapped[str | None] = mapped_column(String(10))
    action_type: Mapped[str | None] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(String(160))
    language: Mapped[str | None] = mapped_column(String(8))


class DraftResponse(OwnedRecord, Base):
    __tablename__ = "draft_responses"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        UniqueConstraint("user_id", "id"),
        Index("ix_draft_responses_owner_message", "user_id", "message_id"),
        CheckConstraint(
            "state IN ('generated', 'edited', 'saved', 'approved', 'cancelled')",
            name="state",
        ),
        CheckConstraint("version >= 1", name="version"),
    )

    message_id: Mapped[str] = mapped_column(String(32))
    body_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(String(16), default="generated")
    version: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utcnow)


class Task(OwnedRecord, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        UniqueConstraint("user_id", "id"),
        Index("ix_tasks_owner_due", "user_id", "due_at"),
        Index(
            "uq_tasks_gmail_detection",
            "user_id",
            "message_id",
            "detected_kind",
            unique=True,
        ),
        CheckConstraint("state IN ('open', 'done', 'cancelled')", name="state"),
    )

    message_id: Mapped[str | None] = mapped_column(String(32))
    title_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(String(16), default="open")
    due_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    detected_kind: Mapped[str | None] = mapped_column(String(12))
    detection_note: Mapped[str | None] = mapped_column(String(160))
    date_only: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )


class Reminder(OwnedRecord, Base):
    __tablename__ = "reminders"
    __table_args__ = (
        owned_reference("task_id", "tasks"),
        Index("ix_reminders_owner_fire", "user_id", "fire_at"),
        Index("ix_reminders_owner_stable", "user_id", "stable_id"),
        CheckConstraint("state IN ('scheduled', 'done', 'cancelled')", name="state"),
        CheckConstraint("version >= 1", name="version"),
    )

    task_id: Mapped[str] = mapped_column(String(32))
    fire_at: Mapped[datetime] = mapped_column(UtcDateTime())
    state: Mapped[str] = mapped_column(String(16), default="scheduled")
    mobile_state: Mapped[str | None] = mapped_column(String(16))
    mobile_updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    mobile_message_id: Mapped[str | None] = mapped_column(String(200))
    stable_id: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    delivery_key: Mapped[str | None] = mapped_column(String(128))
    sync_state: Mapped[str] = mapped_column(
        String(24), default="local_only", server_default="local_only"
    )
    synced_version: Mapped[int] = mapped_column(default=0, server_default="0")
    cloud_state: Mapped[str | None] = mapped_column(String(24))
    sync_updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class ReminderSyncOutbox(OwnedRecord, Base):
    __tablename__ = "reminder_sync_outbox"
    __table_args__ = (
        owned_reference("task_id", "tasks"),
        UniqueConstraint("user_id", "stable_id", "version"),
        Index(
            "ix_reminder_sync_outbox_owner_state",
            "user_id",
            "state",
            "next_retry_at",
        ),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint(
            "operation IN ('upsert', 'cancel', 'dismiss')", name="operation"
        ),
        CheckConstraint(
            "state IN ('pending', 'in_flight', 'acked', 'failed', 'unknown', 'superseded')",
            name="state",
        ),
        CheckConstraint("attempts >= 0", name="attempts"),
    )

    task_id: Mapped[str] = mapped_column(String(32))
    reminder_id: Mapped[str | None] = mapped_column(String(32))
    stable_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int]
    operation: Mapped[str] = mapped_column(String(16))
    payload_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_retry_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    acked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    last_error: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=utcnow)


class Preference(OwnedRecord, Base):
    __tablename__ = "preferences"
    __table_args__ = (UniqueConstraint("user_id", "key"),)

    key: Mapped[str] = mapped_column(String(128))
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class VipContact(OwnedRecord, Base):
    __tablename__ = "vip_contacts"
    __table_args__ = (Index("ix_vip_contacts_owner", "user_id"),)

    name_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    address_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)


class VipCompany(OwnedRecord, Base):
    __tablename__ = "vip_companies"
    __table_args__ = (Index("ix_vip_companies_owner", "user_id"),)

    name_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    domain_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)


class Feedback(OwnedRecord, Base):
    __tablename__ = "feedback"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        Index("ix_feedback_owner_message", "user_id", "message_id"),
        CheckConstraint("priority IN ('P1', 'P2', 'P3', 'review')", name="priority"),
    )

    message_id: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(8))
    note_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)


class ProcessingJob(OwnedRecord, Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        owned_reference("message_id", "messages"),
        UniqueConstraint("user_id", "idempotency_key"),
        Index("ix_processing_jobs_ready", "state", "available_at", "id"),
        Index("ix_processing_jobs_lease", "state", "lease_until"),
        CheckConstraint(
            "state IN ('pending', 'running', 'retry', 'done', 'failed')", name="state"
        ),
        CheckConstraint(
            "max_attempts BETWEEN 1 AND 10 AND attempts BETWEEN 0 AND max_attempts",
            name="attempts",
        ),
        CheckConstraint(
            "(state = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(state <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
            name="lease",
        ),
    )

    message_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(48))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    available_at: Mapped[int]
    lease_token: Mapped[str | None] = mapped_column(String(40))
    lease_until: Mapped[int | None]


class AuditEvent(OwnedRecord, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_owner_created", "user_id", "created_at"),
        Index("ix_audit_events_created", "created_at"),
    )

    action: Mapped[str] = mapped_column(String(48))
    resource_id: Mapped[str | None] = mapped_column(String(32))


class SendRequest(OwnedRecord, Base):
    __tablename__ = "send_requests"
    __table_args__ = (
        owned_reference("draft_id", "draft_responses"),
        owned_reference("source_id", "connected_sources"),
        UniqueConstraint("user_id", "draft_id", "draft_version"),
        CheckConstraint("draft_version >= 1", name="draft_version"),
        CheckConstraint(
            "state IN ('approved', 'sending', 'sent', 'failed', 'unknown', 'cancelled')",
            name="state",
        ),
    )

    draft_id: Mapped[str] = mapped_column(String(32))
    draft_version: Mapped[int]
    source_id: Mapped[str] = mapped_column(String(32))
    conversation_ref: Mapped[str] = mapped_column(String(200))
    recipient_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    body_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    approved_at: Mapped[datetime] = mapped_column(UtcDateTime())
    state: Mapped[str] = mapped_column(String(16), default="approved")
    remote_message_id: Mapped[str | None] = mapped_column(String(200))


class MlPredictionLog(Record, Base):
    __tablename__ = "ml_prediction_logs"
    __table_args__ = (
        Index("ix_ml_prediction_logs_created", "created_at"),
        Index("ix_ml_prediction_logs_model", "model_name", "model_version"),
        CheckConstraint(
            "predicted_priority IN ('P1', 'P2', 'P3', 'review')",
            name="predicted_priority",
        ),
        CheckConstraint(
            "actual_priority IS NULL OR actual_priority IN ('P1', 'P2', 'P3', 'review')",
            name="actual_priority",
        ),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence"),
    )

    source: Mapped[str] = mapped_column(String(32))
    language: Mapped[str | None] = mapped_column(String(16))
    model_name: Mapped[str] = mapped_column(String(80))
    model_version: Mapped[str] = mapped_column(String(64))
    predicted_priority: Mapped[str] = mapped_column(String(8))
    confidence: Mapped[float] = mapped_column(Float)
    urgency: Mapped[str] = mapped_column(String(16))
    action_type: Mapped[str] = mapped_column(String(16))
    text_length: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    actual_priority: Mapped[str | None] = mapped_column(String(8))
    feedback_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    is_drift_sample: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
